"""Entry point for platforms that start a Python web app from the repository root.

    uvicorn main:app --host 0.0.0.0 --port $PORT

It serves the API and the prebuilt dashboard in frontend/dist from one process.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "backend"))

from app.main import app  # noqa: E402

__all__ = ["app"]
