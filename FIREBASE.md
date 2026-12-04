# Firebase as the hotel's backend

This turns Firestore into the cloud of record for the desk. The till keeps
working from its local SQLite file, so a dead connection never stops a check-in,
and every write is pushed to Firestore as soon as one exists.

```
  desktop app (tkinter)
        │  writes
        ▼
  local SQLite ──► outbox ──► Firestore  hotels/{tenant}/…
        ▲                          │
        └────── pull() ◄───────────┘
```

## 1. Create the project

1. console.firebase.google.com, **Add project**. One project per hotel is the
   simplest thing to reason about and to bill.
2. **Build → Firestore Database → Create database → Native mode.** Pick the
   region closest to the hotel; it cannot be changed later.
3. Leave the default rules for now. They only govern browser and mobile clients;
   the desktop app talks as a service account, which bypasses rules entirely
   (see *Security* below).

## 2. Give the desk credentials

1. **Project settings → Service accounts → Generate new private key.** A JSON
   file downloads. Treat it like the hotel's bank password.
2. On the desk, put it somewhere only that Windows user can read, for example
   `C:\ProgramData\DerycodeHotel\firebase-service-account.json`.
3. Set the environment for the app:

```
setx HOTEL_BACKEND firebase
setx FIREBASE_PROJECT_ID your-project-id
setx FIREBASE_CREDENTIALS C:\ProgramData\DerycodeHotel\firebase-service-account.json
setx HOTEL_TENANT_ID main-hotel
```

`HOTEL_TENANT_ID` is the branch. Two hotels can share one project, each with its
own `hotels/{tenant}/…` subtree, and neither can see the other's ledger.

Install the SDK on that desk only:

```
pip install -r requirements-firebase.txt
```

A desk with `HOTEL_BACKEND=firebase` but no credentials still opens, still takes
bookings, and simply queues its writes until someone finishes the setup.

## 3. What lands in Firestore

```
hotels/{tenant}/guests/{guest_ref}
hotels/{tenant}/rooms/{room_number}
hotels/{tenant}/bookings/{booking_ref}
hotels/{tenant}/payments/{receipt_number}
hotels/{tenant}/journal/{entry_number}
hotels/{tenant}/audit/{timestamp}-{action}
```

Document ids are the hotel's own references, not generated ids. That is the
reason this backend can reconcile at all: a payment carries `booking_ref`, and
`booking_ref` is the booking document's id. The Postgres mirror in `backend/`
cannot do this, because the desk sends integer ids where the server expects
UUIDs.

Money is stored as whole cents (`rate_cents`, `amount_cents`), even though the
desk's SQLite columns are `REAL`. The ledger document carries its lines, so the
cloud copy of the books balances on its own:

```json
{
  "entry_number": "JE-PAYMENT-14",
  "debit_total_cents": 5000000,
  "credit_total_cents": 5000000,
  "lines": [
    {"account": "1000", "debit_cents": 5000000, "credit_cents": 0},
    {"account": "1100", "debit_cents": 0, "credit_cents": 5000000}
  ]
}
```

## 4. Offline behaviour

The outbox is the `sync_outbox` table in the local file.

* `flush()` pushes unsent documents in order.
* A document that keeps failing is **set aside** and the queue moves on, so one
  bad write cannot freeze the till. `failed_writes()` lists them for a human.
* `pull()` asks for everything with `updated_at` newer than the stored cursor and
  merges it into the local file: guest details, room status and cleaning status,
  booking status, and payments made at another terminal.

Conflict policy, stated plainly: the desk that wrote last wins on a document, and
the money on a booking is written once, at booking time. Two terminals are not
allowed to hold a genuine double-booking race, because room availability is only
checked against the local file. Fixing that needs the booking write to happen in
a Firestore transaction, which an offline desk cannot do.

## 5. Security, and the honest risk

A service-account JSON is **full administrative access** to the project. Anyone
who copies it off the desk can read and rewrite the hotel's entire ledger.

What that means today:

* the JSON lives on the till machine, so a stolen laptop is a stolen project;
* use a dedicated project per hotel, never a shared one;
* rotate the key if a machine leaves the building;
* Firestore rules do not protect you here, because the service account bypasses
  them.

The way to close this properly, when you are ready:

1. **Firebase Auth** for staff, one account per person.
2. Security rules that allow a receptionist to write payments and a manager to
   void them, and that make `journal` **append-only** (no update, no delete), so
   the cloud copy of the books cannot be edited even by a compromised desk.
3. Move the money rules (room availability, deposit application, checkout
   balance) into a **Cloud Function**, so the cloud, not the laptop, decides
   whether the books balance. This is the only design where a dishonest terminal
   cannot invent a payment.

Until step 3 exists, Firestore is a faithful copy of what the desk decided, not
an authority over it.

## 6. What the owner gets from a phone

* **Firestore console**: browse bookings, payments and the journal for any
  branch, today, no server of ours involved.
* **BigQuery export** (Firestore → BigQuery): nightly occupancy, revenue by room
  type, arrears, and a queryable history that survives a dead laptop.
* A small read-only web page (Firebase Hosting, one HTML file plus Auth) is the
  natural next step and gives the owner occupancy, arrivals, cash taken and who
  owes, without exposing write access.

## 7. Cost

For one hotel the free tier (50,000 document reads and 20,000 writes a day) is
comfortably enough: a busy desk does a few hundred writes a day. The things that
break the free tier are per-second live listeners on large collections and
client-side reports that read every document; neither is used here. Watch the
`pull()` query: it is one query per collection per pull, not per document.

## 8. What is not done yet

1. The Firebase Auth + rules model in section 5, steps 1 and 2.
2. Cloud Functions for the money rules in section 5, step 3.
3. Invoices and check-in/check-out timestamps are not mirrored yet; bookings and
   payments are.
4. No background timer: `pull()` runs when the desk asks (app start, and the
   refresh buttons). A five-minute timer is a small change if you want the two
   desks to converge on their own.
