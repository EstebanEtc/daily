// @vitest-environment node
/**
 * Integration test: the REAL TypeScript client against the REAL server (no mocking).
 * Skipped by default. To run it, start the application and execute:
 *   DAILY_API_URL=http://127.0.0.1:8000 DAILY_TEST_FEED_URL=https://example.org/feed.xml npm test -- integration
 * It writes to the database: only use a test database.
 */
import { describe, expect, it } from "vitest";
import { ApiError, api, configureApi } from "../src/api/client";

declare const process: { env: Record<string, string | undefined> };
const baseUrl = process.env.DAILY_API_URL;
const feedUrl = process.env.DAILY_TEST_FEED_URL;

describe.skipIf(!baseUrl || !feedUrl)("TypeScript client against live API", () => {
  configureApi({ baseUrl });

  it("full flow: folder, preview, source, collect, read, search, state, archive", async () => {
    expect((await api.health()).status).toBe("ok");

    const folder = await api.createFolder("Integration");
    expect(folder).toMatchObject({ name: "Integration", source_count: 0, unread_count: 0 });

    const preview = await api.previewSource(feedUrl!);
    expect(preview.article_count).toBeGreaterThan(5);
    expect(preview.existing_source_id).toBeNull();
    expect(preview.sample.length).toBeGreaterThan(0);

    const source = await api.createSource({ feed_url: preview.feed_url, name: preview.title ?? "Test", language: "en", folder_id: folder.id });
    expect(source).toMatchObject({ language: "en", folder_id: folder.id, is_active: true, article_count: 0 });
    const duplicate = await api.createSource({ feed_url: preview.feed_url, name: "Duplicate" }).catch((error) => error);
    expect(duplicate).toBeInstanceOf(ApiError);
    expect(duplicate).toMatchObject({ status: 409, detail: { existing_source_id: source.id, archived: false } });

    // Background collection, polled just like the UI does
    const { run_id: runId } = await api.startCollect([source.id]);
    let run = await api.run(runId);
    for (let attempt = 0; attempt < 100 && run.status === "running"; attempt += 1) {
      await new Promise((resolve) => setTimeout(resolve, 100));
      run = await api.run(runId);
    }
    expect(run).toMatchObject({ status: "succeeded", feeds_total: 1, feeds_done: 1, feeds_failed: 0 });
    expect(run.articles_new).toBeGreaterThan(5);

    // List: all expected fields, with their types
    const page = await api.articles({ sourceId: source.id, limit: 5 });
    expect(page.items).toHaveLength(5);
    expect(page.next_cursor).toBeTruthy();
    const first = page.items[0]!;
    expect(first).toMatchObject({ is_read: false, is_favorite: false, duplicates_count: 0, sources: [{ id: source.id }] });
    for (const key of ["id", "title", "url", "first_seen_at"] as const) expect(first[key]).toBeTruthy();
    expect(first.url).toMatch(/^https?:\/\//);

    // Pagination: next page repeats nothing
    const next = await api.articles({ sourceId: source.id, limit: 5, cursor: page.next_cursor });
    const known = new Set(page.items.map((article) => article.id));
    expect(next.items.length).toBeGreaterThan(0);
    expect(next.items.every((article) => !known.has(article.id))).toBe(true);

    // Accent-insensitive search, plus hostile input that must not break the query
    const found = await api.articles({ q: "POINCARE", sourceId: source.id });
    expect(found.items.length).toBeGreaterThan(0);
    expect((await api.articles({ q: 'NEAR("a" OR * :', sourceId: source.id })).items).toBeDefined();

    // State, counts, detail
    const before = await api.counts();
    expect(before.sources[String(source.id)]).toBe(run.articles_new);
    expect(before.folders[String(folder.id)]).toBe(run.articles_new);
    expect(await api.patchState(first.id, { is_read: true, is_favorite: true })).toEqual({ is_read: true, is_favorite: true });
    const after = await api.counts();
    expect(after.total_unread).toBe(before.total_unread - 1);
    expect(after.favorites).toBe(1);
    const detail = await api.article(first.id);
    expect(detail).toMatchObject({ id: first.id, is_read: true, is_favorite: true, duplicates: [] });

    // Mark all as read (folder scope), then archive without losing articles
    expect((await api.markRead({ folder_id: folder.id })).updated).toBe(run.articles_new - 1);
    expect((await api.counts()).total_unread).toBe(0);
    expect(await api.archiveSource(source.id)).toBeUndefined();
    expect((await api.sources()).some((s) => s.id === source.id)).toBe(false);
    expect((await api.sources(true)).find((s) => s.id === source.id)).toMatchObject({ article_count: run.articles_new });
    expect((await api.articles({ sourceId: source.id, limit: 100 })).items).toHaveLength(run.articles_new);

    // Restore, rename, delete folder -> source becomes unfiled
    expect((await api.patchSource(source.id, { archived: false, name: "Renamed" })).name).toBe("Renamed");
    await api.deleteFolder(folder.id);
    expect((await api.sources()).find((s) => s.id === source.id)?.folder_id).toBeNull();
  });

  it("errors: readable message and status", async () => {
    expect(await api.article(999999).catch((e) => e)).toMatchObject({ status: 404, message: "article not found" });
    expect(await api.markRead({}).catch((e) => e)).toMatchObject({ status: 422 });
    expect(await api.previewSource("ftp://example.org/x").catch((e) => e)).toMatchObject({ status: 422 });
    expect(await api.createFolder("").catch((e) => e)).toMatchObject({ status: 422 });
    const unreachable = await (async () => {
      configureApi({ baseUrl: "http://127.0.0.1:9" });
      try { return await api.health(); } catch (error) { return error; } finally { configureApi({ baseUrl }); }
    })();
    expect(unreachable).toMatchObject({ status: 0 });
  });
});
