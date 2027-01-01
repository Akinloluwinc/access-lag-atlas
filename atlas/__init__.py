"""Access Lag Atlas core engine (pure Python standard library).

Provides unified deterministic builds, multi-modality QC checks, schema validation,
and PR impact diffs across vaccines, medicines, and future modalities.
"""
from __future__ import annotations

import pathlib

REPO = pathlib.Path(__file__).resolve().parent.parent
DATA = REPO / "data"
MED = DATA / "medicines"
DX = DATA / "diagnostics"
BIO = DATA / "biologics"
UNIFIED = DATA / "unified"
OVERRIDES = DATA / "overrides"
REGISTRY = REPO / "registry"
SCHEMAS = REPO / "schemas"
SOURCES = REPO / "sources"
CHECKS = DATA / "checks"
DIST = REPO / "dist"

__version__ = "1.3.1"
DATASET_VERSION = "1.3.1"
DATA_LICENSE = "CC-BY-4.0"
CODE_LICENSE = "MIT"
CONTACT_EMAIL = "hello@accesslagatlas.org"
CANONICAL_URL = "https://accesslagatlas.org"
REPO_URL = "https://github.com/Akinloluwinc/access-lag-atlas"

# What a citation needs besides the version. RELEASE_DATE is the day DATASET_VERSION was released.
# The DOI stands for all versions, and the authors are those Zenodo has on record for it.
RELEASE_DATE = "2026-12-28"
DOI = "10.5281/zenodo.25713537"
CITATION_AUTHORS = {
    "apa": "Akinloluwa, O., & Access Lag Atlas Contributors",
    "bibtex": "Akinloluwa, Olaoluwa and {Access Lag Atlas Contributors}",
}

# The archived source files belong to their publishers and are kept in a separate archive.
# This repository only lists them (address, date, SHA-256) in sources/manifest.csv.
ARCHIVE_INCLUDED = False

from atlas.query import AtlasClient  # noqa: E402, F401
