# Edge Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Test trend, cross-market momentum, mean-reversion, funding and zone-filtered strategies on 15m/1H/4H/daily, pick on 2021–2026, judge once on pre-2021, and give live setups from passing versions a calibrated win chance — shipped as a public, honest scanner.

**Architecture:** New flat modules beside the existing ones (`edge_*.py`), following the repo's style (plain `python test_x.py` tests, pandas/numpy only). Signals are vectorised per family; one bar-by-bar engine turns signals into trades with costs; a judge module applies the spec's gates; a numpy logistic model gives win chances. A GitHub Actions matrix runs per market and a merge step writes `edge.json` to the `data` branch; `notify.py` and `docs/index.html` read it.

**Tech Stack:** Python 3.11, pandas, numpy (no sklearn), GitHub Actions, static HTML/JS on Vercel.

**Spec:** `design/specs/2026-12-18-edge-search-design.md`

## Revision 1 — after deep research (18 Dec 2026). THIS SECTION OVERRIDES ANY LINE BELOW THAT CONFLICTS.

Source: `reports/Evidence based trading edges.md` (15 changes). User decision: **drop 15m, keep 1h.**

- **Timeframes:** `1h`, `4h`, `1d` (15m removed). 1h is kept by user choice; evidence for 1h is weak, so it counts fully in the trial total.
- **Versions (20, fixed now, before any result):**
  - `trend/{1h,4h,1d}/{20,55,100}` (9). Exit `trail:N//2`. Stop 2×ATR(20). Long and short.
  - `trend_long/1d/{55,100}` (2): crypto only, BUY signals only.
  - *Correction, 18 Dec, before any result was viewed:* the first draft's `ens` (≥2 of 20/55/100 channels break) is mathematically identical to N=55 (a 55-break implies the 20-break; a 100-break implies the 55-break). It was replaced by N=100. A first pick run with the duplicate finished on GitHub; its output was not opened and is overwritten.
  - `xmom/1d/{7,14,21}` (3): crypto only; rank 7 coins by L-day return; long top 2, short bottom 2; rebalance and hold 7 bars; stop 3×ATR(20). Run all 7 weekday offsets; a version's result = average across offsets, and it must be positive in ≥5 of 7 offsets.
  - `meanrev/{1h,4h,1d}/{5,10}` (6): RSI(2) < X & close > SMA200 → BUY; RSI(2) > 100−X & close < SMA200 → SELL; stop fixed 2.5×ATR(20); exit `sma:5`, max 10 bars. **Pre-registered expectation: fail** (low-prior control).
  - Removed: funding family (log funding z-score as an info column only on crypto signals if data exists; not used in gates/model), forex+gold momentum group, `trend_zone`, `meanrev_zone`.
- **Random baselines:** long-short versions → random direction at the same times (as before) and also shuffled times; long-only versions → same number of long trades at random entry times within the same period, same stop/exit/max hold.
- **Picking statistic:** build a calendar-day matrix of R per version (all markets pooled, 0 on flat days). Rank by the daily-series t-stat (replaces avg_r × √trades). All existing picking gates stay (≥100 trades, avg R > 0, both halves, beats random ≥0.05R, without top 5%, max DD ≤ 20R, groups). Additionally, before forwarding: **Deflated Sharpe ≥ 0.95** per forwarded version with N = total trial count, and **PBO ≤ 0.10** (CSCV, S = 16) across all 20 versions; if PBO fails, forward nothing.
- **Trial count** written to `edge.json`: 20 (this run) + 24 (A/B/C contest) + 36 (Varis refine) + 2 (2-year backtest) = **82**. DSR uses N = 82.
- **Final stage:** stationary block bootstrap over calendar days (mean block 10 days; replications 5000, check p stable across seeds 0 and 1), Holm over the ≤3 forwarded versions at α = 0.05. **MinTRL check:** if pre-2021 data is shorter than MinTRL computed from the picking Sharpe × 0.5, or < 50 trades → verdict `inconclusive` (alerts stay off, site says so). Verdicts: `pass` / `fail` / `inconclusive`.
- **Costs in final period:** crypto before 2020-01-01 uses cost × 1.5 as base and × 2.0 as the stress test; forex/gold keep × 1.0 base and × 1.5 stress.
- **Max hold:** 1h 120 bars, 4h 90 bars, 1d 60 bars.
- **Win chance:** traits as before, but drop `london_ny` on 1d versions (5 traits). Fit on 2021–26 with time-ordered data only. Calibration on the final period: 5–8 equal-count bins with ≥30 trades each; a bin passes if its Wilson interval (Bonferroni-widened for the number of bins, so a calibrated model passes ~95% overall) contains its mean prediction; all bins must pass; Brier skill score vs plain win rate > 0 with block-bootstrap 5% lower bound > 0. Order fixed: model → table → plain; every attempt logged in `edge.json`. Estimates from < 30 trades are shrunk toward the version's base rate.
- **Display:** "Win chance 41% (range 35–48%, 212 past trades, model) · break-even at this target 33% · expected +0.3R". Range = Wilson 95% interval using the effective sample size of the bin the trade falls in.
- **Site:** also state that gold is barely tested before 2021 (PAXG from late 2019).
- **Test updates:** `test_60_versions_unique` → `test_20_versions_unique`; judge tests cover daily-matrix t-stat, DSR, PBO, Holm, inconclusive; winchance tests cover Wilson-bin calibration.

