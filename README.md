# Prop Scout

A supply-and-demand setup scanner (Varis-style top-down: daily trend → 4H targets →
1H liquidity sweep → fresh 15m zone) that sends **strict** signals to Telegram and
shows every market on a website.

- **Strict signals:** score 7/8 or more **and** a 1H liquidity sweep. Nothing else is sent.
- **Runs on GitHub every 15 minutes**: `.github/workflows/scan.yml`
- **Website:** GitHub Pages from the `docs/` folder (reads `docs/latest.json`)
- **Tests run before every scan.** If one fails, nothing is sent.

It finds and reports only. It never places trades.

| File | What it does |
|---|---|
| `scanner.py` | The strategy in code. `python scanner.py GBPUSD` |
| `notify.py` | Sends new strict setups to Telegram |
| `explain_zones.py` | Shows why each zone was kept or rejected |
| `agent.py` | Ask questions in plain English (needs `FORTYTWO_API_KEY`) |
| `guard.py` | Optional Vertical Prop limits check (3% daily, 6% static) |
| `test_*.py` | Every bug found so far, as a test |

Secrets needed (Settings → Secrets and variables → Actions): `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`.
