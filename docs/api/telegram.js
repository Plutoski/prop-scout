// Instant Telegram replies for the Prop Scout bot (Vercel serverless function).
//
// Telegram calls this URL the moment you send the bot a message (a "webhook"). The reply goes
// back in the same response, so this function never needs the bot token. It only answers the
// owner's chat: the data branch holds a SHA-256 hash of the owner's chat ID (owner.json), and
// anything from another chat gets no reply. Numbers come from the latest scan (latest.json),
// the same data the website and the 15-minute scanner use. Paper only: it never trades.
//
// Same commands as tg_commands.py: /status /ask SYMBOL /open /closed /performance /help
// plus the journal: /took ID why, /skip ID why, /result ID 1.5, /mine (my_journal.py).
//
// Saving a journal mark is the one thing this function can't do alone (it has no write
// access). It asks GitHub to run .github/workflows/my-journal.yml, which saves the mark as its
// own file on the data branch. That needs ONE Vercel environment variable, GH_JOURNAL_TOKEN:
// a fine-grained GitHub token for this repository only, with "Contents: Read and write".
// Without it, journal commands reply with how to set it up and nothing else changes.

const crypto = require("crypto");

const RAW = "https://raw.githubusercontent.com/Plutoski/prop-scout/data/";
const NOTICE = "Research tool, not financial advice. Past results don't guarantee future results. " +
  "Trading costs are estimates. You decide and place every trade.";
const HELP = "Prop Scout agent room (paper only):\n/status - alert route and last scan\n" +
  "/ask EURUSD - what the scanner sees on a market\n/open - paper trades waiting or open\n" +
  "/closed - last 10 finished paper trades\n/performance - results vs random twins\n" +
  "/took ID why - you took a journal setup\n/skip ID why - you skipped it\n" +
  "/result ID 1.5 - your real result in R (optional)\n/mine - your picks vs your skips\n/help - this list";
const REPO = "Plutoski/prop-scout";
const ID_RE = /^[0-9a-f]{6}$/;
const NAMES = { A: "Strategy A (Varis)", B: "Strategy B (Jaybe FX)", c: "Contest winner" };
const ALIAS = { GOLD: "XAUUSD", SILVER: "XAGUSD", BTC: "BTCUSD", ETH: "ETHUSD", SOL: "SOLUSD", XRP: "XRPUSD",
  BNB: "BNBUSD", DOGE: "DOGEUSD", ADA: "ADAUSD", LTC: "LTCUSD", LINK: "LINKUSD", AVAX: "AVAXUSD", DOT: "DOTUSD", BCH: "BCHUSD", TRX: "TRXUSD", XLM: "XLMUSD", ATOM: "ATOMUSD", ETC: "ETCUSD", FIL: "FILUSD", HBAR: "HBARUSD", NEAR: "NEARUSD", TON: "TONUSD", SUI: "SUIUSD", UNI: "UNIUSD", APT: "APTUSD", ARB: "ARBUSD", EU: "EURUSD", GU: "GBPUSD", AU: "AUDUSD" };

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
  if (cmd === "/mine") return mineText(d.my_journal);
  return "Unknown command. " + HELP;
}

// Check a /took, /skip or /result. Returns { mark } to save, or { text } to reply with.
function journalMark(text, d, atSeconds) {
  const parts = String(text || "").trim().split(/\s+/);
  const cmd = parts[0].split("@")[0].toLowerCase();
  if (parts.length < 2) return { text: `Send ${cmd} and the setup ID from the journal message, e.g. ${cmd} a3f9c1` +
    (cmd === "/result" ? " 1.5" : " your reason") };
  const id = parts[1].toLowerCase();
  const row = (d.ledger || []).find(x => x.id === id);
  if (!ID_RE.test(id) || !row) return { text: `I can't find setup ${id}. Copy the ID from the journal message (6 letters/digits).` };
  const rest = parts.slice(2).join(" ").slice(0, 200);
  const mark = { action: cmd.slice(1), id, text: rest,
    at: new Date(Math.min(Date.now(), (atSeconds || Date.now() / 1000) * 1000)).toISOString() };
  let what = cmd === "/took" ? "took" : "skipped";
  if (cmd === "/result") {
    const r = parseFloat(String(parts[2] || "").replace(/r$/i, ""));
    if (!isFinite(r) || r < -20 || r > 50) return { text: "Not saved: send the result in R, e.g. /result a3f9c1 1.5 or /result a3f9c1 -1." };
    what = `result ${r > 0 ? "+" : ""}${r}R`;
  }
  const late = row.filled_at && cmd !== "/result";
  return { mark, text: `Saved: ${what} ${row.direction} ${row.symbol} (${id}).` +
    (late ? " Note: the entry had already filled, so this counts as LATE and is left out of your score (hindsight)." : "") +
    "\nSend /mine to see your picks vs your skips (updates every 15 minutes)." };
}

function statLine(label, st) {
  if (!st || !st.n) return `${label}: none finished yet`;
  return `${label}: ${st.n} finished, ${pct(st.win_rate)} wins, avg ${fmtR(st.avg_r)}, total ${fmtR(st.total_r)}`;
}

function mineText(m) {
  if (!m) return "No journal data yet. Reply /took or /skip to a JOURNAL SETUP message to start.";
  const out = ["Your journal (scored by the same TP1/TP2/48h rules, after est. costs):",
    statLine("Setups you took", m.took), statLine("Setups you skipped", m.skipped),
    statLine("All strict setups", m.all_strict_setups)];
  if (m.your_actual_results && m.your_actual_results.n) out.push(statLine("Your real results (/result)", m.your_actual_results));
  out.push(`Verdict: ${m.verdict}`);
  const extra = [];
  if (m.waiting) extra.push(`${m.waiting} picks still running`);
  if (m.late_marks) extra.push(`${m.late_marks} late marks not counted`);
  if (extra.length) out.push(`(${extra.join(", ")})`);
  (m.recent || []).slice(0, 5).forEach(h => out.push(`· ${h.action} ${h.direction} ${h.symbol} (${h.id}): ${h.reason || "no reason"}`));
  out.push("Updated every 15 minutes. " + NOTICE);
  return out.join("\n");
}

async function dispatch(mark) {
  const token = process.env.GH_JOURNAL_TOKEN;
  if (!token) return false;
  const r = await fetch(`https://api.github.com/repos/${REPO}/dispatches`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json",
      "User-Agent": "prop-scout-telegram", "X-GitHub-Api-Version": "2022-11-28" },
    body: JSON.stringify({ event_type: "journal", client_payload: mark })
  });
  return r.status === 204;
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
    const cmd = parts[0].split("@")[0].toLowerCase();
    try {
      const d = await getJson("latest.json");
      if (["/took", "/skip", "/result"].includes(cmd)) {
        const j = journalMark(msg.text, d, msg.date);
        if (!j.mark) text = j.text;
        else if (!process.env.GH_JOURNAL_TOKEN) text = "Not saved: the journal isn't connected yet. Add the GH_JOURNAL_TOKEN " +
          "setting in Vercel (see the README, 'Your trading journal'), or switch instant replies off and the " +
          "15-minute scan will save it.";
        else text = (await dispatch(j.mark)) ? j.text : "Not saved: GitHub refused the save. Check the GH_JOURNAL_TOKEN in Vercel.";
      } else {
        text = answer(msg.text, d);
      }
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
module.exports.journalMark = journalMark;
module.exports.mineText = mineText;