## Global Constraints

- Picking period 2021-01-01 to 2026-12-10 (end exclusive 2026-12-11). Final period: everything before 2021-01-01; final data is never loaded in pick mode.
- Timeframes: `15m`, `1h`, `4h`, `1d`. Max hold: 15m 192 bars (2 days), 1h 120 bars, 4h 90 bars, 1d 60 bars.
- Costs from `costs.cost(sym, price)`; stress test uses `costs.COST_MULT = 1.5`.
- One open trade per market per version.
- Picking gates: ≥100 trades, avg R > 0, positive in 2021-01-01–2023-12-31 and 2024-01-01–2026-12-10, beats random by ≥0.05R, positive without top 5%, max drawdown ≤ 20R, positive in forex and in crypto separately (each only if ≥30 trades). Rank by avg_r × √trades. Forward top 3.
- Final gates: ≥50 trades, avg R > 0, beats random by ≥0.05R, positive at costs ×1.5, max drawdown ≤ 20R, group check as above, bootstrap p (vs random) < 0.05 / len(forwarded).
- Groups: forex = EURUSD, GBPUSD, AUDUSD; crypto = BTCUSD, ETHUSD, SOLUSD, XRPUSD, BNBUSD, DOGEUSD, ADAUSD; XAUUSD in neither group. XAGUSD excluded. SOLUSD excluded from the final verdict.
- Win chance: logistic on 6 traits; calibration bands of 10 points, bands with <30 trades skipped, ≥2 bands needed, each within ±7 points, Brier below the constant-rate Brier; fallback lookup table, then plain win rate. Source always labelled.
- Public notice, exact copy, on the site and in every alert: **"Research tool, not financial advice. Past results don't guarantee future results. Trading costs are estimates. You decide and place every trade."**
- No referral links in scanner pages. Edge Search is the only route to Telegram alerts; kill switch = `journal.KILL_AFTER` (30) finished alerts with average < 0, per version.

## Review Focus

1. A market whose history starts after the period start (SOL in final, PAXG pre-2019, DOGE) → it is skipped for that period, not a crash, and the merge records it as `no_data`.
2. Funding data missing for a month or a coin → funding version yields no signals for that span; other families unaffected.
3. A version with zero trades in a group or period → metrics return `None`, gates treat it as failed (not a division error).
4. Re-running the final stage after changing anything → refused unless `forwarded` matches the stored list (the untouched years are used once).
5. Live scan with a stale or malformed `edge.json` → no alerts, site shows "no verdict yet", scan still succeeds.

---

### Task 1: Data for both periods (`edge_data.py`)

**Files:** Create `edge_data.py`, `test_edge_data.py`

