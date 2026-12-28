# Orbit

Internships that fit your major, one list, nothing missed. This folder is everything that runs Orbit as a real website:

| Folder | What it is |
|---|---|
| `site/` | The website. `index.html` is Orbit; `orbit-cloud.js` adds live listings, sign-in and feedback; `config.js` holds your database address. |
| `collector/` | The nightly robot. `collect.py` pulls internships from company job boards, USAJOBS and your Google Sheet. `companies.yaml` is the list of companies it checks. `reminders.py` sends deadline emails. |
| `supabase/schema.sql` | The database setup. You paste it once. |
| `.github/workflows/` | Schedules: collection every night at 3:37 AM Pacific, reminder emails every morning at 7:13 AM. |
| `seed/` | Today's 124 hand-checked listings, used until the Google Sheet feed is connected. |
| `tests/` | Checks for the collector. Run `python -m pytest tests -q`. |

Everything here runs on free plans: GitHub, Supabase, Netlify and Gmail.

```
Company job boards ─┐
USAJOBS ────────────┼─► nightly collector (GitHub) ─► database (Supabase) ─► Orbit site (Netlify)
Your Google Sheet ──┘                                           ▲                │
                                                     reminder emails ◄──── student accounts
```

---

## Setup, in order

Each step takes 5 to 15 minutes. Do them in order: later steps use what earlier ones create.

### Step 1. Put the code on GitHub

1. Make a free account at github.com if you don't have one.
2. Click **+** (top right) → **New repository**. Name it `orbit`. Choose **Public** (free Actions minutes are unlimited for public repos; nothing secret lives in the code). Click **Create repository**.
3. On the new repo page, click **uploading an existing file**. Drag in **everything inside** this folder.
   - On a Mac, the `.github` folder is hidden. In Finder press **Cmd + Shift + .** to show it, then drag it in too. Without it, nothing runs on a schedule.
4. Click **Commit changes**.

### Step 2. Run the collector for the first time

1. In your repo, open the **Actions** tab. If asked, click **I understand my workflows, go ahead and enable them**.
2. Click **Nightly internship collection** → **Run workflow** → **Run workflow**.
3. After 2 to 5 minutes, click the finished run. The summary shows how many listings it found, by source and major, and a list of **boards that don't exist**.
4. Open `collector/companies.yaml` (pencil icon to edit) and delete or fix each company in that list. To fix one, open any job post from that company, copy its name from the address (`boards.greenhouse.io/NAME`, `jobs.lever.co/NAME`, `jobs.ashbyhq.com/NAME`) and put it in `token:`.

Without a database yet, the run saves its results to `site/listings.json`, so the site can still use them.

### Step 3. Make the database

1. Make a free account at supabase.com → **New project**. Name it `orbit`, make a strong database password (save it somewhere), pick the **West US** region, and click **Create**.
2. When it's ready: left sidebar → **SQL Editor** → **New query**. Open `supabase/schema.sql`, copy all of it, paste, and click **Run**. It should say "Success. No rows returned".
3. Left sidebar → **Project Settings** → **API**. Keep this page open. You need:
   - **Project URL** (looks like `https://abcd.supabase.co`)
   - **anon public** key (safe to put in the website)
   - **service_role** key (secret: never put this in the website or share it)
4. In GitHub: your repo → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**. Add two:
   - `SUPABASE_URL` = the Project URL
   - `SUPABASE_SERVICE_KEY` = the service_role key
5. Run the collector again (Step 2, item 2). Then in Supabase → **Table Editor** → `listings` you should see every listing.

### Step 4. Connect your Google Sheet

The nightly Claude task keeps adding hand-checked fellowships and research programs to your "Orbit Internship Listings" sheet. This makes the collector pick them up every night.

1. Open the sheet → **File** → **Share** → **Publish to web**.
2. Under **Link**, choose the **Listings** tab and **Comma-separated values (.csv)**. Click **Publish**, then copy the link.
   (Publishing makes that tab readable by anyone with the link. It only holds public internship info.)
3. In GitHub secrets, add `SHEET_CSV_URL` = that link.

### Step 5. Set up email sending (Gmail)

