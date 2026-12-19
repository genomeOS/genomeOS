/**
 * The explorer's single page heading and its catalog-loading dock (Atlas
 * design §11; mobile sheets design 2026-10-07 §A.1.11): exactly one <h1>,
 * visually hidden on phones. A comparison panel renders none: /app/compare/
 * has its own <h1>, and each panel is titled by its <h2>.
 */

import { useContext } from 'react';

import { AtlasScope } from './AtlasScope';
import { MOBILE_QUERY, useMediaQuery } from './useMediaQuery';

export function ExplorerHeading() {
  const isMobile = useMediaQuery(MOBILE_QUERY);
  const inComparison = useContext(AtlasScope) !== null;
  if (inComparison) return null;
  return (
    <h1 className={isMobile ? 'visually-hidden' : undefined}>
      Explore human genetic variation
    </h1>
  );
}

export function ControlsLoading() {
  return (
    <aside className="atlas-controls atlas-controls--loading">
      <p className="atlas-kicker atlas-kicker--brand">
        <span className="brand-name">genomeOS</span> Atlas
      </p>
      <ExplorerHeading />
      <p>Loading the public catalog…</p>
    </aside>
  );
}
