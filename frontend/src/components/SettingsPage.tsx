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
      notify("Réglages et profil éditorial enregistrés.");
      onSaved();
    } catch (err) {
      notify(errorMessage(err), "error");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="page">
      <h1>Réglages et profil éditorial</h1>

      <section className="panel theme-panel" aria-label="Apparence">
        <div>
          <h2>Apparence</h2>
          <p className="meta">
            Thème actuel : {theme === "dark" ? "Mode obscur (pétrole & crème)" : "Mode clair (crème & pétrole)"}.
          </p>
        </div>
        <button type="button" onClick={onToggleTheme}>
          {theme === "dark" ? "Passer en mode clair" : "Passer en mode obscur"}
        </button>
      </section>

      {error && (
        <div className="panel" role="alert">
          <p className="error">{error}</p>
          <button type="button" onClick={() => void load()}>Réessayer</button>
        </div>
      )}

      {!form && !error && <p className="muted" role="status">Chargement…</p>}

      {form && (
        <form onSubmit={(e) => void submit(e)}>
          <section className="panel">
            <h2>Profil éditorial (config/profile.md)</h2>
            <p className="meta">
              Modifie vos centres d'intérêt injectés dans le prompt d'Ollama. Toute modification déclenche la réévaluation
              des articles récents au prochain passage.
            </p>
            <textarea
              aria-label="Profil éditorial"
              className="profile-editor"
              rows={12}
              value={form.profile}
              onChange={(e) => setForm({ ...form, profile: e.target.value })}
            />
          </section>

          <section className="panel">
            <h2>Seuils de sélection (0 à 10)</h2>
            <p className="meta">Appliqués immédiatement aux évaluations existantes, sans rappeler le modèle.</p>
            <div className="add-fields">
              <label>
                Seuil DISCOVER (pertinence)
                <input
                  type="number"
                  min={0}
                  max={10}
                  className="short"
                  aria-label="Seuil DISCOVER"
                  value={form.relevance_min_for_discover}
                  onChange={(e) => setForm({ ...form, relevance_min_for_discover: Number(e.target.value) })}
                />
              </label>
              <label>
                Seuil DAILY (importance)
                <input
                  type="number"
                  min={0}
                  max={10}
                  className="short"
                  aria-label="Seuil DAILY"
                  value={form.importance_min_for_daily}
                  onChange={(e) => setForm({ ...form, importance_min_for_daily: Number(e.target.value) })}
                />
              </label>
            </div>
          </section>

          <section className="panel">
            <h2>Plafonds DAILY par rubrique</h2>
            <p className="meta">Plafonds souples (aucun minimum imposé).</p>
            <div className="add-fields">
              <label>
                World
                <input
                  type="number"
                  min={0}
                  max={50}
                  className="short"
                  aria-label="Plafond World"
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
                  aria-label="Plafond Physics & Mathematics"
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
                  aria-label="Plafond Scientific Breakthroughs"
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
                  aria-label="Plafond Something Different"
                  value={form.max_something_different}
                  onChange={(e) => setForm({ ...form, max_something_different: Number(e.target.value) })}
                />
              </label>
            </div>
          </section>

          <section className="panel">
            <h2>Export iCloud Drive</h2>
            <label className="icloud-field">
              <span>Dossier cible (vide = désactivé)</span>
              <input
                type="text"
                aria-label="Dossier iCloud"
                value={form.icloud_dir}
                onChange={(e) => setForm({ ...form, icloud_dir: e.target.value })}
              />
            </label>
          </section>

          <button type="submit" className="primary" disabled={saving}>
            {saving ? "Enregistrement…" : "Enregistrer"}
          </button>
        </form>
      )}
    </div>
  );
}
