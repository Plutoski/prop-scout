"""
agent.py - your setup scout. Ask it a question in plain English:

    python agent.py
    python agent.py "Any good gold setups right now?"
    python agent.py "Compare GBPUSD and EURUSD for me"

It finds and reports. It never places trades: you decide and execute every trade.
"""
import json, os, sys
from openai import OpenAI
import scanner
import guard

client = OpenAI(
    base_url="https://api.fortytwo.network/v1",
    api_key=os.environ["FORTYTWO_API_KEY"],
)
MODEL = "deepseek/deepseek-v4.1-flash-1017"

SYSTEM = """You are a setup scout for a prop-firm trader who trades supply and demand
the Varis way: daily trend for direction, 4H structure for targets, a 1H liquidity
sweep, and a fresh 15m zone for entry. You find and report. The trader decides and
places every trade himself.

Rules:
- Use scan_market for every market the question is about. If the question is general
  ("best setups right now"), scan all of: EURUSD, GBPUSD, AUDUSD, XAUUSD, XAGUSD,
  BTCUSD, ETHUSD, SOLUSD, XRPUSD, BNBUSD, DOGEUSD, ADAUSD,
  LTCUSD, LINKUSD, AVAXUSD, DOTUSD, BCHUSD, TRXUSD, XLMUSD, ATOMUSD, ETCUSD, FILUSD, HBARUSD, NEARUSD, TONUSD, SUIUSD, UNIUSD, APTUSD, ARBUSD.
- Every price, level, score and ratio you write must come from a tool result.
  Never estimate, round into new levels, or invent a setup.
- If a tool returns an error or STALE DATA for a market, say so for that market in
  one line and do not guess what it would show.
- Rank setups by score (out of 8), then by how close they are to price.
- For each setup give: market, direction, entry, stop, target, RR, score/8,
  the one-line "why", and the time of the data.
- If nothing passes the rules, say so plainly. "No trade" is a valid answer.
  To explain why, quote the scan's "zones_dropped" sentence. Never give a reason
  of your own, and never call data or a sweep "stale" unless the tool says STALE.
- Gold and silver prices are futures prices, slightly above the spot price on the
  trader's platform. Mention this when you report them.
- Prop account (Vertical Prop: 3% daily loss, 6% static max drawdown, no news ban):
  call check_account once at the start of every answer about setups or trades, and
  put its status and "biggest loss allowed now" on the first line. If it returns
  STOP, say no new trades today and list no setups. If it returns a warning about
  old balances, repeat it. If it returns an error (account not set up), he has
  chosen not to use the guard: skip the account line entirely, do not mention
  setup, and just answer.
- When he names a risk for a trade (e.g. "0.5% on the GBPUSD sell"), call
  check_account with that risk_pct and report OK / WARN / BLOCK with its message.
  Never suggest a risk size yourself: he decides, the guard checks.
- Do not tell the trader what to do with his money. Report what his rules found.
- Keep it short: a ranked list, then one line on anything he should watch."""

# ---- TOOLS ----
def scan_market(symbol):
    return scanner.scan(symbol)


def check_account(risk_pct=None):
    return guard.check(guard.load(), risk_pct)


def risk_reward(entry, stop, target):
    risk = abs(entry - stop)
    reward = abs(target - entry)
    if risk == 0:
        return {"error": "Stop equals entry, so risk is zero. Move the stop."}
    return {"risk": round(risk, 5), "reward": round(reward, 5),
            "rr": round(reward / risk, 2)}


TOOLS = [
  {"type": "function", "function": {
    "name": "scan_market",
    "description": (
        "Run the trader's full top-down supply-and-demand scan on ONE market: daily "
        "trend, 4H swing targets, last 1H liquidity sweep, fresh 15m zones, and up to "
        "3 setups that pass his rules, each scored out of 8 with a one-line why. "
        "Use it before saying anything about a market. It takes 5-10 seconds. "
        "symbol is one of EURUSD, GBPUSD, AUDUSD, XAUUSD, XAGUSD, BTCUSD, ETHUSD, SOLUSD, XRPUSD, BNBUSD, DOGEUSD, ADAUSD, "
        "LTCUSD, LINKUSD, AVAXUSD, DOTUSD, BCHUSD, TRXUSD, XLMUSD, ATOMUSD, ETCUSD, FILUSD, HBARUSD, NEARUSD, TONUSD, SUIUSD, UNIUSD, APTUSD, ARBUSD "
        "(no slash). An empty 'setups' list means nothing passes his rules right now. "
        "An 'error' saying STALE DATA means the price feed is behind: report it, "
        "don't guess."),
    "parameters": {"type": "object",
      "properties": {"symbol": {"type": "string"}},
      "required": ["symbol"]}}},
  {"type": "function", "function": {
    "name": "check_account",
    "description": (
        "Check the trader's prop account against Vertical Prop's rules (3% daily loss, "
        "6% static max drawdown). Without risk_pct it returns his room left today and "
        "overall, and the biggest loss he can take now. With risk_pct (the % of the "
        "account HE chose to risk on one trade, e.g. 0.5) it returns status OK, WARN "
        "(uses over half his room) or BLOCK (a full loss would break a limit). "
        "Status STOP means a limit is already hit. Never invent a risk_pct."),
    "parameters": {"type": "object",
      "properties": {"risk_pct": {"type": "number"}},
      "required": []}}},
  {"type": "function", "function": {
    "name": "risk_reward",
    "description": "Calculate risk, reward and the risk/reward ratio of a trade "
                   "from its entry, stop loss and target prices. Use it when the "
                   "trader gives his own levels.",
    "parameters": {"type": "object",
      "properties": {"entry": {"type": "number"},
                     "stop": {"type": "number"},
                     "target": {"type": "number"}},
      "required": ["entry", "stop", "target"]}}},
]
REGISTRY = {"scan_market": scan_market, "check_account": check_account,
            "risk_reward": risk_reward}


# ---- THE LOOP (page 2 of the guide) ----
def run(goal, max_steps=15):
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": goal}]
    for step in range(max_steps):                         # step limit
        resp = client.chat.completions.create(
            model=MODEL, messages=messages, tools=TOOLS)  # tools on every request
        msg = resp.choices[0].message
        messages.append(msg)
        if not msg.tool_calls:                            # done signal
            return msg.content
        for call in msg.tool_calls:
            name = call.function.name
            print("STEP", step, "->", name, call.function.arguments)   # trace
            try:
                args = json.loads(call.function.arguments)
                result = REGISTRY[name](**args)
            except Exception as e:                        # errors go back in
                result = {"error": f"{e}. Fix the arguments and retry."}
            if isinstance(result, dict) and "error" in result:
                short = result["error"]
            elif isinstance(result, dict) and "status" in result:
                short = f"{result['status']}: {result['message']}"
            elif isinstance(result, dict) and "setups" in result:
                short = (f"{result['symbol']} {result['price']}, trend {result['daily_trend']}, "
                         f"{len(result['setups'])} setups")
            else:
                short = result
            print("      result:", short)
            messages.append({"role": "tool", "tool_call_id": call.id,
                             "content": json.dumps(result, default=str)})
    return "Stopped: hit the step limit"


if __name__ == "__main__":
    question = " ".join(sys.argv[1:]) or \
        "Scan all my markets and give me the best setups right now, best first."
    print("QUESTION:", question, "\n")
    print("\nANSWER:\n" + run(question))
