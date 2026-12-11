# Derycode Hotel, the working system

`index.html` is the real hotel system, not a preview. It runs in the browser,
signs staff in, and reads and writes a Postgres database, so every booking,
payment and room status is stored on the server and is the same on every device.

## Three consoles, one database

1. `/` the front desk and motel activities: room rack with check in, check out,
   payment and housekeeping, bookings, guests, payments.
2. `/manager.html` the manager console: today's numbers, bookings, guests,
   payments, reports and the rates the desk sells at.
3. `/admin.html` the directors console, separate like a website admin panel:
   month revenue, ADR, RevPAR, outstanding, money by method, arrivals, rates,
   hotel settings and the staff register with rights.

Each page refuses an account from the wrong group, and the database refuses the
writes anyway, so the separation holds even if someone edits the page.

## Three levels of rights

1. CEO and directors, every right: hotel settings, room rates, staff and rights,
   deleting receipts, plus the directors dashboard with month revenue, ADR,
   RevPAR, money by method and the arrivals board.
2. Manager, runs operations: rooms, rates, bookings, guests, payments, and the
   directors dashboard read only for settings and staff.
3. Reception desk, front of house only: bookings, check in and out, guests and
   taking payments. No settings, no rates, no staff.

The database enforces this with row level security through `hotel.current_role()`,
`hotel.can_manage()` and `hotel.is_ceo()`, so the rights hold even if someone
calls the API directly instead of using the page.

## What works

* Sign in with a staff account (Supabase Auth). Nothing is readable without one.
* Front desk room rack: in house, ready, dirty, maintenance, next arrival.
* New booking with guest, room, dates, rate and deposit, and a clash check that
  refuses to sell the same room twice for the same nights.
* Check in, check out, record payment (cash, MTN, Airtel, bank, card).
* Guests, bookings and payments registers.
* Reports: occupancy, cash taken today, outstanding balances, 14 day revenue.

Data lives in the Supabase project `hejyndudxtinigbvzolj`, in its own `hotel`
schema, so it cannot touch the other applications that share that project. The
browser holds only the publishable key; row level security requires a signed in
staff account for every read and write.

## Screens

* `/` the system (this page)
* `/dashboard.html` the older read only management view that reads the desk's
  Firestore mirror. Kept for reference, not used by the system.
