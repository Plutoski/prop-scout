// Instant Telegram replies for the Prop Scout bot (Vercel serverless function).
//
// Telegram calls this URL the moment you send the bot a message (a "webhook"). The reply goes
// back in the same response, so this function never needs the bot token. It only answers the
// owner's chat: the data branch holds a SHA-256 hash of the owner's chat ID (owner.json), and
// anything from another chat gets no reply. Numbers come from the latest scan (latest.json),
// the same data the website and the 15-minute scanner use. Paper only: it never trades.
//
// Same commands as tg_commands.py: /status /ask SYMBOL /open /closed /performance /help

const crypto = require("crypto");

const RAW = "https://raw.githubusercontent.com/Plutoski/prop-scout/data/";
const NOTICE = "Research tool, not financial advice. Past results don't guarantee future results. " +
  "Trading costs are estimates. You decide and place every trade.";
const HELP = "Prop Scout agent room (paper only):\n/status - alert route and last scan\n" +
  "/ask EURUSD - what the scanner sees on a market\n/open - paper trades waiting or open\n" +
  "/closed - last 10 finished paper trades\n/performance - results vs random twins\n/help - this list";
const NAMES = { A: "Strategy A (Varis)", B: "Strategy B (Jaybe FX)", c: "Contest winner" };
const ALIAS = { GOLD: "XAUUSD", SILVER: "XAGUSD", BTC: "BTCUSD", ETH: "ETHUSD", SOL: "SOLUSD", XRP: "XRPUSD",
  BNB: "BNBUSD", DOGE: "DOGEUSD", ADA: "ADAUSD", EU: "EURUSD", GU: "GBPUSD", AU: "AUDUSD" };

const fmtR = x => (x === null || x === undefined) ? "–" : `${x > 0 ? "+" : ""}${Number(x).toFixed(2)}R`;
const name = s => (s && s.startsWith("edge:")) ? "Edge " + s.slice(5) : (NAMES[s] || s);
const live = r => ["pending", "open"].includes(r.swift_status || r.status);
const pct = x => `${Math.round(x * 100)}%`;

function perfLine(label, rs, twins) {
  rs = rs.filter(x => x !== null && x !== undefined);
  twins = twins.filter(x => x !== null && x !== undefined);
  if (!rs.length) return `${label}: no finished trades yet`;
  const sum = rs.reduce((a, b) => a + b, 0);
  let line = `${label}: ${rs.length} trades, ${pct(rs.filter(x => x > 0).length / rs.length)} wins, ` +
    `avg ${fmtR(sum / rs.length)}, total ${fmtR(sum)}`;
  if (twins.length) line += ` | random twins avg ${fmtR(twins.reduce((a, b) => a + b, 0) / twins.length)}`;
  return line;
}

