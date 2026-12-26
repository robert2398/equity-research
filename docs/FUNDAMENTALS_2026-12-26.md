# Fundamentals for scanned stocks (26 Dec 2026)

The stock chart has two tabs: **Technicals** (as before) and **Fundamentals**. The second shows two short check lists,
results by quarter, who owns the company, and the yearly figures folded away. Code: `bear_reversal/fundamentals.py`,
`frontend/src/components/Fundamentals.jsx`. Test: `bear_reversal/fund_lab.py`, which writes `reports/FUND_LAB.md`.

## Which numbers, and why

27 financial traits were tested on 3,901 breakouts to a one-year high (2015-2024) and on 700 past scan signals. Each stock
was compared with others of the same year, using only annual reports public that day.

| Room to grow (raises the odds of a 3x) | Gap to 3x, breakouts | Gap, scan signals |
|---|---:|---:|
| Price / sales 1 or less | +11 points | +6 |
| Price / earnings 15 or less | +7 | +4 (could be luck) |
| Price / book 1.5 or less | +10 | +8 (could be luck) |
| Market cap under ₹1,000 cr | +8 | 0 |
| Big funds under 2% | +6 | +4 (could be luck) |
| Promoters raised their stake | +6 | 0 |

| Safety (cuts the odds of a 30% fall within a year) | Gap in falls, breakouts | Gap, scan signals |
|---|---:|---:|
| Making a profit | -14 points | +4 (could be luck) |
| Cash from the business positive | -8 | -9 |
| Debt over 1.5 times net worth | +6 | +5 (could be luck) |
| ROCE under 8% | +12 | 0 |

| Past breakouts | Tripled within two years | Fell 30% within a year |
|---|---:|---:|
| Room to grow 0 / 1 / 2 / 3 or more | 10% / 14% / 19% / 28% | 25% / 29% / 30% / 26% |
| Safety 0-1 / 2 / 3 / 4 | 12% / 15% / 18% / 13% | 37% / 31% / 30% / 21% |

**On the scans' own signals the edge is not proven.** Compared within the same year and the same scan, 2 or more room
checks added 4 points to the odds of a 3x, and that could be luck (p 0.14); for breakouts it was 10. The leader score
already rewards a low price to sales. The safety list pointed in opposite directions: Next Bull signals with 3 or more
tripled more often (+16 points), SME signals less often (-9). So the lists help to choose between signals. They do not
overrule a scan.

**One clash, settled in favour of the old rule.** Next Bull vetoes stocks where big funds hold under 2% (grade X), because
those trades did worse than its others in both halves of its own test (median -42% against -28% in 2016-19, 0% against
+14% in 2020-24). For breakouts in general the same trait is a plus. The tab shows
"Next Bull says skip this stock" above both lists for every grade X name.

**Shown but not counted, because they did not raise the odds:** sales and profit growth, a high margin (-5 points), ROCE
over 15% (-4). Debt cutoffs are 1 times net worth and ROCE 10% on the page, round numbers between the tested ones.

**The latest quarter** was tested once, on 887 breakouts from September 2024 to 2026 (Screener shows 13 quarters, so there is
no older record). Fast growth did not raise the odds. Stocks with falling sales fell 30% more often: 26% against 15%. This
was a weak market with few winners, so it says little about a bull run.

Limits: Screener shows restated figures, companies that delisted long ago have no page, and the cutoffs were chosen after
looking at these tables. The scans' buy rules are unchanged; the two lists are information only.

## The daily fetch

`python bear_reversal/run_daily.py` (and so `python daily.py`) now does this by itself:

1. Next Bull, SME and IPO names are fetched before each list is finished, because their scores read these figures.
2. Bear reversal names, live ledger signals and the stocks you hold, wait for or research come last.
3. A page is fetched only when the company is new, or a newer quarter should be out and the last try was 14 days ago.
   Most SMEs report twice a year and are asked for twice a year.

One page every three seconds or so. The first run after a results season takes 10-15 minutes, an ordinary day a minute or
less. On 26 Dec 2026 the first run read 184 pages in about 14 minutes, and all 261 scanned stocks had figures
afterwards. A company split off or listed lately, with quarters but no full year, shows its quarters. A failed download keeps the old figures; before this change it would have wiped them. Three failures in a row, or a
request from Screener to slow down, stop the step, and the rest is fetched the next day.

    python bear_reversal/run_daily.py --no-fundamentals   # skip Screener today
    python bear_reversal/screener_fund.py SYMBOL          # fetch one stock that is on no list
