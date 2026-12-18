# Prop Scout and Job Scout

Two agents that run for free on GitHub Actions. Both find and report. Neither one acts for you:
Prop Scout never places trades, and Job Scout never applies for jobs.

## Prop Scout

A supply-and-demand setup scanner in the Varis top-down style: daily trend, 4-hour structure,
1-hour liquidity sweep, fresh 15-minute zone.

- **Strict alerts.** A setup is sent only if it scores 7/8 or more and the 1-hour liquidity sweep has happened.
- **Schedule.** `.github/workflows/scan.yml` runs at :07, :22, :37 and :52 past each hour. GitHub can start a run a few minutes late.
- **Website.** https://plutoski.github.io/prop-scout/ reads `docs/latest.json`.
- **Tests run before every scan.** If one fails, nothing is sent.
- **Gold and silver** use futures prices (GC=F, SI=F), which sit slightly above spot. Every alert says so.

The scan and the Telegram alerts use fixed rules in `scanner.py` and `notify.py`. They do not call an AI model.
The Fortytwo API is used only by `agent.py`, which you run on your own computer to ask questions in plain English.

| File | What it does |
|---|---|
| `scanner.py` | The strategy in code. `python scanner.py GBPUSD` |
| `notify.py` | Sends new strict setups to Telegram and writes the website data |
| `explain_zones.py` | Shows why each zone was kept or rejected |
| `agent.py` | Ask questions in plain English (needs `FORTYTWO_API_KEY`, runs locally) |
| `guard.py` | Optional Vertical Prop limits check (3% daily, 6% static) |
| `test_*.py` | Every bug found so far, as a test |

Secrets (Settings, then Secrets and variables, then Actions): `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`.

## Job Scout

Finds remote AI training, data annotation and generalist jobs open worldwide or to Nigeria, Africa or EMEA, in English.

- **Sources.** Remotive, RemoteOK, We Work Remotely and Himalayas. One broken board does not stop the others.
- **Schedule.** `.github/workflows/jobs.yml` runs every 6 hours.
- **Website.** https://plutoski.github.io/prop-scout/jobs/ reads `docs/jobs/jobs.json`.
- **Score out of 8.** Role fit 3, open worldwide 2, entry-level signs 1, freshness 2. Each job shows a one-line reason.
- **Your profile** is `jobs/job_profile.py`. Edit its word lists to change what it finds.
- **Tests** are in `jobs/test_jobs.py` and run before every scan.

No secrets are needed.

## Saving results

Both workflows save their results back to this repo. Each save retries up to 5 times, so the two
never overwrite each other and Prop Scout never loses its record of sent alerts.
