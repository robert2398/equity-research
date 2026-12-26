# Market breadth audit and start-timing plan

26 Dec 2026 · prices to the 23 Dec 2026 session · **steps 1-6 of the plan were done the same day (sections 7 and 8)**

Sections 1-5 describe the dashboard as it was before the fix.

**Question.** Is the "Where the market is" panel the same thing as market breadth, is it calculated correctly, and
can it tell when a bull run starts?

This is a test of the tool, not advice on when to invest. The scripts were one-off checks and are not in the repo.

## 1. Verdict

1. **Yes, the panel is market breadth.** Both the bull clock and the ladder are built from one number: the share of
   NSE main-board stocks closing above their own 200-day average.
2. **The formula is right. The data under it has a hole.** One session is missing (Sunday 8 Nov 2026, Diwali), and it
   has made every reading since 9 Nov too low. Today's 31.2% should be 32.9%.
3. **The panel says two things at once.** The clock says the recovery has not started, the ladder says "attempt".
   Neither says that breadth is falling: it peaked at 53.7% on 28 Aug.
4. **No start signal is on.** The best rule tested needs 60% of stocks above the 200-day average for five sessions.
5. **The timing evidence is thin:** four real starts since 2015.

## 2. Is the number right?

| Check | Dashboard method | Other source |
|---|---|---|
| Own recompute from NSE daily files, 23 Dec 2026 | 31.2% | 31.3% |
| 735 stocks with Kite's own prices, 17 Nov 2026 | 47.2%, or 49.9% once corrected | 49.5% |
| Same stocks as Kite, every year 2015-26 (corrected) | | average gap under 0.25 points each year |
| Top 500 stocks, 20 Aug 2020 | 69.7% | 70% (Business Standard) |
| Top 500 stocks, 28 Dec 2020 | 97.1% | 97% (Business Standard) |
| Top 500 stocks, 5 Dec 2023 | 93.2% | 90% (Business Standard) |
| Stocks trading ₹50 lakh+ a day, above 200-day EMA, 18 Dec 2026 | 41.7% | 40.5% (investoruday.com) |

The own recompute shares the missing session, so only the Kite check could find the fault.

## 3. Faults

### 3.1 A missing session is read as a split in almost every stock (serious)

- `bear_reversal/bhavcopy.py:63` skips Saturdays and Sundays, so the 8 Nov session was never fetched.
- NSE's file for 9 Nov quotes 8 Nov as the previous close. `scanner/data/pit.py` compares that with the last close it
  has (6 Nov), sees a difference, and records a corporate action. It did so for 2,482 of 2,617 stocks.
- Every older price of those stocks was then rescaled. FINCABLES rose 20% on 8 Nov, so its whole history is 20% too high.

| Share of stocks above the | Shown 12 Nov | Correct | Shown 23 Dec | Correct |
|---|---|---|---|---|
| 200-day average | 43.1% | 46.5% | 31.2% | 32.9% |
| 50-day average | 39.9% | 47.1% | 29.8% | 30.9% |

- The ladder should have read "prove it" on 11, 12 and 13 Nov.
- Next Bull missed one stock, DBOL. No SME breakout changed, and today's Next Bull list is the same.
- The data check on the Today page says prices are fine. It does not look for missing sessions.
- `scanner/data/bhavcopy.py` follows the index calendar, so a full `python daily.py` with the Kite login should fill
  the hole. The next weekend session would cause it again.

### 3.2 Two clocks with different memories

The bull clock looks back 126 sessions and the ladder 189. The March low (10%) is inside one window and outside the
other, so one says "washout" and the other "attempt".

### 3.3 The rung can change when the market has not

The March low leaves the ladder's window in January. If breadth simply stays where it is, the rung drops from "attempt"
to "washout" around 15 Jan 2027. This kind of change has happened seven times since 2015.

### 3.4 Flicker

Readings near a line flip the rung back and forth: about 13 level changes a year. Requiring five sessions cuts that to
about 5.

### 3.5 Three different breadth numbers on one dashboard

31.2% (ladder), 31.6% (Breadth page, which wants 200 full closes instead of 160) and 48.5% (Overview, 754 larger
stocks, stopped on 17 Nov). The Overview number also counts stocks too new to have a 200-day average as "below".

### 3.6 The ladder's own evidence is overstated

The code says stocks were higher a year later on 99% of confirmed days. Those days come from only seven separate
starts. Four became big runs; the other three made +3%, +5% and −3% in a year after falls of 15-22%.

## 4. Can it time the start?

Returns are for an equal-weight index of stocks trading ₹1 crore or more a day. "Worst" is the deepest fall below the
start price in the next six months.

