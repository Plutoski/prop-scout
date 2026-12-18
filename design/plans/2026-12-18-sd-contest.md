# Supply & Demand Contest Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Sam Seiden's Odds Enhancers as Strategy C, run a 24-version contest (A Varis, B Jaybe, C Seiden × 4 exits × 2 sessions), pick on Dec 2024–Dec 2026, judge the pick on untouched 2021–2024, and switch Telegram alerts on only if it passes.

**Architecture:** `seiden.py` is Strategy C (same shape as `jaybe.py`). `contest.py` replays all three strategies per market and period, turns each raw setup into the four shared exits, scores outcomes with `outcomes.py`, and merges parts into `contest.json` with the pick-and-judge rules. A GitHub workflow runs one job per market per period. `notify.py` and the site read `contest.json`.

**Tech Stack:** Python 3.12, pandas/numpy, existing `scanner.py`, `jaybe.py`, `outcomes.py`, `costs.py`, `history.py`, `backtest.py` helpers; GitHub Actions; static site in `docs/`.

**Spec:** `design/specs/2026-12-18-sd-contest-design.md`

## Global Constraints

- Win-rate goal: **55%**. Minimum trades: **100** in the picking period and in the test period.
- Picking period: **1 Dec 2024 – 10 Dec 2026** (was 15 Dec; changed so open trades can finish). Test period: **1 Jan 2021 – 30 Nov 2024**. Fetch from **1 Jan 2020** for warm-up.
- Pass checks (test period, all required): ≥100 trades; win rate ≥ 0.55; avg R > 0 in **2021–22** and in **2023–24**; avg R ≥ random-entry avg R **+ 0.05**; avg R > 0 with the best **5%** of trades removed; avg R > 0 with costs **× 1.5**.
- Seiden threshold: score **≥ 8 of 10**. Curve window: last **60** daily candles. Base: **1–6** candles.
- E3 stop buffer: **0.5 × 1H ATR(14)** beyond the zone's far edge. Session filter: **07:00–17:00 UTC**.
- Max **2** trades a day per version (`backtest.cap_per_day`). Results in R after costs.
- Markets: EURUSD, GBPUSD, AUDUSD, XAUUSD, BTCUSD, ETHUSD, SOLUSD, XRPUSD, BNBUSD, DOGEUSD, ADAUSD. No silver.
- Plans and specs live in `design/`, never `docs/` (that folder is the public website).

## Review Focus

1. A coin with no data for part of the test period (SOL starts Aug 2020): its part must still produce results for the days it has, not crash (Task 3 test `test_part_short_history`).
2. A version with zero trades in a period: merge must rank it last, never crash (Task 4 `test_merge_empty_version`).
3. E2/E1 target missing or on the wrong side of entry: the setup is dropped, not traded at a nonsense level (Task 3 `test_exit_target_wrong_side_dropped`).
4. Picking-period ties or no version reaching 55%: fallback pick is the best average with 100+ trades, and `win_rate_goal_met` is false (Task 4 `test_fallback_pick`).
5. Contest file missing or failed run: live alerts must keep today's behaviour (paused) rather than start sending (Task 6 `test_no_contest_keeps_alerts_paused`).

---

### Task 1: History for any date range

**Files:**
- Modify: `history.py`
- Test: `test_history.py` (new)

**Interfaces:**
- Produces: `history.frames(sym: str, years: float = YEARS, end: pd.Timestamp | None = None, start: pd.Timestamp | None = None) -> tuple[DataFrame, DataFrame, DataFrame]` — when `start` is given it overrides `years`.

- [ ] **Step 1: Write the failing test** `test_frames_uses_start` — patch `history._get` to record URLs and return None; call `frames("BTCUSD", start=pd.Timestamp("2020-01-01", tz="UTC"), end=pd.Timestamp("2020-03-10", tz="UTC"))`; assert URLs contain `BTCUSDT-15m-2020-01.zip`, `-2020-02.zip`, `-2020-03` and none from 2019. Same for `"EURUSD"`: assert FXCM URLs `/2020/1.csv.gz` … `/2020/11.csv.gz` present.
- [ ] **Step 2: Run** `python test_history.py` — expected FAIL (unexpected keyword `start`).
- [ ] **Step 3: Implement** the `start` parameter in `frames`.
- [ ] **Step 4: Run** `python test_history.py` — expected PASS.
- [ ] **Step 5: Commit** `git commit -m "history: frames for any start date"`.

### Task 2: Strategy C — Seiden Odds Enhancers

**Files:**
- Create: `seiden.py`
- Test: `test_seiden.py`

