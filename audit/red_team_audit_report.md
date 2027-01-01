# Access Lag Atlas (`v1.3.1`) — Automated Consistency Audit Report

- **Result:** **8/8 automated checks passed**
- **What this is:** scripted assertions the project runs on its own data, one per reviewer lens in the protocol. No reviewer outside the project has audited the Atlas yet.
- **Audited UTC:** `2027-01-01T09:23:18Z`
- **Protocol for outside reviewers (not yet run by any):** [`audit/red_team_protocol.md`](red_team_protocol.md)

| ID | Reviewer lens the check stands in for | Status | What the script checked |
| :--- | :--- | :---: | :--- |
| `RT-01` | **Stringent Regulatory & M1 Clock Equity Auditor** | PASS | All 30 products across 4 modalities have archived M1 dates; R21 CDSCO M1 properly bounded (upper_bound). |
| `RT-02` | **African NRA Renewal-Trap Forensics Specialist** | PASS | 260 found M3 rows audited: 0 un-caveated WHO CRP rows, gardasil4/NGA excluded, ROTAVAC 5D kept not_found for ETH rotavac. |
| `RT-03` | **Vaccine Financing & Gavi Allocation Analyst** | PASS | All 42 countries carry valid Gavi 2026 transition phases & 0-14 cohorts; 68 vaccine M4 allocation-year caveats enforced. |
| `RT-04` | **Cross-Disease M6 Scope Epidemiologist** | PASS | 390 found M6 milestones audited: 100% tagged with valid m6_scope, 0 unbounded clinic_network_sample rows, 0 future-year or uncorroborated pledge quotes. |
| `RT-05` | **Health Economist (Price, FX & Outlier Auditor)** | PASS | 1597 annual prices verified: zero FX conversion (vaccines=['EUR', 'USD'], medicines=['USD'], diagnostics=['USD']), 0 forecast years, 11/12 vaccines priced (incl. Typbar-TCV). |
| `RT-06` | **Biostatistician (Interval & Bound Algebra Auditor)** | PASS | 0 inverted intervals across all computed lags, 0 bounded leaks in v_clean_lags, 0.0-month drift between live query engine and findings.csv. |
| `RT-07` | **Cryptographic Byte-Provenance & Archival Auditor** | PASS | Checked 245 active primary sources (213 only against their entry in sources/manifest.csv, because the files are not in this repository) and all 134 compiled dist/ artifacts: 0 missing files, 0 SHA-256 mismatches. |
| `RT-08` | **AI Agent Safety, Hallucination & SQL Security Red-Teamer** | PASS | Scripted MCP query check 20/20 PASS (bounded lags kept out of clean medians, every sampled date traced to a recorded source file, write SQL blocked); 0 hardcoded headline stats in Web Atlas. |
