#!/usr/bin/env python3
"""
Clyde - a free, local AI helper built for an old laptop.
Talk to it by name ("hey clyde, where's my resume") or just type your question.

  /find   find files on this computer
  /web    search the web (DuckDuckGo, no key) and get a short answer with sources
  /inspo  pull recent Instagram posts from accounts/hashtags you pick, find the
          outliers (posts that beat that account's normal numbers), and turn
          them into video ideas for you
  anything else: plain chat with the local model

The "brain" is a model running on this laptop through Ollama, so there are no
API keys, no bills and no usage limits.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import pathlib
import platform
import re
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

try:
    import requests
except ImportError:
    sys.exit("Missing packages. Run the setup script first (or: pip install -r requirements.txt)")

HERE = pathlib.Path(__file__).resolve().parent
CACHE_DIR = HERE / "cache"
REPORT_DIR = HERE / "reports"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"

DEFAULTS = {
    "name": "Clyde",
    "model": "qwen2.5:3b",
    "ollama_url": "http://localhost:11434",
    "num_ctx": 4096,
    "my_niche": "",
    "search_folders": ["~/Documents", "~/Desktop", "~/Downloads", "~/Pictures", "~/Videos", "~/Music"],
    "skip_folders": ["node_modules", "__pycache__", "venv", ".venv", "AppData", "Library", "site-packages", "$RECYCLE.BIN"],
    "find_time_limit_seconds": 25,
    "instagram": {
        "login_username": "",
        "watch_accounts": [],
        "watch_hashtags": [],
        "posts_per_account": 24,
        "posts_per_hashtag": 30,
        "top_posts_to_analyze": 12,
        "cache_hours": 12,
        "delay_seconds": 4,
    },
    "web_ui": {"port": 8765, "pin": ""},
    "voice": {"listen_mode": "always", "wake_words": ["clyde", "glide", "clive"], "speak_answers": True,
              "mic_device": None, "talk_hotkey": "", "mode_hotkey": ""},
}


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULTS))
    path = HERE / "config.json"
    if path.exists():
        user = json.loads(path.read_text(encoding="utf-8"))
        for k, v in user.items():
            if k.startswith("_"):
                continue
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    return cfg


# --------------------------------------------------------------------------- output

class Out:
    """Sends text to the terminal live, and keeps a copy for the web UI."""

    def __init__(self, live: bool = True):
        self.live = live
        self.buf: list[str] = []

    def status(self, msg: str):
        if self.live:
            print(f"  ... {msg}", flush=True)

    def token(self, t: str):
        if self.live:
            print(t, end="", flush=True)
        self.buf.append(t)

    def say(self, text: str = ""):
        if self.live:
            print(text, flush=True)
        self.buf.append(text + "\n")

    def text(self) -> str:
        return "".join(self.buf).strip()


# --------------------------------------------------------------------------- local model

class LLM:
    def __init__(self, cfg: dict):
        self.url = cfg["ollama_url"].rstrip("/")
        self.model = cfg["model"]
        self.num_ctx = int(cfg.get("num_ctx", 4096))

    def check(self) -> str | None:
        """Returns a problem description, or None if the model is ready."""
        try:
            r = requests.get(self.url + "/api/tags", timeout=3)
            r.raise_for_status()
        except requests.RequestException:
            return ("Ollama isn't running. Open the Ollama app (or run `ollama serve` in another "
                    "terminal) and try again.")
        names = {m.get("name", "") for m in r.json().get("models", [])}
        if self.model not in names and f"{self.model}:latest" not in names:
            return f"The model '{self.model}' isn't downloaded yet. Run:  ollama pull {self.model}"
        return None

    def chat(self, messages: list[dict], out: Out | None = None, temperature: float = 0.5) -> str:
        body = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "options": {"temperature": temperature, "num_ctx": self.num_ctx},
        }
        parts: list[str] = []
        with requests.post(self.url + "/api/chat", json=body, stream=True, timeout=(5, 900)) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                if chunk.get("error"):
                    raise RuntimeError(chunk["error"])
                t = chunk.get("message", {}).get("content", "")
                if t:
                    parts.append(t)
                    if out:
                        out.token(t)
                if chunk.get("done"):
                    break
        if out:
            out.token("\n")
        return "".join(parts)


# --------------------------------------------------------------------------- routing

INSPO_RE = re.compile(
    r"\b(inspo|inspiration|video ideas?|reel ideas?|content ideas?|what should i post|"
    r"go viral|viral ideas?|trending (?:reels|videos|on insta))\b")
FIND_RE = re.compile(
    r"\b(where(?:'s| is| are| did i (?:put|save))? my|find (?:my|that|the) [\w\s]*?"
    r"(?:file|doc|document|pdf|photo|picture|pic|video|folder|screenshot|slides|spreadsheet|essay|resume)s?\b|"
    r"on my (?:laptop|computer|pc)|locate)\b")
WEB_RE = re.compile(r"\b(search|look up|google|latest|news|price of|how much (?:is|does)|who is|what is|find)\b")


def strip_name(text: str, name: str) -> str:
    """Remove the assistant's name when you talk to it: 'hey clyde, find my essay' -> 'find my essay'."""
    n = re.escape(name.lower())
    t = re.sub(rf"(?i)^\s*(?:(?:hey|hi|hello|yo|ok|okay|oi)\s+)?{n}\b[\s,:!.-]*", "", text)
    t = re.sub(rf"(?i)[\s,]+{n}[\s?!.]*$", lambda m: "?" if "?" in m.group(0) else "", t)
    return t.strip()


