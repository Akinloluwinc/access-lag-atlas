# Archived source files

The dates and prices in the Atlas were read from source files that were saved unmodified and hashed. Those files belong to their publishers (WHO, UNICEF, Gavi, the Global Fund, the World Bank, national regulators and others), so they are kept in a separate archive and are not in this repository.

[`manifest.csv`](manifest.csv) lists every file in the archive:

| Column | Meaning |
| --- | --- |
| `path` | Where the file sits in the archive. `archived_copy` in `data/unified/sources.csv` points to the same path, or to its folder. |
| `url` | The address it was downloaded from |
| `retrieved_at_utc` | When it was downloaded |
| `http_status` | The server's answer, or `manual upload` for a file saved by hand |
| `bytes`, `content_type` | The size and type of the file |
| `sha256` | The SHA-256 of the saved file |

## Checking a file yourself

Download the file from its `url`, run `sha256sum` on it and compare the result with the `sha256` column. Many of these pages and lists change often, so a different SHA-256 usually means that the publisher has updated the file since `retrieved_at_utc`. Files whose `path` ends in `.gz` were compressed before they were saved, so a fresh download will not match their SHA-256.

## What needs the files

- `python3 -m atlas build`, `compile`, `check`, `serve`, `mcp` and the tests all run without them. `atlas check` says how many files and quotes it could not open.
- `python3 -m atlas watch`, and the scripts in `scripts/` that read raw files, need them at the paths listed in `manifest.csv`.

Files saved in this folder are ignored by git, so they stay on your computer.
