"""One function per source. Each returns (rows, error). A bad company token
returns an error instead of raising, so one dead feed never stops the run."""
import csv
import hashlib
import io
import re
from datetime import datetime

import requests

from classify import build, clean, is_undergrad_internship, is_us

UA = {"User-Agent": "OrbitInternshipCollector/1.0 (student project; contact in repo README)"}
TIMEOUT = 25


def _get(url, **kw):
    import time
    headers = {**UA, **kw.pop("headers", {})}
    for attempt in range(4):
        r = requests.get(url, headers=headers, timeout=TIMEOUT, **kw)
        if r.status_code not in (429, 502, 503):
            break
        # Rate limited or busy: wait as the server asks (or back off), then try again.
        wait = r.headers.get("Retry-After")
        time.sleep(min(60, int(wait)) if wait and wait.isdigit() else 5 * (attempt + 1))
    if r.status_code == 404:
        raise LookupError("board not found (404)")
    r.raise_for_status()
    return r.json()


def _sid(*parts):
    return "-".join(re.sub(r"[^a-z0-9]+", "", str(p).lower())[:40] for p in parts)


def greenhouse(c):
    data = _get(f"https://boards-api.greenhouse.io/v1/boards/{c['token']}/jobs", params={"content": "true"})
    rows = []
    for j in data.get("jobs", []):
        title = j.get("title", "").strip()
        text = clean(j.get("content", ""))
        loc = (j.get("location") or {}).get("name", "")
        if not is_undergrad_internship(title, text) or not is_us(loc):
            continue
        dept = " ".join(d.get("name", "") for d in j.get("departments") or [])
        deadline = (j.get("application_deadline") or "")[:10]
        rows.append(build(id=_sid("gh", c["token"], j["id"]), source="greenhouse", company=c["name"], title=title,
                          link=j.get("absolute_url", ""), location=loc, text=text, dept=dept, deadline=deadline))
    return rows


def lever(c):
    data = _get(f"https://api.lever.co/v0/postings/{c['token']}", params={"mode": "json"})
    rows = []
    for j in data:
        title = j.get("text", "").strip()
        cats = j.get("categories") or {}
        lists = " ".join(clean(x.get("text", "") + " " + x.get("content", "")) for x in j.get("lists") or [])
        text = " ".join([j.get("descriptionPlain") or "", lists, j.get("additionalPlain") or ""])
        loc = cats.get("location") or ""
        if not is_undergrad_internship(title + " " + (cats.get("commitment") or ""), text):
            continue
        if not is_us(loc, j.get("country") or ""):
            continue
        sr = j.get("salaryRange") or {}
        hint = ""
        if sr.get("min"):
            unit = {"per-hour-wage": "per hour", "per-year-salary": "per year"}.get(sr.get("interval"), "")
            hint = f"${sr['min']:g}" + (f"–${sr['max']:g}" if sr.get("max") and sr["max"] != sr["min"] else "") + (f" {unit}" if unit else "")
        dept = " ".join(filter(None, [cats.get("team"), cats.get("department")]))
        rows.append(build(id=_sid("lv", c["token"], j["id"]), source="lever", company=c["name"], title=title,
                          link=j.get("hostedUrl") or j.get("applyUrl", ""), location=loc, text=text, dept=dept,
                          pay_hint=hint))
    return rows


def ashby(c):
    data = _get(f"https://api.ashbyhq.com/posting-api/job-board/{c['token']}", params={"includeCompensation": "true"})
    rows = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        title = j.get("title", "").strip()
        text = j.get("descriptionPlain") or clean(j.get("descriptionHtml", ""))
        if not is_undergrad_internship(title + " " + (j.get("employmentType") or ""), text):
            continue
        addr = ((j.get("address") or {}).get("postalAddress") or {})
        loc = j.get("location") or ", ".join(filter(None, [addr.get("addressLocality"), addr.get("addressRegion")]))
        if not is_us(loc, addr.get("addressCountry") or ""):
            continue
        comp = (j.get("compensation") or {}).get("compensationTierSummary") or ""
        dept = " ".join(filter(None, [j.get("department"), j.get("team")]))
        rows.append(build(id=_sid("ab", c["token"], j["id"]), source="ashby", company=c["name"], title=title,
                          link=j.get("jobUrl") or j.get("applyUrl", ""), location=loc, text=text, dept=dept,
                          pay_hint=comp.replace(" • ", " ")))
    return rows