**Interfaces:**
- Consumes: `scanner.moves`, `scanner.swings`, `costs.cost(sym, price)`, `costs.stop_too_tight`.
- Produces:
  - `seiden.zones(m15) -> list[dict]` each `{"kind": "demand"|"supply", "proximal": float, "distal": float, "base_len": int, "strength": float, "visits": int, "formed": str}` (visits = times price returned without closing through; zones closed through are excluded).
  - `seiden.score(z: dict, trend_4h: str|None, curve_pos: float, room_r: float|None) -> dict` → `{"total": float, "parts": {...}}` with points exactly as the spec table.
  - `seiden.analyze(sym, d1, h1, m15) -> dict` → `{"symbol", "strategy": "C", "setups": [...], "reason"}`; each setup has `strategy="C"`, `direction`, `entry`=proximal, `stop`=distal ± cost, `target`=opposing zone's proximal (own target), `zone_far`=distal, `score`, `rr`.

- [ ] **Step 1: Write failing tests:**
  - `test_score_table`: strength 6.5, base_len 2, visits 0, trend aligned, curve 0.2 (demand), room 3.2 → total 10; strength 3.5, base_len 4, visits 1, ranging, curve 0.5, room 2.1 → 1+0.5+1+1+0.5+0.75 = 4.75.
  - `test_wrong_third_scores_zero_curve`: demand at curve 0.9 → curve part 0.
  - `test_zone_closed_through_is_dropped`: hand-built candles (use `tests/synth.py`) where price closes below a demand zone → zone absent.
  - `test_analyze_trades_only_8_plus`: monkeypatch `score` to return 7.5 then 8.0 → setups only for 8.0.
  - `test_setup_geometry_buy`: entry == proximal, stop < distal, target > entry.
- [ ] **Step 2: Run** `python test_seiden.py` — FAIL (module missing).
- [ ] **Step 3: Implement** `seiden.py`. Trend 4H = last two 4H swing highs/lows (HH+HL up, LH+LL down, else ranging). Curve position = (price − 60-day low) / (60-day high − 60-day low). Room = distance from entry to nearest opposing fresh zone ÷ risk.
- [ ] **Step 4: Run** `python test_seiden.py` — PASS.
- [ ] **Step 5: Commit** `git commit -m "Strategy C: Seiden Odds Enhancers"`.

### Task 3: Contest replay, shared exits, per-market part

**Files:**
- Create: `contest.py`
- Modify: `scanner.py` (add `zone_far` to setups), `jaybe.py` (add `zone_far`), `costs.py` (add `COST_MULT = 1.0` applied inside `cost`)
- Test: `test_contest.py`

**Interfaces:**
- Consumes: `scanner.analyze`, `jaybe.analyze`, `seiden.analyze`, `backtest.closed_before/utc/resolve_all/random_fakes/compact/cap_per_day`, `outcomes.resolve`.
- Produces:
  - `contest.VERSIONS: list[dict]` — 24 dicts `{"strategy": "A"|"B"|"C", "exit": "E1"|"E2"|"E3"|"E4", "session": "all"|"ldn_ny"}`; `contest.vname(v) -> "A/E1/all"`.
  - `contest.apply_exit(setup: dict, exit: str, ctx: dict) -> dict | None` (ctx has `atr1h`, `liq_above`, `liq_below`); E1 = setup as is; E2 = target nearest liquidity; E3 = stop `zone_far ∓ 0.5*atr1h`, target 1R; E4 = setup as is, scored with management `"jaybe"`. Returns None when the target is missing or not beyond entry, or the stop is too tight.
  - `contest.part(sym, d1, h1, m15, period: "pick"|"test") -> dict` → `{"symbol", "period", "versions": {vname: {"rows": compact, "rows_cost15": compact, "random": [compact × 20]}}}`.

- [ ] **Step 1: Write failing tests:**
  - `test_24_versions`: `len(VERSIONS) == 24` and names unique.
  - `test_e3_geometry`: buy setup entry 1.1000, zone_far 1.0990, atr1h 0.0010 → stop 1.0985, target 1.1015.
  - `test_exit_target_wrong_side_dropped`: E2 with `liq_above` below entry → None.
  - `test_session_filter`: setup created 03:00 UTC excluded from `ldn_ny`, kept in `all`.
  - `test_cost_mult`: `costs.COST_MULT = 1.5` raises `cost_in_r` by 1.5×; reset after.
  - `test_part_short_history`: frames with only 40 days → `part` returns a dict with all 24 versions (rows may be empty).
