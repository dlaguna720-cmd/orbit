"""Orbit nightly collector.

  python collector/collect.py --dry-run        # fetch everything, write out/ files, touch no database
  python collector/collect.py                  # same, then save to Supabase (needs env vars below)

Environment (all optional except the Supabase pair for saving):
  SUPABASE_URL, SUPABASE_SERVICE_KEY   where to save listings
  SHEET_CSV_URL                        the Google Sheet's Listings tab published as CSV
  USAJOBS_API_KEY, USAJOBS_EMAIL       federal student jobs (free key at developer.usajobs.gov)
"""
import argparse
import collections
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timezone
from pathlib import Path

import requests
import yaml

sys.path.insert(0, str(Path(__file__).parent))
import sources  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PER_COMPANY_CAP = 30


def norm(s):
    s = re.sub(r"\b(summer|fall|spring|winter)\s*20\d\d\b|\b20\d\d\b|\(.*?\)", "", s.lower())
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def fetch_companies(companies, workers=6):
    rows, ok, dead, errors = [], set(), [], []

    def one(c):
        fn = sources.FETCHERS[c["ats"]]
        for attempt in range(2):
            try:
                return c, fn(c), None
            except LookupError as e:
                return c, [], f"dead: {e}"
            except Exception as e:  # network blip: retry once
                if attempt:
                    return c, [], f"error: {type(e).__name__}: {str(e)[:120]}"
                time.sleep(2)

    with ThreadPoolExecutor(workers) as pool:
        for fut in as_completed([pool.submit(one, c) for c in companies]):
            c, got, err = fut.result()
            feed = f"{c['ats']}:{c['token']}"
            if err and err.startswith("dead"):
                dead.append(f"{c['name']} ({feed})")
            elif err:
                errors.append(f"{c['name']} ({feed}): {err}")
            else:
                ok.add(feed)
                for r in got[:PER_COMPANY_CAP]:
                    r["feed"] = feed
                    if c.get("groups") and r["grp"] not in c["groups"] and not r["also"]:
                        r["also"] = [g for g in c["groups"] if g != r["grp"]][:2]
                rows += got[:PER_COMPANY_CAP]
    return rows, ok, dead, errors


def load_curated():
    url = os.environ.get("SHEET_CSV_URL")
    tags = {}
    tag_file = ROOT / "seed" / "tags.json"
    if tag_file.exists():
        tags = json.loads(tag_file.read_text())
    if url:
        r = requests.get(url, timeout=30)
        r.raise_for_status()
        return sources.curated_from_csv(r.content.decode("utf-8"), tags), "sheet"
    seed = ROOT / "seed" / "curated.csv"
    return (sources.curated_from_csv(seed.read_text(), tags), "seed file") if seed.exists() else ([], "none")


def dedupe(rows):
    order = {"curated": 0, "usajobs": 1, "greenhouse": 2, "ashby": 2, "lever": 2, "smartrecruiters": 3}
    best = {}
    for r in sorted(rows, key=lambda r: order.get(r["source"], 9)):
        key = (norm(r["co"]), norm(r["role"]), norm(r["loc"])[:20] if r["source"] != "curated" else "")
        loose = (norm(r["co"]), norm(r["role"]))
        if key in best or (r["source"] != "curated" and any(k[:2] == loose for k in best if best[k]["source"] == "curated")):
            continue
        best[key] = r
    return list(best.values())


def to_site(r):
    """Database row -> the shape the Orbit page reads."""
    o = {"id": r["id"], "co": r["co"], "role": r["role"], "type": r.get("type") or "Internship", "group": r["grp"],
         "also": r.get("also") or [], "tags": r.get("tags") or [], "yrs": r.get("yrs") or "????",
         "pay": r.get("pay") or "", "loc": r.get("loc") or "", "due": r.get("due") or "", "link": r.get("link") or ""}
    for k in ("note", "org", "cit", "needs", "decide"):
        if r.get(k):
            o[k] = r[k]
    for k in ("city", "hp", "partly", "opens"):
        if r.get(k):
            o[k] = 1
    if r.get("gpa"):
        o["gpa"] = float(r["gpa"])
    if r.get("letters"):
        o["letters"] = int(r["letters"]) if str(r["letters"]).isdigit() else True
    if r.get("covered"):
        o["covered"] = r["covered"]
    if r.get("schools"):
        o["schools"] = r["schools"]
    if r.get("source") and r["source"] != "curated":
        o["auto"] = 1
    if r.get("first_seen"):
        o["added"] = str(r["first_seen"])[:10]
    return o