Sign-in links and reminder emails need a sender. A Gmail account works until Orbit has its own domain (limit: about 500 emails a day).

1. Use a Gmail account for Orbit; a new one like `orbit.internships@gmail.com` is cleaner than your personal one.
2. Turn on 2-Step Verification for it: myaccount.google.com → **Security**.
3. Go to myaccount.google.com/apppasswords, make an app password named `Orbit`, and copy the 16 letters.
4. In Supabase → **Authentication** → **Emails** → **SMTP Settings**, turn on **Custom SMTP**:
   - Sender email: the Gmail address. Sender name: `Orbit`
   - Host `smtp.gmail.com`, port `465`, username: the Gmail address, password: the app password
   - Save. (Supabase's built-in sender only emails your own team, so students can't sign in until this is set.)
5. In GitHub secrets, add `SMTP_USER` = the Gmail address and `SMTP_PASS` = the app password.

### Step 6. Put the site online (Netlify)

1. In GitHub, open `site/config.js`, click the pencil, and paste in your **Project URL** and **anon public** key between the quotes. Commit.
2. At netlify.com (you already use it for Laguna Digital): **Add new site** → **Import an existing project** → **GitHub** → pick `orbit` → **Deploy**. The included `netlify.toml` tells it to publish the `site` folder.
3. Netlify gives you an address like `random-name-123.netlify.app`. Change it under **Site configuration** → **Change site name**, for example `orbit-internships.netlify.app`.
4. In Supabase → **Authentication** → **URL Configuration**: set **Site URL** to your Netlify address and add the same address under **Redirect URLs**. Without this, sign-in links won't come back to Orbit.
5. In GitHub secrets, add `SITE_URL` = your Netlify address (it goes in the reminder emails).

Every time the collector updates or you change a file on GitHub, Netlify republishes by itself.

### Step 7. Test sign-in and reminders

1. Open your Orbit address → **Sign in to save your list** → enter your email → click the link in the email.
2. Add a listing, press **Mark applied**, and open the site on your phone: signed in there too, the same list should show.
3. GitHub → **Actions** → **Daily reminder emails** → **Run workflow**. It only emails when something is due in 2 days, due today, or has a decision today, so on most days a test run correctly sends nothing.

### Step 8 (optional). Federal internships from USAJOBS

1. Request a free key at developer.usajobs.gov (**Request API key**, use your email).
2. Add GitHub secrets `USAJOBS_API_KEY` = the key and `USAJOBS_EMAIL` = the email you used.

---

## Step 9. Test with real students

Send the link to 10 students across different majors and years, not just business friends. Then once a week, look at three things in Supabase (**Table Editor**):

- **`feedback`**: what people asked for.
- **`usage_by_major`**: which majors search most, and `searches_with_under_5_results`, the majors where Orbit came up nearly empty. That's where to add companies next.
- **`listing_counts`**: how many open listings each major has, by source.

Then add companies for the thin majors to `collector/companies.yaml`. Every company you add is checked every night from then on.

## Everyday upkeep

| When | What |
|---|---|
| After the first few nightly runs | Clean up the "boards that don't exist" list in the run summary. |
| Weekly | Read feedback, check `usage_by_major`, add companies for thin majors. |
| Anytime | Add a company: one line in `companies.yaml`. Add a hand-checked program: a row in the Google Sheet. |

## Limits worth knowing

- Workday, iCIMS and Taleo (used by many big banks, hospitals and older companies) don't offer public feeds, so those come in through the Google Sheet and the nightly Claude task instead.
- The collector only keeps U.S. undergraduate internships. It skips grad-only (PhD, MBA, JD), unpaid, past-cycle and non-U.S. postings. Class year and pay are filled in only when the posting states them.
- Supabase's free plan pauses a project after a week with no activity. The nightly collector counts as activity, so it stays awake.
- Gmail sends about 500 emails a day. Past that, get a domain and switch Supabase and `reminders.py` to a sender like Resend.

## Running it on your own computer

```
pip install -r requirements.txt
python collector/collect.py --dry-run          # writes out/listings.json and out/report.md
python -m pytest tests -q                      # checks
cd site && python -m http.server 8000          # open http://localhost:8000
```
