# End-to-End Test Harness (Optional)

Verifies the application **as it actually runs**: a fake news site (3 RSS feeds), the real backend application,
the real TypeScript client (integration test), and the frontend driven in a real Chromium browser (desktop light/dark, mobile),
with screenshots and console error detection (including Content Security Policy violations).

```bash
pip install playwright && playwright install chromium    # once
cd frontend && npm ci && cd ..                            # once
python scripts/build_frontend.py                          # build frontend/dist (required)
python e2e/run_e2e.py
```

Screenshots are written to `data/e2e/`. This harness only uses disposable databases and feeds.
It is not run by `pytest`: rerun it before shipping frontend changes.
