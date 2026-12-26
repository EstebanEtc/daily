# Contributing to DAILY

Thank you for contributing! DAILY is a local-first RSS aggregator built with Python/FastAPI, SQLite, Ollama, and React/TypeScript.

## Development Setup

Prerequisites: **macOS or Linux**, **Python 3.12+**, **Node 22.12+**, and optionally **Ollama**.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

cd frontend && npm ci && cd ..
```

To use personal overrides (model, thresholds, iCloud folder) without modifying tracked defaults, copy `config/settings.local.toml.example` to `config/settings.local.toml` (gitignored).

## Branch & PR Workflow

1. Create a short-lived feature or fix branch from `main`.
2. Keep changes minimal, focused, and written in clear English (code, comments, docstrings, UI text, and docs).
3. Respect repository conventions:
   - Do not add inline `style={...}` or inline `<script>` in `frontend/` (strict CSP).
   - Never edit already-applied SQL migrations (`0001_initial.sql`, `0002_collection.sql`, `0003_evaluation.sql`); add a new numbered migration instead.
   - Keep `backend/app/api/models.py` and `frontend/src/api/types.ts` aligned whenever changing API payloads (`test_frontend_contract.py` verifies this automatically).
4. Open a pull request against `main` describing the change and how you tested it.

## Verification Before Opening a PR

Run both backend and frontend checks (no network or Ollama required):

```bash
pytest
cd frontend && npm test && npm run build
```

For frontend UI or routing changes, you can also run the optional Chromium E2E harness (see [e2e/README.md](e2e/README.md)):

```bash
python scripts/build_frontend.py
python e2e/run_e2e.py
```
