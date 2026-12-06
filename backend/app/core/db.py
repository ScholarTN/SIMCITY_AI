"""SQLite persistence (stdlib sqlite3, parameterised queries only).

The schema is deliberately PostgreSQL/PostGIS-portable: geometries are stored as
GeoJSON text (``geometry_geojson``) which maps to ``geometry(Geometry, 4326)`` via
``ST_GeomFromGeoJSON`` in PostGIS; JSON columns map to ``jsonb``.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS policies (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    type TEXT NOT NULL,
    geometry_geojson TEXT,
    zone_ids_json TEXT,
    params_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scenarios (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT,
    params_json TEXT NOT NULL,
    policy_ids_json TEXT NOT NULL,
    job_id TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    job_id TEXT PRIMARY KEY,
    scenario_id TEXT,
    label TEXT,
    status TEXT NOT NULL,
    params_json TEXT NOT NULL,
    policies_json TEXT NOT NULL,
    results_json TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
"""

_lock = threading.Lock()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex[:12]


@contextmanager
def connect():
    Path(settings.db_path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(settings.db_path, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        with _lock:
            yield con
            con.commit()
    finally:
        con.close()


def init_db() -> None:
    with connect() as con:
        con.executescript(SCHEMA)


# ---------------------------------------------------------------- policies
def insert_policy(name: str, ptype: str, geometry: dict | None, zone_ids: list[str] | None, params: dict) -> dict:
    pid = new_id()
    with connect() as con:
        con.execute("INSERT INTO policies VALUES (?,?,?,?,?,?,?)",
                    (pid, name, ptype, json.dumps(geometry) if geometry else None,
                     json.dumps(zone_ids) if zone_ids else None, json.dumps(params), now()))
    return get_policy(pid)


def _policy_row(r: sqlite3.Row) -> dict:
    return {"id": r["id"], "name": r["name"], "type": r["type"],
            "geometry": json.loads(r["geometry_geojson"]) if r["geometry_geojson"] else None,
            "zone_ids": json.loads(r["zone_ids_json"]) if r["zone_ids_json"] else None,
            "params": json.loads(r["params_json"]), "created_at": r["created_at"]}


def get_policy(pid: str) -> dict | None:
    with connect() as con:
        r = con.execute("SELECT * FROM policies WHERE id = ?", (pid,)).fetchone()
    return _policy_row(r) if r else None


def list_policies() -> list[dict]:
    with connect() as con:
        rows = con.execute("SELECT * FROM policies ORDER BY created_at DESC, id").fetchall()
    return [_policy_row(r) for r in rows]


def delete_policy(pid: str) -> bool:
    with connect() as con:
        cur = con.execute("DELETE FROM policies WHERE id = ?", (pid,))
    return cur.rowcount > 0


# ---------------------------------------------------------------- scenarios
def insert_scenario(name: str, description: str, params: dict, policy_ids: list[str]) -> dict:
    sid = new_id()
    with connect() as con:
        con.execute("INSERT INTO scenarios VALUES (?,?,?,?,?,?,?)",
                    (sid, name, description, json.dumps(params), json.dumps(policy_ids), None, now()))
    return get_scenario(sid)


def set_scenario_job(sid: str, job_id: str) -> None:
    with connect() as con:
        con.execute("UPDATE scenarios SET job_id = ? WHERE id = ?", (job_id, sid))


def _scenario_row(r: sqlite3.Row) -> dict:
    return {"id": r["id"], "name": r["name"], "description": r["description"],
            "params": json.loads(r["params_json"]), "policy_ids": json.loads(r["policy_ids_json"]),
            "job_id": r["job_id"], "created_at": r["created_at"]}


def get_scenario(sid: str) -> dict | None:
    with connect() as con:
        r = con.execute("SELECT * FROM scenarios WHERE id = ?", (sid,)).fetchone()
    return _scenario_row(r) if r else None


def list_scenarios() -> list[dict]:
    with connect() as con:
        rows = con.execute("SELECT * FROM scenarios ORDER BY created_at DESC, id").fetchall()
    return [_scenario_row(r) for r in rows]


# ---------------------------------------------------------------- runs
def upsert_run(job_id: str, *, scenario_id: str | None, label: str, status: str, params: dict,
               policies: list[dict], results: dict | None = None, error: str | None = None,
               finished: bool = False) -> None:
    with connect() as con:
        con.execute(
            """INSERT INTO runs (job_id, scenario_id, label, status, params_json, policies_json, results_json,
                                 error, created_at, finished_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(job_id) DO UPDATE SET status=excluded.status, results_json=excluded.results_json,
                   error=excluded.error, finished_at=excluded.finished_at""",
            (job_id, scenario_id, label, status, json.dumps(params), json.dumps(policies),
             json.dumps(results) if results is not None else None, error, now(), now() if finished else None))


def get_run(job_id: str) -> dict | None:
    with connect() as con:
        r = con.execute("SELECT * FROM runs WHERE job_id = ?", (job_id,)).fetchone()
    if not r:
        return None
    return {"job_id": r["job_id"], "scenario_id": r["scenario_id"], "label": r["label"], "status": r["status"],
            "params": json.loads(r["params_json"]), "policies": json.loads(r["policies_json"]),
            "results": json.loads(r["results_json"]) if r["results_json"] else None, "error": r["error"],
            "created_at": r["created_at"], "finished_at": r["finished_at"]}


def list_runs(limit: int = 50) -> list[dict]:
    with connect() as con:
        rows = con.execute("SELECT job_id, scenario_id, label, status, params_json, created_at, finished_at "
                           "FROM runs ORDER BY created_at DESC LIMIT ?", (int(limit),)).fetchall()
    return [{"job_id": r["job_id"], "scenario_id": r["scenario_id"], "label": r["label"], "status": r["status"],
             "params": json.loads(r["params_json"]), "created_at": r["created_at"], "finished_at": r["finished_at"]}
            for r in rows]


def delete_run(job_id: str) -> None:
    with connect() as con:
        con.execute("DELETE FROM runs WHERE job_id = ?", (job_id,))
