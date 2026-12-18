# Edge Search: find rules that actually work — design

Date: 18 Dec 2026 · Owner: Plutoski (Yusuf) · Repo: prop-scout

## Intent and why

Three strict tests (2-year backtest, 36-version Varis refinement, A/B/C supply-and-demand
contest) all failed: supply-and-demand zones on 15m did not beat random entries, even
before costs. The user does not want to settle. They want rules with real evidence behind
them that they can trust enough to trade **by hand**, with Prop Scout finding the setups and
showing, for every setup, an honest **win chance**.

Agreed in conversation:
- Scope is **anything with evidence behind it** (option 2), not only supply and demand.
- Strategies are judged on **profit and worst losing run**, not win rate. Win rate is still
  shown everywhere. The user accepts a ~40% win-rate strategy if it is clearly profitable.
- **Every timeframe**: 15m, 1H, 4H, daily. Each strategy × timeframe is its own version.
- **Win probability per trade** via a **small scoring model** (5–8 traits), checked for
  calibration on untouched years; falls back to a look-up table, then to the plain win rate.

## Goals

1. Test four strategy families on four timeframes across the existing markets, after costs,
   with the same anti-self-deception rules as the contest.
2. Pick on one period, judge only the chosen versions once on years never looked at.
3. For any version that passes, give every live setup a calibrated win chance.
4. Show everything on the site (passes and fails), and switch Telegram alerts on only for
   versions that pass. Keep the kill switch.

## Non-goals

- No automatic trade execution. The user places every trade.
- No prop-firm rule fitting (the user said to forget the prop account for this).
- No deep learning / large ML models.
- No paid data.

## Anti-goals (failure even if it "works")

- A strategy that only looks good because 100+ versions were tried and one got lucky.
- A win chance that says 65% but wins 50% of the time on new data.
- Peeking at the untouched years before the final judgement, or re-running the final
  judgement after changing rules.
- A result that depends on one market, one year, or a handful of huge trades.

## Revision after deep research (18 Dec 2026)

Evidence report: `reports/Evidence based trading edges.md`. User chose: drop 15m, keep 1h.
The families and gates below are narrowed to 20 versions (trend, crypto long-only trend,
crypto momentum, mean-reversion control); funding and zone families are removed; stronger
luck checks (Deflated Sharpe, PBO, block bootstrap, Holm), an "inconclusive" verdict, and a
fairer win-chance calibration test are added. Exact rules: Revision 1 in
`design/plans/2026-12-18-edge-search.md`, which overrides this section's older details.

## Strategy families (fixed before any result is seen)

Each family has a small, pre-set parameter grid (at most 3 settings per family per
timeframe). The builder writes the exact rules into the plan before running anything.

1. **Trend following / time-series momentum** — e.g. breakout of N-bar high/low (Donchian)
   or price vs. moving average, ATR stop, trailing exit. Long and short.
2. **Cross-market momentum** (daily/4H only) — rank markets by past return; long the
   strongest, short the weakest within crypto; forex/gold handled as a group.
3. **Mean reversion** — e.g. RSI(2)/Bollinger extremes in the direction of the higher-timeframe
   trend, short hold, fixed or time exit.
4. **Crypto funding rates** (crypto only, 4H/daily) — lean against extreme perpetual funding
   (crowded side), using Binance public funding history.
5. **Supply/demand zone filter** — families 1 and 3 re-run taking only trades that start at a
   fresh zone (reusing `seiden.zones`). Counts as extra versions.

## Data and periods

- **Picking period:** 2021-01-01 to 2026-12-10 (the years already looked at — fine to pick on).
- **Untouched (final) period:** everything before 2021-01-01 that free sources provide.
  Builder verifies start dates; expected roughly: BTC/ETH Aug 2017, BNB late 2017, ADA/XRP
  2018, DOGE 2019 (Binance 15m); FXCM forex m1 several years back; PAXG (gold stand-in) only
  from late 2019; SOL only from Aug 2020 (too short — SOL is judged on picking period only
  and excluded from the final verdict); funding history from ~late 2019.
- Silver stays excluded (no reliable free source).
- The untouched period is not loaded, plotted or summarised until the final step.

## How versions are judged

Same conservative engine as the contest (`outcomes.py`: limit/market fill as the family
needs, stop+target in one candle = loss, max hold per timeframe), estimated costs from
`costs.py`, random-entry baseline with the same management.