def smartrecruiters(c):
    data = _get(f"https://api.smartrecruiters.com/v1/companies/{c['token']}/postings", params={"limit": 100})
    rows = []
    for j in data.get("content", []):
        title = j.get("name", "").strip()
        kind = " ".join(filter(None, [((j.get("typeOfEmployment") or {}).get("label")), ((j.get("experienceLevel") or {}).get("label"))]))
        if not is_undergrad_internship(title + " " + kind):
            continue
        lo = j.get("location") or {}
        loc = ", ".join(filter(None, [lo.get("city"), lo.get("region")])) + (" (remote)" if lo.get("remote") else "")
        if not is_us(loc, lo.get("country") or ""):
            continue
        dept = (j.get("department") or {}).get("label", "") + " " + (j.get("function") or {}).get("label", "")
        rows.append(build(id=_sid("sr", c["token"], j["id"]), source="smartrecruiters", company=c["name"], title=title,
                          link=f"https://jobs.smartrecruiters.com/{c['token']}/{j['id']}", location=loc, text="", dept=dept))
    return rows


FETCHERS = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby, "smartrecruiters": smartrecruiters}


def usajobs(api_key, email):
    """Federal student internships (Pathways and summer jobs). Needs a free key from developer.usajobs.gov."""
    rows, seen = [], set()
    headers = {"Host": "data.usajobs.gov", "User-Agent": email, "Authorization-Key": api_key}
    for params in ({"HiringPath": "student", "ResultsPerPage": 500},
                   {"Keyword": "intern", "ResultsPerPage": 500},
                   {"PositionOfferingTypeCode": "15328", "Keyword": "student", "ResultsPerPage": 500}):
        data = requests.get("https://data.usajobs.gov/api/search", params=params, headers=headers, timeout=TIMEOUT).json()
        for item in data.get("SearchResult", {}).get("SearchResultItems", []):
            d = item.get("MatchedObjectDescriptor", {})
            pid = d.get("PositionID") or item.get("MatchedObjectId")
            if pid in seen:
                continue
            seen.add(pid)
            title = d.get("PositionTitle", "")
            details = (d.get("UserArea") or {}).get("Details") or {}
            text = " ".join(filter(None, [d.get("QualificationSummary"), details.get("JobSummary"),
                                          " ".join(details.get("MajorDuties") or []),
                                          (details.get("Requirements") or ""), details.get("Education") or ""]))
            if re.search(r"\b(ph\.?d|doctoral|law student|graduate student|medical student)\b", title, re.I):
                continue
            pay = ""
            rem = (d.get("PositionRemuneration") or [{}])[0]
            if rem.get("MinimumRange"):
                lo, hi = float(rem["MinimumRange"]), float(rem.get("MaximumRange") or 0)
                unit = {"PH": "per hour", "PA": "per year"}.get(rem.get("RateIntervalCode"), "")
                pay = (f"${lo:,.2f}".rstrip("0").rstrip(".") if lo < 1000 else f"${lo:,.0f}") + \
                      (f"–${hi:,.0f}" if hi and hi != lo and lo >= 1000 else (f"–${hi:,.2f}" if hi and hi != lo else "")) + (" " + unit if unit else "")
            close = (d.get("ApplicationCloseDate") or "")[:10]
            row = build(id=_sid("usaj", pid), source="usajobs", company=d.get("OrganizationName") or d.get("DepartmentName", ""),
                        title=title, link=(d.get("ApplyURI") or [d.get("PositionURI")])[0] or d.get("PositionURI", ""),
                        location=d.get("PositionLocationDisplay", ""), text=text, pay_hint=pay, deadline=close, org="gov")
            row["type"] = "Internship"
            rows.append(row)
    return rows


