"""
guard.py - your prop account guardrails (Vertical Prop: 3% daily loss, 6% static max drawdown).

    python guard.py setup      answer 3 questions (do this once, then whenever balances change)
    python guard.py            show how much room you have left today and overall
    python guard.py 0.5        check a trade risking 0.5% of the account

It never decides your risk. You choose it; the guard checks it against your limits.
"""
import json, os, sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "account.json")

RULES = {
    "firm": "Vertical Prop",
    "daily_loss_pct": 3.0,        # % of account size, measured from today's starting balance
    "max_drawdown_pct": 6.0,      # % of account size
    "max_drawdown_type": "static",  # measured from the starting account size, never moves
    "news_ban": False,            # the firm does not ban trading around news
}


def load():
    if not os.path.exists(CONFIG):
        return None
    with open(CONFIG) as f:
        return json.load(f)


def check(cfg, risk_pct=None, today=None):
    """Pure calculation, no files: easy to test. Returns a dict the agent can read."""
    if not cfg or not all(cfg.get(k) for k in ("account_size", "day_start_balance", "current_balance")):
        return {"error": "Account not set up. Run: python guard.py setup"}
    size = float(cfg["account_size"])
    day_start = float(cfg["day_start_balance"])
    now_bal = float(cfg["current_balance"])

    daily_floor = day_start - RULES["daily_loss_pct"] / 100 * size
    overall_floor = size * (1 - RULES["max_drawdown_pct"] / 100)     # static
    room_today = now_bal - daily_floor
    room_total = now_bal - overall_floor
    room = min(room_today, room_total)
    binding = "daily loss limit" if room_today <= room_total else "max drawdown"

    out = {
        "firm": RULES["firm"],
        "account_size": size,
        "current_balance": now_bal,
        "daily_floor": round(daily_floor, 2),
        "overall_floor": round(overall_floor, 2),
        "room_today": round(room_today, 2),
        "room_overall": round(room_total, 2),
        "biggest_loss_allowed_now": round(max(room, 0), 2),
        "biggest_loss_allowed_pct": round(max(room, 0) / size * 100, 2),
        "closest_limit": binding,
        "news_rule": "no news ban at this firm (watch red-folder news yourself)",
    }

    today = today or datetime.now(timezone.utc).date().isoformat()
    if cfg.get("updated") != today:
        out["warning"] = (f"Balances were last updated on {cfg.get('updated', 'unknown')}, "
                          f"not today. Run: python guard.py setup")

    if room <= 0:
        out["status"] = "STOP"
        out["message"] = (f"Your {binding} is already reached or passed. "
                          f"No new trades until it resets.")
        return out

    if risk_pct is not None:
        risk_usd = float(risk_pct) / 100 * size
        out["planned_risk_pct"] = float(risk_pct)
        out["planned_risk_usd"] = round(risk_usd, 2)
        if risk_usd >= room:
            out["status"] = "BLOCK"
            out["message"] = (f"A full loss of ${risk_usd:,.2f} would break your {binding} "
                              f"(room left: ${room:,.2f}). This trade breaks your rules.")
        elif risk_usd > 0.5 * room:
            out["status"] = "WARN"
            out["message"] = (f"A full loss of ${risk_usd:,.2f} would use "
                              f"{risk_usd / room:.0%} of your remaining room "
                              f"(${room:,.2f} before the {binding}).")
        else:
            out["status"] = "OK"
            out["message"] = (f"A full loss of ${risk_usd:,.2f} leaves ${room - risk_usd:,.2f} "
                              f"before the {binding}.")
    else:
        out["status"] = "OK"
        out["message"] = f"${room:,.2f} of room left before the {binding}."
    return out


def setup():
    print("Read these from your Vertical Prop dashboard. Numbers only, e.g. 10000\n")
    cfg = {}
    for key, question in [("account_size", "Account size (starting balance): "),
                          ("day_start_balance", "Today's starting balance: "),
                          ("current_balance", "Current balance: ")]:
        while True:
            raw = input(question).replace(",", "").replace("$", "").strip()
            try:
                cfg[key] = float(raw)
                break
            except ValueError:
                print("   Please type a number, like 10000")
    cfg["updated"] = datetime.now(timezone.utc).date().isoformat()
    with open(CONFIG, "w") as f:
        json.dump(cfg, f, indent=2)
    print("\nSaved.\n")


def show(r):
    if "error" in r:
        print(r["error"])
        return
    print(f"{r['firm']}  |  balance ${r['current_balance']:,.2f} of ${r['account_size']:,.2f}")
    print(f"  Daily floor   : ${r['daily_floor']:,.2f}   (room today:   ${r['room_today']:,.2f})")
    print(f"  Overall floor : ${r['overall_floor']:,.2f}   (room overall: ${r['room_overall']:,.2f})")
    print(f"  Biggest loss allowed now: ${r['biggest_loss_allowed_now']:,.2f} "
          f"({r['biggest_loss_allowed_pct']}% of account), closest limit: {r['closest_limit']}")
    print(f"\n  {r['status']}: {r['message']}")
    if r.get("warning"):
        print(f"  WARNING: {r['warning']}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "setup":
        setup()
        show(check(load()))
    else:
        show(check(load(), float(args[0].rstrip("%")) if args else None))
