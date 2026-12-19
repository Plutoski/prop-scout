"""
costs.py - what one trade costs, per market, in price units.

These are ESTIMATES of a typical prop-firm spread plus commission, not Vertical Prop's
real numbers. Replace them with the spreads you see on your platform and rerun the
backtest. Every report says "estimated costs" until you do.

Why it matters (kocer guide, section 04): a 1.3-pip stop with a 1-pip spread loses most
of its edge to costs. The break-even hit rate is (L + c) / (W + L).
"""

COSTS_ARE_ESTIMATES = True

# round-trip cost per trade, in price units (spread + commission, estimated)
COST = {
    "EURUSD": 0.00010,   # 1.0 pip
    "GBPUSD": 0.00014,   # 1.4 pips
    "AUDUSD": 0.00012,   # 1.2 pips
    "XAUUSD": 0.35,      # 35 cents
    "XAGUSD": 0.035,     # 3.5 cents
    "BTCUSD": 30.0,
    "ETHUSD": 2.5,
}

# Smaller coins: cost as a share of the price (spread + commission, estimated), because
# their prices are too far apart for one fixed number. 0.08% round trip.
PCT_COST = {"SOLUSD": 0.0008, "XRPUSD": 0.0008, "BNBUSD": 0.0008,
            "DOGEUSD": 0.0008, "ADAUSD": 0.0008,
            # added 19 Dec 2026: larger coins 0.10%, mid-size 0.12% (estimates, wider spreads)
            "LTCUSD": 0.001, "LINKUSD": 0.001, "AVAXUSD": 0.001, "DOTUSD": 0.001, "BCHUSD": 0.001, "TRXUSD": 0.001, "XLMUSD": 0.001, "ATOMUSD": 0.0012, "ETCUSD": 0.0012, "FILUSD": 0.0012, "HBARUSD": 0.0012, "NEARUSD": 0.0012, "TONUSD": 0.0012, "SUIUSD": 0.0012, "UNIUSD": 0.0012, "APTUSD": 0.0012, "ARBUSD": 0.0012}

# one pip, for the forex stop cap (Jaybe: max 15-pip stop loss)
PIP = {"EURUSD": 0.0001, "GBPUSD": 0.0001, "AUDUSD": 0.0001}
FOREX = tuple(PIP)

# A stop must be at least this many times the cost, or the trade is mostly fees.
MIN_STOP_X_COST = 3.0

# Stress test: the contest re-scores with costs 1.5x higher. Always 1.0 in live use.
COST_MULT = 1.0


def cost(symbol, price=None):
    """Round-trip cost in price units. Coins in PCT_COST need the trade's price."""
    if symbol in PCT_COST:
        if price is None:
            raise ValueError(f"{symbol}: cost depends on the price")
        return PCT_COST[symbol] * abs(price) * COST_MULT
    return COST[symbol] * COST_MULT


def cost_in_r(symbol, entry, stop):
    """The cost of one trade as a fraction of the risk (1R)."""
    risk = abs(entry - stop)
    return cost(symbol, entry) / risk if risk else float("inf")


def rr_after_costs(symbol, entry, stop, target):
    """Reward-to-risk once costs are paid: (reward - cost) / (risk + cost)."""
    c = cost(symbol, entry)
    risk, reward = abs(entry - stop), abs(target - entry)
    return (reward - c) / (risk + c) if risk + c else 0.0


def break_even_hit_rate(symbol, entry, stop, target):
    """p = (L + c) / (W + L), in price units."""
    c = cost(symbol, entry)
    risk, reward = abs(entry - stop), abs(target - entry)
    return (risk + c) / (reward + risk) if reward + risk else 1.0


def stop_too_tight(symbol, entry, stop):
    return abs(entry - stop) < MIN_STOP_X_COST * cost(symbol, entry)
