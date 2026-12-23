"""
The website must size, price and list the same markets the scanner does.

Bug found 24 Dec 2026: the Risk desk knew 12 of the 28 markets. "Size it" on HBARUSD or LINKUSD
silently sized the trade as EURUSD, with EURUSD's contract size and cost.
"""

import re
from pathlib import Path

import costs
import scanner

DOCS = Path(__file__).parent / "docs"


def risk_markets():
    html = (DOCS / "risk" / "index.html").read_text()
    block = re.search(r"const MARKETS = \{(.*?)\};", html, re.S).group(1)
    return {m: (float(size), cost) for m, size, cost in re.findall(r'(\w+): \[([\d.]+), ("?[\d.]+"?)\]', block)}


def test_risk_desk_knows_every_scanned_market():
    assert set(risk_markets()) == set(scanner.MARKETS)


def test_risk_desk_costs_match_costs_py():
    for market, (_, cost) in risk_markets().items():
        if market in costs.PCT_COST:
            assert cost.startswith('"'), f"{market}: cost must be a share of the price"
            assert float(cost.strip('"')) == costs.PCT_COST[market], market
        else:
            assert float(cost) == costs.COST[market], market


def test_setups_page_names_every_scanned_market():
    html = (DOCS / "index.html").read_text()
    for const in ("CLASS", "NAME"):
        listed = re.search(rf"const {const} = \{{(.*?)\}};", html).group(1)
        assert set(re.findall(r"(\w+):\"", listed)) == set(scanner.MARKETS), const


def test_every_page_has_the_same_tabs():
    for page in ("", "agent", "ledger", "risk", "jobs"):
        html = (DOCS / page / "index.html").read_text()
        nav = re.search(r'<nav class="ps-nav".*?</nav>', html, re.S).group(0)
        assert re.findall(r">([A-Z]\w+)</a>", nav) == ["Setups", "Agent", "Results", "Risk", "Jobs"], page
        assert nav.count('aria-current="page"') == 1, page


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("All site tests passed.")
