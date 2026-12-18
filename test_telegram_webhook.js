// Run: node test_telegram_webhook.js   (no dependencies)
const assert = require("assert");
const h = require("./docs/api/telegram.js");

const D = {
  scanned_at: "2026-12-18T15:09:18+00:00", alerts_from: [], alerts_why: "nothing passed",
  results: [{ symbol: "EURUSD", price: 1.07, as_of: "x", daily_trend: "down", setups: [], zones_dropped: "1 too far from price" },
            { symbol: "XAUUSD", price: 3660, as_of: "x", daily_trend: "down", setups: [{ direction: "SELL", entry: 3684.7, entry_zone: [3684.7, 3693.8], stop: 3694.71, tp1: 3674.69, target: 3653.9, score: 5, why: "w" }] },
            { symbol: "GBPUSD", error: "GBPUSD: STALE DATA" }],
  jaybe: [{ symbol: "EURUSD", step: 5, reason: "waiting", setups: [] }],
  ledger: [{ strategy: "A", symbol: "EURUSD", direction: "BUY", entry: 1.1, stop: 1.099, status: "loss", swift_status: "loss", r_swift: -1.1, r_twin: 0.4, created: "2026-12-18" },
           { strategy: "A", symbol: "BTCUSD", direction: "SELL", entry: 1, stop: 2, status: "pending", r_swift: null, r_twin: null, created: "2026-12-18" },
           { strategy: "A", symbol: "SOLUSD", direction: "SELL", entry: 1, stop: 2, status: "cancelled", swift_status: "cancelled", r_swift: null, created: "2026-12-17" }]
};

assert.ok(h.answer("/status", D).startsWith("Last scan: 2026-12-18 15:09 UTC\nMarkets live: 2 of 3"));
assert.ok(h.answer("/status", D).includes("not financial advice"));
assert.ok(h.answer("/ask eurusd", D).includes("1 too far from price"));
assert.ok(h.answer("/ask gold", D).includes("3684.7 - 3693.8") && h.answer("/ask gold", D).includes("TP1 3674.69"));
assert.ok(h.answer("/ask GBPUSD", D).includes("STALE"));
assert.ok(h.answer("/ask TSLA", D).includes("don't scan"));
const open = h.answer("/open", D);
assert.ok(open.includes("BTCUSD") && !open.includes("SOLUSD"), "cancelled is not open");
assert.ok(h.answer("/closed", D).includes("-1.10R") && h.answer("/closed", D).includes("+0.40R"));
assert.ok(h.answer("/performance", D).includes("random twins avg +0.40R"));
assert.strictEqual(h.answer("hello", D), null);
assert.ok(h.answer("/nope", D).startsWith("Unknown command"));
assert.strictEqual(h.sha256(123), require("crypto").createHash("sha256").update("123").digest("hex"));

// the handler ignores other chats and answers the owner, without any token
(async () => {
  const realFetch = global.fetch;
  global.fetch = async url => ({ ok: true, json: async () => url.includes("owner.json") ? { chat_sha256: h.sha256(42) } : D });
  const call = async body => { let out; await h({ method: "POST", body }, { status: () => ({ json: j => { out = j; }, send: () => {} }) }); return out; };
  try {
    assert.deepStrictEqual(await call({ message: { chat: { id: 7 }, text: "/status" } }), {});
    const r = await call({ message: { chat: { id: 42 }, text: "/status" } });
    assert.strictEqual(r.method, "sendMessage"); assert.strictEqual(r.chat_id, 42);
    assert.deepStrictEqual(await call({ message: { chat: { id: 42 }, text: "hi" } }), {});
  } finally { global.fetch = realFetch; }
  console.log("telegram.js: all tests passed");
})();
