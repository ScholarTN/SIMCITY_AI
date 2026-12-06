"""Catalogue of every external dataset used by SimCity AI.

Each entry documents the publishing organisation, the exact URL/query used,
the licence and whether the application can run without it. The download
script (``download.py``) writes the date, size and checksum of what it
actually retrieved to ``data/raw/manifest.json``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlencode

SODA = "https://data.cityofnewyork.us/resource"
NYC_COUNTIES = {"1": "061", "2": "005", "3": "047", "4": "081", "5": "085"}
BORO_NAMES = {"1": "Manhattan", "2": "Bronx", "3": "Brooklyn", "4": "Queens", "5": "Staten Island"}
NYC_BBOX = (40.477, -74.26, 40.917, -73.70)  # south, west, north, east


def soda(dataset: str, ext: str = "json", **params: str) -> str:
    return f"{SODA}/{dataset}.{ext}?" + urlencode(params, safe="$(),*'=<>:")


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    organization: str
    url: str
    filename: str
    license: str
    coverage: str
    required: bool
    purpose: str
    landing_page: str = ""
    method: str = "GET"
    data: str | None = None
    notes: str = ""
    extra: dict = field(default_factory=dict)


PLUTO_AGG_SELECT = (
    "bct2020, count(*) as lots, sum(lotarea) as t_lotarea, sum(bldgarea) as t_bldgarea, "
    "sum(resarea) as t_resarea, sum(comarea) as t_comarea, sum(officearea) as t_officearea, "
    "sum(retailarea) as t_retailarea, sum(factryarea) as t_factryarea, sum(unitsres) as t_unitsres, "
    "sum(unitstotal) as t_unitstotal, avg(numfloors) as avgfloors, sum(assesstot) as t_assesstot, "
    "sum(lotarea*residfar) as res_capacity_sqft, sum(lotarea*commfar) as com_capacity_sqft, "
    "avg(yearbuilt) as avg_yearbuilt"
)

SOURCES: list[Source] = [
    Source(
        key="tracts_2020",
        name="2020 Census Tracts (NYC clipped to shoreline)",
        organization="NYC Department of City Planning via NYC Open Data",
        url=soda("63ge-mke6", "geojson", **{"$limit": "5000"}),
        filename="nyc_tracts_2020.geojson",
        license="NYC Open Data Terms of Use (public, no restrictions on reuse)",
        coverage="New York City, 2,325 census tracts",
        required=True,
        purpose="Geographic units; tract→NTA relationship",
        landing_page="https://data.cityofnewyork.us/City-Government/2020-Census-Tracts/63ge-mke6",
    ),
    Source(
        key="ntas_2020",
        name="2020 Neighborhood Tabulation Areas (NTAs)",
        organization="NYC Department of City Planning via NYC Open Data",
        url=soda("9nt8-h7nd", "geojson", **{"$limit": "500"}),
        filename="nyc_ntas_2020.geojson",
        license="NYC Open Data Terms of Use",
        coverage="New York City, 262 NTAs",
        required=True,
        purpose="Simulation zones (neighbourhood level)",
        landing_page="https://data.cityofnewyork.us/City-Government/2020-Neighborhood-Tabulation-Areas-NTAs-/9nt8-h7nd",
    ),
    Source(
        key="pluto_tract",
        name="PLUTO — aggregated to 2020 census tract",
        organization="NYC Department of City Planning via NYC Open Data",
        url=soda("64uk-42ks", "json", **{"$select": PLUTO_AGG_SELECT, "$group": "bct2020", "$limit": "10000"}),
        filename="pluto_by_tract.json",
        license="NYC Open Data Terms of Use",
        coverage="All ~858k NYC tax lots, aggregated server-side (owner names never downloaded)",
        required=True,
        purpose="Building stock, residential units, floor area by use, zoning capacity (FAR × lot area)",
        landing_page="https://data.cityofnewyork.us/City-Government/Primary-Land-Use-Tax-Lot-Output-PLUTO-/64uk-42ks",
    ),
    Source(
        key="pluto_landuse",
        name="PLUTO — lot area by land-use class and tract",
        organization="NYC Department of City Planning via NYC Open Data",
        url=soda("64uk-42ks", "json", **{"$select": "bct2020, landuse, sum(lotarea) as t_lotarea, count(*) as lots",
                                         "$group": "bct2020, landuse", "$limit": "60000"}),
        filename="pluto_landuse_by_tract.json",
        license="NYC Open Data Terms of Use",
        coverage="All NYC tax lots",
        required=True,
        purpose="Existing land-use mix (residential, commercial, industrial, ...)",
        landing_page="https://data.cityofnewyork.us/City-Government/Primary-Land-Use-Tax-Lot-Output-PLUTO-/64uk-42ks",
    ),
    Source(
        key="pluto_zoning",
        name="PLUTO — lot area by primary zoning district and tract",
        organization="NYC Department of City Planning via NYC Open Data",
        url=soda("64uk-42ks", "json", **{"$select": "bct2020, zonedist1, sum(lotarea) as t_lotarea",
                                         "$group": "bct2020, zonedist1", "$limit": "80000"}),
        filename="pluto_zoning_by_tract.json",
        license="NYC Open Data Terms of Use",
        coverage="All NYC tax lots",
        required=True,
        purpose="Existing zoning (R / C / M / park districts)",
        landing_page="https://data.cityofnewyork.us/City-Government/Primary-Land-Use-Tax-Lot-Output-PLUTO-/64uk-42ks",
    ),
] + [
    Source(
        key=f"acs_{t}",
        name=f"ACS 2019–2023 5-Year, table {t.upper()}",
        organization="U.S. Census Bureau, American Community Survey",
        url=f"https://www2.census.gov/programs-surveys/acs/summary_file/2023/table-based-SF/data/5YRData/acsdt5y2023-{t}.dat",
        filename=f"acsdt5y2023-{t}.dat",
        license="U.S. Government work — public domain",
        coverage="All U.S. geographies; filtered to NYC census tracts",
        required=True,
        purpose=purpose,
        landing_page="https://www.census.gov/programs-surveys/acs/data/summary-file.html",
        notes="Table-based Summary File used because api.census.gov now requires an API key; values are identical to the API.",
    )
    for t, purpose in [
        ("b01003", "B01003_001E total population"),
        ("b19013", "B19013_001E median household income"),
        ("b25064", "B25064_001E median gross rent"),
        ("b25003", "B25003_002E/_003E owner / renter occupied units"),
    ]
] + [
    Source(
        key="zori_zip",
        name="Zillow Observed Rent Index (ZORI), ZIP level, smoothed, all homes",
        organization="Zillow Research",
        url="https://files.zillowstatic.com/research/public_csvs/zori/Zip_zori_uc_sfrcondomfr_sm_month.csv",
        filename="Zip_zori_uc_sfrcondomfr_sm_month.csv",
        license="Zillow Research data terms: free for public use with attribution ('Data provided by Zillow'); no redistribution of raw files",
        coverage="U.S. ZIP codes with sufficient listings; filtered to NYC ZIPs",
        required=False,
        purpose="Historical rent trends for calibration/back-testing",
        landing_page="https://www.zillow.com/research/data/",
    ),
    Source(
        key="modzcta",
        name="Modified ZIP Code Tabulation Areas (MODZCTA)",
        organization="NYC Department of Health and Mental Hygiene (GitHub)",
        url="https://raw.githubusercontent.com/nychealth/coronavirus-data/master/Geography-resources/MODZCTA_2010_WGS1984.geo.json",
        filename="modzcta.geojson",
        license="NYC DOHMH open data (public)",
        coverage="NYC, 177 MODZCTAs",
        required=False,
        purpose="Maps ZIP-level Zillow rents to simulation zones",
        landing_page="https://github.com/nychealth/coronavirus-data",
    ),
    Source(
        key="gtfs_subway",
        name="MTA NYC Subway static GTFS",
        organization="Metropolitan Transportation Authority",
        url="https://rrgtfsfeeds.s3.amazonaws.com/gtfs_subway.zip",
        filename="gtfs_subway.zip",
        license="MTA Data Feed Agreement (free use with attribution)",
        coverage="NYC Subway (all routes, stations, schedules)",
        required=True,
        purpose="Stations, routes and service frequency → transit accessibility",
        landing_page="https://new.mta.info/developers",
    ),
    Source(
        key="traffic_counts",
        name="Automated Traffic Volume Counts — per segment average (2018+)",
        organization="NYC Department of Transportation via NYC Open Data",
        url=soda("7ym2-wayt", "json", **{
            "$select": "segmentid, wktgeom, boro, avg(vol) as avg_vol_15min, count(*) as n_obs, max(yr) as last_year",
            "$where": "yr >= '2018'",
            "$group": "segmentid, wktgeom, boro", "$limit": "50000"}),
        filename="traffic_counts_by_segment.json",
        license="NYC Open Data Terms of Use",
        coverage="Counted street segments in NYC, 2018 onward",
        required=False,
        purpose="Observed reference for the traffic-demand component",
        landing_page="https://data.cityofnewyork.us/Transportation/Automated-Traffic-Volume-Counts/7ym2-wayt",
    ),
    Source(
        key="dob_permits",
        name="DOB NOW: Build — Approved Permits (foundation / earthwork / demolition)",
        organization="NYC Department of Buildings via NYC Open Data",
        url=soda("rbx6-tga4", "json", **{
            "$select": "job_filing_number, work_type, issued_date, latitude, longitude, estimated_job_costs",
            "$where": "work_type in ('Foundation','Earth Work','Full Demolition') and filing_reason='Initial Permit' and latitude IS NOT NULL",
            "$limit": "100000"}),
        filename="dob_permits.json",
        license="NYC Open Data Terms of Use",
        coverage="DOB NOW permits citywide (applicant/owner fields not downloaded)",
        required=False,
        purpose="Historical construction activity → development pressure",
        landing_page="https://data.cityofnewyork.us/Housing-Development/DOB-NOW-Build-Approved-Permits/rbx6-tga4",
    ),
    Source(
        key="pep_2010s",
        name="County population estimates 2010–2019 (Vintage 2019)",
        organization="U.S. Census Bureau, Population Estimates Program",
        url="https://www2.census.gov/programs-surveys/popest/datasets/2010-2019/counties/totals/co-est2019-alldata.csv",
        filename="co-est2019-alldata.csv",
        license="U.S. Government work — public domain",
        coverage="All U.S. counties (filtered to the 5 NYC boroughs)",
        required=False,
        purpose="Population back-testing (calibration / validation split)",
        landing_page="https://www.census.gov/programs-surveys/popest.html",
    ),
    Source(
        key="pep_2020s",
        name="County population estimates 2020–2024 (Vintage 2024)",
        organization="U.S. Census Bureau, Population Estimates Program",
        url="https://www2.census.gov/programs-surveys/popest/datasets/2020-2024/counties/totals/co-est2024-alldata.csv",
        filename="co-est2024-alldata.csv",
        license="U.S. Government work — public domain",
        coverage="All U.S. counties (filtered to the 5 NYC boroughs)",
        required=False,
        purpose="Population back-testing (test split)",
        landing_page="https://www.census.gov/programs-surveys/popest.html",
    ),
    Source(
        key="osm_poi",
        name="OpenStreetMap points of interest (schools, hospitals, shops, offices)",
        organization="OpenStreetMap contributors (via Overpass API)",
        url="https://overpass-api.de/api/interpreter",
        method="POST",
        data=(
            "[out:json][timeout:180];("
            'nwr["amenity"~"^(school|college|university|hospital|clinic)$"](40.477,-74.26,40.917,-73.70);'
            'nwr["shop"](40.477,-74.26,40.917,-73.70);'
            'nwr["office"](40.477,-74.26,40.917,-73.70););out center tags;'
        ),
        filename="osm_poi.json",
        license="ODbL 1.0 — attribution '© OpenStreetMap contributors' and share-alike for derived databases",
        coverage="NYC bounding box",
        required=False,
        purpose="Amenity access and commercial locations",
        landing_page="https://download.geofabrik.de/north-america/us/new-york.html",
        notes="Same OSM data as the Geofabrik New York extract; Overpass is used to download only the NYC subset.",
    ),
    Source(
        key="osm_roads",
        name="OpenStreetMap major road network",
        organization="OpenStreetMap contributors (via Overpass API)",
        url="https://overpass-api.de/api/interpreter",
        method="POST",
        data=(
            "[out:json][timeout:180];"
            'way["highway"~"^(motorway|trunk|primary|secondary|tertiary)$"](40.477,-74.26,40.917,-73.70);'
            "out geom;"
        ),
        filename="osm_roads.json",
        license="ODbL 1.0 — attribution '© OpenStreetMap contributors'",
        coverage="NYC bounding box",
        required=False,
        purpose="Road capacity per zone for the congestion index",
        landing_page="https://download.geofabrik.de/north-america/us/new-york.html",
    ),
]

SOURCES_BY_KEY = {s.key: s for s in SOURCES}
