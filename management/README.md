# Management dashboard

The online half of the system. Owners and managers read; the desk app writes.

## What it shows

Occupancy, guests in house, arrivals and departures today, cash taken today,
unpaid balances, a 14-day revenue chart, where the money came from, the latest
receipts, and a branch switcher across tenants. Everything comes from the
Firestore mirror the desk already writes (`hotels/{tenant}/...`).

## Run it without a project

Serve the folder over HTTP and it loads with demo data, which is how the layout
was checked:

```
python3 -m http.server 8765
```

then open `http://127.0.0.1:8765/`. Opening `index.html` straight from disk will
not work: browsers block ES modules on `file://`.

## Point it at a real project

1. `cp config.example.js config.js`, fill in the web app config from
   **Firebase console -> Project settings -> General -> Your apps**.
2. Enable **Authentication -> Sign-in method -> Email/Password**, and create the
   manager accounts. Nothing else signs in.
3. Give those accounts a claim the rules accept, either `manager: true` or
   `role: "Hotel Manager"`. Custom claims are set with the Admin SDK:
   `firebase_admin.auth.set_custom_user_claims(uid, {"manager": True})`.
4. Deploy:

```
firebase deploy --only hosting,firestore:rules
```

## Why read only

`firestore.rules` allows reads for a manager token and refuses every client
write. Money is decided at the desk, in one place, with the ledger's own rules.
A dashboard that can also write is a second till with weaker checks.

The desk writes with a service account, which bypasses these rules, so the rules
protect the browser only. See `../FIREBASE.md` section 5 for the full picture and
for the path to Auth plus Cloud Functions if you ever want management to act, not
just watch.
