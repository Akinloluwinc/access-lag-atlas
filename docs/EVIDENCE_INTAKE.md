# What happens to evidence you send in

You can send a date for one product, one country and one milestone through the [form](https://github.com/Akinloluwinc/access-lag-atlas/issues/new?template=submit_primary_evidence.yml), with the source that proves it.

1. The form opens an issue in this repository. Everything in it is public.
2. A maintainer starts the check. It saves the source in a separate archive, which is private because the files belong to their publishers, and compares your passage with it.
3. The maintainer answers in the issue. If something is wrong, the answer says what. Correct the issue, and it is checked again.
4. A person reads the passage in the source and decides. An accepted date enters the data with its source and your passage, and appears on the website at the next update.

## What the check does

| It refuses | It leaves to a person |
| :--- | :--- |
| A date that is not in the calendar, lies in the future or is already in the Atlas | A date that differs from the one in the Atlas |
| A source it cannot open, or an address that is not public | Every PDF. It says on which page it found the passage, or that it did not find it |
| A passage that is not in the source | A passage that is only in the code of the page, or that a data file does not hold as text |
| A passage about another product | A passage that does not name the product, the country or the date |
| A renewal sent as a first registration, a plan sent as a rollout, a pilot sent as a national programme | A vaccine switch, addition or pilot. A pilot or policy for a diagnostic or a biologic |

It takes the names of products and countries from [`registry/names.json`](../registry/names.json).

No check can tell whether a passage proves the milestone. That is why a person reads every one.

## Where an accepted date is written

| What | File |
| :--- | :--- |
| Vaccine rollout (M6) | `data/reference/m6_events.csv`. The build works out from it which vaccine each country uses |
| Other vaccine dates | `data/overrides/vaccines_milestones.csv` |
| Medicines, diagnostics, biologics | `reference/extra_milestones.csv` and `extra_sources.csv` in the folder of that group |
| Rollout type and registration pathway | `data/reference/submitted_scopes.csv` |
| Caveats | `data/reference/milestone_caveats.csv`, or `reference/extra_caveats.csv` in the folder of that group |
| The source file | `sources/web/<date>/`, listed in `sources/manifest.csv`. The file itself never leaves the archive |

`python3 -m atlas build` makes every other table from these.
