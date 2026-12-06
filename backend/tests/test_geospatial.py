"""Geospatial processing, polygon validation and zone graph."""
import networkx as nx
import pytest

from app.sim.policies import PolicyValidationError, overlapping_zones, validate_geometry

LIC = {"type": "Polygon", "coordinates": [[[-73.96, 40.74], [-73.93, 40.74], [-73.93, 40.76], [-73.96, 40.76], [-73.96, 40.74]]]}


def test_zone_graph_connected(city):
    assert nx.is_connected(city.graph)
    assert city.graph.number_of_nodes() == 262


def test_valid_polygon_metric_area(city):
    g = validate_geometry(LIC, "industrial_to_residential")
    # 0.03° lon × 0.02° lat at 40.75°N ≈ 2.53 km × 2.22 km
    assert 5.0 < g.area / 1e6 < 6.2
    ov = overlapping_zones(g, city.geoms_metric, None, city.zone_index)
    ids = {city.zones.at[o.index, "zone_id"] for o in ov}
    assert "QN0201" in ids  # Long Island City–Hunters Point
    assert all(0 < o.share <= 1 for o in ov)


@pytest.mark.parametrize("geom,msg", [
    ({"type": "Polygon", "coordinates": [[[-73.96, 40.74], [-73.93, 40.76], [-73.93, 40.74], [-73.96, 40.76], [-73.96, 40.74]]]}, "invalid"),
    ({"type": "Polygon", "coordinates": [[[2.3, 48.8], [2.4, 48.8], [2.4, 48.9], [2.3, 48.8]]]}, "within New York"),
    ({"type": "Point", "coordinates": [-73.95, 40.75]}, "not allowed"),
    ({"type": "Polygon", "coordinates": [[[-73.95, 40.75], [-73.9499, 40.75], [-73.9499, 40.7501], [-73.95, 40.75]]]}, "area"),
    ({"type": "Polygon", "coordinates": "nonsense"}, "malformed"),
    ({"foo": 1}, "GeoJSON"),
])
def test_invalid_geometries_rejected(geom, msg):
    with pytest.raises(PolicyValidationError, match=msg):
        validate_geometry(geom, "industrial_to_residential")


def test_too_many_vertices():
    ring = [[-73.95 + 0.0001 * i, 40.75 + 0.00001 * (i % 2)] for i in range(600)]
    ring = ring + [[-73.95, 40.76], ring[0]]
    with pytest.raises(PolicyValidationError, match="vertices"):
        validate_geometry({"type": "Polygon", "coordinates": [ring]}, "industrial_to_residential")


def test_transit_line_allowed_only_for_corridor():
    line = {"type": "LineString", "coordinates": [[-73.95, 40.745], [-73.92, 40.70]]}
    assert validate_geometry(line, "transit_corridor").length > 5000
    with pytest.raises(PolicyValidationError):
        validate_geometry(line, "affordable_housing")


def test_transit_access_derived(city):
    z = city.zones.set_index("zone_id")
    # Midtown is fully served by the subway; Staten Island interior is not
    assert z.loc["MN0502", "pct_pop_near_station"] > 0.9
    # Staten Island Railway is part of the subway GTFS, but most of the borough is beyond 800 m
    si = z[(z.borough == "Staten Island") & z.residential].pct_pop_near_station
    mn = z[(z.borough == "Manhattan") & z.residential].pct_pop_near_station
    assert si.mean() < 0.4 < mn.mean()
