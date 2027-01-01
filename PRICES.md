# Price layer

Prices set beside the lags, from public files only. Built 19 December 2026. Nothing here changes a milestone or a lag: the price scripts read `milestones.csv` and `lags.csv` and write new files.

## Medicines: what the Global Fund paid

    python3 scripts/build_med_prices.py     # after build_medicines.py and compute_med_lags.py

Source: the Global Fund Price & Quality Reporting file already saved for M4 and M5 (`sources/medicines/<date>/gf_pqr_transactions.csv.gz`). For every transaction it gives the number of packs, the price of one pack in US dollars and the number of tablets, vials or sachets in a pack.

- **Unit price** = price of one pack / units in the pack, so bottles of 30, 90 and 180 tablets can be compared.
- Prices are the dollars of the day, not adjusted for inflation. For most transactions freight is reported separately and is not in the price; where the file says it is embedded, the `freight` column says so.
- **Nothing is corrected.** A transaction priced more than four times above, or below a quarter of, the worldwide median for the same product, strength and form in the same delivery year is flagged `far_from_typical`, kept in `transactions.csv`, and left out of every median and mean. 67 of 5,449 transactions are flagged (13 of the 1,553 in the slice's countries). Most are slips, such as the price of one vial typed as the price of a pack of five.
- Transactions delivered before the medicine's first approval are left out, as they are for M5.

| File | What it holds |
| --- | --- |
| `data/medicines/prices/transactions.csv` | Every transaction for the tracked medicines in the tracked countries, with unit price, maker, supplier and flag |
| `data/medicines/prices/reference_by_year.csv` | Worldwide (every country in the Global Fund file): the typical price per product, strength and form, and delivery year |
| `data/medicines/prices/by_year.csv` | The same per country of the slice, beside the worldwide median of that year |
| `data/medicines/analysis/lag_prices.csv` | One row per product and country: the headline lags, the price at the first Global Fund delivery, the worldwide median that year, the worldwide median in the first year anyone received the product, the latest price, and the cost per person |
| `data/medicines/analysis/price_summary.csv` | One row per product: how the worldwide price moved and what the slice's countries paid at first delivery |
| `data/medicines/reference/price_units.csv` | The doses behind the cost per person |

**Cost per person** is given where adults take a fixed dose: a year of dolutegravir or of the combination tablet (365 tablets), a six-month course of bedaquiline (188 tablets), a 24-week course of delamanid (672 tablets) and a 26-week course of pretomanid (182 tablets). It is left empty for children's dolutegravir, injectable artesunate and pyronaridine-artesunate, whose dose depends on body weight.

### What it shows

79 of the 130 pairs have a price (the 79 whose first delivery comes from the Global Fund file; the two long-acting injectables are not in it).

Kenya, Ethiopia and Senegal joined the slice on 19 December 2026, after the findings below were written. Their 15 priced pairs are in every table, but the findings still describe the first ten countries and their 64 priced pairs.

- **Countries paid the going rate.** In 57 of 64 pairs the price at first delivery was within 10% of the worldwide median for that year. Pooled buying means a late country is not charged more; what it loses is time.
- **Waiting meant a lower price.** Bedaquiline cost 900 dollars a course in the four countries first supplied in 2015 to 2018 (Nigeria, Tanzania, Burkina Faso, Zimbabwe), 400 dollars in Mozambique (2019) and Uganda (2020), and 340 dollars in DR Congo (2023). It is now 84 to 122 dollars. DR Congo's first delamanid, in 2026, cost 800 dollars a course against 1,700 for the six countries supplied in 2017 to 2019.
- **Dolutegravir was already cheap when it arrived.** The first Global Fund buyers anywhere, in 2016, paid 5.43 dollars a tablet for the originator's product. By the time the ten countries had their first Global Fund deliveries (2018 to 2020) the generic cost 9 to 12 cents, or 34 to 45 dollars a person a year. It is now about 11 to 17 dollars in most of them.
- **Prices kept falling after arrival.** Of the 56 pairs with deliveries in a later year, the price fell in 50, was unchanged in 6 and rose in none; the median change is a fall of about a third. The combination tablet went from 62 to 75 dollars a person a year at first delivery to 29 to 43 dollars.
- **Injectable artesunate barely moved**: about 1.35 to 1.56 dollars for a 60 mg vial from 2011 to 2026.

### Limits

- Global Fund-financed orders only. Where another funder supplied a country first (most TB medicines and the combination tablet, see `data/medicines/README.md`), the true first price is not in this file. The "first delivery" priced here is the first Global Fund delivery.
- The price is the price of the goods to the Global Fund's buyer, not what a patient or a government pays.
- A country's latest price can rest on one transaction; `by_year.csv` gives the counts.

## Vaccines: UNICEF's published price per dose

    python3 scripts/fetch_unicef_prices.py      # price files into sources/unicef_prices/<date>/
    python3 scripts/build_vaccine_prices.py     # after compute_lags.py

Source: UNICEF Supply Division's vaccine price files (https://www.unicef.org/supply/vaccines-pricing-data): the price per dose awarded by each supplier for each calendar year, by market segment. These are FCA prices (freight not included), in US dollars or euros as published. Nothing is converted.

**This is one price per vaccine and year for all Gavi-supported countries, not a price per country.** All six pilot countries buy through UNICEF at the Gavi price, so the same figure stands beside each of them. It cannot show a country paying more or less than another.

| File | What it holds |
| --- | --- |
| `data/extracted/unicef_vaccine_prices.csv` | Every price in the five current files and the 2017 rotavirus edition, as written |
| `data/analysis/vaccine_price_by_year.csv` | The pilot vaccines at the Gavi price, by year (ten of the twelve) |
| `data/analysis/pilot_lag_prices.csv` | One row per vaccine and country: the headline lag, and the price in the year of the first doses, in the year of the introduction, and in the latest published year |
| `data/reference/unicef_price_products.csv` | Which rows of the price files are which pilot vaccine, and why |
| `data/reference/vaccine_price_extra.csv` | Prices entered by hand from another UNICEF document, each with the sentence it rests on (checked against the saved copy on every run) |

### What it shows

- Pneumococcal vaccine: 7.00 dollars a dose in 2010 to 2012 (the price with the Advance Market Commitment top-up), a tail price of 3.30 to 3.50 from 2013, 2.75 to 3.30 today.
- Gardasil: 4.50 dollars a dose in every year from 2013 to 2026. Countries that introduced it late paid what the first ones paid.
- MenAfriVac has risen: 0.43 dollars in 2010, 0.73 to 0.96 in 2025.
- Rotarix: 1.88 euros from 2012 to 2021, 1.70 to 2.05 since. RotaTeq: 5.00 dollars in 2012, 3.20 in 2017, its last year in the files.
- Malaria: Mosquirix 9.30 euros (a ceiling price), R21 3.90 dollars, falling to 2.99 once volumes are reached in 2026.

26 of the 72 pairs have a price for the year of introduction and 16 for the year of the first doses.

### Limits and gaps

- The current files drop old years. The rotavirus file starts in 2017 and no longer lists RotaTeq, so 2012 to 2017 come from the edition of 10 May 2017 (Portuguese web archive). The HPV file starts in 2020, so 2013 to 2019 come from UNICEF's HPV market note of October 2020. Nothing was found for Gardasil before 2013 or Mosquirix before 2023.
- Of the four vaccines added to the pilot on 19 December, Pneumosil and Rotavac are priced. Gardasil 9 has a Gavi price only from 2027, a forecast year, so none is used. Typbar-TCV is in UNICEF's typhoid price file, which is not fetched yet.
- Where the dataset records that the first doses were donated (Gardasil in Rwanda and Uganda, Mosquirix in Ghana), no price is set beside them.
- A cell that shows a range, or two figures, is kept as written with its lowest and highest figure.
- Forecast years in a file (after its update date) are kept in the extracted table, marked, and not used.
- Only the main table on each file's first page is read. One row of the rotavirus file sits on page 2; it is not a pilot vaccine.

## Calls made while building (not yet put to the owner)

1. The outlier rule for medicines (four times above or below the year's worldwide median, flag and leave out, never correct).
2. Cost per person uses the standard adult dose and course lengths in `price_units.csv`.
3. Medicine prices are grouped by delivery year, to line up with M5, although a price is agreed at the order.
4. For vaccines, an older edition of a UNICEF file fills only the years the current file no longer shows.
