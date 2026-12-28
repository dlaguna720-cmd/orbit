-- Orbit database. Paste this whole file into Supabase > SQL Editor > New query, then press Run.
-- Safe to run again: it only creates what is missing.

-- 1. Listings: written only by the nightly collector (service key), readable by everyone.
create table if not exists public.listings (
  id            text primary key,
  source        text not null,            -- curated | greenhouse | lever | ashby | smartrecruiters | usajobs
  feed          text,                     -- which board it came from, used to close vanished postings
  status        text not null default 'Open',   -- Open | Opens soon | Closed
  closed_reason text,
  co            text not null,
  role          text not null,
  type          text default 'Internship',
  grp           text not null,            -- BUS CS ENG BIO SCI PSY POL COM ART EDU ANY
  also          text[] default '{}',
  tags          text[] default '{}',
  yrs           text default '????',      -- Fr So Jr Sr: Y yes, ? not stated, - no
  pay           text,
  loc           text,
  due           date,
  decide        date,                     -- when decisions come out, if the posting says
  link          text,
  note          text,
  org           text,                     -- company | gov | nonprofit | school
  city          boolean default false,
  hp            boolean default false,
  partly        boolean default false,
  opens         boolean default false,
  gpa           numeric(3,2),
  cit           text,                     -- us | uspr | auth
  letters       text,
  needs         text,
  covered       text[] default '{}',
  schools       text[] default '{}',
  content_hash  text,
  first_seen    timestamptz not null default now(),
  last_seen     timestamptz not null default now()
);
create index if not exists listings_status_idx on public.listings (status);
create index if not exists listings_grp_idx on public.listings (grp);
alter table public.listings add column if not exists decide date;

-- 2. Each signed-in student's saved list, statuses and settings, as one JSON blob.
create table if not exists public.user_state (
  user_id     uuid primary key references auth.users (id) on delete cascade,
  state       jsonb not null default '{}',
  reminders   boolean not null default true,   -- deadline emails on/off
  updated_at  timestamptz not null default now()
);

-- 3. Anonymous usage counts: which major/year/filters people use. No names, no free text.
create table if not exists public.search_events (
  id          bigint generated always as identity primary key,
  created_at  timestamptz not null default now(),
  grp         text,
  yr          smallint,
  interests   text[],
  view        text,
  results     int
);

-- 4. Feedback box on the site.
create table if not exists public.feedback (
  id          bigint generated always as identity primary key,
  created_at  timestamptz not null default now(),
  message     text not null check (char_length(message) between 1 and 2000),
  email       text check (email is null or char_length(email) <= 200),
  page_state  text
);

-- 5. Reminder log so nobody gets the same email twice.
create table if not exists public.reminders_sent (
  user_id     uuid references auth.users (id) on delete cascade,
  listing_id  text,
  kind        text,          -- two_days | today
  sent_at     timestamptz not null default now(),
  primary key (user_id, listing_id, kind)
);

-- Row level security: the public (anon) key in the site can only do what's allowed below.
alter table public.listings       enable row level security;
alter table public.user_state     enable row level security;
alter table public.search_events  enable row level security;
alter table public.feedback       enable row level security;
alter table public.reminders_sent enable row level security;

drop policy if exists "anyone reads listings" on public.listings;
create policy "anyone reads listings" on public.listings for select using (true);

drop policy if exists "own state read" on public.user_state;
drop policy if exists "own state write" on public.user_state;
drop policy if exists "own state update" on public.user_state;
drop policy if exists "own state delete" on public.user_state;
create policy "own state read"   on public.user_state for select using (auth.uid() = user_id);
create policy "own state write"  on public.user_state for insert with check (auth.uid() = user_id);
create policy "own state update" on public.user_state for update using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy "own state delete" on public.user_state for delete using (auth.uid() = user_id);

drop policy if exists "anyone logs a search" on public.search_events;
create policy "anyone logs a search" on public.search_events for insert with check (true);

drop policy if exists "anyone sends feedback" on public.feedback;
create policy "anyone sends feedback" on public.feedback for insert with check (true);
-- (No select policies on search_events, feedback or reminders_sent: only you, in the dashboard, can read them.)

-- Table access for the API. (Row level security above still decides which rows.)
grant usage on schema public to anon, authenticated, service_role;
grant select on public.listings to anon, authenticated;
grant all on public.listings to service_role;
grant select, insert, update, delete on public.user_state to authenticated;
grant all on public.user_state to service_role;
grant insert on public.search_events to anon, authenticated;
grant insert on public.feedback to anon, authenticated;
grant all on public.search_events, public.feedback, public.reminders_sent to service_role;
grant usage, select on all sequences in schema public to anon, authenticated, service_role;

-- Handy views for you in the dashboard (Table Editor shows these too).
create or replace view public.usage_by_major with (security_invoker = true) as
  select grp, count(*) as searches, round(avg(results)) as avg_results,
         count(*) filter (where results < 5) as searches_with_under_5_results
  from public.search_events group by grp order by searches desc;

create or replace view public.listing_counts with (security_invoker = true) as
  select grp, source, count(*) filter (where status <> 'Closed') as open, count(*) as total
  from public.listings group by grp, source order by grp, source;

grant select on public.usage_by_major, public.listing_counts to service_role;
