# Derycode Hotel Management

Windows desktop hotel room, guest, reservation, reception, billing, housekeeping, reporting, and database backup application.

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

The operational database is stored at `hotel.db` beside `main.py`.
