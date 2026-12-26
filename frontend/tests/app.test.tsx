import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../src/App";
import type { PreviewOut } from "../src/api/types";
import { FakeApi, makeArticle, makeFolder, makeSource } from "./fakeApi";

type Configure = (api: FakeApi) => void;

function setup(configure?: Configure, hash = "") {
  window.history.replaceState(null, "", "/");
  window.location.hash = hash;
  const api = new FakeApi();
  api.folders = [makeFolder(1, "Sciences")];
  api.sources = [makeSource(1, { folder_id: 1 }), makeSource(2)];
  api.articles = [makeArticle(1, 1), makeArticle(2, 1), makeArticle(3, 2)];
  configure?.(api);
  api.install();
  const user = userEvent.setup();
  render(<App pollIntervalMs={5} searchDebounceMs={10} />);
  return { api, user };
}

const item = (title: RegExp | string) => screen.findByRole("button", { name: title });
const sidebarLink = (name: RegExp | string) => within(screen.getByRole("complementary", { name: "Navigation" })).getByRole("link", { name });
const articleList = () => screen.getByRole("list", { name: "Articles" });
const lastArticlesCall = (api: FakeApi) => api.callsTo("GET", /^\/api\/articles$/).at(-1)!;

beforeEach(() => {
  vi.spyOn(window, "open").mockReturnValue(null);
  vi.spyOn(window, "confirm").mockReturnValue(true);
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

// ================================================================== lecture

describe("FEED : chargement et lecture", () => {
  it("affiche les articles, les compteurs de non lus, les dossiers et les sources", async () => {
    setup();
    expect(await item(/Article 1\b/)).toBeInTheDocument();
    expect(within(articleList()).getAllByRole("listitem")).toHaveLength(3);

    await waitFor(() => expect(within(sidebarLink(/^FEED/)).getByText("3")).toBeInTheDocument());
    const sources = within(screen.getByRole("navigation", { name: "Sources" }));
    expect(sources.getByText("Sciences")).toBeInTheDocument();
    expect(within(sources.getByRole("link", { name: /^Sciences/ })).getByText("2")).toBeInTheDocument();   // dossier : 2 non lus
    expect(within(sources.getByRole("link", { name: /Source 2/ })).getByText("1")).toBeInTheDocument();
  });

  it("sélectionner un article l'affiche SANS le marquer comme lu", async () => {
    const { api, user } = setup();
    const row = await item(/Article 1\b/);
    await user.click(row);

    expect(screen.getByRole("heading", { level: 1, name: "Article 1" })).toBeInTheDocument();
    expect(screen.getByText("Description de l'article 1")).toBeInTheDocument();
    expect(api.callsTo("PATCH", /state/)).toHaveLength(0);
    expect(within(row).getByRole("img", { name: "non lu" })).toBeInTheDocument();
  });

  it("« Ouvrir l'article » ouvre l'original dans un nouvel onglet et le marque comme lu", async () => {
    const { api, user } = setup();
    const row = await item(/Article 1\b/);
    await waitFor(() => expect(within(sidebarLink(/^FEED/)).getByText("3")).toBeInTheDocument());
    await user.click(row);
    await user.click(screen.getByRole("button", { name: "Ouvrir l'article" }));

    expect(window.open).toHaveBeenCalledWith("https://exemple.org/1", "_blank", "noopener,noreferrer");
    await waitFor(() => expect(api.callsTo("PATCH", /state/)[0]!.body).toEqual({ is_read: true }));
    await waitFor(() => expect(within(row).queryByRole("img", { name: "non lu" })).toBeNull());
    await waitFor(() => expect(within(sidebarLink(/^FEED/)).getByText("2")).toBeInTheDocument());   // compteur mis à jour
  });

  it("ouvrir un article déjà lu ne réécrit rien", async () => {
    const { api, user } = setup((fake) => { fake.articles[0]!.is_read = true; });
    await user.click(await item(/Article 1\b/));
    await user.click(screen.getByRole("button", { name: "Ouvrir l'article" }));
    expect(window.open).toHaveBeenCalledTimes(1);
    expect(api.callsTo("PATCH", /state/)).toHaveLength(0);
  });

  it("favori : ajout, retrait, étoile dans la liste et compteur « Favoris »", async () => {
    const { api, user } = setup();
    const row = await item(/Article 1\b/);
    await user.click(row);
    await user.click(screen.getByRole("button", { name: "☆ Ajouter aux favoris" }));

    expect(api.callsTo("PATCH", /state/)[0]!.body).toEqual({ is_favorite: true });
    expect(await screen.findByRole("button", { name: "★ Retirer des favoris" })).toBeInTheDocument();
    expect(within(row).getByRole("img", { name: "favori" })).toBeInTheDocument();
    await waitFor(() => expect(within(sidebarLink(/^Favoris/)).getByText("1")).toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "★ Retirer des favoris" }));
    await waitFor(() => expect(within(row).queryByRole("img", { name: "favori" })).toBeNull());
  });

  it("lu / non lu à la main", async () => {
    const { api, user } = setup();
    await user.click(await item(/Article 1\b/));
    await user.click(screen.getByRole("button", { name: "Marquer comme lu" }));
    expect(await screen.findByRole("button", { name: "Marquer comme non lu" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Marquer comme non lu" }));
    await screen.findByRole("button", { name: "Marquer comme lu" });
    expect(api.callsTo("PATCH", /state/).map((call) => call.body)).toEqual([{ is_read: true }, { is_read: false }]);
  });

  it("annule l'affichage et prévient si l'enregistrement échoue", async () => {
    const { api, user } = setup();
    api.failOn("PATCH", /state/, 500, "Base verrouillée");
    await user.click(await item(/Article 1\b/));
    await user.click(screen.getByRole("button", { name: "Marquer comme lu" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Base verrouillée");
    expect(await screen.findByRole("button", { name: "Marquer comme lu" })).toBeInTheDocument();   // état d'origine rétabli
    expect(within(await item(/Article 1\b/)).getByRole("img", { name: "non lu" })).toBeInTheDocument();
  });

  it("la liste vide guide l'utilisateur", async () => {
    setup((fake) => { fake.articles = []; });
    expect(await screen.findByText(/Cliquez sur « Recherche d'articles »/)).toBeInTheDocument();
  });

  it("sans aucune source, propose d'en ajouter", async () => {
    setup((fake) => { fake.articles = []; fake.sources = []; fake.folders = []; });
    expect(await screen.findByText(/Ouvrez « Gérer les sources »/)).toBeInTheDocument();
  });
});

// ================================================================== clavier

describe("raccourcis clavier", () => {
  it("j / k naviguent, m marque lu, s met en favori, o ouvre", async () => {
    const { api, user } = setup();
    await item(/Article 1\b/);

    await user.keyboard("j");
    expect(screen.getByRole("heading", { level: 1, name: "Article 1" })).toBeInTheDocument();
    await user.keyboard("j");
    expect(screen.getByRole("heading", { level: 1, name: "Article 2" })).toBeInTheDocument();
    await user.keyboard("k");
    expect(screen.getByRole("heading", { level: 1, name: "Article 1" })).toBeInTheDocument();
    await user.keyboard("k");                                                   // déjà au début : rien ne change
    expect(screen.getByRole("heading", { level: 1, name: "Article 1" })).toBeInTheDocument();

    await user.keyboard("m");
    await waitFor(() => expect(api.callsTo("PATCH", /\/1\/state/)[0]!.body).toEqual({ is_read: true }));
    await user.keyboard("s");
    await waitFor(() => expect(api.callsTo("PATCH", /\/1\/state/)[1]!.body).toEqual({ is_favorite: true }));
    await user.keyboard("o");
    expect(window.open).toHaveBeenCalledWith("https://exemple.org/1", "_blank", "noopener,noreferrer");
  });

  it("sans sélection, m / s / o ne font rien", async () => {
    const { api, user } = setup();
    await item(/Article 1\b/);
    await user.keyboard("msok");
    expect(api.callsTo("PATCH", /state/)).toHaveLength(0);
    expect(window.open).not.toHaveBeenCalled();
  });

  it("sont ignorés pendant la saisie dans un champ", async () => {
    const { api, user } = setup();
    await item(/Article 1\b/);
    const search = screen.getByRole("searchbox", { name: "Rechercher dans les articles" });
    await user.click(search);
    await user.keyboard("jkms");

    expect(search).toHaveValue("jkms");
    expect(screen.getByText(/Sélectionnez un article/)).toBeInTheDocument();
    expect(api.callsTo("PATCH", /state/)).toHaveLength(0);
  });

  it("/ place le curseur dans la recherche sans y écrire « / »", async () => {
    const { user } = setup();
    await item(/Article 1\b/);
    await user.keyboard("/");
    const search = screen.getByRole("searchbox", { name: "Rechercher dans les articles" });
    expect(search).toHaveFocus();
    expect(search).toHaveValue("");
  });

  it("j au bout de la liste charge la suite", async () => {
    const { api, user } = setup((fake) => { fake.articles = Array.from({ length: 60 }, (_, i) => makeArticle(i + 1, 1)); });
    await item(/Article 1\b/);
    for (let i = 0; i < 51; i += 1) await user.keyboard("j");                  // 50 articles chargés, le 51e déclenche la suite
    await waitFor(() => expect(api.callsTo("GET", /^\/api\/articles$/).some((call) => call.query.get("cursor") === "50")).toBe(true));
  });
});

// ================================================================== filtres et recherche

describe("filtres, recherche, pagination", () => {
  it("« Non lus » filtre, s'inscrit dans l'adresse et se rétablit", async () => {
    const { api, user } = setup((fake) => { fake.articles[1]!.is_read = true; });
    await item(/Article 2\b/);
    const chip = screen.getByRole("button", { name: "Non lus" });
    await user.click(chip);

    expect(chip).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(within(articleList()).queryByRole("button", { name: /Article 2\b/ })).toBeNull());
    expect(lastArticlesCall(api).query.get("unread")).toBe("true");
    expect(window.location.hash).toBe("#/feed?unread=1");

    await user.click(chip);
    expect(await item(/Article 2\b/)).toBeInTheDocument();
    expect(window.location.hash).toBe("#/feed");
  });

  it("la recherche est appliquée après un court délai, sans accents, et se retrouve dans l'adresse", async () => {
    const { api, user } = setup((fake) => {
      fake.articles = [makeArticle(1, 1, { title: "Une étoile à neutrons" }), makeArticle(2, 1, { title: "Trou noir supermassif" })];
    });
    await item(/étoile/);
    await user.type(screen.getByRole("searchbox", { name: "Rechercher dans les articles" }), "ETOILE");

    await waitFor(() => expect(within(articleList()).queryByRole("button", { name: /Trou noir/ })).toBeNull());
    expect(within(articleList()).getByRole("button", { name: /étoile/ })).toBeInTheDocument();
    expect(lastArticlesCall(api).query.get("q")).toBe("ETOILE");
    expect(window.location.hash).toBe("#/feed?q=ETOILE");
    // une seule requête de recherche : la frappe lettre par lettre n'inonde pas le serveur
    expect(api.callsTo("GET", /^\/api\/articles$/).filter((call) => call.query.get("q") !== null).length).toBeLessThanOrEqual(2);
  });

  it("une recherche sans résultat l'indique ; l'effacer rétablit la liste", async () => {
    const { user } = setup();
    await item(/Article 1\b/);
    const search = screen.getByRole("searchbox", { name: "Rechercher dans les articles" });
    await user.type(search, "introuvable");
    expect(await screen.findByText("Aucun article ne correspond à ces filtres.")).toBeInTheDocument();
    await user.clear(search);
    expect(await item(/Article 1\b/)).toBeInTheDocument();
  });

  it("la période est transmise au serveur", async () => {
    const { api, user } = setup();
    await item(/Article 1\b/);
    await user.selectOptions(screen.getByLabelText("Période"), "7d");
    await waitFor(() => expect(lastArticlesCall(api).query.get("period")).toBe("7d"));
    expect(window.location.hash).toBe("#/feed?period=7d");
  });

  it("les doublons sont masqués par défaut, signalés, listés dans le lecteur et affichables", async () => {
    const { api, user } = setup((fake) => {
      fake.articles[0]!.duplicates_count = 1;
      fake.articles[0]!.cluster_id = 5;
      fake.hidden = new Set([2]);
      fake.duplicates[1] = [{ id: 2, title: "Même sujet, autre média", url: "https://autre.org/2", published_at: null, sources: [{ id: 2, name: "Source 2" }] }];
    });
    const row = await item(/Article 1\b/);
    expect(within(articleList()).queryByRole("button", { name: /Article 2\b/ })).toBeNull();
    expect(within(row).getByText(/1 article similaire/)).toBeInTheDocument();

    await user.click(row);
    const same = await screen.findByRole("region", { name: "Même sujet" });
    expect(within(same).getByRole("link", { name: "Même sujet, autre média" })).toHaveAttribute("href", "https://autre.org/2");
    expect(within(same).getByRole("link")).toHaveAttribute("rel", "noopener noreferrer");

    await user.click(screen.getByRole("checkbox", { name: "Afficher les doublons" }));
    expect(await item(/Article 2\b/)).toBeInTheDocument();
    expect(lastArticlesCall(api).query.get("include_duplicates")).toBe("true");
  });

  it("« Charger plus » ajoute la page suivante sans répéter d'article", async () => {
    const { api, user } = setup((fake) => { fake.articles = Array.from({ length: 60 }, (_, i) => makeArticle(i + 1, 1)); });
    await item(/Article 1\b/);
    expect(within(articleList()).getAllByRole("listitem")).toHaveLength(50);

    await user.click(screen.getByRole("button", { name: "Charger plus" }));
    await waitFor(() => expect(within(articleList()).getAllByRole("listitem")).toHaveLength(60));
    expect(lastArticlesCall(api).query.get("cursor")).toBe("50");
    expect(screen.queryByRole("button", { name: "Charger plus" })).toBeNull();
  });

  it("une erreur au chargement de la suite se réessaie", async () => {
    const { api, user } = setup((fake) => { fake.articles = Array.from({ length: 60 }, (_, i) => makeArticle(i + 1, 1)); });
    await item(/Article 1\b/);
    api.failOn("GET", /^\/api\/articles$/, 500, "Panne passagère");
    await user.click(screen.getByRole("button", { name: "Charger plus" }));
    expect(await screen.findByText("Panne passagère")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Charger plus" }));
    await waitFor(() => expect(within(articleList()).getAllByRole("listitem")).toHaveLength(60));
  });

  it("changer de filtre referme l'article sélectionné", async () => {
    const { user } = setup();
    await user.click(await item(/Article 1\b/));
    expect(screen.getByRole("heading", { level: 1, name: "Article 1" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Favoris" }));
    expect(await screen.findByText(/Sélectionnez un article/)).toBeInTheDocument();
  });

  it("une adresse #/feed?... restaure les filtres au chargement", async () => {
    const { api } = setup(undefined, "#/feed?source=2&unread=1&period=7d");
    await screen.findByRole("button", { name: /Article 3\b/ });
    const call = api.callsTo("GET", /^\/api\/articles$/)[0]!;
    expect([call.query.get("source_id"), call.query.get("unread"), call.query.get("period")]).toEqual(["2", "true", "7d"]);
    expect(screen.getByRole("button", { name: "Non lus" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByLabelText("Période")).toHaveValue("7d");
    expect(await screen.findByRole("heading", { level: 1, name: "Source 2" })).toBeInTheDocument();
  });

  it("cliquer une source ou un dossier filtre la liste", async () => {
    const { api, user } = setup();
    await item(/Article 1\b/);
    const sources = within(screen.getByRole("navigation", { name: "Sources" }));
    await user.click(sources.getByRole("link", { name: /Source 2/ }));
    await waitFor(() => expect(lastArticlesCall(api).query.get("source_id")).toBe("2"));
    expect(await screen.findByRole("heading", { level: 1, name: "Source 2" })).toBeInTheDocument();
    expect(within(articleList()).getAllByRole("listitem")).toHaveLength(1);

    await user.click(sources.getByRole("link", { name: /^Sciences/ }));
    await waitFor(() => expect(lastArticlesCall(api).query.get("folder_id")).toBe("1"));
    expect(lastArticlesCall(api).query.get("source_id")).toBeNull();
    expect(await screen.findByRole("heading", { level: 1, name: "Sciences" })).toBeInTheDocument();
  });
});

// ================================================================== tout marquer comme lu

describe("tout marquer comme lu", () => {
  it("demande confirmation et renonce si on refuse", async () => {
    vi.mocked(window.confirm).mockReturnValue(false);
    const { api, user } = setup();
    await item(/Article 1\b/);
    await user.click(screen.getByRole("button", { name: "Tout marquer comme lu" }));
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("TOUTES les sources"));
    expect(api.callsTo("POST", /mark-read/)).toHaveLength(0);
  });

  it("agit sur la source affichée, prévient et recharge la liste", async () => {
    const { api, user } = setup(undefined, "#/feed?source=2");
    await item(/Article 3\b/);
    await screen.findByRole("heading", { level: 1, name: "Source 2" });
    await user.click(screen.getByRole("button", { name: "Tout marquer comme lu" }));

    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("« Source 2 »"));
    await waitFor(() => expect(api.callsTo("POST", /mark-read/)[0]!.body).toEqual({ source_id: 2 }));
    expect(await screen.findByText("1 article marqué comme lu.")).toBeInTheDocument();
    await waitFor(() => expect(within(within(articleList()).getByRole("button", { name: /Article 3\b/ })).queryByRole("img", { name: "non lu" })).toBeNull());
  });

  it("sans source ni dossier, couvre tout (all: true)", async () => {
    const { api, user } = setup();
    await item(/Article 1\b/);
    await user.click(screen.getByRole("button", { name: "Tout marquer comme lu" }));
    await waitFor(() => expect(api.callsTo("POST", /mark-read/)[0]!.body).toEqual({ all: true }));
    expect(await screen.findByText("3 articles marqués comme lus.")).toBeInTheDocument();
    await waitFor(() => expect(within(sidebarLink(/^FEED/)).queryByText("3")).toBeNull());
  });
});

// ================================================================== actualisation

describe("Recherche d'articles", () => {
  it("lance la collecte, affiche la progression puis le résultat et recharge la liste", async () => {
    const { api, user } = setup((fake) => {
      fake.collect.newArticles = 2;
      fake.collect.onFinish = () => fake.articles.unshift(makeArticle(100, 1), makeArticle(101, 1));
    });
    await item(/Article 1\b/);
    const button = screen.getByRole("button", { name: "Recherche d'articles" });
    await user.click(button);

    expect(await screen.findByRole("button", { name: /Recherche…/ })).toBeDisabled();
    expect(await screen.findByText("2 nouveaux articles")).toBeInTheDocument();
    expect(await item(/Article 100\b/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Recherche d'articles" })).toBeEnabled();
    expect(api.callsTo("POST", /runs\/collect/)).toHaveLength(1);
    expect(api.callsTo("POST", /runs\/collect/)[0]!.body).toEqual({ evaluate: true });
    await waitFor(() => expect(within(sidebarLink(/^FEED/)).getByText("5")).toBeInTheDocument());
  });

  it("garde la liste affichée pendant le rechargement (pas de clignotement)", async () => {
    const { user } = setup((fake) => { fake.collect.newArticles = 1; });
    await item(/Article 1\b/);
    await user.click(screen.getByRole("button", { name: "Recherche d'articles" }));
    await screen.findByText("1 nouvel article");
    expect(within(articleList()).getAllByRole("listitem").length).toBeGreaterThanOrEqual(3);
    expect(screen.queryByText("Chargement…")).toBeNull();
  });

  it("suit la collecte déjà en cours au lieu d'en lancer une autre (409)", async () => {
    const { api, user } = setup((fake) => { fake.collect.conflictRunId = 7; });
    await item(/Article 1\b/);
    await user.click(screen.getByRole("button", { name: "Recherche d'articles" }));
    expect(await screen.findByText("Rien de nouveau")).toBeInTheDocument();
    expect(api.callsTo("GET", /\/api\/runs\/7$/).length).toBeGreaterThan(0);
  });

  it("signale une collecte impossible", async () => {
    const { api, user } = setup();
    await item(/Article 1\b/);
    api.failOn("POST", /runs\/collect/, 500, "Base verrouillée");
    await user.click(screen.getByRole("button", { name: "Recherche d'articles" }));
    expect(await screen.findByText("Base verrouillée")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Recherche d'articles" })).toBeEnabled();     // on peut réessayer
  });
});

// ================================================================== pannes

describe("application injoignable", () => {
  it("affiche un bandeau et une liste en erreur, puis se rétablit", async () => {
    const { api, user } = setup((fake) => { fake.unreachable = true; });
    const alerts = await screen.findAllByRole("alert");
    expect(alerts.length).toBeGreaterThanOrEqual(2);
    expect(alerts[0]).toHaveTextContent(/Impossible de joindre DAILY/);

    api.unreachable = false;
    await user.click(within(alerts[0]!).getByRole("button", { name: "Réessayer" }));
    await waitFor(() => expect(within(sidebarLink(/^FEED/)).getByText("3")).toBeInTheDocument());
    await user.click(within(screen.getAllByRole("alert").at(-1)!).getByRole("button", { name: "Réessayer" }));
    expect(await item(/Article 1\b/)).toBeInTheDocument();
  });
});

// ================================================================== navigation

describe("navigation et petits écrans", () => {
  it("DISCOVER et DAILY sont actifs dans la barre latérale", async () => {
    setup();
    await item(/Article 1\b/);
    expect(sidebarLink(/^DISCOVER/)).toHaveAttribute("href", "#/discover");
    expect(sidebarLink(/^DAILY/)).toHaveAttribute("href", "#/daily");
    expect(screen.queryByText("bientôt")).toBeNull();
  });

  it("une adresse #/daily affiche la page DAILY", async () => {
    setup(undefined, "#/daily");
    expect(await screen.findByRole("heading", { level: 1, name: "DAILY" })).toBeInTheDocument();
    expect(await screen.findByText(/Aucun numéro DAILY généré/)).toBeInTheDocument();
  });

  it("le menu des petits écrans s'ouvre et se referme après un choix", async () => {
    const { user } = setup();
    await item(/Article 1\b/);
    const drawer = screen.getByRole("complementary", { name: "Navigation" });
    expect(drawer).toHaveAttribute("data-open", "false");
    await user.click(screen.getByRole("button", { name: "Ouvrir le menu" }));
    expect(drawer).toHaveAttribute("data-open", "true");
    await user.click(within(drawer).getByRole("link", { name: /Source 2/ }));
    expect(drawer).toHaveAttribute("data-open", "false");
  });

  it("« Retour à la liste » referme le lecteur", async () => {
    const { user } = setup();
    await user.click(await item(/Article 1\b/));
    await user.click(screen.getByRole("button", { name: "← Retour à la liste" }));
    expect(screen.getByText(/Sélectionnez un article/)).toBeInTheDocument();
  });
});

// ================================================================== contenu non fiable

describe("contenu des flux = données non fiables", () => {
  const hostile = (fake: FakeApi) => {
    fake.articles = [makeArticle(1, 1, {
      title: "<img src=x onerror=alert(1)> Titre piégé",
      description: "<script>alert('xss')</script> texte <b>gras</b>",
      url: "javascript:alert(1)",
      image_url: "javascript:alert(2)",
      author: "<i>Auteur</i>",
    })];
  };

  it("n'interprète jamais le HTML : tout est affiché comme du texte", async () => {
    const { user } = setup(hostile);
    await user.click(await item(/Titre piégé/));
    expect(screen.getByRole("heading", { level: 1, name: /Titre piégé/ }).textContent).toBe("<img src=x onerror=alert(1)> Titre piégé");
    expect(screen.getByText(/<script>alert\('xss'\)<\/script> texte <b>gras<\/b>/)).toBeInTheDocument();
    expect(document.querySelector("img:not(.brand-logo), script:not([src]), b, i")).toBeNull();
  });

  it("refuse d'ouvrir une adresse qui n'est pas http(s) et n'affiche pas l'image", async () => {
    const { api, user } = setup(hostile);
    await user.click(await item(/Titre piégé/));
    expect(document.querySelector("img:not(.brand-logo)")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Ouvrir l'article" }));
    expect(window.open).not.toHaveBeenCalled();
    expect(await screen.findByText("L'adresse de cet article n'est pas valide.")).toBeInTheDocument();
    expect(api.callsTo("PATCH", /state/)).toHaveLength(0);
  });

  it("une image valide est chargée sans référent, et disparaît si elle est cassée", async () => {
    const { user } = setup((fake) => { fake.articles[0]!.image_url = "https://img.exemple.org/a.jpg"; });
    await user.click(await item(/Article 1\b/));
    const image = document.querySelector("img.cover") as HTMLImageElement;
    expect(image.getAttribute("src")).toBe("https://img.exemple.org/a.jpg");
    expect(image.getAttribute("referrerpolicy")).toBe("no-referrer");
    fireEvent.error(image);
    expect(document.querySelector("img.cover")).toBeNull();
  });

  it("un doublon dont l'adresse est dangereuse n'est pas un lien", async () => {
    const { user } = setup((fake) => {
      fake.articles[0]!.duplicates_count = 1;
      fake.duplicates[1] = [{ id: 9, title: "Doublon dangereux", url: "javascript:alert(3)", published_at: null, sources: [] }];
    });
    await user.click(await item(/Article 1\b/));
    const same = await screen.findByRole("region", { name: "Même sujet" });
    expect(within(same).getByText("Doublon dangereux")).toBeInTheDocument();
    expect(within(same).queryByRole("link")).toBeNull();
  });
});

// ================================================================== gestion des sources

const preview = (overrides: Partial<PreviewOut> = {}): PreviewOut => ({
  feed_url: "https://nouveau.org/rss", discovered_from: null, title: "Nouveau flux", language: "fr", article_count: 12,
  with_description: 10, latest_published_at: new Date(Date.now() - 3600_000).toISOString(),
  sample: [{ title: "Premier titre d'exemple", published_at: null }, { title: "Second titre d'exemple", published_at: null }],
  warning: null, existing_source_id: null, ...overrides,
});

async function openSources(user: ReturnType<typeof userEvent.setup>) {
  await item(/Article 1\b/);
  await user.click(screen.getByRole("link", { name: "Gérer les sources" }));
  await screen.findByRole("heading", { level: 1, name: "Gérer les sources" });
}

describe("page « Gérer les sources »", () => {
  it("liste les sources avec leur état", async () => {
    const { user } = setup((fake) => {
      fake.sources[1]!.last_status = "error";
      fake.sources[1]!.consecutive_failures = 3;
      fake.sources.push(makeSource(3, { name: "Pausée", is_active: false }));
    });
    await openSources(user);
    const table = screen.getByRole("table");
    expect(within(table).getByText(/OK · il y a 1 h/)).toBeInTheDocument();
    expect(within(table).getByText("En échec (3 tentatives)")).toBeInTheDocument();
    expect(within(table).getByText("Désactivée")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Sources (3)" })).toBeInTheDocument();
  });

  it("renomme une source (à la sortie du champ) et met la barre latérale à jour", async () => {
    const { api, user } = setup();
    await openSources(user);
    const field = screen.getByLabelText("Nom de Source 2");
    await user.clear(field);
    await user.type(field, "Le Nouveau Nom");
    await user.tab();

    await waitFor(() => expect(api.callsTo("PATCH", /sources\/2$/)[0]!.body).toEqual({ name: "Le Nouveau Nom" }));
    expect(await within(screen.getByRole("navigation", { name: "Sources" })).findByText("Le Nouveau Nom")).toBeInTheDocument();
  });

  it("un nom vidé est rétabli, sans appel", async () => {
    const { api, user } = setup();
    await openSources(user);
    const field = screen.getByLabelText("Nom de Source 2");
    await user.clear(field);
    await user.tab();
    expect(field).toHaveValue("Source 2");
    expect(api.callsTo("PATCH", /sources/)).toHaveLength(0);
  });

  it("change le dossier, la langue et l'activation", async () => {
    const { api, user } = setup();
    await openSources(user);
    await user.selectOptions(screen.getByLabelText("Dossier de Source 2"), "Sciences");
    await waitFor(() => expect(api.callsTo("PATCH", /sources\/2$/)[0]!.body).toEqual({ folder_id: 1 }));

    const language = screen.getByLabelText("Langue de Source 2");
    await user.clear(language);
    await user.type(language, "FR");
    await user.tab();
    await waitFor(() => expect(api.callsTo("PATCH", /sources\/2$/)[1]!.body).toEqual({ language: "fr" }));

    await user.click(screen.getByRole("checkbox", { name: "Collecter Source 2" }));
    await waitFor(() => expect(api.callsTo("PATCH", /sources\/2$/)[2]!.body).toEqual({ is_active: false }));
    expect(await screen.findByText("Désactivée")).toBeInTheDocument();
  });

  it("une langue invalide est refusée avant tout appel", async () => {
    const { api, user } = setup();
    await openSources(user);
    const language = screen.getByLabelText("Langue de Source 2");
    await user.clear(language);
    await user.type(language, "ang");
    await user.tab();
    expect(await screen.findByText(/code de deux lettres/)).toBeInTheDocument();
    expect(language).toHaveValue("en");
    expect(api.callsTo("PATCH", /sources/)).toHaveLength(0);
  });

  it("archive une source après confirmation, puis la restaure", async () => {
    const { api, user } = setup();
    await openSources(user);
    await user.click(screen.getByRole("button", { name: "Archiver Source 2" }));

    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("restent dans FEED"));
    await waitFor(() => expect(api.callsTo("DELETE", /sources\/2$/)).toHaveLength(1));
    await waitFor(() => expect(screen.queryByLabelText("Nom de Source 2")).toBeNull());

    await user.click(screen.getByRole("button", { name: "Afficher les sources archivées" }));
    await user.click(await screen.findByRole("button", { name: "Restaurer Source 2" }));
    await waitFor(() => expect(api.callsTo("PATCH", /sources\/2$/)[0]!.body).toEqual({ archived: false }));
    expect(await screen.findByLabelText("Nom de Source 2")).toBeInTheDocument();
  });

  it("annuler la confirmation n'archive rien", async () => {
    vi.mocked(window.confirm).mockReturnValue(false);
    const { api, user } = setup();
    await openSources(user);
    await user.click(screen.getByRole("button", { name: "Archiver Source 2" }));
    expect(api.callsTo("DELETE", /sources/)).toHaveLength(0);
  });
});

describe("ajout d'une source", () => {
  const typeUrl = async (user: ReturnType<typeof userEvent.setup>, url = "https://nouveau.org") => {
    await user.type(screen.getByLabelText("Adresse du flux ou du site"), url);
    await user.click(screen.getByRole("button", { name: "Aperçu" }));
  };

  it("aperçu, choix du nom/langue/dossier, ajout, puis collecte de cette source", async () => {
    const { api, user } = setup((fake) => { fake.previews["https://nouveau.org"] = preview({ discovered_from: "https://nouveau.org" }); });
    await openSources(user);
    await typeUrl(user);

    const panel = await screen.findByLabelText("Aperçu du flux");
    expect(within(panel).getByText("Nouveau flux")).toBeInTheDocument();
    expect(within(panel).getByText(/12 articles/)).toBeInTheDocument();
    expect(within(panel).getByText(/Flux trouvé automatiquement/)).toBeInTheDocument();
    expect(within(panel).getByText("Premier titre d'exemple")).toBeInTheDocument();
    expect(within(panel).getByLabelText("Nom")).toHaveValue("Nouveau flux");
    expect(within(panel).getByLabelText("Langue")).toHaveValue("fr");

    await user.selectOptions(within(panel).getByLabelText("Dossier"), "Sciences");
    await user.click(within(panel).getByRole("button", { name: "Ajouter cette source" }));

    await waitFor(() => expect(api.callsTo("POST", /^\/api\/sources$/)[0]!.body).toEqual({
      feed_url: "https://nouveau.org/rss", name: "Nouveau flux", language: "fr", folder_id: 1,
    }));
    expect(await screen.findByText(/Source « Nouveau flux » ajoutée/)).toBeInTheDocument();
    await waitFor(() => expect(api.callsTo("POST", /runs\/collect/)[0]!.body).toEqual({ source_ids: [3] }));
    await waitFor(() => expect(screen.queryByLabelText("Aperçu du flux")).toBeNull());     // formulaire remis à zéro
    expect(await screen.findByLabelText("Nom de Nouveau flux")).toBeInTheDocument();
  });

  it("le nom peut être corrigé avant l'ajout et ne peut pas être vide", async () => {
    const { api, user } = setup((fake) => { fake.previews["https://nouveau.org"] = preview(); });
    await openSources(user);
    await typeUrl(user);
    const panel = await screen.findByLabelText("Aperçu du flux");
    const name = within(panel).getByLabelText("Nom");
    await user.clear(name);
    expect(within(panel).getByRole("button", { name: "Ajouter cette source" })).toBeDisabled();
    await user.type(name, "Mon nom");
    await user.click(within(panel).getByRole("button", { name: "Ajouter cette source" }));
    await waitFor(() => expect(api.callsTo("POST", /^\/api\/sources$/)[0]!.body.name).toBe("Mon nom"));
  });

  it("une source déjà présente est signalée et ne peut pas être ajoutée deux fois", async () => {
    const { user } = setup((fake) => { fake.previews["https://nouveau.org"] = preview({ existing_source_id: 1 }); });
    await openSources(user);
    await typeUrl(user);
    expect(await screen.findByText(/figure déjà dans votre liste/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ajouter cette source" })).toBeNull();
  });

  it("affiche l'erreur d'une adresse inaccessible ou qui n'est pas un flux", async () => {
    const { user } = setup((fake) => { fake.previews["https://pasunflux.org"] = { status: 422, detail: "ce n'est pas un flux RSS/Atom : format de flux non reconnu" }; });
    await openSources(user);
    await typeUrl(user, "https://pasunflux.org");
    expect(await screen.findByRole("alert")).toHaveTextContent("ce n'est pas un flux RSS/Atom");
    expect(screen.queryByLabelText("Aperçu du flux")).toBeNull();
  });

  it("propose de restaurer une source archivée au lieu de l'ajouter", async () => {
    const { api, user } = setup((fake) => {
      fake.sources.push(makeSource(9, { name: "Ancienne", feed_url: "https://nouveau.org/rss", archived_at: "2026-01-01T00:00:00Z" }));
      fake.previews["https://nouveau.org"] = preview();
      fake.createConflict = { status: 409, detail: { message: "cette source existe déjà (archivée : restaurez-la)", existing_source_id: 9, archived: true } };
    });
    await openSources(user);
    await typeUrl(user);
    await user.click(await screen.findByRole("button", { name: "Ajouter cette source" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("archivée : restaurez-la");
    await user.click(screen.getByRole("button", { name: "Restaurer la source archivée" }));
    await waitFor(() => expect(api.callsTo("PATCH", /sources\/9$/)[0]!.body).toEqual({ archived: false }));
    expect(await screen.findByText("Source restaurée.")).toBeInTheDocument();
  });

  it("refuse une langue invalide avant d'ajouter", async () => {
    const { api, user } = setup((fake) => { fake.previews["https://nouveau.org"] = preview({ language: null }); });
    await openSources(user);
    await typeUrl(user);
    const panel = await screen.findByLabelText("Aperçu du flux");
    await user.type(within(panel).getByLabelText("Langue"), "xyz");
    await user.click(within(panel).getByRole("button", { name: "Ajouter cette source" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/code de deux lettres/);
    expect(api.callsTo("POST", /^\/api\/sources$/)).toHaveLength(0);
  });
});

describe("dossiers", () => {
  it("crée, renomme et supprime un dossier ; ses sources passent « sans dossier »", async () => {
    const { api, user } = setup();
    await openSources(user);

    await user.type(screen.getByLabelText("Nom du nouveau dossier"), "Monde");
    await user.click(screen.getByRole("button", { name: "Créer" }));
    await waitFor(() => expect(api.callsTo("POST", /^\/api\/folders$/)[0]!.body).toEqual({ name: "Monde" }));
    expect(await screen.findByLabelText("Nom du dossier Monde")).toBeInTheDocument();

    const rename = screen.getByLabelText("Nom du dossier Sciences");
    await user.clear(rename);
    await user.type(rename, "Sciences dures");
    await user.tab();
    await waitFor(() => expect(api.callsTo("PATCH", /folders\/1$/)[0]!.body).toEqual({ name: "Sciences dures" }));

    await user.click(await screen.findByRole("button", { name: "Supprimer le dossier Sciences dures" }));
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("sont conservés"));
    await waitFor(() => expect(api.callsTo("DELETE", /folders\/1$/)).toHaveLength(1));
    await waitFor(() => expect(screen.queryByLabelText("Nom du dossier Sciences dures")).toBeNull());
    expect(screen.getByLabelText("Dossier de Source 1")).toHaveValue("");
  });

  it("un nom de dossier déjà pris est refusé avec un message", async () => {
    const { user } = setup();
    await openSources(user);
    await user.type(screen.getByLabelText("Nom du nouveau dossier"), "Sciences");
    await user.click(screen.getByRole("button", { name: "Créer" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("existe déjà");
  });
});

// ================================================================== DISCOVER et IA

function evaluated(
  relevant: boolean,
  options: { daily?: boolean; categoryKey?: string; categoryLabel?: string; reason?: string; day?: string } = {},
) {
  const key = options.categoryKey ?? "quantum_physics";
  const label = options.categoryLabel ?? "Physique quantique";
  const day = options.day ?? "2026-11-22";
  return {
    relevant,
    daily: options.daily ?? false,
    category_key: key,
    category_label: label,
    daily_section: "physics_mathematics",
    ai: {
      category_key: key,
      relevance_score: relevant ? 9 : 2,
      importance_score: options.daily ? 9 : 4,
      relevant,
      daily: options.daily ?? false,
      reason: options.reason ?? "Justification IA.",
      model: "gemma4:e4b",
      prompt_version: "evaluate_v0:abc",
      evaluated_at: `${day}T08:00:00Z`,
    },
    override: null,
    prefilter_status: "passed",
    prefilter_reason: null,
  };
}

describe("DISCOVER, catégorie FEED et décisions manuelles", () => {
  it("filtre FEED par catégorie", async () => {
    const { api, user } = setup((fake) => {
      fake.evaluations[1] = evaluated(true, { categoryKey: "quantum_physics", categoryLabel: "Physique quantique" });
      fake.evaluations[2] = evaluated(false, { categoryKey: "other", categoryLabel: "Autre (hors centres d'intérêt)" });
    });
    expect(await item(/Article 1\b/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Catégorie"), "quantum_physics");
    await waitFor(() => expect(lastArticlesCall(api).query.get("category")).toBe("quantum_physics"));
    expect(within(articleList()).getAllByRole("listitem")).toHaveLength(1);
    expect(await item(/Article 1\b/)).toBeInTheDocument();
  });

  it("navigue vers DISCOVER, filtre par thème et par jour de sélection", async () => {
    const { user } = setup((fake) => {
      fake.evaluations[1] = evaluated(true, { categoryKey: "quantum_physics", categoryLabel: "Physique quantique", day: "2026-11-22" });
      fake.evaluations[2] = evaluated(true, { categoryKey: "geopolitics_diplomacy", categoryLabel: "Géopolitique et diplomatie", day: "2026-11-21" });
      fake.evaluations[3] = evaluated(false);
    });

    await user.click(sidebarLink(/^DISCOVER/));
    expect(await screen.findByRole("heading", { level: 1, name: "DISCOVER" })).toBeInTheDocument();
    await waitFor(() => expect(within(articleList()).getAllByRole("listitem")).toHaveLength(2));
    expect(screen.queryByRole("button", { name: /Article 3\b/ })).toBeNull();

    const themes = screen.getByRole("group", { name: "Thèmes" });
    await user.click(within(themes).getByRole("button", { name: /Physique quantique \(1\)/ }));
    await waitFor(() => expect(within(articleList()).getAllByRole("listitem")).toHaveLength(1));
    expect(await item(/Article 1\b/)).toBeInTheDocument();

    await user.click(within(themes).getByRole("button", { name: "Tous" }));
    await waitFor(() => expect(within(articleList()).getAllByRole("listitem")).toHaveLength(2));

    await user.selectOptions(screen.getByLabelText("Jour de sélection"), "2026-11-21");
    await waitFor(() => expect(within(articleList()).getAllByRole("listitem")).toHaveLength(1));
    expect(await item(/Article 2\b/)).toBeInTheDocument();
  });

  it("affiche « Pourquoi cet article ? », applique et annule une décision manuelle, et réévalue", async () => {
    const { api, user } = setup((fake) => {
      fake.evaluations[1] = evaluated(false, { categoryKey: "other", categoryLabel: "Autre (hors centres d'intérêt)", reason: "Hors sujet." });
    });

    await user.click(await item(/Article 1\b/));
    const section = await screen.findByRole("region", { name: "Pourquoi cet article ?" });
    expect(within(section).getByText("Hors sélection")).toBeInTheDocument();
    expect(within(section).getByText("Hors sujet.")).toBeInTheDocument();
    expect(within(section).getByText(/Pertinence 2\/10 · Importance 4\/10 · gemma4:e4b/)).toBeInTheDocument();

    // Décision manuelle : promouvoir en pertinent + changer le thème
    await user.click(within(section).getByRole("button", { name: "Pertinent" }));
    await waitFor(() => expect(api.callsTo("PUT", /override/)[0]!.body).toEqual({ relevant: true }));
    expect(await within(section).findByText("Pertinent (DISCOVER)")).toBeInTheDocument();
    expect(within(section).getByText("Décision manuelle")).toBeInTheDocument();

    await user.selectOptions(within(section).getByLabelText("Thème de l'article"), "quantum_physics");
    await waitFor(() => expect(api.callsTo("PUT", /override/)[1]!.body).toEqual({ category_key: "quantum_physics" }));

    // Revenir à l'IA
    await user.click(within(section).getByRole("button", { name: "Revenir à la décision de l'IA" }));
    await waitFor(() => expect(api.callsTo("DELETE", /override/)).toHaveLength(1));
    expect(await within(section).findByText("Hors sélection")).toBeInTheDocument();

    // Réévaluer via Ollama
    await user.click(within(section).getByRole("button", { name: "Réévaluer" }));
    await waitFor(() => expect(api.callsTo("POST", /reevaluate/)).toHaveLength(1));
    expect(await within(section).findByText("Réévaluation simulée.")).toBeInTheDocument();
  });

  it("affiche l'état d'Ollama dans la barre latérale et permet de lancer ou annuler une évaluation", async () => {
    const { api, user } = setup((fake) => {
      fake.aiStatusData.pending = 4;
      fake.collect.polls = 3;
      fake.collect.evaluated = 4;
      fake.collect.relevant = 2;
    });

    expect(await screen.findByText(/4 à évaluer/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Évaluer" }));
    await waitFor(() => expect(api.callsTo("POST", /runs\/evaluate/)).toHaveLength(1));
    expect(await screen.findByRole("button", { name: "Annuler l'exécution en cours" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Annuler l'exécution en cours" }));
    await waitFor(() => expect(api.callsTo("POST", /cancel/)).toHaveLength(1));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent(/Annulé/));
  });

  it("désactive Réévaluer quand Ollama est arrêté", async () => {
    const { user } = setup((fake) => {
      fake.aiStatusData.ollama = { reachable: false, model: "gemma4:e4b", model_installed: false, error: "Ollama injoignable" };
      fake.evaluations[1] = evaluated(true);
    });

    expect(await screen.findByText("IA : Ollama arrêté")).toBeInTheDocument();
    await user.click(await item(/Article 1\b/));
    const section = await screen.findByRole("region", { name: "Pourquoi cet article ?" });
    expect(within(section).getByRole("button", { name: "Réévaluer" })).toBeDisabled();
  });
});

describe("DAILY (Récap)", () => {
  it("prévient quand aucun article n'est retenu puis génère un numéro avec le bouton Récap", async () => {
    const { api, user } = setup();
    await user.click(sidebarLink(/^DAILY/));
    expect(await screen.findByText(/Aucun numéro DAILY généré/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Récap" }));
    expect(await screen.findByText("Aucun article retenu pour DAILY aujourd'hui.")).toBeInTheDocument();

    api.evaluations[1] = evaluated(true, { daily: true, reason: "Découverte majeure pour DAILY." });
    await user.click(screen.getByRole("button", { name: "Récap" }));
    expect(await screen.findByRole("heading", { level: 2, name: "Physics & Mathematics" })).toBeInTheDocument();
    expect(screen.getByText("Découverte majeure pour DAILY.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Version HTML" })).toHaveAttribute("href", "/api/daily/issues/1/html");

    await user.click(screen.getByRole("button", { name: "Exporter iCloud" }));
    await waitFor(() => expect(api.callsTo("POST", /daily\/issues\/1\/export/)).toHaveLength(1));
    expect(await screen.findByText(/Exporté iCloud/)).toBeInTheDocument();

    // Marquer lu depuis DAILY met à jour le compteur partagé FEED
    await user.click(screen.getByRole("button", { name: "Marquer comme lu" }));
    await waitFor(() => expect(api.callsTo("PATCH", /state/)[0]!.body).toEqual({ is_read: true }));
    await waitFor(() => expect(within(sidebarLink(/^FEED/)).getByText("2")).toBeInTheDocument());
  });
});

describe("Réglages, profil et filtre statut FEED", () => {
  it("filtre FEED par sélection IA (DISCOVER / DAILY)", async () => {
    const { api, user } = setup((fake) => {
      fake.evaluations[1] = evaluated(true, { daily: true });
      fake.evaluations[2] = evaluated(true, { daily: false });
      fake.evaluations[3] = evaluated(false);
    });
    expect(await item(/Article 1\b/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Sélection IA"), "daily");
    await waitFor(() => expect(lastArticlesCall(api).query.get("status")).toBe("daily"));
    expect(within(articleList()).getAllByRole("listitem")).toHaveLength(1);
  });

  it("affiche et enregistre le profil éditorial et les seuils dans Réglages", async () => {
    const { api, user } = setup();
    await user.click(sidebarLink(/Réglages et profil/));
    expect(await screen.findByRole("heading", { level: 1, name: "Réglages et profil éditorial" })).toBeInTheDocument();

    const editor = await screen.findByLabelText("Profil éditorial");
    await user.clear(editor);
    await user.type(editor, "Nouveau profil");
    const threshold = screen.getByLabelText("Seuil DISCOVER");
    await user.clear(threshold);
    await user.type(threshold, "8");

    await user.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => expect(api.callsTo("PUT", /^\/api\/settings$/)[0]!.body).toMatchObject({
      profile: "Nouveau profil",
      relevance_min_for_discover: 8,
    }));
    expect(await screen.findByText(/Réglages et profil éditorial enregistrés/)).toBeInTheDocument();
  });

  it("bascule entre mode clair et mode obscur dans Réglages", async () => {
    window.localStorage.removeItem("daily-theme");
    delete document.documentElement.dataset.theme;
    const { user } = setup();
    await user.click(sidebarLink(/Réglages et profil/));

    const toggle = await screen.findByRole("button", { name: "Passer en mode obscur" });
    await user.click(toggle);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(window.localStorage.getItem("daily-theme")).toBe("dark");

    await user.click(screen.getByRole("button", { name: "Passer en mode clair" }));
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(window.localStorage.getItem("daily-theme")).toBe("light");
  });
});