# --- The hand-checked Google Sheet (curated by the nightly Claude task) -----
G = {"Business and Economics": "BUS", "Computer Science, Math and Data": "CS", "Engineering": "ENG",
     "Biology and Health": "BIO", "Physical and Environmental Sciences": "SCI", "Psychology and Social Sciences": "PSY",
     "Political Science, Law and Policy": "POL", "Communications, Media and Journalism": "COM",
     "Arts, Design and Humanities": "ART", "Education and Human Development": "EDU", "All majors": "ANY"}
ORG = {"Company": "company", "Government": "gov", "Nonprofit": "nonprofit", "University": "school"}
CIT = {"U.S. citizens only": "us", "U.S. citizens or permanent residents": "uspr", "Work authorization required": "auth"}


def _date(s):
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d", "%b %d, %Y", "%B %d, %Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def _short(text, limit=140):
    """First sentence or two of a note, never cut mid-sentence."""
    out = ""
    for sent in re.split(r"(?<=[.!?])\s+", (text or "").strip()):
        if len(out) + len(sent) > limit:
            break
        out = (out + " " + sent).strip()
    return out or None


def _decide(r):
    from classify import decision_from_text
    stated = _date(r.get("Decisions by"))
    if stated:
        return stated
    return decision_from_text(" ".join([r.get("Eligibility notes") or "", r.get("Dates and term") or "", r.get("Source note") or ""])) or None


def curated_from_csv(text, tags_by_id=None):
    """Rows from the sheet's Listings tab, published as CSV. Same columns as the sheet (A to AC)."""
    from classify import BIG_CITIES, pay_from_text, tags_for
    tags_by_id = tags_by_id or {}
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        rid = (r.get("ID") or "").strip()
        if not rid or not r.get("Organization"):
            continue
        group = G.get((r.get("Major group") or "").strip(), "ANY")
        pay = (r.get("Pay") or "").strip()
        letters = (r.get("Letters needed") or "").strip()
        loc = (r.get("Location") or "").strip()
        _, hourly = pay_from_text(pay)
        big = re.findall(r"\$(\d{1,3}(?:,\d{3})+)", pay)
        rows.append(dict(
            id="cur-" + rid.lower(), source="curated", status=(r.get("Status") or "Open").strip(),
            co=r["Organization"].strip(), role=(r.get("Program or role") or "").strip(),
            type=(r.get("Type") or "Internship").strip(), grp=group,
            also=[G[a.strip()] for a in (r.get("Also fits") or "").split(";") if a.strip() in G],
            tags=tags_by_id.get(rid) or tags_for((r.get("Field") or "") + " " + (r.get("Program or role") or ""), "", group),
            yrs="".join("Y" if (r.get(k) or "").strip() == "Y" else "?" if (r.get(k) or "").strip() == "?" else "-" for k in ("Fr", "So", "Jr", "Sr")),
            pay=pay, loc=loc, due=_date(r.get("Deadline")), link=(r.get("Apply link") or "").strip(),
            org=ORG.get((r.get("Employer type") or "").strip()),
            city=any(c.lower() in loc.lower() for c in BIG_CITIES),
            hp=hourly >= 26 or any(int(b.replace(",", "")) >= 6000 for b in big),
            partly=(r.get("Verified") or "").strip() == "Partly",
            opens=(r.get("Status") or "").strip() == "Opens soon",
            gpa=float(r["Minimum GPA"]) if re.fullmatch(r"\d(\.\d+)?", (r.get("Minimum GPA") or "").strip()) else None,
            cit=CIT.get((r.get("Citizenship") or "").strip()),
            letters=letters or None, needs=(r.get("What you need") or "").strip() or None,
            covered=[x.strip() for x in (r.get("Costs covered") or "").split(";") if x.strip() in ("Housing", "Travel", "Meals")],
            schools=[x.strip() for x in (r.get("Schools") or "").split(";") if x.strip()],
            note=_short(r.get("Eligibility notes")),
            decide=_decide(r),
        ))
    return rows


def content_hash(row):
    keep = {k: row.get(k) for k in ("co", "role", "pay", "loc", "due", "link", "status", "yrs")}
    return hashlib.sha1(repr(sorted(keep.items())).encode()).hexdigest()[:12]
