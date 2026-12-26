import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { SettingsOut, SettingsPut } from "../api/types";
import type { Theme } from "../hooks/useTheme";
import { errorMessage } from "../lib/errors";

interface SettingsPageProps {
  theme: Theme;
  onToggleTheme: () => void;
  notify: (message: string, kind?: "info" | "error") => void;
  onSaved: () => void;
}

type NumericSettingKey =
  | "relevance_min_for_discover"
  | "importance_min_for_daily"
  | "max_world"
  | "max_physics_mathematics"
  | "max_scientific_breakthroughs"
  | "max_something_different";

interface SettingsForm {
  profile: string;
  relevance_min_for_discover: string;
  importance_min_for_daily: string;
  max_world: string;
  max_physics_mathematics: string;
  max_scientific_breakthroughs: string;
  max_something_different: string;
  icloud_dir: string;
  ollama_model: string;
  available_models: string[];
  supports_ollama_model: boolean;
}

function toForm(settings: SettingsOut): SettingsForm {
  const supportsOllamaModel = typeof settings.ollama_model === "string";
  return {
    profile: settings.profile ?? "",
    relevance_min_for_discover: String(settings.relevance_min_for_discover ?? 7),
    importance_min_for_daily: String(settings.importance_min_for_daily ?? 7),
    max_world: String(settings.max_world ?? 10),
    max_physics_mathematics: String(settings.max_physics_mathematics ?? 5),
    max_scientific_breakthroughs: String(settings.max_scientific_breakthroughs ?? 3),
    max_something_different: String(settings.max_something_different ?? 1),
    icloud_dir: settings.icloud_dir ?? "",
    ollama_model: supportsOllamaModel ? settings.ollama_model : "",
    available_models: Array.isArray(settings.available_models) ? settings.available_models : [],
    supports_ollama_model: supportsOllamaModel,
  };
}

function formSnapshot(form: SettingsForm): string {
  return JSON.stringify({
    profile: form.profile,
    relevance_min_for_discover: form.relevance_min_for_discover.trim(),
    importance_min_for_daily: form.importance_min_for_daily.trim(),
    max_world: form.max_world.trim(),
    max_physics_mathematics: form.max_physics_mathematics.trim(),
    max_scientific_breakthroughs: form.max_scientific_breakthroughs.trim(),
    max_something_different: form.max_something_different.trim(),
    icloud_dir: form.icloud_dir,
    ollama_model: form.ollama_model.trim(),
  });
}

function parseIntInRange(raw: string, label: string, min: number, max: number): number | string {
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) return `${label} must be a whole number between ${min} and ${max}.`;
  const value = Number(trimmed);
  if (!Number.isInteger(value) || value < min || value > max) {
    return `${label} must be a whole number between ${min} and ${max}.`;
  }
  return value;
}

