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
  api.folders = [makeFolder(1, "Science")];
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

// ================================================================== reading

describe("FEED: loading and reading", () => {
  it("displays articles, unread counts, folders, and sources", async () => {
    setup();
    expect(await item(/Article 1\b/)).toBeInTheDocument();
    expect(within(articleList()).getAllByRole("listitem")).toHaveLength(3);

    await waitFor(() => expect(within(sidebarLink(/^FEED/)).getByText("3")).toBeInTheDocument());
    expect(within(sidebarLink(/^FEED/)).getByText("3 unread")).toHaveClass("sr-only");
    const currentLinks = within(screen.getByRole("complementary", { name: "Navigation" })).getAllByRole("link", { current: "page" });
    expect(currentLinks).toHaveLength(1);
    const sources = within(screen.getByRole("navigation", { name: "Sources" }));
    expect(sources.getByText("Science")).toBeInTheDocument();
    expect(within(sources.getByRole("link", { name: /^Science/ })).getByText("2")).toBeInTheDocument();   // folder: 2 unread
    expect(within(sources.getByRole("link", { name: /Source 2/ })).getByText("1")).toBeInTheDocument();
  });

  it("selecting an article displays it WITHOUT marking it as read", async () => {
    const { api, user } = setup();
    const row = await item(/Article 1\b/);
    await user.click(row);

    expect(screen.getByRole("heading", { level: 1, name: "Article 1" })).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByText("Description of article 1")).toBeInTheDocument();
    expect(api.callsTo("PATCH", /state/)).toHaveLength(0);
    expect(within(row).getByRole("img", { name: "unread" })).toBeInTheDocument();
  });

  it('"Open article" opens the original in a new tab and marks it as read', async () => {
    const { api, user } = setup();
    const row = await item(/Article 1\b/);
    await waitFor(() => expect(within(sidebarLink(/^FEED/)).getByText("3")).toBeInTheDocument());
    await user.click(row);
    await user.click(screen.getByRole("button", { name: "Open article" }));

    expect(window.open).toHaveBeenCalledWith("https://example.org/1", "_blank", "noopener,noreferrer");
    await waitFor(() => expect(api.callsTo("PATCH", /state/)[0]!.body).toEqual({ is_read: true }));
    await waitFor(() => expect(within(row).queryByRole("img", { name: "unread" })).toBeNull());
    await waitFor(() => expect(within(sidebarLink(/^FEED/)).getByText("2")).toBeInTheDocument());   // count updated
  });

  it("opening an already-read article sends no update", async () => {
    const { api, user } = setup((fake) => { fake.articles[0]!.is_read = true; });
    await user.click(await item(/Article 1\b/));
    await user.click(screen.getByRole("button", { name: "Open article" }));
    expect(window.open).toHaveBeenCalledTimes(1);
    expect(api.callsTo("PATCH", /state/)).toHaveLength(0);
  });

  it('favorites: add, remove, star in the list, and "Favorites" counter', async () => {
    const { api, user } = setup();
    const row = await item(/Article 1\b/);
    await user.click(row);
    await user.click(screen.getByRole("button", { name: "☆ Add to favorites" }));

    expect(api.callsTo("PATCH", /state/)[0]!.body).toEqual({ is_favorite: true });
    expect(await screen.findByRole("button", { name: "★ Remove from favorites" })).toBeInTheDocument();
    expect(within(row).getByRole("img", { name: "favorite" })).toBeInTheDocument();
    await waitFor(() => expect(within(sidebarLink(/^Favorites/)).getByText("1")).toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "★ Remove from favorites" }));
    await waitFor(() => expect(within(row).queryByRole("img", { name: "favorite" })).toBeNull());
  });

  it("manual read / unread toggle", async () => {
    const { api, user } = setup();
    await user.click(await item(/Article 1\b/));
    await user.click(screen.getByRole("button", { name: "Mark as read" }));
    expect(await screen.findByRole("button", { name: "Mark as unread" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Mark as unread" }));
    await screen.findByRole("button", { name: "Mark as read" });
    expect(api.callsTo("PATCH", /state/).map((call) => call.body)).toEqual([{ is_read: true }, { is_read: false }]);
  });

  it("reverts UI and alerts when saving fails", async () => {
    const { api, user } = setup();
    api.failOn("PATCH", /state/, 500, "Database locked");
    await user.click(await item(/Article 1\b/));
    await user.click(screen.getByRole("button", { name: "Mark as read" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Database locked");
    expect(await screen.findByRole("button", { name: "Mark as read" })).toBeInTheDocument();   // original state restored
    expect(within(await item(/Article 1\b/)).getByRole("img", { name: "unread" })).toBeInTheDocument();
  });

  it("empty list guides the user", async () => {
    setup((fake) => { fake.articles = []; });
    expect(await screen.findByText(/Click "Fetch articles"/)).toBeInTheDocument();
  });

  it("with no sources, prompts to add one", async () => {
    setup((fake) => { fake.articles = []; fake.sources = []; fake.folders = []; });
    expect(await screen.findByText(/Open "Manage sources"/)).toBeInTheDocument();
  });
});

// ================================================================== keyboard

describe("keyboard shortcuts", () => {
  it("j / k navigate, m marks read, s favorites, o opens", async () => {
    const { api, user } = setup();
    await item(/Article 1\b/);

    await user.keyboard("j");
    expect(screen.getByRole("heading", { level: 1, name: "Article 1" })).toBeInTheDocument();
    await user.keyboard("j");
    expect(screen.getByRole("heading", { level: 1, name: "Article 2" })).toBeInTheDocument();
    await user.keyboard("k");
    expect(screen.getByRole("heading", { level: 1, name: "Article 1" })).toBeInTheDocument();
    await user.keyboard("k");                                                   // already at the top: nothing changes
    expect(screen.getByRole("heading", { level: 1, name: "Article 1" })).toBeInTheDocument();

    await user.keyboard("m");
    await waitFor(() => expect(api.callsTo("PATCH", /\/1\/state/)[0]!.body).toEqual({ is_read: true }));
    await user.keyboard("s");
    await waitFor(() => expect(api.callsTo("PATCH", /\/1\/state/)[1]!.body).toEqual({ is_favorite: true }));
    await user.keyboard("o");
    expect(window.open).toHaveBeenCalledWith("https://example.org/1", "_blank", "noopener,noreferrer");
  });

  it("with no selection, m / s / o do nothing", async () => {
    const { api, user } = setup();
    await item(/Article 1\b/);
    await user.keyboard("msok");
    expect(api.callsTo("PATCH", /state/)).toHaveLength(0);
    expect(window.open).not.toHaveBeenCalled();
  });

  it("ignored while typing in an input field", async () => {
    const { api, user } = setup();
    await item(/Article 1\b/);
    const search = screen.getByRole("searchbox", { name: "Search articles" });
    await user.click(search);
    await user.keyboard("jkms");

    expect(search).toHaveValue("jkms");
    expect(screen.getByText(/Select an article/)).toBeInTheDocument();
    expect(api.callsTo("PATCH", /state/)).toHaveLength(0);
  });

  it('/ focuses the search input without typing "/"', async () => {
    const { user } = setup();
    await item(/Article 1\b/);
    await user.keyboard("/");
    const search = screen.getByRole("searchbox", { name: "Search articles" });
    expect(search).toHaveFocus();
    expect(search).toHaveValue("");
  });

  it("j at the bottom of the list loads more", async () => {
    const { api, user } = setup((fake) => { fake.articles = Array.from({ length: 60 }, (_, i) => makeArticle(i + 1, 1)); });
    await item(/Article 1\b/);
    for (let i = 0; i < 51; i += 1) await user.keyboard("j");                  // 50 loaded, 51st triggers the next page
    await waitFor(() => expect(api.callsTo("GET", /^\/api\/articles$/).some((call) => call.query.get("cursor") === "50")).toBe(true));
  });
});

// ================================================================== filters and search

describe("filters, search, pagination", () => {
  it('"Unread" filters, updates the hash, and toggles back', async () => {
    const { api, user } = setup((fake) => { fake.articles[1]!.is_read = true; });
    await item(/Article 2\b/);
    const chip = screen.getByRole("button", { name: "Unread" });
    await user.click(chip);

    expect(chip).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(within(articleList()).queryByRole("button", { name: /Article 2\b/ })).toBeNull());
    expect(lastArticlesCall(api).query.get("unread")).toBe("true");
    expect(window.location.hash).toBe("#/feed?unread=1");

    await user.click(chip);
    expect(await item(/Article 2\b/)).toBeInTheDocument();
    expect(window.location.hash).toBe("#/feed");
  });

  it("search is debounced, accent-insensitive, and reflected in the hash", async () => {
    const { api, user } = setup((fake) => {
      fake.articles = [makeArticle(1, 1, { title: "A Poincaré neutron star" }), makeArticle(2, 1, { title: "Supermassive black hole" })];
    });
    await item(/Poincaré/);
    await user.type(screen.getByRole("searchbox", { name: "Search articles" }), "POINCARE");

    await waitFor(() => expect(within(articleList()).queryByRole("button", { name: /black hole/ })).toBeNull());
    expect(within(articleList()).getByRole("button", { name: /Poincaré/ })).toBeInTheDocument();
    expect(lastArticlesCall(api).query.get("q")).toBe("POINCARE");
    expect(window.location.hash).toBe("#/feed?q=POINCARE");
    // Single search request: letter-by-letter typing does not flood the server
    expect(api.callsTo("GET", /^\/api\/articles$/).filter((call) => call.query.get("q") !== null).length).toBeLessThanOrEqual(2);
  });

  it("empty search shows a message; clearing it restores the list", async () => {
    const { user } = setup();
    await item(/Article 1\b/);
    const search = screen.getByRole("searchbox", { name: "Search articles" });
    await user.type(search, "nonexistent");
    expect(await screen.findByText("No articles match these filters.")).toBeInTheDocument();
    await user.clear(search);
    expect(await item(/Article 1\b/)).toBeInTheDocument();
  });

  it("period filter is sent to the server", async () => {
    const { api, user } = setup();
    await item(/Article 1\b/);
    await user.selectOptions(screen.getByLabelText("Period"), "7d");
    await waitFor(() => expect(lastArticlesCall(api).query.get("period")).toBe("7d"));
    expect(window.location.hash).toBe("#/feed?period=7d");
  });

  it("duplicates are hidden by default, counted, listed in the reader, and toggleable", async () => {
    const { api, user } = setup((fake) => {
      fake.articles[0]!.duplicates_count = 1;
      fake.articles[0]!.cluster_id = 5;
      fake.hidden = new Set([2]);
      fake.duplicates[1] = [{ id: 2, title: "Same topic, other outlet", url: "https://other.org/2", published_at: null, sources: [{ id: 2, name: "Source 2" }] }];
    });
    const row = await item(/Article 1\b/);
    expect(within(articleList()).queryByRole("button", { name: /Article 2\b/ })).toBeNull();
    expect(within(row).getByText(/1 similar article/)).toBeInTheDocument();

    await user.click(row);
    const same = await screen.findByRole("region", { name: "Same topic" });
    expect(within(same).getByRole("link", { name: "Same topic, other outlet" })).toHaveAttribute("href", "https://other.org/2");
    expect(within(same).getByRole("link")).toHaveAttribute("rel", "noopener noreferrer");

    await user.click(screen.getByRole("checkbox", { name: "Show duplicates" }));
    expect(await item(/Article 2\b/)).toBeInTheDocument();
    expect(lastArticlesCall(api).query.get("include_duplicates")).toBe("true");
  });

  it('"Load more" appends the next page without repeating articles', async () => {
    const { api, user } = setup((fake) => { fake.articles = Array.from({ length: 60 }, (_, i) => makeArticle(i + 1, 1)); });
    await item(/Article 1\b/);
    expect(within(articleList()).getAllByRole("listitem")).toHaveLength(50);

    await user.click(screen.getByRole("button", { name: "Load more" }));
    await waitFor(() => expect(within(articleList()).getAllByRole("listitem")).toHaveLength(60));
    expect(lastArticlesCall(api).query.get("cursor")).toBe("50");
    expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
  });

  it("an error while loading more can be retried", async () => {
    const { api, user } = setup((fake) => { fake.articles = Array.from({ length: 60 }, (_, i) => makeArticle(i + 1, 1)); });
    await item(/Article 1\b/);
    api.failOn("GET", /^\/api\/articles$/, 500, "Temporary outage");
    await user.click(screen.getByRole("button", { name: "Load more" }));
    expect(await screen.findByText("Temporary outage")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Load more" }));
    await waitFor(() => expect(within(articleList()).getAllByRole("listitem")).toHaveLength(60));
  });

  it("changing a filter closes the selected article", async () => {
    const { user } = setup();
    await user.click(await item(/Article 1\b/));
    expect(screen.getByRole("heading", { level: 1, name: "Article 1" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Favorites" }));
    expect(await screen.findByText(/Select an article/)).toBeInTheDocument();
  });

  it("a #/feed?... hash restores filters on load", async () => {
    const { api } = setup(undefined, "#/feed?source=2&unread=1&period=7d");
    await screen.findByRole("button", { name: /Article 3\b/ });
    const call = api.callsTo("GET", /^\/api\/articles$/)[0]!;
    expect([call.query.get("source_id"), call.query.get("unread"), call.query.get("period")]).toEqual(["2", "true", "7d"]);
    expect(screen.getByRole("button", { name: "Unread" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByLabelText("Period")).toHaveValue("7d");
    expect(await screen.findByRole("heading", { level: 1, name: "Source 2" })).toBeInTheDocument();
  });

  it("clicking a source or folder filters the list", async () => {
    const { api, user } = setup();
    await item(/Article 1\b/);
    const sources = within(screen.getByRole("navigation", { name: "Sources" }));
    await user.click(sources.getByRole("link", { name: /Source 2/ }));
    await waitFor(() => expect(lastArticlesCall(api).query.get("source_id")).toBe("2"));
    expect(await screen.findByRole("heading", { level: 1, name: "Source 2" })).toBeInTheDocument();
    expect(within(articleList()).getAllByRole("listitem")).toHaveLength(1);

    await user.click(sources.getByRole("link", { name: /^Science/ }));
    await waitFor(() => expect(lastArticlesCall(api).query.get("folder_id")).toBe("1"));
    expect(lastArticlesCall(api).query.get("source_id")).toBeNull();
    expect(await screen.findByRole("heading", { level: 1, name: "Science" })).toBeInTheDocument();
  });

  it('"Clear filters" on FEED resets search, unread, favorites, period, and category', async () => {
    const { api, user } = setup((fake) => {
      fake.evaluations[1] = evaluated(true, { categoryKey: "quantum_physics", categoryLabel: "Quantum physics" });
    });
    await item(/Article 1\b/);
    expect(screen.queryByRole("button", { name: "Clear filters" })).toBeNull();

    await user.type(screen.getByRole("searchbox", { name: "Search articles" }), "Article");
    await user.click(screen.getByRole("button", { name: "Unread" }));
    await user.click(screen.getByRole("button", { name: "Favorites" }));
    await user.selectOptions(screen.getByLabelText("Period"), "7d");
    await user.selectOptions(screen.getByLabelText("Category"), "quantum_physics");

    const clear = await screen.findByRole("button", { name: "Clear filters" });
    await user.click(clear);

    expect(screen.getByRole("searchbox", { name: "Search articles" })).toHaveValue("");
    expect(screen.getByRole("button", { name: "Unread" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", { name: "Favorites" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByLabelText("Period")).toHaveValue("");
    expect(screen.getByLabelText("Category")).toHaveValue("");
    expect(screen.queryByRole("button", { name: "Clear filters" })).toBeNull();
    await waitFor(() => expect(lastArticlesCall(api).query.get("category")).toBeNull());
    expect(window.location.hash).toBe("#/feed");
  });
});

// ================================================================== mark all as read

describe("mark all as read", () => {
  it("asks for confirmation and aborts when declined", async () => {
    vi.mocked(window.confirm).mockReturnValue(false);
    const { api, user } = setup();
    await item(/Article 1\b/);
    await user.click(screen.getByRole("button", { name: "Mark all as read" }));
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("ALL sources"));
    expect(window.confirm).not.toHaveBeenCalledWith(expect.stringContaining("(ignores active filters)"));
    expect(api.callsTo("POST", /mark-read/)).toHaveLength(0);
  });

  it("warns that active content filters are ignored when marking all as read", async () => {
    vi.mocked(window.confirm).mockReturnValue(false);
    const { user } = setup(undefined, "#/feed?favorites=1");
    await screen.findByText("No articles match these filters.");
    await user.click(screen.getByRole("button", { name: "Mark all as read" }));
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("(ignores active filters)"));

    vi.mocked(window.confirm).mockClear();
    await user.type(screen.getByRole("searchbox", { name: "Search articles" }), "quantum");
    await waitFor(() => expect(window.location.hash).toContain("q=quantum"));
    await user.click(screen.getByRole("button", { name: "Mark all as read" }));
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("(ignores active filters)"));
  });

  it("scopes to the displayed source, notifies, and reloads the list", async () => {
    const { api, user } = setup(undefined, "#/feed?source=2");
    await item(/Article 3\b/);
    await screen.findByRole("heading", { level: 1, name: "Source 2" });
    await user.click(screen.getByRole("button", { name: "Mark all as read" }));

    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining('"Source 2"'));
    await waitFor(() => expect(api.callsTo("POST", /mark-read/)[0]!.body).toEqual({ source_id: 2 }));
    expect(await screen.findByText("1 article marked as read.")).toBeInTheDocument();
    await waitFor(() => expect(within(within(articleList()).getByRole("button", { name: /Article 3\b/ })).queryByRole("img", { name: "unread" })).toBeNull());
  });

  it("without source or folder, covers everything (all: true)", async () => {
    const { api, user } = setup();
    await item(/Article 1\b/);
    await user.click(screen.getByRole("button", { name: "Mark all as read" }));
    await waitFor(() => expect(api.callsTo("POST", /mark-read/)[0]!.body).toEqual({ all: true }));
    expect(await screen.findByText("3 articles marked as read.")).toBeInTheDocument();
    await waitFor(() => expect(within(sidebarLink(/^FEED/)).queryByText("3")).toBeNull());
  });
});

// ================================================================== refresh

describe("Fetch articles", () => {
  it("starts collection, shows progress, then result, and reloads the list", async () => {
    const { api, user } = setup((fake) => {
      fake.collect.newArticles = 2;
      fake.collect.onFinish = () => fake.articles.unshift(makeArticle(100, 1), makeArticle(101, 1));
    });
    await item(/Article 1\b/);
    const button = screen.getByRole("button", { name: "Fetch articles" });
    await user.click(button);

    expect(await screen.findByRole("button", { name: /Fetching…/ })).toBeDisabled();
    expect(await screen.findByText("2 new articles")).toBeInTheDocument();
    expect(await item(/Article 100\b/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Fetch articles" })).toBeEnabled();
    expect(api.callsTo("POST", /runs\/collect/)).toHaveLength(1);
    expect(api.callsTo("POST", /runs\/collect/)[0]!.body).toEqual({ evaluate: true });
    await waitFor(() => expect(within(sidebarLink(/^FEED/)).getByText("5")).toBeInTheDocument());
  });

  it("keeps the list visible while reloading (no flicker)", async () => {
    const { user } = setup((fake) => { fake.collect.newArticles = 1; });
    await item(/Article 1\b/);
    await user.click(screen.getByRole("button", { name: "Fetch articles" }));
    await screen.findByText("1 new article");
    expect(within(articleList()).getAllByRole("listitem").length).toBeGreaterThanOrEqual(3);
    expect(screen.queryByText("Loading…")).toBeNull();
  });

  it("follows the already-running collection instead of starting another (409)", async () => {
    const { api, user } = setup((fake) => { fake.collect.conflictRunId = 7; });
    await item(/Article 1\b/);
    await user.click(screen.getByRole("button", { name: "Fetch articles" }));
    expect(await screen.findByText("Nothing new")).toBeInTheDocument();
    expect(api.callsTo("GET", /\/api\/runs\/7$/).length).toBeGreaterThan(0);
  });

  it("reports when collection cannot start", async () => {
    const { api, user } = setup();
    await item(/Article 1\b/);
    api.failOn("POST", /runs\/collect/, 500, "Database locked");
    await user.click(screen.getByRole("button", { name: "Fetch articles" }));
    expect(await screen.findByText("Database locked")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Fetch articles" })).toBeEnabled();     // user can retry
  });

  it("auto-attaches to an active run returned by GET /api/runs/latest on mount", async () => {
    const { api, user } = setup((fake) => {
      fake.collect.polls = 50;
      fake.latestRun = {
        id: 42,
        status: "running",
        stage: "collect",
        triggered_by: "manual",
        started_at: new Date().toISOString(),
        finished_at: null,
        feeds_total: 2,
        feeds_done: 1,
        feeds_failed: 0,
        articles_new: 0,
        articles_to_evaluate: 0,
        articles_evaluated: 0,
        articles_relevant: 0,
        ollama_model: null,
        error: null,
        note: null,
        sources: [],
      };
    });

    expect(await screen.findByRole("button", { name: /Fetching… 1\/2/ })).toBeDisabled();
    expect(await screen.findByRole("button", { name: "Cancel current run" })).toBeInTheDocument();
    expect(api.callsTo("POST", /runs\/collect/)).toHaveLength(0);

    await user.click(screen.getByRole("button", { name: "Cancel current run" }));
    await waitFor(() => expect(api.callsTo("POST", /runs\/42\/cancel/)).toHaveLength(1));
  });
});

// ================================================================== failures

describe("unreachable application", () => {
  it("shows a banner and error list, then recovers", async () => {
    const { api, user } = setup((fake) => { fake.unreachable = true; });
    const alerts = await screen.findAllByRole("alert");
    expect(alerts.length).toBeGreaterThanOrEqual(2);
    expect(alerts[0]).toHaveTextContent(/Unable to reach DAILY/);

    api.unreachable = false;
    await user.click(within(alerts[0]!).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(within(sidebarLink(/^FEED/)).getByText("3")).toBeInTheDocument());
    await user.click(within(screen.getAllByRole("alert").at(-1)!).getByRole("button", { name: "Retry" }));
    expect(await item(/Article 1\b/)).toBeInTheDocument();
  });
});

// ================================================================== navigation

describe("navigation and small screens", () => {
  it("DISCOVER and DAILY are active in the sidebar", async () => {
    setup();
    await item(/Article 1\b/);
    expect(sidebarLink(/^DISCOVER/)).toHaveAttribute("href", "#/discover");
    expect(sidebarLink(/^DAILY/)).toHaveAttribute("href", "#/daily");
    expect(screen.queryByText("soon")).toBeNull();
  });

  it("a #/daily hash displays the DAILY page", async () => {
    setup(undefined, "#/daily");
    expect(await screen.findByRole("heading", { level: 1, name: "DAILY" })).toBeInTheDocument();
    expect(await screen.findByText(/No DAILY issue generated yet/)).toBeInTheDocument();
  });

  it("small-screen menu opens and closes after a selection", async () => {
    const { user } = setup();
    await item(/Article 1\b/);
    const drawer = screen.getByRole("complementary", { name: "Navigation" });
    expect(drawer).toHaveAttribute("data-open", "false");
    await user.click(screen.getByRole("button", { name: "Open menu" }));
    expect(drawer).toHaveAttribute("data-open", "true");
    await user.click(within(drawer).getByRole("link", { name: /Source 2/ }));
    expect(drawer).toHaveAttribute("data-open", "false");
  });

  it("small-screen menu closes via close button or Escape", async () => {
    const { user } = setup();
    await item(/Article 1\b/);
    const drawer = screen.getByRole("complementary", { name: "Navigation" });

    await user.click(screen.getByRole("button", { name: "Open menu" }));
    expect(drawer).toHaveAttribute("data-open", "true");
    await user.click(within(drawer).getByRole("button", { name: "Close menu" }));
    expect(drawer).toHaveAttribute("data-open", "false");

    await user.click(screen.getByRole("button", { name: "Open menu" }));
    expect(drawer).toHaveAttribute("data-open", "true");
    await user.keyboard("{Escape}");
    expect(drawer).toHaveAttribute("data-open", "false");
  });

  it('"Back to list" closes the reader', async () => {
    const { user } = setup();
    await user.click(await item(/Article 1\b/));
    await user.click(screen.getByRole("button", { name: "← Back to list" }));
    expect(screen.getByText(/Select an article/)).toBeInTheDocument();
  });
});

// ================================================================== untrusted content

describe("feed content = untrusted data", () => {
  const hostile = (fake: FakeApi) => {
    fake.articles = [makeArticle(1, 1, {
      title: "<img src=x onerror=alert(1)> Trapped title",
      description: "<script>alert('xss')</script> text <b>bold</b>",
      url: "javascript:alert(1)",
      image_url: "javascript:alert(2)",
      author: "<i>Author</i>",
    })];
  };

  it("never interprets HTML: everything is rendered as plain text", async () => {
    const { user } = setup(hostile);
    await user.click(await item(/Trapped title/));
    expect(screen.getByRole("heading", { level: 1, name: /Trapped title/ }).textContent).toBe("<img src=x onerror=alert(1)> Trapped title");
    expect(screen.getByText(/<script>alert\('xss'\)<\/script> text <b>bold<\/b>/)).toBeInTheDocument();
    expect(document.querySelector("img:not(.brand-logo), script:not([src]), b, i")).toBeNull();
  });

  it("refuses to open a non-http(s) URL and does not render the image", async () => {
    const { api, user } = setup(hostile);
    await user.click(await item(/Trapped title/));
    expect(document.querySelector("img:not(.brand-logo)")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Open article" }));
    expect(window.open).not.toHaveBeenCalled();
    expect(await screen.findByText("This article's URL is not valid.")).toBeInTheDocument();
    expect(api.callsTo("PATCH", /state/)).toHaveLength(0);
  });

  it("a valid image loads without referrer and disappears if broken", async () => {
    const { user } = setup((fake) => { fake.articles[0]!.image_url = "https://img.example.org/a.jpg"; });
    await user.click(await item(/Article 1\b/));
    const image = document.querySelector("img.cover") as HTMLImageElement;
    expect(image.getAttribute("src")).toBe("https://img.example.org/a.jpg");
    expect(image.getAttribute("referrerpolicy")).toBe("no-referrer");
    fireEvent.error(image);
    expect(document.querySelector("img.cover")).toBeNull();
  });

  it("a duplicate with a dangerous URL is not rendered as a link", async () => {
    const { user } = setup((fake) => {
      fake.articles[0]!.duplicates_count = 1;
      fake.duplicates[1] = [{ id: 9, title: "Dangerous duplicate", url: "javascript:alert(3)", published_at: null, sources: [] }];
    });
    await user.click(await item(/Article 1\b/));
    const same = await screen.findByRole("region", { name: "Same topic" });
    expect(within(same).getByText("Dangerous duplicate")).toBeInTheDocument();
    expect(within(same).queryByRole("link")).toBeNull();
  });
});

// ================================================================== sources management

const preview = (overrides: Partial<PreviewOut> = {}): PreviewOut => ({
  feed_url: "https://newsite.org/rss", discovered_from: null, title: "New feed", language: "fr", article_count: 12,
  with_description: 10, latest_published_at: new Date(Date.now() - 3600_000).toISOString(),
  sample: [{ title: "First sample title", published_at: null }, { title: "Second sample title", published_at: null }],
  warning: null, existing_source_id: null, existing_source_archived: false, ...overrides,
});

async function openSources(user: ReturnType<typeof userEvent.setup>) {
  await item(/Article 1\b/);
  await user.click(screen.getByRole("link", { name: "Manage sources" }));
  await screen.findByRole("heading", { level: 1, name: "Manage sources" });
}

describe('"Manage sources" page', () => {
  it("lists sources with their status", async () => {
    const { user } = setup((fake) => {
      fake.sources[1]!.last_status = "error";
      fake.sources[1]!.consecutive_failures = 3;
      fake.sources.push(makeSource(3, { name: "Paused", is_active: false }));
    });
    await openSources(user);
    const table = screen.getByRole("table");
    expect(within(table).getByText(/OK · 1 h ago/)).toBeInTheDocument();
    expect(within(table).getByText("Failed (3 attempts)")).toBeInTheDocument();
    expect(within(table).getByText("Disabled")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Sources (3)" })).toBeInTheDocument();
  });

  it("renames a source (on blur) and updates the sidebar", async () => {
    const { api, user } = setup();
    await openSources(user);
    const field = screen.getByLabelText("Name of Source 2");
    await user.clear(field);
    await user.type(field, "The New Name");
    await user.tab();

    await waitFor(() => expect(api.callsTo("PATCH", /sources\/2$/)[0]!.body).toEqual({ name: "The New Name" }));
    expect(await within(screen.getByRole("navigation", { name: "Sources" })).findByText("The New Name")).toBeInTheDocument();
  });

  it("a cleared name reverts without an API call", async () => {
    const { api, user } = setup();
    await openSources(user);
    const field = screen.getByLabelText("Name of Source 2");
    await user.clear(field);
    await user.tab();
    expect(field).toHaveValue("Source 2");
    expect(api.callsTo("PATCH", /sources/)).toHaveLength(0);
  });

  it("changes folder, language, and active toggle", async () => {
    const { api, user } = setup();
    await openSources(user);
    await user.selectOptions(screen.getByLabelText("Folder for Source 2"), "Science");
    await waitFor(() => expect(api.callsTo("PATCH", /sources\/2$/)[0]!.body).toEqual({ folder_id: 1 }));

    const language = screen.getByLabelText("Language of Source 2");
    await user.clear(language);
    await user.type(language, "FR");
    await user.tab();
    await waitFor(() => expect(api.callsTo("PATCH", /sources\/2$/)[1]!.body).toEqual({ language: "fr" }));

    await user.click(screen.getByRole("checkbox", { name: "Fetch Source 2" }));
    await waitFor(() => expect(api.callsTo("PATCH", /sources\/2$/)[2]!.body).toEqual({ is_active: false }));
    expect(await screen.findByText("Disabled")).toBeInTheDocument();
  });

  it("rejects an invalid language before any API call", async () => {
    const { api, user } = setup();
    await openSources(user);
    const language = screen.getByLabelText("Language of Source 2");
    await user.clear(language);
    await user.type(language, "eng");
    await user.tab();
    expect(await screen.findByText(/two-letter code/)).toBeInTheDocument();
    expect(language).toHaveValue("en");
    expect(api.callsTo("PATCH", /sources/)).toHaveLength(0);
  });

  it("archives a source after confirmation, then restores it", async () => {
    const { api, user } = setup();
    await openSources(user);
    await user.click(screen.getByRole("button", { name: "Archive Source 2" }));

    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("remain in FEED"));
    await waitFor(() => expect(api.callsTo("DELETE", /sources\/2$/)).toHaveLength(1));
    await waitFor(() => expect(screen.queryByLabelText("Name of Source 2")).toBeNull());

    await user.click(screen.getByRole("button", { name: "Show archived sources" }));
    await user.click(await screen.findByRole("button", { name: "Restore Source 2" }));
    await waitFor(() => expect(api.callsTo("PATCH", /sources\/2$/)[0]!.body).toEqual({ archived: false }));
    expect(await screen.findByLabelText("Name of Source 2")).toBeInTheDocument();
  });

  it("cancelling confirmation does not archive anything", async () => {
    vi.mocked(window.confirm).mockReturnValue(false);
    const { api, user } = setup();
    await openSources(user);
    await user.click(screen.getByRole("button", { name: "Archive Source 2" }));
    expect(api.callsTo("DELETE", /sources/)).toHaveLength(0);
  });

  it("resets a failed source rename back to the saved value", async () => {
    const { api, user } = setup();
    api.failOn("PATCH", /sources\/2$/, 500, "Rename failed");
    await openSources(user);
    const field = screen.getByLabelText("Name of Source 2");
    await user.clear(field);
    await user.type(field, "Bad Name");
    await user.tab();

    expect(await screen.findByRole("alert")).toHaveTextContent("Rename failed");
    await waitFor(() => expect(field).toHaveValue("Source 2"));
  });

  it("renders an unsafe feed_url as plain text without a link", async () => {
    const { user } = setup((fake) => {
      fake.sources[1]!.feed_url = "javascript:alert(1)";
    });
    await openSources(user);
    const table = screen.getByRole("table");
    const urlText = within(table).getByText("javascript:alert(1)");
    expect(urlText.tagName).toBe("SPAN");
    expect(urlText.closest("a")).toBeNull();
  });

  it("exports and imports OPML files", async () => {
    const { api, user } = setup();
    await openSources(user);

    const exportLink = screen.getByRole("link", { name: "Export OPML" });
    expect(exportLink).toHaveAttribute("href", "/api/sources/opml");
    expect(exportLink).toHaveAttribute("download", "daily-sources.opml");

    const xml = '<opml version="2.0"><body><outline text="Science"/></body></opml>';
    const file = new File([xml], "feeds.opml", { type: "text/xml" });
    const input = screen.getByLabelText("Import OPML file");
    await user.upload(input, file);

    await waitFor(() => expect(api.callsTo("POST", /^\/api\/sources\/opml$/)).toHaveLength(1));
    expect(api.callsTo("POST", /^\/api\/sources\/opml$/)[0]!.body).toEqual({ xml });
    expect(await screen.findByText("OPML imported: 2 added, 1 skipped, 1 folder(s) created.")).toBeInTheDocument();
  });
});

describe("adding a source", () => {
  const typeUrl = async (user: ReturnType<typeof userEvent.setup>, url = "https://newsite.org") => {
    await user.type(screen.getByLabelText("Feed or website URL"), url);
    await user.click(screen.getByRole("button", { name: "Preview" }));
  };

  it("preview, choose name/language/folder, add, then collect that source", async () => {
    const { api, user } = setup((fake) => { fake.previews["https://newsite.org"] = preview({ discovered_from: "https://newsite.org" }); });
    await openSources(user);
    await typeUrl(user);

    const panel = await screen.findByLabelText("Feed preview");
    expect(within(panel).getByText("New feed")).toBeInTheDocument();
    expect(within(panel).getByText(/12 articles/)).toBeInTheDocument();
    expect(within(panel).getByText(/Feed auto-discovered/)).toBeInTheDocument();
    expect(within(panel).getByText("First sample title")).toBeInTheDocument();
    expect(within(panel).getByLabelText("Name")).toHaveValue("New feed");
    expect(within(panel).getByLabelText("Language")).toHaveValue("fr");

    await user.selectOptions(within(panel).getByLabelText("Folder"), "Science");
    await user.click(within(panel).getByRole("button", { name: "Add this source" }));

    await waitFor(() => expect(api.callsTo("POST", /^\/api\/sources$/)[0]!.body).toEqual({
      feed_url: "https://newsite.org/rss", name: "New feed", language: "fr", folder_id: 1,
    }));
    expect(await screen.findByText(/New feed added: fetching articles…/)).toBeInTheDocument();
    await waitFor(() => expect(api.callsTo("POST", /runs\/collect/)[0]!.body).toEqual({ source_ids: [3] }));
    await waitFor(() => expect(screen.queryByLabelText("Feed preview")).toBeNull());     // form reset
    expect(await screen.findByLabelText("Name of New feed")).toBeInTheDocument();
  });

  it("name can be edited before adding and cannot be empty", async () => {
    const { api, user } = setup((fake) => { fake.previews["https://newsite.org"] = preview(); });
    await openSources(user);
    await typeUrl(user);
    const panel = await screen.findByLabelText("Feed preview");
    const name = within(panel).getByLabelText("Name");
    await user.clear(name);
    expect(within(panel).getByRole("button", { name: "Add this source" })).toBeDisabled();
    await user.type(name, "My name");
    await user.click(within(panel).getByRole("button", { name: "Add this source" }));
    await waitFor(() => expect(api.callsTo("POST", /^\/api\/sources$/)[0]!.body.name).toBe("My name"));
  });

  it("an existing source is flagged and cannot be added twice", async () => {
    const { user } = setup((fake) => { fake.previews["https://newsite.org"] = preview({ existing_source_id: 1 }); });
    await openSources(user);
    await typeUrl(user);
    expect(await screen.findByText(/already in your list/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add this source" })).toBeNull();
  });

  it("previewing an archived source offers to restore it", async () => {
    const { api, user } = setup((fake) => {
      fake.sources.push(makeSource(9, { name: "Archived feed", feed_url: "https://newsite.org/rss", archived_at: "2026-01-01T00:00:00Z" }));
      fake.previews["https://newsite.org"] = preview({ existing_source_id: 9, existing_source_archived: true });
    });
    await openSources(user);
    await typeUrl(user);
    expect(await screen.findByText(/This source is archived\./)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add this source" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Restore archived source" }));
    await waitFor(() => expect(api.callsTo("PATCH", /sources\/9$/)[0]!.body).toEqual({ archived: false }));
    expect(await screen.findByText("Source restored.")).toBeInTheDocument();
  });

  it("displays an error for an unreachable URL or non-feed", async () => {
    const { user } = setup((fake) => { fake.previews["https://notafeed.org"] = { status: 422, detail: "not an RSS/Atom feed: unrecognized feed format" }; });
    await openSources(user);
    await typeUrl(user, "https://notafeed.org");
    expect(await screen.findByRole("alert")).toHaveTextContent("not an RSS/Atom feed");
    expect(screen.queryByLabelText("Feed preview")).toBeNull();
  });

  it("offers to restore an archived source instead of adding it", async () => {
    const { api, user } = setup((fake) => {
      fake.sources.push(makeSource(9, { name: "Old", feed_url: "https://newsite.org/rss", archived_at: "2026-01-01T00:00:00Z" }));
      fake.previews["https://newsite.org"] = preview();
      fake.createConflict = { status: 409, detail: { message: "this source already exists (archived: restore it)", existing_source_id: 9, archived: true } };
    });
    await openSources(user);
    await typeUrl(user);
    await user.click(await screen.findByRole("button", { name: "Add this source" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("archived: restore it");
    await user.click(screen.getByRole("button", { name: "Restore archived source" }));
    await waitFor(() => expect(api.callsTo("PATCH", /sources\/9$/)[0]!.body).toEqual({ archived: false }));
    expect(await screen.findByText("Source restored.")).toBeInTheDocument();
  });

  it("rejects an invalid language before adding", async () => {
    const { api, user } = setup((fake) => { fake.previews["https://newsite.org"] = preview({ language: null }); });
    await openSources(user);
    await typeUrl(user);
    const panel = await screen.findByLabelText("Feed preview");
    await user.type(within(panel).getByLabelText("Language"), "xyz");
    await user.click(within(panel).getByRole("button", { name: "Add this source" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/two-letter code/);
    expect(api.callsTo("POST", /^\/api\/sources$/)).toHaveLength(0);
  });
});

describe("folders", () => {
  it("creates, renames, and deletes a folder; its sources become unfiled", async () => {
    const { api, user } = setup();
    await openSources(user);

    await user.type(screen.getByLabelText("New folder name"), "World");
    await user.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(api.callsTo("POST", /^\/api\/folders$/)[0]!.body).toEqual({ name: "World" }));
    expect(await screen.findByLabelText("Folder name World")).toBeInTheDocument();

    const rename = screen.getByLabelText("Folder name Science");
    await user.clear(rename);
    await user.type(rename, "Hard sciences");
    await user.tab();
    await waitFor(() => expect(api.callsTo("PATCH", /folders\/1$/)[0]!.body).toEqual({ name: "Hard sciences" }));

    await user.click(await screen.findByRole("button", { name: "Delete folder Hard sciences" }));
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("will be kept"));
    await waitFor(() => expect(api.callsTo("DELETE", /folders\/1$/)).toHaveLength(1));
    await waitFor(() => expect(screen.queryByLabelText("Folder name Hard sciences")).toBeNull());
    expect(screen.getByLabelText("Folder for Source 1")).toHaveValue("");
  });

  it("rejects a duplicate folder name with a message", async () => {
    const { user } = setup();
    await openSources(user);
    await user.type(screen.getByLabelText("New folder name"), "Science");
    await user.click(screen.getByRole("button", { name: "Create" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("already exists");
  });

  it("resets a failed folder rename back to the saved value", async () => {
    const { api, user } = setup();
    api.failOn("PATCH", /folders\/1$/, 500, "Folder rename failed");
    await openSources(user);
    const rename = screen.getByLabelText("Folder name Science");
    await user.clear(rename);
    await user.type(rename, "Broken name");
    await user.tab();

    expect(await screen.findByRole("alert")).toHaveTextContent("Folder rename failed");
    await waitFor(() => expect(rename).toHaveValue("Science"));
  });
});

// ================================================================== DISCOVER and AI

function evaluated(
  relevant: boolean,
  options: { daily?: boolean; categoryKey?: string; categoryLabel?: string; reason?: string; day?: string } = {},
) {
  const key = options.categoryKey ?? "quantum_physics";
  const label = options.categoryLabel ?? "Quantum physics";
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
      reason: options.reason ?? "AI rationale.",
      model: "gemma4:e4b",
      prompt_version: "evaluate_v0:abc",
      evaluated_at: `${day}T08:00:00Z`,
    },
    override: null,
    prefilter_status: "passed",
    prefilter_reason: null,
  };
}

describe("DISCOVER, FEED category, and manual overrides", () => {
  it("filters FEED by category", async () => {
    const { api, user } = setup((fake) => {
      fake.evaluations[1] = evaluated(true, { categoryKey: "quantum_physics", categoryLabel: "Quantum physics" });
      fake.evaluations[2] = evaluated(false, { categoryKey: "other", categoryLabel: "Other (off-topic)" });
    });
    expect(await item(/Article 1\b/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Category"), "quantum_physics");
    await waitFor(() => expect(lastArticlesCall(api).query.get("category")).toBe("quantum_physics"));
    expect(within(articleList()).getAllByRole("listitem")).toHaveLength(1);
    expect(await item(/Article 1\b/)).toBeInTheDocument();
  });

  it("navigates to DISCOVER, filters by topic and by selection date", async () => {
    const { user } = setup((fake) => {
      fake.evaluations[1] = evaluated(true, { categoryKey: "quantum_physics", categoryLabel: "Quantum physics", day: "2026-11-22" });
      fake.evaluations[2] = evaluated(true, { categoryKey: "geopolitics_diplomacy", categoryLabel: "Geopolitics & diplomacy", day: "2026-11-21" });
      fake.evaluations[3] = evaluated(false);
    });

    await user.click(sidebarLink(/^DISCOVER/));
    expect(await screen.findByRole("heading", { level: 1, name: "DISCOVER" })).toBeInTheDocument();
    await waitFor(() => expect(within(articleList()).getAllByRole("listitem")).toHaveLength(2));
    expect(screen.queryByRole("button", { name: /Article 3\b/ })).toBeNull();

    const topics = screen.getByRole("group", { name: "Topics" });
    await user.click(within(topics).getByRole("button", { name: /Quantum physics \(1\)/ }));
    await waitFor(() => expect(within(articleList()).getAllByRole("listitem")).toHaveLength(1));
    expect(await item(/Article 1\b/)).toBeInTheDocument();

    await user.click(within(topics).getByRole("button", { name: "All" }));
    await waitFor(() => expect(within(articleList()).getAllByRole("listitem")).toHaveLength(2));

    await user.selectOptions(screen.getByLabelText("Selection date"), "2026-11-21");
    await waitFor(() => expect(within(articleList()).getAllByRole("listitem")).toHaveLength(1));
    expect(await item(/Article 2\b/)).toBeInTheDocument();
  });

  it('"Clear filters" on DISCOVER resets all active filters', async () => {
    const { user } = setup((fake) => {
      fake.evaluations[1] = evaluated(true, { categoryKey: "quantum_physics", categoryLabel: "Quantum physics", day: "2026-11-22" });
      fake.evaluations[2] = evaluated(true, { categoryKey: "geopolitics_diplomacy", categoryLabel: "Geopolitics & diplomacy", day: "2026-11-21" });
    });

    await user.click(sidebarLink(/^DISCOVER/));
    await waitFor(() => expect(within(articleList()).getAllByRole("listitem")).toHaveLength(2));

    await user.click(within(screen.getByRole("group", { name: "Topics" })).getByRole("button", { name: /Quantum physics/ }));
    await user.type(screen.getByRole("searchbox", { name: "Search in DISCOVER" }), "Article");
    await user.click(screen.getByRole("button", { name: "Unread" }));
    await user.click(screen.getByRole("button", { name: "Favorites" }));
    await user.selectOptions(screen.getByLabelText("Period"), "7d");
    await user.selectOptions(screen.getByLabelText("Source"), "1");
    await user.selectOptions(screen.getByLabelText("Selection date"), "2026-11-22");

    await user.click(await screen.findByRole("button", { name: "Clear filters" }));

    expect(screen.getByRole("searchbox", { name: "Search in DISCOVER" })).toHaveValue("");
    expect(screen.getByRole("button", { name: "Unread" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", { name: "Favorites" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByLabelText("Period")).toHaveValue("");
    expect(screen.getByLabelText("Source")).toHaveValue("");
    expect(screen.getByLabelText("Selection date")).toHaveValue("");
    expect(screen.queryByRole("button", { name: "Clear filters" })).toBeNull();
    expect(window.location.hash).toBe("#/discover");
    await waitFor(() => expect(within(articleList()).getAllByRole("listitem")).toHaveLength(2));
  });

  it('shows "Why this article?", applies and reverts a manual override, and re-evaluates', async () => {
    const { api, user } = setup((fake) => {
      fake.evaluations[1] = evaluated(false, { categoryKey: "other", categoryLabel: "Other (off-topic)", reason: "Off topic." });
    });

    await user.click(await item(/Article 1\b/));
    const section = await screen.findByRole("region", { name: "Why this article?" });
    expect(within(section).getByText("Not selected")).toBeInTheDocument();
    expect(within(section).getByText("Off topic.")).toBeInTheDocument();
    expect(within(section).getByText(/Relevance 2\/10 · Importance 4\/10 · gemma4:e4b/)).toBeInTheDocument();

    // Manual override: promote to relevant + change topic
    await user.click(within(section).getByRole("button", { name: "Relevant" }));
    await waitFor(() => expect(api.callsTo("PUT", /override/)[0]!.body).toEqual({ relevant: true }));
    expect(await within(section).findByText("Relevant (DISCOVER)")).toBeInTheDocument();
    expect(within(section).getByText("Manual override")).toBeInTheDocument();

    await user.selectOptions(within(section).getByLabelText("Article topic"), "quantum_physics");
    await waitFor(() => expect(api.callsTo("PUT", /override/)[1]!.body).toEqual({ category_key: "quantum_physics" }));

    // Revert to AI decision
    await user.click(within(section).getByRole("button", { name: "Revert to AI decision" }));
    await waitFor(() => expect(api.callsTo("DELETE", /override/)).toHaveLength(1));
    expect(await within(section).findByText("Not selected")).toBeInTheDocument();

    // Re-evaluate via Ollama
    await user.click(within(section).getByRole("button", { name: "Re-evaluate" }));
    await waitFor(() => expect(api.callsTo("POST", /reevaluate/)).toHaveLength(1));
    expect(await within(section).findByText("Simulated re-evaluation.")).toBeInTheDocument();
  });

  it("shows Ollama status in the sidebar and allows starting or cancelling an evaluation", async () => {
    const { api, user } = setup((fake) => {
      fake.aiStatusData.pending = 4;
      fake.collect.polls = 50;
      fake.collect.evaluated = 4;
      fake.collect.relevant = 2;
    });

    expect(await screen.findByText(/4 to evaluate/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Evaluate" }));
    await waitFor(() => expect(api.callsTo("POST", /runs\/evaluate/)).toHaveLength(1));
    expect(await screen.findByRole("button", { name: "Cancel current run" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Cancel current run" }));
    await waitFor(() => expect(api.callsTo("POST", /cancel/)).toHaveLength(1));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent(/Cancelled/));
  });

  it("disables Re-evaluate when Ollama is offline", async () => {
    const { user } = setup((fake) => {
      fake.aiStatusData.ollama = { reachable: false, model: "gemma4:e4b", model_installed: false, error: "Ollama unreachable" };
      fake.evaluations[1] = evaluated(true);
    });

    expect(await screen.findByText("AI: Ollama offline")).toBeInTheDocument();
    await user.click(await item(/Article 1\b/));
    const section = await screen.findByRole("region", { name: "Why this article?" });
    expect(within(section).getByRole("button", { name: "Re-evaluate" })).toBeDisabled();
  });
});

describe("DAILY (Recap)", () => {
  it("warns when no article is selected, then generates an issue via the Recap button", async () => {
    const { api, user } = setup();
    await user.click(sidebarLink(/^DAILY/));
    expect(await screen.findByText(/No DAILY issue generated yet/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Recap" }));
    expect(await screen.findByText("No articles selected for DAILY today.")).toBeInTheDocument();

    api.evaluations[1] = evaluated(true, { daily: true, reason: "Major discovery for DAILY." });
    await user.click(screen.getByRole("button", { name: "Recap" }));
    expect(await screen.findByRole("heading", { level: 2, name: "Physics & Mathematics" })).toBeInTheDocument();
    expect(screen.getByText("Major discovery for DAILY.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "HTML version" })).toHaveAttribute("href", "/api/daily/issues/1/html");

    await user.click(screen.getByRole("button", { name: "Export to iCloud" }));
    await waitFor(() => expect(api.callsTo("POST", /daily\/issues\/1\/export/)).toHaveLength(1));
    expect(await screen.findByText(/Exported to iCloud \(/)).toBeInTheDocument();

    // Marking read from DAILY updates the shared FEED count
    await user.click(screen.getByRole("button", { name: "Mark as read" }));
    await waitFor(() => expect(api.callsTo("PATCH", /state/)[0]!.body).toEqual({ is_read: true }));
    await waitFor(() => expect(within(sidebarLink(/^FEED/)).getByText("2")).toBeInTheDocument());
  });

  it("shows error state and Retry reloads DAILY issues from the API", async () => {
    const { api, user } = setup((fake) => {
      fake.dailyIssueList.push({
        id: 1,
        issue_date: "2026-12-26",
        revision: 1,
        generated_at: "2026-12-26T08:00:00Z",
        has_html: true,
        exported_path: null,
        sections: [{
          key: "physics_mathematics",
          label: "Physics & Mathematics",
          items: [{
            id: 1,
            title: "Article 1",
            description: "Description of article 1",
            url: "https://example.org/1",
            published_at: "2026-12-26T07:00:00Z",
            first_seen_at: "2026-12-26T07:00:00Z",
            author: null,
            language: "en",
            sources: [{ id: 1, name: "Source 1" }],
            is_read: false,
            is_favorite: false,
            section: "physics_mathematics",
            rank: 1,
            reason_snapshot: "Recovered issue item.",
            category_key: "quantum_physics",
            category_label: "Quantum physics",
          }],
        }],
      });
      fake.failOn("GET", /^\/api\/daily\/issues$/, 500, "DAILY service unavailable");
    });

    await user.click(sidebarLink(/^DAILY/));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("DAILY service unavailable");
    const callsBeforeRetry = api.callsTo("GET", /^\/api\/daily\/issues$/).length;

    await user.click(within(alert).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(api.callsTo("GET", /^\/api\/daily\/issues$/).length).toBeGreaterThan(callsBeforeRetry));
    expect(await screen.findByRole("heading", { level: 2, name: "Physics & Mathematics" })).toBeInTheDocument();
    expect(screen.getByText("Recovered issue item.")).toBeInTheDocument();
  });
});

describe("Settings, profile, and FEED status filter", () => {
  it("filters FEED by AI status (DISCOVER / DAILY)", async () => {
    const { api, user } = setup((fake) => {
      fake.evaluations[1] = evaluated(true, { daily: true });
      fake.evaluations[2] = evaluated(true, { daily: false });
      fake.evaluations[3] = evaluated(false);
    });
    expect(await item(/Article 1\b/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("AI status"), "daily");
    await waitFor(() => expect(lastArticlesCall(api).query.get("status")).toBe("daily"));
    expect(within(articleList()).getAllByRole("listitem")).toHaveLength(1);
  });

  it("displays and saves the editorial profile and thresholds in Settings", async () => {
    const { api, user } = setup();
    await user.click(sidebarLink(/Settings/));
    expect(await screen.findByRole("heading", { level: 1, name: "Settings & Editorial Profile" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { level: 2, name: "Export folder (iCloud, Dropbox, Syncthing…)" })).toBeInTheDocument();
    expect(screen.getByLabelText("Export folder")).toHaveValue("");

    const editor = screen.getByLabelText("Editorial profile");
    await user.clear(editor);
    await user.type(editor, "New profile");
    const threshold = screen.getByLabelText("DISCOVER threshold");
    await user.clear(threshold);
    await user.type(threshold, "8");

    await user.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.callsTo("PUT", /^\/api\/settings$/)[0]!.body).toMatchObject({
      profile: "New profile",
      relevance_min_for_discover: 8,
    }));
    expect(await screen.findByText(/Settings and editorial profile saved/)).toBeInTheDocument();
  });

  it("lets the user pick an Ollama model, warns about unsaved changes, and clears the warning on save", async () => {
    const { api, user } = setup();
    await user.click(sidebarLink(/Settings/));

    const select = await screen.findByLabelText("Ollama model");
    expect(select.tagName).toBe("SELECT");
    expect(within(select).getAllByRole("option").map((o) => o.textContent)).toEqual(["gemma4:e4b", "qwen3:8b"]);
    expect(screen.queryByText("Unsaved changes")).toBeNull();

    await user.selectOptions(select, "qwen3:8b");
    expect(await screen.findByText("Unsaved changes")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.callsTo("PUT", /^\/api\/settings$/)[0]!.body).toMatchObject({
      ollama_model: "qwen3:8b",
    }));
    await waitFor(() => expect(screen.queryByText("Unsaved changes")).toBeNull());
  });

  it("falls back to a text input for Ollama model when no models are available", async () => {
    const { user } = setup((fake) => {
      fake.settingsData.available_models = [];
    });
    await user.click(sidebarLink(/Settings/));

    const input = await screen.findByLabelText("Ollama model");
    expect(input.tagName).toBe("INPUT");
    expect(input).toHaveAttribute("type", "text");
    expect(input).toHaveValue("gemma4:e4b");
  });

  it("handles a legacy settings response without Ollama model fields without crashing", async () => {
    const { api, user } = setup((fake) => {
      const legacy = { ...(fake.settingsData as unknown as Record<string, unknown>) };
      delete legacy.ollama_model;
      delete legacy.available_models;
      fake.settingsData = legacy as unknown as typeof fake.settingsData;
    });
    await user.click(sidebarLink(/Settings/));

    expect(await screen.findByText("Restart the DAILY server to enable changing the Ollama model from Settings.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Ollama model")).toBeNull();

    const threshold = screen.getByLabelText("DISCOVER threshold");
    await user.clear(threshold);
    await user.type(threshold, "9");
    await user.click(screen.getByRole("button", { name: "Save settings" }));

    await waitFor(() => expect(api.callsTo("PUT", /^\/api\/settings$/)).toHaveLength(1));
    const body = api.callsTo("PUT", /^\/api\/settings$/)[0]!.body as Record<string, unknown>;
    expect(body.relevance_min_for_discover).toBe(9);
    expect("ollama_model" in body).toBe(false);
    expect(await screen.findByText(/Settings and editorial profile saved/)).toBeInTheDocument();
  });

  it("toggles between light mode and dark mode in Settings", async () => {
    window.localStorage.removeItem("daily-theme");
    delete document.documentElement.dataset.theme;
    const { user } = setup();
    await user.click(sidebarLink(/Settings/));

    const toggle = await screen.findByRole("button", { name: "Switch to dark mode" });
    await user.click(toggle);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(window.localStorage.getItem("daily-theme")).toBe("dark");

    await user.click(screen.getByRole("button", { name: "Switch to light mode" }));
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(window.localStorage.getItem("daily-theme")).toBe("light");
  });

  it("allows clearing a numeric threshold without snapping to 0 and typing a new value", async () => {
    const { api, user } = setup();
    await user.click(sidebarLink(/Settings/));
    const threshold = await screen.findByLabelText("DISCOVER threshold");
    expect(threshold).toHaveValue(7);

    await user.clear(threshold);
    expect(threshold).toHaveValue(null);
    await user.type(threshold, "9");
    expect(threshold).toHaveValue(9);

    await user.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.callsTo("PUT", /^\/api\/settings$/)[0]!.body).toMatchObject({
      relevance_min_for_discover: 9,
    }));
  });

  it("shows load error and Retry loads settings from the API", async () => {
    const { api, user } = setup((fake) => {
      fake.failOn("GET", /^\/api\/settings$/, 500, "Failed to read settings");
    });
    await user.click(sidebarLink(/Settings/));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Failed to read settings");
    const callsBeforeRetry = api.callsTo("GET", /^\/api\/settings$/).length;

    await user.click(within(alert).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(api.callsTo("GET", /^\/api\/settings$/).length).toBeGreaterThan(callsBeforeRetry));
    expect(await screen.findByLabelText("Editorial profile")).toHaveValue("# Editorial profile\nPhysics and geopolitics.");
  });
});
