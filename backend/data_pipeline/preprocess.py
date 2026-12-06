"""Preprocess raw downloads into simulation-ready, provenance-tracked tables.

Usage: python -m data_pipeline.preprocess

Outputs (data/processed/):
  zones.geojson            NTA simulation zones (EPSG:4326, simplified) + attributes
  zone_attributes.csv      same attributes, tabular
  zone_adjacency.csv       zone graph edges (shared boundary)
  stations.geojson         subway stations with weekday service frequency
  subway_lines.geojson     subway route shapes (simplified)
  zone_rent_history.csv    Zillow ZORI mapped to zones (annual means)
  borough_population.csv   Census PEP county estimates 2010-2024
  traffic_by_zone.csv      DOT counted-segment averages per zone
  permits_by_zone.csv      DOB permit counts by zone and year
  provenance.json          per-dataset record counts, missingness, status

Distances and areas are computed in EPSG:32618 (UTM 18N, metres).
"""
from __future__ import annotations

import io
import json
import warnings
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
from shapely import wkt
from shapely.geometry import LineString, Point
from shapely.validation import make_valid

from .sources import BORO_NAMES, NYC_COUNTIES, SOURCES, SOURCES_BY_KEY

warnings.filterwarnings("ignore", category=RuntimeWarning)

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "processed"
METRIC_CRS = "EPSG:32618"
WGS84 = "EPSG:4326"
NY_STATE_PLANE = "EPSG:2263"  # used by DOT traffic counts

ACS_SENTINELS = {-666666666, -999999999, -888888888, -222222222, -333333333, -555555555}
WALK_RADIUS_M = 800.0

prov: dict[str, dict] = {}


def _manifest() -> dict:
    p = RAW / "manifest.json"
    return json.loads(p.read_text()) if p.exists() else {}


def _available(key: str) -> bool:
    return (RAW / SOURCES_BY_KEY[key].filename).exists()


def _record(key: str, **kw) -> None:
    prov.setdefault(key, {}).update(kw)


def clean_geoms(gdf: gpd.GeoDataFrame) -> tuple[gpd.GeoDataFrame, int]:
    invalid = int((~gdf.geometry.is_valid).sum())
    gdf = gdf.copy()
    gdf["geometry"] = gdf.geometry.apply(lambda g: make_valid(g) if g is not None and not g.is_valid else g)
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty]
    return gdf, invalid


# --------------------------------------------------------------------------- geography
def load_geography() -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    ntas = gpd.read_file(RAW / SOURCES_BY_KEY["ntas_2020"].filename)
    n_raw = len(ntas)
    ntas, inv = clean_geoms(ntas)
    ntas = ntas.drop_duplicates("nta2020")
    _record("ntas_2020", records_raw=n_raw, records_processed=len(ntas), invalid_geometries_repaired=inv,
            duplicates_removed=n_raw - len(ntas))

    tracts = gpd.read_file(RAW / SOURCES_BY_KEY["tracts_2020"].filename)
    n_raw = len(tracts)
    tracts, inv = clean_geoms(tracts)
    tracts = tracts.drop_duplicates("geoid")
    _record("tracts_2020", records_raw=n_raw, records_processed=len(tracts), invalid_geometries_repaired=inv,
            duplicates_removed=n_raw - len(tracts))
    ntas = ntas.set_crs(WGS84, allow_override=True).to_crs(METRIC_CRS)
    tracts = tracts.set_crs(WGS84, allow_override=True).to_crs(METRIC_CRS)
    tracts["boroct2020"] = tracts["boroct2020"].astype(str)
    return ntas, tracts


