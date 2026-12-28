"""Generate compact Natural Earth world country outlines for the All Ports atlas view.

Reads the archived Natural Earth 1:50m admin-0 GeoJSON in data/raw/canada/admin_0_countries.json
and writes a lightweight web/data/world-outlines.json (standard library only, deterministic output).

Each country's `center` is where the world map draws its name and pans to. It is the centre of the bounding box
of the country's largest polygon, unless that point falls off the drawn country (Vietnam's is in Laos, Norway's in
Sweden), when it is the point of the largest drawn ring farthest from its edges instead.

Natural Earth draws borders as they are held on the ground. The world map makes two exceptions:

* Crimea, Sevastopol included, is drawn as part of Ukraine, as the UN General Assembly recognises it (resolution
  68/262). Its polygon is taken out of Russia's outline and joined to Ukraine's along the border they share, so no
  line crosses the isthmus.
* The Golan is drawn as part of Syria, as the UN Security Council recognises it (resolution 497). Natural Earth has it
  inside Israel's polygon, so it is cut off along GOLAN_LINE and joined to Syria's outline in the same way.

A polygon under MIN_RING_AREA is left out. Where an islet was, the map shows sea. The Gaza Strip, which Natural Earth
has in Palestine, is as small, but Israel's simplified coast would run over it, and the map would call Gaza Israel. So
the strip is kept, with every point of its border, and Israel's and Egypt's outlines keep the points they share with it.

Usage:
    uv run python -m pipeline.build_world_outlines
"""

from __future__ import annotations

import heapq
import json
import math
from pathlib import Path

from .core.paths import ROOT, WEB

SRC = ROOT / "data" / "raw" / "canada" / "admin_0_countries.json"
OUT = WEB / "data" / "world-outlines.json"

# Simplification tolerance in degrees (~0.22° ≈ 24 km at equator) and minimum ring area (deg²).
EPS_DEG = 0.22
MIN_RING_AREA = 0.04
MIN_LAT = -60.0  # omit Antarctica for a balanced world atlas framing
MAX_LAT = 84.0

# Simferopol: the polygon holding it is Crimea's (see the module docstring).
CRIMEA = (34.1, 44.95)

# Gaza City: the polygon holding it is the Gaza Strip, kept whatever its size (see the module docstring).
GAZA = (34.46, 31.5)

# Qazrin: the part of Israel's polygon holding it, east of the line below, is the Golan (see the module docstring).
GOLAN = (35.69, 32.99)
# The western edge of the Golan, from the border with Jordan to Lebanon's: the old border of Palestine and Syria, from
# Natural Earth's 1:10m lines of disputed areas (the Syrian claim without the demilitarised zones of 1949, which reach
# into Israel). Its two ends are points of Israel's 1:50m outline.
GOLAN_LINE = ((35.61123, 32.68208), (35.64, 32.72), (35.66, 32.78), (35.66, 32.81), (35.64, 32.83), (35.64, 32.87),
              (35.61, 32.9), (35.63, 32.92), (35.64, 33.07), (35.67, 33.15), (35.66, 33.21), (35.69, 33.24),
              (35.66, 33.25), (35.63, 33.25), (35.60293, 33.240625))


def _perp_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    if dx == 0.0 and dy == 0.0:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _rdp(pts: list[tuple[float, float]], eps: float,
         fixed: frozenset[tuple[float, float]] = frozenset()) -> list[tuple[float, float]]:
    """The line simplified by the Ramer-Douglas-Peucker method, with every point in `fixed` kept as well."""
    if len(pts) <= 3:
        return pts
    stack = [(0, len(pts) - 1)]
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    while stack:
        a, b = stack.pop()
        x1, y1 = pts[a]
        x2, y2 = pts[b]
        best_i, best_d = -1, -1.0
        for i in range(a + 1, b):
            d = _perp_dist(pts[i][0], pts[i][1], x1, y1, x2, y2)
            if d > best_d:
                best_d = d
                best_i = i
        if best_d > eps and best_i >= 0:
            keep[best_i] = True
            stack.append((a, best_i))
            stack.append((best_i, b))
    return [p for p, k in zip(pts, keep) if k or p in fixed]


def _ring_area(pts: list[tuple[float, float]]) -> float:
    s = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        s += x1 * y2 - x2 * y1
    return abs(s) * 0.5


