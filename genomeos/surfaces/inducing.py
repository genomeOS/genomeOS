"""Inducing-point placement for the surface fit (design §6, §7; #333, #280, #399).

The inducing field's locations are either H3 cells promoted where observations are dense
(``h3_inducing_points``) or k-means centroids of the observations (``inducing_points``). Both are
deterministic given the observations and the seed, and no platform's float noise may change
which cells are chosen (#280, #399). Pure functions, with no I/O (§5).
"""

from __future__ import annotations

import warnings

import numpy as np

from genomeos.surfaces.config import EARTH_RADIUS_KM
from genomeos.surfaces.sphere import _great_circle_km, to_unit_sphere

#: Inducing candidates are compared on distance rounded to this many decimals of a km (1 mm).
#: Cells collocated with observations sit 0 to ~1e-12 km from them, and that residue is libm
#: noise that differs by platform: ranking on it let the same config, data and seed select a
#: different basis on macOS than on Linux (#280). 1 mm is far below any spacing on §6's ladder,
#: so no real distance difference is erased. Rounding narrows the window for a flip to values
#: straddling a 1 mm boundary; it cannot close it, and a tie that straddles one is still possible.
DISTANCE_TIE_DECIMALS = 6

#: Below this length the observations' mean direction on the sphere is rounding noise, not a
#: direction, and `_maximin_fill` anchors on candidate 0 instead (#399). Real geographies sit near
#: 0.1-1; data in exact balance gives ~1e-17.
ANCHOR_MIN_PULL = 1e-9


def h3_inducing_points(
    lat: np.ndarray,
    lon: np.ndarray,
    n_inducing: int,
    reach_km: float,
) -> np.ndarray:
    """Inducing points on the H3 geodesic sphere, promoted where observations are dense.

    H3 tiles the sphere by subdividing an icosahedron, so cells are near-uniform in area and
    there is no polar pile-up — the failure mode of a lat/lon grid, where cells collapse to
    slivers at the poles and the model spends degrees of freedom on the Arctic. The inducing
    points are then the same cells §6 renders.

    Cells are seeded at the coarse end of §6's ladder within `reach_km` of an observation, then
    promoted to their children where the local observation count justifies it — §7's
    resolution-promotion rule applied to the *model* and not only to the mask.

    **Selection is by distance to the nearest observation, never by H3 index order.** Truncating
    a sorted index is geographically arbitrary: it once selected a contiguous block on a single
    icosahedral face, putting every inducing point in the Arctic a median 8,800 km from the data
    while looking beautifully uniform. Uniform spacing is necessary and nowhere near sufficient.

    Distances are compared at `DISTANCE_TIE_DECIMALS`. Candidates clearly nearer than the
    budget's cut are kept outright; the tier that ties *at* the cut — typically cells collocated
    with observations, more of them than the budget — is settled by maximin spacing
    (`_maximin_fill`), not by float noise and not by index (#280).
    """
    import h3

    from genomeos.geo.h3util import RESOLUTION_LADDER, _haversine_km, cells_within_km

    if n_inducing < 1:
        raise ValueError(f"n_inducing must be at least 1, got {n_inducing}")
    lat = np.asarray(lat, dtype=float)
    lon = np.asarray(lon, dtype=float)
    base, *finer = RESOLUTION_LADDER

    cells: set[str] = set()
    for point_lat, point_lon in zip(lat, lon, strict=True):
        cells.update(cells_within_km(float(point_lat), float(point_lon), reach_km, base))

    # Promote the cells holding the most observations: that is where finer resolution can
    # actually be identified from the data.
    for resolution in finer:
        if len(cells) >= n_inducing:
            break
        density: dict[str, int] = {}
        for point_lat, point_lon in zip(lat, lon, strict=True):
            cell = h3.latlng_to_cell(float(point_lat), float(point_lon), resolution - 1)
            density[cell] = density.get(cell, 0) + 1
        for parent in sorted(density, key=lambda c: -density[c]):
            if len(cells) >= n_inducing or parent not in cells:
                continue
            cells.discard(parent)
            cells.update(h3.cell_to_children(parent, resolution))

    centres = np.array([h3.cell_to_latlng(cell) for cell in sorted(cells)], dtype=float)
    if len(centres) == 0:
        raise ValueError("no H3 cells within reach of the observations")

    # Rank by distance to the nearest observation and keep the closest. The order indexes the
    # inducing field: cells nearer than the cut come first, by distance then cell id (the stable
    # sort), and a tied tier settled below follows in maximin pick order.
    distance = np.round(
        _haversine_km(
            centres[:, 0][:, None], centres[:, 1][:, None], lat[None, :], lon[None, :]
        ).min(axis=1),
        DISTANCE_TIE_DECIMALS,
    )
    order = np.argsort(distance, kind="stable")
    if len(order) > n_inducing:
        cut = distance[order[n_inducing - 1]]
        nearer = order[distance[order] < cut]
        tied = order[distance[order] == cut]
        if len(tied) > n_inducing - len(nearer):
            warnings.warn(
                f"{len(tied)} candidate cells tie at {cut:.6f} km from the observations for "
                f"{n_inducing - len(nearer)} remaining inducing points; maximin spacing chose "
                "among them (#280). Before that rule this basis was float noise, so a refit on "
                "this geometry may differ from one made earlier: publish it under a new "
                "model_version.",
                stacklevel=2,
            )
        picks = _maximin_fill(
            centres[tied], centres[nearer], np.column_stack([lat, lon]), n_inducing - len(nearer)
        )
        order = np.concatenate([nearer, tied[picks]])
    centres = centres[order]
    return to_unit_sphere(centres[:, 0], centres[:, 1])


