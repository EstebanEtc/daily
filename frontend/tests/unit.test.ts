import { describe, expect, it } from "vitest";
import { articlesPath, describeDetail, discoverParams } from "../src/api/client";
import type { RunOut } from "../src/api/types";
import { archivedSourceId } from "../src/components/SourcesPage";
import { summarizeRun } from "../src/hooks/useCollect";
import { formatRelative, isSafeUrl, plural, sourceLabel } from "../src/lib/format";
import { DEFAULT_ROUTE, discoverKey, feedKey, parseHash, toHash } from "../src/lib/route";

describe("route (adresse #/...)", () => {
  it("l'adresse vide ouvre FEED sans filtre", () => {
    expect(parseHash("")).toEqual({ ...DEFAULT_ROUTE, sourceId: undefined, folderId: undefined, period: undefined });
    expect(toHash(DEFAULT_ROUTE)).toBe("#/feed");
  });

  it("aller-retour complet avec tous les filtres", () => {
    const route = { page: "feed" as const, sourceId: 3, category: "quantum_physics", unread: true, favorites: true, period: "7d" as const, q: "trou noir", duplicates: true };
    const hash = toHash({ ...route, folderId: undefined });
    expect(hash).toBe("#/feed?source=3&category=quantum_physics&unread=1&favorites=1&period=7d&q=trou+noir&duplicates=1");
    expect(parseHash(hash)).toMatchObject(route);
  });

  it("DISCOVER conserve ses filtres dans l'adresse", () => {
    const route = { ...DEFAULT_ROUTE, page: "discover" as const, category: "none", selectedOn: "2026-11-22", sourceId: 2, unread: true };
    const hash = toHash(route);
    expect(hash).toBe("#/discover?source=2&category=none&selected_on=2026-11-22&unread=1");
    expect(parseHash(hash)).toMatchObject(route);
    expect(parseHash("#/discover?selected_on=invalide").selectedOn).toBeUndefined();
    expect(discoverKey(route)).not.toBe(discoverKey({ ...route, selectedOn: undefined }));
  });

  it("DAILY conserve le numéro sélectionné dans l'adresse", () => {
    expect(parseHash("#/daily")).toMatchObject({ page: "daily", issueId: undefined });
    expect(parseHash("#/daily?issue=7")).toMatchObject({ page: "daily", issueId: 7 });
    expect(toHash({ ...DEFAULT_ROUTE, page: "daily", issueId: 7 })).toBe("#/daily?issue=7");
    expect(toHash({ ...DEFAULT_ROUTE, page: "daily" })).toBe("#/daily");
    expect(parseHash("#/settings").page).toBe("settings");
    expect(toHash({ ...DEFAULT_ROUTE, page: "settings" })).toBe("#/settings");
    expect(parseHash("#/feed?status=daily")).toMatchObject({ page: "feed", status: "daily" });
    expect(toHash({ ...DEFAULT_ROUTE, status: "relevant" })).toBe("#/feed?status=relevant");
  });

  it("une recherche avec des caractères spéciaux survit à l'aller-retour", () => {
    const q = "a&b=c?d#e é\"'<>";
    expect(parseHash(toHash({ ...DEFAULT_ROUTE, q })).q).toBe(q);
  });

  it("la source prime sur le dossier ; valeurs invalides ignorées", () => {
    expect(parseHash("#/feed?source=2&folder=5")).toMatchObject({ sourceId: 2, folderId: undefined });
    expect(parseHash("#/feed?folder=5")).toMatchObject({ folderId: 5 });
    expect(parseHash("#/feed?source=abc&period=1y&unread=oui")).toMatchObject({ sourceId: undefined, period: undefined, unread: false });
    expect(parseHash("#/feed?source=0")).toMatchObject({ sourceId: undefined });
    expect(parseHash("#/feed?source=-3")).toMatchObject({ sourceId: undefined });
  });

  it("pages connues, page inconnue = FEED, les autres pages n'ont pas de filtres", () => {
    expect(parseHash("#/sources").page).toBe("sources");
    expect(parseHash("#/discover").page).toBe("discover");
    expect(parseHash("#/n-importe-quoi").page).toBe("feed");
    expect(toHash({ ...DEFAULT_ROUTE, page: "sources", unread: true })).toBe("#/sources");
  });

  it("feedKey ne change que lorsque le contenu de la liste change", () => {
    expect(feedKey({ ...DEFAULT_ROUTE })).toBe(feedKey({ ...DEFAULT_ROUTE, page: "sources" }));
    expect(feedKey({ ...DEFAULT_ROUTE, q: "  x " })).toBe(feedKey({ ...DEFAULT_ROUTE, q: "x" }));
    expect(feedKey({ ...DEFAULT_ROUTE, unread: true })).not.toBe(feedKey(DEFAULT_ROUTE));
  });
});

