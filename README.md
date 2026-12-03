# Scout: a free AI helper for an old laptop

Scout runs entirely on your laptop. The AI model is downloaded once and runs locally through
[Ollama](https://ollama.com), so there are **no API keys, no subscriptions and no usage limits**.
The web search (DuckDuckGo) and the Instagram reader (Instaloader) are free too.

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

- **Windows:** double-click `scout.bat`
- **Linux / Mac:** `./scout.sh`

To ask one question and exit: `./scout.sh "where's my essay"`

### Optional: use it from your phone

Run `./scout.sh --web` and open http://localhost:8765 on the laptop.
To reach it from your phone on the same Wi-Fi, first set a `"pin"` under `"web_ui"` in `config.json`. Then run
`./scout.sh --web --lan` and open `http://<laptop's IP>:8765` on your phone.
Only do this on your home Wi-Fi. Anyone with the PIN can search your file names.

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
   (Windows: `.venv\Scripts\instaloader --login YOUR_SPARE_USERNAME`). Type the password there. Scout never sees it.
2. Put that username in `"login_username"` in `config.json`.

### Things to know

- Results are saved for 12 hours (`cache_hours`), so repeated asks don't hit Instagram again.
- If Instagram rate-limits you, Scout stops and tells you. Wait an hour or so before trying again.
- If Instagram blocks everything, Scout falls back to web search results and says so. Those ideas are weaker.
- Automated reading is against Instagram's terms. Keep it light: a few dozen accounts, a couple of times a day.

## Settings reference (`config.json`)

- `search_folders` / `skip_folders`: where `/find` looks.
- `find_time_limit_seconds`: how long a file search can run.
- `num_ctx`: model memory. Lower it to 2048 if the laptop runs out of RAM.
- `posts_per_account`, `posts_per_hashtag`, `top_posts_to_analyze`, `delay_seconds`: how much Instagram data to pull, and how gently.
