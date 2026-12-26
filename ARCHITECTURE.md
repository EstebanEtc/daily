# ARCHITECTURE: DAILY

## 1. Overview

Single-user local application with three spaces backed by a single SQLite database:

| Space | Role | Fed by |
|---|---|---|
| FEED | All collected articles (RSS reader) | collection |
| DISCOVER | Relevant articles (first editorial filter) | AI evaluation: `relevant` |
| DAILY | Morning briefing in 4 sections (second, stricter filter) | AI evaluation: `daily` |

```
┌────────────── React Frontend (FEED · DISCOVER · DAILY) ──────────────┐
└───────────────────────────────┬──────────────────────────────────────┘
                                │ HTTP JSON (127.0.0.1 only)
┌───────────────────────────────▼──────────────────────────────────────┐
│ FastAPI API (thin routes, no business logic)                         │
├──────────────────────────────────────────────────────────────────────┤
│ Services: sources · articles · state · selection · journal · runs    │
├───────────────┬───────────────┬───────────────┬──────────────────────┤
│ collector     │ pipeline      │ ai            │ journal / export     │
│ feedparser    │ normalization │ LLMProvider   │ HTML without JS      │
│ cond. GET     │ dedup, prefl. │ → Ollama      │ → iCloud folder      │
├───────────────┴───────────────┴───────────────┴──────────────────────┤
│ DB layer (SQLite, WAL, FTS5): source of truth                        │
└──────────────────────────────────────────────────────────────────────┘
```

In local production mode, FastAPI also serves the built frontend (a single command to run). The Vite dev server is only used during development.

## 2. Directory layout

```
daily/
├── README.md · ARCHITECTURE.md · SECURITY.md · CONTRIBUTING.md · LICENSE
├── pyproject.toml · requirements.txt · requirements-dev.txt
├── .github/
│   ├── dependabot.yml           # weekly pip, npm, and GitHub Actions updates
│   └── workflows/
│       └── ci.yml               # backend (pytest) + frontend (vitest, build) CI
├── config/
│   ├── settings.toml            # default settings (versioned)
│   ├── settings.local.toml.example  # template for personal overrides
│   ├── settings.local.toml      # personal overrides (gitignored): iCloud path, model...
│   ├── categories.toml          # fine-grained topics → DAILY sections
│   ├── sources.toml             # initial sources (database seeding only)
│   ├── profile.md               # user interests (injected into the prompt)
│   └── prompts/                 # versioned prompts (evaluate_v0.md)
├── backend/
│   ├── app/
│   │   ├── core/                # config, timeutil (UTC ISO-8601 timestamps)
│   │   ├── db/                  # connection, migrate, seed, queries, migrations/
│   │   │   └── migrations/      # 0001_initial.sql, 0002_collection.sql,
│   │   │                        # 0003_evaluation.sql, 0004_performance_indexes.sql
│   │   ├── main.py              # FastAPI app factory (create_app)
│   │   ├── api/                 # articles, sources, folders, runs, ai, discover,
│   │   │                        # daily, settings, models, queries (re-export), deps
│   │   ├── collector/           # fetch, parse, normalize, store, discover, opml
│   │   ├── pipeline/            # collect, dedup, runs, manager, daily_job,
│   │   │                        # lock (cross-platform fcntl / msvcrt)
│   │   ├── ai/                  # provider, evaluator, schemas, prompts, ollama, errors
│   │   ├── benchmark/           # sample, runner, metrics, report, traps
│   │   ├── selection/           # evaluate, prefilter, profile, thresholds, calibration, daily
│   │   ├── journal/             # archive, render (JS-free HTML briefing)
│   │   └── export/              # icloud (atomic export to iCloud/Dropbox/Syncthing/etc.)
│   └── tests/
├── frontend/                    # React + Vite + TypeScript:
│   ├── src/                     # api/, hooks/, components/, lib/, App.tsx, styles.css
│   ├── tests/                   # unit, client, app, and integration tests
│   └── dist/                    # built by scripts/build_frontend.py (gitignored)
├── e2e/                         # optional harness: real servers + Chromium browser
├── data/                        # gitignored: daily.db, archive/, benchmark/, e2e/, logs/
└── scripts/
    ├── run.py                   # start local app (auto-migrates/seeds DB)
    ├── build_frontend.py        # npm ci (if needed) + npm run build
    ├── init_db.py               # optional standalone DB migration/category sync
    ├── check_env.py             # verify Python, Node, git, disk, Ollama + JSON test
    ├── check_feeds.py           # probe RSS feeds without touching the DB
    ├── collect.py               # manual feed collection run
    ├── evaluate.py              # incremental AI evaluation run
    ├── generate_daily.py        # generate DAILY snapshot + standalone HTML
    ├── export_daily.py          # sync archived DAILY issues to iCloud folder
    ├── daily_job.py             # full automated pipeline (collect → eval → daily → export)
    ├── install_launchd.py       # macOS launchd agent generator/installer
    ├── label_articles.py        # interactive CLI labeling for benchmark/calibration
    ├── benchmark_ollama.py      # compare Ollama models on labeled samples
    └── calibrate.py             # propose DISCOVER/DAILY thresholds
```

