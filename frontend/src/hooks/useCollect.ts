import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api } from "../api/client";
import type { RunOut } from "../api/types";
import { errorMessage } from "../lib/errors";
import { plural } from "../lib/format";

export interface CollectState {
  phase: "idle" | "running" | "done" | "error";
  run: RunOut | null;
  message: string | null;
}

export function summarizeRun(run: RunOut): string {
  const evalOnly = run.feeds_total === 0;
  if (run.status === "cancelled") {
    return run.articles_evaluated > 0
      ? `Cancelled · ${plural(run.articles_evaluated, "article evaluated", "articles evaluated")}.`
      : "Run cancelled.";
  }
  if (run.status === "failed") {
    const what = evalOnly ? "Evaluation" : "Collection";
    return `${what} failed${run.error ? `: ${run.error}` : ""}.`;
  }
  if (evalOnly) {
    if (run.articles_evaluated === 0) return "No articles to evaluate";
    const rel = `${run.articles_relevant} relevant`;
    return `${plural(run.articles_evaluated, "article evaluated", "articles evaluated")} (${rel})`;
  }
  const news = run.articles_new > 0 ? plural(run.articles_new, "new article", "new articles") : "Nothing new";
  const parts = [news];
  if (run.feeds_failed > 0) parts.push(plural(run.feeds_failed, "failed source", "failed sources"));
  if (run.articles_evaluated > 0) {
    const rel = `${run.articles_relevant} relevant`;
    parts.push(`${run.articles_evaluated} evaluated (${rel})`);
  }
  if (run.note) parts.push(run.note);
  return parts.join(" · ");
}

function runIdOf(detail: unknown): number | null {
  if (detail && typeof detail === "object" && "run_id" in detail && typeof (detail as { run_id: unknown }).run_id === "number") {
    return (detail as { run_id: number }).run_id;
  }
  return null;
}

/**
 * Starts a collection and/or evaluation run in the background and polls until finished.
 * If a run is already in progress (409), follows that one instead of starting another.
 */
export function useCollect(onFinished: (run: RunOut) => void, pollIntervalMs = 1000) {
  const [state, setState] = useState<CollectState>({ phase: "idle", run: null, message: null });
  const timer = useRef<number | undefined>(undefined);
  const pollController = useRef<AbortController | null>(null);
  const alive = useRef(true);
  const busy = useRef(false);
  const onFinishedRef = useRef(onFinished);
  onFinishedRef.current = onFinished;

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      busy.current = false;
      window.clearTimeout(timer.current);
      pollController.current?.abort();
      pollController.current = null;
    };
  }, []);

  const follow = useCallback(
    async (runId: number): Promise<void> => {
      pollController.current?.abort();
      const controller = new AbortController();
      pollController.current = controller;
      try {
        const run = await api.run(runId, controller.signal);
        if (!alive.current || controller.signal.aborted) return;
        if (run.status === "running") {
          setState({ phase: "running", run, message: null });
          timer.current = window.setTimeout(() => void follow(runId), pollIntervalMs);
          return;
        }
        busy.current = false;
        setState({ phase: run.status === "failed" ? "error" : "done", run, message: summarizeRun(run) });
        onFinishedRef.current(run);
      } catch (error) {
        if (!alive.current || controller.signal.aborted) return;
        busy.current = false;
        setState({ phase: "error", run: null, message: errorMessage(error) });
      } finally {
        if (pollController.current === controller) pollController.current = null;
      }
    },
    [pollIntervalMs],
  );

  // Resume live progress if the page reloads while a run is already active.
  useEffect(() => {
    const controller = new AbortController();
    api
      .latestRun(controller.signal)
      .then((run) => {
        if (!alive.current || controller.signal.aborted || busy.current) return;
        if (run.status === "running") {
          busy.current = true;
          setState({ phase: "running", run, message: null });
          void follow(run.id);
        }
      })
      .catch(() => {
        /* 404 (no runs yet), network error, or abort: silently ignore */
      });
    return () => controller.abort();
  }, [follow]);

  const launch = useCallback(
    async (action: () => Promise<{ run_id: number }>) => {
      if (busy.current) return;
      busy.current = true;
      setState({ phase: "running", run: null, message: null });
      try {
        const { run_id: runId } = await action();
        await follow(runId);
      } catch (error) {
        const existing = error instanceof ApiError && error.status === 409 ? runIdOf(error.detail) : null;
        if (existing !== null) {
          await follow(existing);
          return;
        }
        busy.current = false;
        if (alive.current) setState({ phase: "error", run: null, message: errorMessage(error) });
      }
    },
    [follow],
  );

  const start = useCallback(
    (sourceIds?: number[], options: { evaluate?: boolean } = {}) =>
      launch(() => api.startCollect(sourceIds, options)),
    [launch],
  );

  const startEvaluate = useCallback((limit?: number) => launch(() => api.startEvaluate(limit)), [launch]);

  const cancel = useCallback(async () => {
    const runId = state.run?.id;
    if (!runId) return;
    try {
      await api.cancelRun(runId);
    } catch {
      /* if it just finished, the next poll will clear the state */
    }
  }, [state.run?.id]);

  return { ...state, start, startEvaluate, cancel };
}