**Interfaces:**
- Consumes: `history.frames(sym, start=, end=)`, `history.resample(df, rule)`.
- Produces:
  - `PERIODS = {"pick": (Timestamp("2021-01-01"), Timestamp("2026-12-11")), "final": (Timestamp("2017-01-01"), Timestamp("2021-01-01"))}` (UTC)
  - `bars(sym: str, period: str) -> dict[str, pd.DataFrame]` keys `"15m","1h","4h","1d"`, each clipped to the period; empty dict if no data.
  - `funding(sym: str, period: str) -> pd.Series` (UTC index, rate per 8h) from `https://data.binance.vision/data/futures/um/monthly/fundingRate/{SYM}USDT/{SYM}USDT-fundingRate-YYYY-MM.zip`; empty Series if none/non-crypto.
  - `GROUPS = {"forex": (...), "crypto": (...)}`, `MARKETS` (11, no XAGUSD), `FINAL_EXCLUDED = ("SOLUSD",)`.

- [ ] **Step 1: Write failing tests** — `test_pick_never_loads_final`: monkeypatch `history.frames` to record `start`; assert `bars("BTCUSD","pick")` called with start ≥ 2021-01-01 minus 60 days warm-up and every returned index ≥ 2021-01-01. `test_resample_4h`: 16 synthetic 15m bars → 1 four-hour bar with correct OHLC. `test_missing_market_empty`: frames returns empties → `bars(...) == {}`. `test_funding_non_crypto_empty`: `funding("EURUSD","pick").empty`.
- [ ] **Step 2:** `python test_edge_data.py` → fails (module missing).
- [ ] **Step 3: Implement.** Warm-up: load 60 days before the period start for indicators, then clip results to period after signals are made (callers clip; `bars` returns warm-up rows flagged by `attrs["start"]`). Funding fetch reuses `history._get` and caches under `.cache/funding/`.
- [ ] **Step 4:** tests pass.
- [ ] **Step 5:** `git commit -m "edge: data for pick and final periods"`

### Task 2: Trade engine (`edge_engine.py`)

**Files:** Create `edge_engine.py`, `test_edge_engine.py`

**Interfaces:**
- Signal row (DataFrame columns): `time` (bar close that produced it), `direction` ("BUY"/"SELL"), `stop_dist` (price), `target_r` (float or NaN), `exit` ("trail_donchian:N" | "sma:5" | "time:N" | "none"), plus trait columns passed through.
- Produces: `simulate(sym: str, df: pd.DataFrame, signals: pd.DataFrame, max_hold: int, cost_mult: float = 1.0) -> list[dict]` — each trade `{symbol, direction, entry_time, exit_time, entry, stop, r, reason, **traits}`; `random_signals(signals: pd.DataFrame, seed: int) -> pd.DataFrame` (same times and stop/exit, random direction).

- [ ] **Step 1: Failing tests:** `test_enters_next_open` (signal at bar i → entry = open of i+1); `test_stop_before_target_same_bar_is_loss` (r == −1 − cost_r); `test_one_trade_at_a_time` (two signals while open → 1 trade); `test_time_exit` (max_hold reached → reason "time"); `test_cost_applied` (flat price, time exit → r ≈ −cost_r); `test_cost_mult` (1.5 → 1.5× cost_r); `test_random_same_count_and_times`.
- [ ] **Step 2:** fails.
- [ ] **Step 3: Implement** with numpy arrays; stop checked first on each bar (conservative); gap through stop fills at the bar open; trailing Donchian exit uses prior N bars' low/high, updated on close; r in units of initial stop distance minus `costs.cost(sym, entry)*cost_mult / stop_dist`.
- [ ] **Step 4:** pass. **Step 5:** commit "edge: trade engine".

### Task 3: Strategy families and versions (`edge_families.py`)

**Files:** Create `edge_families.py`, `test_edge_families.py`

