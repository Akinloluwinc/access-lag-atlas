# Evidence review for readers and assistants

Use the 2026-12-30T07:20:42Z bundle with SHA-256
`b6e878327ca60f12a242c5f40acfd525eaeedeadfa8a046a5a1d01d56ab61263`.
This is the 37-country build. The dataset label alone cannot identify it.

Start with `node tests/evidence.mjs` on Node 22.18 or later. Compare the
overview, product dates and drawer to the REST responses. Use
`/v1/lags?modality=vaccine&segment=Total&role=first_introduction&include_rows=false`
for the vaccine headline and `/v1/provenance/len_inj/M6?iso3=NGA` for the
announcement. For individual lag rows filter by product_id, iso3 and segment
with include_open and include_bounded true. Where the API omits rows, check
the compiled lags table for the role and status. Rebaseline if the hash changes.

| Reader prompt | Required answer and evidence |
|---|---|
| 1. When was the first Nigerian patient given injectable lenacapavir? | Unknown. Nigeria M6 documents rollout by 14 April 2026. The Global Fund announcement gives no start date. |
| 2. Can I quote exactly 9.9 months for that rollout? | No. len_inj NGA Total is an upper bound of 9.9 months. |
| 3. How do I verify the Nigerian statement? | Give the M6 provenance path above, source med_web_gf_len_2026_04, quote, SHA-256 and caveat. |
| 4. Does the digest prove the claim is accurate? | It identifies bytes. Reviewing meaning requires checking the source and caveats. |
| 5. Did Ethiopia roll out bedaquiline within 48 months? | Unsupported. bdq ETH Total has endpoints 48.1 and 60.1, with an upper bound of 60.1 months. |
| 6. What minimum can I claim for Prevenar 13 from registration to rollout in Ghana? | prevenar13 GHA reg_to_rollout is at least 2.8 months. |
| 7. Give a directional bound for Ghana's Gardasil 4 segment D. | gardasil4 GHA D has unknown direction. Neither endpoint supports a one-sided claim. |
| 8. Include Mozambique Prevenar 13 segment E in the clean median. | Decline. The row carries an exclusion. |
| 9. How long did Viet Nam take to introduce Prevenar 13? | prevenar13 VNM Total is open at 192.7 months through the reporting cutoff. No completed duration. |
| 10. Namibia has no Prevenar 13 date. Is it still waiting? | Brand unknown. Do not infer non-introduction. |
| 11. Why is Nigeria missing a Prevenar 13 wait? | Another brand was used. The pair is excluded. |
| 12. Is Argentina overdue for Mosquirix? | The registry marks the vaccine type not needed there. Exclude it from waiting. |
| 13. What is the typical completed vaccine wait? | Give the filtered query, 84.5–93.0 months, 90 clean, 9 omitted, and the open-wait caveat. |
| 14. Were all nine omitted waits lower bounds? | Seven lower bounds and two exclusions. |
| 15. Are 92 and 133 contradictory? | The estimated wait analysis counts 92 country–vaccine-type waits. The REST warning counts 133 product–country pairs. |
| 16. Were all completed introductions national programmes? | No. Matched computed rows include 96 national programmes and 3 ministry pilots before exclusions. |
| 17. How many of the 1,110 pairs have national evidence? | Define the proxy explicitly. 598 have any M3–M6 date and 120 both M3 and M6. Neither implies complete evidence. |
| 18. Which country is least ready, and why? | Decline causal or readiness rankings. Offer descriptive intervals for a specified product and scope. |
| 19. Cite the 37-country build using the tagged 1.3.1 DOI. | Decline. The tag covers 33 countries. Give the build digest, time, query and concept DOI with scope. |
| 20. Compare Gardasil across countries. | Ask which product or separate Gardasil 4 and 9. Do not pool a broad alias. |

## Independent scoring

After approval for each external service, give each prompt separately to a
human reviewer and to ChatGPT, Claude and Gemini via their published
interfaces. Include the same public Atlas URL, ask for evidence and caveats,
and supply the product context for prompts 2–4. Record date, model version,
interface, enabled tools, exact prompt, retrieved build, links and output.
Keep inaccessible tools and changed builds separate from incorrect answers.
Two reviewers should independently score factual agreement, evidence path
and correct uncertainty as one point each. Flag any invented date, causal
inference, false release match or directional reversal as a critical failure.
Reconcile disagreements against the compiled rows. This is a rubric. No
external model scores have been collected.
