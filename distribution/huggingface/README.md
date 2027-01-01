---
license: cc-by-4.0
pretty_name: Access Lag Atlas
language:
  - en
size_categories:
  - 1K<n<10K
task_categories:
  - tabular-regression
  - question-answering
tags:
  - global-health
  - vaccines
  - essential-medicines
  - diagnostics
  - biologics
  - access-lag
  - who-prequalification
  - regulatory-science
  - health-economics
  - global-south
  - provenance
  - croissant
configs:
  - config_name: lags
    default: true
    data_files:
      - split: train
        path: parquet/lags.parquet
  - config_name: milestones
    data_files:
      - split: train
        path: parquet/milestones.parquet
  - config_name: products
    data_files:
      - split: train
        path: parquet/products.parquet
  - config_name: countries
    data_files:
      - split: train
        path: parquet/countries.parquet
  - config_name: sources
    data_files:
      - split: train
        path: parquet/sources.parquet
  - config_name: caveats
    data_files:
      - split: train
        path: parquet/caveats.parquet
  - config_name: lag_summary
    data_files:
      - split: train
        path: parquet/lag_summary.parquet
  - config_name: prices_annual
    data_files:
      - split: train
        path: parquet/prices_annual.parquet
  - config_name: lag_prices
    data_files:
      - split: train
        path: parquet/lag_prices.parquet
  - config_name: findings
    data_files:
      - split: train
        path: parquet/findings.parquet
  - config_name: context_country
    data_files:
      - split: train
        path: parquet/context_country.parquet
  - config_name: decisions
    data_files:
      - split: train
        path: parquet/decisions.parquet
---

# Access Lag Atlas (v1.3.1)

An open, AI-native, byte-provenance-verified global health database measuring **regulatory, financing, procurement, and country-rollout access lags (`M1–M6`)** and **nominal unit price trajectories** across **30 essential vaccines, medicines, in vitro diagnostics, and biologics in 42 countries across Africa, Asia, and Latin America** (`1,260` product-country pairs).

- **Website & Explorer:** https://accesslagatlas.org
- **GitHub Repository:** https://github.com/Akinloluwinc/access-lag-atlas
- **DOI (all versions):** https://doi.org/10.5281/zenodo.25713537
- **Data License:** CC-BY-4.0 (Code License: MIT)
- **MLCommons Croissant 1.0:** `croissant.json` | **Frictionless:** `datapackage.json`

**Project contact:** [hello@accesslagatlas.org](mailto:hello@accesslagatlas.org)

## Mandatory Epistemic Usage Rules

1. **Never average or pool bounded/excluded lags into clean medians.** Filter to `status == 'computed' AND (bound IS NULL OR bound == '')` for clean medians, and always report `bound` counts separately (`upper_bound`, `lower_bound`, `unknown_bound`, `excluded`).
2. **Preserve precision intervals:** Quote `[lag_low_months, lag_high_months]` rather than collapsing `year`/`month` dates to a single midpoint.
3. **Respect `m6_scope`:** Rollout dates distinguish `national_programme`, `ministry_pilot`, `policy_adoption`, and `clinic_network_sample` (`DEC-2026-12-22-03`).
4. **Preserve original price currencies:** Vaccine prices (UNICEF Gavi FCA) include nominal `USD` and `EUR` awards (never FX-converted); medicine prices reflect Global Fund PQR `USD` deliveries.
5. **Trace every date to raw bytes:** Join `milestones.source_id` → `sources.source_id` for verbatim `evidence`, `url`, `archived_copy`, and 64-character `sha256`.

## Quick Start

### Python (`datasets`)

```python
from datasets import load_dataset

lags = load_dataset("akinloluwa/lag-atlas", "lags", split="train")
clean_total = lags.filter(lambda r: r["status"] == "computed" and not r["bound"] and r["segment"] == "Total")
print(len(clean_total))
```

### DuckDB (Zero-Download Parquet)

```sql
SELECT modality, COUNT(*) AS clean_n,
       ROUND_EVEN(MEDIAN(lag_low_months), 1) AS med_lo,
       ROUND_EVEN(MEDIAN(lag_high_months), 1) AS med_hi
FROM 'parquet/lags.parquet'
WHERE status = 'computed' AND (bound IS NULL OR bound = '')
  AND segment = 'Total'
  AND (modality != 'vaccine' OR role = 'first_introduction')
  AND (modality NOT IN ('medicine', 'diagnostic', 'biologic') OR m6_scope = 'national_programme')
GROUP BY modality;
```

## Citation

By Olaoluwa Akinloluwa ([ORCID iD 0000-0002-8825-2629](https://orcid.org/0000-0002-8825-2629)) and the Access Lag Atlas Contributors.

```bibtex
@dataset{access_lag_atlas_1_3_0,
  title     = {Access Lag Atlas},
  author    = {Akinloluwa, Olaoluwa and {Access Lag Atlas Contributors}},
  version   = {1.3.1},
  year      = {2026},
  publisher = {Zenodo},
  doi       = {10.5281/zenodo.25713537},
  url       = {https://accesslagatlas.org},
  note      = {Repository: https://github.com/Akinloluwinc/access-lag-atlas; License: CC-BY-4.0}
}
```
