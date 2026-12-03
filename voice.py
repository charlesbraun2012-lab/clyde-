"""
Clyde's always-listening voice mode. Everything runs offline on the laptop:

  hearing:  Vosk (small English model, ~40 MB, downloaded once)
  speaking: the voice built into your computer (Windows SAPI, macOS `say`, Linux espeak)

Nothing you say is sent anywhere. Audio is processed in memory and thrown away.
"""
from __future__ import annotations

import json
import os
import platform
import queue
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"
MODEL_DIR = os.path.join(HERE, "models", "vosk-model-small-en-us-0.15")
RATE = 16000

NUMBER_WORDS = {"one": 1, "first": 1, "two": 2, "second": 2, "to": 2, "too": 2, "three": 3, "third": 3,
                "four": 4, "for": 4, "fourth": 4, "five": 5, "fifth": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10}


# --------------------------------------------------------------------------- setup

def ensure_model(path: str = MODEL_DIR) -> str:
    if os.path.isdir(path):
        return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    zpath = path + ".zip"
    print("Downloading the offline speech model (one time, about 40 MB)...")
    with urllib.request.urlopen(MODEL_URL) as r, open(zpath, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while chunk := r.read(1 << 16):
            f.write(chunk)
            got += len(chunk)
            if total:
                print(f"\r  {got * 100 // total}%", end="", flush=True)
    print()
    with zipfile.ZipFile(zpath) as z:
        z.extractall(os.path.dirname(path))
    os.remove(zpath)
    return path


def load_libs():
    try:
        import sounddevice as sd
        import vosk
    except ImportError:
        sys.exit("Voice mode needs two extra packages. Run:  pip install -r requirements-voice.txt\n"
                 "(Linux also needs:  sudo apt install libportaudio2 espeak-ng)")
    except OSError:
        sys.exit("Couldn't find the audio library. On Linux run:  sudo apt install libportaudio2")
    vosk.SetLogLevel(-1)
    return sd, vosk


# --------------------------------------------------------------------------- speaking

class Speaker:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self.system = platform.system()
        self.linux_cmd = next((c for c in ("espeak-ng", "espeak", "spd-say") if shutil.which(c)), None)
        if enabled and self.system == "Linux" and not self.linux_cmd:
            print("(No speech voice found, so I'll only print answers. To hear me: sudo apt install espeak-ng)")

    def say(self, text: str):
        text = text.strip()
        if not (self.enabled and text):
            return
        try:
            if self.system == "Darwin":
                subprocess.run(["say", text], check=False)
            elif self.system == "Windows":
                ps = ("Add-Type -AssemblyName System.Speech; "
                      "(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak([Console]::In.ReadToEnd())")
                subprocess.run(["powershell", "-NoProfile", "-Command", ps], input=text, text=True,
                               check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            elif self.linux_cmd == "spd-say":
                subprocess.run(["spd-say", "-w", text], check=False)
            elif self.linux_cmd:
                subprocess.run([self.linux_cmd, "-s", "165", text], check=False)
        except OSError:
            pass


def speakable(kind: str, text: str, name: str) -> str:
    """Turn what's printed on screen into something short that sounds OK out loud."""
    if re.search(r"(?i)\b(failed|something went wrong|isn't running|isn't downloaded)\b", text[:400]):
        return "Sorry, that didn't work. The details are on the screen."
    if kind == "find":
        m = re.search(r"Found (\d+) match", text)
        first = re.search(r"^\s*1\. (.+?)\s+\[", text, re.M)
        if m and first:
            fname = os.path.basename(first.group(1))
            n = int(m.group(1))
            return (f"I found {n} {'match' if n == 1 else 'matches'}. The best one is "
                    f"{fname.replace('_', ' ')}. Say open one to open it.")
        return "I couldn't find that file. Try a different word from its name."
    if kind == "inspo":
        if "Saved to" in text:
            return "Your video ideas are on the screen, and I saved them in the reports folder."
        return text.splitlines()[0] if text else ""
    if kind == "open":
        return "Opening it."
    # chat / web: speak the answer, not the source list or markdown
    text = text.split("\nSources:")[0]
    text = re.sub(r"\[\d+\]", "", text)
    text = re.sub(r"[#*`_>|]+", " ", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 450:
        cut = text[:450]
        text = cut[: cut.rfind(". ") + 1] or cut
        text += " The rest is on the screen."
    return text


# --------------------------------------------------------------------------- listening

def to_command(heard: str) -> str:
    """Spoken words -> the text Clyde understands. 'open the first one' -> '/open 1'."""
    h = heard.strip()
    m = re.match(r"^open (?:the |number )?(\w+)(?: one| file| result)?( folder)?$", h)
    if m and m.group(1) in NUMBER_WORDS:
        return f"/open {NUMBER_WORDS[m.group(1)]}" + (" folder" if m.group(2) else "")
    if re.match(r"^(forget|clear) (that|everything|the chat)", h):
        return "/clear"
    return h


def split_on_wake(text: str, wake_words: list[str]) -> str | None:
    """Only counts the name at the start ("clyde, find my essay", "hey clyde ...") or the end
    ("what's ohm's law clyde"). A mention mid-sentence ("I told clyde about it") is ignored.
    Returns the request ('' if only the name was said), or None if Clyde wasn't addressed."""
    words = text.split()
    for i, w in enumerate(words):
        if w not in wake_words:
            continue
        before = [x for x in words[:i] if x not in ("hey", "hi", "okay", "ok", "yo", "hello")]
        if not before:
            return " ".join(words[i + 1:])
        if i == len(words) - 1:
            return " ".join(before)
    return None


MODE_PHRASES = {
    "button": ("button mode", "push to talk", "stop always listening", "only when i press"),
    "always": ("always listen", "always listening", "listen all the time", "hands free"),
}


def key_reader(events: "queue.Queue[str]", stop):
    """Reads single key presses from the terminal without needing Enter."""
    keymap = {" ": "talk", "\r": "talk", "\n": "talk", "m": "mode", "M": "mode", "q": "quit", "Q": "quit"}
    if os.name == "nt":
        import msvcrt
        while not stop.is_set():
            if msvcrt.kbhit():
                k = msvcrt.getwch()
                if k in keymap:
                    events.put(keymap[k])
            else:
                time.sleep(0.05)
        return
    if not sys.stdin.isatty():
        return
    import select
    import termios
    import tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        while not stop.is_set():
            ready, _, _ = select.select([sys.stdin], [], [], 0.1)
            if ready:
                k = sys.stdin.read(1)
                if k in keymap:
                    events.put(keymap[k])
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def start_hotkeys(vcfg: dict, events: "queue.Queue[str]"):
    """Optional hotkeys that work even when Clyde's window isn't in front (needs pynput)."""
    keys = {}
    if vcfg.get("talk_hotkey"):
        keys[vcfg["talk_hotkey"]] = lambda: events.put("talk")
    if vcfg.get("mode_hotkey"):
        keys[vcfg["mode_hotkey"]] = lambda: events.put("mode")
    if not keys:
        return None
    try:
        from pynput import keyboard
        listener = keyboard.GlobalHotKeys(keys)
        listener.daemon = True
        listener.start()
        return listener
    except Exception as e:
        print(f"(Global hotkeys are off: {e}. Run `pip install pynput` to use them. "
              f"The keys in this window still work.)")
        return None


def run_voice(agent, cfg: dict, Out, route, test: bool = False):
    import threading
    sd, vosk = load_libs()
    vcfg = cfg.get("voice", {})
    name = cfg.get("name", "Clyde")
    low = name.lower()
    wake = [w.lower() for w in vcfg.get("wake_words") or [low]]
    try:
        model = vosk.Model(ensure_model())
    except Exception as e:
        sys.exit(f"Couldn't load the speech model: {e}")
    rec = vosk.KaldiRecognizer(model, RATE)
    speaker = Speaker(enabled=vcfg.get("speak_answers", True) and not test)

    audio: queue.Queue[bytes] = queue.Queue()
    events: queue.Queue[str] = queue.Queue()
    state = {"mode": "button" if vcfg.get("listen_mode") == "button" else "always",
             "muted": False, "armed": False}
    stop = threading.Event()

    def on_audio(data, frames, t, status):
        # In button mode, audio is dropped right here unless you've pressed the key.
        if not state["muted"] and (state["mode"] == "always" or state["armed"] or test):
            audio.put(bytes(data))

    def drain():
        while not audio.empty():
            audio.get_nowait()

    def say(text: str):
        state["muted"] = True          # don't let Clyde hear itself talk
        speaker.say(text)
        time.sleep(0.2)
        drain()
        rec.Reset()
        state["muted"] = False

    def next_phrase(timeout: float | None, interruptible: bool = True) -> str | None:
        end = time.time() + timeout if timeout else None
        while True:
            if (end and time.time() > end) or (interruptible and not events.empty()):
                rec.Reset()
                return None
            try:
                data = audio.get(timeout=0.2)
            except queue.Empty:
                continue
            if rec.AcceptWaveform(data):
                text = json.loads(rec.Result()).get("text", "").strip()
                if text:
                    return text

    def help_line():
        if state["mode"] == "always":
            return (f"Always listening: say \"{low}, ...\". [space] talk without my name, "
                    f"[m] switch to button mode, [q] quit")
        return f"Button mode: press [space] then talk. [m] switch to always listening, [q] quit"

    def set_mode(mode: str):
        state["mode"] = mode
        state["armed"] = False
        drain()
        rec.Reset()
        print(f"\n== {help_line()}")
        say("Button mode. Press space to talk." if mode == "button" else "I'm always listening now.")

    def run_request(request: str) -> bool:
        """Runs one spoken request. Returns False when it's time to stop."""
        if request in ("stop listening", "go to sleep", "goodbye", "bye", "quit"):
            say("Okay, bye.")
            return False
        for mode, phrases in MODE_PHRASES.items():
            if any(p in request for p in phrases) and len(request.split()) <= 6:
                set_mode(mode)
                return True
        command = to_command(request)
        print(f"\nyou (voice)> {request}\n")
        kind, _ = route(command)
        out = Out()
        state["muted"] = True           # ignore the room while thinking
        try:
            agent.handle(command, out)
        except SystemExit:
            return False
        finally:
            drain()
            while not events.empty():   # forget key presses made while it was busy
                if events.get_nowait() == "quit":
                    return False
        say(speakable(kind, out.text(), name))
        print(f"\n== {help_line()}")
        return True

    device = vcfg.get("mic_device")
    try:
        stream = sd.RawInputStream(samplerate=RATE, blocksize=4000, dtype="int16", channels=1,
                                   callback=on_audio, device=device)
    except Exception as e:
        sys.exit(f"Couldn't open the microphone: {e}\nCheck it's plugged in and allowed in your privacy settings.")

    with stream:
        if test:
            print("Hearing test: say a few sentences with my name in them. I'll print exactly what I hear.\n"
                  f"Wake words right now: {', '.join(wake)}.  Ctrl+C to stop.\n")
            while True:
                heard = next_phrase(None, interruptible=False)
                hit = split_on_wake(heard, wake) is not None
                print(f"  heard: \"{heard}\"" + ("   <- wake word caught" if hit else ""))

        keys = threading.Thread(target=key_reader, args=(events, stop), daemon=True)
        keys.start()
        start_hotkeys(vcfg, events)
        print(f"{name} voice mode.\n== {help_line()}")
        say(f"{name} is listening." if state["mode"] == "always" else "Press space when you want me.")
        try:
            while True:
                if not events.empty():
                    ev = events.get_nowait()
                    if ev == "quit":
                        say("Okay, bye.")
                        return
                    if ev == "mode":
                        set_mode("button" if state["mode"] == "always" else "always")
                        continue
                    if ev == "talk":
                        # Push to talk: one phrase, no name needed.
                        drain()
                        rec.Reset()
                        state["armed"] = True
                        print("\n(listening... go ahead)", flush=True)
                        sys.stdout.write("\a")
                        heard = next_phrase(timeout=10)
                        state["armed"] = False
                        if not heard:
                            print("(didn't catch anything)")
                            continue
                        after = split_on_wake(heard, wake)
                        request = heard if not after else after
                        if not run_request(request):
                            return
                        continue

                if state["mode"] == "button":
                    time.sleep(0.05)
                    continue

                heard = next_phrase(None)
                if heard is None:
                    continue                  # a key was pressed
                after = split_on_wake(heard, wake)
                if after is None:
                    continue                  # not talking to Clyde
                if not after:
                    print(f"\n({name} heard its name)")
                    say("Yeah?")
                    after = next_phrase(timeout=8) or ""
                    if not after:
                        continue
                if not run_request(after):
                    return
        finally:
            stop.set()
            keys.join(timeout=1)