**60% above the 200-day average, held five sessions, within nine months of a washout**

| Start | Next 6 months | Next 12 months | Worst |
|---|---|---|---|
| 7 Aug 2015 | −20% | +2% | −20% |
| 7 Dec 2015 | −3% | +5% | −21% |
| 5 Jul 2016 | +4% | +29% | −7% |
| 18 Aug 2020 | +36% | +73% | −4% |
| 14 Sep 2022 | −10% | +29% | −10% |
| 13 Jun 2023 | +34% | +61% | 0% |

It never fired in 2018, 2019, 2025 or 2026. Without the five-session hold it also fired on 8 Apr 2022, which failed.

**45%, held five sessions:** 11 recoveries reached it and 5 of them never confirmed: Apr 2018 (−21% in a year), Jan 2020
(+24% in a year, but −43% first), Mar 2022 (0%), Jul 2025 (+1%) and Jun 2026 (fell 8% so far). The Jan 2020 one only shows
up on the corrected prices.

**What waiting costs**

| Breadth low | 45% held | 60% held | Index up from the low by then | Extra paid between the two |
|---|---|---|---|---|
| Feb 2016 (18%) | 32 sessions | 85 sessions | +30% | +9% |
| Mar 2020 (3%) | 64 | 101 | +70% | +15% |
| Jun 2022 (15%) | 48 | 59 | +30% | +6% |
| Mar 2023 (24%) | 23 | 50 | +24% | +9% |

Of the 28 must buys from 2016-24 that reached 5x in two years, 3 fired under 45%, 13 between 45% and 60%, and 12 above
60%. The November audit found that the same names bought on the 60% day doubled about as often (56% against 58%).

**Buying before 45% is regained** (and with no reading of 45% in six months): the index was lower six months later on
77% of such days. **Corrected by section 8:** nearly all of those days belong to one spell in 2018-20. Over 2000-2026 there
were seven such spells, and buying at the start of one was lower six months later in four of them.

**Tested and not recommended**

| Idea | Why not |
|---|---|
| 50-day breadth thrust | On 68% of the time; its 2019 signal lost 41% in a year |
| Nifty 500 above its 200-day average | On 43% of the time with an ordinary 6-month return |
| Half of all stocks' 200-day averages rising | Fired in 2018 and 2025 |
| Breadth of the top 500 stocks only | Fired in 2018, 2020, 2025 and 2026 before falls |
| Treating a fall back under 40% as a sell sign | The index was higher a year later in 7 of 9 cases |

About 20 rules and 12 level-and-hold pairs were compared on the same four real starts, so the best one is flattered.
Section 8 tests the chosen one on years it had not seen.

## 5. Where it stands (corrected, 23 Dec 2026)

| Gauge | Now | A start needs |
|---|---|---|
| Stocks above 200-day average | 32.9%, from 37.8% a month ago | 45% to get ready, 60% to confirm |
| Stocks above 50-day average | 30.9% | |
| New yearly highs / lows, 10-day average | 2.2% / 6.0% | more highs than lows |
| Top 500 / smaller stocks above 200-day average | 57% / 32% | small stocks joining in |
| SME-board stocks above 200-day average | 34.5% | |

Large stocks are holding up; the small stocks these scans buy are not.

## 6. Plan

| # | Change | Why | Effort |
|---|---|---|---|
| 1 | Fetch weekend sessions; treat a "split" in over 40% of stocks on one day as a missing session; add a missing-session check to the Today page | 3.1 | Small |
| 2 | One breadth number on every page, with the date and stock count beside it | 3.5 | Small |
| 3 | One market status in place of clock plus ladder on screen, with direction and the last peak | 3.2, 3.3 | Small |
| 4 | Start signal: "get ready" at 45% held five sessions, "start confirmed" at 60% held five sessions | 3.4, 4 | Small |
| 5 | Start tracker page: breadth since 2015 with both lines and every past start, points still needed, and an alert on Today when a line is crossed | tracking it closely | Medium |
| 6 | Extend the history to about 2003, then test rule 4 on it unchanged | Adds the 2003, 2009 and 2013-14 starts and the 2008 crash, which the rule has never seen | Medium; needs old NSE files, availability not checked |
| 7 | Show SME-board breadth beside the main number, for information only | SMEs are most of the signals; too few SMEs before 2024 to build a rule | Small |

Steps 1-5 change what is shown. The scans' own buy rules stay as they are, apart from corrected prices.

## 7. What was built (steps 1-5, 26 Dec 2026)