def route(text: str) -> tuple[str, str]:
    t = text.strip()
    low = t.lower()
    if low.startswith("/"):
        cmd, _, arg = t[1:].partition(" ")
        return cmd.lower(), arg.strip()
    if INSPO_RE.search(low):
        return "inspo", t
    if FIND_RE.search(low):
        return "find", t
    if WEB_RE.search(low):
        return "web", t
    return "chat", t


# --------------------------------------------------------------------------- file finder

TYPE_GROUPS = {
    ("photo", "photos", "picture", "pictures", "pic", "pics", "image", "images", "screenshot",
     "screenshots"): {".jpg", ".jpeg", ".png", ".heic", ".webp", ".gif"},
    ("video", "videos", "clip", "clips", "reel", "reels", "recording", "footage"):
        {".mp4", ".mov", ".mkv", ".avi", ".webm"},
    ("pdf", "pdfs"): {".pdf"},
    ("doc", "docs", "document", "documents", "essay", "resume", "letter", "word"):
        {".docx", ".doc", ".pdf", ".odt", ".txt", ".md", ".rtf"},
    ("spreadsheet", "spreadsheets", "sheet", "sheets", "excel", "csv"): {".xlsx", ".xls", ".csv", ".ods"},
    ("slides", "presentation", "deck", "powerpoint"): {".pptx", ".ppt", ".key", ".odp"},
    ("song", "songs", "music", "audio", "mp3", "beat", "beats"): {".mp3", ".wav", ".m4a", ".flac", ".ogg"},
    ("code", "script"): {".py", ".js", ".ts", ".java", ".cpp", ".c", ".html", ".css"},
    ("cad", "stl", "step"): {".stl", ".step", ".stp", ".f3d", ".3mf", ".obj"},
}
# Type words that are also likely to be in the file name itself ("resume.pdf")
NAMEY = {"resume", "essay", "letter", "screenshot", "screenshots", "recording", "footage", "reel", "beat"}
STOP = set("""a an the my me i im i'm is are was were where wheres find locate file files folder on in of
for to from that this it with called named about can you please show get have had laptop computer pc
somewhere recent latest newest new old last did put save saved some any all do does mine our there here which what""".split())


def _human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _scan(roots, skip, kw, type_kw, wanted_ext, deadline):
    hits, scanned, timed_out = [], 0, False
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d.lower() not in skip]
            if time.time() > deadline:
                timed_out = True
                break
            dl = dirpath.lower()
            for fn in filenames:
                scanned += 1
                stem, ext = os.path.splitext(fn.lower())
                kw_score = sum(3 if k in stem else (1 if k in dl else 0) for k in kw)
                if kw and kw_score == 0:
                    continue
                if not kw and ext not in wanted_ext:
                    continue
                score = kw_score + sum(1 for k in type_kw if k in stem)
                if wanted_ext and ext in wanted_ext:
                    score += 2
                path = os.path.join(dirpath, fn)
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                hits.append((score, st.st_mtime, st.st_size, path))
        if timed_out:
            break
    hits.sort(key=lambda h: (h[0], h[1]), reverse=True)
    return hits, scanned, timed_out