# --------------------------------------------------------------------------- ACS
def load_acs(tract_geoids: set[str]) -> pd.DataFrame:
    cols = {
        "b01003": {"B01003_E001": "population"},
        "b19013": {"B19013_E001": "median_income"},
        "b25064": {"B25064_E001": "median_rent"},
        "b25003": {"B25003_E001": "occupied_units", "B25003_E002": "owner_occupied", "B25003_E003": "renter_occupied"},
    }
    frames = []
    for t, mapping in cols.items():
        path = RAW / SOURCES_BY_KEY[f"acs_{t}"].filename
        df = pd.read_csv(path, sep="|", dtype=str)
        n_raw = len(df)
        df = df[df["GEO_ID"].str.startswith("1400000US36")]
        df["geoid"] = df["GEO_ID"].str[9:]
        df = df[df["geoid"].isin(tract_geoids)].drop_duplicates("geoid")
        keep = df[["geoid", *mapping.keys()]].rename(columns=mapping)
        for c in mapping.values():
            keep[c] = pd.to_numeric(keep[c], errors="coerce")
            keep.loc[keep[c].isin(ACS_SENTINELS) | (keep[c] < 0), c] = np.nan
        frames.append(keep.set_index("geoid"))
        _record(f"acs_{t}", records_raw=n_raw, records_processed=len(keep),
                missing_values={c: int(keep[c].isna().sum()) for c in mapping.values()},
                missing_note="Census sentinel codes (e.g. -666666666: estimate not available) converted to missing; "
                             "never imputed at tract level.")
    return pd.concat(frames, axis=1).reset_index()


# --------------------------------------------------------------------------- PLUTO
LANDUSE = {"01": "res", "02": "res", "03": "res", "04": "mixed", "05": "commercial", "06": "industrial",
           "07": "transport", "08": "public", "09": "open_space", "10": "parking", "11": "vacant"}


def zoning_class(z: str | float) -> str:
    if not isinstance(z, str) or not z:
        return "unknown"
    z = z.upper()
    if z.startswith("PARK"):
        return "park"
    if z[0] == "R":
        return "residential"
    if z[0] == "C":
        return "commercial"
    if z[0] == "M":
        return "manufacturing"
    return "special"


def load_pluto() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    agg = pd.DataFrame(json.loads((RAW / SOURCES_BY_KEY["pluto_tract"].filename).read_text()))
    n_raw = len(agg)
    agg = agg.dropna(subset=["bct2020"]).drop_duplicates("bct2020")
    agg.columns = [c.removeprefix("t_") for c in agg.columns]
    for c in agg.columns:
        if c != "bct2020":
            agg[c] = pd.to_numeric(agg[c], errors="coerce").fillna(0.0)
    _record("pluto_tract", records_raw=n_raw, records_processed=len(agg),
            lots_represented=int(agg["lots"].sum()),
            missing_note="Lots without a 2020 tract code are excluded; numeric nulls treated as zero floor area.")

    lu = pd.DataFrame(json.loads((RAW / SOURCES_BY_KEY["pluto_landuse"].filename).read_text()))
    n_raw = len(lu)
    lu = lu.dropna(subset=["bct2020"])
    lu["landuse"] = lu["landuse"].fillna("").astype(str).str.zfill(2).map(LANDUSE).fillna("unknown")
    lu["t_lotarea"] = pd.to_numeric(lu["t_lotarea"], errors="coerce").fillna(0)
    lu = lu.groupby(["bct2020", "landuse"])["t_lotarea"].sum().unstack(fill_value=0)
    _record("pluto_landuse", records_raw=n_raw, records_processed=int(lu.shape[0]))

    zn = pd.DataFrame(json.loads((RAW / SOURCES_BY_KEY["pluto_zoning"].filename).read_text()))
    n_raw = len(zn)
    zn = zn.dropna(subset=["bct2020"])
    zn["zclass"] = zn["zonedist1"].map(zoning_class)
    zn["t_lotarea"] = pd.to_numeric(zn["t_lotarea"], errors="coerce").fillna(0)
    zn = zn.groupby(["bct2020", "zclass"])["t_lotarea"].sum().unstack(fill_value=0)
    _record("pluto_zoning", records_raw=n_raw, records_processed=int(zn.shape[0]))
    return agg, lu, zn


