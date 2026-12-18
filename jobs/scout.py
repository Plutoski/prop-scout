"""
scout.py - finds remote jobs that fit your profile and scores each out of 8.

    python jobs/scout.py          scan all sources, write docs/jobs/jobs.json for the website

It finds and reports. It never applies: you open each job and apply yourself.

Score out of 8 (like the lead agent's score in the guide):
  role fit   0-3  your keywords in the title (3) or only in the description (1)
  location   0-2  says worldwide/anywhere or open to Africa/EMEA/Nigeria (2), just "remote" (1)
  level      0-1  entry-level / part-time / freelance / contract signs
  fresh      0-2  posted in the last 3 days (2) or last 7 days (1)
"""
import html, json, os, re, ssl, sys, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

import certifi

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import job_profile as P   # noqa: E402  (your job_profile.py)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "docs", "jobs", "jobs.json")
SEEN = os.path.join(HERE, "seen.json")
UA = "Mozilla/5.0 (compatible; JobScout/1.0; +https://plutoski.github.io/prop-scout/jobs/)"


# ------------------------------------------------------------------ helpers
def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    ctx = ssl.create_default_context(cafile=certifi.where())
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        return r.read().decode("utf-8", "replace")


def clean(text):
    """HTML -> plain lowercase-safe text."""
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def to_dt(value):
    """Epoch seconds or ISO / RFC-822 date -> aware datetime (or None)."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)) or str(value).isdigit():
            v = float(value)
            return datetime.fromtimestamp(v / 1000 if v > 1e12 else v, tz=timezone.utc)
        s = str(value).strip()
        try:
            from email.utils import parsedate_to_datetime
            d = parsedate_to_datetime(s)
        except (TypeError, ValueError):
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError, OverflowError):
        return None


def job(title, company, url, source, location, posted, description, tags=()):
    return {"title": clean(title), "company": clean(company) or "Unknown", "url": url or "",
            "source": source, "location": clean(location) or "Remote",
            "posted": posted.isoformat() if posted else None,
            "description": clean(description)[:4000], "tags": [clean(t) for t in tags if t]}


# ------------------------------------------------------------------ sources
def from_remotive(raw):
    data = json.loads(raw)
    return [job(j.get("title"), j.get("company_name"), j.get("url"), "Remotive",
                j.get("candidate_required_location"), to_dt(j.get("publication_date")),
                j.get("description"), [j.get("category"), j.get("job_type")])
            for j in data.get("jobs", [])]


def from_remoteok(raw):
    data = json.loads(raw)
    out = []
    for j in data:
        if not isinstance(j, dict) or "position" not in j:
            continue                                   # first item is RemoteOK's legal notice
        out.append(job(j.get("position"), j.get("company"), j.get("url") or j.get("apply_url"),
                       "RemoteOK", j.get("location"), to_dt(j.get("epoch") or j.get("date")),
                       j.get("description"), j.get("tags") or []))
    return out


def from_wwr(raw):
    root = ET.fromstring(raw)
    out = []
    for it in root.iter("item"):
        full = it.findtext("title") or ""
        company, _, title = full.partition(":")
        if not title:
            company, title = "", full
        out.append(job(title, company, it.findtext("link"), "We Work Remotely",
                       it.findtext("region") or "", to_dt(it.findtext("pubDate")),
                       it.findtext("description"), [it.findtext("category")]))
    return out


def from_himalayas(raw):
    data = json.loads(raw)
    out = []
    for j in data.get("jobs", []):
        restr = j.get("locationRestrictions") or []
        names = [r.get("name", r) if isinstance(r, dict) else str(r) for r in restr]
        loc = ", ".join(names) if names else "Worldwide"
        out.append(job(j.get("title"), j.get("companyName"), j.get("applicationLink") or j.get("guid"),
                       "Himalayas", loc, to_dt(j.get("pubDate")),
                       j.get("description") or j.get("excerpt"),
                       (j.get("seniority") or []) + (j.get("categories") or [])))
    return out


SOURCES = [
    # (name, url(s), parser)
    ("Remotive", ["https://remotive.com/api/remote-jobs?limit=300"] +
     [f"https://remotive.com/api/remote-jobs?search={q}" for q in
      ("ai", "annotation", "data%20entry", "evaluator", "writer", "virtual%20assistant", "customer%20support")],
     from_remotive),
    ("RemoteOK", ["https://remoteok.com/api"], from_remoteok),
    ("We Work Remotely", ["https://weworkremotely.com/remote-jobs.rss"], from_wwr),
    ("Himalayas", [f"https://himalayas.app/jobs/api?limit=20&offset={o}" for o in range(0, 200, 20)],
     from_himalayas),
]


# ------------------------------------------------------------------ scoring
def has(text, words):
    return [w for w in words if w in text]


def score_job(j, now=None):
    """Returns the job with score + reasons, or None if it should never be shown."""
    now = now or datetime.now(timezone.utc)
    title = " " + j["title"].lower() + " "
    body = (j["description"] + " " + " ".join(j["tags"])).lower()
    loc = j["location"].lower()

    # hard filters
    if has(title, P.EXCLUDE_TITLE) and not has(title, P.ALLOW_DESPITE):
        return None
    if has(title, P.OTHER_LANGUAGES):
        return None
    open_to_you = [w for w in has(loc + " " + body[:600], P.OPEN_TO_YOU)
                   if w != "africa" or re.search(r"(?<!south )africa", loc + " " + body[:600])]
    worldwide = has(loc, P.WORLDWIDE_WORDS) or not loc.strip() or loc.strip() in ("remote", "anywhere")
    if has(title, P.RESTRICTED_WORDS):
        return None                       # "US ONLY" in the title beats "Anywhere" in the location
    if has(loc, P.RESTRICTED_WORDS) and not (worldwide or open_to_you):
        return None
    if not (worldwide or open_to_you):
        # a named place that isn't worldwide/Africa/EMEA (e.g. "USA", "Germany", "Americas")
        return None
    posted = to_dt(j["posted"])
    age = (now - posted).days if posted else None
    if age is not None and age > P.MAX_AGE_DAYS:
        return None

    # role fit
    group, role_pts, hit = None, 0, None
    for g, words in P.ROLE_GROUPS.items():
        t = has(title, words)
        if t:
            group, role_pts, hit = g, 3, t[0]
            break
    if not group:
        for g, words in P.ROLE_GROUPS.items():
            b = has(body, [w for w in words if w in P.DESCRIPTION_OK])
            if b:
                group, role_pts, hit = g, 1, b[0]
                break
    if not group:
        return None

    loc_pts = 2 if (open_to_you or has(loc, P.WORLDWIDE_WORDS)) else 1
    level_pts = 1 if has(title + " " + body, P.LEVEL_WORDS) else 0
    fresh_pts = 0 if age is None else (2 if age <= 3 else 1 if age <= 7 else 0)
    score = role_pts + loc_pts + level_pts + fresh_pts

    why = [f"'{hit}' in the {'title' if role_pts == 3 else 'description'}",
           "open to Africa/EMEA/Nigeria" if open_to_you else
           ("remote worldwide" if loc_pts == 2 else "remote (location not stated)"),
           "entry-level / flexible signs" if level_pts else "no entry-level signs",
           f"posted {age} day{'s' if age != 1 else ''} ago" if age is not None else "post date unknown"]
    j = dict(j)
    j.update({"group": group, "score": score, "age_days": age,
              "score_parts": {"role": role_pts, "location": loc_pts, "level": level_pts, "fresh": fresh_pts},
              "why": "; ".join(why)})
    j.pop("description", None)            # keep the website file small
    return j


def key(j):
    return re.sub(r"[^a-z0-9]+", " ", f"{j['company']} {j['title']}".lower()).strip()


# ------------------------------------------------------------------ run
def run(now=None):
    now = now or datetime.now(timezone.utc)
    collected, status = [], []
    for name, urls, parser in SOURCES:
        got, err = 0, None
        for u in urls:
            try:
                items = parser(fetch(u))
                collected += items
                got += len(items)
                if name == "Himalayas" and not items:
                    break                      # no more pages
            except Exception as e:             # one broken page must not stop the rest
                err = err or f"{type(e).__name__}: {str(e)[:120]}"
        if got:
            err = None                         # the board worked, even if one page didn't
        status.append({"source": name, "fetched": got, "error": err})
        print(f"{name:18} {got:4} jobs" + (f"   ERROR {err}" if err else ""))

    try:
        seen = json.load(open(SEEN))
    except (FileNotFoundError, json.JSONDecodeError):
        seen = {}
    best = {}
    for raw in collected:
        s = score_job(raw, now)
        if not s or s["score"] < P.SHOW_MIN_SCORE:
            continue
        k = key(s)
        if k not in best or s["score"] > best[k]["score"]:
            best[k] = s                       # same job on two boards: keep the better copy
    jobs = sorted(best.values(), key=lambda j: (-j["score"], j["age_days"] if j["age_days"] is not None else 99))
    for j in jobs:
        k = key(j)
        seen.setdefault(k, now.isoformat(timespec="seconds"))
        j["first_seen"] = seen[k]
    # forget jobs not seen for 45 days so seen.json stays small
    cutoff = (now - timedelta(days=45)).isoformat()
    seen = {k: v for k, v in seen.items() if v >= cutoff or k in best}

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"scanned_at": now.isoformat(timespec="seconds"), "sources": status,
                   "strong_score": P.STRONG_SCORE, "jobs": jobs}, f, indent=1)
    with open(SEEN, "w") as f:
        json.dump(seen, f, indent=1)
    print(f"\n{len(collected)} jobs fetched, {len(jobs)} match your profile "
          f"({sum(j['score'] >= P.STRONG_SCORE for j in jobs)} strong).")
    return jobs, status


if __name__ == "__main__":
    run()