## 3. Data model

Full schema: `backend/app/db/migrations/0001_initial.sql` (plus `0002_collection.sql`, `0003_evaluation.sql`, and `0004_performance_indexes.sql`).

| Table | Role |
|---|---|
| `folders`, `sources` | folders and feeds; "delete" = archive; ETag/Last-Modified for conditional GET |
| `articles` | **one row per article** (unique `url_hash`); original title/description; `title_key` (normalized title), `image_url`; `cluster_id`, `dedup_method`, `dedup_score` |
| `article_sources` | N-N article ↔ source links (an article can come from multiple feeds) |
| `story_clusters` | groups articles on the same topic; the representative is the most recent one |
| `categories` | fine-grained topics → DAILY section (synced from `config/categories.toml`) |
| `ai_evaluations` | evaluation history (model, prompt, scores, `reason`, raw response, `is_current`) |
| `article_overrides` | manual user decisions (override the AI, never overwritten) |
| `article_state` | read/unread, favorites |
| `daily_issues`, `daily_issue_items` | generated briefings; frozen snapshot of each issue |
| `pipeline_runs`, `fetch_logs` | history of runs and per-feed fetches |
| `editorial_profiles` | versioned user interests injected into the prompt |
| `articles_fts` | full-text search (FTS5, accent- and case-insensitive) |

Views: `v_article_representative` (most recently published per topic), `v_article_effective` (manual override if present, otherwise AI; a DAILY article is always relevant).

## 4. Pipeline

1. RSS collection (conditional GET, timeouts, per-feed errors without blocking others)
2. Normalization (canonical URL without tracking params, UTC dates, cleaned text)
3. Deduplication: canonical URL, normalized exact title, and title similarity (`SequenceMatcher`)
4. Deterministic prefilter (freshness window and title-pattern exclusions)
5. Ollama evaluation of representative articles (validated structured JSON)
6. Compute `relevant` and `daily` (scores + thresholds) and assign category
7. Store in SQLite
8. Generate DAILY issue (snapshot) then HTML
9. iCloud export and archive index update

## 5. Decision log