# --------------------------------------------------------------------------- GTFS
def load_gtfs() -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    z = zipfile.ZipFile(RAW / SOURCES_BY_KEY["gtfs_subway"].filename)
    read = lambda n: pd.read_csv(io.BytesIO(z.read(n)), dtype=str)  # noqa: E731
    stops = read("stops.txt")
    stop_times = read("stop_times.txt")
    trips = read("trips.txt")
    routes = read("routes.txt")
    calendar = read("calendar.txt") if "calendar.txt" in z.namelist() else None

    stops["parent"] = stops["parent_station"].fillna("")
    stops.loc[stops["parent"] == "", "parent"] = stops["stop_id"]
    stations = stops[stops["location_type"].fillna("0").isin(["1"])].copy()
    if stations.empty:
        stations = stops.drop_duplicates("parent").copy()
        stations["stop_id"] = stations["parent"]

    # weekday trips per station (frequency of service)
    if calendar is not None and "monday" in calendar:
        weekday_services = set(calendar.loc[calendar["monday"] == "1", "service_id"])
        trips_wd = trips[trips["service_id"].isin(weekday_services)]
    else:
        trips_wd = trips
    st = stop_times[stop_times["trip_id"].isin(set(trips_wd["trip_id"]))].merge(
        stops[["stop_id", "parent"]], on="stop_id", how="left")
    freq = st.groupby("parent").size().rename("weekday_departures")
    st = st.merge(trips_wd[["trip_id", "route_id"]], on="trip_id", how="left")
    rts = st.groupby("parent")["route_id"].apply(lambda s: " ".join(sorted(set(s.dropna()))))
    stations = stations.set_index("stop_id").join(freq).join(rts.rename("routes")).reset_index()
    stations["weekday_departures"] = stations["weekday_departures"].fillna(0).astype(int)
    stations = stations.drop_duplicates("stop_id")
    gs = gpd.GeoDataFrame(
        stations[["stop_id", "stop_name", "weekday_departures", "routes"]],
        geometry=[Point(float(x), float(y)) for x, y in zip(stations.stop_lon, stations.stop_lat)],
        crs=WGS84,
    )
    _record("gtfs_subway", records_raw=len(stops), records_processed=len(gs),
            detail=f"{len(gs)} stations, {len(routes)} routes, {len(trips)} trips, {len(stop_times)} stop-times",
            feed_info=z.read("feed_info.txt").decode()[:300] if "feed_info.txt" in z.namelist() else "")

    lines = gpd.GeoDataFrame()
    if "shapes.txt" in z.namelist():
        shapes = read("shapes.txt")
        shapes["seq"] = shapes["shape_pt_sequence"].astype(int)
        shp_route = trips.dropna(subset=["shape_id"]).drop_duplicates("shape_id")[["shape_id", "route_id"]]
        geoms = []
        for sid, g in shapes.sort_values(["shape_id", "seq"]).groupby("shape_id"):
            pts = list(zip(g.shape_pt_lon.astype(float), g.shape_pt_lat.astype(float)))
            if len(pts) > 1:
                geoms.append({"shape_id": sid, "geometry": LineString(pts)})
        lines = gpd.GeoDataFrame(geoms, crs=WGS84).merge(shp_route, on="shape_id", how="left")
        lines = lines.merge(routes[["route_id", "route_color", "route_short_name"]], on="route_id", how="left")
        lines["len"] = lines.to_crs(METRIC_CRS).length
        lines = lines.sort_values("len", ascending=False).drop_duplicates("route_id")
        lines["route_color"] = "#" + lines["route_color"].fillna("888888")
        lines["geometry"] = lines.geometry.simplify(0.0001)
        lines = lines[["route_id", "route_short_name", "route_color", "geometry"]]
    return gs, lines


