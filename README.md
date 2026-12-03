# Clyde: a free AI helper for an old laptop

Clyde runs entirely on your laptop. The AI model is downloaded once and runs locally through
[Ollama](https://ollama.com), so there are **no API keys, no subscriptions and no usage limits**.
The web search (DuckDuckGo) and the Instagram reader (Instaloader) are free too.

You can talk to it by name (`hey clyde, where's my resume`) or just type the question. Want a different name? Change `"name"` in `config.json`.

| Ask | What happens |
|---|---|
| `where's my resume pdf` or `/find robot cad stl` | Searches your folders by file name, best match first. `/open 1` opens a result. |
| `latest ftc game rules` or `/web ...` | Searches the web, reads the top page, and gives a short answer with sources. |
| `give me reel inspo` or `/inspo @acct1 @acct2 #tag` | Pulls recent posts, finds the **outliers** (posts that got far more views than that account usually gets), and writes 5 video ideas based on them. The ideas are also saved in `reports/`. |
| Anything else | Chats with the local model. |

## 1. Pick a model for your laptop

Change `"model"` in `config.json` if needed. The default works for most old laptops.

| Laptop RAM | Model | Notes |
|---|---|---|
| 4 GB | `qwen2.5:1.5b` | Fast but basic |
| 8 GB | `qwen2.5:3b` (default) | Best balance |
| 16 GB+ | `qwen2.5:7b` | Smarter but slower |

With no graphics card, expect answers to start in about 5–30 seconds. A full `/inspo` run can take a couple of minutes.

## 2. Install (one time)

You need Python 3.9 or newer.

- **Windows:** install Ollama from https://ollama.com/download, then double-click `setup.bat`.
- **Linux / Mac:** open a terminal in this folder and run `./setup.sh`. On Linux it installs Ollama for you. On Mac, install it from the link above first.

## 3. Run

- **Windows:** double-click `clyde.bat`
- **Linux / Mac:** `./clyde.sh`

To ask one question and exit: `./clyde.sh "where's my essay"`

### Optional: use it from your phone

Run `./clyde.sh --web` and open http://localhost:8765 on the laptop.
To reach it from your phone on the same Wi-Fi, first set a `"pin"` under `"web_ui"` in `config.json`. Then run
`./clyde.sh --web --lan` and open `http://<laptop's IP>:8765` on your phone.
Only do this on your home Wi-Fi. Anyone with the PIN can search your file names.

## Voice mode: always listening for "Clyde"

Start it with `./clyde.sh --voice` (Windows: `clyde.bat --voice`). Then just talk:

- "Clyde, where's my resume" → finds it and reads out the best match. "Clyde, open the first one" opens it.
- "What's ohm's law, Clyde?" → the name works at the end too.
- "Hey Clyde" (pause) → it says "Yeah?" and waits 8 seconds for your question.
- "Clyde, give me reel inspo" → ideas appear on screen and are saved to `reports/`.
- "Clyde, stop listening" → turns voice mode off.

### Always listening vs. press a button

| Key (in Clyde's window) | What it does |
|---|---|
| `m` | Switch between **always listening** and **button mode** |
| `space` or `Enter` | Talk now: Clyde takes your next sentence, no name needed |
| `q` | Quit voice mode |

In **button mode** the mic is ignored until you press `space`, then Clyde listens for one sentence
(up to 10 seconds). You can also switch by voice: "Clyde, button mode" or, after pressing space, "always listen".

To start in button mode every time, set `"listen_mode": "button"` under `"voice"` in `config.json`.

**Hotkeys that work from any window (optional):** set `"talk_hotkey"` and/or `"mode_hotkey"`, for example
`"talk_hotkey": "<ctrl>+<alt>+c"` and `"mode_hotkey": "<ctrl>+<alt>+m"`. Then you can press them while you're in
another app. On a Mac, allow your terminal under System Settings > Privacy & Security > Accessibility.
On Linux this works on X11 but not on Wayland; the keys in Clyde's window always work.

**It's all offline.** Speech recognition (Vosk) and the voice run on the laptop, and audio is never saved or sent
anywhere. It only reacts when it hears its name at the start or end of what you say, so a sentence like
"I told Clyde about it" in the middle of a conversation is ignored. The first run downloads a 40 MB speech model.

**If it misses its name:** run `./clyde.sh --hearing-test` and say a few sentences with "Clyde" in them.
It prints exactly what it hears. If it hears your "Clyde" as some other word, add that word to
`"wake_words"` under `"voice"` in `config.json`. If it triggers by accident too often, remove a word from that list.

Other voice settings: `"speak_answers": false` makes it answer on screen only, and `"mic_device"` picks a
specific microphone (a number or a name; leave it `null` for the default).

On Linux, setup installs `libportaudio2` (microphone) and `espeak-ng` (voice). The voice sounds robotic but it's free and offline.
Windows and Mac use the voice built into the computer.

## 4. Set up Instagram research

In `config.json`:

- `my_niche`: one line about your videos, so the ideas fit you.
- `watch_accounts`: creators in your niche whose hits you want to learn from, e.g. `["creator1", "creator2"]`.
  Pick 5–15 accounts about your size or a bit bigger. Their outliers are the most useful signal.
- `watch_hashtags`: optional (needs a login, see below).

Then type `/inspo` for ideas from your list, or `/inspo @someone #something` for a one-off.

**How "winning" is measured:** each post's views are divided by the median views for that account.
A post at 8x got eight times the creator's usual views, so its topic, hook or format worked, whether the
account is big or small. Posts below 1.5x are left out.

### Instagram login (optional, but needed for hashtags)

Instagram increasingly blocks logged-out reading, and hashtag pages always need a login.
**Use a spare account, not your main one.** Instagram can restrict accounts that read a lot of data automatically.

1. In this folder, run `.venv/bin/instaloader --login YOUR_SPARE_USERNAME`
   (Windows: `.venv\Scripts\instaloader --login YOUR_SPARE_USERNAME`). Type the password there. Clyde never sees it.
2. Put that username in `"login_username"` in `config.json`.

### Things to know

- Results are saved for 12 hours (`cache_hours`), so repeated asks don't hit Instagram again.
- If Instagram rate-limits you, Clyde stops and tells you. Wait an hour or so before trying again.
- If Instagram blocks everything, Clyde falls back to web search results and says so. Those ideas are weaker.
- Automated reading is against Instagram's terms. Keep it light: a few dozen accounts, a couple of times a day.

## Settings reference (`config.json`)

- `search_folders` / `skip_folders`: where `/find` looks.
- `find_time_limit_seconds`: how long a file search can run.
- `num_ctx`: model memory. Lower it to 2048 if the laptop runs out of RAM.
- `posts_per_account`, `posts_per_hashtag`, `top_posts_to_analyze`, `delay_seconds`: how much Instagram data to pull, and how gently.
