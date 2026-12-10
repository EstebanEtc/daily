import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { DailyExportResult, DailyGenerateResult, DailyIssueDetail, DailyIssueItemOut, DailyIssueSummary } from "../api/types";
import { errorMessage } from "../lib/errors";

/** Données de l'espace DAILY : liste des numéros archivés, numéro affiché et génération. */
export function useDaily(enabled: boolean, requestedIssueId?: number) {
  const [issues, setIssues] = useState<DailyIssueSummary[]>([]);
  const [issue, setIssue] = useState<DailyIssueDetail | null>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [error, setError] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);

  const loadList = useCallback(async (): Promise<DailyIssueSummary[]> => {
    const list = await api.dailyIssues();
    setIssues(list);
    return list;
  }, []);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    const controller = new AbortController();
    setStatus("loading");
    setError(null);

    (async () => {
      try {
        const list = await loadList();
        if (cancelled) return;
        const targetId = requestedIssueId ?? list[0]?.id;
        if (!targetId) {
          setIssue(null);
          setStatus("ready");
          return;
        }
        const detail = await api.dailyIssue(targetId, controller.signal);
        if (cancelled) return;
        setIssue(detail);
        setStatus("ready");
      } catch (err) {
        if (cancelled || controller.signal.aborted) return;
        setError(errorMessage(err));
        setStatus("error");
      }
    })();

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [enabled, requestedIssueId, loadList]);

  const generate = useCallback(async (): Promise<DailyGenerateResult> => {
    setGenerating(true);
    try {
      const result = await api.generateDaily();
      if (result.created && result.issue) {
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
    const result = await api.exportDaily(issueId);
    if (result.exported) {
      setIssue((current) => (current && current.id === issueId ? { ...current, exported_path: result.exported_path } : current));
      await loadList();
    }
    return result;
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

  return { issues, issue, status, error, generating, generate, exportIssue, patchItem };
}
