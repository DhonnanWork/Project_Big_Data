"""Central configuration for the tvOneNews actor-mapping pipeline.

Everything the DAG, the loaders and the dashboard need to agree on lives here:
paths, warehouse connection strings, crawl targets and the keyword sets that
decide what counts as "government news".
"""

from __future__ import annotations

import os
import re
from pathlib import Path

# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------
PROJECT_ROOT = Path(
    os.environ.get("PROJECT_ROOT", Path(__file__).resolve().parent.parent)
)
DATA_DIR = PROJECT_ROOT / "data"
STAGING_DIR = DATA_DIR / "staging"


def safe_name(value: str) -> str:
    """Buat nama yang diterima semua filesystem.

    Run id Airflow berbentuk ``scheduled__2026-12-07T20:00:00+00:00``; NTFS
    (Windows) menolak ':' di nama file, jadi file staging tidak bisa ditulis
    kalau folder data/ di-bind mount dari drive Windows.
    """
    return re.sub(r"[^A-Za-z0-9_.-]", "-", value)


def staging_path(run_id: str) -> Path:
    return STAGING_DIR / f"crawl_{safe_name(run_id)}.json"
SQL_DIR = PROJECT_ROOT / "sql"

# --------------------------------------------------------------------------
# Warehouse connections
#
# Inside docker-compose the three database containers are addressable by name
# (bronze / silver / gold) on port 5432. When running on the host for a quick
# test, set e.g. BRONZE_HOST=localhost BRONZE_PORT=5001.
# --------------------------------------------------------------------------
TIERS = ("bronze", "silver", "gold")

_CREDS = {
    "bronze": ("l1", "l1admin"),
    "silver": ("l2", "l2admin"),
    "gold": ("l3", "l3admin"),
}


def dsn(tier: str) -> str:
    """Return a libpq connection string for one warehouse tier."""
    if tier not in TIERS:
        raise ValueError(f"unknown warehouse tier: {tier!r}")

    explicit = os.environ.get(f"{tier.upper()}_DSN")
    if explicit:
        return explicit

    user, password = _CREDS[tier]
    host = os.environ.get(f"{tier.upper()}_HOST", tier if not _on_host() else "localhost")
    port = os.environ.get(f"{tier.upper()}_PORT", "5432" if not _on_host() else _HOST_PORT[tier])
    return (
        f"host={host} port={port} dbname={tier} "
        f"user={os.environ.get(tier.upper() + '_USER', user)} "
        f"password={os.environ.get(tier.upper() + '_PASSWORD', password)}"
    )


_HOST_PORT = {"bronze": "5001", "silver": "5002", "gold": "5003"}


def _on_host() -> bool:
    """True when we are not running inside the docker network."""
    return os.environ.get("RUN_MODE", "docker") == "host"


# --------------------------------------------------------------------------
# Crawl targets
# --------------------------------------------------------------------------
BASE_URL = "https://www.tvonenews.com"

# Section index pages. Between them these expose roughly 450-500 unique
# article URLs on any given day, which is plenty for a batch ingestion cycle.
SECTIONS = (
    "berita",
    "berita/nasional",
    "berita/internasional",
    "berita/opini",
    "ekonomi",
    "daerah",
    "daerah/jabar",
    "daerah/jateng",
    "daerah/jatim",
    "daerah/sumatra",
    "daerah/sulawesi",
    "daerah/bali",
    "daerah/banten",
    "daerah/yogyakarta",
    "daerah/regional",
    "channel/news",
    "channel/investigasi-tvone",
    "breaking-news",
    "indeks",
)

# Politeness: the design document promises a 2 second pause between requests.
REQUEST_DELAY = float(os.environ.get("REQUEST_DELAY", "2.0"))
REQUEST_TIMEOUT = float(os.environ.get("REQUEST_TIMEOUT", "25"))
MAX_ARTICLES = int(os.environ.get("MAX_ARTICLES", "300"))
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# A run identifier shared by every task in one DAG execution.
RUN_ID_ENV = "TVONE_RUN_ID"