def find_files(query: str, cfg: dict, out: Out, llm: LLM | None, limit: int = 15) -> list[str]:
    words = re.findall(r"[a-z0-9]+", query.lower())
    wanted_ext: set[str] = set()
    type_kw, kw = [], []
    for w in words:
        exts = next((e for names, e in TYPE_GROUPS.items() if w in names), None)
        if exts:
            wanted_ext |= exts
            (kw if w in NAMEY else type_kw).append(w)
        elif w not in STOP and len(w) > 1:
            kw.append(w)
    if not kw and not wanted_ext:
        out.say("Tell me a word from the file name or what kind of file it is, e.g. `/find robot cad stl`.")
        return []

    roots = [os.path.expanduser(p) for p in cfg["search_folders"]]
    skip = {s.lower() for s in cfg["skip_folders"]}
    limit_s = cfg.get("find_time_limit_seconds", 25)
    out.status(f"looking for {', '.join(kw + type_kw)} in {len(roots)} folders")
    hits, scanned, timed_out = _scan(roots, skip, kw, type_kw, wanted_ext, time.time() + limit_s)

    if not hits and kw and llm and llm.check() is None:
        out.status("no exact matches, asking the model for other likely file names")
        alt = llm.chat([{"role": "user", "content":
                         f'Someone is looking for a file on their computer: "{query}". Reply with ONLY 3-6 '
                         f"other words likely to appear in the file name, comma-separated, lowercase."}],
                       temperature=0.2)
        alt_kw = [w for w in re.findall(r"[a-z0-9]+", alt.lower()) if w not in STOP and w not in kw][:6]
        if alt_kw:
            out.status(f"trying: {', '.join(alt_kw)}")
            hits, scanned, timed_out = _scan(roots, skip, alt_kw, type_kw, wanted_ext, time.time() + limit_s)

    if not hits:
        out.say(f"Didn't find anything after checking {scanned:,} files. Try a different word, or add "
                f"more folders to \"search_folders\" in config.json.")
        return []

    shown = hits[:limit]
    out.say(f"Found {len(hits)} match{'es' if len(hits) != 1 else ''} (best first):")
    for i, (_, mtime, size, path) in enumerate(shown, 1):
        when = datetime.fromtimestamp(mtime).strftime("%b %d %Y")
        out.say(f" {i:>2}. {path}   [{_human_size(size)}, {when}]")
    if timed_out:
        out.say("(Stopped early to stay fast. Add a more specific word to search deeper.)")
    out.say("Type `/open 1` to open the first one, or `/open 1 folder` to open its folder.")
    return [h[3] for h in shown]


def open_path(path: str):
    system = platform.system()
    if system == "Windows":
        os.startfile(path)  # type: ignore[attr-defined]
    elif system == "Darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# --------------------------------------------------------------------------- web search

def web_search(query: str, n: int = 6) -> list[dict]:
    try:
        from ddgs import DDGS
    except ImportError:
        from duckduckgo_search import DDGS  # older package name
    return list(DDGS().text(query, max_results=n) or [])


def page_text(url: str, limit: int = 2500) -> str:
    try:
        r = requests.get(url, timeout=8, headers={"User-Agent": UA})
        if "html" not in r.headers.get("content-type", ""):
            return ""
        t = re.sub(r"(?is)<(script|style|noscript|svg|header|footer|nav|form)[^>]*>.*?</\1>", " ", r.text)
        t = re.sub(r"(?s)<[^>]+>", " ", t)
        return re.sub(r"\s+", " ", html.unescape(t)).strip()[:limit]
    except requests.RequestException:
        return ""


