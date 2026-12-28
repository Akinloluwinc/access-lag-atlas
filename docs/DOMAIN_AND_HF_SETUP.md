# Custom Domain (`accesslagatlas.org`) & Hugging Face Datasets Launch Guide

Access Lag Atlas `v1.2.1` is live today on Netlify (`https://access-lag-atlas.netlify.app`) with all code, citations, OpenAPI specs, Croissant 1.0 metadata, and MCP manifests already pre-configured for **`https://accesslagatlas.org`** and **Hugging Face Datasets**.

Because domain registration involves billing checkout and Hugging Face publishing requires an authenticated write token, completing both takes **~2 minutes** using the steps below.

---

## Part 1 — Secure & Bind `accesslagatlas.org` (~90 seconds)

Authoritative Public Interest Registry (PIR) RDAP verification (`2026-12-23`) confirmed that **`accesslagatlas.org`** (as well as `lagatlas.org` and `accesslagatlas.com`) is **available** (`HTTP 404` on `rdap.publicinterestregistry.org`).

### Step 1: Register on Cloudflare Registrar (At-Cost Wholesale, ~\$10.11/yr)
1. Open the Cloudflare Dashboard (**Domain Registration → Register Domains**):  
   https://dash.cloudflare.com/
2. Search for **`accesslagatlas.org`** and complete checkout (no markup, free WHOIS privacy, free DNSSEC).

### Step 2: Point Cloudflare DNS to Netlify Production
In Cloudflare (**DNS → Records** for `accesslagatlas.org`), add two **DNS-only (grey cloud / Proxy OFF)** records so Netlify can automatically provision and renew Let's Encrypt TLS certificates:

| Type | Name | Target | Proxy Status | TTL |
| :--- | :--- | :--- | :--- | :--- |
| `CNAME` | `@` (`accesslagatlas.org`) | `access-lag-atlas.netlify.app` | **DNS only (grey cloud)** | Auto |
| `CNAME` | `www` | `access-lag-atlas.netlify.app` | **DNS only (grey cloud)** | Auto |

*(Cloudflare automatically flattens the apex `@` CNAME into RFC-compliant A/AAAA answers at the edge.)*

### Step 3: Attach the Domain in Netlify
1. Open **Netlify → `access-lag-atlas` → Domain management → Add a domain** (Site ID `1387c704-dcbb-4dc2-a553-e0849459cca5`).
2. Enter **`accesslagatlas.org`**, verify ownership, and set it as the **Primary domain** (Netlify automatically adds `www.accesslagatlas.org` → apex redirect and provisions HTTPS within ~60 seconds).
3. Verify live DNS + TLS + `/health` from your terminal:
   ```bash
   python3 scripts/bind_custom_domain.py --domain accesslagatlas.org
   ```

---

## Part 2 — Publish Live to Hugging Face Datasets (~60 seconds)

The dataset card ([`distribution/huggingface/README.md`](../distribution/huggingface/README.md)) defines all **12 ZSTD Parquet configs** (`lags`, `milestones`, `products`, `countries`, `sources`, `caveats`, `lag_summary`, `prices_annual`, `lag_prices`, `findings`, `context_country`, `decisions`) plus MLCommons **Croissant 1.0** (`croissant.json`) and Frictionless `datapackage.json`.

### Step 1: Create a Write Access Token
1. Go to https://huggingface.co/settings/tokens
2. Click **Create new token** → select **Write** (or fine-grained permission to create/write dataset repositories under your personal account) → copy the `hf_...` token.

### Step 2: Validate Locally & Publish in One Command
```bash
# 1. Offline SHA-256, Croissant 1.0, DataPackage & YAML config parity dry-run (no token needed)
python3 scripts/publish_hf.py --dry-run

# 2. Live upload + v1.2.1 tag to your personal Hugging Face account (<your-hf-username>/lag-atlas auto-detected from HF_TOKEN)
HF_TOKEN="hf_your_token_here" \
  uv run --no-project --with huggingface_hub \
  python3 scripts/publish_hf.py
```

### Step 3: Enable Zero-Touch Auto-Sync on Every Future Release
In your GitHub repository (**Settings → Secrets and variables → Actions**):
1. Add Repository Secret **`HF_TOKEN`** = your `hf_...` write token.
2. *(Optional)* Add Repository Variable **`HF_DATASET_REPO`** = `akinloluwa/lag-atlas` (if omitted, `publish_hf.py` automatically publishes under `<authenticated-hf-username>/lag-atlas`).

Every future `git tag v1.x.y && git push --tags` will automatically rebuild Parquet + Croissant 1.0 and sync to Hugging Face Datasets via [`.github/workflows/sync-huggingface.yml`](../.github/workflows/sync-huggingface.yml) and mint a Zenodo DOI via [`.github/workflows/release-v1.yml`](../.github/workflows/release-v1.yml).

Zenodo copies every GitHub release within a minute, as a new version with its own DOI, and a published version stays on record. So make a release only when it is meant for citation, never as a test. The DOI in the citations (`10.5281/zenodo.25713537`) stands for all versions and does not change.