describe("format", () => {
  const now = new Date("2026-11-22T12:00:00Z");
  it("dates relatives", () => {
    expect(formatRelative("2026-11-22T11:59:40Z", now)).toBe("à l'instant");
    expect(formatRelative("2026-11-22T12:05:00Z", now)).toBe("à l'instant");          // légèrement dans le futur
    expect(formatRelative("2026-11-22T11:55:00Z", now)).toBe("il y a 5 min");
    expect(formatRelative("2026-11-22T09:00:00Z", now)).toBe("il y a 3 h");
    expect(formatRelative("2026-11-21T09:00:00Z", now)).toBe("hier");
    expect(formatRelative("2026-11-18T12:00:00Z", now)).toBe("il y a 4 j");
    expect(formatRelative("2026-10-12T12:00:00Z", now)).toMatch(/12 oct/);
    expect(formatRelative("2025-03-02T12:00:00Z", now)).toMatch(/2025/);
    expect(formatRelative(null, now)).toBe("date inconnue");
    expect(formatRelative("pas une date", now)).toBe("date inconnue");
  });

  it("seules les adresses http(s) sont sûres", () => {
    expect(isSafeUrl("https://exemple.org/a?b=1")).toBe(true);
    expect(isSafeUrl("http://exemple.org")).toBe(true);
    for (const bad of ["javascript:alert(1)", "data:text/html,<b>x</b>", "file:///etc/passwd", "//exemple.org", "exemple.org", "", null, undefined]) {
      expect(isSafeUrl(bad as string)).toBe(false);
    }
  });

  it("libellés", () => {
    expect(sourceLabel([])).toBe("source inconnue");
    expect(sourceLabel([{ id: 1, name: "BBC" }])).toBe("BBC");
    expect(sourceLabel([{ id: 1, name: "BBC" }, { id: 2, name: "Guardian" }, { id: 3, name: "Le Monde" }])).toBe("BBC +2");
    expect(plural(1, "article")).toBe("1 article");
    expect(plural(2, "article")).toBe("2 articles");
    expect(plural(0, "nouvel article", "nouveaux articles")).toBe("0 nouvel article");
    expect(plural(3, "nouvel article", "nouveaux articles")).toBe("3 nouveaux articles");
  });
});

describe("client API", () => {
  it("construit la requête de liste", () => {
    expect(articlesPath({})).toBe("/api/articles?limit=50");
    expect(articlesPath({ sourceId: 3, unread: true, favorites: true, period: "24h", q: " étoile ", includeDuplicates: true, limit: 20, cursor: "abc" }))
      .toBe("/api/articles?source_id=3&unread=true&favorites=true&period=24h&q=%C3%A9toile&include_duplicates=true&limit=20&cursor=abc");
    expect(articlesPath({ folderId: 2, unread: false, q: "   " })).toBe("/api/articles?folder_id=2&limit=50");
  });

  it("construit les requêtes de DISCOVER et le filtre par catégorie", () => {
    expect(articlesPath({ category: "quantum_physics", unread: true })).toBe("/api/articles?unread=true&category=quantum_physics&limit=50");
    expect(discoverParams({}).toString()).toBe("limit=50");
    expect(discoverParams({ category: "none", sourceId: 2, period: "7d", selectedOn: "2026-11-22", q: " étoile ", unread: true, favorites: true, limit: 20, cursor: "c" }).toString())
      .toBe("source_id=2&period=7d&unread=true&favorites=true&category=none&selected_on=2026-11-22&q=%C3%A9toile&limit=20&cursor=c");
    expect(discoverParams({ q: "   ", unread: false }).toString()).toBe("limit=50");
  });

  it("rend les erreurs FastAPI lisibles", () => {
    expect(describeDetail("article introuvable", "x")).toBe("article introuvable");
    expect(describeDetail([{ msg: "Value error, indiquez is_read" }, { msg: "champ requis" }], "x")).toBe("indiquez is_read ; champ requis");
    expect(describeDetail({ message: "une collecte est déjà en cours", run_id: 4 }, "x")).toBe("une collecte est déjà en cours");
    expect(describeDetail({}, "repli")).toBe("repli");
    expect(describeDetail(null, "repli")).toBe("repli");
  });

  it("repère une source archivée dans une erreur 409", () => {
    expect(archivedSourceId({ message: "m", existing_source_id: 7, archived: true })).toBe(7);
    expect(archivedSourceId({ message: "m", existing_source_id: 7, archived: false })).toBeNull();
    expect(archivedSourceId("texte")).toBeNull();
    expect(archivedSourceId(null)).toBeNull();
  });

  it("résume une collecte", () => {
    const run = { status: "succeeded", articles_new: 3, feeds_failed: 0, articles_evaluated: 0, articles_relevant: 0, note: null, error: null } as RunOut;
    expect(summarizeRun(run)).toBe("3 nouveaux articles");
    expect(summarizeRun({ ...run, articles_new: 0 })).toBe("Rien de nouveau");
    expect(summarizeRun({ ...run, articles_new: 1, feeds_failed: 2 })).toBe("1 nouvel article · 2 sources en échec");
    expect(summarizeRun({ ...run, status: "failed", error: "interrompu" })).toBe("Échec de la collecte : interrompu.");
    expect(summarizeRun({ ...run, articles_evaluated: 4, articles_relevant: 2 })).toBe("3 nouveaux articles · 4 évalués (2 pertinents)");
    expect(summarizeRun({ ...run, feeds_total: 0, articles_evaluated: 5, articles_relevant: 1 })).toBe("5 articles évalués (1 pertinent)");
    expect(summarizeRun({ ...run, status: "cancelled" })).toBe("Exécution annulée.");
  });
});
