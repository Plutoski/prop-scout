"""
edge_run.py - runs the Edge Search on GitHub Actions.

  python -u edge_run.py part SYM pick        replay every version on one market, 2021-2026
  python -u edge_run.py part XMOM pick       crypto cross-market momentum (needs all coins)
  python -u edge_run.py merge pick           pick: gates, Deflated Sharpe, PBO -> forwarded
  python -u edge_run.py part SYM final       replay ONLY the forwarded versions, pre-2021
  python -u edge_run.py merge final          verdicts + win-chance calibration (once)

Files: edge_part_<SYM>_<period>.json (artifacts), edge.json and edge_pick_rows.json
(data branch). The final stage refuses to run if edge.json already holds a final verdict
for a different forwarded list: the untouched years are used once.
"""
import glob
import json
import math
import sys
import zlib
from datetime import datetime, timezone

import numpy as np
import pandas as pd

import hashlib
import os

import edge_data as ed
import edge_engine as en
import edge_families as ef
import edge_judge as ej
import edge_winchance as ew
import history

RANDOM_RUNS = 20
RANDOM_TIMES_RUNS = 5
EDGE_FILE = "edge.json"
PICK_ROWS_FILE = "edge_pick_rows.json"
KEEP = ("symbol", "direction", "entry_time", "exit_time", "r", "offset") + tuple(ew.TRAITS)


class Refused(Exception):
    pass


RULE_FILES = ("edge_data.py", "edge_engine.py", "edge_families.py", "edge_judge.py", "costs.py")


