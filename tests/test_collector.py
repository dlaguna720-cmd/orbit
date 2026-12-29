"""Runs the collector logic against sample feeds shaped like the real APIs.
python -m pytest tests -q"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import classify  # noqa: E402
import sources  # noqa: E402
import collect  # noqa: E402

GH = {"jobs": [
    {"id": 1, "title": "Software Engineering Intern (Summer 2027)", "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
     "location": {"name": "San Francisco, CA"}, "departments": [{"name": "Engineering"}], "application_deadline": None,
     "content": "&lt;p&gt;Open to sophomores and juniors graduating between December 2028 and June 2029.&lt;/p&gt;&lt;p&gt;The hourly rate for this role is $45 - $52 per hour. Must be authorized to work in the U.S. without sponsorship.&lt;/p&gt;"},
    {"id": 2, "title": "Paid Growth Lead, International", "absolute_url": "x", "location": {"name": "New York, NY"}, "content": ""},
    {"id": 3, "title": "Finance Intern, Summer 2026", "absolute_url": "x", "location": {"name": "Chicago, IL"}, "content": ""},
    {"id": 4, "title": "Marketing Intern", "absolute_url": "https://boards.greenhouse.io/acme/jobs/4", "location": {"name": "London, UK"}, "content": ""},
    {"id": 5, "title": "PhD Research Intern, Machine Learning", "absolute_url": "x", "location": {"name": "Remote - US"}, "content": ""},
    {"id": 6, "title": "Brand Marketing Intern", "absolute_url": "https://boards.greenhouse.io/acme/jobs/6", "location": {"name": "Remote (US)"},
     "departments": [{"name": "Marketing"}], "content": "Minimum 3.0 GPA. Applications close March 1, 2027. Open to freshmen and sophomores."},
    {"id": 7, "title": "Senior Manager, Intern Programs", "absolute_url": "x", "location": {"name": "Austin, TX"}, "content": ""},
]}
LV = [{"id": "abc", "text": "Environmental Field Intern", "hostedUrl": "https://jobs.lever.co/foo/abc", "country": "US",
       "categories": {"location": "Oakland, CA", "commitment": "Internship", "team": "Environmental"},
       "descriptionPlain": "Rising juniors and seniors in geology or environmental science.", "lists": [{"text": "Pay", "content": "<li>$24 per hour</li>"}]},
      {"id": "def", "text": "Account Executive", "hostedUrl": "x", "country": "US", "categories": {"location": "Boston, MA"}}]
AB = {"jobs": [{"id": "z1", "title": "Product Design Intern", "jobUrl": "https://jobs.ashbyhq.com/bar/z1", "isListed": True,
                "employmentType": "Intern", "location": "New York, NY", "department": "Design",
                "address": {"postalAddress": {"addressCountry": "United States"}},
                "descriptionPlain": "This is not an unpaid internship.", "compensation": {"compensationTierSummary": "$38 – $42 per hour"}},
               {"id": "z2", "title": "Data Science Intern", "jobUrl": "x", "isListed": False, "location": "NYC"}]}


def fake(payload):
    def f(url, **kw):
        return payload
    return f


def test_greenhouse(monkeypatch):
    monkeypatch.setattr(sources, "_get", fake(GH))
    rows = sources.greenhouse({"name": "Acme", "token": "acme"})
    titles = [r["role"] for r in rows]
    assert titles == ["Software Engineering Intern (Summer 2027)", "Brand Marketing Intern"], titles
    swe, mkt = rows
    assert swe["grp"] == "CS" and swe["pay"] == "$45–$52 per hour" and swe["hp"] and swe["cit"] == "auth"
    assert swe["yrs"] == "-YY-", swe["yrs"]
    assert swe["city"] and swe["link"].endswith("/1")
    assert mkt["grp"] == "BUS" and "Marketing" in mkt["tags"] and mkt["gpa"] == 3.0
    assert mkt["due"] == "2027-03-01" and mkt["yrs"] == "YY--"


def test_lever(monkeypatch):
    monkeypatch.setattr(sources, "_get", fake(LV))
    rows = sources.lever({"name": "Foo", "token": "foo"})
    assert len(rows) == 1
    r = rows[0]
    assert r["grp"] == "SCI" and r["pay"] == "$24 per hour" and not r["hp"]
    assert r["yrs"] == "-YY-", r["yrs"]  # rising juniors and seniors = current sophomores and juniors


def test_ashby(monkeypatch):
    monkeypatch.setattr(sources, "_get", fake(AB))
    rows = sources.ashby({"name": "Bar", "token": "bar"})
    assert [r["role"] for r in rows] == ["Product Design Intern"]
    assert rows[0]["grp"] == "ART" and rows[0]["hp"] and "$38" in rows[0]["pay"]


def test_curated_csv():
    import csv, io
    hdr = ["ID","Status","Organization","Program or role","Type","Major group","Also fits","Field","Fr","So","Jr","Sr","Pay","Location","Deadline","Days left","Dates and term","Eligibility notes","Apply link","Verified","Last checked","Source note","Schools","Employer type","What you need","Letters needed","Minimum GPA","Citizenship","Costs covered"]
    row = ["O-051","Open","Washington University in St. Louis","Amgen Scholars Program 2027","Research program","Biology and Health","Physical and Environmental Sciences; Engineering","Biomedical research","","Y","Y","Y","$5,000 stipend","St. Louis, MO (on site)","Feb 1, 2027","45","","note","https://dbbs.wustl.edu/x","Yes","Dec 17, 2026","","","University","","2","3.2","U.S. citizens or permanent residents","Housing; Travel; Meals"]
    buf = io.StringIO(); w = csv.writer(buf); w.writerow(hdr); w.writerow(row)
    r = sources.curated_from_csv(buf.getvalue())[0]
    assert r["id"] == "cur-o-051" and r["grp"] == "BIO" and r["also"] == ["SCI", "ENG"] and r["yrs"] == "-YYY"
    assert r["due"] == "2027-02-01" and r["gpa"] == 3.2 and r["cit"] == "uspr" and r["covered"] == ["Housing", "Travel", "Meals"]
    assert r["letters"] == "2" and r["org"] == "school"
    s = collect.to_site(r)
    assert s["group"] == "BIO" and s["letters"] == 2 and "auto" not in s


def test_dedupe_prefers_curated():
    a = {"source": "greenhouse", "co": "Gallup", "role": "Data Science Intern, Summer 2027", "loc": "Omaha, NE"}
    b = {"source": "curated", "co": "Gallup", "role": "Data Science Intern (Summer 2027)", "loc": "Omaha"}
    out = collect.dedupe([a, b])
    assert len(out) == 1 and out[0]["source"] == "curated"


def test_unpaid_skipped():
    assert not classify.is_undergrad_internship("Marketing Intern", "This is an unpaid internship for credit.")
    assert classify.is_undergrad_internship("Marketing Intern", "This is not an unpaid internship.")


def test_years_from_grad_year():
    assert classify.years_for("Candidates graduating in 2030") == "Y---"
    assert classify.years_for("No year info here") == "????"
    assert classify.years_for("Senior software engineer mentors interns") == "????"


def test_decision_dates():
    assert classify.decision_from_text("Acceptance notifications by February 15.").endswith("-02-15")
    assert classify.decision_from_text("Decisions will be sent in mid-March 2027") == "2027-03-15"
    assert classify.decision_from_text("Apply by March 1") == ""


def test_reminder_items():
    import reminders
    from datetime import date
    today = date(2027, 1, 8)
    listings = {"a": {"co": "Fred Hutch", "role": "SURP", "due": "2027-01-10", "link": "https://x"},
                "b": {"co": "NIH", "role": "SIP", "due": "2027-01-08"},
                "c": {"co": "Yale", "role": "Amgen", "due": "2027-02-01", "decide": None},
                "d": {"co": "Gallup", "role": "Data", "due": "2027-01-09"}}
    state = {"mine": {"a": "saved", "b": "saved", "c": "applied", "d": "saved"}, "apps": {"c": {"on": "2026-12-20", "decide": "2027-01-08"}}}
    items = reminders.build_items(state, listings, today)
    kinds = sorted((i["id"], i["kind"]) for i in items)
    assert kinds == [("a", "two_days"), ("b", "today"), ("c", "decision")], kinds


def test_upsert_rows_share_keys(monkeypatch):
    sent = []
    class R:
        status_code = 201
        text = ""
    monkeypatch.setattr(collect.requests, "post", lambda url, json=None, **k: (sent.append(json), R())[1])
    db = collect.Supa("https://x.supabase.co", "sb_secret_test")
    assert "Authorization" not in db.h
    db.upsert([{"id": "a", "source": "greenhouse", "co": "A", "role": "R", "grp": "CS"},
               {"id": "b", "source": "curated", "co": "B", "role": "S", "grp": "BUS", "partly": True, "schools": ["UCLA"]}])
    keys = [set(r) for r in sent[0]]
    assert keys[0] == keys[1] and sent[0][0]["schools"] == [] and sent[0][1]["partly"] is True


def test_discover_end_to_end(monkeypatch, tmp_path):
    import shutil, discover
    root = tmp_path / "collector"; root.mkdir()
    (root / "companies.yaml").write_text("# header\ncompanies:\n- name: Gallup\n  ats: greenhouse\n  token: gallup\n  groups: [PSY]\n")
    (root / "candidates.txt").write_text("# c\nAcme Robotics|ENG\nAcme Robotics|ENG\nGallup|PSY\nNope Co|BUS\nShopco|BUS\n")
    monkeypatch.setattr(discover, "ROOT", root)
    def fake_get(url, **kw):
        if url.endswith("/boards/acmerobotics"):
            return {"name": "Acme Robotics"}
        if url.endswith("/boards/acmerobotics/jobs"):
            return {"jobs": [{"title": "Robotics Intern"}, {"title": "Engineer"}]}
        if "lever.co/v0/postings/shopco" in url:
            return [{"text": "Marketing Intern", "descriptionPlain": "Join Shopco as an intern."}]
        return None
    monkeypatch.setattr(discover, "get", fake_get)
    monkeypatch.setattr(sys, "argv", ["discover.py"])
    discover.main()
    import yaml
    names = [(c["name"], c["ats"], c["token"]) for c in yaml.safe_load((root / "companies.yaml").read_text())["companies"]]
    assert ("Acme Robotics", "greenhouse", "acmerobotics") in names and ("Shopco", "lever", "shopco") in names
    assert len(names) == 3


def test_lever_name_check(monkeypatch):
    import discover
    monkeypatch.setattr(discover, "get", lambda url, **k: [{"text": "Intern", "descriptionPlain": "Runway Financial builds tools"}])
    assert discover.try_lever("Runway Financial", "runway") == ["Intern"]
    assert discover.try_lever("Gimlet", "gimlet") is None


def test_close_stale_encodes_time(monkeypatch):
    seen = {}
    class R:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return []
    def fake_patch(url, params=None, **k):
        seen["url"], seen["params"] = url, params
        return R()
    monkeypatch.setattr(collect.requests, "patch", fake_patch)
    collect.Supa("https://x.supabase.co", "sb_secret_t").close_stale(7)
    assert "+" not in seen["params"]["last_seen"] and seen["params"]["last_seen"].endswith("Z")


def test_weekly_picks():
    from datetime import date
    import reminders
    st = {"profile": {"major": "PSY", "year": "2"}, "mine": {"a": "saved"}}
    fresh = [
        {"id": "a", "co": "A", "role": "r", "grp": "PSY", "also": [], "yrs": "YYYY", "due": ""},
        {"id": "b", "co": "B", "role": "r", "grp": "PSY", "also": [], "yrs": "Y-YY", "due": ""},
        {"id": "c", "co": "C", "role": "r", "grp": "CS", "also": ["PSY"], "yrs": "?YYY", "due": "2027-02-01"},
        {"id": "d", "co": "D", "role": "r", "grp": "BUS", "also": [], "yrs": "YYYY", "due": ""},
        {"id": "e", "co": "E", "role": "r", "grp": "PSY", "also": [], "yrs": "YYYY", "due": "2026-01-01"},
        {"id": "f", "co": "F", "role": "r", "grp": "ART", "also": ["ANY"], "yrs": "YYYY", "due": ""},
    ]
    got = [l["id"] for l in reminders.weekly_picks(st, fresh, date(2026, 12, 28))]
    assert got == ["c", "f"]


def test_summary_from_text():
    from classify import summary_from_text
    t = ("About Acme: We build rockets for everyone and have offices worldwide. "
         "What you'll do: Help the finance team build forecasts for new launches. Present your findings to leaders at the end of summer. "
         "Qualifications: currently enrolled.")
    s = summary_from_text(t)
    assert s.startswith("Help the finance team") and len(s) <= 280
    assert summary_from_text("") == ""
    long = "Intern will " + "do many things " * 40
    assert len(summary_from_text(long)) <= 281


def test_summary_trims_leading_punctuation():
    from classify import summary_from_text
    s = summary_from_text("In the role, you will build dashboards for the sales team and present to leaders every week.")
    assert s[0].isupper() and not s.startswith(",")


def test_legal_titles_go_to_law_and_policy():
    from classify import groups_for
    top, also = groups_for("Legal Intern, Tax", "Legal")
    assert top == "POL" and "BUS" in also
    assert groups_for("Government Affairs Intern", "Public Policy")[0] == "POL"
    assert groups_for("Software Engineer Intern", "Engineering")[0] == "CS"
    assert groups_for("Finance Intern", "Finance", "comply with policy")[0] == "BUS"


def test_law_student_only_roles_are_dropped():
    from classify import is_undergrad_internship
    assert not is_undergrad_internship("Summer 2027 Legal Intern, Capital Punishment Project", "We seek 1L and 2L law students for the summer.")
    assert is_undergrad_internship("Summer 2027 Undergraduate Intern, Speech, Privacy and Technology Project", "Applicants must be matriculated undergraduate students.")
    assert is_undergrad_internship("Legal Intern, Tax", "Open to undergraduate students interested in law school.")


def test_reminders_keep_hand_checked_listings():
    import re
    src = open("collector/reminders.py").read()
    assert 'startswith("c")' not in src
    assert re.fullmatch(r"c\d+", "c1735000000") and not re.fullmatch(r"c\d+", "cur-o-150")