# --------------------------------------------------------------------------- optional sources
def load_zori(ntas: gpd.GeoDataFrame) -> pd.DataFrame:
    if not (_available("zori_zip") and _available("modzcta")):
        _record("zori_zip", records_processed=0, status_note="unavailable — rent history not used")
        return pd.DataFrame()
    z = pd.read_csv(RAW / SOURCES_BY_KEY["zori_zip"].filename, dtype={"RegionName": str})
    n_raw = len(z)
    nyc_counties = {"New York County", "Kings County", "Queens County", "Bronx County", "Richmond County"}
    z = z[(z["State"] == "NY") & z["CountyName"].isin(nyc_counties)]
    date_cols = [c for c in z.columns if c[:2] in ("19", "20")]
    long = z.melt(id_vars=["RegionName"], value_vars=date_cols, var_name="date", value_name="zori").dropna()
    long["year"] = long["date"].str[:4].astype(int)
    annual = long.groupby(["RegionName", "year"])["zori"].mean().reset_index()

    mz = gpd.read_file(RAW / SOURCES_BY_KEY["modzcta"].filename).set_crs(WGS84, allow_override=True).to_crs(METRIC_CRS)
    mz, _ = clean_geoms(mz)
    # MODZCTA groups some ZIPs; explode the ZCTA list so each ZIP maps to its polygon
    mz["zips"] = mz["label"].astype(str).str.split(", ")
    mz = mz.explode("zips")
    inter = gpd.overlay(mz[["zips", "geometry"]], ntas[["nta2020", "geometry"]], how="intersection", keep_geom_type=True)
    inter["a"] = inter.area
    inter["w"] = inter["a"] / inter.groupby("nta2020")["a"].transform("sum")
    m = inter[["zips", "nta2020", "w"]].merge(annual, left_on="zips", right_on="RegionName")
    m["wz"] = m["w"] * m["zori"]
    g = m.groupby(["nta2020", "year"]).agg(wz=("wz", "sum"), w=("w", "sum"), zips=("zips", "nunique")).reset_index()
    g["zori"] = g["wz"] / g["w"]
    _record("zori_zip", records_raw=n_raw, records_processed=int(z.shape[0]),
            detail=f"{z.shape[0]} NYC ZIPs, {len(date_cols)} months ({date_cols[0]} – {date_cols[-1]}); "
                   f"{g.nta2020.nunique()} zones have rent history",
            missing_note="Zones whose ZIPs lack a ZORI series have no rent history (not imputed).")
    _record("modzcta", records_raw=int(mz.shape[0]), records_processed=int(mz.shape[0]))
    zips_per_zone = inter.merge(annual[["RegionName"]].drop_duplicates(), left_on="zips", right_on="RegionName")
    out = g[["nta2020", "year", "zori", "zips"]]
    out.attrs["zip_zone_weights"] = zips_per_zone[["zips", "nta2020", "w"]]
    return out


def load_traffic(ntas: gpd.GeoDataFrame) -> pd.DataFrame:
    if not _available("traffic_counts"):
        _record("traffic_counts", records_processed=0, status_note="unavailable")
        return pd.DataFrame()
    t = pd.DataFrame(json.loads((RAW / SOURCES_BY_KEY["traffic_counts"].filename).read_text()))
    n_raw = len(t)
    t = t.dropna(subset=["wktgeom"]).drop_duplicates("segmentid")
    t["avg_vol_15min"] = pd.to_numeric(t["avg_vol_15min"], errors="coerce")
    t = t.dropna(subset=["avg_vol_15min"])
    g = gpd.GeoDataFrame(t, geometry=t["wktgeom"].apply(wkt.loads), crs=NY_STATE_PLANE).to_crs(METRIC_CRS)
    j = gpd.sjoin(g, ntas[["nta2020", "geometry"]], predicate="within", how="inner")
    out = j.groupby("nta2020").agg(observed_segments=("segmentid", "count"),
                                  observed_avg_vol_15min=("avg_vol_15min", "mean")).reset_index()
    out["observed_daily_vol_per_segment"] = out["observed_avg_vol_15min"] * 96
    _record("traffic_counts", records_raw=n_raw, records_processed=len(j),
            detail=f"{len(j)} counted segments matched to {len(out)} zones",
            missing_note="Zones without counted segments have no observed traffic (not imputed).")
    return out


