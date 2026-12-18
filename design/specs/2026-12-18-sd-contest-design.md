# Supply & demand contest: a high-win-rate, profitable signal system

Date: 18 Dec 2026. Status: waiting for approval.

## Intent

Build a supply and demand signal system that **wins most of its trades and makes money after
costs**, proven on data the rules were never tuned on. If it passes, Prop Scout sends its signals to
Telegram and the website; if it doesn't, the answer is "not yet" and alerts stay paused. The prop
firm rules no longer matter (user, 18 Dec).

Why: both of the user's strategies (Varis = A, Jaybe FX = B) lost money over 2 years after costs,
and 36 refined versions of A still lost on held-back months. The user wants the strongest S&D idea
available, tested fairly against those two, refined, and with a high win rate.

## Goals

- A strategy with **at least 55% winning trades and a positive average result after costs** on
  untouched years.
- A fair three-way contest: Varis (A), Jaybe FX (B), Sam Seiden's Odds Enhancers (C).
- Same exits, costs, markets and judging for all three.
- One clear answer the user can read on the website: which won, by how much, and whether it passed.

## Non-goals

- Prop firm rules (daily loss, max drawdown, profit target).
- Placing trades automatically. Prop Scout finds and reports; the user trades.
- AI choosing trades. The rules are plain code so they can be tested honestly.

## Anti-goals (a failure even if it "works")

- A high win rate that loses money (tiny targets, big losers).
- Choosing anything while looking at the test years.
- Lowering the bar after seeing results, or quietly re-running until something passes.
- Adding filters without a one-sentence reason written down first.

## Constraints

- Free data only: FXCM 1-minute candles for EURUSD, GBPUSD, AUDUSD; Binance 15-minute candles for
  BTC, ETH, SOL, XRP, BNB, DOGE, ADA, and PAX Gold for gold. Silver is left out (no reliable free
  history). Prices are close to, not identical with, the user's broker.
- Costs are estimates (`costs.py`) until the user supplies real spreads.
- Runs on free GitHub runners: one job per market, under ~170 minutes each.
- Same structure as today: 15m entries, 1H/4H/daily context, outcomes scored by `outcomes.py`.

## Approaches considered

1. **Three-way contest judged on untouched years (picked).** Add Seiden's Odds Enhancers as C, give
   all three the same exits including high-win-rate ones, pick on Dec 2024 – Dec 2026, judge on
   2021 – 2024. Only option that compares the best-known published S&D method with the user's two on
   data none of them were tuned on. Costs a few hours of compute; may end in "nothing passes".
2. Tune Jaybe only. Faster, but searches one idea, and Jaybe's raw results were among the weakest.
3. Change Varis's exits for a higher win rate. Quickest, but Varis's stops and targets were already
   tested heavily and failed; most likely fails again.

The user handed the choice over ("choose the best option"); approach 1 is the call.

## Design

### Strategy C: Sam Seiden's Odds Enhancers (coded)

Timeframes: curve = daily, trend = 4H, zones and entries = 15m.

A zone is a base of 1–6 small candles followed by a strong move (same detection as Strategy A, base
allowed up to 6 candles). Each zone gets a score out of 10:

| Odds enhancer | Points |
|---|---|
| Strength: move away ≥ 3x average (1), ≥ 6x (2) | 0–2 |
| Time at level: base of 1–2 candles (1), 3–4 (0.5), 5–6 (0) | 0–1 |
| Freshness: never revisited (2), revisited once without breaking (1), more (0) | 0–2 |
| Trend: 4H structure in the trade's direction (2), ranging (1), against (0) | 0–2 |
| Curve: demand in the lower third / supply in the upper third of the last 60 days' daily range (1.5), middle third (0.5), wrong third (0) | 0–1.5 |
| Profit zone: room to the nearest opposing zone ≥ 3x the risk (1.5), ≥ 2x (0.75) | 0–1.5 |

Trade only zones scoring **8 or more** (builder's call, marked below). Entry is a limit order at the
zone's near edge ("proximal line"), stop just beyond the far edge ("distal line") plus the cost.

### Shared exits (the same four for A, B and C)

- **E1 own target:** each strategy's own target (A: 4H swing, B: 15m high/low, C: opposing zone).
- **E2 nearest liquidity:** the nearest 1H swing in the trade's direction.
- **E3 1R:** target one risk away, stop beyond the zone with a buffer of half the 1H average range.
  This is the high-win-rate exit.
- **E4 half at 1R:** half off at 1R, the rest moved to break-even and run to the strategy's own
  target.

Each combination is tested with and without a London + New York hours filter (07:00–17:00 UTC).
That makes 3 strategies × 4 exits × 2 = **24 versions**, all fixed before any result is seen.

### Choosing and judging

- **Picking period:** 1 Dec 2024 – 10 Dec 2026 (ends 8 days before the run so every trade can finish; changed from 15 Dec after review). The version with the best average result after costs
  that also has a win rate of 55% or more and at least 100 trades is picked. If none reaches 55%,
  the best average result with 100+ trades is picked and the report says the win-rate goal was
  missed.
- **Test period:** 1 Jan 2021 – 30 Nov 2024, never looked at before. Only the picked version is
  judged here. It passes only if **all** of these hold:
  - at least 100 trades
  - win rate ≥ 55%
  - average result after costs > 0, in both 2021–22 and 2023–24
  - better than random entries with the same stops and targets by at least 0.05R
  - still positive with the best 5% of trades removed
  - still positive with costs 1.5× higher
- Max 2 trades a day per strategy, conservative fill rules, results in R after costs (as today).

### What the user gets

- If it passes: it becomes the live strategy. Telegram alerts switch on for it, the website shows
  it first, paper tracking and the kill switch continue as today.
- Either way: a "Contest" section on the website showing all 24 versions' picking-period results,
  the chosen one, its test-period result and the pass/fail checks.

## Markets

EURUSD, GBPUSD, AUDUSD, gold, BTC, ETH, SOL, XRP, BNB, DOGE, ADA. More coins can be added on request;
silver stays out until there's reliable history for it.

## Calls made by the builder (for the user to check)

- Seiden's exact scoring and the 8/10 threshold are my reading of his public material, not his
  official course rules.
- Base up to 6 candles for C; curve uses the last 60 days of daily candles.
- E3 uses a wider stop (half the 1H average range) to make 1R targets realistic.
- The test period runs before the picking period in time. It is still untouched data, which is what
  matters.
- 0.05R margin over random, top-5% removal and 1.5× costs are the robustness checks, borrowed from an
  independent test of 11 S&D methods.

## Left to the builder

Code structure, data download details, run splitting, website layout of the Contest section.
