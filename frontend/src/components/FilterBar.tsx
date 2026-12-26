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
  onClearFilters?: () => void;
  onMarkAllRead: () => void;
}

export function FilterBar({
  route, categories, searchText, searchRef, markAllLabel, onSearchText, onChange, onClearFilters, onMarkAllRead,
}: FilterBarProps) {
  const hasActiveFilters = Boolean(
    searchText.trim() || route.unread || route.favorites || route.period || route.category || route.status || route.duplicates,
  );
  return (
    <div className="filters" role="search">
      <input
        ref={searchRef}
        type="search"
        value={searchText}
        onChange={(event) => onSearchText(event.target.value)}
        placeholder='Search… (e.g. "black hole" -podcast)'
        aria-label="Search articles"
      />
      <div className="filter-row">
        <button type="button" className="chip" aria-pressed={route.unread} onClick={() => onChange({ unread: !route.unread })}>
          Unread
        </button>
        <button type="button" className="chip" aria-pressed={route.favorites} onClick={() => onChange({ favorites: !route.favorites })}>
          Favorites
        </button>
        <select
          aria-label="Period"
          value={route.period ?? ""}
          onChange={(event) => onChange({ period: (event.target.value || undefined) as Period | undefined })}
        >
          <option value="">All time</option>
          <option value="24h">Today</option>
          <option value="7d">7 days</option>
          <option value="30d">30 days</option>
        </select>
        {categories.length > 0 && (
          <select
            aria-label="Category"
            value={route.category ?? ""}
            onChange={(event) => onChange({ category: event.target.value || undefined })}
          >
            <option value="">All categories</option>
            {categories.map((category) => (
              <option key={category.key} value={category.key}>{category.label}</option>
            ))}
          </select>
        )}
        <select
          aria-label="AI status"
          value={route.status ?? ""}
          onChange={(event) => onChange({ status: (event.target.value || undefined) as FeedStatus | undefined })}
        >
          <option value="">All articles</option>
          <option value="relevant">DISCOVER (relevant)</option>
          <option value="daily">DAILY (briefing)</option>
        </select>
        <label className="check">
          <input type="checkbox" checked={route.duplicates} onChange={(event) => onChange({ duplicates: event.target.checked })} />
          Show duplicates
        </label>
        {hasActiveFilters && onClearFilters && (
          <button type="button" className="link-button" onClick={onClearFilters}>
            Clear filters
          </button>
        )}
        <button type="button" className="link-button" onClick={onMarkAllRead}>
          {markAllLabel}
        </button>
      </div>
    </div>
  );
}
