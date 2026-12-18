# Prop Scout and Job Scout

**Live site:** https://prop-scout-docs.vercel.app/ (Job Scout: https://prop-scout-docs.vercel.app/jobs/).
Backup address: https://plutoski.github.io/prop-scout/

Two agents that run for free on GitHub Actions. Both find and report. Neither one acts for you:
Prop Scout never places trades, and Job Scout never applies for jobs.

## Prop Scout

Two supply-and-demand strategies run side by side on every scan:

- **Strategy A (your Varis rules, `scanner.py`):** daily trend, 4-hour structure, 1-hour liquidity
  sweep, fresh 15-minute zone. Strict = score 7/8 or more with a 1-hour sweep.
- **Strategy B (Jaybe FX, "Demand & Supply Made Easy", `jaybe.py`):** 1-hour trend and break of
  structure, A+ zone (impulsive move + fair value gap + break), wait for the tap, 15-minute market
  structure shift with its own fair value gap and liquidity sweep, limit order on the gap, target the
  15-minute high/low. Forex stops capped at 15 pips.

How we find out which one, if any, works (kocer, "How to Use AI to Win at Trading"):

- **Costs first.** `costs.py` holds the spread per market (estimates until you add Vertical Prop's).
  Risk/reward is shown after costs, and stops smaller than 3x the cost are rejected.
- **Backtest.** `backtest.py` replays both strategies over the last ~60 days of 15-minute data, one
  candle at a time, so they only ever see closed candles (`test_backtest.py` checks this). Results are
  compared with two dumb baselines: random direction with the same stop/target sizes, and a daily trend
  rule. Max 2 trades a day. Days from 16 Dec 2026 are reported separately because they were used while
  building the scanner. Runs every Sunday (`.github/workflows/backtest.yml`) or by hand.
- **Alert gate.** Telegram alerts only come from a strategy that beat both baselines after costs with
  at least 30 fair trades (`backtest.json` → `alerts_from`). If none does, alerts pause and you get a
  Telegram message saying so.
- **Live paper tracking.** `journal.py` writes down every setup from both strategies and scores it on
  later candles with the same rules as the backtest (`outcomes.py`).
- **Kill switch, set on day one.** After 30 finished live alerts, if a strategy's average result after
  costs is below zero, its alerts stop until the rules are reviewed.

Schedule: `.github/workflows/scan.yml` runs at :07, :22, :37 and :52 past each hour, started by a
cron-job.org timer (GitHub's own schedule is the backup).

The scan and the alerts use plain rules. They do not call an AI model. The Fortytwo API is used only by
`agent.py`, which you run on your own computer to ask questions in plain English.

| File | What it does |
|---|---|
| `scanner.py` | Strategy A. `python scanner.py GBPUSD` |
| `jaybe.py` | Strategy B |
| `costs.py` | Spread per market (estimates) |
| `outcomes.py` | Scores a setup on later candles (shared by backtest and journal) |
| `backtest.py` | Walk-forward backtest with baselines |
| `journal.py` | Live paper tracking and the kill switch |
| `notify.py` | Runs both strategies, tracks them, sends allowed alerts to Telegram |
| `explain_zones.py` | Shows why each Strategy A zone was kept or rejected |
| `agent.py` | Ask questions in plain English (needs `FORTYTWO_API_KEY`, runs locally) |
| `guard.py` | Optional Vertical Prop limits check (3% daily, 6% static) |
| `test_*.py` | Every bug found so far, as a test |

Secrets (Settings, then Secrets and variables, then Actions): `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`.

### Edge Search (the only route to Telegram alerts)

20 strategy versions with published evidence behind them (trend following on 1h/4h/1d, crypto
buy-only trend, crypto momentum, and an RSI(2) mean-reversion control), fixed before any result
was seen (`edge_families.py`, plan in `design/plans/2026-12-18-edge-search.md`, evidence in
`reports/Evidence based trading edges.md`). Picked on 2021-2026 with luck checks (daily t-stat,
Deflated Sharpe counting all 82 versions ever tried, PBO overfitting check), then judged once on
the untouched years before 2021 (`edge_run.py`, workflow `edge.yml`). The final stage is locked
to the exact picked rule code. Alerts come only from versions that pass, with a win chance shown
as a range (`edge_winchance.py`, `edge_live.py`).

Result of the 18 Dec 2026 run: no version passed picking (PBO 41%), so nothing was sent to the
final test, the pre-2021 years are still untouched, and alerts stay off.

Research tool, not financial advice. Past results don't guarantee future results. Trading costs
are estimates. You decide and place every trade.

## Job Scout

Finds remote AI training, data annotation and generalist jobs open worldwide or to Nigeria, Africa or EMEA, in English.

- **Sources.** Remotive, RemoteOK, We Work Remotely and Himalayas. One broken board does not stop the others.
- **Schedule.** `.github/workflows/jobs.yml` runs every 6 hours.
- **Website.** https://prop-scout-docs.vercel.app/jobs/ (backup: https://plutoski.github.io/prop-scout/jobs/) reads `jobs.json` from the `data` branch.
- **Score out of 8.** Role fit 3, open worldwide 2, entry-level signs 1, freshness 2. Each job shows a one-line reason.
- **Your profile** is `jobs/job_profile.py`. Edit its word lists to change what it finds.
- **Tests** are in `jobs/test_jobs.py` and run before every scan.

No secrets are needed.

## Saving results

The workflows save their results to the `data` branch (`latest.json`, `sent.json`, `journal.json`,
`backtest.json`, `jobs.json`, `seen.json`), not to `main`. Each save retries up to 5 times, so the two never overwrite each other
and Prop Scout never loses its record of sent alerts.

Keeping data off `main` matters for Vercel: its free plan allows 100 deployments a day, and a
scan every 15 minutes would use them all. Vercel deploys only `main` (the website code) and never
`data` (see `docs/vercel.json` on each branch). The website reads the data through `/data/...`,
which Vercel fetches from the `data` branch.
