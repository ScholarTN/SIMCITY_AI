"""API endpoints, validation, limits and scenario comparison."""
from tests.conftest import wait_for

LIC = {"type": "Polygon", "coordinates": [[[-73.96, 40.74], [-73.93, 40.74], [-73.93, 40.76], [-73.96, 40.76], [-73.96, 40.74]]]}
SMALL = {"n_households": 300, "years": 2, "seed": 7}


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok" and r.json()["zones_loaded"] == 262


def test_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"


def test_data_status(client):
    d = client.get("/api/data/status").json()
    assert d["zones"] == 262 and len(d["datasets"]) >= 15


def test_geospatial(client):
    z = client.get("/api/geospatial/zones").json()
    assert z["type"] == "FeatureCollection" and len(z["features"]) == 262
    assert "existing_zoning" in client.get("/api/geospatial/layers").json()["layers"]
    assert len(client.get("/api/geospatial/layers/stations").json()["features"]) > 400
    assert client.get("/api/geospatial/layers/../../etc/passwd").status_code in (404, 422)


def test_policy_crud_and_validation(client):
    r = client.post("/api/policies", json={"name": "LIC rezoning", "type": "industrial_to_mixed_use", "geometry": LIC})
    assert r.status_code == 201
    pid = r.json()["id"]
    assert "QN0201" in r.json()["affected_zones"]
    assert any(p["id"] == pid for p in client.get("/api/policies").json())
    bad = client.post("/api/policies", json={"name": "x", "type": "industrial_to_mixed_use", "geometry": LIC,
                                             "params": {"far": 999}})
    assert bad.status_code == 422 and bad.json()["error"] == "invalid_policy"
    assert client.post("/api/policies", json={"name": "x", "type": "rm -rf", "geometry": LIC}).status_code == 422
    assert client.post("/api/policies", json={"name": "'; DROP TABLE policies;--", "type": "transit_station",
                                              "geometry": LIC}).status_code == 422
    assert client.post("/api/policies", json={"name": "x", "type": "transit_station"}).status_code == 422
    assert client.post("/api/policies", json={"name": "x", "type": "transit_station", "geometry": LIC,
                                              "extra": 1}).status_code == 422
    assert client.delete(f"/api/policies/{pid}").status_code == 204


def test_resource_limits(client):
    for params in ({"n_households": 50000}, {"years": 50}, {"n_households": 10}, {"rental_price_elasticity": -5}):
        r = client.post("/api/simulation/run", json={"params": params})
        assert r.status_code == 422, params
    assert client.post("/api/simulation/run", json={"params": SMALL, "policy_ids": ["doesnotexist"]}).status_code == 404


def test_run_status_results_and_analytics(client):
    r = client.post("/api/simulation/run", json={"params": SMALL, "label": "api test"})
    assert r.status_code == 202
    jid = r.json()["job_id"]
    assert wait_for(client, jid)["status"] == "completed"
    res = client.get(f"/api/simulation/results?job_id={jid}").json()
    assert len(res["yearly"]) == 3 and "zones" not in res
    for ep in ("overview", "housing", "transport", "gentrification"):
        assert client.get(f"/api/analytics/{ep}?job_id={jid}").status_code == 200
    g = client.get(f"/api/analytics/gentrification?job_id={jid}&displacement=1&rent_growth=0").json()
    assert g["weights"]["rent_growth"] == 0.0
    assert g["weights"]["displacement"] == max(g["weights"].values())
    assert client.get(f"/api/geospatial/zone-metrics?job_id={jid}&year=1").json()["year"] == 1
    csv = client.get(f"/api/reports/export?job_id={jid}&format=csv")
    assert csv.status_code == 200 and "limitations" in csv.text and "attachment" in csv.headers["content-disposition"]
    pdf = client.get(f"/api/reports/export?job_id={jid}&format=pdf")
    assert pdf.content[:4] == b"%PDF"


def test_pause_resume_reset(client):
    jid = client.post("/api/simulation/run", json={"params": {**SMALL, "n_households": 3000, "years": 6}}).json()["job_id"]
    p = client.post("/api/simulation/pause", json={"job_id": jid})
    assert p.status_code == 200 and p.json()["status"] == "paused"
    assert client.post("/api/simulation/pause", json={"job_id": jid}).status_code == 409
    assert client.post("/api/simulation/resume", json={"job_id": jid}).json()["status"] in ("running", "queued")
    assert client.post("/api/simulation/reset", json={"job_id": jid}).json()["status"] in ("cancelled", "completed")
    assert client.post("/api/simulation/pause", json={"job_id": "ffffffff"}).status_code == 404
    assert client.post("/api/simulation/pause", json={"job_id": "../etc"}).status_code == 422


def test_scenario_comparison(client):
    pid = client.post("/api/policies", json={"name": "Rezone", "type": "industrial_to_residential",
                                             "zone_ids": ["QN0201"]}).json()["id"]
    a = client.post("/api/scenarios", json={"name": "Baseline", "params": SMALL}).json()
    b = client.post("/api/scenarios", json={"name": "Rezone", "params": SMALL, "policy_ids": [pid]}).json()
    wait_for(client, a["job_id"])
    wait_for(client, b["job_id"])
    names = [s["name"] for s in client.get("/api/scenarios").json()["scenarios"]]
    assert "Baseline" in names and "Rezone" in names
    c = client.get(f"/api/scenarios/compare?baseline={a['id']}&intervention={b['id']}").json()
    assert c["identical_starting_conditions"] is True
    assert c["final"]["housing_units"]["diff"] > 0
    assert len(c["zone_differences"]) == 262


def test_errors_hide_internals(client):
    r = client.get("/api/simulation/results?job_id=abcdef12")
    assert r.status_code == 404 and "Traceback" not in r.text
    assert client.get("/api/simulation/results?job_id=<script>").status_code == 422
