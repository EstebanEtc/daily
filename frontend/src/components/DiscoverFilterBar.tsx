import type { RefObject } from "react";
import type { CategoryCount, DiscoverDay, Period, SourceOut } from "../api/types";
import type { Route } from "../lib/route";

interface DiscoverFilterBarProps {
  route: Route;
  sources: SourceOut[];
  categories: CategoryCount[];
  days: DiscoverDay[];
  searchText: string;
  searchRef: RefObject<HTMLInputElement | null>;
  onSearchText: (text: string) => void;
  onChange: (patch: Partial<Route>) => void;
}

export function DiscoverFilterBar({
  route, sources, categories, days, searchText, searchRef, onSearchText, onChange,
}: DiscoverFilterBarProps) {
  const activeKey = route.category;
  const knownKeys = new Set(categories.map((c) => c.key ?? "none"));

  return (
    <div className="filters" role="search">
      <input
        ref={searchRef}
        type="search"
        value={searchText}
        onChange={(event) => onSearchText(event.target.value)}
        placeholder="Rechercher dans DISCOVER…"
        aria-label="Rechercher dans DISCOVER"
      />
      <div className="filter-row">
        <button type="button" className="chip" aria-pressed={route.unread} onClick={() => onChange({ unread: !route.unread })}>
          Non lus
        </button>
        <button type="button" className="chip" aria-pressed={route.favorites} onClick={() => onChange({ favorites: !route.favorites })}>
          Favoris
        </button>
        <select
          aria-label="Période"
          value={route.period ?? ""}
          onChange={(event) => onChange({ period: (event.target.value || undefined) as Period | undefined })}
        >
          <option value="">Toute période</option>
          <option value="24h">24 heures</option>
          <option value="7d">7 jours</option>
          <option value="30d">30 jours</option>
        </select>
        <select
          aria-label="Source"
          value={route.sourceId ?? ""}
          onChange={(event) => onChange({ sourceId: event.target.value ? Number(event.target.value) : undefined })}
        >
          <option value="">Toutes sources</option>
          {sources.map((source) => (
            <option key={source.id} value={source.id}>{source.name}</option>
          ))}
        </select>
        <select
          aria-label="Jour de sélection"
          value={route.selectedOn ?? ""}
          onChange={(event) => onChange({ selectedOn: event.target.value || undefined })}
        >
          <option value="">Tous les jours</option>
          {days.map((day) => (
            <option key={day.day} value={day.day}>{day.day} ({day.count})</option>
          ))}
        </select>
      </div>
      {(categories.length > 0 || activeKey) && (
        <div className="theme-chips" role="group" aria-label="Thèmes">
          <button
            type="button"
            className="chip"
            aria-pressed={!activeKey}
            onClick={() => onChange({ category: undefined })}
          >
            Tous
          </button>
          {categories.map((category) => {
            const key = category.key ?? "none";
            return (
              <button
                key={key}
                type="button"
                className="chip"
                aria-pressed={activeKey === key}
                onClick={() => onChange({ category: activeKey === key ? undefined : key })}
              >
                {category.label} ({category.count})
              </button>
            );
          })}
          {activeKey && !knownKeys.has(activeKey) && (
            <button
              type="button"
              className="chip"
              aria-pressed={true}
              onClick={() => onChange({ category: undefined })}
            >
              {activeKey} (0)
            </button>
          )}
        </div>
      )}
    </div>
  );
}
