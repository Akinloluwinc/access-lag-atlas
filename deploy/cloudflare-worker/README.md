# Access Lag Atlas — Cloudflare Edge API & MCP Worker

Zero-ops global edge deployment serving:

- **Read-Only Epistemic REST API** (`/v1/methodology`, `/v1/lags`, `/v1/products`, `/v1/countries`, `/v1/prices`, `/v1/findings`, `/v1/provenance/{product_id}/{milestone_code}`, `/v1/citation`)
- **Streamable HTTP MCP Server** (`POST /mcp`)
- **AI Discovery & OpenAPI** (`/llms.txt`, `/llms-full.txt`, `/openapi.json`)
- **Direct Columnar / Relational Static Downloads** (`/parquet/*.parquet`, `/atlas.duckdb`, `/atlas.sqlite`, `/datapackage.json`, `/croissant.json`, `/release_manifest.json`)

## Prerequisites

1. Compile the latest distribution artifacts from the repository root:
   ```bash
   python3 -m atlas build && uv run --with duckdb python3 -m atlas compile
   ```
2. Install Wrangler dependencies in this folder:
   ```bash
   cd deploy/cloudflare-worker
   npm install
   npm run cf-typegen
   ```

## Local Edge Preview & Deploy

```bash
# Preview locally on Cloudflare's Workerd runtime
npm run dev

# Deploy globally (serves directly from dist/ via Cloudflare Assets binding)
npm run deploy
```

## Example Zero-Download DuckDB Query (Once Deployed)

```sql
SELECT modality, COUNT(*) AS clean_n,
       ROUND_EVEN(MEDIAN(lag_low_months), 1) AS med_lo,
       ROUND_EVEN(MEDIAN(lag_high_months), 1) AS med_hi
FROM 'https://accesslagatlas.org/parquet/lags.parquet'
WHERE status = 'computed' AND (bound IS NULL OR bound = '') AND segment = 'Total'
  AND (modality != 'vaccine' OR role = 'first_introduction')
  AND (modality NOT IN ('medicine', 'diagnostic', 'biologic') OR m6_scope = 'national_programme')
GROUP BY modality;
```
