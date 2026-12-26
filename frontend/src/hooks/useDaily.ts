import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { DailyExportResult, DailyGenerateResult, DailyIssueDetail, DailyIssueItemOut, DailyIssueSummary } from "../api/types";
import { errorMessage } from "../lib/errors";

/** DAILY view data: list of archived issues, currently displayed issue, and generation. */
export function useDaily(enabled: boolean, requestedIssueId?: number) {
  const [issues, setIssues] = useState<DailyIssueSummary[]>([]);
  const [issue, setIssue] = useState<DailyIssueDetail | null>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [error, setError] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [reloadTick, setReloadTick] = useState(0);
  const lastGeneratedId = useRef<number | null>(null);

  const loadList = useCallback(async (signal?: AbortSignal): Promise<DailyIssueSummary[]> => {
    const list = await api.dailyIssues(60, signal);
    if (!signal?.aborted) setIssues(list);
    return list;
  }, []);

  const retry = useCallback(() => {
    lastGeneratedId.current = null;
    setReloadTick((tick) => tick + 1);
  }, []);

  useEffect(() => {
    if (!enabled) return;
    if (requestedIssueId !== undefined && lastGeneratedId.current === requestedIssueId) {
      lastGeneratedId.current = null;
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    setIssue(null);
    setStatus("loading");
    setError(null);

    (async () => {
      try {
        const list = await api.dailyIssues(60, controller.signal);
        if (cancelled || controller.signal.aborted) return;
        setIssues(list);
        const targetId = requestedIssueId ?? list[0]?.id;
        if (!targetId) {
          setIssue(null);
          setStatus("ready");
          return;
        }
        const detail = await api.dailyIssue(targetId, controller.signal);
        if (cancelled || controller.signal.aborted) return;
        setIssue(detail);
        setStatus("ready");
      } catch (err) {
        if (cancelled || controller.signal.aborted) return;
        setIssue(null);
        setError(errorMessage(err));
        setStatus("error");
      }
    })();

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [enabled, requestedIssueId, reloadTick]);

  const generate = useCallback(async (): Promise<DailyGenerateResult> => {
    setGenerating(true);
    try {
      const result = await api.generateDaily();
      if (result.created && result.issue) {
        lastGeneratedId.current = result.issue.id;
        setIssue(result.issue);
        setStatus("ready");
        setError(null);
        await loadList();
      }
      return result;
    } finally {
      setGenerating(false);
    }
  }, [loadList]);

  const exportIssue = useCallback(async (issueId: number): Promise<DailyExportResult> => {
    setExporting(true);
    try {
      const result = await api.exportDaily(issueId);
      if (result.exported) {
        setIssue((current) => (current && current.id === issueId ? { ...current, exported_path: result.exported_path } : current));
        await loadList();
      }
      return result;
    } finally {
      setExporting(false);
    }
  }, [loadList]);

  const patchItem = useCallback((articleId: number, patch: Partial<DailyIssueItemOut>) => {
    setIssue((current) => {
      if (!current) return current;
      return {
        ...current,
        sections: current.sections.map((section) => ({
          ...section,
          items: section.items.map((item) => (item.id === articleId ? { ...item, ...patch } : item)),
        })),
      };
    });
  }, []);

  return { issues, issue, status, error, generating, exporting, retry, generate, exportIssue, patchItem };
}
