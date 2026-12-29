"""Turns a raw job posting into an Orbit listing: decides whether it is an
undergraduate internship, and tags major group, interests, class years, pay,
citizenship, GPA and deadline from the posting's own text. Nothing is guessed:
when the text doesn't say, the field stays blank or "?"."""
import html
import re
from datetime import date, datetime

TODAY = date.today()

# --- Is this an internship an undergrad can apply to? ---------------------
INTERN_RE = re.compile(
    r"\b(intern|interns|internship|internships|co-?op|summer analyst|summer scholar|"
    r"summer (?:undergraduate|student) (?:program|research)|apprentice(?:ship)?|"
    r"explore (?:program|intern)|sophomore (?:summit|program|internship)|"
    r"freshman (?:program|internship)|early (?:insight|career) program)\b", re.I)
GRAD_ONLY_RE = re.compile(
    r"\b(ph\.?\s?d|doctoral|postdoc|post-doc|mba|j\.?d\.?|law student|law school|"
    r"master'?s|graduate student|graduate intern|medical student|pharm\.?d|residency|"
    r"m\.d\.|mfa)\b", re.I)
# "Legal Intern" and "Law Clerk" posts are usually for law students; drop them when the text says so.
LAW_STUDENT_ROLE = re.compile(r"\b(legal intern|law clerk|legal fellow|summer associate|law intern)\b", re.I)
LAW_STUDENT_TEXT = re.compile(r"\b(law students?|law school students?|students? (?:currently )?enrolled in (?:an? )?(?:aba[- ]accredited )?law school|j\.?d\.? (?:students?|candidates?)|1ls?|2ls?|3ls?|first-year law|second-year law)\b", re.I)
NOT_STUDENT_RE = re.compile(r"\b(senior|staff|principal|director|manager|head of|lead|"
                            r"vp|vice president|internal|international|recruiter for intern)\b", re.I)
UNPAID_RE = re.compile(r"(?<!not an )(?<!not a )\bunpaid (?:internship|position|role|opportunity)\b|"
                       r"\b(?:this|the) (?:role|position|internship) is unpaid\b|\bvolunteer (?:position|role)\b|"
                       r"for (?:academic )?credit only", re.I)

US_STATES = ("Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|"
             "Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|"
             "Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|"
             "New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|"
             "South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|"
             "Wisconsin|Wyoming|District of Columbia|Puerto Rico")
US_ABBR = ("AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|"
           "NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC|PR")
US_RE = re.compile(rf"\b(United States|U\.S\.A?\.?|USA|US|{US_STATES})\b|,\s*({US_ABBR})\b|"
                   r"\b(San Francisco|New York|NYC|Los Angeles|Chicago|Boston|Seattle|Austin|Denver|Atlanta|"
                   r"Washington,? D\.?C|Bay Area|Silicon Valley|Brooklyn|Philadelphia|Miami|Dallas|Houston|"
                   r"San Diego|San Jose|Palo Alto|Mountain View|Menlo Park|Pittsburgh|Portland|Phoenix|"
                   r"Salt Lake City|Minneapolis|Detroit|Nashville|Raleigh|Charlotte)\b")
NON_US_RE = re.compile(r"\b(Canada|Toronto|Vancouver|Montreal|London|United Kingdom|UK|Ireland|Dublin|India|"
                       r"Bangalore|Bengaluru|Hyderabad|Amsterdam|Rotterdam|Utrecht|Eindhoven|Singapore|Germany|Berlin|Munich|France|Paris|Netherlands|"
                       r"Amsterdam|Spain|Madrid|Barcelona|Poland|Warsaw|Japan|Tokyo|Australia|Sydney|Melbourne|"
                       r"Brazil|Mexico|Israel|Tel Aviv|China|Hong Kong|Korea|Seoul|Philippines|Manila|"
                       r"Switzerland|Zurich|Sweden|Stockholm|Denmark|Italy|Portugal|Lisbon|Argentina|Colombia|"
                       r"Chile|Costa Rica|EMEA|APAC|LATAM)\b", re.I)


