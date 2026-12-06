"""Static city data loaded once (cached) and shared read-only by every simulation run."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd

from app.core.config import settings

METRIC_CRS = "EPSG:32618"


@dataclass
class CityData:
    zones: pd.DataFrame                  # one row per zone, index = 0..n-1
    geoms_metric: gpd.GeoSeries          # zone polygons in EPSG:32618
    graph: nx.Graph                      # zone adjacency graph (edge attr dist_m)
    stations_xy: np.ndarray              # (k, 2) metres
    station_departures: np.ndarray       # (k,)
    zone_index: dict[str, int] = field(default_factory=dict)
    data_dir: Path = Path()

    @property
    def n(self) -> int:
        return len(self.zones)


def _load(data_dir: Path) -> CityData:
    z = pd.read_csv(data_dir / "zone_attributes.csv")
    z = z.sort_values("zone_id").reset_index(drop=True)
    g = gpd.read_file(data_dir / "zones.geojson").set_index("zone_id").reindex(z["zone_id"])
    geoms = g.geometry.to_crs(METRIC_CRS).make_valid().buffer(0).reset_index(drop=True)
    edges = pd.read_csv(data_dir / "zone_adjacency.csv")
    G = nx.Graph()
    G.add_nodes_from(z["zone_id"])
    for a, b, d in edges.itertuples(index=False):
        G.add_edge(a, b, dist_m=float(d))
    st = gpd.read_file(data_dir / "stations.geojson").to_crs(METRIC_CRS)
    xy = np.column_stack([st.geometry.x.values, st.geometry.y.values])
    dep = st["weekday_departures"].fillna(0).to_numpy(float)
    return CityData(zones=z, geoms_metric=geoms, graph=G, stations_xy=xy, station_departures=dep,
                    zone_index={zid: i for i, zid in enumerate(z["zone_id"])}, data_dir=data_dir)


@lru_cache(maxsize=4)
def load_city(data_dir: str | None = None) -> CityData:
    return _load(Path(data_dir or settings.data_dir))


@lru_cache(maxsize=4)
def zones_geojson(data_dir: str | None = None) -> dict:
    return json.loads((Path(data_dir or settings.data_dir) / "zones.geojson").read_text())


def read_geojson(name: str) -> dict:
    p = Path(settings.data_dir) / name
    return json.loads(p.read_text()) if p.exists() else {"type": "FeatureCollection", "features": []}
