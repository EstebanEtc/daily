import { useEffect, useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { SettingsOut } from "../api/types";
import type { Theme } from "../hooks/useTheme";
import { errorMessage } from "../lib/errors";

interface SettingsPageProps {
  theme: Theme;
  onToggleTheme: () => void;
  notify: (message: string, kind?: "info" | "error") => void;
  onSaved: () => void;
}

export function SettingsPage({ theme, onToggleTheme, notify, onSaved }: SettingsPageProps) {
  const [form, setForm] = useState<SettingsOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const load = async () => {
    setError(null);
    try {
      setForm(await api.settings());
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!form) return;
    setSaving(true);
    try {
      const updated = await api.saveSettings(form);
      setForm(updated);
      notify("Settings and editorial profile saved.");
      onSaved();
    } catch (err) {
      notify(errorMessage(err), "error");
    } finally {
      setSaving(false);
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
                  className="short"
                  aria-label="DISCOVER threshold"
                  value={form.relevance_min_for_discover}
                  onChange={(e) => setForm({ ...form, relevance_min_for_discover: Number(e.target.value) })}
                />
              </label>
              <label>
                DAILY threshold (importance)
                <input
                  type="number"
                  min={0}
                  max={10}
                  className="short"
                  aria-label="DAILY threshold"
                  value={form.importance_min_for_daily}
                  onChange={(e) => setForm({ ...form, importance_min_for_daily: Number(e.target.value) })}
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
                  className="short"
                  aria-label="World cap"
                  value={form.max_world}
                  onChange={(e) => setForm({ ...form, max_world: Number(e.target.value) })}
                />
              </label>
              <label>
                Physics & Mathematics
                <input
                  type="number"
                  min={0}
                  max={50}
                  className="short"
                  aria-label="Physics & Mathematics cap"
                  value={form.max_physics_mathematics}
                  onChange={(e) => setForm({ ...form, max_physics_mathematics: Number(e.target.value) })}
                />
              </label>
              <label>
                Scientific Breakthroughs
                <input
                  type="number"
                  min={0}
                  max={50}
                  className="short"
                  aria-label="Scientific Breakthroughs cap"
                  value={form.max_scientific_breakthroughs}
                  onChange={(e) => setForm({ ...form, max_scientific_breakthroughs: Number(e.target.value) })}
                />
              </label>
              <label>
                Something Different
                <input
                  type="number"
                  min={0}
                  max={50}
                  className="short"
                  aria-label="Something Different cap"
                  value={form.max_something_different}
                  onChange={(e) => setForm({ ...form, max_something_different: Number(e.target.value) })}
                />
              </label>
            </div>
          </section>

          <section className="panel">
            <h2>iCloud export</h2>
            <label className="icloud-field">
              <span>Target folder (empty = disabled)</span>
              <input
                type="text"
                aria-label="iCloud folder"
                value={form.icloud_dir}
                onChange={(e) => setForm({ ...form, icloud_dir: e.target.value })}
              />
            </label>
          </section>

          <button type="submit" className="primary" disabled={saving}>
            {saving ? "Saving…" : "Save settings"}
          </button>
        </form>
      )}
    </div>
  );
}
