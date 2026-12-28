"""Daily reminder emails for signed-in students who left reminders on.

One email per student per day at most, listing:
  - saved internships due in 2 days, or due today
  - applications whose decision date is today
Sends from a Gmail account with an app password (no domain needed while Orbit is small).

Environment: SUPABASE_URL, SUPABASE_SERVICE_KEY, SMTP_USER (your Gmail address),
SMTP_PASS (a Gmail app password), SITE_URL (your Orbit address), optional TZ_NAME.
  python collector/reminders.py --dry-run   # print what would be sent
"""
import argparse
import os
import smtplib
import sys
from datetime import datetime, timedelta
from email.message import EmailMessage
from zoneinfo import ZoneInfo

import requests

APPLIED = {"applied", "interview"}


class Supa:
    def __init__(self, url, key):
        self.url = url.rstrip("/")
        self.h = {"apikey": key, "Content-Type": "application/json"}
        if not key.startswith("sb_"):  # older JWT-style keys also go in Authorization; new sb_secret keys must not
            self.h["Authorization"] = f"Bearer {key}"

    def get(self, path, **params):
        r = requests.get(f"{self.url}/rest/v1/{path}", params=params, headers=self.h, timeout=60)
        r.raise_for_status()
        return r.json()

    def users(self):
        out, page = {}, 1
        while True:
            r = requests.get(f"{self.url}/auth/v1/admin/users", params={"page": page, "per_page": 1000}, headers=self.h, timeout=60)
            r.raise_for_status()
            us = r.json().get("users", [])
            out.update({u["id"]: u.get("email") for u in us})
            if len(us) < 1000:
                return out
            page += 1

    def mark_sent(self, rows):
        if rows:
            requests.post(f"{self.url}/rest/v1/reminders_sent", json=rows, timeout=60,
                          headers={**self.h, "Prefer": "resolution=ignore-duplicates,return=minimal"}).raise_for_status()


def fmt(iso):
    return datetime.fromisoformat(iso).strftime("%b %-d")


def build_items(state, listings, today):
    t0, t2 = today.isoformat(), (today + timedelta(days=2)).isoformat()
    mine, apps = state.get("mine") or {}, state.get("apps") or {}
    custom = {c["id"]: {"co": c.get("co"), "role": c.get("role"), "due": c.get("dueISO"), "link": c.get("link")} for c in state.get("custom") or []}
    items = []
    for lid, st in mine.items():
        l = listings.get(lid) or custom.get(lid)
        if not l:
            continue
        due = l.get("due")
        if st == "saved" and due in (t0, t2):
            kind = "today" if due == t0 else "two_days"
            items.append({"id": lid, "kind": kind, "text": f"{'Due TODAY' if kind == 'today' else 'Due in 2 days (' + fmt(due) + ')'}: {l['role']} at {l['co']}", "link": l.get("link")})
        decide = (apps.get(lid) or {}).get("decide") or l.get("decide")
        if st in APPLIED and decide == t0:
            items.append({"id": lid, "kind": "decision", "text": f"Decisions expected today: {l['role']} at {l['co']}. Check your email and the application portal.", "link": l.get("link")})
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    url, key = os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_SERVICE_KEY")
    if not (url and key):
        sys.exit("SUPABASE_URL and SUPABASE_SERVICE_KEY are required.")
    site = os.environ.get("SITE_URL", "")
    today = datetime.now(ZoneInfo(os.environ.get("TZ_NAME", "America/Los_Angeles"))).date()
    db = Supa(url, key)

    states = db.get("user_state", select="user_id,state", reminders="eq.true")
    if not states:
        print("No students with reminders on.")
        return
    ids = sorted({lid for s in states for lid in (s["state"].get("mine") or {}) if not lid.startswith("c")})
    listings = {}
    for i in range(0, len(ids), 150):
        chunk = ",".join(f'"{x}"' for x in ids[i:i + 150])
        for l in db.get("listings", select="id,co,role,due,decide,link", id=f"in.({chunk})"):
            listings[l["id"]] = l
    sent = {(r["user_id"], r["listing_id"], r["kind"]) for r in db.get("reminders_sent", select="user_id,listing_id,kind", sent_at=f"gte.{(today - timedelta(days=3)).isoformat()}")}
    emails = db.users()

    smtp = None
    if not a.dry_run:
        smtp = smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30)
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"])
    n_mail = 0
    for s in states:
        uid, to = s["user_id"], emails.get(s["user_id"])
        items = [it for it in build_items(s["state"], listings, today) if (uid, it["id"], it["kind"]) not in sent]
        if not to or not items:
            continue
        lines = ["Hi! Here's what's coming up in your Orbit list:", ""]
        for it in items:
            lines.append("- " + it["text"])
            if it.get("link"):
                lines.append("  " + it["link"])
        lines += ["", (f"Open Orbit: {site}" if site else None), "", "You get this because reminders are on in your Orbit account. To stop them, sign in to Orbit and uncheck the reminder box."]
        msg = EmailMessage()
        msg["Subject"] = f"Orbit: {len(items)} internship reminder{'s' if len(items) > 1 else ''} for {today:%b %-d}"
        msg["From"] = f"Orbit <{os.environ.get('SMTP_USER', 'orbit@example.com')}>"
        msg["To"] = to
        msg.set_content("\n".join(x for x in lines if x is not None))
        if a.dry_run:
            print("----", to, "\n" + msg.get_content())
        else:
            smtp.send_message(msg)
            db.mark_sent([{"user_id": uid, "listing_id": it["id"], "kind": it["kind"]} for it in items])
        n_mail += 1
    if smtp:
        smtp.quit()
    print(f"{'Would send' if a.dry_run else 'Sent'} {n_mail} reminder email(s).")


if __name__ == "__main__":
    main()
