import { createElement, type ReactElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import {
  comparisonQueries,
  comparisonSearch,
  sameNavigation,
} from '../src/atlas/comparison';
import type { AtlasCatalog } from '../src/atlas/contracts';
import {
  BASEMAP_IDS,
  TERRAIN_IDS,
  type BasemapId,
  type TerrainId,
} from '../src/atlas/earth-style-catalog';
import { parseExplorerState } from '../src/atlas/url-state';
import { AtlasScope } from '../src/components/atlas/AtlasScope';
import { InferredSurfaceControls } from '../src/components/atlas/InferredSurfaceControls';
import { MapStyleControls } from '../src/components/atlas/MapStyleControls';
import { ReliefControl } from '../src/components/atlas/ReliefControl';
import { EscapeStackProvider } from '../src/components/atlas/useEscapeStack';

describe('comparison navigation contract', () => {
  const a = {
    view: 'globe' as const,
    camera: { lon: 20, lat: 10, height: 1000000, heading: 0, pitch: -90 },
  };
  it('round-trips both complete independent panel queries', () => {
    const left = 'entity=hbs-rs334&version=v3%2Fmap-2026-08&metric=post_mean';
    const right =
      'entity=g6pd-deficiency&version=v3%2Fmap-2026-08&metric=post_sd';
    expect(comparisonQueries(comparisonSearch(left, right))).toEqual({
      left,
      right,
    });
  });
  it('treats circular camera angles as the same orientation', () => {
    expect(
      sameNavigation(a, {
        ...a,
        camera: { ...a.camera, heading: 360, lon: 380 },
      }),
    ).toBe(true);
  });
  it('does not substitute missing selections or versions', () => {
    expect(comparisonQueries('')).toBeNull();
    expect(() => comparisonQueries('left=entity%3Dx')).toThrow();
    expect(() =>
      comparisonQueries(comparisonSearch('entity=x', 'entity=y')),
    ).toThrow();
  });
  it('ignores only insignificant serialization noise, not zoom or view changes', () => {
    expect(
      sameNavigation(a, {
        ...a,
        camera: { ...a.camera, height: a.camera.height + 0.1 },
      }),
    ).toBe(true);
    expect(
      sameNavigation(a, {
        ...a,
        camera: { ...a.camera, height: a.camera.height * 2 },
      }),
    ).toBe(false);
    expect(sameNavigation(a, { ...a, view: 'map' })).toBe(false);
    expect(sameNavigation(a, { ...a, camera: { ...a.camera, lon: NaN } })).toBe(
      false,
    );
  });
});

describe('comparison panels keep their control ids apart', () => {
  const catalog = {
    artifacts: [
      { data_version: 'map-2026-08', id: 'hbs-rs334', model_version: 'v1' },
    ],
  } as AtlasCatalog;
  const noop = () => {};
  // World Terrain with elevation on, so every conditional note main added since #432's base is
  // rendered: the draped elevation note, the day/night note and the relief warning.
  const { state } = parseExplorerState(
    'elevation=true&exaggeration=2&geometry=extruded&terrain=world-terrain&relief=3',
    catalog,
  );
  const available = <T extends string>(ids: readonly T[]) =>
    Object.fromEntries(ids.map((id) => [id, true])) as Record<T, boolean>;
  const controls: ReactElement[] = [
    createElement(MapStyleControls, {
      appliedTerrain: 'world-terrain',
      capabilities: {
        basemaps: available<BasemapId>(BASEMAP_IDS),
        terrains: available<TerrainId>(TERRAIN_IDS),
      },
      disabled: false,
      state,
      onBasemap: noop,
      onBasemapBrightness: noop,
      onBasemapOpacity: noop,
      onCountryBorderColor: noop,
      onCountryBorderOpacity: noop,
      onDayNightLighting: noop,
      onEarthOpacity: noop,
      onOceanColor: noop,
      onRelief: noop,
      onTerrain: noop,
      onView: noop,
    }),
    createElement(InferredSurfaceControls, {
      disabled: false,
      draped: true,
      state,
      onEdgeColorMode: noop,
      onEdgeFixedColor: noop,
      onElevation: noop,
      onExaggeration: noop,
      onGeometry: noop,
      onPalette: noop,
      onSurfaceOpacity: noop,
    }),
    createElement(ReliefControl, {
      disabled: false,
      relief: 5,
      requested: 'world-terrain',
      terrain: 'world-terrain',
      view: 'map',
      onRelief: noop,
    }),
  ];
  const render = (scope: string | null) =>
    renderToStaticMarkup(
      createElement(
        AtlasScope.Provider,
        { value: scope },
        createElement(EscapeStackProvider, null, ...controls),
      ),
    );
  /** Every id an id, for, name or aria-describedby attribute names. */
  const references = (html: string) =>
    [...html.matchAll(/\s(?:id|for|name|aria-describedby)="([^"]*)"/g)].flatMap(
      ([, value]) => value!.split(/\s+/),
    );

  it('prefixes every named control and note with the panel scope', () => {
    const html = render('comparison-left');
    const named = references(html).filter((id) => id.includes('atlas-'));
    expect(named.length).toBeGreaterThan(10);
    expect(named.filter((id) => !id.startsWith('comparison-left-'))).toEqual(
      [],
    );
    // The notes that only appear with World Terrain are among them.
    for (const note of [
      'atlas-day-night-lighting-note',
      'atlas-data-height-draped',
      'atlas-data-height-note',
    ])
      expect(named).toContain(`comparison-left-${note}`);
    expect(
      named.some((id) => id.startsWith('comparison-left-atlas-relief')),
    ).toBe(true);
  });

  it('leaves /app/ ids unprefixed', () => {
    const named = references(render(null)).filter((id) =>
      id.includes('atlas-'),
    );
    expect(named.length).toBeGreaterThan(10);
    expect(named.filter((id) => id.startsWith('comparison-'))).toEqual([]);
  });
});