1. **Data.** Six weekend sessions were missing from the daily price files, not one: 1 Feb 2020, 12 Nov 2023, 2 Mar 2024,
   1 Feb 2025, 1 Feb 2026 and 8 Nov 2026. All six are now on file. The main-board history already had the first five from
   another source; the SME history lacked all six, and 223 of its 812 stocks changed. NSE has no usable file for 8 Aug 2022.
   A missing session is no longer read as a split; the test is over 40% of stocks (a normal day never passed 12%).
   The same guard also repaired 8 Jan 2020 (up to 3 points of breadth in early 2020).
2. **One number.** 32.9% of 2,333 stocks on 23 Dec, the same on every page. Overview and Week view now say that their own
   trend check covers only the larger stocks of that scan.
3. **One status.** The panel shows the level, the direction, the low and the best reading since. The bull clock left the
   screen but still switches the scans' buy rules on and off.
4. **Start signal** and 5. **Bull Start page**, with an alert on Today. Today: no signal; the last get ready was 24 Jun 2026
   and ended 8 Oct 2026.

**Effect on the scans.** The buy rules are unchanged. The Next Bull list, today's SME breakouts and all buy calls are the
same. One must buy appeared: ARABIAN, signal of 25 Nov 2026. It traded on the missing Sunday, which lifts it just over the
minimum of trading on 90% of days, so it is a borderline case. Some past signals moved by a few days. All 43 ledger
decisions are kept; one of them (FASCINATE) would have been lost without the new carry-over rule.

Not changed: fault 3.3. If breadth stays flat, the level still drops from "attempt" to "washout" around 15 Jan 2027.

## 8. The rule on 2000-2014, years it had never seen (step 6, 26 Dec 2026)

NSE still has every daily price file back to January 2000. The rule was run on them unchanged. What counts as success was
written into `bear_reversal/bull_start_old.py` before the first result: the index 25% or more higher a year later,
compared with an ordinary day of the same years.

| Start confirmed | Breadth low before it | Up from the low by then | Next 6 months | Next 12 months | Worst in 6 months |
|---|---|---|---|---|---|
| 10 Dec 2001 | 10% | +69% | +4% | **−11%** | −18% |
| 21 May 2003 | 21% | +15% | +70% | +66% | 0% |
| 6 Sep 2004 | 17% | +22% | +47% | +79% | 0% |
| 8 Jan 2007 | 6% | +62% | +18% | +77% | −14% |
| 6 Jul 2007 | 33% | +30% | +65% | **−12%** | −8% |
| 26 May 2009 | 1% | +81% | +36% | +39% | −5% |
| 8 Oct 2012 | 8% | +28% | −15% | **−19%** | −18% |
| 1 Jan 2014 | 12% | +33% | +48% | +57% | −9% |

| | Rose 25% or more in a year | Middle 12-month return |
|---|---|---|
| Confirmed starts, 2000-2014 | 5 of 8 (63%) | +48% |
| Ordinary days, 2000-2014 | 43% | +15% |
| Confirmed starts, 2015-2026 | 4 of 6 | +29% |
| Ordinary days, 2015-2026 | 36% | +7% |

**What held up**

- It caught every big start: 2003, 2004, 2007, 2009 and 2014. No start was confirmed during the 2008 crash or in 2011.
- Over both spans 9 of 14 confirmed starts rose 25% or more, and 3 were lower a year later.
- While a start was confirmed the middle six-month return was +12%, against +3% while there was no signal.

**What did not**

- **It can still be luck.** With 43% of ordinary days doing as well, 5 or more of 8 happens by chance about one time in five.
- **October 2012 was a plain failure,** and December 2001 a weak start (+18% on the 500 most traded stocks, −11% on the main index,
  which held only about 70 stocks then).
- **It says nothing about the end.** The July 2007 start was up 65% in six months and 12% down after twelve. The signal
  ended on 2 Jan 2008 because nine months had passed, not because it saw the crash.
- **Waiting was dear in 2009.** Breadth went from 8% to 96% in one quarter, so both signals came within three sessions of each other,
  81% above the low.
- **Get ready:** 10 recoveries reached it and 2 never confirmed. February 2001 lost 50% in six months.
- **Staying out under 45% is not a law.** Of the seven spells since 2000 with no reading of 45% in six months, buying on the
  first day was lower six months later in four (2000 −25%, 2008 −53%, 2011 −25%, 2018 −3%) and higher in three
  (2001 +26%, 2013 +21%, 2026 +6%).

**How the data was built.** 3,496 files for 2000-2013, 18 of them special sessions, kept in `data/raw/bhavcopy_old`, apart
from the live data. Files before 2011 have no ISIN, so stocks are followed through NSE's symbol changes. NSE's record of
splits is thin before 2006; an overnight gap past −35% or +60%, which the price bands do not allow, is treated as an unrecorded one.
On 411 sessions of 2014-16 this method and the live one differ by 0.05 points of breadth on average, 0.13 at most.