| Date | Decision |
|---|---|
| 2026-11-22 | Stack approved: Python, FastAPI, feedparser, SQLite, Ollama, React + Vite (TypeScript) |
| 2026-11-22 | **arXiv dropped** (volume too high for a local model; preprints are rarely "important") |
| 2026-11-22 | **Duplicates: keep the latest published**; others stay in DB, hidden by default in FEED |
| 2026-11-22 | **Original language preserved**: titles and excerpts are never translated; only `reason` is generated in English |
| 2026-11-22 | Single shared "read" state across FEED, DISCOVER, and DAILY |
| 2026-11-22 | JavaScript-free HTML briefing (iOS Files preview is unreliable with JS), confirmed on iPhone in phase 6 |
| 2026-11-22 | Taxonomy: fine-grained topics mapped to the 4 sections (`config/categories.toml`) |
| 2026-11-22 | Full-text extraction disabled by default, on demand for edge cases |
| 2026-11-22 | Deleting a source = archiving it; its articles stay in FEED |
| 2026-11-22 | Environment: 16 GB RAM, Python 3.12 (Homebrew), Node 22, Ollama 0.40, `qwen2.5:7b` for initial tests |
| 2026-11-22 | Project in `~/Developer/daily` (not in Documents/Desktop, which are synced by iCloud) |
| 2026-11-22 | Collection: `httpx` fetches, `feedparser` parses; HTML stripped from descriptions (text kept intact); `image_url` preserved when provided by the feed |
| 2026-11-22 | Exact-title clustering: ≥ 4 words and ≤ 72 h apart (configurable); title similarity arrives in phase 4 |
| 2026-11-22 | `sources.toml` only seeds the database; ongoing source management happens in the UI |
| 2026-11-22 | Phase 2b: candidate models `qwen2.5:7b`, `qwen3:8b`, `gemma4:e4b`, pulled one at a time (limited disk) |
| 2026-11-22 | `pydantic` added: strict validation of model responses |
| 2026-11-22 | Descriptions cleaned (feed boilerplate prefixes/suffixes stripped) for the model only; displayed text unchanged |
| 2026-11-22 | **Chosen model: `gemma4:e4b`** (≈ 2 s/article, valid JSON 60/60, prompt-injection traps 2/2 on both scales); qwen2.5:7b dropped (slowest, missed a trap on 0–3); qwen3:8b kept as fallback |
| 2026-11-22 | Initial reference labels too generous (18 "d" out of 60): reviewed "d" labels with strict criteria, measured by AUC, used scores rather than model booleans |
| 2026-11-22 | Phase 3 in two steps: 3a (API, testable in `/docs`) then 3b (UI). `fastapi` and `uvicorn` added; `httpx2` in dev (Starlette test client) |
| 2026-11-22 | Phase 3b shipped: frontend without UI or routing libraries; articles marked read on open or manually; 50 articles per page; j/k/m/s/o shortcuts; category filter deferred to phase 4 |
| 2026-11-22 | Local security: listens on 127.0.0.1, checks `Host` header, no CORS, JSON required |
| 2026-11-22 | UI served with strict CSP (no inline scripts or styles, connections restricted to same origin, no framing); feed content rendered as plain text |
| 2026-11-22 | Frontend built into `frontend/dist` (gitignored) via `python scripts/build_frontend.py` using `package-lock.json` (`npm ci`) |
| 2026-11-22 | API ↔ frontend contract verified automatically (`test_frontend_contract.py`); end-to-end test in a real browser (`e2e/`) |
| 2026-11-22 | Adding a source: non-mutating preview, automatic feed discovery from a website URL |
| 2026-11-22 | Phase 4 in two steps: 4a engine (shipped), 4b DISCOVER UI. 7-day freshness window, 300-article cap per run, evaluation triggered with fetch when Ollama responds, cancellable, ≈ 10 min for ≈ 300 articles |
| 2026-11-22 | Decisions computed from scores and thresholds (never model booleans), recomputed over existing evaluations when a threshold changes; `importance` recorded before DAILY (phase 5) |
| 2026-11-22 | Evaluation staleness: model, prompt (name + text hash), profile (versioned in DB), or text corrected by source (`input_hash`); a failure never overwrites a good evaluation; given up after 3 identical failures; circuit breaker on consecutive technical errors |
| 2026-11-22 | Deterministic prefilter (quiz, podcast, newsletter, webinar, job offer, horoscope, crossword, live, morning briefing): skips without deleting, visible reason, rules editable and applied in both directions |
| 2026-11-22 | Calibration: DAILY volume is a cap, never a target; suggested threshold = stricter of cap and label quality (midpoint of best-F1 plateau); batch 2 labels for verification |
| 2026-11-22 | DAILY thresholds calibrated on real feed score distribution (aiming for ≈ 10–15 articles/day per section caps), labels only verifying ranking |
| 2026-11-22 | Two score scales compared (0–10 and 0–3); final thresholds drawn from benchmark. Reference set: ~60 user-labeled articles; prompt-injection trap articles |
| 2026-12-05 | Phase 4b shipped: DISCOVER UI (topics, history by day, source, filters), category filter in FEED, "Why this article?" panel (scores, rationale, prefilter, manual overrides, re-evaluation), Ollama status and "Fetch articles" linked to evaluation + cancel; `GET /api/categories` route added (single source of truth from SQLite) |
| 2026-12-05 | Phase 5 shipped: DAILY selection (soft caps, non-repeat window `daily_repeat_window_days`, never creates an empty issue), frozen snapshots (`daily_issues` / `daily_issue_items`), JS-free standalone HTML briefing generated with stdlib Python (`html.escape`, no new dependency) in `data/archive/` with `index.html`, `/api/daily/*` API, `scripts/generate_daily.py`, and DAILY page ("Recap" button; collect button renamed "Fetch articles") |
| 2026-12-08 | Phase 6 shipped: configurable iCloud export (`backend/app/export/icloud.py`, atomic copy of issue and `index.html` to `[export] icloud_dir`), auto-export after **Recap**, `POST /api/daily/issues/{id}/export` route, **Export to iCloud** button, and `scripts/export_daily.py` |
| 2026-12-08 | Phase 7 shipped: advanced FTS5 search (`"..."`, `-word`) and AI selection filter in FEED, Settings page (`#/settings`, `GET`/`PUT /api/settings` writing `config/profile.md` and `config/settings.local.toml`), daily job (`scripts/daily_job.py`), and `launchd` agent (`scripts/install_launchd.py`) |
| 2026-12-10 | Audit fixes: CSRF protection (`Origin`/`Sec-Fetch-Site`/`Referer`), SSRF guard (`is_public_url`) and bounded streaming in `fetch_feed`, title-similarity deduplication (`SequenceMatcher`), shared cross-process lock (`PipelineFileLock`) + network wait on wake, idempotent `scripts/run.py`, `Cache-Control: no-cache` on `index.html`, Cream & Petrol palette with light/dark toggle |
| 2026-12-26 | Enhancements: OPML 2.0 import/export (`collector/opml.py`, `/api/sources/opml`) with normalized `url_key` deduplication, Ollama model selector in Settings (live provider update), cross-platform `PipelineFileLock` (POSIX `fcntl` + Windows `msvcrt`), shared SQL queries moved to `db/queries.py` (with `api/queries.py` re-export) |

