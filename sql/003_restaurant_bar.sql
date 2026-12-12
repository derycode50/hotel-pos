-- Derycode Hotel · Restaurant and bar
-- Run this once in the Supabase SQL editor for project hejyndudxtinigbvzolj.
-- It adds four tables to the existing hotel schema and links bar and
-- restaurant bills to the payments table, so all money lands in one ledger.
-- Safe to run twice: every statement is guarded.

begin;

-- ── menu ────────────────────────────────────────────────────────────────────
create table if not exists hotel.menu_categories (
  id         uuid primary key default gen_random_uuid(),
  name       text not null,
  outlet     text not null default 'restaurant' check (outlet in ('restaurant','bar')),
  sort_order integer not null default 0,
  active     boolean not null default true,
  created_at timestamptz not null default now()
);

create table if not exists hotel.menu_items (
  id          uuid primary key default gen_random_uuid(),
  category_id uuid references hotel.menu_categories(id) on delete set null,
  name        text not null,
  price       numeric(14,2) not null default 0 check (price >= 0),
  outlet      text not null default 'restaurant' check (outlet in ('restaurant','bar')),
  active      boolean not null default true,
  created_at  timestamptz not null default now()
);

-- ── bills ───────────────────────────────────────────────────────────────────
create table if not exists hotel.pos_tabs (
  id         uuid primary key default gen_random_uuid(),
  tab_ref    text not null unique,
  outlet     text not null check (outlet in ('restaurant','bar')),
  table_no   text,
  room_id    bigint references hotel.rooms(id) on delete set null,
  guest_id   bigint references hotel.guests(id) on delete set null,
  opened_by  bigint references hotel.staff(id) on delete set null,
  status     text not null default 'Open' check (status in ('Open','Closed','Void')),
  opened_at  timestamptz not null default now(),
  closed_at  timestamptz
);

create table if not exists hotel.pos_tab_items (
  id         uuid primary key default gen_random_uuid(),
  tab_id     uuid not null references hotel.pos_tabs(id) on delete cascade,
  item_id    uuid references hotel.menu_items(id) on delete set null,
  name       text not null,
  qty        numeric(10,2) not null default 1 check (qty > 0),
  unit_price numeric(14,2) not null default 0 check (unit_price >= 0),
  note       text,
  created_at timestamptz not null default now()
);

create index if not exists pos_tabs_status_idx on hotel.pos_tabs(status, outlet);
create index if not exists pos_tab_items_tab_idx on hotel.pos_tab_items(tab_id);

-- A bar or restaurant bill has no room booking, so the column must allow null.
alter table hotel.payments add column if not exists tab_id uuid references hotel.pos_tabs(id) on delete set null;
alter table hotel.payments alter column booking_id drop not null;

-- ── who is calling ──────────────────────────────────────────────────────────
-- Returns the caller's hotel role, or null if they are not active staff.
create or replace function hotel.current_staff_role()
returns text
language sql
stable
security definer
set search_path = hotel, auth
as $$
  select s.role
  from hotel.staff s
  where s.user_id = auth.uid()
    and coalesce(s.active, true)
  limit 1
$$;

-- ── row level security ──────────────────────────────────────────────────────
alter table hotel.menu_categories enable row level security;
alter table hotel.menu_items      enable row level security;
alter table hotel.pos_tabs        enable row level security;
alter table hotel.pos_tab_items   enable row level security;

-- Everyone on the payroll reads the menu.
drop policy if exists menu_categories_read on hotel.menu_categories;
create policy menu_categories_read on hotel.menu_categories
  for select to authenticated
  using (hotel.current_staff_role() is not null);

drop policy if exists menu_items_read on hotel.menu_items;
create policy menu_items_read on hotel.menu_items
  for select to authenticated
  using (hotel.current_staff_role() is not null);

-- Only the manager and the CEO change prices or add dishes.
drop policy if exists menu_categories_write on hotel.menu_categories;
create policy menu_categories_write on hotel.menu_categories
  for all to authenticated
  using (hotel.current_staff_role() in ('manager','ceo'))
  with check (hotel.current_staff_role() in ('manager','ceo'));

drop policy if exists menu_items_write on hotel.menu_items;
create policy menu_items_write on hotel.menu_items
  for all to authenticated
  using (hotel.current_staff_role() in ('manager','ceo'))
  with check (hotel.current_staff_role() in ('manager','ceo'));

-- Any active staff member can take an order. Nobody below manager can void one.
drop policy if exists pos_tabs_read on hotel.pos_tabs;
create policy pos_tabs_read on hotel.pos_tabs
  for select to authenticated
  using (hotel.current_staff_role() is not null);

drop policy if exists pos_tabs_insert on hotel.pos_tabs;
create policy pos_tabs_insert on hotel.pos_tabs
  for insert to authenticated
  with check (hotel.current_staff_role() is not null);

drop policy if exists pos_tabs_update on hotel.pos_tabs;
create policy pos_tabs_update on hotel.pos_tabs
  for update to authenticated
  using (hotel.current_staff_role() is not null)
  with check (
    hotel.current_staff_role() in ('manager','ceo')
    or status <> 'Void'
  );

drop policy if exists pos_tab_items_read on hotel.pos_tab_items;
create policy pos_tab_items_read on hotel.pos_tab_items
  for select to authenticated
  using (hotel.current_staff_role() is not null);

drop policy if exists pos_tab_items_insert on hotel.pos_tab_items;
create policy pos_tab_items_insert on hotel.pos_tab_items
  for insert to authenticated
  with check (hotel.current_staff_role() is not null);

-- Removing a wrong line is allowed before the bill is settled.
drop policy if exists pos_tab_items_delete on hotel.pos_tab_items;
create policy pos_tab_items_delete on hotel.pos_tab_items
  for delete to authenticated
  using (
    hotel.current_staff_role() is not null
    and exists (
      select 1 from hotel.pos_tabs t
      where t.id = tab_id and t.status = 'Open'
    )
  );

-- ── privileges ──────────────────────────────────────────────────────────────
grant usage on schema hotel to authenticated;
grant select, insert, update, delete on hotel.menu_categories, hotel.menu_items, hotel.pos_tabs, hotel.pos_tab_items to authenticated;

commit;

-- Nothing is seeded on purpose: no invented dishes, drinks or prices.
-- Add real ones from the Restaurant and bar screen in any console, or with:
--   insert into hotel.menu_categories(name, outlet) values ('Breakfast','restaurant');
