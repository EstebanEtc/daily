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
      ? `Annulé · ${plural(run.articles_evaluated, "article évalué", "articles évalués")}.`
      : "Exécution annulée.";
  }
  if (run.status === "failed") {
    const what = evalOnly ? "de l'évaluation" : "de la collecte";
    return `Échec ${what}${run.error ? ` : ${run.error}` : ""}.`;
  }
  if (evalOnly) {
    if (run.articles_evaluated === 0) return "Aucun article à évaluer";
    const rel = `${run.articles_relevant} pertinent${run.articles_relevant > 1 ? "s" : ""}`;
    return `${plural(run.articles_evaluated, "article évalué", "articles évalués")} (${rel})`;
  }
  const news = run.articles_new > 0 ? plural(run.articles_new, "nouvel article", "nouveaux articles") : "Rien de nouveau";
  const parts = [news];
  if (run.feeds_failed > 0) parts.push(plural(run.feeds_failed, "source en échec", "sources en échec"));
  if (run.articles_evaluated > 0) {
    const rel = `${run.articles_relevant} pertinent${run.articles_relevant > 1 ? "s" : ""}`;
    parts.push(`${run.articles_evaluated} évalué${run.articles_evaluated > 1 ? "s" : ""} (${rel})`);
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
 * Lance une collecte et/ou une évaluation en arrière-plan et la suit jusqu'à sa fin.
 * Si une exécution est déjà en cours (409), suit celle-là au lieu d'en démarrer une autre.
 */
export function useCollect(onFinished: (run: RunOut) => void, pollIntervalMs = 1000) {
  const [state, setState] = useState<CollectState>({ phase: "idle", run: null, message: null });
  const timer = useRef<number | undefined>(undefined);
  const alive = useRef(true);
  const busy = useRef(false);
  const onFinishedRef = useRef(onFinished);
  onFinishedRef.current = onFinished;

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      window.clearTimeout(timer.current);
    };
  }, []);

  const follow = useCallback(
    async (runId: number): Promise<void> => {
      try {
        const run = await api.run(runId);
        if (!alive.current) return;
        if (run.status === "running") {
          setState({ phase: "running", run, message: null });
          timer.current = window.setTimeout(() => void follow(runId), pollIntervalMs);
          return;
        }
        busy.current = false;
        setState({ phase: run.status === "failed" ? "error" : "done", run, message: summarizeRun(run) });
        onFinishedRef.current(run);
      } catch (error) {
        busy.current = false;
        if (alive.current) setState({ phase: "error", run: null, message: errorMessage(error) });
      }
    },
    [pollIntervalMs],
  );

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
      /* si elle vient de se terminer, le prochain polling fermera l'état */
    }
  }, [state.run?.id]);

  return { ...state, start, startEvaluate, cancel };
}