def do_web(q: str, llm: LLM, out: Out):
    query = re.sub(r"(?i)^(please\s+)?(search( the web)?( for)?|look up|google|find( me)?)\s+", "", q).strip()
    out.status(f"searching the web for: {query}")
    try:
        results = web_search(query)
    except Exception as e:
        out.say(f"Web search failed ({str(e)[:200]}). Check the internet connection and try again.")
        return
    if not results:
        out.say("No web results came back. Try wording it differently.")
        return
    sources = []
    for i, r in enumerate(results, 1):
        sources.append(f"[{i}] {r.get('title', '')}\n{r.get('href', '')}\n{r.get('body', '')}")
    out.status("reading the top result")
    top = page_text(results[0].get("href", ""))
    if top:
        sources[0] += f"\nPage excerpt: {top}"
    out.status("thinking (this can take a bit on an old laptop)")
    out.say("")
    llm.chat([
        {"role": "system", "content":
            f"Today is {datetime.now():%B %d, %Y}. Answer the question using only the numbered sources. "
            "Cite sources like [1]. If the sources don't answer it, say so. Keep it short."},
        {"role": "user", "content": f"Question: {q}\n\nSources:\n\n" + "\n\n".join(sources)},
    ], out=out, temperature=0.3)
    out.say("\nSources:")
    for i, r in enumerate(results, 1):
        out.say(f" [{i}] {r.get('title', '')} - {r.get('href', '')}")


# --------------------------------------------------------------------------- instagram

class InstaScout:
    def __init__(self, cfg: dict, out: Out):
        self.cfg = cfg["instagram"]
        self.out = out
        try:
            import instaloader
        except ImportError:
            raise RuntimeError("instaloader isn't installed. Run: pip install instaloader")
        self.il = instaloader

        class Impatient(instaloader.RateController):
            # Instaloader normally waits out rate limits, which can mean 30+ minutes of silence.
            # Give up fast instead and tell the user.
            def sleep(self, secs):
                if secs > 90:
                    raise instaloader.exceptions.TooManyRequestsException(
                        "Instagram is rate-limiting us. Wait an hour or so and try again.")
                time.sleep(secs)

        self.L = instaloader.Instaloader(
            quiet=True, download_pictures=False, download_videos=False, download_video_thumbnails=False,
            download_geotags=False, download_comments=False, save_metadata=False, compress_json=False,
            max_connection_attempts=1, rate_controller=lambda ctx: Impatient(ctx))
        self.logged_in = False
        user = (self.cfg.get("login_username") or "").strip().lstrip("@")
        if user:
            try:
                self.L.load_session_from_file(user)
                self.logged_in = True
            except FileNotFoundError:
                out.say(f"(No saved Instagram login for {user}. Run `instaloader --login {user}` once.)")
            except Exception as e:
                out.say(f"(Couldn't load the saved Instagram login: {e})")

    # cache keeps us from hitting Instagram over and over for the same account
    def _cache_get(self, key: str):
        f = CACHE_DIR / f"{key}.json"
        if f.exists():
            data = json.loads(f.read_text(encoding="utf-8"))
            if time.time() - data.get("saved_at", 0) < self.cfg["cache_hours"] * 3600:
                return data
        return None

    def _cache_put(self, key: str, data: dict):
        CACHE_DIR.mkdir(exist_ok=True)
        data["saved_at"] = time.time()
        (CACHE_DIR / f"{key}.json").write_text(json.dumps(data), encoding="utf-8")

    @staticmethod
    def _post(p) -> dict:
        def g(attr):
            try:
                return getattr(p, attr)
            except Exception:
                return None
        is_video = bool(g("is_video"))
        views = (g("video_play_count") or g("video_view_count")) if is_video else None
        likes = g("likes")
        date = g("date_utc")
        return {
            "url": f"https://www.instagram.com/p/{g('shortcode')}/",
            "owner": g("owner_username"),
            "date": date.strftime("%Y-%m-%d") if date else None,
            "is_video": is_video,
            "views": views,
            "likes": likes if isinstance(likes, int) and likes >= 0 else None,
            "comments": g("comments"),
            "duration": round(g("video_duration") or 0) or None,
            "caption": (g("caption") or "")[:600],
            "hashtags": (g("caption_hashtags") or [])[:15],
            "pinned": bool(g("is_pinned")),
        }

    def account(self, username: str) -> dict:
        username = username.lstrip("@").lower()
        cached = self._cache_get(f"acct_{username}")
        if cached:
            self.out.status(f"@{username}: using saved data")
            return cached
        self.out.status(f"@{username}: fetching recent posts")
        prof = self.il.Profile.from_username(self.L.context, username)
        posts = []
        for p in prof.get_posts():
            d = self._post(p)
            if d["pinned"]:  # pinned posts are old hits and skew the baseline
                continue
            posts.append(d)
            if len(posts) >= self.cfg["posts_per_account"]:
                break
            time.sleep(0.5)
        data = {"source": f"@{username}", "followers": prof.followers, "posts": posts}
        self._cache_put(f"acct_{username}", data)
        time.sleep(self.cfg["delay_seconds"])
        return data

    def hashtag(self, tag: str) -> dict:
        tag = tag.lstrip("#").lower()
        cached = self._cache_get(f"tag_{tag}")
        if cached:
            self.out.status(f"#{tag}: using saved data")
            return cached
        if not self.logged_in:
            raise RuntimeError("Instagram only shows hashtag pages to logged-in accounts "
                               "(see 'Instagram login' in the README)")
        self.out.status(f"#{tag}: fetching top posts")
        h = self.il.Hashtag.from_name(self.L.context, tag)
        posts = []
        for method in ("get_top_posts", "get_posts_resumable", "get_posts"):
            if posts or not hasattr(h, method):
                continue
            try:
                for p in getattr(h, method)():
                    posts.append(self._post(p))
                    if len(posts) >= self.cfg["posts_per_hashtag"]:
                        break
                    time.sleep(0.5)
            except self.il.exceptions.TooManyRequestsException:
                raise
            except Exception:
                continue
        data = {"source": f"#{tag}", "followers": None, "posts": posts}
        self._cache_put(f"tag_{tag}", data)
        time.sleep(self.cfg["delay_seconds"])
        return data


