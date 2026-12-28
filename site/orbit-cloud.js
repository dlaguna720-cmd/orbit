/* Orbit cloud add-on: runs after the main page script when Orbit is hosted (Netlify).
   - Loads listings live from Supabase (or from listings.json if no database is set up yet)
   - Email sign-in, so a student's list, Applied tab and reminders follow them across devices
   - Deadline-reminder email setting
   - Anonymous usage counts (major, year, interests, how many results) and a feedback box
   Reads window.ORBIT_CONFIG from config.js. */
(function () {
  const CFG = window.ORBIT_CONFIG || {};
  const hasDb = !!(CFG.supabaseUrl && CFG.supabaseAnonKey && window.supabase);
  const sb = hasDb ? window.supabase.createClient(CFG.supabaseUrl, CFG.supabaseAnonKey) : null;
  const SYNC_KEYS = ["profile", "prefs", "avoid", "filters", "mine", "notes", "custom", "apps", "decal", "cal", "about", "example", "reports", "ready", "dark", "weekly"];
  let user = null, syncTimer = null, loadedRemote = false;

  /* ---------- 1. Listings ---------- */
  function toSite(r) {
    const o = { id: r.id, co: r.co, role: r.role, type: r.type || "Internship", group: r.grp, also: r.also || [], tags: r.tags || [],
      yrs: r.yrs || "????", pay: r.pay || "", loc: r.loc || "", due: r.due || "", link: r.link || "" };
    ["note", "org", "cit", "needs", "decide"].forEach(k => { if (r[k]) o[k] = r[k]; });
    ["city", "hp", "partly", "opens"].forEach(k => { if (r[k]) o[k] = 1; });
    if (r.gpa) o.gpa = +r.gpa;
    if (r.letters) o.letters = /^\d+$/.test(r.letters) ? +r.letters : true;
    if (r.covered && r.covered.length) o.covered = r.covered;
    if (r.schools && r.schools.length) o.schools = r.schools;
    if (r.first_seen) o.added = String(r.first_seen).slice(0, 10);
    if (r.source && r.source !== "curated") o.auto = 1;
    return o;
  }
  async function fetchListings() {
    if (sb) {
      const out = [];
      for (let from = 0; ; from += 1000) {
        const { data, error } = await sb.from("listings").select("*").neq("status", "Closed").order("id").range(from, from + 999);
        if (error) throw error;
        out.push(...data);
        if (data.length < 1000) break;
      }
      return { rows: out.map(toSite), newest: out.reduce((m, r) => (r.last_seen > m ? r.last_seen : m), "") };
    }
    const r = await fetch("listings.json", { cache: "no-cache" });
    if (!r.ok) throw new Error("no listings.json");
    return { rows: await r.json(), newest: r.headers.get("last-modified") || "" };
  }
  async function loadListings() {
    const sheet = document.querySelector(".sheet");
    if (sheet) sheet.classList.add("loading");
    try {
      const { rows, newest } = await fetchListings();
      if (!rows.length) return;
      LISTINGS.length = 0;
      rows.forEach(r => LISTINGS.push(r));
      lastRows = "";
      render();
      const when = newest ? new Date(newest).toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" }) : "";
      const f = document.querySelector("footer");
      if (f) f.textContent = "Orbit checks " + rows.length + " open internships and programs" + (when ? ", last updated " + when : "") +
        ". Listings come from employers' own job boards and official program pages. Deadlines, pay and eligibility can change, so confirm on the official page before you apply." +
        (sb ? " If you sign in, Orbit keeps your email and your list so it can sync them and send the reminders you turn on. Usage counts are anonymous: major, year and interests only." : "");
    } catch (e) { console.warn("Orbit: kept built-in listings", e); }
    finally { if (sheet) sheet.classList.remove("loading"); }
  }

  /* ---------- 2. Account bar ---------- */
  const bar = document.createElement("div");
  bar.className = "acct";
  bar.innerHTML = '<button type="button" class="acct-btn" id="acctBtn">Sign in to save your list</button>' +
    '<div class="acct-pop" id="acctPop" hidden><form id="acctForm" novalidate>' +
    '<label for="acctEmail">Your email</label><input id="acctEmail" type="email" autocomplete="email" placeholder="you@school.edu" aria-describedby="acctErr">' +
    '<button class="btn primary" type="submit">Email me a sign-in link</button>' +
    '<span class="acct-err" id="acctErr" aria-live="polite"></span>' +
    '<p class="acct-note">No password. Your list, Applied tab and reminders follow you to any device.</p></form>' +
    '<div id="acctIn" hidden><p id="acctWho"></p><label class="acct-chk"><input type="checkbox" id="acctRem"> Email me 2 days before deadlines and on decision dates</label><label class="acct-chk"><input type="checkbox" id="acctWeekly"> Every Monday, email me new internships that fit my major</label>' +
    '<button type="button" class="btn" id="acctOut">Sign out</button></div></div>';
  const header = document.querySelector("header.top");
  if (header && hasDb) header.appendChild(bar);
  const $ = id => document.getElementById(id);

  function showAccount() {
    if (!hasDb) return;
    $("acctBtn").textContent = user ? "Signed in" : "Sign in to save your list";
    $("acctForm").hidden = !!user;
    $("acctIn").hidden = !user;
    if (user) $("acctWho").textContent = "Signed in as " + user.email;
    if (user) $("acctWeekly").checked = !!state.weekly;
  }
  if (hasDb) {
    $("acctBtn").addEventListener("click", () => { const p = $("acctPop"); p.hidden = !p.hidden; if (!p.hidden && !user) $("acctEmail").focus(); });
    $("acctEmail").addEventListener("input", () => { $("acctErr").textContent = ""; });
    $("acctForm").addEventListener("submit", async e => {
      e.preventDefault();
      const email = $("acctEmail").value.trim();
      if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) { $("acctErr").textContent = "Enter your email address."; return; }
      $("acctErr").textContent = "Sending...";
      const { error } = await sb.auth.signInWithOtp({ email, options: { emailRedirectTo: location.origin + location.pathname } });
      $("acctErr").textContent = error ? "Couldn't send the link: " + error.message : "Check your email for the sign-in link.";
    });
    $("acctOut").addEventListener("click", async () => { await sb.auth.signOut(); });
    $("acctWeekly").addEventListener("change", e => { state.weekly = e.target.checked; save(); });
    $("acctRem").addEventListener("change", async e => {
      if (user) await sb.from("user_state").upsert({ user_id: user.id, reminders: e.target.checked, updated_at: new Date().toISOString() });
    });
  }

  /* ---------- 3. Sync each student's list ---------- */
  function pick() { const o = {}; SYNC_KEYS.forEach(k => { if (state[k] !== undefined) o[k] = state[k]; }); return o; }
  function merge(remote) {
    if (!remote) return;
    const local = pick();
    const useRemoteProfile = local.example !== false || !local.profile;
    SYNC_KEYS.forEach(k => {
      const r = remote[k], l = local[k];
      if (r === undefined) return;
      if (["mine", "notes", "apps", "decal", "cal", "reports", "ready"].includes(k)) state[k] = Object.assign({}, r, l);
      else if (k === "custom") { const ids = new Set((l || []).map(c => c.id)); state[k] = (l || []).concat((r || []).filter(c => !ids.has(c.id))); }
      else if (k === "weekly" || k === "dark") { if (l === undefined) state[k] = r; }
      else if (useRemoteProfile) state[k] = r;
    });
  }
  async function pullState() {
    const { data } = await sb.from("user_state").select("state,reminders").eq("user_id", user.id).maybeSingle();
    if (data) { merge(data.state); $("acctRem").checked = data.reminders !== false; }
    else $("acctRem").checked = true;
    loadedRemote = true;
    _save(); render(); $("acctWeekly").checked = !!state.weekly; pushState();
  }
  async function pushState() {
    if (!user || !loadedRemote) return;
    await sb.from("user_state").upsert({ user_id: user.id, state: pick(), reminders: $("acctRem").checked, updated_at: new Date().toISOString() });
  }
  const _save = save;
  // Every change the page saves locally also goes to the account (debounced).
  save = function () { _save(); if (user) { clearTimeout(syncTimer); syncTimer = setTimeout(pushState, 1200); } logUsage(); };

  if (hasDb) {
    sb.auth.onAuthStateChange((_evt, session) => {
      const was = user && user.id;
      user = session ? session.user : null;
      showAccount();
      if (user && user.id !== was) pullState();
      if (!user) loadedRemote = false;
    });
  }

  /* ---------- 4. Anonymous usage counts ---------- */
  let lastLog = "", logTimer = null;
  function logUsage() {
    if (!sb || state.example) return;
    clearTimeout(logTimer);
    logTimer = setTimeout(() => {
      const key = [state.profile.major, state.profile.year, state.profile.interests.join("|"), state.view].join("/");
      if (key === lastLog) return;
      lastLog = key;
      const n = document.querySelectorAll("#rows tr").length;
      sb.from("search_events").insert({ grp: state.profile.major, yr: +state.profile.year || null, interests: state.profile.interests, view: state.view, results: n }).then(() => {});
    }, 4000);
  }

  /* ---------- 5. Feedback box ---------- */
  const fb = document.createElement("details");
  fb.className = "gloss fbk";
  fb.innerHTML = '<summary>Tell us what\'s missing or broken</summary><form id="fbForm" novalidate>' +
    '<label for="fbMsg">What would make Orbit more useful? What internship or major is missing?</label>' +
    '<textarea id="fbMsg" rows="3" maxlength="2000" aria-describedby="fbErr"></textarea>' +
    '<label for="fbEmail">Email (optional, only if you want a reply)</label><input id="fbEmail" type="email" maxlength="200">' +
    '<button class="btn primary" type="submit">Send</button><span id="fbErr" class="acct-err" aria-live="polite"></span></form>';
  const foot = document.querySelector("footer");
  if (sb && foot) foot.parentNode.insertBefore(fb, foot);
  if (sb) {
    document.getElementById("fbMsg").addEventListener("input", () => { document.getElementById("fbErr").textContent = ""; });
    document.getElementById("fbForm").addEventListener("submit", async e => {
      e.preventDefault();
      const msg = document.getElementById("fbMsg").value.trim(), email = document.getElementById("fbEmail").value.trim();
      const err = document.getElementById("fbErr");
      if (!msg) { err.textContent = "Write a few words first."; return; }
      const ctx = GROUPS[state.profile.major] + ", " + (YEARS[state.profile.year] || "") + ", view: " + state.view;
      const { error } = await sb.from("feedback").insert({ message: msg, email: email || null, page_state: ctx });
      err.textContent = error ? "Couldn't send. Try again in a minute." : "Thanks, it's sent.";
      if (!error) document.getElementById("fbMsg").value = "";
    });
  }

  loadListings();
})();