def load_permits(ntas: gpd.GeoDataFrame) -> pd.DataFrame:
    if not _available("dob_permits"):
        _record("dob_permits", records_processed=0, status_note="unavailable")
        return pd.DataFrame()
    p = pd.DataFrame(json.loads((RAW / SOURCES_BY_KEY["dob_permits"].filename).read_text()))
    n_raw = len(p)
    p = p.drop_duplicates("job_filing_number")
    p["lat"] = pd.to_numeric(p["latitude"], errors="coerce")
    p["lon"] = pd.to_numeric(p["longitude"], errors="coerce")
    p = p.dropna(subset=["lat", "lon"])
    p["year"] = p["issued_date"].str[:4].astype(float)
    g = gpd.GeoDataFrame(p, geometry=gpd.points_from_xy(p.lon, p.lat), crs=WGS84).to_crs(METRIC_CRS)
    j = gpd.sjoin(g, ntas[["nta2020", "geometry"]], predicate="within", how="inner")
    out = j.groupby(["nta2020", "year", "work_type"]).size().rename("permits").reset_index()
    _record("dob_permits", records_raw=n_raw, records_processed=len(j),
            detail=f"{len(j)} permits ({int(p.year.min())}–{int(p.year.max())}) matched to zones")
    return out


def load_osm(ntas: gpd.GeoDataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    poi = pd.DataFrame()
    if _available("osm_poi"):
        els = json.loads((RAW / SOURCES_BY_KEY["osm_poi"].filename).read_text()).get("elements", [])
        rows = []
        for e in els:
            lat = e.get("lat") or (e.get("center") or {}).get("lat")
            lon = e.get("lon") or (e.get("center") or {}).get("lon")
            tags = e.get("tags", {})
            if lat is None:
                continue
            a = tags.get("amenity", "")
            kind = ("school" if a in ("school", "college", "university") else
                    "health" if a in ("hospital", "clinic") else
                    "shop" if "shop" in tags else "office" if "office" in tags else None)
            if kind:
                rows.append((f"{e['type']}/{e['id']}", kind, lon, lat))
        df = pd.DataFrame(rows, columns=["osm_id", "kind", "lon", "lat"]).drop_duplicates("osm_id")
        g = gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(df.lon, df.lat), crs=WGS84).to_crs(METRIC_CRS)
        j = gpd.sjoin(g, ntas[["nta2020", "geometry"]], predicate="within")
        poi = j.groupby(["nta2020", "kind"]).size().unstack(fill_value=0).add_prefix("osm_").reset_index()
        _record("osm_poi", records_raw=len(els), records_processed=len(j))
    else:
        _record("osm_poi", records_processed=0, status_note="unavailable — amenity counts omitted (set to missing)")
    roads = pd.DataFrame()
    if _available("osm_roads"):
        els = json.loads((RAW / SOURCES_BY_KEY["osm_roads"].filename).read_text()).get("elements", [])
        geoms = [LineString([(p["lon"], p["lat"]) for p in e["geometry"]]) for e in els if len(e.get("geometry", [])) > 1]
        g = gpd.GeoDataFrame({"id": range(len(geoms))}, geometry=geoms, crs=WGS84).to_crs(METRIC_CRS)
        inter = gpd.overlay(g, ntas[["nta2020", "geometry"]], how="intersection", keep_geom_type=True)
        inter["km"] = inter.length / 1000
        roads = inter.groupby("nta2020")["km"].sum().rename("major_road_km").reset_index()
        _record("osm_roads", records_raw=len(els), records_processed=len(inter))
    else:
        _record("osm_roads", records_processed=0,
                status_note="unavailable — road capacity proxied by zone area (documented in limitations)")
    return poi, roads