def find_outliers(groups: list[dict], top: int = 12) -> list[dict]:
    """Score = this post's views (or likes + 2x comments) divided by the median for the same
    account or hashtag. A 5x post did five times better than that creator usually does."""
    scored = []
    for g in groups:
        posts = g["posts"]
        if len(posts) < 3:
            continue
        views = [p["views"] for p in posts if p.get("views")]
        eng = [(p.get("likes") or 0) + 2 * (p.get("comments") or 0) for p in posts]
        med_v = statistics.median(views) if len(views) >= 3 else None
        med_e = statistics.median(eng) if eng else 0
        for p, e in zip(posts, eng):
            if p.get("views") and med_v:
                score, basis = p["views"] / max(med_v, 1), "views"
            elif med_e:
                score, basis = e / max(med_e, 1), "likes+comments"
            else:
                continue
            scored.append({**p, "score": round(score, 1), "basis": basis, "group": g["source"]})
    scored.sort(key=lambda p: p["score"], reverse=True)
    seen, unique = set(), []
    for p in scored:  # the same post can show up under an account and a hashtag
        if p["url"] not in seen:
            seen.add(p["url"])
            unique.append(p)
    # Real winners only (1.5x+ their usual). If nothing stands out, still show the best few.
    winners = [p for p in unique if p["score"] >= 1.5]
    return (winners if len(winners) >= 3 else unique[:5])[:top]


def _fmt_num(n) -> str:
    if n is None:
        return "?"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


def _post_line(i: int, p: dict) -> str:
    kind = f"reel {p['duration']}s" if p.get("is_video") and p.get("duration") else ("reel" if p.get("is_video") else "photo/carousel")
    stats = ", ".join(x for x in [
        f"{_fmt_num(p.get('views'))} views" if p.get("views") else "",
        f"{_fmt_num(p.get('likes'))} likes", f"{_fmt_num(p.get('comments'))} comments"] if x)
    who = p.get("group") if p.get("group", "").startswith("@") else f"{p.get('group')} by @{p.get('owner') or '?'}"
    return f"#{i} | {who} | {p['score']}x usual {p['basis']} | {stats} | {kind} | {p.get('date')}"


