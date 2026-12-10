"""Banc d'essai de bout en bout (OPTIONNEL) : vrais serveurs, vrai client TypeScript, vrai navigateur Chromium.

Prérequis (une fois) :   pip install playwright && playwright install chromium   puis   cd frontend && npm ci
Lancement (depuis la racine, environnement virtuel actif) :   python e2e/run_e2e.py
Écrit des captures d'écran dans data/e2e/. N'utilise que des bases et des flux jetables : ne touche pas à vos données.
"""
import os, pathlib, re, sqlite3, subprocess, sys, tempfile, time, urllib.request

from playwright.sync_api import expect, sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
E2E = ROOT / "e2e"
FEED_PORT, APP1, APP2 = 8772, 8771, 8773
FEED, BASE = f"http://127.0.0.1:{FEED_PORT}", f"http://127.0.0.1:{APP2}"
SHOTS = ROOT / "data" / "e2e"
procs: list[subprocess.Popen] = []
DUP_TITLE = "Accord historique signé entre deux pays voisins ce matin"


def start(name, *cmd):
    process = subprocess.Popen(cmd, stdout=open(pathlib.Path(tempfile.gettempdir()) / f"daily-e2e-{name}.log", "w"), stderr=subprocess.STDOUT)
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
    raise RuntimeError(f"{url} ne répond pas")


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
            # ERR_ABORTED = requête annulée volontairement par l'interface (changement d'article, de filtre ou de page) :
            # ce n'est pas une panne. Toute autre erreur réseau reste signalée.
            page.on("requestfailed", lambda r: errors.append(f"requestfailed: {r.url} {r.failure}") if "ERR_ABORTED" not in str(r.failure) else None)

        # ------------------------------------------------------------------ bureau, thème clair
        context = browser.new_context(viewport={"width": 1400, "height": 900}, color_scheme="light", locale="fr-FR")
        page = context.new_page()
        page.set_default_timeout(15000)
        watch(page)
        try:
            response = page.goto(BASE)
            csp = response.headers.get("content-security-policy", "")
            assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp, csp
            step("interface servie avec sa politique de sécurité (CSP)")
            expect(page.get_by_text("Aucune source pour l'instant")).to_be_visible()
            page.screenshot(path=SHOTS / "01-vide.png")
            step("premier lancement : état vide qui guide l'utilisateur")

            page.get_by_role("link", name="Gérer les sources").click()
            page.get_by_label("Nom du nouveau dossier").fill("Sciences")
            page.get_by_role("button", name="Créer").click()
            expect(page.get_by_label("Nom du dossier Sciences")).to_be_visible()

            def add_source(url, folder=None):
                page.get_by_label("Adresse du flux ou du site").fill(url)
                page.get_by_role("button", name="Aperçu").click()
                panel = page.get_by_label("Aperçu du flux")
                expect(panel).to_be_visible()
                if folder:
                    panel.get_by_label("Dossier").select_option(label=folder)
                panel.get_by_role("button", name="Ajouter cette source").click()
                expect(page.get_by_text(re.compile("ajoutée : collecte en cours")).first).to_be_visible()

            add_source(f"{FEED}/a.xml")
            nav = page.get_by_role("navigation", name="Sources")
            expect(nav.get_by_role("link", name=re.compile("Flux A")).get_by_text("15", exact=True)).to_be_visible()
            add_source(f"{FEED}/b.xml", folder="Sciences")
            expect(nav.get_by_role("link", name=re.compile("Flux B")).get_by_text("9", exact=True)).to_be_visible()
            expect(nav.get_by_role("link", name=re.compile("Flux A")).get_by_text("14", exact=True)).to_be_visible()
            step("deux sources ajoutées depuis l'interface (aperçu → ajout → collecte automatique) ; A passe de 15 à 14 quand B apporte le même sujet plus récent")
            page.screenshot(path=SHOTS / "02-sources.png")

            page.get_by_role("link", name=re.compile("^FEED")).click()
            items = page.get_by_role("list", name="Articles").get_by_role("listitem")
            expect(items).to_have_count(23)                           # 14 + 8 + 1 sujet commun (l'ancien doublon est masqué)
            first = items.first
            expect(first).to_contain_text(DUP_TITLE)
            expect(first).to_contain_text("1 article similaire")
            step("liste : 23 articles, doublon masqué, badge « 1 article similaire » sur le plus récent")

            first.get_by_role("button").click()
            expect(page.get_by_role("heading", level=1, name=DUP_TITLE)).to_be_visible()
            same = page.get_by_role("region", name="Même sujet")
            expect(same.get_by_role("link")).to_have_attribute("href", f"{FEED}/article/dup-a")
            expect(first.get_by_role("img", name="non lu")).to_have_count(1)        # sélectionner ne marque pas comme lu
            step("lecteur : même sujet listé ; la sélection ne marque PAS l'article comme lu")

            # raccourcis clavier
            page.keyboard.press("j")
            expect(page.get_by_role("heading", level=1).nth(1)).not_to_have_text(DUP_TITLE)
            page.keyboard.press("k")
            expect(page.get_by_role("heading", level=1, name=DUP_TITLE)).to_be_visible()
            with context.expect_page() as popup_info:
                page.keyboard.press("o")
            popup = popup_info.value
            assert popup.url.startswith(f"{FEED}/article/"), popup.url
            popup.close()
            expect(first.get_by_role("img", name="non lu")).to_have_count(0)
            step("raccourcis j / k ; « o » ouvre l'original dans un nouvel onglet et marque l'article comme lu")

            # recherche sans accents, adresse partageable
            search = page.get_by_role("searchbox", name="Rechercher dans les articles")
            search.fill("etoile")
            expect(items).to_have_count(14)
            expect(page).to_have_url(re.compile(r"#/feed\?q=etoile"))
            page.get_by_role("button", name="Non lus").click()
            expect(page).to_have_url(re.compile(r"unread=1"))
            step("recherche « etoile » trouve « Étoile » (14 résultats), filtre « Non lus » dans l'adresse")
            search.fill("numéro 0")
            expect(items).to_have_count(2)                            # titre de A0 + description de B0 : la recherche couvre les deux
            items.filter(has_text="Étoile à neutrons : découverte numéro 0").get_by_role("button").click()
            expect(page.locator("img.cover")).to_be_visible()
            expect(page.locator("img.cover")).to_have_js_property("naturalWidth", 600)
            page.screenshot(path=SHOTS / "03-lecteur-clair.png")
            step("image de l'article chargée depuis un autre site (autorisée par la CSP)")

            # favoris
            page.goto(f"{BASE}/#/feed")
            expect(items).to_have_count(23)
            items.nth(3).get_by_role("button").click()
            page.get_by_role("button", name="☆ Ajouter aux favoris").click()
            expect(page.get_by_role("complementary").get_by_role("link", name=re.compile("^Favoris")).get_by_text("1", exact=True)).to_be_visible()
            page.get_by_role("complementary").get_by_role("link", name=re.compile("^Favoris")).click()
            expect(items).to_have_count(1)
            step("favori ajouté, compteur à 1, vue « Favoris »")

            # tout marquer comme lu pour une source
            page.get_by_role("navigation", name="Sources").get_by_role("link", name=re.compile("Flux A")).click()
            page.once("dialog", lambda d: d.accept())
            page.get_by_role("button", name="Tout marquer comme lu").click()
            expect(page.get_by_text(re.compile("marqués? comme lus?"))).to_be_visible()
            expect(nav.get_by_role("link", name=re.compile("Flux A")).get_by_text(re.compile("^\\d+$"))).to_have_count(0)
            step("« Tout marquer comme lu » sur une source : compteur de la source remis à zéro")

            # contenu piégé directement en base (contourne la normalisation du serveur)
            connection = sqlite3.connect(db2)
            cursor = connection.execute(
                "INSERT INTO articles (url_hash, canonical_url, title, description, published_at, image_url) VALUES (?, ?, ?, ?, ?, ?)",
                ("hostile", "javascript:alert(1)", '<img src=x onerror="window.__pwned=1"> Titre piégé',
                 "<script>window.__pwned=2</script>Texte <i>piégé</i>", time.strftime("%Y-%m-%dT%H:%M:%SZ"), "javascript:alert(2)"),
            )
            connection.execute("INSERT INTO article_sources (article_id, source_id) VALUES (?, 1)", (cursor.lastrowid,))
            connection.commit()
            connection.close()
            page.goto(f"{BASE}/#/feed?q=piégé")
            page.reload()
            items.first.get_by_role("button").click()
            heading = page.get_by_role("heading", level=1, name=re.compile("Titre piégé"))
            expect(heading).to_have_text('<img src=x onerror="window.__pwned=1"> Titre piégé')
            assert page.evaluate("window.__pwned") is None
            assert page.locator(".reader img").count() == 0 and page.locator(".reader i").count() == 0
            page.get_by_role("button", name="Ouvrir l'article").click()
            expect(page.get_by_text("L'adresse de cet article n'est pas valide.")).to_be_visible()
            step("contenu hostile (HTML, script, javascript:) affiché comme du texte, jamais exécuté, jamais ouvert")

            # recherche d'articles (collecte incrémentale)
            page.goto(f"{BASE}/#/feed")
            page.get_by_role("button", name="Recherche d'articles").click()
            expect(page.get_by_role("button", name=re.compile("Recherche…"))).to_be_visible()
            expect(page.get_by_role("status").filter(has_text="Rien de nouveau")).to_be_visible()
            step("« Recherche d'articles » : progression puis « Rien de nouveau » (collecte incrémentale)")

            # adresse restaurée au rechargement
            page.goto(f"{BASE}/#/feed?unread=1&q=trou")
            page.reload()
            expect(page.get_by_role("button", name="Non lus")).to_have_attribute("aria-pressed", "true")
            expect(items).to_have_count(8)
            step("rechargement de la page : filtres restaurés depuis l'adresse")

            # DISCOVER, DAILY (Récap) et Réglages (bascule clair/obscur)
            page.get_by_role("link", name=re.compile("^DISCOVER")).click()
            expect(page.get_by_role("heading", level=1, name="DISCOVER")).to_be_visible()
            page.get_by_role("link", name=re.compile("^DAILY")).click()
            expect(page.get_by_role("heading", level=1, name="DAILY")).to_be_visible()
            page.get_by_role("button", name="Récap").click()
            expect(page.get_by_text("Aucun article retenu pour DAILY aujourd'hui.")).to_be_visible()
            page.get_by_role("link", name="Réglages et profil").click()
            expect(page.get_by_role("heading", level=1, name="Réglages et profil éditorial")).to_be_visible()
            page.get_by_role("button", name="Passer en mode obscur").click()
            assert page.evaluate("document.documentElement.dataset.theme") == "dark"
            page.get_by_role("button", name="Passer en mode clair").click()
            assert page.evaluate("document.documentElement.dataset.theme") == "light"
            step("DISCOVER, DAILY (Récap) et Réglages (mode clair/obscur) fonctionnels")
        except Exception:
            page.screenshot(path=SHOTS / "FAIL-desktop.png")
            print("URL au moment de l'échec :", page.url)
            raise

        # ------------------------------------------------------------------ thème sombre
        dark = browser.new_context(viewport={"width": 1400, "height": 900}, color_scheme="dark", locale="fr-FR")
        page = dark.new_page()
        page.set_default_timeout(15000)
        watch(page)
        page.goto(f"{BASE}/#/feed")
        expect(page.get_by_role("list", name="Articles").get_by_role("listitem").first).to_be_visible()
        page.get_by_role("list", name="Articles").get_by_role("listitem").nth(2).get_by_role("button").click()
        page.screenshot(path=SHOTS / "04-lecteur-sombre.png")
        step("thème sombre")

        # ------------------------------------------------------------------ mobile
        mobile = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True, color_scheme="light", locale="fr-FR")
        page = mobile.new_page()
        page.set_default_timeout(15000)
        watch(page)
        try:
            page.goto(f"{BASE}/#/feed")
            expect(page.get_by_role("list", name="Articles").get_by_role("listitem").first).to_be_visible()
            page.screenshot(path=SHOTS / "05-mobile-liste.png")
            page.get_by_role("button", name="Ouvrir le menu").click()
            expect(page.get_by_role("complementary")).to_have_attribute("data-open", "true")
            page.wait_for_timeout(400)
            page.screenshot(path=SHOTS / "06-mobile-menu.png")
            page.get_by_role("navigation", name="Sources").get_by_role("link", name=re.compile("Flux B")).click()
            expect(page.get_by_role("complementary")).to_have_attribute("data-open", "false")
            page.get_by_role("list", name="Articles").get_by_role("listitem").first.get_by_role("button").click()
            expect(page.get_by_role("button", name="← Retour à la liste")).to_be_visible()
            page.screenshot(path=SHOTS / "07-mobile-lecteur.png")
            page.get_by_role("button", name="← Retour à la liste").click()
            expect(page.get_by_role("button", name="← Retour à la liste")).not_to_be_visible()
            page.goto(f"{BASE}/#/sources")
            expect(page.get_by_role("heading", level=1, name="Gérer les sources")).to_be_visible()
            page.screenshot(path=SHOTS / "08-mobile-sources.png")
            overflow = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            if overflow > 1:
                culprits = page.evaluate("""() => [...document.querySelectorAll('body *')].filter(e => e.getBoundingClientRect().right > window.innerWidth + 1)
                    .slice(0, 8).map(e => e.tagName + '.' + e.className + ' right=' + Math.round(e.getBoundingClientRect().right))""")
                raise AssertionError(f"débordement horizontal de {overflow}px sur mobile : {culprits}")
            step("mobile : liste, menu tiroir, lecteur plein écran + retour, page des sources sans débordement horizontal")
        except Exception:
            page.screenshot(path=SHOTS / "FAIL-mobile.png")
            print("URL au moment de l'échec :", page.url)
            raise

        browser.close()
        print("\nErreurs de console / réseau / CSP :", errors or "aucune")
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

            print("== Client TypeScript contre l'API réelle ==")
            start("app1", sys.executable, str(E2E / "serve_app.py"), str(tmp / "integration.db"), str(APP1))
            wait_http(f"http://127.0.0.1:{APP1}/api/health")
            environment = {**os.environ,
                           "DAILY_API_URL": f"http://127.0.0.1:{APP1}", "DAILY_TEST_FEED_URL": f"{FEED}/c.xml"}
            result = subprocess.run(["npx", "vitest", "run", "tests/integration.test.ts"], cwd=ROOT / "frontend",
                                    env=environment, capture_output=True, text=True, timeout=120)
            text = re.sub(r"\x1b\[[0-9;]*m", "", result.stdout + result.stderr)
            print("\n".join(line for line in text.splitlines() if re.search(r"✓|×|Tests |Error|expected|FAIL", line)))
            assert result.returncode == 0, "test d'intégration en échec"

            print("\n== Interface dans Chromium ==")
            browser_flows(tmp)
            print("\nTOUT EST PASSÉ")
            status = 0
        finally:
            for process in procs:
                process.terminate()
    sys.exit(status)


main()
