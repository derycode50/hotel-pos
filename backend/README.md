# Derycode Hotel backend

The hotel's own server. Postgres for the books, a thin HTTP API in front of it,
and no third-party platform in the data path.

## Why this shape

A hotel desk cannot stop because the internet stopped. So the desktop app keeps
its local database and queues writes; this server is the system of record. Every
queued write carries a `client_op_id`, so replaying it after a dropped
connection cannot create the same booking or payment twice.

## What it guarantees

1. Money is integer cents. No floating point anywhere in the schema.
2. Times are UTC. Identity is a UUID.
3. A booking takes a row lock on the room and checks the half-open date range,
   so two desks cannot sell the same night. A guest leaving on the 10th frees
   the room for the 10th.
4. The ledger is append-only. Triggers refuse UPDATE and DELETE on journal
   entries and lines; corrections are reversing entries.
5. Every entry must balance, and each line is either a debit or a credit.
6. Passwords are PBKDF2-HMAC-SHA256 with a per-user salt. Legacy unsalted
   hashes from the desktop app still sign in once and are replaced on change.
7. Receipt, invoice and booking numbers are issued inside the same transaction
   as the row they belong to, so a rollback never burns a number.

## Run it

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

createdb derycode_hotel
psql derycode_hotel -f schema.sql

export DATABASE_URL="postgresql://hotel:hotel@127.0.0.1:5432/derycode_hotel"
export HOTEL_API_SECRET="$(python -c 'import secrets;print(secrets.token_urlsafe(48))')"
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

The API refuses to authenticate anyone until `HOTEL_API_SECRET` is set, so it
cannot be deployed wide open by accident.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Is the database reachable |
| POST | `/auth/login` | Username and password, returns a signed token |
| GET/POST | `/guests` | Find a guest, add a guest |
| GET | `/rooms` | The house, with room type and rate |
| GET/POST | `/bookings` | The day's arrivals, or book a room |
| POST | `/bookings/{id}/check-in` | Check a guest in |
| POST | `/bookings/{id}/checkout` | Bill the stay, issue the invoice, free the room |
| POST | `/payments` | Take a payment and post it |
| GET | `/reports/trial-balance` | The books, with a balanced check |
| GET | `/dashboard` | Occupancy, arrivals, departures, takings, debtors |
| POST | `/users` | Create a staff login (hashed server-side) |
| POST | `/users/{id}/password` | Set a password (body, hashed server-side) |

## Point the desktop app at it

> **Not wired yet.** `main.py` still opens its own SQLite file and never calls
> `make_repository()`, so `HOTEL_BACKEND=api` has no effect in the shipped app.
> The API, the seam and the two-terminal test are real; the last step, switching
> the screens over, is not done. See "Still to do".

```powershell
set HOTEL_BACKEND=api
set HOTEL_API_URL=http://192.168.1.20:8000
set HOTEL_API_TOKEN=<token from /auth/login>
python main.py
```

Leave `HOTEL_BACKEND` unset and the app behaves exactly as before, on its local
file. Nothing changes for an existing install until someone opts in.

## Tests

```bash
python -m unittest discover -s tests -t . -v
```

They need a reachable database and skip cleanly without one. They cover the
double-booking refusal, same-day turnover, retried writes landing once, a
balanced ledger after a deposit, checkout settling to zero, and the books
refusing to be edited.

## Still to do

1. Migrate the remaining screens in `main.py` off their own SQL onto the
   repository seam. The write paths and the money are behind it; the list
   screens are not.
2. A pull/sync pass so a second terminal sees the other terminal's bookings
   without a restart.
3. Decide the tax rule at checkout. It is deliberately zero today rather than
   invented.

## What the desktop app does with it

The screens no longer contain SQL. `repository.py` holds every statement the
interface uses, under a name, and two implementations answer to it:

  SqliteRepository  the local file, unchanged behaviour, still the default
  ApiRepository     writes locally, mirrors to this server, and pulls other
                    terminals' work into the local copy

Set the backend:

```
set HOTEL_BACKEND=api
set HOTEL_API_URL=http://192.168.1.20:8000
set HOTEL_API_TOKEN=<token from /auth/login>
```

Leave `HOTEL_BACKEND` unset and the app behaves exactly as before.

### How a booking travels

1. The desk writes the booking into its own SQLite file, so the receptionist
   sees it confirmed instantly and a power cut changes nothing.
2. The same operation goes into `sync_outbox` with a `client_op_id`.
3. When the server answers, the queue drains in order. A retry after a timeout
   carries the same id, so the booking lands once.
4. Other terminals pull `/sync/changes` and merge on natural keys (guest_ref,
   room_number, booking_ref), because the server issues UUIDs and the local
   file has its own integers.

Verified by `tests/test_two_terminals.py`, which runs two real SQLite files
against the real API: one books, the other pulls and sees it.
