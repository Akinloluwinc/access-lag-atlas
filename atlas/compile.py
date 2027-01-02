"""Multi-format AI-native distribution compiler (`python3 -m atlas compile`).

Compiles data/unified/*.csv + DECISIONS.jsonl into machine-native formats under dist/:
  - dist/atlas.sqlite          Typed SQLite database with indexes & 6 epistemic SQL views
  - dist/atlas.duckdb          DuckDB analytical database (when duckdb is installed)
  - dist/parquet/*.parquet     Columnar Parquet tables (when duckdb is installed)
  - dist/csv/*.csv             Clean CSV distribution mirror
  - dist/jsonl/*.jsonl         Typed newline-delimited JSON per table
  - dist/atlas_bundle.json     Single-file typed JSON payload for edge Workers / browser
  - dist/datapackage.json      Frictionless Data Package metadata with SHA-256 hashes
  - dist/croissant.json        MLCommons Croissant 1.0 / Schema.org Dataset JSON-LD
  - dist/release_manifest.json Complete SHA-256 inventory of dist/ artifacts
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import shutil
import sqlite3
from typing import Any

from atlas import (
    ARCHIVED_RELEASE,
    CANONICAL_URL,
    CONTACT_EMAIL,
    CITATION_AUTHORS,
    DATA_LICENSE,
    DATASET_VERSION,
    DIST,
    DOI,
    RELEASE_DATE,
    REPO,
    REPO_URL,
    UNIFIED,
    __version__,
    release_match,
)
from atlas import words
from atlas.build import sha256_file
from atlas.discovery import write_discovery_files
from atlas.vaccines import read_csv, write_csv

# Typed column specs per table: "TEXT" | "INTEGER" | "REAL"
TABLE_SPECS: dict[str, dict[str, str]] = {
    "products": {
        "product_id": "TEXT",
        "display_name": "TEXT",
        "modality": "TEXT",
        "entity_granularity": "TEXT",
        "therapeutic_area": "TEXT",
        "specification": "TEXT",
        "manufacturer": "TEXT",
        "who_product_ids": "TEXT",
        "nra_of_record": "TEXT",
        "approval_route": "TEXT",
        "definition": "TEXT",
    },
    "countries": {
        "iso3": "TEXT",
        "name": "TEXT",
        "in_vaccine_slice": "TEXT",
        "in_medicine_slice": "TEXT",
        "in_diagnostic_slice": "TEXT",
        "in_biologic_slice": "TEXT",
        "regulator": "TEXT",
        "register_url": "TEXT",
        "register_date_meaning": "TEXT",
        "register_lapsed_dropped": "TEXT",
        "who_name": "TEXT",
        "global_fund_name": "TEXT",
        "unicef_name": "TEXT",
        "register_notes": "TEXT",
    },
    "sources": {
        "source_id": "TEXT",
        "modality_origin": "TEXT",
        "publisher": "TEXT",
        "title": "TEXT",
        "url": "TEXT",
        "retrieved_on": "TEXT",
        "access_method": "TEXT",
        "archived_copy": "TEXT",
        "archive_status": "TEXT",
        "sha256": "TEXT",
    },
    "milestones": {
        "product_id": "TEXT",
        "modality": "TEXT",
        "iso3": "TEXT",
        "milestone_code": "TEXT",
        "date": "TEXT",
        "date_precision": "TEXT",
        "status": "TEXT",
        "source_id": "TEXT",
        "evidence": "TEXT",
        "confidence": "TEXT",
        "role": "TEXT",
        "m6_scope": "TEXT",
        "regulatory_pathway": "TEXT",
        "source_sha256": "TEXT",
        "notes": "TEXT",
    },
    "caveats": {
        "product_id": "TEXT",
        "modality": "TEXT",
        "iso3": "TEXT",
        "milestone_code": "TEXT",
        "caveat": "TEXT",
        "segments": "TEXT",
        "reason": "TEXT",
    },
    "lags": {
        "product_id": "TEXT",
        "modality": "TEXT",
        "iso3": "TEXT",
        "role": "TEXT",
        "m6_scope": "TEXT",
        "segment": "TEXT",
        "kind": "TEXT",
        "from_code": "TEXT",
        "to_code": "TEXT",
        "from_date": "TEXT",
        "from_precision": "TEXT",
        "to_date": "TEXT",
        "to_precision": "TEXT",
        "lag_low_months": "REAL",
        "lag_high_months": "REAL",
        "status": "TEXT",
        "bound": "TEXT",
        "flags": "TEXT",
        "min_confidence": "TEXT",
        "caveats": "TEXT",
    },
    "lag_summary": {
        "modality": "TEXT",
        "segment": "TEXT",
        "role": "TEXT",
        "computed_pairs": "INTEGER",
        "clean_pairs": "INTEGER",
        "median_low_months": "REAL",
        "median_high_months": "REAL",
        "shortest_low_months": "REAL",
        "longest_high_months": "REAL",
        "negative_clean": "INTEGER",
        "upper_bound_pairs": "INTEGER",
        "lower_bound_pairs": "INTEGER",
        "unknown_bound_pairs": "INTEGER",
        "excluded_pairs": "INTEGER",
    },
    "prices_annual": {
        "product_id": "TEXT",
        "modality": "TEXT",
        "scope": "TEXT",
        "iso3": "TEXT",
        "year": "INTEGER",
        "presentation": "TEXT",
        "unit": "TEXT",
        "currency": "TEXT",
        "price_low": "REAL",
        "price_high": "REAL",
        "median_price": "REAL",
        "volume_weighted_price": "REAL",
        "transactions": "INTEGER",
        "flagged": "INTEGER",
        "supplier_or_segment": "TEXT",
        "source": "TEXT",
        "basis": "TEXT",
    },
    "lag_prices": {
        "product_id": "TEXT",
        "modality": "TEXT",
        "iso3": "TEXT",
        "role": "TEXT",
        "headline_lag_segment": "TEXT",
        "headline_lag_low_months": "REAL",
        "headline_lag_high_months": "REAL",
        "headline_lag_status": "TEXT",
        "headline_lag_bound": "TEXT",
        "first_delivery_date": "TEXT",
        "first_delivery_currency": "TEXT",
        "first_delivery_price_low": "REAL",
        "first_delivery_price_high": "REAL",
        "unit": "TEXT",
        "latest_year": "INTEGER",
        "latest_currency": "TEXT",
        "latest_price_low": "REAL",
        "latest_price_high": "REAL",
        "cost_per_person_first_usd": "REAL",
        "cost_per_person_latest_usd": "REAL",
        "cost_per_person_basis": "TEXT",
        "price_note": "TEXT",
    },
    "findings": {
        "modality": "TEXT",
        "figure": "TEXT",
        "group": "TEXT",
        "pairs": "INTEGER",
        "median_low_months": "REAL",
        "median_high_months": "REAL",
        "shortest_months": "REAL",
        "longest_months": "REAL",
        "median_share_low": "REAL",
        "median_share_high": "REAL",
        "smallest_share": "REAL",
        "largest_share": "REAL",
        "bounded_or_excluded": "INTEGER",
        "waiting": "INTEGER",
        "which": "TEXT",
        "note": "TEXT",
    },
    "context_country": {
        "iso3": "TEXT",
        "country_name": "TEXT",
        "world_bank_income_group": "TEXT",
        "gni_per_capita_usd": "REAL",
        "gni_year": "INTEGER",
        "population_total": "INTEGER",
        "population_0_14": "INTEGER",
        "population_year": "INTEGER",
        "gavi_eligible": "TEXT",
        "gavi_transition_phase": "TEXT",
        "global_fund_tracked_deliveries": "INTEGER",
        "who_region": "TEXT",
        "context_sources": "TEXT",
    },
    "decisions": {
        "decision_id": "TEXT",
        "date": "TEXT",
        "status": "TEXT",
        "tier": "INTEGER",
        "decided_by": "TEXT",
        "scope": "TEXT",
        "title": "TEXT",
        "rule": "TEXT",
        "rationale": "TEXT",
    },
}

TABLE_DESCRIPTIONS: dict[str, str] = {
    "products": "Canonical catalog of tracked health products across 4 modalities (vaccines, medicines, diagnostics, biologics).",
    "countries": "Tracked countries with national regulatory authority metadata and register forensic semantics.",
    "sources": "Complete registry of primary public sources with archival status and SHA-256 byte digests.",
    "milestones": "Milestone dates (M1-M6) with exact source precision, verbatim evidence, m6_scope, and regulatory_pathway.",
    "caveats": "Formal bound and exclusion caveats (upper_bound, exclude) preventing silent pooling of bounded dates.",
    "lags": "Computed interval lags [lag_low_months, lag_high_months] across all segments with formal bound propagation.",
    "lag_summary": "Clean unbounded median lags and bounded/excluded counts grouped by modality, segment, and role. Medicine rows mix every m6_scope; the medicines headline is the findings row 'm6_scope: national_programme'.",
    "prices_annual": "Annual awarded vaccine prices (UNICEF Gavi) and delivery-year medicine and diagnostic prices (Global Fund PQR).",
    "lag_prices": "Product-country join setting headline lags beside first-delivery/introduction and latest unit prices.",
    "findings": "Reproducible headline summary statistics across modalities, cohorts, areas, products, and countries.",
    "context_country": "Strictly separated World Bank income/population cohorts, Gavi transition phases, and Global Fund volume.",
    "decisions": "Append-only Architecture and Methodological Decision Records (ADRs) ratified in DECISIONS.jsonl.",
}

EPISTEMIC_VIEWS: list[tuple[str, str]] = [
    (
        "v_clean_lags",
        """
        SELECT l.*, p.display_name, p.therapeutic_area, c.name AS country_name
        FROM lags l
        JOIN products p ON p.product_id = l.product_id
        JOIN countries c ON c.iso3 = l.iso3
        WHERE l.status = 'computed' AND (l.bound IS NULL OR l.bound = '')
        """,
    ),
    (
        "v_bounded_or_excluded_lags",
        """
        SELECT l.*, p.display_name, p.therapeutic_area, c.name AS country_name
        FROM lags l
        JOIN products p ON p.product_id = l.product_id
        JOIN countries c ON c.iso3 = l.iso3
        WHERE l.status = 'computed' AND l.bound IS NOT NULL AND l.bound != ''
        """,
    ),
    (
        "v_open_lags",
        """
        SELECT l.*, p.display_name, p.therapeutic_area, c.name AS country_name
        FROM lags l
        JOIN products p ON p.product_id = l.product_id
        JOIN countries c ON c.iso3 = l.iso3
        WHERE l.status = 'open'
        """,
    ),
    (
        "v_milestone_provenance",
        """
        SELECT
            m.product_id, p.display_name, m.modality, m.iso3,
            COALESCE(c.name, '') AS country_name,
            m.milestone_code, m.date, m.date_precision, m.status,
            m.confidence, m.role, m.m6_scope, m.regulatory_pathway,
            m.evidence, m.source_id,
            s.publisher, s.title AS source_title, s.url AS source_url,
            s.retrieved_on, s.archived_copy, s.archive_status, s.sha256 AS source_sha256,
            m.notes
        FROM milestones m
        JOIN products p ON p.product_id = m.product_id
        LEFT JOIN countries c ON c.iso3 = m.iso3
        LEFT JOIN sources s ON s.source_id = m.source_id
        """,
    ),
    (
        "v_price_vs_lag",
        """
        SELECT
            lp.*, p.display_name, p.therapeutic_area,
            ctx.country_name, ctx.world_bank_income_group, ctx.gni_per_capita_usd,
            ctx.population_total, ctx.population_0_14, ctx.gavi_transition_phase
        FROM lag_prices lp
        JOIN products p ON p.product_id = lp.product_id
        JOIN context_country ctx ON ctx.iso3 = lp.iso3
        """,
    ),
    (
        "v_regulatory_pathways",
        """
        SELECT
            m.product_id, p.display_name, m.modality, m.iso3, c.name AS country_name,
            m.date AS m3_date, m.date_precision AS m3_precision,
            m.regulatory_pathway, m.confidence,
            lb.lag_low_months AS pq_to_reg_low_months,
            lb.lag_high_months AS pq_to_reg_high_months,
            lb.bound AS pq_to_reg_bound,
            la.lag_low_months AS approval_to_reg_low_months,
            la.lag_high_months AS approval_to_reg_high_months,
            la.bound AS approval_to_reg_bound
        FROM milestones m
        JOIN products p ON p.product_id = m.product_id
        JOIN countries c ON c.iso3 = m.iso3
        LEFT JOIN lags lb
          ON lb.product_id = m.product_id AND lb.iso3 = m.iso3 AND lb.segment = 'B'
        LEFT JOIN lags la
          ON la.product_id = m.product_id AND la.iso3 = m.iso3 AND la.segment = 'approval_to_registration'
        WHERE m.milestone_code = 'M3' AND m.status = 'found'
        """,
    ),
]


def _cast(val: Any, col_type: str) -> Any:
    if val is None:
        return None
    s = str(val).strip()
    if s == "":
        return None if col_type in ("INTEGER", "REAL") else ""
    if col_type == "INTEGER":
        return int(float(s))
    if col_type == "REAL":
        return float(s)
    return s


def _load_tables() -> dict[str, list[dict[str, Any]]]:
    tables: dict[str, list[dict[str, Any]]] = {}
    for name, spec in TABLE_SPECS.items():
        if name == "decisions":
            raw_rows = [
                json.loads(line)
                for line in (REPO / "DECISIONS.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        else:
            raw_rows = read_csv(UNIFIED / f"{name}.csv")
        typed: list[dict[str, Any]] = []
        for r in raw_rows:
            typed.append({col: _cast(r.get(col, ""), ctype) for col, ctype in spec.items()})
        tables[name] = typed
    return tables


def _build_sqlite(tables: dict[str, list[dict[str, Any]]], db_path: pathlib.Path) -> None:
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.cursor()
        for name, spec in TABLE_SPECS.items():
            cols_sql = ", ".join(f'"{col}" {ctype}' for col, ctype in spec.items())
            cur.execute(f'CREATE TABLE "{name}" ({cols_sql})')
            cols = list(spec.keys())
            placeholders = ", ".join("?" for _ in cols)
            col_names = ", ".join(f'"{c}"' for c in cols)
            cur.executemany(
                f'INSERT INTO "{name}" ({col_names}) VALUES ({placeholders})',
                ([row[c] for c in cols] for row in tables[name]),
            )

        indexes = [
            'CREATE INDEX idx_milestones_key ON milestones (product_id, iso3, milestone_code)',
            'CREATE INDEX idx_milestones_mod_code ON milestones (modality, milestone_code, status)',
            'CREATE INDEX idx_milestones_source ON milestones (source_id)',
            'CREATE INDEX idx_lags_key ON lags (product_id, iso3, segment)',
            'CREATE INDEX idx_lags_mod_seg_bound ON lags (modality, segment, status, bound)',
            'CREATE INDEX idx_caveats_key ON caveats (product_id, iso3, milestone_code)',
            'CREATE INDEX idx_prices_annual_key ON prices_annual (product_id, scope, iso3, year)',
            'CREATE INDEX idx_lag_prices_key ON lag_prices (product_id, iso3)',
            'CREATE INDEX idx_findings_mod_fig ON findings (modality, figure)',
        ]
        for stmt in indexes:
            cur.execute(stmt)

        for vname, vsql in EPISTEMIC_VIEWS:
            cur.execute(f"CREATE VIEW {vname} AS {vsql}")

        conn.commit()
    finally:
        conn.close()


def _build_duckdb_and_parquet(
    sqlite_path: pathlib.Path,
    duckdb_path: pathlib.Path,
    parquet_dir: pathlib.Path,
) -> bool:
    try:
        import duckdb  # type: ignore
    except ImportError:
        return False

    if duckdb_path.exists():
        duckdb_path.unlink()
    parquet_dir.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect(str(duckdb_path))
    try:
        con.execute("INSTALL sqlite; LOAD sqlite;")
        con.execute(f"ATTACH '{sqlite_path.as_posix()}' AS sq (TYPE SQLITE, READ_ONLY);")
        for name in TABLE_SPECS:
            con.execute(f'CREATE TABLE "{name}" AS SELECT * FROM sq."{name}"')
            out_pq = (parquet_dir / f"{name}.parquet").as_posix()
            con.execute(f"COPY \"{name}\" TO '{out_pq}' (FORMAT PARQUET, COMPRESSION ZSTD)")
        con.execute("DETACH sq;")
        for vname, vsql in EPISTEMIC_VIEWS:
            con.execute(f"CREATE VIEW {vname} AS {vsql}")
    finally:
        con.close()
    return True


def _write_csv_and_jsonl(
    tables: dict[str, list[dict[str, Any]]],
    csv_dir: pathlib.Path,
    jsonl_dir: pathlib.Path,
) -> None:
    csv_dir.mkdir(parents=True, exist_ok=True)
    jsonl_dir.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        if name == "decisions":
            write_csv(csv_dir / "decisions.csv", list(TABLE_SPECS["decisions"]), rows)
        else:
            shutil.copy2(UNIFIED / f"{name}.csv", csv_dir / f"{name}.csv")
        with (jsonl_dir / f"{name}.jsonl").open("w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _frictionless_type(col_type: str) -> str:
    return {"INTEGER": "integer", "REAL": "number", "TEXT": "string"}[col_type]


def _croissant_type(col_type: str) -> str:
    return {"INTEGER": "sc:Integer", "REAL": "sc:Float", "TEXT": "sc:Text"}[col_type]


def _write_datapackage(tables: dict[str, list[dict[str, Any]]], built_at: str) -> None:
    resources = []
    for name, spec in TABLE_SPECS.items():
        csv_path = DIST / "csv" / f"{name}.csv"
        resources.append({
            "profile": "tabular-data-resource",
            "name": name,
            "path": f"csv/{name}.csv",
            "format": "csv",
            "mediatype": "text/csv",
            "encoding": "utf-8",
            "bytes": csv_path.stat().st_size,
            "hash": f"sha256:{sha256_file(csv_path)}",
            "description": TABLE_DESCRIPTIONS[name],
            "schema": {
                "fields": [
                    {"name": col, "type": _frictionless_type(ctype)}
                    for col, ctype in spec.items()
                ]
            },
            "rowCount": len(tables[name]),
        })
    pkg = {
        "profile": "tabular-data-package",
        "name": "access-lag-atlas",
        "id": f"https://doi.org/{DOI}",
        "title": "Access Lag Atlas",
        "version": DATASET_VERSION,
        "created": built_at,
        "homepage": CANONICAL_URL,
        "contributors": [{"title": "Access Lag Atlas Contributors", "role": "maintainer", "email": CONTACT_EMAIL}],
        "description": (
            "Open database measuring regulatory, financing, "
            "procurement, and rollout access lags (M1-M6) and price trajectories across "
            f"{len(tables['products'])} essential vaccines, medicines, diagnostics, and biologics in "
            f"{len(tables['countries'])} countries across Africa, Asia, and Latin America."
        ),
        "licenses": [
            {
                "name": DATA_LICENSE,
                "path": "https://creativecommons.org/licenses/by/4.0/",
                "title": "Creative Commons Attribution 4.0 International",
            }
        ],
        "keywords": [
            "global-health",
            "access-lag",
            "vaccines",
            "essential-medicines",
            "diagnostics",
            "biologics",
            "who-prequalification",
            "regulatory-science",
            "health-economics",
            "global-south",
        ],
        "resources": resources,
    }
    (DIST / "datapackage.json").write_text(json.dumps(pkg, indent=2) + "\n", encoding="utf-8")


def _write_croissant(tables: dict[str, list[dict[str, Any]]], built_at: str, has_parquet: bool) -> None:
    distribution = []
    record_sets = []
    for name, spec in TABLE_SPECS.items():
        csv_path = DIST / "csv" / f"{name}.csv"
        file_id = f"{name}-csv"
        distribution.append({
            "@type": "cr:FileObject",
            "@id": file_id,
            "name": f"{name}.csv",
            "description": TABLE_DESCRIPTIONS[name],
            "contentUrl": f"csv/{name}.csv",
            "encodingFormat": "text/csv",
            "sha256": sha256_file(csv_path),
        })
        has_pq_table = has_parquet and (DIST / "parquet" / f"{name}.parquet").exists()
        if has_pq_table:
            pq_path = DIST / "parquet" / f"{name}.parquet"
            distribution.append({
                "@type": "cr:FileObject",
                "@id": f"{name}-parquet",
                "name": f"{name}.parquet",
                "description": f"Parquet columnar export of {name}.",
                "contentUrl": f"parquet/{name}.parquet",
                "encodingFormat": "application/vnd.apache.parquet",
                "sha256": sha256_file(pq_path),
            })
        primary_file_id = f"{name}-parquet" if has_pq_table else file_id
        record_sets.append({
            "@type": "cr:RecordSet",
            "@id": name,
            "name": name,
            "description": TABLE_DESCRIPTIONS[name],
            "field": [
                {
                    "@type": "cr:Field",
                    "@id": f"{name}/{col}",
                    "name": col,
                    "dataType": _croissant_type(ctype),
                    "source": {
                        "fileObject": {"@id": primary_file_id},
                        "extract": {"column": col},
                    },
                }
                for col, ctype in spec.items()
            ],
        })

    croissant = {
        "@context": {
            "@language": "en",
            "@vocab": "https://schema.org/",
            "citeAs": "cr:citeAs",
            "column": "cr:column",
            "conformsTo": "dct:conformsTo",
            "cr": "http://mlcommons.org/croissant/",
            "data": {"@id": "cr:data", "@type": "@json"},
            "dataType": {"@id": "cr:dataType", "@type": "@vocab"},
            "dct": "http://purl.org/dc/terms/",
            "extract": "cr:extract",
            "field": "cr:field",
            "fileObject": "cr:fileObject",
            "recordSet": "cr:recordSet",
            "sc": "https://schema.org/",
            "source": "cr:source",
        },
        "@type": "sc:Dataset",
        "conformsTo": "http://mlcommons.org/croissant/1.0",
        "name": "Access Lag Atlas",
        "description": (
            "Open database, with a quoted source passage for every date found, of regulatory, financing, procurement, "
            f"and country-rollout access lags (M1-M6) and unit price trajectories for {len(tables['products'])} essential "
            f"health products (vaccines, medicines, diagnostics, biologics) across {len(tables['countries'])} countries "
            "in Africa, Asia, and Latin America."
        ),
        "url": CANONICAL_URL,
        "sameAs": REPO_URL,
        "version": DATASET_VERSION,
        "datePublished": RELEASE_DATE,
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "citeAs": f"Access Lag Atlas ({DATASET_VERSION}, {RELEASE_DATE}). https://doi.org/{DOI}",
        "isLiveDataset": True,
        "maintainer": {"@type": "Organization", "name": "Access Lag Atlas Contributors", "email": CONTACT_EMAIL},
        "distribution": distribution,
        "recordSet": record_sets,
    }
    (DIST / "croissant.json").write_text(json.dumps(croissant, indent=2) + "\n", encoding="utf-8")


def _write_bundle(tables: dict[str, list[dict[str, Any]]], built_at: str) -> None:
    bundle = {
        "dataset_version": DATASET_VERSION,
        "engine_version": __version__,
        "built_at_utc": built_at,
        "license": DATA_LICENSE,
        "canonical_url": CANONICAL_URL,
        "repo_url": REPO_URL,
        "release_date": RELEASE_DATE,
        "release_match": release_match(),
        "archived_release": {k: v for k, v in ARCHIVED_RELEASE.items() if k != "milestones_sha256"},
        "doi": DOI,
        "citation_authors": CITATION_AUTHORS,
        # The plain words for every code, so the hosted API words a lag exactly as the pages do.
        "words": {
            "steps": words.STEP_WORDS, "scopes": words.SCOPE_WORDS, "scopes_explained": words.SCOPE_EXPLAINED,
            "iso2": words.ISO2,
            "filter_values": {name: ", ".join(values) for name, values in words.FILTER_VALUES.items()}, "generic_name_words": {w: "" for w in words.GENERIC_NAME_WORDS},
            "tb_threshold_products": {p: "" for p in words.TB_THRESHOLD_PRODUCTS},
            "status": words.STATUS_WORDS, "bounds": words.BOUND_WORDS, "bounds_explained": words.BOUND_EXPLAINED,
            "caveats": words.CAVEAT_WORDS, "precision": words.PRECISION_WORDS, "segments": words.SEGMENT_WORDS,
        },
        "tables": tables,
    }
    (DIST / "atlas_bundle.json").write_text(
        json.dumps(bundle, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def _sync_web_assets(web_dir: pathlib.Path, out_dir: pathlib.Path) -> int:
    if not web_dir.is_dir():
        return 0
    count = 0
    for src in sorted(web_dir.rglob("*")):
        if src.is_file():
            rel = src.relative_to(web_dir)
            dest = out_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            count += 1
    # Serve only registry search terms. Do not index untracked products.
    names = json.loads((REPO / "registry/names.json").read_text(encoding="utf8"))
    aliases = {"countries": names["countries"], "products": {
        pid: item["exact"] + item.get("wider", []) for pid, item in names["products"].items()
    }}
    (out_dir / "js/search.json").write_text(json.dumps(aliases, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return count + 1


def _write_release_manifest(tables: dict[str, list[dict[str, Any]]], built_at: str, has_duckdb: bool) -> dict[str, Any]:
    artifacts: dict[str, dict[str, Any]] = {}
    for path in sorted(DIST.rglob("*")):
        if path.is_file() and path.name != "release_manifest.json":
            rel = path.relative_to(DIST).as_posix()
            artifacts[rel] = {
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
    manifest = {
        "dataset_version": DATASET_VERSION,
        "engine_version": __version__,
        "built_at_utc": built_at,
        "release_match": release_match(),
        "archived_release": {k: v for k, v in ARCHIVED_RELEASE.items() if k != "milestones_sha256"},
        "license": DATA_LICENSE,
        "duckdb_and_parquet_compiled": has_duckdb,
        "table_row_counts": {k: len(v) for k, v in tables.items()},
        "artifact_count": len(artifacts),
        "artifacts": artifacts,
    }
    (DIST / "release_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def run_compile(include_duckdb: bool = True) -> dict[str, Any]:
    DIST.mkdir(parents=True, exist_ok=True)
    built_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    tables = _load_tables()

    sqlite_path = DIST / "atlas.sqlite"
    _build_sqlite(tables, sqlite_path)
    _write_csv_and_jsonl(tables, DIST / "csv", DIST / "jsonl")

    has_duckdb = False
    if include_duckdb:
        has_duckdb = _build_duckdb_and_parquet(sqlite_path, DIST / "atlas.duckdb", DIST / "parquet")

    _write_datapackage(tables, built_at)
    _write_croissant(tables, built_at, has_duckdb)
    _write_bundle(tables, built_at)
    write_discovery_files(sqlite_path, TABLE_SPECS, TABLE_DESCRIPTIONS, out_dir=DIST)
    web_files = _sync_web_assets(REPO / "web", DIST)
    from atlas.pages import write_pages
    write_pages(DIST)
    manifest = _write_release_manifest(tables, built_at, has_duckdb)

    pq_note = "DuckDB + 12 Parquet files" if has_duckdb else "DuckDB/Parquet skipped (install duckdb or run via `uv run --with duckdb`)"
    print(
        f"Compiled Access Lag Atlas dist/ ({DATASET_VERSION}): "
        f"atlas.sqlite ({sqlite_path.stat().st_size:,} B), {pq_note}, "
        f"web app ({web_files} files), datapackage.json, croissant.json, openapi.json, llms.txt, atlas_bundle.json "
        f"({manifest['artifact_count']} total artifacts)."
    )
    return manifest
