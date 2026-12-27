# Do Must Buy, SME and IPO work on data they never saw?

## Fixed before the first result (27 Dec 2026)

**Rules tested, unchanged, through the live functions:** SME BUY (`sme_watch.buy_features`), SME IPO rules A, H and R and main-board
IPO rule B (`ipo_lab.breakouts`, `ipo_watch.lane`), the Next Bull signal, and both halves of Must Buy (`must_buy.label`).

**Unseen data**

| Sample | Why it is unseen |
|---|---|
| NSE SME board, 2012-19 | The SME and SME IPO rules were chosen on prices from January 2020 on |
| BSE SME platform, 2012-24 | Other companies. None was ever in a scan |
| BSE-only main board, 2014-24 | Other companies, for Next Bull and its half of Must Buy, with their accounts |
| NSE main-board IPOs before 2016 | Rule B was chosen on listings from 2016 on |

A stock counts as BSE-only by what was known on the day: it had no NSE price then. Signals from 2025-26 are left out: they have not had two years.

**Measure.** Bought at the next session's open. Tripled = highest close within 504 sessions at 3 times that price or more. Also shown:
doubled, 5x, fell 30% within a year, middle one-year return.

**Compared with** ordinary stocks: the same board on the same day, passing the same price and trading limits, with no signal. For
an IPO rule: other companies in their first year. For Must Buy also: the same scan's signals that were not must buys, in the same calendar quarter.

**Verdict**, on the share that tripled, all unseen samples of a rule together, sureness from redrawing calendar quarters 4,000 times:

- **Passed:** 30 signals or more, ahead of ordinary stocks, 95% sure, and not behind in either sample that has 30 signals.
- **Leaning yes:** ahead, but not 95% sure.
- **Failed:** 30 signals or more and level or behind.
- **Too few:** under 30 signals.

**What each verdict does**

- Passed or leaning yes: the rule stays as it is.
- A scan that failed loses its BUY status and becomes a watch list.
- A Must Buy half that failed against ordinary stocks loses the label. One that beats ordinary stocks but not the scan's other signals keeps it
  only if it is also ahead on 2016-24.
- No threshold is moved to fit these samples. A condition is dropped only if it did harm both here and on the years it was chosen on.

**Company size** (Must Buy needs Rs 150 crore or less): share count from the company's accounts for the year before, else NSE's first later
count. A company whose size cannot be found is shown apart and also counted as small, because most that vanished were small and leaving them out would flatter the rule.

**Added the same day, after seeing that BSE-only stocks gave just 66 Next Bull signals, and before any Must Buy result on them was looked at:** the
same rule with a trading floor of Rs 50 lakh a day instead of Rs 2 crore, for every stock it ranks. This wider sample judges the Next Bull half of Must Buy
if the first one has under 30 signals. It is a test of the leader score and the market level, not of the live scan, which keeps its floor.
A rule with too few signals stays as it is and is shown as unproven.

## Results (27 Dec 2026)

"36 v 28" = 36% of the signals tripled within two years, against 28% of ordinary stocks of the same board on the same day.

| Rule | Signals | Tripled | Doubled | Fell 30% in a year | Sure | Verdict | What was done |
|---|---|---|---|---|---|---|---|
| SME IPO (A, H, R) | 383 | 36 v 28 | 56 v 43 | 33 v 41 | 100% | **Passed** | stays |
| SME BUY | 33 | 42 v 24 | 58 v 48 | 24 v 40 | 97% | **Passed** | stays; few signals |
| Main-board IPO (B) | 54 | 22 v 18 | 43 v 41 | 32 v 43 | 77% | Leaning yes | stays; could be luck |
| Next Bull, live floor of Rs 2 crore a day | 66 | 12 v 11 | 26 v 23 | 64 v 55 | 60% | Leaning yes | stays; no real lead here |
| Next Bull, floor of Rs 50 lakh | 300 | 14 v 11 | 28 v 24 | 59 v 49 | 94% | Leaning yes | information |
| Must Buy, Next Bull leader | 1 | – | – | – | – | Too few | stays, shown as unproven |
| Must Buy, leader, floor of Rs 50 lakh | 9 | 11 v 12 | 22 v 22 | 56 v 52 | 42% | Too few | the same |
| **Must Buy, small SME** | 87 | 26 v 27 | 55 v 44 | 40 v 41 | 47% | **Failed** | **lost the label** |

**Small SME, closer.** The SME signals that were *not* must buys did better: 319 signals, 38 v 27. In the same quarter, must buys tripled 13 points less often
(1% sure of a lead); on NSE 2020-24, the years the label was chosen on, it was 18 points more often. The size limit is what turned around: over Rs 150 crore, 41 v 27 here, under it
26 v 27 (signals trading Rs 5 lakh a day or more). It helped on the years it was chosen on, so by the rule above it is not dropped and tried again: the label goes.

- Counting the 10 signals of unknown size as small gives 29 v 28 on 97 signals, 62% sure. By the marks that alone would read "leaning yes". The
  known sizes are the main reading, and even then the label would not pick the better SME signals.
- Company sizes were checked: accounts and page share counts put 97% of the BSE signals on the same side of Rs 150 crore, and either gives the same result.
- The signals are not bad ones: they doubled more often than ordinary SMEs. They are just not the best of their scan.

**SME IPO, closer.** The lead holds for one signal per company (33 v 27), for thin and busier stocks, and for signals within 380 days of listing (33 v 26).
Signals that came later, in stocks that had hardly traded, did better (42 v 32). Only signals fired in a washout or early bull count, as in the live scan.

**Changed in the app**

1. Small SMEs are no longer must buys (`must_buy.label` returns `must_small`). They have their own group on the Must Buy page and in the live scorecard, and queue like any signal of their scan.
2. Must Buy is now the Next Bull leader only: 74 signals in 2016-24, 49% tripled against 32% of the other signals, 15% reached 5x against 15%. About 0.6 a month, none until the market reaches prove it.
3. The Must Buy page shows this table and compares with 2016-24 signals, not with 2025-26 ones that have not had their time.
4. Found on the way: Screener's pages stopped naming the sector in December 2026, so companies added since got no industry and only half marks (20 of 40) for it in the leader score. Fixed in `leader_score.parse_labels`; five
   companies were affected (BLSPOLY, MAXENGS, SMT, TONBO, ZETWERK).

**Limits**

- The first run of this test had the same missing industries and gave the leader rule 0 and 4 signals. The table is from the corrected run; the verdicts in it were the same in both.
- BSE does not give issue prices, so first breakouts there count under rule H. Rule A alone was tested on NSE 2012-19 only (65 signals, 23 v 9).
- Accounts known for 2015-24 BSE-only stocks are thinner than for NSE ones: price to sales on about four in ten signals.
- The unseen data is now seen. A new rule chosen on it would need the live scorecard to prove it.

Run again: `python bear_reversal/unseen_lab.py` (about four minutes).