**Interfaces:**
- Consumes: Task 2 signal format; `seiden.zones(df)`; Task 1 `funding`.
- Produces: `VERSIONS: list[dict]` each `{name, family, tf, params}`; `signals(version: dict, sym: str, bars: dict, fund: pd.Series) -> pd.DataFrame`; `xmom_signals(version: dict, bars_by_sym: dict) -> dict[str, pd.DataFrame]`.
- Pinned rules:
  - `trend` tf∈all, N∈{20,55,100}: close > prior N-bar high → BUY (low → SELL); stop 2×ATR(20); exit `trail_donchian:N//2`; no target.
  - `meanrev` tf∈all, k∈{1.5,2.5,3.5}: RSI(2)<10 and close>SMA(200) → BUY; RSI(2)>90 and close<SMA(200) → SELL; stop k×ATR(20); exit `sma:5`, max 10 bars.
  - `xmom` tf∈{4h,1d}, L∈{20,60,120}: rebalance every 5 bars; crypto long top 2 / short bottom 2 by L-bar return; forex+gold long top 1 / short bottom 1; stop 3×ATR(20); exit `time:5`.
  - `funding` tf∈{4h,1d}, z∈{1.5,2.0,2.5}: z-score of latest funding over last 90 readings; z>+z → SELL, z<−z → BUY; stop 2×ATR(20), target 2R, exit `time:` 3 days in bars.
  - `trend_zone`, `meanrev_zone`: same as parents but signal kept only if the signal bar's close is inside a fresh `seiden.zones` zone built on the same tf bars whose direction matches.
  - Names: `f"{family}/{tf}/{param}"`. Expect 60 versions.
  - Trait columns added to every signal: `trend_strength=(close−SMA50)/ATR`, `atr_pct` (rank in last 250 bars), `htf_agree` (1 if daily SMA50 slope sign matches direction), `london_ny` (1 if 07–17 UTC), `stop_atr = stop_dist/ATR`, `is_crypto`.
- [ ] **Step 1: Failing tests:** `test_60_versions_unique`; `test_trend_breakout_buy` (rising series → BUY on break); `test_meanrev_needs_trend_filter` (RSI extreme below SMA200 → no BUY); `test_funding_extreme_short`; `test_xmom_ranks` (3 coins with known returns → long top 2 / short bottom); `test_zone_filter_subset` (zone signals ⊆ parent signals); `test_traits_present`.
- [ ] **Step 2–4:** fail, implement, pass. **Step 5:** commit "edge: strategy families".

### Task 4: Judge (`edge_judge.py`)

**Files:** Create `edge_judge.py`, `test_edge_judge.py`

**Interfaces:**
- Produces: `metrics(trades: list[dict]) -> dict` (`trades, win_rate, avg_r, max_dd_r`, `None` values when empty); `pick(results: dict[str, dict]) -> dict` where results[name] = `{"rows","rows_random","halves","groups"}` → `{"table": [...], "forwarded": [≤3 names]}`; `final(results, forwarded) -> dict[name, {..., "checks": {...}, "passes": bool}]`; `bootstrap_p(rows, rows_random, n=2000, seed=0) -> float` (one-sided, mean(rows) ≤ mean(random)).
- [ ] **Step 1: Failing tests:** `test_max_dd` ([1,−1,−1,−1,2] → 3); `test_empty_metrics_none`; `test_pick_rejects_dd_over_20`; `test_pick_rejects_single_group` (crypto +, forex −) ; `test_pick_ranks_by_avg_sqrt_n`; `test_forwards_at_most_3`; `test_final_threshold_divides_by_forwarded` (p=0.03 with 3 forwarded → fail); `test_final_excludes_sol`.
- [ ] **Step 2–4.** **Step 5:** commit "edge: judge".

### Task 5: Win chance (`edge_winchance.py`)

**Files:** Create `edge_winchance.py`, `test_edge_winchance.py`

**Interfaces:**
- `TRAITS = ["trend_strength","atr_pct","htf_agree","london_ny","stop_atr","is_crypto"]`
- `fit(rows) -> dict` (`intercept, coef, mean, std`), IRLS logistic with L2 λ=1 on standardised traits, win = r > 0.
- `predict(model, trait_dict) -> float`
- `calibrate(model_or_table, rows) -> dict` (`bands:[{lo,hi,n,predicted,actual}], brier, brier_const, ok`)
- `build(pick_rows, final_rows) -> dict` → `{"source": "model"|"table"|"plain", "model"|"table": ..., "plain": win_rate, "n": len(pick_rows), "calibration": ...}`; table keys `f"{htf_agree}|{london_ny}|{atr_tercile}"`, buckets <30 trades fall back to plain.
- `chance(wc: dict, traits: dict) -> tuple[float, str, int]` (probability, source, n).
- [ ] **Step 1: Failing tests:** `test_learns_signal` (synthetic: htf_agree=1 wins 70%, 0 wins 30% → predictions differ by >0.2); `test_calibration_flags_bad` (constant 0.9 predictor on 50% data → ok False); `test_small_bands_skipped`; `test_falls_back_to_table_then_plain`; `test_chance_returns_source`.
- [ ] **Step 2–4.** **Step 5:** commit "edge: win chance".