def rules_fingerprint():
    """Hash of the code that defines the rules: the final stage must run the exact rules that
    were picked, not an edited version under the same names."""
    h = hashlib.sha256()
    here = os.path.dirname(os.path.abspath(__file__))
    for f in RULE_FILES:
        with open(os.path.join(here, f), "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()[:16]


def _compact(trades, offset=None, full=True):
    out = []
    for t in trades:
        row = {k: t[k] for k in (KEEP if full else ("symbol", "entry_time", "exit_time", "r")) if k in t}
        for k in ("entry_time", "exit_time"):
            row[k] = pd.Timestamp(row[k]).isoformat()
        row["r"] = round(float(row["r"]), 5)
        if offset is not None:
            row["offset"] = offset
        for k, v in list(row.items()):
            if isinstance(v, (np.floating, float)) and not math.isfinite(float(v)):
                row[k] = None
            elif isinstance(v, np.floating):
                row[k] = float(v)
        out.append(row)
    return out


def load_edge(path=EDGE_FILE):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _versions_for(period, edge):
    if period == "pick":
        return list(ef.VERSIONS)
    if not edge or not edge.get("forwarded"):
        return []
    return [ef.BY_NAME[n] for n in edge["forwarded"] if n in ef.BY_NAME]


def _replay(v, sym, df, sig, seed_base):
    mh = ef.MAX_HOLD[v["tf"]]
    out = {"rows": _compact(en.simulate(sym, df, sig, mh)),
           "stress_rows": _compact(en.simulate(sym, df, sig, mh, stress=True), full=False),
           "random": [], "random_times": []}
    a = ef.atr(df).to_numpy()
    long_only = v["family"] in ef.LONG_ONLY
    for s in range(RANDOM_RUNS):
        rs = en.random_times(sig, df, a, seed_base + s, long_only=True) if long_only \
            else en.random_direction(sig, seed_base + s)
        out["random"].append(_compact(en.simulate(sym, df, rs, mh), full=False))
    if not long_only:
        for s in range(RANDOM_TIMES_RUNS):
            rs = en.random_times(sig, df, a, seed_base + 100 + s)
            out["random_times"].append(_compact(en.simulate(sym, df, rs, mh), full=False))
    return out


def part(sym, period, bars_fn=ed.bars, edge=None):
    edge = edge if edge is not None else load_edge()
    versions = _versions_for(period, edge)
    result = {"symbol": sym, "period": period, "versions": {}, "no_data": []}
    if sym == "XMOM":
        vs = [v for v in versions if v["family"] in ef.CROSS_MARKET]
        if not vs:
            return result
        before = len(history.FAILED)
        bars_by = {s: bars_fn(s, period) for s in ed.CRYPTO}
        result["failed_downloads"] = len(history.FAILED) - before
        result["no_data"] = [s for s, b in bars_by.items() if not b]
        for v in vs:
            acc = {"rows": [], "stress_rows": [], "random": [[] for _ in range(RANDOM_RUNS)], "random_times": []}
            for off in range(7):
                sigs = ef.xmom_signals(v, bars_by, off)
                for s, sig in sigs.items():
                    df = bars_by[s]["1d"]
                    mh = ef.MAX_HOLD["1d"]
                    acc["rows"] += _compact(en.simulate(s, df, sig, mh), offset=off)
                    acc["stress_rows"] += _compact(en.simulate(s, df, sig, mh, stress=True), offset=off, full=False)
                    for k in range(RANDOM_RUNS):
                        rs = en.random_direction(sig, 1000 * off + k)
                        acc["random"][k] += _compact(en.simulate(s, df, rs, mh), offset=off, full=False)
            result["versions"][v["name"]] = acc
        return result
    before = len(history.FAILED)
    bars = bars_fn(sym, period)
    result["failed_downloads"] = len(history.FAILED) - before
    if not bars:
        result["no_data"] = [sym]
        return result
    for k, v in enumerate(versions):
        if v["family"] in ef.CROSS_MARKET:
            continue
        sig = ef.signals(v, sym, bars)
        df = bars[v["tf"]]
        if sig is None or len(sig) == 0:
            result["versions"][v["name"]] = {"rows": [], "stress_rows": [], "random": [], "random_times": []}
            continue
        result["versions"][v["name"]] = _replay(v, sym, df, sig, seed_base=zlib.crc32(f"{sym}|{v['name']}".encode()) % 10_000 * 100)
        print(f"{sym} {v['name']}: {len(result['versions'][v['name']]['rows'])} trades", flush=True)
    return result


def _combine(parts):
    """{name: {"rows", "stress_rows", "random": [run...], "random_times": [run...]}} across markets."""
    out, no_data = {}, []
    for p in parts:
        no_data += p.get("no_data", [])
        for name, res in p["versions"].items():
            acc = out.setdefault(name, {"rows": [], "stress_rows": [], "random": [], "random_times": []})
            acc["rows"] += res["rows"]
            acc["stress_rows"] += res.get("stress_rows", [])
            for key in ("random", "random_times"):
                runs = res.get(key, [])
                while len(acc[key]) < len(runs):
                    acc[key].append([])
                for i, run in enumerate(runs):
                    acc[key][i] += run
    return out, sorted(set(no_data))


def _clean(x):
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, (np.bool_,)):
        return bool(x)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating, float)):
        return None if not math.isfinite(float(x)) else round(float(x), 6)
    return x


def merge(stage, parts, edge=None, now=None):
    now = now or datetime.now(timezone.utc).isoformat(timespec="minutes")
    results, no_data = _combine(parts)
    versions = {v["name"]: v for v in ef.VERSIONS}
    if stage == "pick":
        if edge and edge.get("final") is not None:
            raise Refused("the untouched pre-2021 years were already used by a final test; "
                          "a new pick would reuse them")
        s, e = ed.PERIODS["pick"]
        out = ej.pick(results, versions, s, e)
        table = [{k: v for k, v in r.items()} for r in out["table"]]
        edge = {"generated": now, "stage": "pick", "n_trials": out["n_trials"], "pbo": out["pbo"],
                "pbo_max": ej.PBO_MAX, "dsr_min": ej.DSR_MIN, "versions": table,
                "forwarded": out["forwarded"], "no_data_pick": no_data,
                "pick_series": {n: [float(x) for x in out["series"][n].to_numpy()] for n in out["forwarded"]},
                "pick_series_start": s.isoformat(), "final": None, "eligible": [], "winchance": {},
                "rules": rules_fingerprint()}
        rows = {n: results.get(n, {}).get("rows", []) for n in out["forwarded"]}
        return _clean(edge), rows
    if not edge or edge.get("stage") not in ("pick", "final"):
        raise Refused("final stage needs a pick-stage edge.json")
    fwd = edge.get("forwarded") or []
    if edge.get("rules") != rules_fingerprint():
        raise Refused("the rule code changed since picking; the final test must use the picked rules")
    if edge.get("final") is not None and sorted(edge["final"].keys()) != sorted(fwd):
        raise Refused("final already judged for a different forwarded list; the untouched years are used once")
    s, e = ed.PERIODS["final"]
    pick_series = {}
    if fwd:
        idx = pd.date_range(pd.Timestamp(edge["pick_series_start"]), periods=len(next(iter(edge["pick_series"].values()))),
                            freq="1D")
        pick_series = {n: pd.Series(edge["pick_series"][n], index=idx) for n in fwd}
    verdicts = ej.final(results, versions, fwd, pick_series, s, e) if fwd else {}
    edge = dict(edge)
    edge.update({"generated": now, "stage": "final", "final": verdicts, "no_data_final": no_data,
                 "final_runs": int(edge.get("final_runs", 0)) + 1})
    return _clean(edge), results