class Supa:
    def __init__(self, url, key):
        self.base = url.rstrip("/") + "/rest/v1"
        self.h = {"apikey": key, "Content-Type": "application/json"}
        if not key.startswith("sb_"):  # older JWT-style keys also go in Authorization; new sb_secret keys must not
            self.h["Authorization"] = f"Bearer {key}"

    COLS = {"id": None, "source": None, "feed": None, "status": "Open", "co": None, "role": None, "type": "Internship",
            "grp": "ANY", "also": [], "tags": [], "yrs": "????", "pay": None, "loc": None, "due": None, "decide": None,
            "link": None, "note": None, "org": None, "city": False, "hp": False, "partly": False, "opens": False,
            "gpa": None, "cit": None, "letters": None, "needs": None, "covered": [], "schools": [],
            "content_hash": None, "last_seen": None}

    def upsert(self, rows):
        # The database's bulk insert needs every row to have exactly the same fields.
        rows = [{k: (r.get(k) if r.get(k) is not None else d) for k, d in self.COLS.items()} for r in rows]
        for i in range(0, len(rows), 400):
            r = requests.post(f"{self.base}/listings?on_conflict=id", json=rows[i:i + 400], timeout=60,
                              headers={**self.h, "Prefer": "resolution=merge-duplicates,return=minimal"})
            if r.status_code >= 300:
                raise RuntimeError(f"upsert failed {r.status_code}: {r.text[:300]}")

    def open_rows(self):
        out, start = [], 0
        while True:
            r = requests.get(f"{self.base}/listings", params={"select": "id,feed", "status": "neq.Closed"},
                             headers={**self.h, "Range": f"{start}-{start + 999}"}, timeout=60)
            r.raise_for_status()
            page = r.json()
            out += page
            if len(page) < 1000:
                return out
            start += 1000

    def close(self, ids, reason):
        for i in range(0, len(ids), 150):
            chunk = ",".join(f'"{x}"' for x in ids[i:i + 150])
            r = requests.patch(f"{self.base}/listings?id=in.({chunk})", json={"status": "Closed", "closed_reason": reason},
                               headers={**self.h, "Prefer": "return=minimal"}, timeout=60)
            r.raise_for_status()

    def all_open(self):
        out, start = [], 0
        while True:
            r = requests.get(f"{self.base}/listings", params={"select": "*", "status": "neq.Closed", "order": "id"},
                             headers={**self.h, "Range": f"{start}-{start + 999}"}, timeout=60)
            r.raise_for_status()
            page = r.json()
            out += page
            if len(page) < 1000:
                return out
            start += 1000

    def close_stale(self, days=7):
        from datetime import timedelta
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        r = requests.patch(f"{self.base}/listings", params={"last_seen": f"lt.{cutoff}", "status": "neq.Closed", "source": "neq.curated"},
                           json={"status": "Closed", "closed_reason": f"not seen on its board for {days} days"},
                           headers={**self.h, "Prefer": "return=representation"}, timeout=60)
        r.raise_for_status()
        return len(r.json())

    def close_past_due(self):
        r = requests.patch(f"{self.base}/listings?due=lt.{date.today().isoformat()}&status=neq.Closed",
                           json={"status": "Closed", "closed_reason": "deadline passed"},
                           headers={**self.h, "Prefer": "return=representation"}, timeout=60)
        r.raise_for_status()
        return len(r.json())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="don't write to the database")
    ap.add_argument("--companies", default=str(ROOT / "collector" / "companies.yaml"))
    ap.add_argument("--out", default=str(ROOT / "out"))
    ap.add_argument("--only", help="comma-separated company tokens, for testing")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc)

    companies = yaml.safe_load(open(a.companies))["companies"]
    if a.only:
        keep = set(a.only.split(","))
        companies = [c for c in companies if c["token"] in keep]
    print(f"Checking {len(companies)} company job boards...")
    rows, ok_feeds, dead, errors = fetch_companies(companies)

    curated, curated_from = load_curated()
    rows += curated
    if curated:
        ok_feeds.add("curated")
    for r in curated:
        r["feed"] = "curated"
    print(f"Curated rows: {len(curated)} (from {curated_from})")

    if os.environ.get("USAJOBS_API_KEY") and os.environ.get("USAJOBS_EMAIL"):
        try:
            fed = sources.usajobs(os.environ["USAJOBS_API_KEY"], os.environ["USAJOBS_EMAIL"])
            for r in fed:
                r["feed"] = "usajobs"
            rows += fed
            ok_feeds.add("usajobs")
            print(f"USAJOBS rows: {len(fed)}")
        except Exception as e:
            errors.append(f"USAJOBS: {e}")

    rows = dedupe(rows)
    now = started.isoformat()
    for r in rows:
        r["last_seen"] = now
        r["content_hash"] = sources.content_hash(r)
    open_rows = [r for r in rows if r["status"] != "Closed"]

    closed_missing = closed_due = 0
    if not a.dry_run:
        url, key = os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_SERVICE_KEY")
        if not (url and key):
            sys.exit("SUPABASE_URL and SUPABASE_SERVICE_KEY are needed to save (or use --dry-run).")
        db = Supa(url, key)
        before = db.open_rows()
        db.upsert(rows)
        seen = {r["id"] for r in rows}
        gone = [x["id"] for x in before if x.get("feed") in ok_feeds and x["id"] not in seen]
        if gone:
            db.close(gone, "no longer posted")
        closed_missing = len(gone)
        closed_due = db.close_past_due()
        closed_stale = db.close_stale(days=7)
        closed_missing += closed_stale
        # The site's backup copy comes from everything open in the database, not just this run,
        # so one board having a bad night never shrinks it.
        open_rows = [r for r in db.all_open() if r.get("status") != "Closed"]

    # Files: a static copy the site can fall back to, and a plain report.
    (out / "listings.json").write_text(json.dumps([to_site(r) for r in open_rows], ensure_ascii=False))
    by_src = collections.Counter(r["source"] for r in open_rows)
    by_grp = collections.Counter(r["grp"] for r in open_rows)
    fr = sum(1 for r in open_rows if (r.get("yrs") or "?")[0] == "Y")
    rep = [f"# Orbit collector run, {started:%Y-%m-%d %H:%M} UTC", "",
           f"Open listings: **{len(open_rows)}** (freshmen can apply to {fr})", "",
           "| Source | Open |", "|---|---|"] + [f"| {k} | {v} |" for k, v in by_src.most_common()] + \
          ["", "| Major group | Open |", "|---|---|"] + [f"| {k} | {v} |" for k, v in by_grp.most_common()] + \
          ["", f"Closed because they were taken down: {closed_missing}", f"Closed because the deadline passed: {closed_due}",
           "", f"Job boards checked: {len(companies)}, worked: {len([f for f in ok_feeds if ':' in f])}",
           "", f"## Boards that don't exist ({len(dead)}) — remove or fix these in companies.yaml"] + \
          [f"- {d}" for d in sorted(dead)] + ["", f"## Temporary errors ({len(errors)})"] + [f"- {e}" for e in errors]
    (out / "report.md").write_text("\n".join(rep) + "\n")
    print("\n".join(rep[:12 + len(by_src) + len(by_grp)]))
    print(f"\nDead boards: {len(dead)}, errors: {len(errors)}. Full report: {out / 'report.md'}")


if __name__ == "__main__":
    main()
