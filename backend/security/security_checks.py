"""Executable security checks against a running SimCity AI server.

Usage (from backend/):
    SIMCITY_RATE_LIMIT_PER_MINUTE=40 SIMCITY_DB_PATH=/tmp/sec.db PYTHONPATH=. uvicorn app.main:app --port 8001 &
    PYTHONPATH=. python -m security.security_checks --base http://127.0.0.1:8001 --rate-limit 40

Each check sends real HTTP requests and records PASS/FAIL with the observed evidence.
Writes docs/security_check_results.json. Exit code 1 if any check fails.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
results: list[dict] = []


def check(name: str, ok: bool, evidence: str) -> None:
    results.append({"check": name, "result": "PASS" if ok else "FAIL", "evidence": evidence[:300]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {evidence[:160]}")


def no_trace(text: str) -> bool:
    return not re.search(r"Traceback|File \"/|line \d+, in |sqlite3\.|psycopg|Exception:", text)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8001")
    ap.add_argument("--rate-limit", type=int, default=40)
    a = ap.parse_args()
    B = a.base
    s = requests.Session()

    # 1. security headers
    r = s.get(B + "/api/health")
    h = r.headers
    check("security headers present", all(k in h for k in ["X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy"]),
          f"nosniff={h.get('X-Content-Type-Options')} frame={h.get('X-Frame-Options')} referrer={h.get('Referrer-Policy')}")
    r = s.get(B + "/")
    csp = r.headers.get("Content-Security-Policy", "")
    check("content security policy on app pages", "default-src 'self'" in csp and "frame-ancestors 'none'" in csp, csp[:120])

    # 2. CORS restricted to configured origins
    r = s.options(B + "/api/policies", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    acao = r.headers.get("access-control-allow-origin")
    check("CORS rejects unknown origin", acao is None, f"status={r.status_code} allow-origin={acao}")
    r = s.options(B + "/api/policies", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"})
    check("CORS allows configured origin", r.headers.get("access-control-allow-origin") == "http://localhost:5173",
          f"allow-origin={r.headers.get('access-control-allow-origin')}")

    # 3. SQL injection attempts are treated as data / rejected by validation
    inj = "x' OR '1'='1"
    r = s.get(B + "/api/simulation/results", params={"job_id": inj})
    check("SQL injection in query parameter rejected", r.status_code in (404, 422) and no_trace(r.text), f"{r.status_code} {r.text[:120]}")
    r = s.post(B + "/api/policies", json={"name": "Robert'); DROP TABLE policies;--", "type": "upzoning", "zone_ids": ["BK0101"]})
    check("SQL injection in policy name rejected by input validation", r.status_code == 422, f"{r.status_code} {r.text[:120]}")
    r2 = s.get(B + "/api/policies")
    check("policies table intact after injection attempt", r2.status_code == 200 and isinstance(r2.json(), list), f"{r2.status_code}")
    r = s.post(B + "/api/policies", json={"name": "ok name", "type": "upzoning", "zone_ids": ["BK01' --"]})
    check("injection in zone id rejected", r.status_code == 422, f"{r.status_code}")

    # 4. geometry validation
    far = {"type": "Polygon", "coordinates": [[[2.35, 48.85], [2.36, 48.85], [2.36, 48.86], [2.35, 48.85]]]}
    r = s.post(B + "/api/policies", json={"name": "Paris", "type": "high_density_residential", "geometry": far})
    check("polygon outside NYC rejected", r.status_code == 422, f"{r.status_code} {r.text[:120]}")
    bowtie = {"type": "Polygon", "coordinates": [[[-73.95, 40.70], [-73.93, 40.72], [-73.93, 40.70], [-73.95, 40.72], [-73.95, 40.70]]]}
    r = s.post(B + "/api/policies", json={"name": "Bowtie", "type": "high_density_residential", "geometry": bowtie})
    check("self-intersecting polygon rejected", r.status_code == 422, f"{r.status_code} {r.text[:120]}")
    ring = [[-73.95 + 0.0001 * i, 40.70 + 0.00005 * (i % 2)] for i in range(600)]
    ring.append(ring[0])
    r = s.post(B + "/api/policies", json={"name": "Huge", "type": "high_density_residential", "geometry": {"type": "Polygon", "coordinates": [ring]}})
    check("polygon vertex limit enforced", r.status_code == 422, f"{r.status_code} {r.text[:120]}")
    r = s.post(B + "/api/policies", json={"name": "Wrong type", "type": "transit_corridor",
                                          "geometry": {"type": "Point", "coordinates": [-73.95, 40.7]}})
    check("geometry type checked per intervention", r.status_code == 422, f"{r.status_code}")
    r = s.post(B + "/api/policies", json={"name": "bad", "type": "not_a_type", "zone_ids": ["BK0101"]})
    check("unknown intervention type rejected", r.status_code == 422, f"{r.status_code}")

    # 5. resource limits
    r = s.post(B + "/api/simulation/run", json={"params": {"n_households": 10_000_000, "years": 5}})
    check("agent count limit enforced", r.status_code == 422, f"{r.status_code} {r.text[:120]}")
    r = s.post(B + "/api/simulation/run", json={"params": {"n_households": 1000, "years": 500}})
    check("simulation length limit enforced", r.status_code == 422, f"{r.status_code}")
    r = s.post(B + "/api/simulation/run", json={"params": {"n_households": 1000, "years": 1, "unknown_field": 1}})
    check("unknown fields rejected (strict schemas)", r.status_code == 422, f"{r.status_code}")
    big = "x" * 600_000
    r = s.post(B + "/api/policies", data=json.dumps({"name": big}), headers={"Content-Type": "application/json"})
    check("oversized request body rejected", r.status_code == 413, f"{r.status_code}")

    # 6. error responses never contain stack traces
    r = s.post(B + "/api/policies", data="{not json", headers={"Content-Type": "application/json"})
    check("malformed JSON returns clean error", r.status_code == 422 and no_trace(r.text), f"{r.status_code} {r.text[:100]}")
    r = s.get(B + "/api/analytics/overview", params={"job_id": "deadbeef0000"})
    check("unknown job returns clean 404", r.status_code == 404 and no_trace(r.text), f"{r.status_code} {r.text[:100]}")
    r = s.get(B + "/api/reports/export", params={"job_id": "deadbeef0000", "format": "pdf"})
    check("export of unknown job returns clean error", r.status_code in (404, 422) and no_trace(r.text), f"{r.status_code}")
    r = s.get(B + "/api/reports/export", params={"job_id": "deadbeef0000", "format": "../../etc/passwd"})
    check("export format restricted", r.status_code == 422, f"{r.status_code}")

    # 7. path traversal on static file serving
    for p in ["/../../etc/passwd", "/%2e%2e/%2e%2e/etc/passwd", "/assets/../../backend/app/main.py", "/..%2f..%2fbackend%2fapp%2fcore%2fconfig.py"]:
        r = s.get(B + p)
        leaked = "root:x:" in r.text or "BaseSettings" in r.text or "FastAPI(" in r.text
        check(f"path traversal blocked ({p})", not leaked, f"{r.status_code} len={len(r.text)}")

    # 8. no secrets in tracked files
    try:
        files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
        pat = re.compile(r"(AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,}|pk\.eyJ[A-Za-z0-9_\-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|rnd_[A-Za-z0-9]{20,})")
        hits = []
        for f in files:
            pth = ROOT / f
            if pth.suffix in {".png", ".jpg", ".pdf", ".ico", ".zip"} or not pth.is_file():
                continue
            if pat.search(pth.read_text(errors="ignore")):
                hits.append(f)
        env_tracked = [f for f in files if re.search(r"(^|/)\.env($|\.)", f) and not f.endswith(".env.example")]
        check("no credentials or .env files tracked in git", not hits and not env_tracked, f"pattern hits={hits} env files={env_tracked} ({len(files)} files scanned)")
    except Exception as e:  # pragma: no cover
        check("no credentials or .env files tracked in git", False, f"scan failed: {e}")

    # 9. rate limiting (last: it exhausts the window)
    codes = []
    for _ in range(a.rate_limit + 5):
        codes.append(s.get(B + "/api/policies/types").status_code)
    check("API rate limit enforced", 429 in codes, f"first 429 after {codes.index(429) if 429 in codes else 'never'} requests (limit {a.rate_limit}/min)")
    r = s.get(B + "/api/health")
    check("health endpoint exempt from rate limit", r.status_code == 200, f"{r.status_code}")

    out = ROOT / "docs" / "security_check_results.json"
    passed = sum(1 for x in results if x["result"] == "PASS")
    out.write_text(json.dumps({"run_at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "base": B,
                               "passed": passed, "total": len(results), "checks": results}, indent=1))
    print(f"{passed}/{len(results)} checks passed")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
