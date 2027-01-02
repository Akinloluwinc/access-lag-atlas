# PyPI (`lag-atlas`) & Official MCP Registry Publishing Guide

`lag-atlas` is a **zero-dependency, pure-Python-stdlib** package exposing:
- **`AtlasClient`** Python SDK (`from atlas import AtlasClient`)
- **`lag-atlas-mcp`** stdio MCP server (`uvx --from lag-atlas lag-atlas-mcp`)
- **`lag-atlas`** CLI (`lag-atlas cache`, `lag-atlas serve`, `lag-atlas mcp`)

When installed outside a Git repository checkout, `atlas/cache.py` automatically downloads `atlas.sqlite` and discovery files from `https://accesslagatlas.org` into `~/.cache/lag-atlas/v<version>/` and verifies every file's SHA-256 hash against `release_manifest.json` before serving queries.

---

## 1. Publish `lag-atlas` to PyPI (~2 minutes)

### Option A — Automated OIDC Trusted Publishing (Recommended, zero API tokens)
1. Log in to https://pypi.org/manage/account/publishing/ → **Add a new pending publisher**:
   - **PyPI Project Name:** `lag-atlas`
   - **Owner:** `Akinloluwinc`
   - **Repository name:** `access-lag-atlas`
   - **Workflow name:** `publish-pypi.yml`
   - **Environment name:** `pypi`
2. In GitHub (**Settings → Environments**), create an environment named `pypi`.
3. Push any `v*` tag (or run **Actions → Publish Python Package → Run workflow**). `.github/workflows/publish-pypi.yml` builds the wheel, smoke-tests `lag-atlas-mcp` in an isolated `/tmp` venv, and publishes to PyPI automatically.

### Option B — One-Command Local Publish via `uv`
```bash
uv build --out-dir /tmp/lag-atlas-dist
UV_PUBLISH_TOKEN="pypi-..." uv publish /tmp/lag-atlas-dist/*
```

Once published, anyone can connect to Access Lag Atlas locally with zero cloning:
```json
{
  "mcpServers": {
    "access-lag-atlas": {
      "command": "uvx",
      "args": ["lag-atlas", "mcp"]
    }
  }
}
```
(Or `uvx --from lag-atlas lag-atlas-mcp`.)
Or directly over Streamable HTTP (already live today, zero install):
```json
{
  "mcpServers": {
    "access-lag-atlas": {
      "type": "http",
      "url": "https://accesslagatlas.org/mcp"
    }
  }
}
```

---

## 2. Submit to Official MCP Registry, Smithery & Glama (~2 minutes)

The registry manifest is pre-validated at [`distribution/mcp-registry/server.json`](../distribution/mcp-registry/server.json) (`io.github.Akinloluwinc/access-lag-atlas`, schema `2025-12-11`, Streamable HTTP `https://accesslagatlas.org/mcp` + PyPI `lag-atlas`).

> **PyPI Ownership Verification:** When publishing a `packages` entry with `"registryType": "pypi"`, the Official MCP Registry inspects the live PyPI README for `<!-- mcp-name: io.github.Akinloluwinc/access-lag-atlas -->`. This marker is embedded at line 1 of `README.md` so PyPI releases automatically pass ownership validation. (Remote-only publishing without `packages` bypasses PyPI README validation.)

### Official MCP Registry (`registry.modelcontextprotocol.io`)

**At every release** (the registry's latest entry was still `1.3.0` on 2 January 2027, one release behind):

- In the commit that is tagged, set `ARCHIVED_RELEASE` in [`atlas/__init__.py`](../atlas/__init__.py) to the new version, date, product and country counts and the SHA-256 of `data/unified/milestones.csv`. The website, the API and `llms.txt` compare the build with it: a build whose milestones differ calls itself a preview and says it is not archived.
- Publish `distribution/mcp-registry/server.json` again with the new version, after PyPI shows it. A test keeps its tool list equal to the server's.
1. Download the official `mcp-publisher` macOS binary (no Homebrew needed):
   ```bash
   curl -fsSL "https://github.com/modelcontextprotocol/registry/releases/latest/download/mcp-publisher_$(uname -s | tr '[:upper:]' '[:lower:]')_$(uname -m | sed 's/x86_64/amd64/;s/aarch64/arm64/').tar.gz" | tar xz mcp-publisher
   chmod +x mcp-publisher
   ```
2. Authenticate and publish via GitHub OAuth (10 seconds, zero DNS setup):
   ```bash
   ./mcp-publisher login github
   ./mcp-publisher validate distribution/mcp-registry/server.json
   ./mcp-publisher publish distribution/mcp-registry/server.json
   ```
   *(Optional custom domain namespace `org.accesslagatlas/access-lag-atlas`: verify DNS via `./mcp-publisher login dns --domain accesslagatlas.org` and update `name` in both `server.json` and the README `mcp-name:` marker.)*
3. Verify your listing on the live registry API:
   ```bash
   curl -s "https://registry.modelcontextprotocol.io/v0.1/servers?search=access-lag-atlas"
   ```

### Smithery & Glama
- **Smithery:** https://smithery.ai/new → submit `https://accesslagatlas.org/mcp` (Remote Streamable HTTP) or `https://github.com/Akinloluwinc/access-lag-atlas`.
- **Glama:** https://glama.ai/mcp/servers → submit `https://github.com/Akinloluwinc/access-lag-atlas` (auto-reads `distribution/mcp-registry/server.json` and `pyproject.toml`).