**Checks.** Using only one of the two trading lines of 2001 moves the first start by four sessions. Leaving the gap rule out moves
it to 20 Feb 2002; the other seven starts move by a day at most. The levels were not re-tuned on these years, and should not be.

## 9. When do the big winners start? (one-off checks, 26 Dec 2026)

Question: does waiting for 45% miss the stocks that rise 5x? Winners are stocks whose best close within two years of a breadth
low was 5 times their price at that low or more. They are picked looking back. The table has every low with 50 winners or more.

| Breadth low | Winners | First one-year high with breadth under 45% | Middle winner, from the low | Bought at 45% | Bought at 60% |
|---|---|---|---|---|---|
| Sep 2001 | 64 | 6% | 6.9x | 5.1x | 5.1x |
| Mar 2003 | 129 | 8% | 7.2x | 5.6x | 5.6x |
| Jun 2004 | 169 | 4% | 7.5x | 5.7x | 5.2x |
| Jun 2006 | 87 | 13% | 6.9x | 4.5x | 3.5x |
| Oct 2008 | 109 | 3% | 6.3x | 3.6x | 3.4x |
| Aug 2013 | 171 | 9% | 6.9x | 5.1x | 4.5x |
| Feb 2016 | 82 | 2% | 6.5x | 5.1x | 4.1x |
| Mar 2020 | 306 | 7% | 7.6x | 4.7x | 4.0x |
| Feb 2022 | 97 | 18% | 6.5x | 6.0x | not reached |
| Jun 2022 | 136 | 20% | 6.8x | 5.7x | 5.6x |
| Mar 2023 | 166 | 10% | 6.6x | 5.4x | 4.7x |

In the smaller recoveries more of the few winners started early: 47% of 15 after Dec 2011 and 71% of 7 after Oct 2018.

What every breakout did, winners and losers together: first close at a one-year high in six months, after a washout, in stocks
trading ₹1 crore a day (₹25 lakh before 2015).

| Breadth that day | 2015-24: reached 5x | Fell 30% within a year | 2000-14: reached 5x | Fell 30% within a year |
|---|---|---|---|---|
| Under 45% | 6% of 589 | 43% | 5% of 487 | 28% |
| 45-60% | 7% of 820 | 22% | 6% of 518 | 32% |
| Over 60% | 4% of 1,603 | 12% | 4% of 2,213 | 30% |

- Buying before 45% did not raise the chance of a 5x in either period.
- **The big early falls come from one spell.** In 2018-20, when no run followed for two years, 56% of 380 breakouts under 45% fell
  30%. In the other years since 2015 it was 18% of 209, against 21% at 45-60%. So buying early is costly when the run does not
  come, and nobody knows that on the day. It is not worse every time.
- At 45-60%, breakouts fell 30% less often when breadth was rising over 20 sessions than when it was falling (21% against 29%,
  and 28% against 46%). Under 45% the direction gave no steady help.
- 47 of 70 bounces of 10 points that began under 45% faded before reaching it.
- **Cost of a false start at 45%:** 9 of 23 signals since 2000. The index was 2-4% lower in six of them when breadth had closed
  under 45% for five days, and 6%, 7% and 13% lower in the others. Single stocks can lose far more.

The Bull Start page opens with this as one rule: under 45% make a list, 45% held five closes start entering, 60% held five
closes full size, back under 45% for five closes stop new buying.

## Sources

- [Business Standard, Aug 2020: 70% of Nifty 500 stocks above 200-DMA](https://www.business-standard.com/article/markets/gmm-pfaudler-indiamart-70-of-nifty500-stocks-trade-above-their-200-dma-120082100680_1.html)
- [Business Standard, Dec 2020: 97%](https://www.business-standard.com/article/markets/chart-check-97-nifty500-stocks-trade-above-their-respective-200-dma-120122900338_1.html)
- [Business Standard, Dec 2023: 90%](https://www.business-standard.com/markets/news/90-of-nifty-500-stocks-trade-above-200-dma-time-to-be-selective-analysts-123120600286_1.html)
- [Investoruday, NSE market breadth, 18 Dec 2026](https://investoruday.com/tools/market-sentiment/)
- [StockCharts, May 2025: thrust signals are entries, not proof of a new bull](https://articles.stockcharts.com/article/articles-arthurhill-2025-05-moving-from-thrust-signals-to-882/)
- `docs/SCAN_AUDIT_2026-11-10.md`, sections 4 and 8
