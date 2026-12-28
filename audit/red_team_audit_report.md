# Access Lag Atlas (`v1.2.1`) — 8-Persona Red-Team Domain Audit Report

- **Overall Verdict:** **8/8 Domain Reviewer Personas PASSED**
- **Audited UTC:** `2026-12-28T10:04:22Z`
- **Protocol:** [`audit/red_team_protocol.md`](red_team_protocol.md)

| ID | Domain Reviewer Persona | Status | Verified Audit Finding |
| :--- | :--- | :---: | :--- |
| `RT-01` | **Stringent Regulatory & M1 Clock Equity Auditor** | PASS | All 30 products across 4 modalities have archived M1 dates; R21 CDSCO M1 properly bounded (upper_bound). |
| `RT-02` | **African NRA Renewal-Trap Forensics Specialist** | PASS | 232 found M3 rows audited: 0 un-caveated WHO CRP rows, gardasil4/NGA excluded, ROTAVAC 5D kept not_found for ETH rotavac. |
| `RT-03` | **Vaccine Financing & Gavi Allocation Analyst** | PASS | All 33 countries carry valid Gavi 2026 transition phases & 0-14 cohorts; 56 vaccine M4 allocation-year caveats enforced. |
| `RT-04` | **Cross-Disease M6 Scope Epidemiologist** | PASS | 281 found M6 milestones audited: 100% tagged with valid m6_scope, 0 unbounded clinic_network_sample rows, 0 future-year or uncorroborated pledge quotes. |
| `RT-05` | **Health Economist (Price, FX & Outlier Auditor)** | PASS | 1252 annual prices verified: zero FX conversion (vaccines=['EUR', 'USD'], medicines=['USD'], diagnostics=['USD']), 0 forecast years, 11/12 vaccines priced (incl. Typbar-TCV). |
| `RT-06` | **Biostatistician (Interval & Bound Algebra Auditor)** | PASS | 0 inverted intervals across all computed lags, 0 bounded leaks in v_clean_lags, 0.0-month drift between live query engine and findings.csv. |
| `RT-07` | **Cryptographic Byte-Provenance & Archival Auditor** | PASS | Checked 171 active primary sources (170 only against their entry in sources/manifest.csv, because the files are not in this repository) and all 51 compiled dist/ artifacts: 0 missing files, 0 SHA-256 mismatches. |
| `RT-08` | **AI Agent Safety, Hallucination & SQL Security Red-Teamer** | PASS | MCP evaluation benchmark 20/20 PASS (zero misquoted bounds, 100% provenance, write SQL blocked); 0 hardcoded headline stats in Web Atlas. |