function answer(text, d) {
  const parts = String(text || "").trim().split(/\s+/);
  if (!parts[0] || !parts[0].startsWith("/")) return null;
  const cmd = parts[0].split("@")[0].toLowerCase();
  const res = d.results || [], led = d.ledger || [];
  if (cmd === "/help" || cmd === "/start") return HELP;
  if (cmd === "/status") {
    const when = String(d.scanned_at || "?").replace("T", " ").slice(0, 16);
    const route = (d.alerts_from || []).join(", ") || "none (alerts off)";
    return `Last scan: ${when} UTC\nMarkets live: ${res.filter(r => !r.error).length} of ${res.length}\n` +
      `Telegram alerts from: ${route}\nWhy: ${d.alerts_why || ""}\n\n${NOTICE}`;
  }
  if (cmd === "/ask") {
    if (parts.length < 2) return "Send /ask and a market, e.g. /ask EURUSD";
    let sym = parts[1].toUpperCase().replace("/", "");
    sym = ALIAS[sym] || sym;
    const r = res.find(x => x.symbol === sym);
    if (!r) return `I don't scan ${parts[1]}. Markets: ${res.map(x => x.symbol).join(", ")}`;
    if (r.error) return `${sym}: ${r.error}`;
    const lines = [`${sym} at ${r.price} (data ${r.as_of})`,
      `Daily trend: ${r.daily_trend}; 1H sweep: ${r["1h_sweep"] || "none"}`];
    if ((r.setups || []).length) {
      r.setups.slice(0, 3).forEach(s => lines.push(
        `A: ${s.direction} entry ${s.entry_zone ? s.entry_zone.join(" - ") : s.entry} stop ${s.stop} TP1 ${s.tp1 ?? "–"} ` +
        `TP2 ${s.target} (score ${s.score}/8, 48h limit). Why: ${s.why || ""}`));
    } else {
      lines.push(`A: no setup. ${r.zones_dropped || "Nothing passes the rules right now."}`);
    }
    const b = (d.jaybe || []).find(x => x.symbol === sym);
    if (b && (b.setups || []).length) {
      const s = b.setups[0];
      lines.push(`B: ${s.direction} entry ${s.entry} stop ${s.stop} TP1 ${s.tp1 ?? "–"} TP2 ${s.target}`);
    } else if (b) {
      lines.push(`B: step ${b.step} of 8. ${b.reason || ""}`);
    }
    (d.edge_signals || []).filter(s => s.symbol === sym).forEach(s => lines.push(
      `Edge ${s.version}: ${s.direction} about ${s.entry}, stop ${s.stop}, win chance ${pct(s.win_chance)} ` +
      `(${pct(s.win_low)}-${pct(s.win_high)}, ${s.chance_n} past trades)`));
    lines.push(`From the scan at ${String(d.scanned_at || "").replace("T", " ").slice(0, 16)} UTC. ` +
      "A and B are tracked only (they have not passed the tests). " + NOTICE);
    return lines.join("\n");
  }
  if (cmd === "/open") {
    const es = led.filter(live);
    if (!es.length) return "No paper trades waiting or open.";
    return [`${es.length} paper trades waiting or open:`].concat(es.slice(0, 15).map(e =>
      `${name(e.strategy)} ${e.direction} ${e.symbol}` +
      (e.entry !== null && e.entry !== undefined ? ` entry ${e.entry} stop ${e.stop}` : "") +
      ` (${e.swift_status || e.status})`)).join("\n");
  }
  if (cmd === "/closed") {
    const es = led.filter(e => e.r_swift !== null && e.r_swift !== undefined)
      .sort((a, b) => String(b.closed_at || b.created).localeCompare(String(a.closed_at || a.created))).slice(0, 10);
    if (!es.length) return "No finished paper trades yet.";
    return "Last finished paper trades (TP1/TP2/48h rules, after est. costs):\n" + es.map(e =>
      `${name(e.strategy)} ${e.direction} ${e.symbol}: ${fmtR(e.r_swift)} (random twin ${fmtR(e.r_twin)})`).join("\n");
  }
  if (cmd === "/performance") {
    const lines = ["Paper results since tracking began (after est. costs):"];
    const strategies = [...new Set(led.map(e => e.strategy))];
    strategies.forEach(k => {
      const es = led.filter(e => e.strategy === k);
      lines.push(perfLine(name(k), es.map(e => e.r_swift), es.map(e => e.r_twin)));
    });
    lines.push("Full ledger: https://prop-scout-docs.vercel.app/ledger/");
    return lines.join("\n");
  }
  return "Unknown command. " + HELP;
}

async function getJson(file) {
  const r = await fetch(RAW + file + "?t=" + Date.now(), { cache: "no-store" });
  if (!r.ok) throw new Error(`${file}: HTTP ${r.status}`);
  return r.json();
}

const sha256 = s => crypto.createHash("sha256").update(String(s)).digest("hex");

async function handler(req, res) {
  if (req.method !== "POST") { res.status(200).send("Prop Scout Telegram webhook"); return; }
  try {
    const update = typeof req.body === "string" ? JSON.parse(req.body) : (req.body || {});
    const msg = update.message || {};
    const chatId = msg.chat && msg.chat.id;
    if (chatId === undefined) { res.status(200).json({}); return; }
    const owner = await getJson("owner.json");
    if (!owner.chat_sha256 || sha256(chatId) !== owner.chat_sha256) { res.status(200).json({}); return; }
    const parts = String(msg.text || "").trim().split(/\s+/);
    if (!parts[0] || !parts[0].startsWith("/")) { res.status(200).json({}); return; }
    let text;
    try {
      text = answer(msg.text, await getJson("latest.json"));
    } catch (err) {
      text = "Sorry, I couldn't read the latest scan right now. Try again in a minute.";
    }
    if (!text) { res.status(200).json({}); return; }
    res.status(200).json({ method: "sendMessage", chat_id: chatId, text: text.slice(0, 4000) });
  } catch (err) {
    res.status(200).json({});        // never make Telegram retry forever
  }
}

module.exports = handler;
module.exports.answer = answer;
module.exports.sha256 = sha256;