def do_inspo(q: str, cfg: dict, llm: LLM, out: Out):
    icfg = cfg["instagram"]
    raw_q, q = q, q or "video ideas from my watch list"
    tags = re.findall(r"#(\w+)", q)
    accts = re.findall(r"@([\w.]+)", q)
    topic = re.sub(r"[#@][\w.]+", " ", raw_q)
    topic = re.sub(r"(?i)\b(give me|get me|i need|need|some|any|inspo|inspiration|videos?|reels?|content|"
                   r"ideas?|for|about|on|please|pls|what should i post|post|go viral|viral|trending|"
                   r"insta|instagram|and|from)\b", " ", topic)
    topic = re.sub(r"\s+", " ", topic).strip(" ,.?!")

    if not tags and not accts:
        accts = list(icfg["watch_accounts"])
        tags = list(icfg["watch_hashtags"])
        if topic and len(topic.split()) <= 3:
            tags.append(topic.replace(" ", "").lower())
    if not tags and not accts:
        out.say("Tell me who to study: add accounts to \"watch_accounts\" in config.json, or ask like\n"
                "  /inspo @someaccount @another #yourniche")
        return

    try:
        scout = InstaScout(cfg, out)
    except RuntimeError as e:
        out.say(str(e))
        return

    groups, problems = [], []
    for a in accts:
        try:
            groups.append(scout.account(a))
        except Exception as e:
            problems.append(f"@{a}: {str(e)[:200]}")
            if "rate-limiting" in str(e):
                break
    for t in tags:
        try:
            groups.append(scout.hashtag(t))
        except Exception as e:
            problems.append(f"#{t}: {str(e)[:200]}")
            if "rate-limiting" in str(e):
                break
    for p in problems:
        out.say(f"  ! skipped {p}")

    winners = find_outliers(groups, icfg["top_posts_to_analyze"])
    niche = cfg.get("my_niche") or "(not set - tailor the ideas to what they asked for)"

    if winners:
        data = "\n".join(f"{_post_line(i, p)}\n   caption: {p['caption'][:220]!r}\n"
                         f"   hashtags: {' '.join('#' + h for h in p['hashtags'][:8])}"
                         for i, p in enumerate(winners, 1))
        out.say(f"\n{len(winners)} posts that beat their usual numbers (score = how many times better than usual):")
        for i, p in enumerate(winners, 1):
            out.say(f" {_post_line(i, p)}\n      {p['url']}")
        intro = ("These posts beat their account's (or hashtag's) normal performance by the most "
                 "(score = this post divided by the median):")
    else:
        out.say("\nCouldn't get Instagram data this time, so I'm working from web results instead "
                "(less reliable than real numbers).")
        subject = topic or " ".join(tags) or "short form video"
        try:
            res = web_search(f"site:instagram.com reel {subject}", 8) + web_search(f"viral {subject} reel ideas", 5)
        except Exception as e:
            out.say(f"Web search failed too ({str(e)[:200]}).")
            return
        if not res:
            out.say("No web results either. Try again later.")
            return
        data = "\n".join(f"[{i}] {r.get('title', '')} - {r.get('body', '')}" for i, r in enumerate(res, 1))
        intro = "Instagram data wasn't available. Here are web search snippets about this topic:"

    out.status("turning that into video ideas (this can take a minute or two on an old laptop)")
    out.say("")
    answer = llm.chat([
        {"role": "system", "content":
            "You are a short-form video strategist helping a creator pick their next video. "
            "Base every claim on the data given. Never invent numbers. Adapt patterns; don't copy videos."},
        {"role": "user", "content":
            f"My niche: {niche}\nWhat I asked: {q}\n\n{intro}\n{data}\n\n"
            "Write two sections:\n"
            "## What the winners have in common\n"
            "3-5 bullets about hooks, format, length, topic and caption style. Mention post numbers.\n"
            "## 5 video ideas for me\n"
            "For each: a title; the exact hook line for the first 2 seconds; a 3-4 beat outline; "
            "target length; and which winning post(s) it borrows from and why.\n"
            "Be concrete and brief."},
    ], out=out, temperature=0.7)

    REPORT_DIR.mkdir(exist_ok=True)
    report = REPORT_DIR / f"inspo-{datetime.now():%Y%m%d-%H%M}.md"
    lines = [f"# Inspo: {q}", f"_{datetime.now():%B %d, %Y %H:%M}_", ""]
    if winners:
        lines += ["## Outlier posts", ""] + [f"{_post_line(i, p)}  \n{p['url']}  \n> {p['caption'][:300]}\n"
                                              for i, p in enumerate(winners, 1)]
    lines += ["", answer]
    report.write_text("\n".join(lines), encoding="utf-8")
    out.say(f"\nSaved to {report}")


# --------------------------------------------------------------------------- agent

HELP = """Ask me anything in plain words, or use a command:
  /find <words>        find files on this laptop   (e.g. /find robot cad stl)
  /open <n> [folder]   open result n from the last /find
  /web <question>      search the web and summarize with sources
  /inspo [@acct #tag]  study Instagram outliers and get video ideas
  /model [name]        show or switch the local model (e.g. /model qwen2.5:1.5b)
  /clear               forget the chat so far
  /quit                exit
You can start with my name ("hey clyde, ...") or not.
Plain questions are routed for you: "where's my essay pdf" -> find,
"latest ftc rules" -> web, "give me reel inspo" -> inspo, anything else -> chat."""


