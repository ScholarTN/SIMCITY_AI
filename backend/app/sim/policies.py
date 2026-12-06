"""Policy interventions: geometry validation and translation into changes of the
simulated urban environment (land-use capacity, commercial space, transit).

Every intervention modifies model state that agents read — none of them edits
an output metric directly.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from pyproj import Transformer
from shapely.geometry import LineString, Point, shape
from shapely.geometry.base import BaseGeometry
import shapely

from app.core.config import settings

POLICY_TYPES = {
    "industrial_to_residential": "Industrial → residential rezoning",
    "industrial_to_mixed_use": "Industrial → mixed-use rezoning",
    "commercial_development": "Commercial development",
    "high_density_residential": "High-density residential upzoning",
    "affordable_housing": "Affordable housing development",
    "transit_corridor": "New public transportation corridor",
    "transit_station": "New transit station",
    "development_restriction": "Development restriction",
}

# default parameters and allowed ranges (min, max) for every intervention
PARAM_SPECS: dict[str, dict[str, tuple[float, float, float]]] = {
    "industrial_to_residential": {"far": (4.0, 0.5, 12.0), "conversion_share": (0.6, 0.0, 1.0)},
    "industrial_to_mixed_use": {"far": (5.0, 0.5, 12.0), "residential_share": (0.5, 0.0, 1.0),
                                "conversion_share": (0.6, 0.0, 1.0)},
    "commercial_development": {"floor_area_sqft": (500000.0, 10000.0, 10000000.0)},
    "high_density_residential": {"capacity_increase": (0.5, 0.05, 3.0)},
    "affordable_housing": {"units": (1000.0, 10.0, 50000.0), "rent_share_of_income": (0.30, 0.2, 0.4),
                           "income_limit_ami": (0.8, 0.3, 1.2)},
    "transit_corridor": {"station_spacing_m": (1000.0, 400.0, 5000.0), "weekday_departures": (300.0, 50.0, 1500.0),
                         "speed_kmh": (35.0, 15.0, 80.0)},
    "transit_station": {"weekday_departures": (300.0, 50.0, 1500.0)},
    "development_restriction": {"max_additional_share": (0.0, 0.0, 1.0)},
}

NYC_BOUNDS = (-74.30, 40.45, -73.65, 40.95)  # lon/lat envelope incl. margin
SQFT_PER_UNIT = 950.0
SQFT_PER_JOB_COMMERCIAL = 300.0
_transformer = Transformer.from_crs("EPSG:4326", "EPSG:32618", always_xy=True)


def _to_metric_geom(geom: BaseGeometry) -> BaseGeometry:
    return shapely.transform(geom, lambda xy: np.column_stack(_transformer.transform(xy[:, 0], xy[:, 1])))


class PolicyValidationError(ValueError):
    pass


def validate_geometry(geojson: dict[str, Any], policy_type: str) -> BaseGeometry:
    """Validate a user-supplied GeoJSON geometry and return it in metric CRS."""
    if not isinstance(geojson, dict) or "type" not in geojson or "coordinates" not in geojson:
        raise PolicyValidationError("geometry must be a GeoJSON geometry object")
    gtype = geojson["type"]
    allowed = {"Polygon", "MultiPolygon"}
    if policy_type == "transit_corridor":
        allowed |= {"LineString"}
    if policy_type == "transit_station":
        allowed |= {"Point"}
    if gtype not in allowed:
        raise PolicyValidationError(f"geometry type {gtype} not allowed for {policy_type}; expected {sorted(allowed)}")
    try:
        geom = shape(geojson)
    except Exception as exc:  # malformed coordinates
        raise PolicyValidationError(f"malformed geometry: {exc}") from None
    if geom.is_empty:
        raise PolicyValidationError("geometry is empty")
    coords = np.asarray(_all_coords(geom))
    if len(coords) > settings.max_polygon_vertices:
        raise PolicyValidationError(f"geometry has {len(coords)} vertices; max {settings.max_polygon_vertices}")
    if not np.all(np.isfinite(coords)):
        raise PolicyValidationError("coordinates must be finite numbers")
    minx, miny, maxx, maxy = geom.bounds
    if minx < NYC_BOUNDS[0] or maxx > NYC_BOUNDS[2] or miny < NYC_BOUNDS[1] or maxy > NYC_BOUNDS[3]:
        raise PolicyValidationError("geometry must lie within New York City (lon/lat, EPSG:4326)")
    if not geom.is_valid:
        raise PolicyValidationError("geometry is invalid (e.g. self-intersecting polygon)")
    metric = _to_metric_geom(geom)
    if geom.geom_type in ("Polygon", "MultiPolygon"):
        area_km2 = metric.area / 1e6
        if area_km2 < 0.005 or area_km2 > 150:
            raise PolicyValidationError(f"polygon area {area_km2:.3f} km² outside allowed range 0.005–150 km²")
    if geom.geom_type == "LineString" and metric.length < 500:
        raise PolicyValidationError("transit corridor must be at least 500 m long")
    return metric


def _all_coords(geom: BaseGeometry) -> list:
    if hasattr(geom, "geoms"):
        return [c for g in geom.geoms for c in _all_coords(g)]
    if geom.geom_type == "Polygon":
        return list(geom.exterior.coords) + [c for r in geom.interiors for c in r.coords]
    return list(geom.coords)


def normalize_params(policy_type: str, params: dict[str, Any] | None) -> dict[str, float]:
    if policy_type not in PARAM_SPECS:
        raise PolicyValidationError(f"unknown policy type {policy_type}")
    spec = PARAM_SPECS[policy_type]
    params = params or {}
    unknown = set(params) - set(spec)
    if unknown:
        raise PolicyValidationError(f"unknown parameters for {policy_type}: {sorted(unknown)}")
    out = {}
    for k, (default, lo, hi) in spec.items():
        v = params.get(k, default)
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise PolicyValidationError(f"parameter {k} must be numeric") from None
        if not (lo <= v <= hi) or not np.isfinite(v):
            raise PolicyValidationError(f"parameter {k}={v} outside allowed range [{lo}, {hi}]")
        out[k] = v
    return out


@dataclass
class ZoneOverlap:
    index: int
    share: float  # fraction of the zone's area covered by the intervention


def overlapping_zones(geom_metric: BaseGeometry, geoms, zone_ids: list[str] | None, zone_index: dict[str, int]) -> list[ZoneOverlap]:
    out: list[ZoneOverlap] = []
    if zone_ids:
        for zid in zone_ids:
            if zid not in zone_index:
                raise PolicyValidationError(f"unknown zone id {zid}")
            out.append(ZoneOverlap(zone_index[zid], 1.0))
        return out
    if geom_metric is None:
        raise PolicyValidationError("either geometry or zone_ids is required")
    probe = geom_metric if geom_metric.geom_type not in ("Point", "LineString") else geom_metric.buffer(400)
    for i, g in enumerate(geoms):
        if g is None or not g.intersects(probe):
            continue
        share = g.intersection(probe).area / g.area if g.area > 0 else 0.0
        if share > 0.001:
            out.append(ZoneOverlap(i, float(min(1.0, share))))
    if not out:
        raise PolicyValidationError("intervention does not overlap any simulation zone")
    return out


def apply_policy(model, policy: dict[str, Any]) -> dict[str, Any]:
    """Mutate model environment arrays. Returns a summary of the changes made."""
    ptype = policy["type"]
    p = normalize_params(ptype, policy.get("params"))
    geom = validate_geometry(policy["geometry"], ptype) if policy.get("geometry") else None
    city = model.city
    overlaps = overlapping_zones(geom, city.geoms_metric, policy.get("zone_ids"), city.zone_index)
    w = model.unit_weight
    summary: dict[str, Any] = {"policy": policy.get("name", ptype), "type": ptype, "zones": [], "effects": {}}
    eff = summary["effects"]
    z = city.zones

    def add(key: str, val: float) -> None:
        eff[key] = eff.get(key, 0.0) + float(val)

    for ov in overlaps:
        i, s = ov.index, ov.share
        summary["zones"].append(z.at[i, "zone_id"])
        if ptype in ("industrial_to_residential", "industrial_to_mixed_use", "high_density_residential",
                     "affordable_housing"):
            model.activate_zone(i)
        if ptype in ("industrial_to_residential", "industrial_to_mixed_use"):
            m_lot = float(z.at[i, "lotarea"]) * float(z.at[i, "zone_share_manufacturing"] or 0) * s * p["conversion_share"]
            res_share = 1.0 if ptype == "industrial_to_residential" else p["residential_share"]
            new_units = m_lot * p["far"] * res_share / SQFT_PER_UNIT / w
            model.capacity[i] += new_units
            model.policy_room[i] += new_units
            model.zoning_res_share[i] = min(1.0, model.zoning_res_share[i] + m_lot / max(float(z.at[i, "lotarea"]), 1))
            lost_factory = float(z.at[i, "factryarea"]) * s * p["conversion_share"]
            model.industrial_space[i] = max(0.0, model.industrial_space[i] - lost_factory)
            add("residential_capacity_units_added", new_units * w)
            add("industrial_floor_area_removed_sqft", lost_factory)
            if ptype == "industrial_to_mixed_use":
                com = m_lot * p["far"] * (1 - res_share)
                model.com_space[i] += com
                model.job_capacity[i] += com / SQFT_PER_JOB_COMMERCIAL
                add("commercial_floor_area_added_sqft", com)
        elif ptype == "commercial_development":
            com = p["floor_area_sqft"] * s / max(sum(o.share for o in overlaps), 1e-9)
            model.com_space[i] += com
            model.job_capacity[i] += com / SQFT_PER_JOB_COMMERCIAL
            add("commercial_floor_area_added_sqft", com)
        elif ptype == "high_density_residential":
            extra = model.capacity[i] * p["capacity_increase"] * s
            model.capacity[i] += extra
            model.policy_room[i] += extra
            add("residential_capacity_units_added", extra * w)
        elif ptype == "affordable_housing":
            share = s / max(sum(o.share for o in overlaps), 1e-9)
            units = p["units"] * share / w
            model.pipeline_affordable[i] += units
            model.pipeline_affordable_total[i] += units
            model.capacity[i] += units
            add("affordable_units_planned", units * w)
        elif ptype == "development_restriction":
            allowed = model.units[i] + (model.capacity[i] - model.units[i]) * (1 - s) \
                + max(0.0, model.capacity[i] - model.units[i]) * s * p["max_additional_share"]
            add("residential_capacity_units_removed", (model.capacity[i] - allowed) * w)
            model.capacity[i] = max(model.units[i], allowed)
            model.policy_room[i] = min(model.policy_room[i], max(0.0, model.capacity[i] - model.units[i]))

    if ptype == "affordable_housing":
        model.affordable_rent_share = p["rent_share_of_income"]
        model.affordable_income_limit = p["income_limit_ami"]
    if ptype == "transit_station":
        pt = geom if geom is not None and geom.geom_type == "Point" else (
            geom.centroid if geom is not None else model.city.geoms_metric[overlaps[0].index].representative_point())
        model.add_stations([(pt.x, pt.y)], p["weekday_departures"])
        add("stations_added", 1)
    if ptype == "transit_corridor":
        line = geom if geom is not None and geom.geom_type == "LineString" else None
        if line is None:  # polygon: corridor through the overlapped zones' centroids, west→east
            pts = sorted([(model.cx[o.index], model.cy[o.index]) for o in overlaps])
            line = LineString(pts) if len(pts) > 1 else None
        stations = []
        if line is not None:
            n = max(2, int(line.length // p["station_spacing_m"]) + 1)
            stations = [line.interpolate(d) for d in np.linspace(0, line.length, n)]
        else:
            stations = [Point(model.cx[overlaps[0].index], model.cy[overlaps[0].index])]
        model.add_stations([(q.x, q.y) for q in stations], p["weekday_departures"])
        corridor_zones = []
        for q in stations:
            j = model.nearest_zone(q.x, q.y)
            if not corridor_zones or corridor_zones[-1] != j:
                corridor_zones.append(j)
        model.add_transit_links(corridor_zones, p["speed_kmh"])
        add("stations_added", len(stations))
        add("corridor_length_km", line.length / 1000 if line is not None else 0)
        summary["zones"] = [z.at[j, "zone_id"] for j in corridor_zones]
    return summary
