# Derycode Hotel Management

Windows desktop hotel room, guest, reservation, reception, billing, housekeeping, reporting, and database backup application.

[View pricing](./PRICING.md): once-off purchase and yearly subscription options.

The interface uses larger, bold navigation and headings, roomier controls and tables, and consistent spacing while retaining the Warm Luxury palette.

The administrator can configure the business profile, contact and tax details, logo, operating hours, currency, and application theme in **Settings**. The dashboard uses saved room, booking, invoice, service-charge, and completed-payment records for its room counts, occupancy, arrivals and departures, revenue, and outstanding balances. Its trend selector shows 7- and 30-day revenue, six-month revenue, recent occupancy, or booking volume. Quick actions open common workflows, and the sidebar groups pages into collapsible sections. In **Payments**, select a payment and choose **Print Selected Receipt** to create a branded HTML receipt that can be printed or saved as PDF from a browser.

## Branding, room photos, and website access

- Choose a logo in **Settings > Business profile**. The logo appears on the sign-in screen and navigation sidebar and is included on printed receipts.
- The Windows executable and app window use the Derycode brand icon generated from `assets\DerycodeHotel.ico`.
- Add a room photo while creating a room, or select an existing room and choose **Add / Change Photo**. Select **View Photo** to preview it. Room photos support PNG, JPEG, WebP, GIF, and BMP.
- Choose **Website Admin** to save an admin dashboard URL and open it in your default browser. Sign-in remains on the website; the app does not store website passwords or synchronize booking data.
- **Warm Luxury** is the default theme. Ocean, Forest, Sunset, and Slate remain available in **Settings > Operations & appearance**.
- After sign-in, the app checks public GitHub Releases for a newer version at most once every 24 hours. Use **Check for Updates** in the top bar to check at any time. When an update is available, the app asks whether to open its release page so you can review and download it; updates are not installed automatically.

## Requirements

- Windows 10 or 11
- Python 3.12
- Internet access for installing dependencies and checking for updates

## Install and run

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

Default login:

- Username: `admin`
- Password: `admin123`

Create role-specific users in **User Management** after the first login. The seeded
`admin` / `admin123` account exists on every fresh database, so a real install must
either change that password or stop using the account. There is no password-change
screen in the app yet (see Known gaps).

## Tests

```powershell
python -m unittest -v test_hotel_app.py
```

## Package Windows executable

```powershell
pyinstaller hotel.spec
```

The executable is created in `dist\DerycodeHotel.exe`.

## Cloud backends

The desk works offline by design: it always writes to its local file first, then
mirrors to the cloud. Two cloud backends are included.

`HOTEL_BACKEND=firebase` puts Firestore behind the desk, with one Firestore
subtree per branch, so the owner can read the books from anywhere and two hotels
can share a project without sharing a ledger. Setup, data shape, security model
and costs are in FIREBASE.md.

`HOTEL_BACKEND=api` points at the Postgres server in `backend/` instead. It is
tested but not yet reconciled with the desk's integer ids; see `backend/README.md`.

## Known gaps

These are real and not hidden:

1. The screens now open through the seam (`make_repository()`), so
   `HOTEL_BACKEND` selects the data layer: `sqlite` (default), `api` (the
   `backend/` Postgres server) or `firebase` (Firestore, see `FIREBASE.md`).
   The two remote backends mirror writes and pull changes, but the money rules
   still run on the desk.
2. The app has no screen to change a password, cancel a booking, void or refund a
   payment, edit a guest, or delete a room. The database supports the states; the
   interface does not offer them.
3. `backend/schema.sql` is the only migration. There is no versioned migration
   step, so an existing server database is changed by re-running that file.
4. Tax is zero at the server and comes from the `tax_rate` setting on the desktop.
   The two ledgers disagree whenever that setting is not zero.

## Backup and restore

Use **Database Backup** in the application to create or restore SQLite backups. Restore requires confirmation and validates backup integrity first.

The operational database is stored at `hotel.db` beside `main.py`. SQLite uses write-ahead logging and full synchronous durability; create backups through the application so active database changes are captured consistently.

## Accounting

Open **Financial Management > Accounting** to view the chart of accounts, filter and export a trial balance, and inspect journal entry lines. New booking deposits, payments, and checkout invoices post balanced, immutable journal entries. Administrator and Hotel Manager roles have access; the Accountant role can access the accounting and reporting pages.

Existing financial records are preserved but are not automatically backfilled. The Accounting page reports payments and invoices without journal entries; reconcile those legacy transactions and establish opening balances before using the ledger as a complete financial statement.

## Responsive multi-hotel web app

The separate `web\` project is the start of the online version. It has responsive screens for hotel workspaces, dashboard, rooms, guests, bookings/check-in/out, payments, housekeeping, maintenance, reports, and administrator-managed staff. A user's hotel membership determines which workspace and role they can access. The existing Windows desktop app continues to work independently.

The web project currently uses SQLite for local development and can use PostgreSQL in deployment. It does not import the desktop `hotel.db`; migrate and reconcile a copy before using this for live operations. The existing accounting ledger, invoices, receipt printing, room photos, and backup/restore workflows still need migration before the web app replaces the desktop app.

### Run locally

```powershell
cd web
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
$env:DJANGO_DEBUG = "1"
python manage.py runserver
```

Sign in at `http://127.0.0.1:8000/admin/` to create the initial user if needed, then use the web app to create a hotel workspace and add staff accounts. For LAN testing, set `DJANGO_ALLOWED_HOSTS` to include the computer's LAN hostname/IP before starting the server. Do not expose Django's development server to the public internet.

### Production configuration

Set `DJANGO_DEBUG=0`, a strong random `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, and PostgreSQL connection variables (`DB_ENGINE=postgresql`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, and `DB_PORT`) in the hosting environment. Deploy behind HTTPS with a production WSGI server and managed PostgreSQL backups. Database migrations must run before deploying an application release. PWA support caches static assets only; it does not support offline bookings or payments.

## Restaurant and bar

The front desk, manager and directors consoles share one restaurant and bar
screen (`management/pos.js`). It is the same code in all three, so a bill taken
at the desk is the same row the CEO sees in the revenue tiles.

Before it can take orders, the tables must exist in the `hotel` schema. Run
`sql/003_restaurant_bar.sql` once in the Supabase SQL editor for the project the
consoles point at. Until then the screen shows a setup notice and the hotel side
(rooms, bookings, payments, reports) keeps working untouched.

Nothing is seeded. Add real dishes and drinks from "Add menu item" (manager and
CEO only), or with SQL. Menu prices can only be changed by a manager or the CEO;
the database enforces that, not just the page.

Money from a settled bill goes into the existing `payments` table with
`kind = 'Restaurant'` or `kind = 'Bar'`, so restaurant and bar takings appear in
the same ledger, the same by-method table and the same monthly revenue as room
payments.
