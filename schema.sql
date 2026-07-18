-- Mawid schema — Postgres / Supabase.
-- ⚙ = compiled artifact of a Business File; overwritten by `manage.py sync`.
-- Everything else is runtime state and is never touched by sync.
create extension if not exists pgcrypto;

-- ============ TENANTS (⚙ compiled from file front matter) ============
create table if not exists businesses (
  id            uuid primary key default gen_random_uuid(),
  slug          text not null unique,          -- from file, stable forever
  name          text not null,
  name_ar       text not null,
  vertical      text not null,
  phone_number_id text unique,                 -- Meta Cloud API id (set at WA onboarding)
  wa_number     text,
  phone_public  text,
  timezone      text not null default 'Asia/Amman',
  owner_wa      text not null,
  bot_enabled   boolean not null default false, -- flipped on after test conversations
  slot_granularity_min int not null default 30,
  min_lead_min  int not null default 60,
  max_horizon_days int not null default 30,
  reminder_24h  boolean not null default true,
  reminder_2h   boolean not null default true,
  knowledge_md  text not null default '',      -- full MD body, prompt-injected verbatim
  source_sha256 text,                          -- checksum of last synced file
  synced_at     timestamptz,
  created_at    timestamptz not null default now()
);

-- ============ CATALOG (⚙ compiled) ============
create table if not exists services (
  id            uuid primary key default gen_random_uuid(),
  business_id   uuid not null references businesses(id) on delete cascade,
  key           text not null,                 -- stable id from the file
  name          text not null,
  name_ar       text not null,
  duration_min  int  not null check (duration_min >= 5),
  price_jod     numeric(8,2),
  bookable      boolean not null default true,
  active        boolean not null default true, -- false = removed from file, kept for history
  unique (business_id, key)
);

create table if not exists business_hours (              -- ⚙ replaced wholesale on sync
  id            uuid primary key default gen_random_uuid(),
  business_id   uuid not null references businesses(id) on delete cascade,
  weekday       int not null check (weekday between 0 and 6),  -- 0=Sunday (file order)
  open_time     time not null,
  close_time    time not null,
  check (open_time < close_time)
);

create table if not exists hour_exceptions (             -- ⚙ replaced wholesale on sync
  id            uuid primary key default gen_random_uuid(),
  business_id   uuid not null references businesses(id) on delete cascade,
  on_date       date not null,
  closed        boolean not null default true,
  open_time     time,
  close_time    time,
  reason_ar     text,
  unique (business_id, on_date)
);

-- ============ RUNTIME (never touched by sync) ============
create table if not exists clients (
  id            uuid primary key default gen_random_uuid(),
  business_id   uuid not null references businesses(id) on delete cascade,
  wa_number     text not null,
  display_name  text,
  notes         text,
  created_at    timestamptz not null default now(),
  unique (business_id, wa_number)
);

do $$ begin
  create type booking_status as enum ('confirmed','cancelled','completed','no_show');
exception
  when duplicate_object then null;
end $$;

create table if not exists bookings (
  id            uuid primary key default gen_random_uuid(),
  business_id   uuid not null references businesses(id) on delete cascade,
  client_id     uuid not null references clients(id),
  service_id    uuid not null references services(id),
  client_name   text,                          -- allows family members on one number
  slot_start    timestamptz not null,
  slot_end      timestamptz not null,
  status        booking_status not null default 'confirmed',
  source        text not null default 'bot',   -- 'bot' | 'staff'
  created_at    timestamptz not null default now(),
  cancelled_at  timestamptz,
  check (slot_start < slot_end)
);

-- THE anti-double-booking lock: one confirmed booking per start time per
-- business. Race between two clients → one insert wins, the loser gets
-- 23505 and the engine re-offers fresh slots.
create unique index if not exists one_confirmed_per_slot
  on bookings (business_id, slot_start)
  where status = 'confirmed';

create table if not exists conversations (
  id            uuid primary key default gen_random_uuid(),
  business_id   uuid not null references businesses(id) on delete cascade,
  client_id     uuid not null references clients(id),
  handoff_active boolean not null default false,
  handoff_reason text,
  last_client_msg_at timestamptz,              -- 24h-window bookkeeping
  state         jsonb not null default '{}',   -- booking draft, see §9
  updated_at    timestamptz not null default now(),
  unique (business_id, client_id)
);

create table if not exists messages (
  id            uuid primary key default gen_random_uuid(),
  conversation_id uuid not null references conversations(id) on delete cascade,
  wa_message_id text unique,                   -- webhook-retry dedupe key
  direction     text not null check (direction in ('in','out')),
  msg_type      text not null,                 -- 'text' | 'audio' | 'template' | ...
  body          text,                          -- text, or transcript for voice notes
  tool_calls    jsonb,
  created_at    timestamptz not null default now()
);

do $$ begin
  create type followup_kind as enum ('confirmation','reminder_24h','reminder_2h','reengage','custom');
exception
  when duplicate_object then null;
end $$;

do $$ begin
  create type followup_status as enum ('scheduled','sent','cancelled','failed');
exception
  when duplicate_object then null;
end $$;

create table if not exists followups (
  id            uuid primary key default gen_random_uuid(),
  business_id   uuid not null references businesses(id) on delete cascade,
  client_id     uuid not null references clients(id),
  booking_id    uuid references bookings(id) on delete cascade,
  kind          followup_kind not null,
  send_at       timestamptz not null,
  template_name text,                          -- Meta template used outside 24h window
  payload       jsonb not null default '{}',
  status        followup_status not null default 'scheduled',
  sent_at       timestamptz
);

create index if not exists followups_due on followups (send_at) where status = 'scheduled';

create table if not exists audit_log (
  id            bigint generated always as identity primary key,
  business_id   uuid not null,
  actor         text not null,                 -- 'bot' | 'staff' | 'scheduler' | 'sync'
  action        text not null,                 -- 'booking.create' | 'sync.apply' | ...
  entity_id     uuid,
  detail        jsonb not null default '{}',
  created_at    timestamptz not null default now()
);