def load_pep() -> pd.DataFrame:
    rows = []
    for key in ("pep_2010s", "pep_2020s"):
        if not _available(key):
            _record(key, records_processed=0, status_note="unavailable")
            continue
        df = pd.read_csv(RAW / SOURCES_BY_KEY[key].filename, encoding="latin-1", dtype={"STATE": str, "COUNTY": str})
        n_raw = len(df)
        df = df[(df.STATE == "36") & df.COUNTY.isin(NYC_COUNTIES.values())]
        for _, r in df.iterrows():
            for c in df.columns:
                if c.startswith("POPESTIMATE") and c[11:].isdigit():
                    rows.append({"county": r.COUNTY, "borough": r.CTYNAME, "year": int(c[11:]),
                                 "population": int(r[c]), "vintage": key})
        _record(key, records_raw=n_raw, records_processed=len(df))
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- main build
def build() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    ntas, tracts = load_geography()
    acs = load_acs(set(tracts["geoid"]))
    tracts = tracts.merge(acs, on="geoid", how="left")
    pluto, landuse, zoning = load_pluto()
    tracts = tracts.merge(pluto, left_on="boroct2020", right_on="bct2020", how="left")
    stations, lines = load_gtfs()
    st_m = stations.to_crs(METRIC_CRS)

    # tract-level transit access (distance from tract centroid to nearest station)
    cent = tracts.geometry.representative_point()
    dist = gpd.GeoSeries(cent, crs=METRIC_CRS).apply(lambda p: st_m.distance(p).min())
    tracts["dist_station_m"] = dist.values
    tracts["near_station"] = (tracts["dist_station_m"] <= WALK_RADIUS_M).astype(float)

    # ---- aggregate tracts → NTA zones
    t = tracts.copy()
    t["pop"] = t["population"].fillna(0)
    t["inc_x_hh"] = t["median_income"] * t["occupied_units"]
    t["inc_w"] = np.where(t["median_income"].notna(), t["occupied_units"].fillna(0), 0)
    t["rent_x_r"] = t["median_rent"] * t["renter_occupied"]
    t["rent_w"] = np.where(t["median_rent"].notna(), t["renter_occupied"].fillna(0), 0)
    t["near_pop"] = t["near_station"] * t["pop"]
    t["dist_pop"] = t["dist_station_m"] * t["pop"]
    sums = ["pop", "occupied_units", "owner_occupied", "renter_occupied", "inc_x_hh", "inc_w", "rent_x_r", "rent_w",
            "near_pop", "dist_pop", "lots", "lotarea", "bldgarea", "resarea", "comarea", "officearea", "retailarea",
            "factryarea", "unitsres", "unitstotal", "assesstot", "res_capacity_sqft", "com_capacity_sqft"]
    for c in sums:
        t[c] = pd.to_numeric(t[c], errors="coerce").fillna(0) if c not in ("inc_x_hh", "rent_x_r") else t[c].fillna(0)
    z = t.groupby("nta2020")[sums].sum()
    z["tracts"] = t.groupby("nta2020").size()
    z["median_income"] = np.where(z["inc_w"] > 0, z["inc_x_hh"] / z["inc_w"].replace(0, np.nan), np.nan)
    z["median_rent"] = np.where(z["rent_w"] > 0, z["rent_x_r"] / z["rent_w"].replace(0, np.nan), np.nan)
    z["pct_pop_near_station"] = np.where(z["pop"] > 0, z["near_pop"] / z["pop"].replace(0, np.nan), np.nan)
    z["mean_dist_station_m"] = np.where(z["pop"] > 0, z["dist_pop"] / z["pop"].replace(0, np.nan), np.nan)

    # land-use and zoning shares
    t_lu = tracts[["boroct2020", "nta2020"]].merge(landuse, left_on="boroct2020", right_index=True, how="left").fillna(0)
    lu = t_lu.drop(columns=["boroct2020"]).groupby("nta2020").sum()
    lu = lu.div(lu.sum(axis=1).replace(0, np.nan), axis=0).add_prefix("lu_share_")
    t_zn = tracts[["boroct2020", "nta2020"]].merge(zoning, left_on="boroct2020", right_index=True, how="left").fillna(0)
    zn = t_zn.drop(columns=["boroct2020"]).groupby("nta2020").sum()
    zn_share = zn.div(zn.sum(axis=1).replace(0, np.nan), axis=0)
    dominant = zn_share.idxmax(axis=1).where(zn.sum(axis=1) > 0, "unknown")
    zn_share = zn_share.add_prefix("zone_share_")

    zones = ntas.set_index("nta2020")[["ntaname", "boroname", "borocode", "ntatype", "cdta2020", "geometry"]]
    zones = zones.join(z).join(lu).join(zn_share)
    zones["dominant_zoning"] = dominant.reindex(zones.index).fillna("unknown")
    zones["area_km2"] = zones.geometry.area / 1e6
    zones["pop_density_km2"] = zones["pop"] / zones["area_km2"]
    zones["residential_capacity_units"] = np.maximum(
        zones["unitsres"], zones["unitsres"] * zones["res_capacity_sqft"] / zones["resarea"].replace(0, np.nan)
    ).fillna(zones["unitsres"])
    # employment proxy from non-residential floor area (sq ft per worker, documented assumption)
    zones["est_jobs"] = (zones["officearea"] / 250 + zones["retailarea"] / 550 +
                         (zones["comarea"] - zones["officearea"] - zones["retailarea"]).clip(lower=0) / 600 +
                         zones["factryarea"] / 1000)
    # station service within zone
    sj = gpd.sjoin(st_m, zones.reset_index()[["nta2020", "geometry"]], predicate="within")
    zones["stations"] = sj.groupby("nta2020").size().reindex(zones.index).fillna(0)
    zones["station_departures"] = sj.groupby("nta2020")["weekday_departures"].sum().reindex(zones.index).fillna(0)
    stations = stations.merge(sj[["stop_id", "nta2020"]], on="stop_id", how="left")

    # residential flag: zones with almost no population (parks, airports, cemeteries)
    zones["residential"] = (zones["pop"] >= 500) & (zones["unitsres"] > 100)
    # documented, flagged imputation for simulation initialisation only
    zones["median_income_imputed"] = zones["median_income"].isna() & zones["residential"]
    zones["median_rent_imputed"] = zones["median_rent"].isna() & zones["residential"]
    boro_inc = zones.groupby("boroname")["median_income"].median()
    boro_rent = zones.groupby("boroname")["median_rent"].median()
    zones.loc[zones["median_income_imputed"], "median_income"] = zones.loc[zones["median_income_imputed"], "boroname"].map(boro_inc)
    zones.loc[zones["median_rent_imputed"], "median_rent"] = zones.loc[zones["median_rent_imputed"], "boroname"].map(boro_rent)

    zori = load_zori(zones.reset_index()[["nta2020", "geometry"]])
    traffic = load_traffic(zones.reset_index()[["nta2020", "geometry"]])
    permits = load_permits(zones.reset_index()[["nta2020", "geometry"]])
    poi, roads = load_osm(zones.reset_index()[["nta2020", "geometry"]])
    pep = load_pep()

    if not zori.empty:
        latest = zori[zori.year == zori.year.max() - (1 if zori.year.max() == datetime.now().year else 0)]
        zones["zori_latest"] = latest.set_index("nta2020")["zori"].reindex(zones.index)
        zones["zori_year"] = int(latest.year.max())
        zori.attrs.get("zip_zone_weights", pd.DataFrame()).to_csv(OUT / "zip_zone_weights.csv", index=False)
    if not traffic.empty:
        zones = zones.join(traffic.set_index("nta2020"))
    if not permits.empty:
        recent = permits[(permits.year >= 2021) & (permits.work_type == "Foundation")]
        zones["permits_foundation_since_2021"] = recent.groupby("nta2020")["permits"].sum().reindex(zones.index).fillna(0)
    if not poi.empty:
        zones = zones.join(poi.set_index("nta2020"))
    if not roads.empty:
        zones = zones.join(roads.set_index("nta2020"))

    # adjacency graph (NetworkX) on boundary contact
    zr = zones.reset_index()[["nta2020", "geometry"]]
    buf = zr.copy()
    buf["geometry"] = buf.geometry.buffer(30)
    pairs = gpd.sjoin(buf, buf, predicate="intersects")
    pairs = pairs[pairs.nta2020_left < pairs.nta2020_right]
    cents = zones.geometry.representative_point()
    G = nx.Graph()
    G.add_nodes_from(zones.index)
    for a, b in zip(pairs.nta2020_left, pairs.nta2020_right):
        G.add_edge(a, b, dist_m=float(cents[a].distance(cents[b])))
    # connect isolated components (e.g. islands) to nearest zone so routing is defined
    comps = sorted(nx.connected_components(G), key=len, reverse=True)
    for comp in comps[1:]:
        best = min(((a, b, cents[a].distance(cents[b])) for a in comp for b in comps[0]), key=lambda x: x[2])
        G.add_edge(best[0], best[1], dist_m=float(best[2]), bridge=True)
        comps[0] |= comp
    edges = pd.DataFrame([(a, b, d["dist_m"]) for a, b, d in G.edges(data=True)], columns=["a", "b", "dist_m"])
    edges.to_csv(OUT / "zone_adjacency.csv", index=False)

    cent_wgs = gpd.GeoSeries(cents, crs=METRIC_CRS).to_crs(WGS84)
    zones["centroid_lon"] = cent_wgs.x
    zones["centroid_lat"] = cent_wgs.y
    cm = zones.geometry.representative_point()
    zones["cx_m"] = cm.x
    zones["cy_m"] = cm.y

    drop = ["inc_x_hh", "inc_w", "rent_x_r", "rent_w", "near_pop", "dist_pop"]
    zones = zones.drop(columns=[c for c in drop if c in zones])
    zones = zones.rename(columns={"pop": "population"})
    out = zones.reset_index().rename(columns={"nta2020": "zone_id", "ntaname": "name", "boroname": "borough"})
    out.drop(columns="geometry").to_csv(OUT / "zone_attributes.csv", index=False)
    g = gpd.GeoDataFrame(out, geometry="geometry", crs=METRIC_CRS)
    g["geometry"] = g.geometry.simplify(25)
    g = g.to_crs(WGS84)
    num = g.select_dtypes("number").columns
    g[num] = g[num].round(4)
    g.to_file(OUT / "zones.geojson", driver="GeoJSON")
    stations.to_file(OUT / "stations.geojson", driver="GeoJSON")
    if not lines.empty:
        lines.to_file(OUT / "subway_lines.geojson", driver="GeoJSON")
    if not zori.empty:
        zori.to_csv(OUT / "zone_rent_history.csv", index=False)
    if not pep.empty:
        pep.to_csv(OUT / "borough_population.csv", index=False)
    if not traffic.empty:
        traffic.to_csv(OUT / "traffic_by_zone.csv", index=False)
    if not permits.empty:
        permits.to_csv(OUT / "permits_by_zone.csv", index=False)

    write_provenance(out)
    print(f"zones: {len(out)} ({int(out.residential.sum())} residential); population {int(out.population.sum()):,}")


