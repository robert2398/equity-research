# Scan audit: Next Bull, IPO and SME

26 Dec 2026 · prices to the 23 Dec 2026 session · follows `SCAN_AUDIT_2026-11-10.md`

**Question.** Do the scans catch the stocks that go on to multiply, and can better rules catch more?
Exits were not studied. Every test uses the same one: 50% below the highest close, or two years.

**How to reproduce.** `python bear_reversal/leader_lab.py` (about 2.5 minutes) runs the live scan
functions over history and writes `bear_reversal/reports/LEADER_LAB.md` and the Evidence page.
Numbers marked † came from one-off checks that are not in the repo.

This is a test of the tool, not advice on what to buy or sell.

## 1. Verdict

1. **The biggest problem was missing data, not the rules.** Three feeds had stopped without a warning,
   so new IPOs and five weeks of SME signals never reached the dashboard. The code is fixed; one full
   `python daily.py` run, including the Kite login, brings the data up to date.
2. **A better Next Bull filter exists.** Out of about 195 signals either way, the new leader score kept
   24 of the 25 grade A+ / A signals that reached 5x in 2016-24. The old quality score kept 19.
3. **It has not been shown to earn more in a 20-stock book.** New rules against old: +5.9 points a year
   in 2020-24, −1.4 over 2016-26 and −2.1 in 2025-26, the only period the score was not built on.
4. **Every setup has produced far fewer big winners in 2025-26** so far. Those trades have not had their two years.

## 2. Faults found

| Fault | Effect | State |
|---|---|---|
| The SME scan took its date from the Kite candles, which stopped on 17 Nov | SME page and SME ledger frozen for five weeks; 60 later signals never shown | Fixed: it now uses the exchange price files |
| ISIN files stopped on 16 Oct | New listings had no identity, so 34 main-board IPOs never reached the IPO scan | Fixed: read from NSE's IPO list and the SME board until the files are fetched. 45 sessions still to download |
| Split and bonus record stopped on 19 Oct, and part-month files were kept forever | A later split looks like a crash. BNAGROCHEM (−90%, 16 Nov) and VGL (−60%, 27 Nov) look like this | Fixed in code. Needs a daily run |
| Stocks moving from the SME board to the main board were in no scan for about 260 sessions | A gap exactly where some SMEs grow up | They now appear on the SME page, second list |
| Growth claims in the code ("proven +12.5% a year") had no script behind them | Could not be checked | Replaced with counts from the lab |

`data_health.py` now checks each feed on every daily run, and the Today page shows what is stale.

## 3. What past winners looked like †

Of 552 runs that reached 5x within two years, the scans caught 36% at some point. For 10x it was 51% of
110. Of 293 seasoned main-board runs they missed:

- 122 failed only the ₹200 price limit
- 120 never reached the top 10% on 6-month return
- 35 were never eligible (too thinly traded or too new)
- 16 lacked the rise in traded value

So the two obvious ways to catch more were a higher price limit and a lower rank. Section 4 tests both.

## 4. What was tested

**Leader score** (`leader_score.py`), 0-100: cheap on sales (40), strong industry (40), growing sales (20).
Share of signals that reached 5x, 2016-24:

| Signals | Score 50+ | Under 50 | Chance of luck |
|---|---|---|---|
| Next Bull A+ / A | 12.4% of 193 | 1.4% of 73 | 0.07% |
| Next Bull grade X | 10.3% of 174 | 2.9% of 68 | 5% |
| Same, priced above ₹200 | 9.3% of 312 | 1.9% of 162 | 0.15% |
| Rank 80-90, up to ₹200 | 9.1% of 372 | 4.8% of 166 | 12% |

In 2025-26 it was 1 of 27 against 0 of 26, too few to say anything.

**Whole book**, 20 slots, median of 24 runs on random 75% samples. Difference from the old rules in
points a year, with the share of runs that did better:

| Rules | 2016-26 | 2020-24 | 2025-26 |
|---|---|---|---|
| New rules (live) | −1.4 (21%) | +5.9 (100%) | −2.1 (29%) |
| + one-veto grade X at half size (dropped) | −1.9 (17%) | +6.3 (100%) | −2.1 (29%) |
| + second list in free slots | −0.5 (42%) | −0.2 (46%) | −3.9 (21%) |
| + second list ranked with SME BUY | −3.7 (21%) | −1.5 (42%) | −4.6 (12%) |
| + buying above ₹200 | −3.8 (4%) | −6.0 (21%) | −15.0 (0%) |
| Next Bull alone, new against old | +0.4 (67%) | +2.0 (83%) | −1.8 (4%) |

Next Bull alone also had a smaller worst fall, −36% against −45%.

## 5. What changed in the rules

- **Next Bull A+ and A** need a leader score of 50. This replaces the V2 quality score of 50.
- **Grade X is never bought.** The rule that took a name with one hard veto at half size, once the ladder reached
  prove it, was dropped at your request. In the test it moved the book by half a point a year or less. It did find
  some winners (6 of 57 reached 5x in 2020-24, none of 11 since), so the book held slightly fewer: 10.2 against 10.5.
- **Leaders above ₹200** are a watchlist. Buying them hurt the book in every period.
- **Second list** (label 2nd): SMEs with a hot listing (H), later SME bases (R), and stocks that just left the
  SME board (M). They produced some 5x winners in 2022-24 (4 of 28, 5 of 27, 6 of 28) and 2 of 112 since. Ranked
  with SME BUY they lowered the return in every period. In free slots only, the ten-year result was about level, but
  2020-24 and 2025-26 were worse and the book held fewer 5x winners. So they never enter the queue.
- **IPO A, IPO B and SME BUY** rules are unchanged. Nothing tested beat them.

## 6. Limits

- The score was chosen on 2016-24, so those years flatter it. Watch the 2025-27 signals before trusting it.
- Industry names are today's, carried back in time. Company accounts are thin before 2018.
- IPO A winners traded about ₹5 lakh a day. A large order would have moved the price, and the tests ignore that.
- SME BUY looked strong in 2022-24 (7 of 28 reached 5x) and weak since (2 of 178, median −1%).
- Small changes move these books. Dropping grade X alone shifted the second-list result by almost 4 points over
  ten years, so treat gaps of a few points as noise unless nearly every run agrees.
