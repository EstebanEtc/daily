import type { RefObject } from "react";
import type { CategoryOut, FeedStatus, Period } from "../api/types";
import type { Route } from "../lib/route";

interface FilterBarProps {
  route: Route;
  categories: CategoryOut[];
  searchText: string;
  searchRef: RefObject<HTMLInputElement | null>;
  markAllLabel: string;
  onSearchText: (text: string) => void;
  onChange: (patch: Partial<Route>) => void;
  onMarkAllRead: () => void;
}

export function FilterBar({
  route, categories, searchText, searchRef, markAllLabel, onSearchText, onChange, onMarkAllRead,
}: FilterBarProps) {
  return (
    <div className="filters" role="search">
      <input
        ref={searchRef}
        type="search"
        value={searchText}
        onChange={(event) => onSearchText(event.target.value)}
        placeholder='Rechercher… (ex. "trou noir" -podcast)'
        aria-label="Rechercher dans les articles"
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
        {categories.length > 0 && (
          <select
            aria-label="Catégorie"
            value={route.category ?? ""}
            onChange={(event) => onChange({ category: event.target.value || undefined })}
          >
            <option value="">Toutes catégories</option>
            {categories.map((category) => (
              <option key={category.key} value={category.key}>{category.label}</option>
            ))}
          </select>
        )}
        <select
          aria-label="Sélection IA"
          value={route.status ?? ""}
          onChange={(event) => onChange({ status: (event.target.value || undefined) as FeedStatus | undefined })}
        >
          <option value="">Toute sélection</option>
          <option value="relevant">Pertinent (DISCOVER)</option>
          <option value="daily">Important (DAILY)</option>
        </select>
        <label className="check">
          <input type="checkbox" checked={route.duplicates} onChange={(event) => onChange({ duplicates: event.target.checked })} />
          Afficher les doublons
        </label>
        <button type="button" className="link-button" onClick={onMarkAllRead}>
          {markAllLabel}
        </button>
      </div>
    </div>
  );
}