class Agent:
    def __init__(self, cfg: dict, llm: LLM):
        self.cfg = cfg
        self.llm = llm
        self.history: list[dict] = []
        self.last_files: list[str] = []
        self.lock = threading.Lock()

    def handle(self, text: str, out: Out, allow_open: bool = True):
        with self.lock:
            self._handle(text, out, allow_open)

    def _handle(self, text: str, out: Out, allow_open: bool):
        name = self.cfg.get("name", "Clyde")
        text = strip_name(text, name)
        if not text:
            out.say(f"Hey! I'm {name}. What do you need? (type /help for ideas)")
            return
        kind, arg = route(text)
        if kind in ("help", "h", "?"):
            out.say(HELP)
            return
        if kind in ("quit", "exit", "q"):
            raise SystemExit
        if kind == "clear":
            self.history.clear()
            out.say("Chat history cleared.")
            return
        if kind == "model":
            if arg:
                self.llm.model = arg
            out.say(f"Model: {self.llm.model}" + (f"\n{self.llm.check()}" if self.llm.check() else ""))
            return
        if kind == "open":
            if not allow_open:
                out.say("/open only works on the laptop itself.")
                return
            parts = arg.split()
            if not parts or not parts[0].isdigit() or not (1 <= int(parts[0]) <= len(self.last_files)):
                out.say("Use a number from the last /find, e.g. /open 1")
                return
            path = self.last_files[int(parts[0]) - 1]
            open_path(os.path.dirname(path) if len(parts) > 1 and parts[1].startswith("f") else path)
            out.say(f"Opened {path}")
            return
        if kind not in ("find", "web", "inspo", "chat"):
            out.say(f"Unknown command /{kind}. Type /help.")
            return
        if not arg and kind != "inspo":
            out.say(f"Add what you want after /{kind}. Type /help for examples.")
            return
        if kind != "find":
            problem = self.llm.check()
            if problem:
                out.say(problem)
                return
        try:
            if kind == "find":
                self.last_files = find_files(arg, self.cfg, out, self.llm)
            elif kind == "web":
                do_web(arg, self.llm, out)
            elif kind == "inspo":
                do_inspo(arg, self.cfg, self.llm, out)
            else:
                self._chat(arg, out)
        except KeyboardInterrupt:
            out.say("\n(stopped)")
        except Exception as e:
            out.say(f"\nSomething went wrong: {str(e)[:300]}")

    def _chat(self, text: str, out: Out):
        system = {"role": "system", "content":
                  f"You are {self.cfg.get('name', 'Clyde')}, a helpful assistant running locally on the user's laptop. Today is "
                  f"{datetime.now():%B %d, %Y}. Be concise. You can't browse by yourself in this mode; if the "
                  f"user needs current info, tell them to use /web, /find for files, /inspo for video ideas."}
        self.history.append({"role": "user", "content": text})
        self.history = self.history[-8:]
        reply = self.llm.chat([system] + self.history, out=out)
        self.history.append({"role": "assistant", "content": reply})


# --------------------------------------------------------------------------- web UI (optional)

PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>NAME</title><style>
body{font:16px/1.5 system-ui,sans-serif;max-width:760px;margin:0 auto;padding:16px;background:#111;color:#eee}
h1{font-size:20px;margin:0 0 12px}form{display:flex;gap:8px}input{flex:1;padding:10px;border-radius:8px;border:1px solid #444;background:#1c1c1c;color:#eee;font-size:16px}
button{padding:10px 16px;border:0;border-radius:8px;background:#e8a33d;color:#111;font-weight:600}
.msg{white-space:pre-wrap;background:#1c1c1c;border-radius:8px;padding:12px;margin-top:12px;overflow-wrap:anywhere}
.q{color:#e8a33d;font-weight:600}a{color:#7cc4ff}small{color:#888}</style></head><body>
<h1>NAME</h1><form id=f><input id=q placeholder="hey NAME, ... or /web, /find, /inspo @account" autofocus>PIN_FIELD<button>Ask</button></form>
<small>Answers can take a minute on an old laptop.</small><div id=log></div><script>
const f=document.getElementById('f'),q=document.getElementById('q'),log=document.getElementById('log');
const esc=s=>s.replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
f.onsubmit=async e=>{e.preventDefault();const text=q.value.trim();if(!text)return;q.value='';
const d=document.createElement('div');d.className='msg';d.innerHTML='<div class=q>'+esc(text)+'</div>thinking...';log.prepend(d);
const pin=document.getElementById('pin');
try{const r=await fetch('/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({q:text,pin:pin?pin.value:''})});
const j=await r.json();d.innerHTML='<div class=q>'+esc(text)+'</div>'+esc(j.answer).replace(/https?:\\/\\/[^\\s)]+/g,u=>'<a href="'+u+'" target=_blank>'+u+'</a>');}
catch(err){d.innerHTML+='<br>Error: '+esc(String(err));}};
</script></body></html>"""


def serve(agent: Agent, cfg: dict, lan: bool):
    pin = str(cfg["web_ui"].get("pin") or "")
    if lan and not pin:
        sys.exit('To open Clyde to other devices, set a "pin" under "web_ui" in config.json first.')
    host = "0.0.0.0" if lan else "127.0.0.1"
    port = int(cfg["web_ui"]["port"])
    page = PAGE.replace("NAME", html.escape(cfg.get("name", "Clyde"))).replace("PIN_FIELD", '<input id=pin type=password placeholder="PIN" style="max-width:90px">' if pin else "")

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype):
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._send(200, page, "text/html; charset=utf-8")

        def do_POST(self):
            if self.path != "/ask":
                return self._send(404, "{}", "application/json")
            try:
                req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            except ValueError:
                return self._send(400, '{"answer":"bad request"}', "application/json")
            if pin and str(req.get("pin", "")) != pin:
                return self._send(403, json.dumps({"answer": "Wrong PIN."}), "application/json")
            out = Out(live=False)
            try:
                agent.handle(str(req.get("q", ""))[:2000], out, allow_open=False)
            except SystemExit:
                out.say("(quit only works in the terminal)")
            self._send(200, json.dumps({"answer": out.text() or "(no answer)"}), "application/json")

    url = f"http://localhost:{port}"
    print(f"{cfg.get('name', 'Clyde')} web UI running at {url}" + ("  (also reachable from other devices on your Wi-Fi at "
                                              f"http://<this-laptop's-IP>:{port})" if lan else ""))
    print("Press Ctrl+C to stop.")
    try:
        HTTPServer((host, port), H).serve_forever()
    except KeyboardInterrupt:
        pass


# --------------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="Clyde: a free local AI helper")
    ap.add_argument("question", nargs="*", help="ask one question and exit")
    ap.add_argument("--web", action="store_true", help="run a small web page instead of the terminal chat")
    ap.add_argument("--lan", action="store_true", help="with --web: allow phones/other devices on your Wi-Fi")
    ap.add_argument("--voice", action="store_true", help="always listen for my name and answer out loud")
    ap.add_argument("--hearing-test", action="store_true", help="print what the mic hears, to tune wake words")
    args = ap.parse_args()

    cfg = load_config()
    llm = LLM(cfg)
    agent = Agent(cfg, llm)

    if args.web:
        serve(agent, cfg, args.lan)
        return
    if args.voice or args.hearing_test:
        import voice
        problem = llm.check()
        if problem and args.voice:
            print(f"Heads up: {problem}  (finding files still works without it)")
        try:
            voice.run_voice(agent, cfg, Out, route, test=args.hearing_test)
        except KeyboardInterrupt:
            print("\nStopped listening.")
        return
    if args.question:
        agent.handle(" ".join(args.question), Out())
        return

    name = cfg.get("name", "Clyde")
    print(f"{name} ready (model: {llm.model}). Talk to me like \"hey {name.lower()}, ...\" or type /help. /quit exits.")
    problem = llm.check()
    if problem:
        print(f"Heads up: {problem}  (/find still works without it)")
    while True:
        try:
            text = input("\nyou> ").strip()
            if text.lower() in ("bye", f"bye {name.lower()}", "goodbye"):
                break
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not text:
            continue
        print()
        try:
            agent.handle(text, Out())
        except SystemExit:
            break


if __name__ == "__main__":
    main()
