"""End-to-end test harness (OPTIONAL): real servers, real TypeScript client, real Chromium browser.

Prerequisites (once):   pip install playwright && playwright install chromium   then   cd frontend && npm ci
Usage (from project root, virtual environment active):   python e2e/run_e2e.py
Writes screenshots to data/e2e/. Uses only disposable databases and feeds: never touches your data.
"""
import os, pathlib, re, sqlite3, subprocess, sys, tempfile, time, urllib.request

from playwright.sync_api import expect, sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
E2E = ROOT / "e2e"
FEED_PORT, APP1, APP2 = 8772, 8771, 8773
FEED, BASE = f"http://127.0.0.1:{FEED_PORT}", f"http://127.0.0.1:{APP2}"
SHOTS = ROOT / "data" / "e2e"
procs: list[subprocess.Popen] = []
log_handles: list = []
DUP_TITLE = "Historic agreement signed between two neighboring countries this morning"


def start(name, *cmd):
    log_file = (pathlib.Path(tempfile.gettempdir()) / f"daily-e2e-{name}.log").open("w", encoding="utf-8")
    log_handles.append(log_file)
    process = subprocess.Popen(cmd, stdout=log_file, stderr=subprocess.STDOUT)
    procs.append(process)
    return process


def wait_http(url, timeout=25):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            urllib.request.urlopen(url, timeout=2)
            return
        except Exception:
            time.sleep(0.3)
    raise RuntimeError(f"{url} is not responding")


def step(message):
    print(f"  ✓ {message}", flush=True)


