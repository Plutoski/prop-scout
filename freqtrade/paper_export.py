"""Read the Freqtrade paper-trading database and write a small JSON for the website.
Usage: python freqtrade/paper_export.py <sqlite file> <out json>"""
import json
import sqlite3
import sys
from datetime import datetime, timezone


def main(db, out):
    rows = []
    try:
        con = sqlite3.connect(db)
        con.row_factory = sqlite3.Row
        for t in con.execute("SELECT pair, is_open, open_date, close_date, open_rate, close_rate, "
                             "close_profit, close_profit_abs, exit_reason, stop_loss, amount FROM trades ORDER BY open_date"):
            rows.append(dict(t))
    except sqlite3.Error as err:
        print(f"no paper trades yet ({err})")
    closed = [r for r in rows if not r["is_open"]]
    wins = [r for r in closed if (r["close_profit"] or 0) > 0]
    data = {"generated": datetime.now(timezone.utc).isoformat(timespec="minutes"),
            "strategy": "TrendLong55 (Freqtrade dry run, paper money)",
            "open": [r for r in rows if r["is_open"]], "closed": closed[-50:],
            "summary": {"closed": len(closed), "wins": len(wins),
                        "profit_usdt": round(sum(r["close_profit_abs"] or 0 for r in closed), 2),
                        "start_wallet_usdt": 10000}}
    with open(out, "w") as f:
        json.dump(data, f, indent=1, default=str)
    print(json.dumps(data["summary"]))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
