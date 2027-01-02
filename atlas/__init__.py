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
AUTHOR = {"name": "Olaoluwa Akinloluwa", "orcid": "https://orcid.org/0000-0002-8825-2629"}
CITATION_AUTHORS = {
    "apa": "Akinloluwa, O., & Access Lag Atlas Contributors",
    "bibtex": "Akinloluwa, Olaoluwa and {Access Lag Atlas Contributors}",
}

# The release that Zenodo, PyPI and Hugging Face hold under DATASET_VERSION, named by the SHA-256 of its
# data/unified/milestones.csv (data/unified/build_manifest.json at the release tag). A build whose milestones
# differ carries the same version label but is a preview: nobody can cite it from the archive.
# Set this at every release, in the commit that is tagged.
ARCHIVED_RELEASE = {
    "version": "1.3.1",
    "date": "2026-12-28",
    "products": 30,
    "countries": 33,
    "milestones_sha256": "213c404b23108bcedceba67f23dbc91dd139509d3198df9d59bb279fde3b4cfc",
}


def release_match() -> str:
    """'archived' if the milestones table is the one the archived release holds, otherwise 'preview'."""
    import hashlib

    digest = hashlib.sha256((UNIFIED / "milestones.csv").read_bytes()).hexdigest()
    return "archived" if digest == ARCHIVED_RELEASE["milestones_sha256"] else "preview"


# The archived source files belong to their publishers and are kept in a separate archive.
# This repository only lists them (address, date, SHA-256) in sources/manifest.csv.
ARCHIVE_INCLUDED = False

from atlas.query import AtlasClient  # noqa: E402, F401