def add_winchance(edge, pick_rows, final_results):
    """For each passing version, choose its win-chance source (model/table/plain)."""
    wc, eligible = {}, []
    for name, row in (edge.get("final") or {}).items():
        if not row.get("passes"):
            continue
        v = ef.BY_NAME[name]
        pr = sorted(pick_rows.get(name, []), key=lambda r: r["entry_time"])
        fr = sorted([r for r in final_results.get(name, {}).get("rows", [])
                     if r["symbol"] not in ed.FINAL_EXCLUDED], key=lambda r: r["entry_time"])
        wc[name] = ew.build(pr, fr, v["tf"])
        eligible.append(name)
    edge = dict(edge)
    edge["winchance"], edge["eligible"] = _clean(wc), eligible
    return edge


def _write(path, obj):
    with open(path, "w") as f:
        json.dump(obj, f, separators=(",", ":"))


def main(argv):
    cmd = argv[1]
    if cmd == "part":
        sym, period = argv[2], argv[3]
        res = part(sym, period)
        _write(f"edge_part_{sym}_{period}.json", res)
        print(f"{sym} {period}: {len(res['versions'])} versions, no data: {res['no_data']}")
    elif cmd == "merge":
        stage = argv[2]
        parts = []
        for path in sorted(glob.glob(f"edge_part_*_{stage}.json")):
            with open(path) as f:
                parts.append(json.load(f))
        expected = set(ed.MARKETS) | {"XMOM"}
        missing = sorted(expected - {p["symbol"] for p in parts})
        allowed_gaps = set(ed.FINAL_EXCLUDED) if stage == "final" else set()
        for p in parts:                      # a market with no candles or failed files is a gap too
            gaps = [x for x in p.get("no_data", []) if x not in allowed_gaps]
            if gaps or p.get("failed_downloads", 0):
                missing.append(p["symbol"] + (f" ({p['failed_downloads']} files failed)" if p.get("failed_downloads") else " (no data)"))
        missing = sorted(set(missing))
        if stage == "pick":
            try:
                edge, rows = merge("pick", parts, edge=load_edge())
            except Refused as e:
                print("REFUSED:", e)
                return 1
            if missing:                      # never pick on a subset of markets
                edge["forwarded"], edge["missing_parts"] = [], missing
                rows = {}
            _write(EDGE_FILE, edge)
            _write(PICK_ROWS_FILE, rows)
            print("forwarded:", edge["forwarded"], "PBO:", edge["pbo"])
        else:
            try:
                edge, results = merge("final", parts, edge=load_edge())
            except Refused as e:
                print("REFUSED:", e)
                return 1
            try:
                with open(PICK_ROWS_FILE) as f:
                    pick_rows = json.load(f)
            except (OSError, ValueError):
                pick_rows = {}
            edge = add_winchance(edge, pick_rows, results)
            if missing:                      # a verdict on a subset of markets is not a verdict
                edge["missing_parts_final"] = missing
                for row in (edge["final"] or {}).values():
                    row["verdict"], row["passes"] = "inconclusive", False
                edge["eligible"], edge["winchance"] = [], {}
            _write(EDGE_FILE, edge)
            print("verdicts:", {n: r["verdict"] for n, r in (edge["final"] or {}).items()},
                  "eligible:", edge["eligible"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
