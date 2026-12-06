"""Dataset ingestion and preprocessing outputs."""
import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest

from data_pipeline import preprocess
from data_pipeline.sources import SOURCES

DATA = Path(__file__).resolve().parents[2] / "data" / "processed"


def test_every_source_documented():
    for s in SOURCES:
        assert s.url.startswith("https://")
        assert s.license and s.organization and s.coverage and s.purpose


def test_provenance_report_complete():
    prov = json.loads((DATA / "provenance.json").read_text())
    keys = {d["key"] for d in prov["datasets"]}
    assert {s.key for s in SOURCES} <= keys
    for d in prov["datasets"]:
        assert d["processing_status"] in ("processed", "unavailable", "not_used")
        assert d["data_type"] == "observed"
        if d["required"]:
            assert d["processing_status"] == "processed", d["key"]


def test_zone_attributes_real_values():
    z = pd.read_csv(DATA / "zone_attributes.csv")
    assert len(z) == 262 and z.zone_id.is_unique
    # ACS 2019-2023 NYC population is ~8.5 million
    assert 8.0e6 < z.population.sum() < 9.0e6
    res = z[z.residential]
    assert res.median_rent.between(500, 6000).all()
    assert res.median_income.between(10000, 400000).all()
    assert set(z.dominant_zoning) <= {"residential", "commercial", "manufacturing", "park", "special", "unknown"}


def test_geometries_valid_and_wgs84():
    g = gpd.read_file(DATA / "zones.geojson")
    assert g.crs.to_epsg() == 4326
    assert g.geometry.notna().all()
    minx, miny, maxx, maxy = g.total_bounds
    assert -74.3 < minx < maxx < -73.6 and 40.4 < miny < maxy < 41.0


def test_areas_computed_in_projected_crs():
    g = gpd.read_file(DATA / "zones.geojson").to_crs("EPSG:32618")
    z = pd.read_csv(DATA / "zone_attributes.csv").set_index("zone_id")
    area = (g.set_index("zone_id").area / 1e6)
    # simplified geometry area should be within 3% of the area computed before simplification
    rel = (area - z.area_km2.reindex(area.index)).abs() / z.area_km2.reindex(area.index)
    assert rel.median() < 0.03
    assert 750 < z.area_km2.sum() < 850  # NYC land area ≈ 780 km²


def test_acs_sentinels_become_missing(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    raw.mkdir()
    for t, cols in {"b01003": ["B01003_E001"], "b19013": ["B19013_E001"], "b25064": ["B25064_E001"],
                    "b25003": ["B25003_E001", "B25003_E002", "B25003_E003"]}.items():
        df = pd.DataFrame({"GEO_ID": ["1400000US36061000100", "1400000US36061000201", "0400000US36"]})
        for c in cols:
            df[c] = ["-666666666", "1200", "5"]
        df.to_csv(raw / f"acsdt5y2023-{t}.dat", sep="|", index=False)
    monkeypatch.setattr(preprocess, "RAW", raw)
    out = preprocess.load_acs({"36061000100", "36061000201"})
    assert len(out) == 2
    r = out.set_index("geoid")
    assert pd.isna(r.loc["36061000100", "median_rent"])  # sentinel → missing, never imputed
    assert r.loc["36061000201", "median_rent"] == 1200


def test_zoning_classifier():
    assert preprocess.zoning_class("R6A") == "residential"
    assert preprocess.zoning_class("M1-2") == "manufacturing"
    assert preprocess.zoning_class("C4-4") == "commercial"
    assert preprocess.zoning_class("PARK") == "park"
    assert preprocess.zoning_class(None) == "unknown"


@pytest.mark.parametrize("f", ["stations.geojson", "zone_adjacency.csv", "zone_rent_history.csv"])
def test_supporting_files(f):
    assert (DATA / f).exists()