def _ring_bbox_center(pts: list[tuple[float, float]]) -> tuple[float, float]:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return ((min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0)


def _in_ring(x: float, y: float, flat: list[float]) -> bool:
    """Whether (x, y) is inside a drawn ring, given as a flat [lon, lat, lon, lat, ...] list (even-odd rule)."""
    inside = False
    n = len(flat) // 2
    for i in range(n):
        j = (i + 1) % n
        x1, y1, x2, y2 = flat[2 * i], flat[2 * i + 1], flat[2 * j], flat[2 * j + 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _pole_of_inaccessibility(flat: list[float], precision: float = 0.02) -> tuple[float, float]:
    """The point inside a ring farthest from its edges, found by splitting cells best first (the polylabel method).
    Longitudes are scaled by the cosine of the ring's middle latitude, so distances are roughly true on the ground."""
    xs, ys = flat[0::2], flat[1::2]
    min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
    kx = math.cos(math.radians((min_y + max_y) / 2.0))
    reach = math.hypot(kx, 1.0)  # a cell's half-size times this is its centre's distance to a corner
    n = len(xs)

    def depth(x: float, y: float) -> float:
        d = min(_perp_dist(x * kx, y, xs[i] * kx, ys[i], xs[(i + 1) % n] * kx, ys[(i + 1) % n]) for i in range(n))
        return d if _in_ring(x, y, flat) else -d

    best_x, best_y = (min_x + max_x) / 2.0, (min_y + max_y) / 2.0
    best_d = depth(best_x, best_y)
    size = min(max_x - min_x, max_y - min_y)
    if size <= 0.0:
        return best_x, best_y
    heap: list[tuple[float, float, float, float, float]] = []

    def push(x: float, y: float, half: float) -> None:
        d = depth(x, y)
        heapq.heappush(heap, (-(d + half * reach), x, y, half, d))

    x = min_x
    while x < max_x:
        y = min_y
        while y < max_y:
            push(x + size / 2.0, y + size / 2.0, size / 2.0)
            y += size
        x += size
    while heap:
        _, x, y, half, d = heapq.heappop(heap)
        if d > best_d:
            best_x, best_y, best_d = x, y, d
        if d + half * reach - best_d <= precision:
            continue
        half /= 2.0
        for dx in (-half, half):
            for dy in (-half, half):
                push(x + dx, y + dy, half)
    return best_x, best_y


def _label_point(center: list[float], rings: list[list[float]]) -> list[float]:
    """Keep the box centre if it is on one of the country's drawn rings, else move it inside the largest one."""
    if any(_in_ring(center[0], center[1], ring) for ring in rings):
        return center
    ring = max(rings, key=lambda r: _ring_area(list(zip(r[0::2], r[1::2]))))
    if _ring_area(list(zip(ring[0::2], ring[1::2]))) == 0.0:
        return center  # a sliver with no inside at this scale, such as Andorra
    x, y = _pole_of_inaccessibility(ring)
    for digits in (1, 2):
        point = [round(x, digits), round(y, digits)]
        if _in_ring(point[0], point[1], ring):
            return point
    return [round(x, 3), round(y, 3)]


def _country_code(props: dict) -> str:
    for key in ("ISO_A2_EH", "ISO_A2", "WB_A2", "ADM0_A3"):
        val = str(props.get(key) or "").strip()
        if val and val != "-99":
            return val
    return str(props.get("NAME") or "XX")


def _extract_polygons(geom: dict) -> list[list[tuple[float, float]]]:
    gtype = geom.get("type")
    coords = geom.get("coordinates") or []
    rings: list[list[tuple[float, float]]] = []
    if gtype == "Polygon" and coords:
        rings.append([(float(x), float(y)) for x, y in coords[0]])
    elif gtype == "MultiPolygon":
        for poly in coords:
            if poly and poly[0]:
                rings.append([(float(x), float(y)) for x, y in poly[0]])
    return rings


def _polygons(geom: dict) -> list[list]:
    """A Polygon's or a MultiPolygon's polygons, each a list of rings."""
    if geom.get("type") == "Polygon":
        return [geom["coordinates"]]
    if geom.get("type") == "MultiPolygon":
        return list(geom["coordinates"])
    return []


def _set_polygons(geom: dict, polys: list[list]) -> None:
    if len(polys) == 1:
        geom["type"], geom["coordinates"] = "Polygon", polys[0]
    else:
        geom["type"], geom["coordinates"] = "MultiPolygon", polys


def _signed_area(pts: list[tuple[float, float]]) -> float:
    return sum(pts[i][0] * pts[i - 1][1] - pts[i - 1][0] * pts[i][1] for i in range(len(pts))) * -0.5


def _join_rings(a: list, b: list) -> list[list[float]]:
    """One ring from two that share a stretch of border, both given as closed [lon, lat] rings. Each shared edge
    runs one way in one ring and the other way in the other, so the shared edges cancel and the edges left make the
    joined ring. Returns [] unless that is exactly one ring (no border in common, or a hole between the two)."""

    def points(ring: list) -> list[tuple[float, float]]:
        pts = [(float(p[0]), float(p[1])) for p in ring]
        return pts[:-1] if len(pts) > 1 and pts[0] == pts[-1] else pts

    pa, pb = points(a), points(b)
    if (_signed_area(pa) > 0) != (_signed_area(pb) > 0):
        pb.reverse()  # wind both the same way, so shared edges run in opposite directions
    ea = [(pa[i], pa[(i + 1) % len(pa)]) for i in range(len(pa))]
    eb = [(pb[i], pb[(i + 1) % len(pb)]) for i in range(len(pb))]
    sa, sb = set(ea), set(eb)
    left = [e for e in ea if (e[1], e[0]) not in sb] + [e for e in eb if (e[1], e[0]) not in sa]
    if len(left) == len(ea) + len(eb):
        return []
    following: dict[tuple[float, float], tuple[float, float]] = {}
    for u, v in left:
        if u in following:
            return []  # the outline would pass a point twice
        following[u] = v
    start = left[0][0]
    ring = [start]
    p = following[start]
    while p != start and len(ring) <= len(left):
        ring.append(p)
        p = following.get(p, start)
    if len(ring) != len(left):
        return []
    return [[x, y] for x, y in ring + [start]]


def _give(polys: list[list], poly: list) -> None:
    """Add `poly` to a country's polygons, joined to the one it shares a border with."""
    for k, land in enumerate(polys):
        joined = _join_rings(land[0], poly[0])
        if joined:
            polys[k] = [joined] + land[1:] + poly[1:]
            return
    polys.append(poly)  # no shared border found: still that country's, as a polygon of its own


def _crimea_to_ukraine(features: list[dict]) -> None:
    """Move the polygon holding Crimea from Russia's outline to Ukraine's, joined to the mainland (module docstring)."""
    by_code = {_country_code(f.get("properties") or {}): f for f in features}
    ru, ua = by_code.get("RU"), by_code.get("UA")
    if not ru or not ua:
        return
    ru_polys = _polygons(ru.get("geometry") or {})
    crimea = [p for p in ru_polys if p and _in_ring(*CRIMEA, [v for pt in p[0] for v in pt[:2]])]
    if not crimea:
        return  # Natural Earth already has it in Ukraine
    ua_polys = _polygons(ua.get("geometry") or {})
    for poly in crimea:
        _give(ua_polys, poly)
    _set_polygons(ru["geometry"], [p for p in ru_polys if not any(p is c for c in crimea)])
    _set_polygons(ua["geometry"], ua_polys)


def _cut_ring(ring: list, line: tuple) -> list[list[list[float]]]:
    """The two closed rings that `line` cuts a closed ring into. Both of its ends must be points of the ring."""
    pts = [(float(p[0]), float(p[1])) for p in ring[:-1]]
    a, b = pts.index(line[0]), pts.index(line[-1])
    out = []
    for start, end, cut in ((a, b, line[::-1]), (b, a, line)):  # along the line, then back along the border
        border = pts[start:end + 1] if start < end else pts[start:] + pts[:end + 1]
        out.append([[x, y] for x, y in [*cut, *border[1:]]])
    return out


def _golan_to_syria(features: list[dict]) -> None:
    """Cut the Golan off Israel's outline along GOLAN_LINE and join it to Syria's (module docstring)."""
    by_code = {_country_code(f.get("properties") or {}): f for f in features}
    il, sy = by_code.get("IL"), by_code.get("SY")
    if not il or not sy:
        return
    il_polys, sy_polys = (_polygons(f.get("geometry") or {}) for f in (il, sy))
    for k, poly in enumerate(il_polys):
        if not _in_ring(*GOLAN, [v for pt in poly[0] for v in pt[:2]]):
            continue
        rings = _cut_ring(poly[0], GOLAN_LINE)
        rings.sort(key=lambda r: _in_ring(*GOLAN, [v for pt in r for v in pt]))  # Israel's part, then the Golan
        il_polys[k] = [rings[0]] + poly[1:]
        _give(sy_polys, [rings[1]])
    _set_polygons(il["geometry"], il_polys)
    _set_polygons(sy["geometry"], sy_polys)


def _gaza_strip(features: list[dict]) -> list[tuple[float, float]]:
    """The ring of the polygon holding Gaza City in Palestine's outline (module docstring), or [] if there is none."""
    for feat in features:
        if _country_code(feat.get("properties") or {}) == "PS":
            for ring in _extract_polygons(feat.get("geometry") or {}):
                if _in_ring(*GAZA, [v for pt in ring for v in pt]):
                    return ring
    return []


def _clean_ring(pts: list[tuple[float, float]], fixed: frozenset[tuple[float, float]] = frozenset()) -> list[float]:
    if len(pts) >= 2 and pts[0] == pts[-1]:
        pts = pts[:-1]
    if len(pts) < 3:
        return []
    # Clamp latitudes to the atlas frame and simplify.
    clamped = [(max(-180.0, min(180.0, x)), max(MIN_LAT, min(MAX_LAT, y))) for x, y in pts]
    simp = _rdp(clamped, EPS_DEG, fixed)
    if len(simp) < 3:
        simp = clamped[:3]
    flat: list[float] = []
    last_x = last_y = None
    for x, y in simp:
        digits = 2 if (x, y) in fixed else 1
        rx, ry = round(x, digits), round(y, digits)
        if rx == last_x and ry == last_y:
            continue
        flat.extend((rx, ry))
        last_x, last_y = rx, ry
    return flat if len(flat) >= 6 else []


def build(src: Path = SRC, out: Path = OUT) -> dict:
    raw = json.loads(src.read_text(encoding="utf-8"))
    _crimea_to_ukraine(raw.get("features", []))
    _golan_to_syria(raw.get("features", []))
    gaza = _gaza_strip(raw.get("features", []))
    # Points drawn as they are in every outline that has them. The Golan's line without its end on Jordan's border:
    # with that corner Jordan's straight western edge would move over the Jordan valley.
    fixed = frozenset(gaza) | frozenset(GOLAN_LINE[1:])
    by_code: dict[str, dict] = {}
    for feat in raw.get("features", []):
        props = feat.get("properties") or {}
        code = _country_code(props)
        if code == "AQ":
            continue
        geom = feat.get("geometry") or {}
        rings_raw = _extract_polygons(geom)
        if not rings_raw:
            continue
        scored = [(_ring_area(r), r) for r in rings_raw]
        scored.sort(key=lambda item: item[0], reverse=True)
        # Keep the largest polygon even for tiny states (Singapore, Malta, Luxembourg, etc.)
        kept_rings: list[list[float]] = []
        best_area = scored[0][0]
        best_ring = scored[0][1]
        for idx, (area, ring) in enumerate(scored):
            if idx > 0 and area < MIN_RING_AREA and ring != gaza:
                continue
            flat = _clean_ring(ring, fixed)
            if flat:
                kept_rings.append(flat)
        if not kept_rings:
            # Tiny island nation collapsed under simplification: keep a minimal diamond around its center
            cx, cy = _ring_bbox_center(best_ring)
            d = 0.2
            kept_rings.append([round(cx - d, 1), round(cy, 1), round(cx, 1), round(cy + d, 1),
                               round(cx + d, 1), round(cy, 1), round(cx, 1), round(cy - d, 1)])
        cx, cy = _ring_bbox_center(best_ring)
        entry = by_code.get(code)
        if entry is None:
            by_code[code] = {
                "id": code,
                "name": str(props.get("NAME") or props.get("ADMIN") or code),
                "continent": str(props.get("CONTINENT") or ""),
                "center": [round(cx, 1), round(cy, 1)],
                "rings": kept_rings,
                "_area": best_area,
            }
        else:
            entry["rings"].extend(kept_rings)
            if best_area > entry["_area"]:
                entry["_area"] = best_area
                entry["center"] = [round(cx, 1), round(cy, 1)]

    countries = []
    for code in sorted(by_code):
        item = by_code[code]
        item.pop("_area", None)
        item["center"] = _label_point(item["center"], item["rings"])
        countries.append(item)

    payload = {
        "version": 1,
        "source": "Natural Earth 1:50m Admin 0 Countries (public domain)",
        "bounds": [-180, MIN_LAT, 180, MAX_LAT],
        "countries": countries,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    payload = build()
    size_kb = OUT.stat().st_size / 1024.0
    print(f"Wrote {OUT.relative_to(ROOT)} ({len(payload['countries'])} countries, {size_kb:.1f} KB)")


if __name__ == "__main__":
    main()
