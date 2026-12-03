# Derycode Hotel Management

Windows desktop hotel room, guest, reservation, reception, billing, housekeeping, reporting, and database backup application.

The administrator can configure the business profile, contact and tax details, logo, operating hours, currency, and application theme in **Settings**. The dashboard uses saved room, booking, invoice, service-charge, and completed-payment records for its room counts, occupancy, arrivals and departures, revenue, and outstanding balances. Its trend selector shows 7- and 30-day revenue, six-month revenue, recent occupancy, or booking volume. Quick actions open common workflows, and the sidebar groups pages into collapsible sections. In **Payments**, select a payment and choose **Print Selected Receipt** to create a branded HTML receipt that can be printed or saved as PDF from a browser.

## Branding, room photos, and website access

- Choose a logo in **Settings > Business profile**. The logo appears on the sign-in screen and navigation sidebar and is included on printed receipts.
- The Windows executable and app window use the Derycode brand icon generated from `assets\DerycodeHotel.ico`.
- Add a room photo while creating a room, or select an existing room and choose **Add / Change Photo**. Select **View Photo** to preview it. Room photos support PNG, JPEG, WebP, GIF, and BMP.
- Choose **Website Admin** to save an admin dashboard URL and open it in your default browser. Sign-in remains on the website; the app does not store website passwords or synchronize booking data.
- **Warm Luxury** is the default theme. Ocean, Forest, Sunset, and Slate remain available in **Settings > Operations & appearance**.

## Requirements

- Windows 10 or 11
- Python 3.12
- Internet access only when installing dependencies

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

Change the default password and create role-specific users after the first login.

## Tests

```powershell
python -m unittest -v test_hotel_app.py
```

## Package Windows executable

```powershell
pyinstaller hotel.spec
```

The executable is created in `dist\DerycodeHotel.exe`.

## Backup and restore

Use **Database Backup** in the application to create or restore SQLite backups. Restore requires confirmation and validates backup integrity first.

The operational database is stored at `hotel.db` beside `main.py`. SQLite uses write-ahead logging and full synchronous durability; create backups through the application so active database changes are captured consistently.

## Accounting ledger foundation

New booking deposits, payments, and checkout invoices are posted as balanced, immutable journal entries. `Database.trial_balance()` returns the ledger totals, and `Database.accounting_coverage()` reports completed payments and invoices that have no journal entry. Existing financial records are preserved but are not automatically backfilled; reconcile legacy transactions and establish opening balances before using this ledger as a complete financial statement.

## Backend

The app can run against the hotel's own PostgreSQL server instead of the local
file. See `backend/README.md`. The interface talks to `repository.py`; the local
SQLite implementation stays the default, so an existing install keeps working
until `HOTEL_BACKEND=api` is set.