### Task 6: Runner, workflow, locked final (`edge_run.py`, `.github/workflows/edge.yml`)

**Files:** Create `edge_run.py`, `test_edge_run.py`, `.github/workflows/edge.yml`

**Interfaces:**
- CLI: `python -u edge_run.py part SYM pick|final` → `edge_part_SYM_PERIOD.json` (per version: rows, rows_random (20 seeds), rows_cost15); `python -u edge_run.py merge [--final]` → reads parts + existing `edge.json`, writes `edge.json` per schema: `{generated, versions:[{name,family,tf,params,pick:{...}}], forwarded, final, winchance, eligible, no_data}`.
- Final part mode reads `edge.json` and only simulates `forwarded` versions; `merge --final` refuses (exit 1) if `edge.json["final"]` exists and its keys differ from `forwarded`.
- Workflow: `workflow_dispatch` with input `stage: pick|final`; matrix of 11 markets; `timeout-minutes: 300`; merge job `if: always()` commits `edge.json` to `data` branch (same pattern as `contest.yml`); runs all `test_edge_*.py` first.
- [ ] **Step 1: Failing tests:** `test_merge_records_no_data`; `test_final_refuses_changed_forward`; `test_eligible_only_passing`; `test_part_final_only_forwarded`.
- [ ] **Step 2–4.** Run one market locally on a short window to time it (`EDGE_FAST=1` env shortens periods for smoke only, never in workflow). **Step 5:** commit "edge: runner and workflow".

### Task 7: Live alerts (`notify.py`, `journal.py`)

**Files:** Modify `notify.py`, `journal.py`, `test_notify.py`, `.github/workflows/scan.yml`

**Interfaces:**
- Consumes: `edge_families.signals/xmom_signals`, `edge_winchance.chance`, `edge.json`.
- Produces: `notify.load_edge() -> dict|None`; `notify.valid_edge(e) -> bool` (has `eligible` list whose names are in `edge_families.VERSIONS`); `notify.edge_live(bars_by_sym, e, now) -> list[dict]` (only signals on the last *closed* bar of each version's tf, with `win_chance, chance_source, chance_n, expected_r`); `NOTICE` constant (exact copy from Global Constraints).
- Remove the backtest/contest/A_strict routes from `allowed_strategies`; alerts come only from `edge_live` for eligible versions not `journal.killed(j, "e:"+name)`; journal strategy id `"e:"+name`. Every Telegram message ends with `NOTICE`. `latest.json` gains `"edge"` (brief) and `"edge_signals"`.
- scan.yml: copy `edge.json` from data branch; run `test_edge_*.py`.
- [ ] **Step 1: Failing tests:** `test_no_edge_no_alerts`; `test_malformed_edge_no_alerts_scan_ok`; `test_killed_version_silenced`; `test_only_closed_bar`; `test_message_has_notice_and_chance` ("Win chance 58% (model, 412 past trades)").
- [ ] **Step 2–4.** **Step 5:** commit "notify: edge search is the only alert route".

### Task 8: Public site (`docs/index.html`)

**Files:** Modify `docs/index.html`

- Edge Search card in Track Record: version table (name, trades, win rate, avg R, worst run, candidate ✓/✗), forwarded versions' final stats and checks, calibration chart (predicted vs real per band, SVG, with n per band) for eligible versions; "No verdict yet" state when `edge` missing.
- Signal cards from `edge_signals` show win chance + source + n, timeframe, strategy name.
- Footer and a line above Today's Setups with `NOTICE` text; confirm no referral links (`grep -i "verticalprop\|/r/PLUTO" docs/` empty).
- [ ] **Step 1:** Render with fixture `latest.json` (pass, fail, missing) in the cloud browser; check all three states and mobile width 390px.
- [ ] **Step 2:** commit "site: edge search card and public notice".

### Task 9: Run, review, report

- [ ] Push; dispatch `edge.yml` stage `pick`; inspect `edge.json` forwarded list.
- [ ] Dispatch stage `final` once; read verdict.
- [ ] Fresh reviewer on the whole change (strict review of leakage and the final lock).
- [ ] Verify live site renders the real data; report pass/fail honestly to the user.