def write_provenance(zones: pd.DataFrame) -> None:
    manifest = _manifest()
    entries = []
    for s in SOURCES:
        m = manifest.get(s.key, {})
        p = prov.get(s.key, {})
        status = m.get("status", "not_downloaded")
        processed = p.get("records_processed", 0)
        entries.append({
            "key": s.key, "name": s.name, "organization": s.organization, "url": s.url,
            "landing_page": s.landing_page, "license": s.license, "coverage": s.coverage,
            "required": s.required, "purpose": s.purpose, "notes": s.notes,
            "download_status": status if status != "cached" else "downloaded",
            "downloaded_at": m.get("downloaded_at"), "bytes": m.get("bytes"), "sha256": m.get("sha256"),
            "processing_status": "processed" if processed else ("unavailable" if status in ("failed", "not_downloaded") else "not_used"),
            "data_type": "observed",
            **p,
        })
    imputed = {
        "median_income_imputed_zones": int(zones["median_income_imputed"].sum()),
        "median_rent_imputed_zones": int(zones["median_rent_imputed"].sum()),
        "method": "Residential zones whose every tract lacks an ACS estimate receive the borough median "
                  "for simulation initialisation only; they are flagged *_imputed and shown as imputed in the UI.",
    }
    derived = [
        {"name": "Estimated jobs per zone", "type": "derived estimate",
         "method": "PLUTO floor area / typical sq ft per worker (office 250, retail 550, other commercial 600, factory 1000)"},
        {"name": "Residential capacity (units)", "type": "derived estimate",
         "method": "Existing units × (permitted residential FAR × lot area) / built residential floor area"},
        {"name": "Population within 800 m of a subway station", "type": "derived from observations",
         "method": "Tract representative point to nearest GTFS station (EPSG:32618), population-weighted"},
    ]
    doc = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "crs_processing": METRIC_CRS, "crs_output": WGS84, "zones": int(len(zones)),
           "residential_zones": int(zones["residential"].sum()),
           "datasets": entries, "imputation": imputed, "derived_indicators": derived}
    (OUT / "provenance.json").write_text(json.dumps(doc, indent=2, default=str))


if __name__ == "__main__":
    build()
