"""Finds new companies for Orbit to check every night.

Reads collector/candidates.txt (one company per line, optional "| major groups"), tries each name on
Greenhouse, Lever, Ashby and SmartRecruiters, and adds every board that exists and has open jobs to
collector/companies.yaml. Boards already in the list are skipped.

  python collector/discover.py              # test candidates and update companies.yaml
  python collector/discover.py --dry-run    # only print what it found
"""
import argparse
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parent
UA = {"User-Agent": "OrbitInternshipCollector/1.0 (student project)"}
INTERN = re.compile(r"\b(intern|interns|internship|co-?op|summer analyst)\b", re.I)
GROUPS = ["BUS", "CS", "ENG", "BIO", "SCI", "PSY", "POL", "COM", "ART", "EDU"]


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def variants(name):
    base = re.sub(r"\b(inc|llc|ltd|corp|corporation|company|the|holdings)\b\.?", "", name, flags=re.I)
    words = re.findall(r"[a-z0-9]+", base.lower())
    return list(dict.fromkeys(v for v in ("".join(words), "-".join(words)) if len(v) >= 4))


def get(url, **kw):
    try:
        r = requests.get(url, headers=UA, timeout=15, **kw)
        return r.json() if r.status_code == 200 else None
    except Exception:
        return None


def try_greenhouse(name, slug):
    meta = get(f"https://boards-api.greenhouse.io/v1/boards/{slug}")
    if not meta:
        return None
    # Guard against a same-named but different company: board name must resemble the candidate.
    bn = norm(meta.get("name", ""))
    cn = norm(name)
    if not bn or not (cn[:6] in bn or bn[:6] in cn):
        return None
    jobs = (get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs") or {}).get("jobs", [])
    return [j.get("title", "") for j in jobs]


def names_company(name, texts):
    """Lever and Ashby boards don't report a company name, so require the name in the job descriptions."""
    full = re.sub(r"\s+", " ", name.lower()).strip()
    blob = " ".join(t.lower() for t in texts[:15])
    return full in blob or norm(name) in norm(blob[:200000])


def try_lever(name, slug):
    data = get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"})
    if not isinstance(data, list) or not data:
        return None
    if not names_company(name, [(j.get("descriptionPlain") or "") + " " + (j.get("additionalPlain") or "") for j in data]):
        return None
    return [j.get("text", "") for j in data]


def try_ashby(name, slug):
    data = get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
    if not (isinstance(data, dict) and data.get("jobs")):
        return None
    if not names_company(name, [j.get("descriptionPlain") or "" for j in data["jobs"]]):
        return None
    return [j.get("title", "") for j in data["jobs"]]


def try_smartrecruiters(name, slug):
    data = get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings", params={"limit": 100})
    if not isinstance(data, dict) or not data.get("content"):
        return None
    if norm(((data["content"][0].get("company") or {}).get("name", "")))[:5] != norm(name)[:5]:
        return None
    return [j.get("name", "") for j in data["content"]]


TRIES = [("greenhouse", try_greenhouse), ("lever", try_lever), ("ashby", try_ashby), ("smartrecruiters", try_smartrecruiters)]


def probe(entry):
    name, groups = entry
    for slug in variants(name):
        for ats, fn in TRIES:
            if ats == "smartrecruiters":
                slug_try = re.sub(r"[^A-Za-z0-9]", "", name.title())
            else:
                slug_try = slug
                if ats in ("lever", "ashby") and len(slug_try) < 5:
                    continue  # short names collide with other companies too easily on boards without a name check
            titles = fn(name, slug_try)
            if titles:  # board exists and has open jobs
                return {"name": name, "ats": ats, "token": slug_try, "groups": groups,
                        "jobs": len(titles), "interns_now": sum(1 for t in titles if INTERN.search(t))}
    return None


def recheck(a):
    cfile = ROOT / "companies.yaml"
    text = cfile.read_text()
    header = text[:text.index("companies:")]
    data = yaml.safe_load(text)
    fns = {"lever": try_lever, "ashby": try_ashby}
    todo = [c for c in data["companies"] if c["ats"] in fns and not c.get("name_checked")]
    def one(c):
        return c, fns[c["ats"]](c["name"], c["token"])
    with ThreadPoolExecutor(a.workers) as pool:
        results = list(pool.map(one, todo))
    drop = {id(c) for c, titles in results if titles is None}
    for c, titles in results:
        if titles is not None:
            c["name_checked"] = True
    removed = [c["name"] + " (" + c["ats"] + ":" + c["token"] + ")" for c in data["companies"] if id(c) in drop]
    data["companies"] = [c for c in data["companies"] if id(c) not in drop]
    print(f"Re-checked {len(todo)} Lever/Ashby boards; removed {len(removed)} that don't name the company (or are empty today):")
    for r in removed:
        print("  -", r)
    (ROOT.parent / "out").mkdir(exist_ok=True)
    (ROOT.parent / "out" / "recheck.md").write_text("# Name re-check\n\nRemoved " + str(len(removed)) + " boards:\n\n" + "\n".join("- " + r for r in removed) + "\n")
    if not a.dry_run:
        cfile.write_text(header + yaml.safe_dump(data, sort_keys=False, width=200))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--recheck", action="store_true", help="re-test Lever and Ashby boards already listed; drop ones that don't name the company")
    a = ap.parse_args()
    if a.recheck:
        return recheck(a)
    cfile = ROOT / "companies.yaml"
    text = cfile.read_text()
    header = text[:text.index("companies:")]
    data = yaml.safe_load(text)
    have = {norm(c["name"]) for c in data["companies"]} | {(c["ats"], c["token"].lower()) for c in data["companies"]}

    cands = []
    for line in (ROOT / "candidates.txt").read_text().splitlines():
        line = line.split("#")[0].strip()
        if not line:
            continue
        name, _, g = line.partition("|")
        name = name.strip()
        groups = [x.strip() for x in g.split(",") if x.strip() in GROUPS]
        if norm(name) in have:
            continue
        cands.append((name, groups))
    seen = set()
    cands = [c for c in cands if not (c[0].lower() in seen or seen.add(c[0].lower()))]
    print(f"Testing {len(cands)} new candidates on 4 job-board systems...")

    with ThreadPoolExecutor(a.workers) as pool:
        found = [f for f in pool.map(probe, cands) if f]
    found = [f for f in found if (f["ats"], f["token"].lower()) not in have]
    found.sort(key=lambda f: -f["interns_now"])
    with_interns = [f for f in found if f["interns_now"]]
    print(f"Found {len(found)} boards with open jobs; {len(with_interns)} have internships posted right now.")
    for f in found[:60]:
        print(f"  {f['name']:<40} {f['ats']:<16} {f['jobs']:>4} jobs, {f['interns_now']} internships")

    report = ROOT.parent / "out"
    report.mkdir(exist_ok=True)
    (report / "discover.md").write_text(
        f"# Discovery run\n\nTested {len(cands)} candidates. Added **{len(found)}** job boards "
        f"({len(with_interns)} with internships posted now).\n\n| Company | Board | Open jobs | Internships now |\n|---|---|---|---|\n" +
        "\n".join(f"| {f['name']} | {f['ats']} | {f['jobs']} | {f['interns_now']} |" for f in found) + "\n")

    if a.dry_run or not found:
        return
    for f in found:
        entry = {"name": f["name"], "ats": f["ats"], "token": f["token"], "groups": f["groups"] or ["BUS"], "checked": True}
        if f["ats"] in ("lever", "ashby"):
            entry["name_checked"] = True
        data["companies"].append(entry)
    cfile.write_text(header + yaml.safe_dump(data, sort_keys=False, width=200))
    print(f"companies.yaml now lists {len(data['companies'])} companies.")


if __name__ == "__main__":
    sys.exit(main())
