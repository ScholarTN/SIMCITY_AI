import os
import sys
import tempfile
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
_tmp = tempfile.mkdtemp(prefix="simcity-test-")
os.environ["SIMCITY_DB_PATH"] = str(Path(_tmp) / "test.db")
os.environ["SIMCITY_RATE_LIMIT_PER_MINUTE"] = "100000"
os.environ["SIMCITY_SIM_RATE_LIMIT_PER_MINUTE"] = "1000"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def city():
    from app.sim.citydata import load_city
    return load_city()


def wait_for(client, job_id, timeout=120):
    import time
    t = time.time()
    while time.time() - t < timeout:
        s = client.get(f"/api/simulation/status?job_id={job_id}").json()
        if s["status"] in ("completed", "failed", "cancelled"):
            return s
        time.sleep(0.2)
    raise TimeoutError(job_id)