def clean(text):
    """HTML (possibly escaped twice, as Greenhouse does) to plain text."""
    if not text:
        return ""
    t = html.unescape(html.unescape(text))
    t = re.sub(r"<(br|/p|/li|/div|/h\d)[^>]*>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"[ \t\r\f\v]+", " ", t).strip()


def is_us(location, country=""):
    loc = location or ""
    if country:
        c = country.strip().upper()
        if c in ("US", "USA", "UNITED STATES", "UNITED STATES OF AMERICA"):
            return True
        if c:
            return False
    if re.search(r"\b(United States|USA|U\.S\.A?)\b", loc):
        return True
    if NON_US_RE.search(loc):
        return False
    if US_RE.search(loc):
        return True
    return bool(re.search(r"\bremote\b", loc, re.I)) and not NON_US_RE.search(loc)


def stale(title, text):
    """True when the posting is for a past cycle (names 2025 or 2026 and not 2027 or later)."""
    blob = title + " " + text[:600]
    future = re.search(r"\b20(2[7-9]|3\d)\b", blob)
    past = re.search(r"\b(?:fall|summer|winter|spring)\s*(?:of\s*)?(2025|2026)\b|\b(2025|2026)\s*(?:summer|intern)", blob, re.I)
    return bool(past) and not future


def is_undergrad_internship(title, text=""):
    if not INTERN_RE.search(title):
        return False
    if NOT_STUDENT_RE.search(re.sub(r"\binternships?\b|\binterns?\b", "", title, flags=re.I)):
        return False
    if GRAD_ONLY_RE.search(title):
        return False
    if LAW_STUDENT_ROLE.search(title) and not re.search(r"undergrad", title, re.I) and LAW_STUDENT_TEXT.search(text[:5000]) \
            and not re.search(r"undergraduate|college students", text[:5000], re.I):
        return False
    if UNPAID_RE.search(title + " " + text[:3000]):
        return False
    if stale(title, text):
        return False
    return True


# --- Major groups and interests --------------------------------------------
GROUPS = {
    "CS":  r"software|developer|computer science|machine learning|\bml\b|\bai\b|artificial intelligence|data scien|"
           r"data analy|data engineer|analytics engineer|backend|front-?end|full-?stack|\bsre\b|devops|cyber|"
           r"security engineer|infrastructure|mobile engineer|ios|android|quantitative developer|algorithm",
    "ENG": r"mechanical|electrical|civil|chemical engineer|aerospace|hardware|manufacturing|industrial engineer|"
           r"structural|systems engineer|controls|propulsion|avionics|robotics|process engineer|"
           r"field engineer|construction|project engineer|engineering intern|geotechnical|reliability|\\bengineering\\b",
    "BUS": r"finance|financial|accounting|accountant|audit|tax\b|investment|banking|equity|trading|trader|"
           r"quantitative research|economics|consult|strategy|business operations|bizops|sales|account manager|"
           r"business development|supply chain|procurement|operations|product manag|real estate|risk|"
           r"actuar|treasury|fp&a|corporate development|marketing|growth|revenue|customer success|brand",
    "COM": r"communications|\bpr\b|public relations|journalis|editorial|content|social media|copywrit|writer|"
           r"reporter|newsroom|media|video produc|podcast|publishing",
    "ART": r"design|designer|\bux\b|\bui\b|graphic|illustrat|creative|animation|art\b|museum|curator|"
           r"photograph|film|music|fashion|architecture|game art",
    "BIO": r"biolog|biotech|lab |laboratory|clinical|health|medical|pharma|chemistry|biochem|genomic|"
           r"neuroscien|life science|immunolog|bioinformatic|nursing|public health|regulatory affairs",
    "SCI": r"physic|environment|sustainab|climate|energy|geolog|geoscien|ocean|marine|earth scien|ecolog|"
           r"astronom|materials scien|chemist|hydrolog|agricult|wildlife",
    "PSY": r"psycholog|people analytics|human resources|\bhr\b|talent|recruit|user research|ux research|"
           r"behavioral|social scien|sociolog|anthropolog|people operations|learning and development",
    "POL": r"policy|government|legal|law\b|compliance|paralegal|public affairs|legislat|advocacy|regulatory|"
           r"political|civic|trust and safety|litigation|attorney|counsel|court|judicial|justice|civil rights|"
           r"immigration|public interest|government relations|public sector|privacy|ethics|contracts",
    "EDU": r"educat|teach|tutor|curriculum|instruction|learning experience|youth|school|academic program",
}
GROUP_RE = {k: re.compile(v, re.I) for k, v in GROUPS.items()}
# A legal or policy word in the job title decides the group, even when finance or tech words also appear.
LEGAL_TITLE = re.compile(r"\b(legal|paralegal|litigation|attorney|counsel|law clerk|public policy|policy intern|"
                         r"government (?:affairs|relations)|public affairs|legislative|judicial|court)\b", re.I)

TAGS = [("Finance", r"financ|accounting|audit|bank|invest|trading|equity|tax\b|treasury|actuar|economics"),
        ("Marketing", r"marketing|brand|growth|advertis|sales|social media"),
        ("Media", r"communications|journalis|media|content|editorial|video|podcast|public relations"),
        ("Law", r"legal|law\b|paralegal|compliance|litigation|attorney|counsel|court|judicial|justice"),
        ("Policy", r"policy|government|public affairs|advocacy|legislat|civic|public sector"),
        ("Research", r"research"),
        ("Health", r"health|medical|clinical|pharma|biotech|patient"),
        ("Tech", r"software|data|machine learning|\bai\b|developer|cyber|engineer(?:ing)? intern.*software|cloud"),
        ("Engineering", r"engineer"),
        ("Environment", r"environment|sustainab|climate|energy|ocean|marine|ecolog"),
        ("Arts", r"design|ux\b|graphic|creative|art\b|museum|film|music|animation"),
        ("Education", r"educat|teach|tutor|curriculum|youth"),
        ("Science", r"science|physic|chemi|biolog|lab\b|laboratory|geolog|astronom|math")]
TAG_RE = [(t, re.compile(p, re.I)) for t, p in TAGS]
GROUP_DEFAULT_TAG = {"BUS": "Finance", "CS": "Tech", "ENG": "Engineering", "BIO": "Health", "SCI": "Science",
                     "PSY": "Research", "POL": "Policy", "COM": "Media", "ART": "Arts", "EDU": "Education"}


def groups_for(title, dept="", text=""):
    scores = {}
    for g, rx in GROUP_RE.items():
        s = 3 * len(rx.findall(title)) + 2 * len(rx.findall(dept)) + min(len(rx.findall(text[:4000])), 3) * 0.5
        if s:
            scores[g] = s
    if not scores:
        return "BUS", []
    ranked = sorted(scores, key=lambda g: -scores[g])
    if LEGAL_TITLE.search(title) and "POL" in scores and ranked[0] != "POL":
        ranked.remove("POL")
        ranked.insert(0, "POL")
        scores["POL"] = max(scores.values()) + 1
    top = ranked[0]
    also = [g for g in ranked[1:3] if scores[g] >= 2]
    return top, also


def tags_for(title, dept, group):
    blob = title + " " + dept
    tags = [t for t, rx in TAG_RE if rx.search(blob)]
    if "Tech" in tags and "Engineering" in tags and group == "CS":
        tags.remove("Engineering")
    return (tags or [GROUP_DEFAULT_TAG.get(group, "Research")])[:3]


# --- Class years ------------------------------------------------------------
def academic_year_end():
    """Spring year of the current school year (Dec 2026 -> 2027)."""
    return TODAY.year + 1 if TODAY.month >= 7 else TODAY.year


def years_for(text):
    """4-char string Fr/So/Jr/Sr: Y = can apply, ? = not stated, - = not eligible.
    Only marks Y when the posting names the class year or a graduation year."""
    t = text.lower()
    yes = set()
    words = {"freshm": 0, "first-year": 0, "first year": 0, "sophomore": 1, "second-year": 1, "second year": 1,
             "junior": 2, "third-year": 2, "third year": 2, "senior": 3, "final-year": 3, "fourth-year": 3}
    for w, i in words.items():
        for m in re.finditer(rf"\b(rising\s+)?{re.escape(w)}", t):
            pre = t[max(0, m.start() - 30):m.start()]
            if re.search(r"\b(senior|junior)\s*$", w) and re.search(r"\b(software|engineer|analyst|associate)\b", t[m.end():m.end() + 15]):
                continue  # "senior engineer" etc.
            if "not open to" in pre or "no " in pre[-4:]:
                continue
            rising = bool(m.group(1)) or bool(re.search(
                r"rising\s+(?:(?:freshm\w*|sophomores?|juniors?|seniors?|first-years?|second-years?|third-years?)[\s,]*(?:and|or|&)?\s*)+$", pre))
            yes.add(i - 1 if rising else i)
    end = academic_year_end()
    for m in re.finditer(r"graduat\w*[^.\n]{0,60}?\b(20\d\d)\b(?:[^.\n]{0,20}?\b(?:and|-|–|to|or)\s*(?:\w+\s)?(20\d\d))?", t):
        y1 = int(m.group(1)); y2 = int(m.group(2) or y1)
        for y in range(min(y1, y2), max(y1, y2) + 1):
            i = 3 - (y - end)  # graduating this spring = senior
            if 0 <= i <= 3:
                yes.add(i)
    yes = {i for i in yes if 0 <= i <= 3}
    if not yes:
        return "????"
    return "".join("Y" if i in yes else "-" for i in range(4))


# --- Pay, citizenship, GPA, deadline ----------------------------------------
MONEY = r"\$\s?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d{1,2})?)\s?(k)?"
PAY_RE = re.compile(MONEY + r"(?:\s*(?:-|–|—|to)\s*" + MONEY + r")?\s*(?:usd\s*)?(?:/|per|an|a)?\s*(hour|hr|hourly|year|yr|annually|annual|week|month)?", re.I)


def _num(s, k):
    v = float(s.replace(",", ""))
    return v * 1000 if k else v


def pay_from_text(text):
    """Returns (display, hourly_estimate) from the first sensible money range in text."""
    for m in PAY_RE.finditer(text or ""):
        lo = _num(m.group(1), m.group(2))
        hi = _num(m.group(3), m.group(4)) if m.group(3) else None
        unit = (m.group(5) or "").lower()
        ctx = text[max(0, m.start() - 80):m.end() + 40].lower()
        if not unit:
            if re.search(r"hour|hourly", ctx):
                unit = "hour"
            elif re.search(r"salary|annual|per year|base pay", ctx) and lo > 1000:
                unit = "year"
        if unit in ("hour", "hr", "hourly") and 10 <= lo <= 150:
            disp = f"${lo:g}" + (f"–${hi:g}" if hi and hi != lo else "") + " per hour"
            return disp, lo
        if unit in ("year", "yr", "annually", "annual") and 20000 <= lo <= 300000:
            disp = f"${lo:,.0f}" + (f"–${hi:,.0f}" if hi and hi != lo else "") + " per year"
            return disp, lo / 2080
        if unit == "week" and 300 <= lo <= 5000:
            return f"${lo:,.0f}" + (f"–${hi:,.0f}" if hi and hi != lo else "") + " per week", lo / 40
        if unit == "month" and 1500 <= lo <= 20000:
            return f"${lo:,.0f}" + (f"–${hi:,.0f}" if hi and hi != lo else "") + " per month", lo / 173
    return "", 0


def citizenship(text):
    t = text or ""
    if re.search(r"(u\.?s\.?|united states) citizens? (?:or|and) (?:lawful )?permanent residents?|citizens?, (?:nationals?,? )?or permanent residents?", t, re.I):
        return "uspr"
    if re.search(r"(must be|requires?|required to be|only open to) (?:a )?(u\.?s\.?|united states) citizen|(u\.?s\.?|united states) citizenship (?:is )?required|security clearance", t, re.I):
        return "us"
    if re.search(r"(will not|won't|unable to|cannot|does not|do not|not able to) (?:provide |offer |sponsor)|without (?:the need for )?(?:current or future )?(?:visa )?sponsorship|authori[sz]ed to work in the (?:u\.?s|united states)", t, re.I):
        return "auth"
    return ""


def gpa(text):
    m = re.search(r"(?:minimum|min\.?|at least|cumulative)\s*(?:a\s*)?(?:cumulative\s*)?(?:gpa|grade point average)?\s*(?:of\s*)?(\d\.\d{1,2})|(\d\.\d{1,2})\s*(?:\+|or (?:higher|above|better))?\s*(?:cumulative\s*)?(?:gpa|grade point average)", text or "", re.I)
    if not m:
        return None
    v = float(m.group(1) or m.group(2))
    return v if 2.0 <= v <= 4.0 else None


MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec"


def deadline_from_text(text):
    m = re.search(rf"(?:deadline|apply by|applications? (?:are )?(?:due|close[sd]?|accepted (?:through|until))|no later than)[^.\n]{{0,25}}?\b({MONTHS})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s*(20\d\d)?", text or "", re.I)
    if not m:
        return ""
    mon = m.group(1)[:3].title()
    yr = int(m.group(3)) if m.group(3) else None
    try:
        d = datetime.strptime(f"{mon} {m.group(2)} {yr or TODAY.year}", "%b %d %Y").date()
    except ValueError:
        return ""
    if not yr and d < TODAY:
        d = d.replace(year=d.year + 1)
    return d.isoformat()


def decision_from_text(text):
    """Date decisions are announced, when the text states one."""
    m = re.search(rf"(?:notif\w*|decisions?|offers?|acceptances?|hear back)[^.\n]{{0,40}}?\b(?:by|on|in|before|around)\s+(?:early\s+|mid-?\s*|late\s+)?({MONTHS})\.?\s*(\d{{1,2}}(?!\d))?(?:st|nd|rd|th)?,?\s*(20\d\d)?", text or "", re.I)
    if not m:
        return ""
    mon = m.group(1)[:3].title()
    day = int(m.group(2)) if m.group(2) else 15
    yr = int(m.group(3)) if m.group(3) else TODAY.year
    try:
        d = datetime.strptime(f"{mon} {min(day, 28) if not m.group(2) else day} {yr}", "%b %d %Y").date()
    except ValueError:
        return ""
    if not m.group(3) and d < TODAY:
        d = d.replace(year=d.year + 1)
    return d.isoformat()


BIG_CITIES = ["New York", "Chicago", "Los Angeles", "San Francisco", "Boston", "Seattle", "Dallas",
              "Washington, DC", "Washington, D.C", "Philadelphia", "Austin", "Atlanta", "Denver", "Miami",
              "Houston", "San Diego", "San Jose", "Palo Alto", "Mountain View", "Menlo Park", "Brooklyn"]



_ROLE_MARK = re.compile(r"(what you['’]?ll do|what you will do|about the (?:role|internship|position|opportunity|program)|"
                        r"in this (?:role|internship)|the role|role overview|position summary|job summary|overview of the role|"
                        r"responsibilities|as an? [a-z ,&/-]{0,60}intern(?:ship)?,? you)\s*[:\-–—]?\s*", re.I)


def summary_from_text(text, limit=280):
    """A short plain description of the role, taken from the posting's own words."""
    t = re.sub(r"\s+", " ", text or "").strip()
    if not t:
        return ""
    m = _ROLE_MARK.search(t)
    if m and m.end() < len(t) - 40:
        body = t[m.end():] if not m.group(0).lower().startswith("as a") else t[m.start():]
    else:
        sents = re.split(r"(?<=[.!?])\s+", t)
        hits = [x for x in sents if re.search(r"\bintern", x, re.I) and len(x) > 40]
        body = " ".join(hits[:2]) if hits else " ".join(sents[:2])
    body = body.strip(" -•:,;–—")
    body = body[:1].upper() + body[1:]
    if len(body) <= limit:
        return body
    cut = body[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[:end + 1] if end > 120 else cut.rsplit(" ", 1)[0].rstrip(",;:") + "…"


def build(*, id, source, company, title, link, location, text, dept="", country="", pay_hint="",
          deadline="", org="company", employer_note=""):
    """Common shape for every collected posting (database row)."""
    group, also = groups_for(title, dept, text)
    pay, hourly = (pay_hint, 0) if pay_hint else pay_from_text(text)
    if pay_hint:
        _, hourly = pay_from_text(pay_hint)
    due = deadline or deadline_from_text(text)
    row = dict(id=id, source=source, status="Open", co=company, role=title, type="Internship",
               grp=group, also=also, tags=tags_for(title, dept, group), yrs=years_for(title + "\n" + text),
               pay=pay or "Not listed", loc=location or "", due=due or None, link=link, org=org,
               city=any(c.lower() in (location or "").lower() for c in BIG_CITIES),
               hp=hourly >= 26, cit=citizenship(text) or None, gpa=gpa(text), note=employer_note or summary_from_text(text) or None,
               decide=decision_from_text(text) or None)
    if due and due < TODAY.isoformat():
        row["status"] = "Closed"
    return row
