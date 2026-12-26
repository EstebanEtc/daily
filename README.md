<p align="center">
  <img src="frontend/public/logo.png" width="96" alt="DAILY" />
</p>

# DAILY

[![CI](https://github.com/EstebanEtc/daily/actions/workflows/ci.yml/badge.svg)](https://github.com/EstebanEtc/daily/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Personal RSS aggregator that runs entirely locally: **FEED** (all articles), **DISCOVER** (relevant articles), and **DAILY** (self-contained HTML morning briefing). Editorial selection runs locally via **Ollama**; no data leaves your machine.

Technical documentation: [ARCHITECTURE.md](ARCHITECTURE.md)

## Screenshots

**DAILY briefing (dark mode)**
![DAILY morning briefing in dark mode](screenshots/daily-dark.png)

**Manage sources (light mode)**
![Manage RSS sources in light mode](screenshots/sources-light.png)

**Settings & local AI model (dark mode)**
![Settings, editorial profile, and Ollama model selector](screenshots/settings-dark.png)

## Installation & quick start

Prerequisites:
- **macOS, Linux, or Windows** (cross-process locking uses `fcntl` on POSIX and `msvcrt` on Windows; `scripts/install_launchd.py` automation is macOS-only)
- **Python 3.12+**
- **Node 22.12+** (to build the frontend and run frontend tests)
- **Ollama** (running locally) with a model that supports structured JSON output (`gemma4:e4b` by default — see [Choosing the local AI model](#choosing-the-local-ai-model-ollama))

```bash
git clone https://github.com/EstebanEtc/daily.git
cd daily

python3.12 -m venv .venv          # once
source .venv/bin/activate         # in each new terminal
pip install -r requirements.txt   # runtime only (use requirements-dev.txt for tests/dev)

ollama pull gemma4:e4b            # downloads the default local model (~5 GB)
python scripts/check_env.py       # checks the environment and tests Ollama
python scripts/build_frontend.py  # installs frontend dependencies and builds frontend/dist
python scripts/run.py             # starts the server and opens the browser
```

`python scripts/init_db.py` is optional because `run.py` automatically runs database migrations and seeds initial sources on first launch.

Your browser opens to **http://127.0.0.1:8000**. On first launch, the database is created and the initial sources from `config/sources.toml` are seeded; click **Fetch articles** to collect. Stop with `Ctrl+C`. If port 8000 is in use: `python scripts/run.py --port 8010`.

Before regular use, customize **`config/profile.md`** (your interests for AI scoring) and **`config/sources.toml`** (or manage feeds later from **Manage sources** in the UI).

The app binds only to `127.0.0.1`, rejects cross-site requests, and rejects unexpected `Host` headers. API documentation is available at http://127.0.0.1:8000/docs.

## Choosing the local AI model (Ollama)

DAILY works with any Ollama model supporting structured JSON output (`format` = JSON schema). The default model is **`gemma4:e4b`**, chosen after testing on ~60 articles in French and English (MacBook Air M3, 16 GB RAM):

| Model | Approximate speed | Relevance | Notes |
|---|---|---|---|
| **`gemma4:e4b`** *(default)* | ~2 s / article | Comparable (AUC ≈ 82%; DAILY ≈ 72%) | Always valid JSON, strong prompt-injection resistance; best speed/reliability trade-off on 16 GB RAM |
| `qwen2.5:7b` | ~6–8 s / article | Comparable (~83–88%) | Slower on CPU / integrated GPU |
| `qwen3:8b` | ~6–8 s / article (`think=False`) | Comparable (~83–88%) | Slower on CPU / integrated GPU |

*Note:* **DISCOVER** and **DAILY** decisions are computed by the application from the **numeric scores** returned by the model (and the configured thresholds), never directly from its booleans.

To switch models, pick an installed model directly in **Settings** (`#/settings`) — the change persists to `config/settings.local.toml` and takes effect immediately without restarting — or configure it manually:

```bash
cp config/settings.local.toml.example config/settings.local.toml
ollama pull qwen3:8b   # or any other Ollama model
```

Then set `model` in `config/settings.local.toml`:

```toml
[ollama]
model = "qwen3:8b"
```

To objectively compare multiple models on **your own feeds**, see [Model benchmark](#model-benchmark).

## Usage & keyboard shortcuts

- **FEED** (sidebar): all fetched articles, folders, and sources with unread counts. Advanced search (exact phrases `"black hole"`, exclusions `-podcast`), "Unread", "Favorites", period, category, AI selection, and "Show duplicates" filters.
- **DISCOVER** (`#/discover`): articles selected as relevant, filterable by topic (with counts), selection date, source, period, and search.
- **DAILY** (`#/daily`): frozen morning briefing in 4 sections (*World*, *Physics & Mathematics*, *Scientific Breakthroughs*, *Something Different*). The **Recap** button generates today's issue and a self-contained HTML file (no JavaScript) in `data/archive/`.
- **Manage sources**: add a feed by pasting its URL or the website URL (automatic feed discovery), rename, move between folders, disable, archive (archiving never deletes articles), or import/export subscriptions as **OPML 2.0** (`GET /api/sources/opml` and `POST /api/sources/opml`).
- **Settings** (`#/settings`): light / dark theme, Ollama model selector (lists installed models and applies immediately), editorial profile (`config/profile.md`), DISCOVER/DAILY thresholds (edits saved here apply immediately to existing evaluations), section caps, and export folder (iCloud Drive, Dropbox, Syncthing, or any local/synced folder).

An article is marked **read when you open it** ("Open article" button or `o` key) or manually: selecting it in the list does not mark it read.

| Key | Action |
|---|---|
| `j` / `k` | next / previous article (`j` at the bottom loads more) |
| `m` | mark as read / unread |
| `s` | add to / remove from favorites |
| `o` | open the original article in a new tab (and mark as read) |
| `/` | focus the search box |

## RSS collection & SQLite inspection

```bash
python scripts/check_feeds.py                                    # tests feeds in config/sources.toml without writing to the DB
python scripts/check_feeds.py --url https://example.org/feed.xml # tests a feed URL of your choice
python scripts/collect.py                                        # fetches active sources
```

`collect.py` is idempotent: a known article is never duplicated and an unchanged feed (ETag / Last-Modified) is not downloaded again.

Inspect the database (`sqlite3` is preinstalled on macOS):

```bash
sqlite3 data/daily.db "SELECT s.name, COUNT(*) FROM article_sources a JOIN sources s ON s.id = a.source_id GROUP BY s.name;"
sqlite3 data/daily.db "SELECT published_at, title FROM articles ORDER BY published_at DESC LIMIT 10;"
sqlite3 data/daily.db "SELECT name, last_status, consecutive_failures FROM sources;"
sqlite3 data/daily.db "SELECT * FROM fetch_logs ORDER BY id DESC LIMIT 10;"
sqlite3 data/daily.db "SELECT cluster_id, published_at, title FROM articles WHERE cluster_id IS NOT NULL ORDER BY cluster_id, published_at;"
```

## DISCOVER: AI evaluation & calibration

If `zsh` replies `command not found: #` when pasting a command with a trailing comment, run `setopt interactive_comments` once.

```bash
python scripts/evaluate.py --dry-run   # previews articles to evaluate without calling Ollama
python scripts/evaluate.py             # evaluates recent articles (incremental and interruptible)
```

Quizzes, podcasts, newsletters, and similar noise are filtered out before the model (list in `config/settings.toml`, `[prefilter]` section) and remain visible in FEED.

In the reader, the **"Why this article?"** panel displays the effective decision, scores, and AI rationale, and lets you override *Relevant*, *Important (DAILY)*, or topic, reset to the AI decision, or trigger a re-evaluation.

To calibrate your thresholds from manually labeled articles:

```bash
python scripts/label_articles.py --batch 2
python scripts/calibrate.py --evaluate-labelled
```

Copy the suggested values into `config/settings.local.toml` (`[selection]` section) — or save them in **Settings** (`#/settings`). Changes saved in `#/settings` apply immediately; manual edits to `config/settings.local.toml` apply on the next startup, without re-calling the model.

## DAILY: morning briefing, synced export & automation

```bash
python scripts/generate_daily.py --dry-run  # previews the issue without writing
python scripts/generate_daily.py            # generates the issue and HTML archive in data/archive/
```

### Synced folder export (iCloud Drive, Dropbox, Syncthing, etc.)

Configure `[export] icloud_dir` in `config/settings.local.toml` (or from **Settings**) to point to any synced folder (iCloud Drive, Dropbox, Syncthing, etc.) or local destination. Each **Recap** generation automatically copies today's issue and `index.html` into that folder:

```bash
python scripts/export_daily.py --check   # verifies the configured export path
python scripts/export_daily.py           # syncs all issues + index.html
```

On iPhone (when using iCloud Drive): open **Files** → *iCloud Drive* → *DAILY*, then download `index.html` (or today's issue) for offline reading.

### Daily automation (`launchd` on macOS)

```bash
python scripts/daily_job.py                                       # full manual run (collect + AI + Recap + export)
python scripts/install_launchd.py --install --hour 6 --minute 30  # macOS only: runs every morning at 06:30
```

*Cross-platform note:* `scripts/install_launchd.py` is macOS-only. On Linux or Windows, schedule `python scripts/daily_job.py` with `cron`, systemd timers, or Task Scheduler.

*macOS sleep note:* `launchd` does not wake a sleeping Mac (the job runs on wake instead). To wake a plugged-in Mac before the job: `sudo pmset repeat wakeorpoweron MTWRFSU 06:28:00`.

## Model benchmark

All benchmark files are written under `data/benchmark/` (gitignored); nothing in the main database is modified.

1. **Label ~60 articles** (`n` = not for me, `r` = relevant / DISCOVER, `d` = important / DAILY):
   ```bash
   python scripts/label_articles.py
   ```
2. **Evaluate one or more models** (preferably on AC power):
   ```bash
   python scripts/benchmark_ollama.py --model gemma4:e4b
   python scripts/benchmark_ollama.py --model qwen3:8b
   python scripts/benchmark_ollama.py --model qwen3:8b --scale 3   # 0–3 scale instead of 0–10
   ```
3. **Review your "d" labels if needed** (rescoring without calling the models again):
   ```bash
   python scripts/label_articles.py --review d
   python scripts/benchmark_ollama.py --rescore
   ```
4. **Compare results** (especially **AUC**, which is threshold-independent):
   ```bash
   python scripts/benchmark_ollama.py --compare
   ```

## Personal settings

Copy [config/settings.local.toml.example](config/settings.local.toml.example) to `config/settings.local.toml` (gitignored) to override values from `config/settings.toml` without risking committing your local preferences (Ollama model, thresholds, caps, iCloud path).

## Development & testing

```bash
pip install -r requirements-dev.txt # installs pytest and httpx for backend tests
pytest                              # backend tests (no network or Ollama required)
cd frontend && npm test             # frontend tests (no server or browser required)
cd frontend && npm run dev          # Vite dev server with hot reload: http://localhost:5173
python scripts/build_frontend.py    # builds frontend/dist after editing frontend/src
```

Optional end-to-end check (real browser, screenshots): see [e2e/README.md](e2e/README.md).

## License

This project is distributed under the [MIT](LICENSE) license.