def browser_flows(tmp):
    db2 = tmp / "browser.db"
    start("app2", sys.executable, str(E2E / "serve_app.py"), str(db2), str(APP2))
    wait_http(f"{BASE}/api/health")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--no-sandbox"])
        errors: list[str] = []

        def watch(page):
            page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type in ("error", "warning") else None)
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            # ERR_ABORTED = request intentionally cancelled by the UI (switching article, filter, or page):
            # not a failure. Any other network error is still reported.
            page.on("requestfailed", lambda r: errors.append(f"requestfailed: {r.url} {r.failure}") if "ERR_ABORTED" not in str(r.failure) else None)

        # ------------------------------------------------------------------ desktop, light theme
        context = browser.new_context(viewport={"width": 1400, "height": 900}, color_scheme="light", locale="en-US")
        page = context.new_page()
        page.set_default_timeout(15000)
        watch(page)
        try:
            response = page.goto(BASE)
            csp = response.headers.get("content-security-policy", "")
            assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp, csp
            step("interface served with its Content Security Policy (CSP)")
            expect(page.get_by_text("No sources yet")).to_be_visible()
            page.screenshot(path=SHOTS / "01-empty.png")
            step("first launch: empty state guiding the user")

            page.get_by_role("link", name="Manage sources").click()
            page.get_by_label("New folder name").fill("Science")
            page.get_by_role("button", name="Create").click()
            expect(page.get_by_label("Folder name Science")).to_be_visible()

            def add_source(url, folder=None):
                page.get_by_label("Feed or website URL").fill(url)
                page.get_by_role("button", name="Preview").click()
                panel = page.get_by_label("Feed preview")
                expect(panel).to_be_visible()
                if folder:
                    panel.get_by_label("Folder").select_option(label=folder)
                panel.get_by_role("button", name="Add this source").click()
                expect(page.get_by_text(re.compile("added: fetching articles")).first).to_be_visible()

            add_source(f"{FEED}/a.xml")
            nav = page.get_by_role("navigation", name="Sources")
            expect(nav.get_by_role("link", name=re.compile("Feed A")).get_by_text("15", exact=True)).to_be_visible()
            add_source(f"{FEED}/b.xml", folder="Science")
            expect(nav.get_by_role("link", name=re.compile("Feed B")).get_by_text("9", exact=True)).to_be_visible()
            expect(nav.get_by_role("link", name=re.compile("Feed A")).get_by_text("14", exact=True)).to_be_visible()
            step("two sources added from the UI (preview -> add -> auto-fetch); A drops from 15 to 14 when B brings a newer copy of the same topic")
            page.screenshot(path=SHOTS / "02-sources.png")

            page.get_by_role("link", name=re.compile("^FEED")).click()
            items = page.get_by_role("list", name="Articles").get_by_role("listitem")
            expect(items).to_have_count(23)                           # 14 + 8 + 1 shared topic (older duplicate hidden)
            first = items.first
            expect(first).to_contain_text(DUP_TITLE)
            expect(first).to_contain_text("1 similar article")
            step('list: 23 articles, duplicate hidden, "1 similar article" badge on the newest')

            first.get_by_role("button").click()
            expect(page.get_by_role("heading", level=1, name=DUP_TITLE)).to_be_visible()
            same = page.get_by_role("region", name="Same topic")
            expect(same.get_by_role("link")).to_have_attribute("href", f"{FEED}/article/dup-a")
            expect(first.get_by_role("img", name="unread")).to_have_count(1)        # selecting does not mark as read
            step("reader: same topic listed; selecting does NOT mark the article as read")

            # keyboard shortcuts
            page.keyboard.press("j")
            expect(page.get_by_role("heading", level=1).nth(1)).not_to_have_text(DUP_TITLE)
            page.keyboard.press("k")
            expect(page.get_by_role("heading", level=1, name=DUP_TITLE)).to_be_visible()
            with context.expect_page() as popup_info:
                page.keyboard.press("o")
            popup = popup_info.value
            assert popup.url.startswith(f"{FEED}/article/"), popup.url
            popup.close()
            expect(first.get_by_role("img", name="unread")).to_have_count(0)
            step('shortcuts j / k; "o" opens the original in a new tab and marks the article as read')

            # accent-insensitive search, shareable URL
            search = page.get_by_role("searchbox", name="Search articles")
            search.fill("poincare")
            expect(items).to_have_count(14)
            expect(page).to_have_url(re.compile(r"#/feed\?q=poincare"))
            page.get_by_role("button", name="Unread").click()
            expect(page).to_have_url(re.compile(r"unread=1"))
            step('search "poincare" finds "Poincaré" (14 results), "Unread" filter reflected in URL')
            search.fill("number 0")
            expect(items).to_have_count(2)                            # title of A0 + description of B0: search covers both
            items.filter(has_text="Neutron star: Poincaré discovery number 0").get_by_role("button").click()
            expect(page.locator("img.cover")).to_be_visible()
            expect(page.locator("img.cover")).to_have_js_property("naturalWidth", 600)
            page.screenshot(path=SHOTS / "03-reader-light.png")
            step("article image loaded from another origin (allowed by CSP)")

            # favorites
            page.goto(f"{BASE}/#/feed")
            expect(items).to_have_count(23)
            items.nth(3).get_by_role("button").click()
            page.get_by_role("button", name="☆ Add to favorites").click()
            expect(page.get_by_role("complementary").get_by_role("link", name=re.compile("^Favorites")).get_by_text("1", exact=True)).to_be_visible()
            page.get_by_role("complementary").get_by_role("link", name=re.compile("^Favorites")).click()
            expect(items).to_have_count(1)
            step('favorite added, counter at 1, "Favorites" view')

            # mark all as read for one source
            page.get_by_role("navigation", name="Sources").get_by_role("link", name=re.compile("Feed A")).click()
            page.once("dialog", lambda d: d.accept())
            page.get_by_role("button", name="Mark all as read").click()
            expect(page.get_by_text(re.compile("marked as read"))).to_be_visible()
            expect(nav.get_by_role("link", name=re.compile("Feed A")).get_by_text(re.compile("^\\d+$"))).to_have_count(0)
            step('"Mark all as read" on one source: source counter reset to zero')

            # hostile content inserted directly into DB (bypasses server normalization)
            connection = sqlite3.connect(db2)
            cursor = connection.execute(
                "INSERT INTO articles (url_hash, canonical_url, title, description, published_at, image_url) VALUES (?, ?, ?, ?, ?, ?)",
                ("hostile", "javascript:alert(1)", '<img src=x onerror="window.__pwned=1"> Malicious title',
                 "<script>window.__pwned=2</script>Malicious <i>text</i>", time.strftime("%Y-%m-%dT%H:%M:%SZ"), "javascript:alert(2)"),
            )
            connection.execute("INSERT INTO article_sources (article_id, source_id) VALUES (?, 1)", (cursor.lastrowid,))
            connection.commit()
            connection.close()
            page.goto(f"{BASE}/#/feed?q=malicious")
            page.reload()
            items.first.get_by_role("button").click()
            heading = page.get_by_role("heading", level=1, name=re.compile("Malicious title"))
            expect(heading).to_have_text('<img src=x onerror="window.__pwned=1"> Malicious title')
            assert page.evaluate("window.__pwned") is None
            assert page.locator(".reader img").count() == 0 and page.locator(".reader i").count() == 0
            page.get_by_role("button", name="Open article").click()
            expect(page.get_by_text("This article's URL is not valid.")).to_be_visible()
            step("hostile content (HTML, script, javascript:) rendered as text, never executed, never opened")

            # fetch articles (incremental collection)
            page.goto(f"{BASE}/#/feed")
            page.get_by_role("button", name="Fetch articles").click()
            expect(page.get_by_role("status").filter(has_text="Nothing new")).to_be_visible()
            step('"Fetch articles": completed with "Nothing new" (incremental fetch)')

            # URL restored on reload
            page.goto(f"{BASE}/#/feed?unread=1&q=hole")
            page.reload()
            expect(page.get_by_role("button", name="Unread")).to_have_attribute("aria-pressed", "true")
            expect(items).to_have_count(8)
            step("page reload: filters restored from URL")

            # DISCOVER, DAILY (Recap) and Settings (light/dark toggle)
            page.get_by_role("link", name=re.compile("^DISCOVER")).click()
            expect(page.get_by_role("heading", level=1, name="DISCOVER")).to_be_visible()
            page.get_by_role("link", name=re.compile("^DAILY")).click()
            expect(page.get_by_role("heading", level=1, name="DAILY")).to_be_visible()
            page.get_by_role("button", name="Recap").click()
            expect(page.get_by_text("No articles selected for DAILY today.")).to_be_visible()
            page.get_by_role("link", name="Settings").click()
            expect(page.get_by_role("heading", level=1, name="Settings & Editorial Profile")).to_be_visible()
            page.get_by_role("button", name="Switch to dark mode").click()
            assert page.evaluate("document.documentElement.dataset.theme") == "dark"
            page.get_by_role("button", name="Switch to light mode").click()
            assert page.evaluate("document.documentElement.dataset.theme") == "light"
            step("DISCOVER, DAILY (Recap) and Settings (light/dark mode) working")
        except Exception:
            page.screenshot(path=SHOTS / "FAIL-desktop.png")
            print("URL at failure:", page.url)
            raise

        # ------------------------------------------------------------------ dark theme
        dark = browser.new_context(viewport={"width": 1400, "height": 900}, color_scheme="dark", locale="en-US")
        page = dark.new_page()
        page.set_default_timeout(15000)
        watch(page)
        page.goto(f"{BASE}/#/feed")
        expect(page.get_by_role("list", name="Articles").get_by_role("listitem").first).to_be_visible()
        page.get_by_role("list", name="Articles").get_by_role("listitem").nth(2).get_by_role("button").click()
        page.screenshot(path=SHOTS / "04-reader-dark.png")
        step("dark theme")

        # ------------------------------------------------------------------ mobile
        mobile = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True, color_scheme="light", locale="en-US")
        page = mobile.new_page()
        page.set_default_timeout(15000)
        watch(page)
        try:
            page.goto(f"{BASE}/#/feed")
            expect(page.get_by_role("list", name="Articles").get_by_role("listitem").first).to_be_visible()
            page.screenshot(path=SHOTS / "05-mobile-list.png")
            page.get_by_role("button", name="Open menu").click()
            expect(page.get_by_role("complementary")).to_have_attribute("data-open", "true")
            page.wait_for_timeout(400)
            page.screenshot(path=SHOTS / "06-mobile-menu.png")
            page.get_by_role("navigation", name="Sources").get_by_role("link", name=re.compile("Feed B")).click()
            expect(page.get_by_role("complementary")).to_have_attribute("data-open", "false")
            page.get_by_role("list", name="Articles").get_by_role("listitem").first.get_by_role("button").click()
            expect(page.get_by_role("button", name="← Back to list")).to_be_visible()
            page.screenshot(path=SHOTS / "07-mobile-reader.png")
            page.get_by_role("button", name="← Back to list").click()
            expect(page.get_by_role("button", name="← Back to list")).not_to_be_visible()
            page.goto(f"{BASE}/#/sources")
            expect(page.get_by_role("heading", level=1, name="Manage sources")).to_be_visible()
            page.screenshot(path=SHOTS / "08-mobile-sources.png")
            overflow = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            if overflow > 1:
                culprits = page.evaluate("""() => [...document.querySelectorAll('body *')].filter(e => e.getBoundingClientRect().right > window.innerWidth + 1)
                    .slice(0, 8).map(e => e.tagName + '.' + e.className + ' right=' + Math.round(e.getBoundingClientRect().right))""")
                raise AssertionError(f"horizontal overflow of {overflow}px on mobile: {culprits}")
            step("mobile: list, drawer menu, full-screen reader + back, sources page with no horizontal overflow")
        except Exception:
            page.screenshot(path=SHOTS / "FAIL-mobile.png")
            print("URL at failure:", page.url)
            raise

        browser.close()
        print("\nConsole / network / CSP errors:", errors or "none")
        assert not errors, errors


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    for old in SHOTS.glob("*.png"):
        old.unlink()
    status = 1
    with tempfile.TemporaryDirectory() as directory:
        tmp = pathlib.Path(directory)
        try:
            start("feeds", sys.executable, str(E2E / "feed_server.py"), str(FEED_PORT))
            wait_http(f"{FEED}/a.xml")

            print("== TypeScript client against real API ==")
            start("app1", sys.executable, str(E2E / "serve_app.py"), str(tmp / "integration.db"), str(APP1))
            wait_http(f"http://127.0.0.1:{APP1}/api/health")
            environment = {**os.environ,
                           "DAILY_API_URL": f"http://127.0.0.1:{APP1}", "DAILY_TEST_FEED_URL": f"{FEED}/c.xml"}
            result = subprocess.run(["npx", "vitest", "run", "tests/integration.test.ts"], cwd=ROOT / "frontend",
                                    env=environment, capture_output=True, text=True, timeout=120)
            text = re.sub(r"\x1b\[[0-9;]*m", "", result.stdout + result.stderr)
            print("\n".join(line for line in text.splitlines() if re.search(r"✓|×|Tests |Error|expected|FAIL", line)))
            assert result.returncode == 0, "integration test failed"

            print("\n== UI in Chromium ==")
            browser_flows(tmp)
            print("\nALL PASSED")
            status = 0
        finally:
            for process in procs:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            for handle in log_handles:
                handle.close()
            procs.clear()
            log_handles.clear()
    sys.exit(status)


if __name__ == "__main__":
    main()
