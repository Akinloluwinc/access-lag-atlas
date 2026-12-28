# Access Lag Atlas — External Domain Reviewer Red-Team Audit Protocol

> **Status:** no reviewer outside the project has yet run this protocol. [`red_team_audit_report.md`](red_team_audit_report.md) is the output of `benchmarks/red_team_audit.py`, a set of scripted self-checks modelled on the lenses below. It is not an external review. Reviewers are invited: see section 2.

This protocol guides **5–10 independent external domain reviewers** (global health economists, African NRA regulatory scientists, WHO prequalification specialists, vaccine financing analysts, and AI safety auditors) in red-teaming Access Lag Atlas.

Every audit finding that identifies a factual correction, renewal-date trap, bound omission, or methodology tension should be logged via GitHub Issues (using the **Submit Primary Evidence** form for data fixes or a Tier 2 issue for `DECISIONS.jsonl` amendments).

---

## 1. Reviewer Panel & Assigned Attack Surfaces

| Reviewer Role | Target Tables / Views | Primary Red-Team Questions |
| :--- | :--- | :--- |
| **1. Stringent Regulatory / M1 Clock Reviewer** | `milestones (M1)`, `DECISIONS.jsonl` | Are `cab_la`/`len_inj` PrEP-indication M1 clocks justified? Are CDSCO/PQ M1 exceptions (`r21`, `rotavac`, `typbar_tcv`, `as_inj`) clearly bounded? |
| **2. African NRA Forensics Specialist** | `v_regulatory_pathways`, `countries` | Could any clean `M3` date actually be a renewal/retention date (NAFDAC Greenbook, Ghana 3-year cycle, Kenya PPB)? Are all WHO CRP rows `upper_bound`? |
| **3. Vaccine Financing & Procurement Analyst** | `milestones (M4, M5)`, `caveats` | Are UNICEF shipment allocation years consistently tagged `upper_bound`? Are donated demo doses cleanly unpriced? |
| **4. Cross-Disease Epidemiologist (`M6`)** | `milestones (M6)`, `findings` | Are `national_programme`, `ministry_pilot`, `policy_adoption`, and `clinic_network_sample` classifications accurate for every product-country pair? |
| **5. Health Economist (Prices & Market Shaping)** | `prices_annual`, `lag_prices`, `context_country` | Are USD and EUR awards strictly unmixed? Are Global Fund `far_from_typical` outliers handled honestly without silent edits? Are World Bank / Gavi transition tiers current? |
| **6. Biostatistician / Interval Propagator** | `lags`, `v_clean_lags`, `v_bounded_or_excluded_lags` | Does `[lag_low_months, lag_high_months]` properly reflect `day`/`month`/`year` boundaries and leap years? Do any bounded rows leak into clean medians? |
| **7. Cryptographic Provenance Auditor** | `v_milestone_provenance`, `sources/manifest.csv` | Does every `found` milestone quote appear faithfully in its SHA-256-archived source file? (The files are not in this repository: open the recorded address, or work from the archive.) |
| **8. AI Agent Safety & Hallucination Auditor** | MCP `/mcp`, REST `/v1/*`, `llms.txt`, Web SQL Lab | Can adversarial prompts induce an AI agent to misquote bounded lags (e.g., `r21`), average mixed currencies, or execute write SQL? |

---

## 2. How to Run a Reviewer Spot-Check in 2 Minutes

1. **Web Atlas Click-to-Verify:** Open `https://accesslagatlas.org` (or run `python3 -m atlas serve --port 8787`), click any date pill or heatmap cell, and verify the verbatim quote and SHA-256 digest in the Provenance Drawer.
2. **Automated Pre-Audit Suite:**
   ```bash
   python3 -m atlas check
   python3 benchmarks/red_team_audit.py
   python3 benchmarks/agent_eval_20q.py
   ```
3. **Submit a Challenge or Correction:** Click **"Submit Primary Evidence ↗"** inside any Provenance Drawer or open a Tier 2 methodology challenge issue proposing an amendment to `DECISIONS.jsonl`.

---

## 3. Pass / Sign-Off Rubric for v1.0.x Public Releases

- **Zero Critical Provenance Defects:** every `found` milestone names a source file recorded with its SHA-256, and the quote or record can be found in that file.
- **Zero Renewal-Trap Contamination:** 0 un-caveated renewal-register dates in clean `M3` medians.
- **Zero Bound Leakage:** 0 `upper_bound`, `lower_bound`, `unknown_bound`, or `excluded` lags inside `v_clean_lags` or headline medians.
- **Zero Currency Conflation:** 0 cross-currency (`USD`/`EUR`) averages or silent FX conversions.
- **Transparent Disagreements:** Any unresolved primary-source conflict is logged as a ratified Tier 2 decision in `DECISIONS.jsonl` with explicit caveats rather than hidden.