- [ ] **Step 2: Run** `python test_contest.py` — FAIL.
- [ ] **Step 3: Implement.** Replay steps like `backtest.replay`; per strategy keep the first time each zone produces a setup; build all exits from that raw setup; filter by period on `created`; resolve with `"jaybe"` management for E4, `"hold"` otherwise; random baseline 20 runs per version; cost×1.5 rows by re-resolving with `COST_MULT=1.5`.
- [ ] **Step 4: Run** `python test_contest.py` and all existing tests — PASS.
- [ ] **Step 5: Commit** `git commit -m "contest: replay, shared exits, per-market part"`.

### Task 4: Merge — pick on the picking period, judge on the test period

**Files:**
- Modify: `contest.py`
- Test: `test_contest.py`

**Interfaces:**
- Produces: `contest.merge(parts: list[dict]) -> dict` → `{"versions": {vname: {"pick": summary, "test": summary}}, "chosen": vname|None, "win_rate_goal_met": bool, "checks": {"trades": bool, "win_rate": bool, "both_halves": bool, "beats_random": bool, "without_top5": bool, "costs_x1_5": bool}, "passes": bool, "markets": [...]}`.

- [ ] **Step 1: Write failing tests** with hand-made compact rows:
  - `test_pick_highest_avg_with_55pct`: version X avg 0.2 win 0.6 (120 trades), Y avg 0.3 win 0.4 → chosen X, `win_rate_goal_met` True.
  - `test_fallback_pick`: none ≥ 55% → chosen = best avg with ≥100 trades, `win_rate_goal_met` False.
  - `test_each_check_can_fail`: six cases, each breaking exactly one check → `passes` False and only that check False.
  - `test_merge_empty_version`: a version with no rows → ranked last, no exception.
- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement** with `backtest.cap_per_day` then `outcomes.summarize`; halves split at 2023-01-01; top-5% = drop the highest 5% of R values.
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `git commit -m "contest: pick and judge"`.

### Task 5: GitHub workflow

**Files:**
- Create: `.github/workflows/contest.yml`

**Interfaces:**
- Consumes: `python -u contest.py part SYM PERIOD` writes `contest-SYM-PERIOD.json`; `python -u contest.py merge contest-*.json` writes `contest.json`.

- [ ] **Step 1:** Matrix = 11 markets × periods `[pick, test]`, `fail-fast: false`, timeout 170 min; job runs `test_seiden.py`, `test_contest.py` first; uploads artifact; merge job (`if: always()`) saves `contest.json` to the `data` branch with the same retry loop as `backtest.yml`.
- [ ] **Step 2:** Validate YAML (`python -c "import yaml; yaml.safe_load(open(...))"`) — no error.
- [ ] **Step 3: Commit** `git commit -m "contest workflow"`.

### Task 6: Live switch and website section

**Files:**
- Modify: `notify.py`, `.github/workflows/scan.yml` (copy `contest.json` from `data`), `docs/index.html`
- Test: `test_notify.py`

**Interfaces:**
- Consumes: `contest.json` (`passes`, `chosen`), `contest.apply_exit`, `seiden.analyze`.
- Produces: `notify.contest_live(results_by_sym, frames_by_sym, contest) -> list[(sym, setup)]`; latest.json key `"contest"` (versions table + chosen + checks).

- [ ] **Step 1: Write failing tests:**
  - `test_no_contest_keeps_alerts_paused`: no file → `allowed_strategies` unchanged from backtest result.
  - `test_passed_contest_alerts_chosen_version`: contest `{"passes": True, "chosen": "C/E3/ldn_ny"}` → allowed includes `"contest"` and only C/E3 setups found inside 07–17 UTC are picked.
- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement** in `notify.py`; site gets a "Contest" card: 24-row table (version, picking trades, win rate, avg R), chosen version, test-period stats, six checks with ✓/✗.
- [ ] **Step 4: Run** all tests — PASS; render the page with sample data (Playwright) at 1440 and 390 wide, no horizontal scroll, no page errors.
- [ ] **Step 5: Commit** `git commit -m "contest: live switch and website section"`.

### Task 7: Run and report

- [ ] **Step 1:** Push; dispatch `contest.yml`; wait for completion.
- [ ] **Step 2:** Read `contest.json`; check sample trades for impossible values (stops on the wrong side, R beyond ±20); check every market produced both periods.
- [ ] **Step 3:** Trigger one scan; confirm the site shows the Contest card and alerts state matches `passes`.
- [ ] **Step 4:** Report to the user: winner, picking vs test numbers, each check, what happens next.