export function SettingsPage({ theme, onToggleTheme, notify, onSaved }: SettingsPageProps) {
  const [form, setForm] = useState<SettingsForm | null>(null);
  const [savedSnapshot, setSavedSnapshot] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const loadController = useRef<AbortController | null>(null);
  const mounted = useRef(true);

  const isDirty = form !== null && savedSnapshot !== null && formSnapshot(form) !== savedSnapshot;

  useEffect(() => {
    if (!isDirty) return;
    const handler = (event: BeforeUnloadEvent) => {
      event.preventDefault();
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [isDirty]);

  const load = useCallback(async () => {
    loadController.current?.abort();
    const controller = new AbortController();
    loadController.current = controller;
    setError(null);
    try {
      const settings = await api.settings(controller.signal);
      if (!mounted.current || controller.signal.aborted) return;
      const loaded = toForm(settings);
      setForm(loaded);
      setSavedSnapshot(formSnapshot(loaded));
    } catch (err) {
      if (!mounted.current || controller.signal.aborted) return;
      setError(errorMessage(err));
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    void load();
    return () => {
      mounted.current = false;
      loadController.current?.abort();
    };
  }, [load]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!form) return;

    const fields: Array<[NumericSettingKey, string, number, number]> = [
      ["relevance_min_for_discover", "DISCOVER threshold", 0, 10],
      ["importance_min_for_daily", "DAILY threshold", 0, 10],
      ["max_world", "World cap", 0, 50],
      ["max_physics_mathematics", "Physics & Mathematics cap", 0, 50],
      ["max_scientific_breakthroughs", "Scientific Breakthroughs cap", 0, 50],
      ["max_something_different", "Something Different cap", 0, 50],
    ];
    const parsed: Partial<Record<NumericSettingKey, number>> = {};
    for (const [key, label, min, max] of fields) {
      const result = parseIntInRange(form[key], label, min, max);
      if (typeof result === "string") {
        notify(result, "error");
        return;
      }
      parsed[key] = result;
    }

    if (form.supports_ollama_model && !form.ollama_model.trim()) {
      notify("Ollama model cannot be empty.", "error");
      return;
    }

    const payload: SettingsPut = {
      profile: form.profile,
      relevance_min_for_discover: parsed.relevance_min_for_discover!,
      importance_min_for_daily: parsed.importance_min_for_daily!,
      max_world: parsed.max_world!,
      max_physics_mathematics: parsed.max_physics_mathematics!,
      max_scientific_breakthroughs: parsed.max_scientific_breakthroughs!,
      max_something_different: parsed.max_something_different!,
      icloud_dir: form.icloud_dir,
      ...(form.supports_ollama_model ? { ollama_model: form.ollama_model.trim() } : {}),
    };

    setSaving(true);
    try {
      const updated = await api.saveSettings(payload);
      if (!mounted.current) return;
      const saved = toForm(updated);
      setForm(saved);
      setSavedSnapshot(formSnapshot(saved));
      notify("Settings and editorial profile saved.");
      onSaved();
    } catch (err) {
      if (!mounted.current) return;
      notify(errorMessage(err), "error");
    } finally {
      if (mounted.current) setSaving(false);
    }
  };

  return (
    <div className="page">
      <h1>Settings &amp; Editorial Profile</h1>

      <section className="panel theme-panel" aria-label="Appearance">
        <div>
          <h2>Appearance</h2>
          <p className="meta">
            Current theme: {theme === "dark" ? "Dark mode (petrol & cream)" : "Light mode (cream & petrol)"}.
          </p>
        </div>
        <button type="button" onClick={onToggleTheme}>
          {theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
        </button>
      </section>

      {error && (
        <div className="panel" role="alert">
          <p className="error">{error}</p>
          <button type="button" onClick={() => void load()}>Retry</button>
        </div>
      )}

      {!form && !error && <p className="muted" role="status">Loading…</p>}

      {form && (
        <form onSubmit={(e) => void submit(e)}>
          <section className="panel">
            <h2>Editorial profile (config/profile.md)</h2>
            <p className="meta">
              Edit the interests injected into the Ollama prompt. Any change triggers re-evaluation
              of recent articles on the next run.
            </p>
            <textarea
              aria-label="Editorial profile"
              className="profile-editor"
              rows={12}
              value={form.profile}
              onChange={(e) => setForm({ ...form, profile: e.target.value })}
            />
          </section>

          <section className="panel">
            <h2>Selection thresholds (0 to 10)</h2>
            <p className="meta">Applied immediately to existing evaluations, without calling the model again.</p>
            <div className="add-fields">
              <label>
                DISCOVER threshold (relevance)
                <input
                  type="number"
                  min={0}
                  max={10}
                  step={1}
                  className="short"
                  aria-label="DISCOVER threshold"
                  value={form.relevance_min_for_discover}
                  onChange={(e) => setForm({ ...form, relevance_min_for_discover: e.target.value })}
                />
              </label>
              <label>
                DAILY threshold (importance)
                <input
                  type="number"
                  min={0}
                  max={10}
                  step={1}
                  className="short"
                  aria-label="DAILY threshold"
                  value={form.importance_min_for_daily}
                  onChange={(e) => setForm({ ...form, importance_min_for_daily: e.target.value })}
                />
              </label>
            </div>
          </section>

          <section className="panel">
            <h2>Section caps</h2>
            <p className="meta">Soft caps (no minimum enforced).</p>
            <div className="add-fields">
              <label>
                World
                <input
                  type="number"
                  min={0}
                  max={50}
                  step={1}
                  className="short"
                  aria-label="World cap"
                  value={form.max_world}
                  onChange={(e) => setForm({ ...form, max_world: e.target.value })}
                />
              </label>
              <label>
                Physics & Mathematics
                <input
                  type="number"
                  min={0}
                  max={50}
                  step={1}
                  className="short"
                  aria-label="Physics & Mathematics cap"
                  value={form.max_physics_mathematics}
                  onChange={(e) => setForm({ ...form, max_physics_mathematics: e.target.value })}
                />
              </label>
              <label>
                Scientific Breakthroughs
                <input
                  type="number"
                  min={0}
                  max={50}
                  step={1}
                  className="short"
                  aria-label="Scientific Breakthroughs cap"
                  value={form.max_scientific_breakthroughs}
                  onChange={(e) => setForm({ ...form, max_scientific_breakthroughs: e.target.value })}
                />
              </label>
              <label>
                Something Different
                <input
                  type="number"
                  min={0}
                  max={50}
                  step={1}
                  className="short"
                  aria-label="Something Different cap"
                  value={form.max_something_different}
                  onChange={(e) => setForm({ ...form, max_something_different: e.target.value })}
                />
              </label>
            </div>
          </section>

          <section className="panel">
            <h2>Local AI model (Ollama)</h2>
            {!form.supports_ollama_model ? (
              <p className="meta">
                Restart the DAILY server to enable changing the Ollama model from Settings.
              </p>
            ) : form.available_models.length > 0 ? (
              <label className="icloud-field">
                <span>Model</span>
                <select
                  aria-label="Ollama model"
                  value={form.ollama_model}
                  onChange={(e) => setForm({ ...form, ollama_model: e.target.value })}
                >
                  {(form.ollama_model && !form.available_models.includes(form.ollama_model)
                    ? [form.ollama_model, ...form.available_models]
                    : form.available_models
                  ).map((model) => (
                    <option key={model} value={model}>{model}</option>
                  ))}
                </select>
              </label>
            ) : (
              <>
                <p className="meta">
                  Ollama is unreachable right now. Enter a model name manually or start Ollama and reload.
                </p>
                <label className="icloud-field">
                  <span>Model</span>
                  <input
                    type="text"
                    aria-label="Ollama model"
                    value={form.ollama_model}
                    onChange={(e) => setForm({ ...form, ollama_model: e.target.value })}
                  />
                </label>
              </>
            )}
          </section>

          <section className="panel">
            <h2>Export folder (iCloud, Dropbox, Syncthing…)</h2>
            <label className="icloud-field">
              <span>Target folder (empty = disabled)</span>
              <input
                type="text"
                aria-label="Export folder"
                value={form.icloud_dir}
                onChange={(e) => setForm({ ...form, icloud_dir: e.target.value })}
              />
            </label>
          </section>

          <div className="settings-actions">
            <button type="submit" className="primary" disabled={saving}>
              {saving ? "Saving…" : "Save settings"}
            </button>
            {isDirty && <span className="unsaved-note" role="status">Unsaved changes</span>}
          </div>
        </form>
      )}
    </div>
  );
}