def _maximin_fill(
    candidates: np.ndarray, kept: np.ndarray, observations: np.ndarray, n: int
) -> np.ndarray:
    """Indices of `n` candidates, each picked as far as possible from every point kept so far.

    All rows are `(lat, lon)` in degrees. Every candidate is equally near the data — that is why
    they tie — so the only geographic ground left for choosing is spread: a greedy maximin pick
    spends the remaining budget covering the most ground, the rule #267's review figure already
    uses. With nothing kept yet, the first pick is the candidate nearest the observations' mean
    direction on the sphere, a data-derived anchor. Data in near-exact balance has no such
    direction: its mean is rounding noise (5.7e-17 on the 122 res-0 centres), so below
    `ANCHOR_MIN_PULL` the anchor is candidate 0 instead. Greedy farthest-point keeps its
    2-approximation to k-centre coverage from any start. Scores are rounded like the distances,
    and a score still tied after that goes to the lowest candidate position — a total order among
    places indistinguishable at 1 mm, never the selection rule.

    Distances here are candidate-to-candidate, so unlike the candidate-to-observation ranking they
    reach antipodes, where an unclipped haversine can return NaN; NaN survives `np.minimum` and
    wins `argmax`. `_great_circle_km` clips.
    """

    def km_to_nearest(points: np.ndarray) -> np.ndarray:
        return _great_circle_km(
            candidates[:, 0][:, None],
            candidates[:, 1][:, None],
            points[:, 0][None, :],
            points[:, 1][None, :],
        ).min(axis=1)

    available = np.ones(len(candidates), dtype=bool)
    picks: list[int] = []
    if len(kept):
        nearest = km_to_nearest(kept)
    else:
        xyz = to_unit_sphere(candidates[:, 0], candidates[:, 1])
        pull = to_unit_sphere(observations[:, 0], observations[:, 1]).mean(axis=0)
        if np.linalg.norm(pull) < ANCHOR_MIN_PULL:
            picks.append(0)
        else:
            off_centre_km = EARTH_RADIUS_KM * np.arctan2(
                np.linalg.norm(np.cross(xyz, pull), axis=1), xyz @ pull
            )
            picks.append(int(np.argmin(np.round(off_centre_km, DISTANCE_TIE_DECIMALS))))
        available[picks[0]] = False
        nearest = km_to_nearest(candidates[picks])
    while len(picks) < n:
        score = np.where(available, np.round(nearest, DISTANCE_TIE_DECIMALS), -np.inf)
        pick = int(np.argmax(score))
        picks.append(pick)
        available[pick] = False
        nearest = np.minimum(nearest, km_to_nearest(candidates[[pick]]))
    return np.asarray(picks, dtype=int)


def inducing_points(x: np.ndarray, n_inducing: int, seed: int) -> np.ndarray:
    """Choose inducing locations on the unit sphere by clustering the observations.

    Clustering rather than gridding is the whole point: it puts the field's degrees of freedom
    where measurements are, so West Africa and the Indian tribal belt get fine spacing while the
    Pacific gets none. Centroids are re-projected onto the sphere, since the mean of points on a
    sphere lies inside it.
    """
    from scipy.cluster.vq import kmeans2

    n_inducing = min(n_inducing, len(x))
    centroids, _ = kmeans2(x, n_inducing, minit="++", seed=seed, iter=40)
    centroids = centroids[np.isfinite(centroids).all(axis=1)]
    norms = np.linalg.norm(centroids, axis=1)
    return centroids[norms > 0] / norms[norms > 0, None]