**Picking (on 2021–2026):** a version is a candidate if it has 100+ trades, average R > 0
after costs, positive in both 2021–23 and 2024–26, beats random by ≥ 0.05R, and stays
positive without its top 5% trades, and its worst losing run (max drawdown in R) is
**20R or less** (user's choice: medium). The same 20R limit applies in the final period. Rank candidates by average R × √trades (rewards
consistent edges), with worst losing run (max drawdown in R) shown beside it. At most the
**top 3** candidates go forward.

**Final judgement (on pre-2021, run once):** each forwarded version must: have 50+ trades,
average R > 0 after costs, beat random by ≥ 0.05R, stay profitable at costs × 1.5, and pass a
multiple-testing guard (bootstrap p-value < 0.05 / number of forwarded versions). A version
that passes is "live-eligible".

## Win chance per trade

- For each live-eligible version, fit a **logistic regression** on picking-period trades with
  5–8 traits fixed in the plan (e.g. timeframe-normalised trend strength, ATR percentile,
  distance to target in R, session, higher-timeframe agreement, market group).
- **Check on the untouched period:** group predictions into bands (e.g. 40–50%, 50–60%…);
  each band's real win rate must sit within ±7 points of its prediction, and the model must
  beat the plain win rate on Brier score.
- If it fails → look-up table (traits bucketed, buckets with < 30 trades merged) checked the
  same way → if that fails too → show the version's plain win rate, labelled as such.
- The site always says which of the three a number came from.

## Live behaviour

- Scanner runs every 15 minutes as now; daily/4H/1H versions only act on closed candles of
  their timeframe.
- Each setup shows: market, direction, entry/stop/target, timeframe, strategy, win chance
  (and its source), expected R.
- Telegram alerts only for live-eligible versions; journal + kill switch (30 finished alerts
  with average < 0 per version) as today.
- If nothing passes: alerts stay off, the site shows the full results honestly.

## Site

A new "Edge Search" card in Track Record: every version's picking stats (trades, win rate,
average R, worst losing run), the forwarded versions' final-period results and checks, and
— for passing versions — a calibration chart (predicted vs. real win chance). Old Contest card
stays.

## Approaches considered (for the research structure)

1. **One fixed contest, pick then judge once on untouched years** — chosen. Same discipline
   that exposed the earlier failures; cheap to run on GitHub Actions; clear yes/no.
2. Rolling walk-forward re-optimisation — more realistic for adaptive rules but many more
   decisions to get wrong and much heavier compute; rejected for now.
3. Testing one family at a time, sequentially — tempting, but every round peeks at results and
   the final period gets reused; rejected.
(User-picked: scope = option 2 "anything with evidence"; win chance = small scoring model.)

## Constraints

- Free data only; GitHub Actions (≤ 6h per job; matrix per market) as today.
- Costs remain estimates until the user supplies real spreads.
- Everything public in the repo; no secrets in code.

## Calls made after the builder check (designer's calls, user can override)

- **Not one market:** a version must also be positive on its own in forex and in crypto
  (each group checked only where it has 30+ trades), in both picking and final periods.
- **One trade at a time:** one open trade per market per version; new signals are ignored
  until it closes.
- **Cross-market momentum:** each rebalance becomes a market-order trade with an ATR stop and a
  time exit at the next rebalance. Crypto ranks its 7 coins (long top 2, short bottom 2);
  forex + gold rank as one group of 4 (long top 1, short bottom 1).
- **Multiple-testing guard:** the bootstrap tests the version's average R against the
  random-entry baseline, not against zero.
- **Old alert routes:** Edge Search becomes the only route to Telegram alerts. The old backtest
  and contest routes are removed; if nothing passes, all alerts stay off.
- **Funding family:** same bars as everyone else; stated up front that it may not reach 50
  final-period trades and so may not qualify.

## Public use (user, 18 Dec: "the best that I can ship for public use")

The site and alerts will be used by the public, so:
- Every page and every alert carries a short plain notice: research tool, not financial
  advice, past results do not guarantee future results, costs are estimates, the user decides
  and places every trade.
- Win chances are always labelled as estimates from past data with their source (model /
  table / plain win rate) and the number of past trades behind them.
- Failed strategies are shown as failed, never hidden. No profit claims beyond the measured
  numbers.
- No referral links or calls to sign up anywhere in the scanner pages.

## Left to the builder

Exact indicator settings within the stated grids, max-hold per timeframe, traits list for the
model (5–8, fixed before fitting), chart styling, how jobs are split across the matrix.