**Open decision:** additional sources for SCIENTIFIC BREAKTHROUGHS and SOMETHING DIFFERENT (no dedicated archaeology/history/culture source yet). To be decided later (manual addition supported).

## 6. Initial sources (tested in phase 2)

Guardian World · BBC World · Le Monde International · Quanta Magazine · Nature · Physics World ·
APS Physics (`https://feeds.aps.org/rss/recent/physics.xml`) · ScienceDaily.
Each feed is tested (`scripts/check_feeds.py`) before integration.

## 7. Development plan

| Phase | Scope | Testable deliverable |
|---|---|---|
| 1 | Foundation: schema, config, categories, scripts, tests, docs | `pytest` passes, DB created, Ollama reachable |
| 2 | Collection: feedparser, conditional GET, normalization, canonical URL, dedup (URL + title), per-source logging, `check_feeds.py` | DB populates with 3–4 sources |
| 2b | Ollama benchmark: ~100 articles, time per article, valid JSON, comparing 2–3 models | speed and quality report |
| 3 | FEED: API + React (list, filters, read/unread, favorites, search, source & folder management) | usable RSS reader |
| 4a | Incremental evaluation engine: `LLMProvider`, prefilter, staleness, circuit breaker, cancellation, API (AI, DISCOVER, manual overrides), `evaluate.py`, `calibrate.py`, label batches | evaluated articles and thresholds calibrated on live feeds |
| 4b | UI: DISCOVER page (by topic, history), category filter in FEED, "Why this article?", manual overrides, Fetch with evaluation, Ollama status | usable DISCOVER |
| 5 | DAILY: second filter, 4 sections, issue snapshots, JS-free HTML, archives | generated and archived HTML briefing |
| 6 | Configurable iCloud export, archive index, iPhone testing (Files preview, offline) | briefing read on iPhone with Mac turned off |
| 7 | Advanced search, editorial profile, performance, automation (launchd, scheduled wake) | automatic daily run |

## 8. Incremental collection

State tracked **article by article** (not by last-run timestamp): an interrupted collection resumes without losing anything.

| Case (100-article feed) | DB writes |
|---|---|
| First fetch | 1,018 rows |
| Same feed, re-run | 4 rows (log and source status); no article rewritten |
| 2 new articles + 1 corrected title | 29 rows (including search index) |
| Server with ETag, unchanged feed | 304 response: nothing downloaded or parsed |

Limits: without ETag, the feed is re-read and every entry compared (≈ 17 ms for 100 entries); only the first 100 entries of a feed are read (`max_articles_per_feed`). AI evaluation follows the same logic (articles without a current evaluation, representatives, recent), re-evaluating when the model, prompt, or profile changes, **or when the title/description was corrected** (hash of evaluated text in `ai_evaluations.input_hash`).

## 9. Incremental evaluation (DISCOVER)

Same principle as collection: state is tracked **article by article** (never by last-run timestamp), so an interrupted run (Ctrl+C, Ollama outage, app shutdown) resumes exactly where it left off.

| An article is evaluated if... | Otherwise |
|---|---|
| it is recent (freshness window), the representative of its topic, and not rejected by the prefilter | it stays in FEED, never lost |
| and has no up-to-date evaluation: new, corrected text (`input_hash`), or changed model / prompt / profile | nothing is called: zero model calls |

Data model added (migration 0003): `ai_evaluations.input_hash`, `pipeline_runs.articles_to_evaluate` and `note`, and view `v_article_effective` v2 (manual override > AI; "not relevant" also removes from DAILY; `evaluated_at` and `override_updated_at` columns for selection history).

Run pipeline: collection (optional) → prefilter → thresholds → article-by-article evaluation (progress written to `pipeline_runs`) → finalize. After a successful collection, an unavailable evaluation is recorded as a note, not a failure.
