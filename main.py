import os
import csv
import sqlite3
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from datetime import datetime

from hotel_app import Database, APP_DIR, money


class HotelApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Derycode Hotel Management")
        self.geometry("1180x720")
        self.minsize(900, 600)
        self.db = Database()
        self.user = None
        self.configure(bg="#edf2f7")
        self.login()

    def login(self):
        for child in self.winfo_children():
            child.destroy()
        frame = ttk.Frame(self, padding=35)
        frame.place(relx=.5, rely=.5, anchor="center")
        ttk.Label(frame, text="Derycode Hotel", font=("Segoe UI", 24, "bold")).grid(row=0, column=0, columnspan=2, pady=(0, 20))
        ttk.Label(frame, text="Username").grid(row=1, column=0, sticky="w")
        username = ttk.Entry(frame, width=28)
        username.grid(row=1, column=1, pady=5)
        ttk.Label(frame, text="Password").grid(row=2, column=0, sticky="w")
        password = ttk.Entry(frame, width=28, show="*")
        password.grid(row=2, column=1, pady=5)
        username.focus()

        def authenticate(_event=None):
            row = self.db.conn.execute(
                "SELECT u.*, r.name role FROM users u JOIN roles r ON r.id=u.role_id "
                "WHERE u.username=? AND u.password_hash=? AND u.active=1",
                (username.get().strip(), self.db.password_hash(password.get())),
            ).fetchone()
            if not row:
                messagebox.showerror("Login failed", "Invalid username or password.")
                return
            self.user = row
            self.db.log(row["id"], "LOGIN", "Successful login")
            self.build_shell()

        ttk.Button(frame, text="Sign in", command=authenticate).grid(row=3, column=0, columnspan=2, pady=15)
        password.bind("<Return>", authenticate)

    def build_shell(self):
        for child in self.winfo_children():
            child.destroy()
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)
        nav = tk.Frame(self, bg="#17324d", width=220)
        nav.grid(row=0, column=0, sticky="nsew")
        nav.grid_propagate(False)
        tk.Label(nav, text=self.db.setting("hotel_name"), fg="white", bg="#17324d",
                 font=("Segoe UI", 16, "bold"), pady=18).pack(fill="x")
        buttons = [
            ("Dashboard", self.dashboard),
            ("Rooms", self.rooms),
            ("Guests", self.guests),
            ("Bookings", self.bookings),
            ("Check-in", self.checkin),
            ("Check-out", self.checkout),
            ("Payments", self.payments),
            ("Housekeeping", self.housekeeping),
            ("Maintenance", self.maintenance),
            ("Reports", self.reports),
            ("Users", self.users),
            ("Settings", self.settings),
            ("Database Backup", self.backup_view),
        ]
        role = self.user["role"]
        allowed = {
            "Housekeeping Staff": {"Dashboard", "Rooms", "Housekeeping", "Maintenance", "Database Backup"},
            "Receptionist": {"Dashboard", "Rooms", "Guests", "Bookings", "Check-in", "Check-out", "Payments", "Reports", "Housekeeping", "Maintenance"},
            "Cashier": {"Dashboard", "Guests", "Payments", "Reports", "Database Backup"},
        }
        for text, command in buttons:
            if role in allowed and text not in allowed[role]:
                continue
            tk.Button(nav, text=text, anchor="w", padx=18, pady=9, bd=0, fg="white",
                      bg="#17324d", activebackground="#275b86", activeforeground="white",
                      font=("Segoe UI", 10), command=command).pack(fill="x")
        tk.Button(nav, text="Logout", anchor="w", padx=18, pady=9, bd=0, fg="#ffd2d2",
                  bg="#17324d", command=self.logout).pack(side="bottom", fill="x", pady=10)

        content = tk.Frame(self, bg="#edf2f7")
        content.grid(row=0, column=1, sticky="nsew")
        content.rowconfigure(0, weight=1)
        content.columnconfigure(0, weight=1)
        self.content = content
        self.dashboard()

    def clear(self):
        for child in self.content.winfo_children():
            child.destroy()

    def title(self, text):
        ttk.Label(self.content, text=text, font=("Segoe UI", 20, "bold")).pack(anchor="w", padx=25, pady=(20, 10))

    def logout(self):
        self.db.log(self.user["id"], "LOGOUT", "Successful logout")
        self.user = None
        self.login()

    def table(self, columns, rows, height=14):
        frame = ttk.Frame(self.content)
        frame.pack(fill="both", expand=True, padx=25, pady=10)
        tree = ttk.Treeview(frame, columns=columns, show="headings", height=height)
        for col in columns:
            tree.heading(col, text=col.replace("_", " ").title())
            tree.column(col, width=max(100, 150 if len(col) > 12 else 100), anchor="w")
        vsb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        for row in rows:
            tree.insert("", "end", values=row)
        return tree

    def dashboard(self):
        self.clear()
        self.title("Dashboard")
        cards = ttk.Frame(self.content)
        cards.pack(fill="x", padx=20)
        conn = self.db.conn
        today = datetime.now().date().isoformat()
        values = [
            ("Total Rooms", conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0]),
            ("Available", conn.execute("SELECT COUNT(*) FROM rooms WHERE status='Available'").fetchone()[0]),
            ("Occupied", conn.execute("SELECT COUNT(*) FROM rooms WHERE status='Occupied'").fetchone()[0]),
            ("Reserved", conn.execute("SELECT COUNT(*) FROM rooms WHERE status='Reserved'").fetchone()[0]),
            ("Maintenance", conn.execute("SELECT COUNT(*) FROM rooms WHERE status='Under Maintenance'").fetchone()[0]),
            ("Today's Check-ins", conn.execute(
                "SELECT COUNT(*) FROM bookings WHERE status='Confirmed' AND arrival_date=?", (today,)
            ).fetchone()[0]),
        ]
        for i, (label, value) in enumerate(values):
            card = tk.Frame(cards, bg="white", highlightbackground="#d9e2ec", highlightthickness=1)
            card.grid(row=i//3, column=i%3, padx=8, pady=8, sticky="nsew")
            cards.columnconfigure(i%3, weight=1)
            tk.Label(card, text=str(value), font=("Segoe UI", 22, "bold"), bg="white", fg="#17324d").pack(pady=(12, 2))
            tk.Label(card, text=label, font=("Segoe UI", 10), bg="white", fg="#5b6770").pack(pady=(0, 12))
        rows = conn.execute(
            """SELECT b.booking_ref,g.full_name,r.room_number,b.arrival_date,b.departure_date,b.status
               FROM bookings b JOIN guests g ON g.id=b.guest_id LEFT JOIN rooms r ON r.id=b.room_id
               ORDER BY b.id DESC LIMIT 12"""
        ).fetchall()
        ttk.Label(self.content, text="Recent bookings", font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=25, pady=(12, 0))
        self.table(("booking_ref", "full_name", "room_number", "arrival_date", "departure_date", "status"),
                   [tuple(r) for r in rows], 8)

    def rooms(self):
        self.clear()
        self.title("Room Management")
        toolbar = ttk.Frame(self.content)
        toolbar.pack(fill="x", padx=25)
        status_filter = tk.StringVar(value="All")
        ttk.Label(toolbar, text="Status").pack(side="left")
        ttk.Combobox(toolbar, textvariable=status_filter, values=["All", "Available", "Reserved", "Occupied", "Dirty", "Cleaning", "Under Maintenance", "Out of Service"], width=20,
                     state="readonly").pack(side="left", padx=5)

        def refresh():
            if status_filter.get() == "All":
                rows = self.db.conn.execute(
                    "SELECT r.room_number,rt.name,r.status,r.cleaning_status,r.description "
                    "FROM rooms r JOIN room_types rt ON rt.id=r.room_type_id ORDER BY r.room_number"
                ).fetchall()
            else:
                rows = self.db.conn.execute(
                    "SELECT r.room_number,rt.name,r.status,r.cleaning_status,r.description "
                    "FROM rooms r JOIN room_types rt ON rt.id=r.room_type_id WHERE r.status=? ORDER BY r.room_number",
                    (status_filter.get(),),
                ).fetchall()
            for child in table_frame.winfo_children():
                child.destroy()
            table = ttk.Treeview(table_frame, columns=("number","type","status","cleaning","description"), show="headings")
            for col in ("number","type","status","cleaning","description"):
                table.heading(col, text=col.title())
                table.column(col, width=180)
            table.pack(fill="both", expand=True)
            for row in rows:
                table.insert("", "end", values=tuple(row))
        table_frame = ttk.Frame(self.content)
        table_frame.pack(fill="both", expand=True, padx=25, pady=10)

        def add_room():
            dialog = tk.Toplevel(self)
            dialog.title("Add Room")
            dialog.transient(self)
            fields = {}
            for i, (label, key) in enumerate([
                ("Room number", "number"), ("Description", "description")
            ]):
                ttk.Label(dialog, text=label).grid(row=i, column=0, padx=10, pady=8, sticky="w")
                fields[key] = ttk.Entry(dialog, width=30)
                fields[key].grid(row=i, column=1, padx=10, pady=8)
            ttk.Label(dialog, text="Room type").grid(row=2, column=0, padx=10, pady=8, sticky="w")
            types = self.db.conn.execute("SELECT id,name FROM room_types ORDER BY name").fetchall()
            type_var = tk.StringVar()
            combo = ttk.Combobox(dialog, textvariable=type_var, values=[f"{r['id']} - {r['name']}" for r in types],
                                 state="readonly", width=27)
            combo.grid(row=2, column=1, padx=10, pady=8)
            if types:
                combo.current(0)
            def save():
                number = fields["number"].get().strip()
                if not number or not type_var.get():
                    messagebox.showerror("Validation", "Room number and type are required.")
                    return
                try:
                    type_id = int(type_var.get().split(" - ", 1)[0])
                    self.db.conn.execute(
                        "INSERT INTO rooms(room_number,room_type_id,status,description,cleaning_status) "
                        "VALUES (?,?,?,?,'Ready')",
                        (number, type_id, "Available", fields["description"].get().strip()),
                    )
                    self.db.conn.commit()
                    self.db.log(self.user["id"], "CREATE_ROOM", number)
                    dialog.destroy()
                    refresh()
                except sqlite3.IntegrityError:
                    messagebox.showerror("Duplicate", "That room number already exists.")
            ttk.Button(dialog, text="Save", command=save).grid(row=3, column=0, columnspan=2, pady=12)

        ttk.Button(toolbar, text="Add Room", command=add_room).pack(side="left", padx=(10,0))
        ttk.Button(toolbar, text="Refresh", command=refresh).pack(side="left", padx=5)
        refresh()

    def guests(self):
        self.clear()
        self.title("Guest Management")
        search = ttk.Entry(self.content, width=40)
        search.pack(anchor="w", padx=25)
        frame = ttk.Frame(self.content)
        frame.pack(fill="both", expand=True, padx=25, pady=10)

        def refresh():
            term = "%" + search.get().strip() + "%"
            rows = self.db.conn.execute(
                "SELECT guest_ref,full_name,phone,email,nationality,id_type,id_number,created_at "
                "FROM guests WHERE full_name LIKE ? OR phone LIKE ? OR id_number LIKE ? ORDER BY id DESC",
                (term, term, term),
            ).fetchall()
            for child in frame.winfo_children():
                child.destroy()
            table = ttk.Treeview(frame, columns=("ref","name","phone","email","nationality","id_type","id_number","created"),
                                show="headings")
            for col in ("ref","name","phone","email","nationality","id_type","id_number","created"):
                table.heading(col, text=col.title())
                table.column(col, width=135)
            table.pack(fill="both", expand=True)
            for row in rows:
                table.insert("", "end", values=tuple(row))
        search.bind("<KeyRelease>", lambda _event: refresh())

        def add_guest():
            dialog = tk.Toplevel(self)
            dialog.title("Register Guest")
            labels = ["Full name","Gender","Telephone","Email","Nationality","Address","ID type","ID number","Emergency contact"]
            fields = {}
            for i, label in enumerate(labels):
                ttk.Label(dialog, text=label).grid(row=i, column=0, padx=10, pady=5, sticky="w")
                fields[label] = ttk.Entry(dialog, width=35)
                fields[label].grid(row=i, column=1, padx=10, pady=5)
            def save():
                name = fields["Full name"].get().strip()
                if not name:
                    messagebox.showerror("Validation", "Full name is required.")
                    return
                existing = self.db.conn.execute(
                    "SELECT id FROM guests WHERE phone=? AND phone<>''",
                    (fields["Telephone"].get().strip(),),
                ).fetchone() if fields["Telephone"].get().strip() else None
                if existing:
                    messagebox.showerror("Duplicate guest", "A guest with this telephone number already exists.")
                    return
                ref = f"G-{datetime.now().strftime('%Y%m%d%H%M%S')}"
                self.db.conn.execute(
                    """INSERT INTO guests(guest_ref,full_name,gender,phone,email,nationality,address,id_type,
                       id_number,emergency_contact,created_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (ref, name, fields["Gender"].get().strip(), fields["Telephone"].get().strip(),
                     fields["Email"].get().strip(), fields["Nationality"].get().strip(),
                     fields["Address"].get().strip(), fields["ID type"].get().strip(),
                     fields["ID number"].get().strip(), fields["Emergency contact"].get().strip(),
                     datetime.now().isoformat(timespec="seconds")),
                )
                self.db.conn.commit()
                self.db.log(self.user["id"], "CREATE_GUEST", name)
                dialog.destroy()
                refresh()
            ttk.Button(dialog, text="Save", command=save).grid(row=len(labels), column=0, columnspan=2, pady=10)
        ttk.Button(self.content, text="Register Guest", command=add_guest).pack(anchor="w", padx=25, pady=(5,0))
        refresh()

    def bookings(self):
        self.clear()
        self.title("Room Booking")
        toolbar = ttk.Frame(self.content)
        toolbar.pack(fill="x", padx=25)
        table_frame = ttk.Frame(self.content)
        table_frame.pack(fill="both", expand=True, padx=25, pady=10)

        def refresh():
            rows = self.db.conn.execute(
                """SELECT b.id,b.booking_ref,g.full_name,r.room_number,b.arrival_date,b.departure_date,
                          b.status,b.rate,b.deposit FROM bookings b JOIN guests g ON g.id=b.guest_id
                   LEFT JOIN rooms r ON r.id=b.room_id ORDER BY b.id DESC"""
            ).fetchall()
            for child in table_frame.winfo_children():
                child.destroy()
            table = ttk.Treeview(table_frame, columns=("id","ref","guest","room","arrival","departure","status","charge","deposit"),
                                show="headings")
            for col in ("id","ref","guest","room","arrival","departure","status","charge","deposit"):
                table.heading(col, text=col.title())
                table.column(col, width=125)
            table.pack(fill="both", expand=True)
            for row in rows:
                table.insert("", "end", values=tuple(row))
            return table

        def create_booking():
            dialog = tk.Toplevel(self)
            dialog.title("Create Reservation")
            dialog.geometry("420x420")
            guests = self.db.conn.execute("SELECT id,full_name FROM guests ORDER BY full_name").fetchall()
            types = self.db.conn.execute("SELECT id,name,base_price FROM room_types ORDER BY name").fetchall()
            fields = {}
            guest_var = tk.StringVar()
            type_var = tk.StringVar()
            room_var = tk.StringVar(value="Automatic room assignment")
            grid = ttk.Frame(dialog, padding=15)
            grid.pack(fill="both", expand=True)
            ttk.Label(grid, text="Guest").grid(row=0, column=0, sticky="w", pady=7)
            guest_combo = ttk.Combobox(grid, textvariable=guest_var,
                                       values=[f"{g['id']} - {g['full_name']}" for g in guests],
                                       state="readonly", width=38)
            guest_combo.grid(row=0, column=1)
            ttk.Label(grid, text="Room type").grid(row=1, column=0, sticky="w", pady=7)
            type_combo = ttk.Combobox(grid, textvariable=type_var,
                                      values=[f"{r['id']} - {r['name']} ({r['base_price']})" for r in types],
                                      state="readonly", width=38)
            type_combo.grid(row=1, column=1)
            rooms = self.db.conn.execute(
                "SELECT r.id,r.room_number,rt.name FROM rooms r JOIN room_types rt ON rt.id=r.room_type_id "
                "WHERE r.status='Available' ORDER BY r.room_number"
            ).fetchall()
            ttk.Label(grid, text="Specific room").grid(row=2, column=0, sticky="w", pady=7)
            room_combo = ttk.Combobox(grid, textvariable=room_var,
                                      values=["Automatic room assignment"] + [f"{r['id']} - {r['room_number']} ({r['name']})" for r in rooms],
                                      state="readonly", width=38)
            room_combo.grid(row=2, column=1)
            for i, (label, key) in enumerate([
                ("Arrival date (YYYY-MM-DD)", "arrival"),
                ("Departure date (YYYY-MM-DD)", "departure"),
                ("Discount", "discount"),
                ("Deposit", "deposit"),
            ], start=3):
                ttk.Label(grid, text=label).grid(row=i, column=0, sticky="w", pady=7)
                fields[key] = ttk.Entry(grid, width=40)
                fields[key].insert(0, datetime.now().date().isoformat() if key == "arrival" else
                                   (datetime.now().date().replace().isoformat() if key == "departure" else "0"))
                fields[key].grid(row=i, column=1)
            def save():
                try:
                    if not guest_var.get() or not type_var.get():
                        raise ValueError("Guest and room type are required.")
                    guest_id = int(guest_var.get().split(" - ", 1)[0])
                    type_id = int(type_var.get().split(" - ", 1)[0])
                    room_id = None
                    if room_var.get() != "Automatic room assignment":
                        room_id = int(room_var.get().split(" - ", 1)[0])
                    booking_id, ref = self.db.create_booking(
                        guest_id, type_id, room_id,
                        fields["arrival"].get().strip(), fields["departure"].get().strip(),
                        float(fields["discount"].get() or 0),
                        float(fields["deposit"].get() or 0),
                        self.user["id"],
                    )
                    messagebox.showinfo("Booking created", f"Booking reference: {ref}")
                    dialog.destroy()
                    refresh()
                except (ValueError, sqlite3.IntegrityError) as exc:
                    messagebox.showerror("Cannot create booking", str(exc))
            ttk.Button(dialog, text="Confirm Reservation", command=save).pack(pady=10)
        ttk.Button(toolbar, text="New Reservation", command=create_booking).pack(side="left")
        ttk.Button(toolbar, text="Refresh", command=refresh).pack(side="left", padx=5)
        refresh()

    def checkin(self):
        self.clear()
        self.title("Check-in")
        frame = ttk.Frame(self.content)
        frame.pack(fill="both", expand=True, padx=25)
        rows = self.db.conn.execute(
            """SELECT b.id,b.booking_ref,g.full_name,r.room_number,b.arrival_date,b.status
               FROM bookings b JOIN guests g ON g.id=b.guest_id LEFT JOIN rooms r ON r.id=b.room_id
               WHERE b.status='Confirmed' ORDER BY b.arrival_date"""
        ).fetchall()
        table = ttk.Treeview(frame, columns=("id","ref","guest","room","arrival","status"), show="headings")
        for col in ("id","ref","guest","room","arrival","status"):
            table.heading(col, text=col.title())
            table.column(col, width=180)
        table.pack(fill="both", expand=True)
        for row in rows:
            table.insert("", "end", values=tuple(row))
        def perform():
            selected = table.selection()
            if not selected:
                messagebox.showwarning("Selection", "Select a booking.")
                return
            values = table.item(selected[0], "values")
            booking_id = int(values[0])
            booking = self.db.conn.execute("SELECT room_id FROM bookings WHERE id=?", (booking_id,)).fetchone()
            if not booking or not booking["room_id"]:
                messagebox.showerror("Room required", "This booking has no assigned room.")
                return
            if not messagebox.askyesno("Confirm check-in", f"Check in booking {values[1]}?"):
                return
            try:
                self.db.check_in(booking_id, booking["room_id"], self.user["id"])
                messagebox.showinfo("Checked in", "Guest check-in completed.")
                self.checkin()
            except (ValueError, sqlite3.IntegrityError) as exc:
                messagebox.showerror("Check-in failed", str(exc))
        ttk.Button(self.content, text="Check In Selected Guest", command=perform).pack(anchor="w", padx=25, pady=10)

    def checkout(self):
        self.clear()
        self.title("Check-out")
        frame = ttk.Frame(self.content)
        frame.pack(fill="both", expand=True, padx=25)
        rows = self.db.conn.execute(
            """SELECT b.id,b.booking_ref,g.full_name,r.room_number,b.departure_date,b.status
               FROM bookings b JOIN guests g ON g.id=b.guest_id LEFT JOIN rooms r ON r.id=b.room_id
               WHERE b.status='Checked In' ORDER BY b.departure_date"""
        ).fetchall()
        table = ttk.Treeview(frame, columns=("id","ref","guest","room","departure","status"), show="headings")
        for col in ("id","ref","guest","room","departure","status"):
            table.heading(col, text=col.title())
            table.column(col, width=180)
        table.pack(fill="both", expand=True)
        for row in rows:
            table.insert("", "end", values=tuple(row))
        def perform():
            selected = table.selection()
            if not selected:
                messagebox.showwarning("Selection", "Select a booking.")
                return
            values = table.item(selected[0], "values")
            booking_id = int(values[0])
            dialog = tk.Toplevel(self)
            dialog.title("Final Payment")
            ttk.Label(dialog, text="Final payment amount").grid(row=0, column=0, padx=10, pady=10)
            amount = ttk.Entry(dialog, width=20)
            amount.grid(row=0, column=1, padx=10, pady=10)
            ttk.Label(dialog, text="Method").grid(row=1, column=0, padx=10, pady=10)
            method = ttk.Combobox(dialog, values=["Cash","Bank transfer","Debit card","Credit card","MTN Mobile Money","Airtel Money"],
                                  state="readonly")
            method.set("Cash")
            method.grid(row=1, column=1, padx=10, pady=10)
            def complete():
                try:
                    result = self.db.checkout(booking_id, self.user["id"], float(amount.get() or 0), method.get())
                    messagebox.showinfo("Checkout complete",
                                        f"Invoice {result['invoice']}\nTotal: {result['total']:.2f}\nBalance: {result['balance']:.2f}")
                    dialog.destroy()
                    self.checkout()
                except (ValueError, sqlite3.IntegrityError) as exc:
                    messagebox.showerror("Checkout failed", str(exc))
            ttk.Button(dialog, text="Complete Checkout", command=complete).grid(row=2, column=0, columnspan=2, pady=10)
        ttk.Button(self.content, text="Check Out Selected Guest", command=perform).pack(anchor="w", padx=25, pady=10)

    def payments(self):
        self.clear()
        self.title("Payments")
        toolbar = ttk.Frame(self.content)
        toolbar.pack(fill="x", padx=25)
        frame = ttk.Frame(self.content)
        frame.pack(fill="both", expand=True, padx=25, pady=10)

        def refresh():
            rows = self.db.conn.execute(
                """SELECT p.receipt_number,g.full_name,p.amount,p.method,p.kind,p.status,p.created_at,u.username
                   FROM payments p LEFT JOIN guests g ON g.id=p.guest_id LEFT JOIN users u ON u.id=p.processed_by
                   ORDER BY p.id DESC"""
            ).fetchall()
            for child in frame.winfo_children():
                child.destroy()
            table = ttk.Treeview(frame, columns=("receipt","guest","amount","method","kind","status","date","employee"),
                                 show="headings")
            for col in ("receipt","guest","amount","method","kind","status","date","employee"):
                table.heading(col, text=col.title())
                table.column(col, width=145)
            table.pack(fill="both", expand=True)
            for row in rows:
                table.insert("", "end", values=tuple(row))

        def record_payment():
            dialog = tk.Toplevel(self)
            dialog.title("Record Payment")
            bookings = self.db.conn.execute(
                """SELECT b.id,g.full_name FROM bookings b JOIN guests g ON g.id=b.guest_id
                   WHERE b.status NOT IN ('Cancelled','Checked Out') ORDER BY b.id DESC"""
            ).fetchall()
            booking_var = tk.StringVar()
            method_var = tk.StringVar(value="Cash")
            amount = ttk.Entry(dialog, width=25)
            ttk.Label(dialog, text="Booking").grid(row=0, column=0, padx=10, pady=8, sticky="w")
            ttk.Combobox(dialog, textvariable=booking_var,
                         values=[f"{b['id']} - {b['full_name']}" for b in bookings],
                         state="readonly", width=24).grid(row=0, column=1, padx=10, pady=8)
            ttk.Label(dialog, text="Amount").grid(row=1, column=0, padx=10, pady=8, sticky="w")
            amount.grid(row=1, column=1, padx=10, pady=8)
            ttk.Label(dialog, text="Method").grid(row=2, column=0, padx=10, pady=8, sticky="w")
            ttk.Combobox(dialog, textvariable=method_var,
                         values=["Cash","Bank transfer","Debit card","Credit card","MTN Mobile Money","Airtel Money"],
                         state="readonly", width=24).grid(row=2, column=1, padx=10, pady=8)
            def save():
                try:
                    if not booking_var.get():
                        raise ValueError("Select a booking.")
                    value = float(amount.get())
                    if value <= 0:
                        raise ValueError("Amount must be greater than zero.")
                    booking_id = int(booking_var.get().split(" - ",1)[0])
                    guest_id = self.db.conn.execute("SELECT guest_id FROM bookings WHERE id=?", (booking_id,)).fetchone()["guest_id"]
                    receipt = f"RCPT-{datetime.now().strftime('%Y%m%d%H%M%S')}"
                    self.db.conn.execute(
                        """INSERT INTO payments(receipt_number,booking_id,guest_id,amount,method,kind,status,
                           processed_by,created_at) VALUES (?,?,?,?, 'Payment','Completed',?,?)""",
                        (receipt, booking_id, guest_id, value, method_var.get(), self.user["id"],
                         datetime.now().isoformat(timespec="seconds")),
                    )
                    self.db.conn.commit()
                    self.db.log(self.user["id"], "RECORD_PAYMENT", f"{receipt}: {value}")
                    dialog.destroy()
                    refresh()
                except (ValueError, sqlite3.IntegrityError) as exc:
                    messagebox.showerror("Payment failed", str(exc))
            ttk.Button(dialog, text="Record Payment", command=save).grid(row=3, column=0, columnspan=2, pady=10)

        ttk.Button(toolbar, text="Record Payment", command=record_payment).pack(side="left")
        ttk.Button(toolbar, text="Refresh", command=refresh).pack(side="left", padx=5)
        refresh()

    def housekeeping(self):
        self.clear()
        self.title("Housekeeping")
        frame = ttk.Frame(self.content)
        frame.pack(fill="both", expand=True, padx=25)
        def refresh():
            rows = self.db.conn.execute(
                """SELECT r.room_number,r.status,r.cleaning_status,r.description
                   FROM rooms r WHERE r.cleaning_status IN ('Dirty','Cleaning') OR r.status='Dirty'
                   ORDER BY r.room_number"""
            ).fetchall()
            for child in frame.winfo_children():
                child.destroy()
            table = ttk.Treeview(frame, columns=("room","status","cleaning","description"), show="headings")
            for col in ("room","status","cleaning","description"):
                table.heading(col, text=col.title())
                table.column(col, width=220)
            table.pack(fill="both", expand=True)
            for row in rows:
                table.insert("", "end", values=tuple(row))
            def update(status):
                selected = table.selection()
                if not selected:
                    messagebox.showwarning("Selection", "Select a room.")
                    return
                room_number = table.item(selected[0], "values")[0]
                room_status = "Available" if status in ("Ready","Inspected","Clean") else status
                self.db.conn.execute(
                    "UPDATE rooms SET cleaning_status=?, status=? WHERE room_number=?",
                    (status, room_status, room_number),
                )
                self.db.conn.commit()
                self.db.log(self.user["id"], "UPDATE_HOUSEKEEPING", f"{room_number}: {status}")
                refresh()
            toolbar = ttk.Frame(frame)
            toolbar.pack(side="bottom", pady=5)
            for status in ("Cleaning","Clean","Inspected","Ready"):
                ttk.Button(toolbar, text=status, command=lambda s=status:update(s)).pack(side="left", padx=4)
        refresh()

    def maintenance(self):
        self.clear()
        self.title("Maintenance")
        toolbar = ttk.Frame(self.content)
        toolbar.pack(fill="x", padx=25)
        frame = ttk.Frame(self.content)
        frame.pack(fill="both", expand=True, padx=25)
        def refresh():
            rows = self.db.conn.execute(
                """SELECT r.room_number,m.issue,m.status,m.created_at,m.resolved_at
                   FROM maintenance_requests m JOIN rooms r ON r.id=m.room_id ORDER BY m.id DESC"""
            ).fetchall()
            for child in frame.winfo_children():
                child.destroy()
            table = ttk.Treeview(frame, columns=("room","issue","status","created","resolved"), show="headings")
            for col in ("room","issue","status","created","resolved"):
                table.heading(col, text=col.title())
                table.column(col, width=180)
            table.pack(fill="both", expand=True)
            for row in rows:
                table.insert("", "end", values=tuple(row))
        def add_request():
            dialog = tk.Toplevel(self)
            dialog.title("Maintenance Request")
            rooms = self.db.conn.execute("SELECT id,room_number FROM rooms ORDER BY room_number").fetchall()
            room_var = tk.StringVar()
            issue = ttk.Entry(dialog, width=40)
            ttk.Label(dialog, text="Room").grid(row=0,column=0,padx=10,pady=8)
            ttk.Combobox(dialog,textvariable=room_var,
                         values=[f"{r['id']} - {r['room_number']}" for r in rooms],
                         state="readonly",width=38).grid(row=0,column=1,padx=10,pady=8)
            ttk.Label(dialog,text="Issue").grid(row=1,column=0,padx=10,pady=8)
            issue.grid(row=1,column=1,padx=10,pady=8)
            def save():
                if not room_var.get() or not issue.get().strip():
                    messagebox.showerror("Validation","Room and issue are required.")
                    return
                room_id=int(room_var.get().split(" - ",1)[0])
                self.db.conn.execute(
                    "INSERT INTO maintenance_requests(room_id,issue,status,requested_by,created_at) VALUES (?,?,?,?,?)",
                    (room_id,issue.get().strip(),"Open",self.user["id"],datetime.now().isoformat(timespec="seconds")),
                )
                self.db.conn.execute("UPDATE rooms SET status='Under Maintenance' WHERE id=?", (room_id,))
                self.db.conn.commit()
                self.db.log(self.user["id"],"MAINTENANCE_REQUEST",issue.get().strip())
                dialog.destroy()
                refresh()
            ttk.Button(dialog,text="Submit",command=save).grid(row=2,column=0,columnspan=2,pady=10)
        ttk.Button(toolbar,text="New Request",command=add_request).pack(side="left")
        ttk.Button(toolbar,text="Refresh",command=refresh).pack(side="left",padx=5)
        refresh()

    def reports(self):
        self.clear()
        self.title("Reports")
        toolbar = ttk.Frame(self.content)
        toolbar.pack(fill="x", padx=25)
        frame = ttk.Frame(self.content)
        frame.pack(fill="both", expand=True, padx=25, pady=10)
        report_var = tk.StringVar(value="Rooms")

        def run():
            report = report_var.get()
            if report == "Rooms":
                rows = self.db.conn.execute(
                    "SELECT room_number,status,cleaning_status FROM rooms ORDER BY room_number"
                ).fetchall()
                columns=("room_number","status","cleaning_status")
            elif report == "Outstanding balances":
                rows = self.db.conn.execute(
                    """SELECT b.booking_ref,g.full_name,b.rate,
                              COALESCE((SELECT SUM(amount) FROM payments p WHERE p.booking_id=b.id AND p.status='Completed'),0) paid
                       FROM bookings b JOIN guests g ON g.id=b.guest_id
                       WHERE b.status!='Cancelled'"""
                ).fetchall()
                rows=[(r[0],r[1],r[2]-r[3]) for r in rows]
                columns=("booking_ref","guest","outstanding")
            elif report == "Daily revenue":
                today=datetime.now().date().isoformat()
                rows=self.db.conn.execute(
                    "SELECT receipt_number,amount,method,created_at FROM payments "
                    "WHERE substr(created_at,1,10)=? AND status='Completed'",
                    (today,),
                ).fetchall()
                columns=("receipt_number","amount","method","created_at")
            else:
                rows=self.db.conn.execute(
                    "SELECT receipt_number,amount,method,kind,status,created_at FROM payments "
                    "WHERE status='Completed' ORDER BY id DESC"
                ).fetchall()
                columns=("receipt_number","amount","method","kind","status","created_at")
            for child in frame.winfo_children(): child.destroy()
            table=ttk.Treeview(frame,columns=columns,show="headings")
            for col in columns:
                table.heading(col,text=col.title())
                table.column(col,width=150)
            table.pack(fill="both",expand=True)
            for row in rows: table.insert("", "end", values=tuple(row))
            def export_csv():
                path=filedialog.asksaveasfilename(defaultextension=".csv",filetypes=[("CSV","*.csv")])
                if not path:return
                with open(path,"w",newline="",encoding="utf-8-sig") as f:
                    writer=csv.writer(f)
                    writer.writerow(columns)
                    writer.writerows(rows)
                messagebox.showinfo("Export complete",path)
            ttk.Button(frame,text="Export CSV",command=export_csv).pack(side="bottom",pady=5)

        report_combo = ttk.Combobox(toolbar, textvariable=report_var, state="readonly",
                                    values=["Rooms","Outstanding balances","Daily revenue","Payments"])
        report_combo.pack(side="left")
        ttk.Button(toolbar, text="Generate", command=run).pack(side="left", padx=5)
        run()

    def users(self):
        if self.user["role"] != "Administrator":
            messagebox.showerror("Permission denied", "Only administrators can manage users.")
            return
        self.clear()
        self.title("User Management")
        frame = ttk.Frame(self.content)
        frame.pack(fill="both", expand=True, padx=25, pady=10)

        def refresh():
            rows=self.db.conn.execute(
                "SELECT u.id,u.username,u.full_name,r.name,u.active "
                "FROM users u JOIN roles r ON r.id=u.role_id ORDER BY u.username"
            ).fetchall()
            for child in frame.winfo_children(): child.destroy()
            table=ttk.Treeview(frame,columns=("id","username","name","role","active"),show="headings")
            for col in ("id","username","name","role","active"):
                table.heading(col,text=col.title())
                table.column(col,width=180)
            table.pack(fill="both",expand=True)
            for row in rows: table.insert("", "end", values=tuple(row))
            def add_user():
                dialog=tk.Toplevel(self)
                dialog.title("Create User")
                username=ttk.Entry(dialog,width=28)
                full_name=ttk.Entry(dialog,width=28)
                password=ttk.Entry(dialog,width=28,show="*")
                role_var=tk.StringVar()
                fields=[("Username",username),("Full name",full_name),("Password",password)]
                for i,(label,entry) in enumerate(fields):
                    ttk.Label(dialog,text=label).grid(row=i,column=0,padx=10,pady=7,sticky="w")
                    entry.grid(row=i,column=1,padx=10,pady=7)
                ttk.Label(dialog,text="Role").grid(row=3,column=0,padx=10,pady=7,sticky="w")
                roles=self.db.conn.execute("SELECT id,name FROM roles ORDER BY name").fetchall()
                combo=ttk.Combobox(dialog,textvariable=role_var,
                                   values=[f"{r['id']} - {r['name']}" for r in roles],
                                   state="readonly",width=27)
                combo.grid(row=3,column=1,padx=10,pady=7)
                def save():
                    if not username.get().strip() or not full_name.get().strip() or not password.get() or not role_var.get():
                        messagebox.showerror("Validation","All fields are required.")
                        return
                    try:
                        role_id=int(role_var.get().split(" - ",1)[0])
                        self.db.conn.execute(
                            "INSERT INTO users(username,password_hash,full_name,role_id,active) VALUES (?,?,?,?,1)",
                            (username.get().strip(),self.db.password_hash(password.get()),full_name.get().strip(),role_id),
                        )
                        self.db.conn.commit()
                        self.db.log(self.user["id"],"CREATE_USER",username.get().strip())
                        dialog.destroy()
                        refresh()
                    except sqlite3.IntegrityError:
                        messagebox.showerror("Duplicate","That username already exists.")
                ttk.Button(dialog,text="Create",command=save).grid(row=4,column=0,columnspan=2,pady=10)
            ttk.Button(frame,text="Create User",command=add_user).pack(side="bottom",pady=5)
        refresh()

    def settings(self):
        if self.user["role"] != "Administrator":
            messagebox.showerror("Permission denied","Only administrators can change hotel settings.")
            return
        self.clear()
        self.title("Hotel Settings")
        form=ttk.Frame(self.content,padding=25)
        form.pack(fill="both",expand=True)
        keys=[
            ("hotel_name","Hotel name"),("hotel_address","Hotel address"),
            ("hotel_phone","Telephone"),("hotel_email","Email"),
            ("currency","Currency"),("tax_rate","Tax rate (%)"),
            ("check_in_time","Check-in time"),("check_out_time","Check-out time"),
        ]
        entries={}
        for i,(key,label) in enumerate(keys):
            ttk.Label(form,text=label).grid(row=i,column=0,sticky="w",pady=7)
            entry=ttk.Entry(form,width=45)
            entry.insert(0,self.db.setting(key))
            entry.grid(row=i,column=1,pady=7,padx=10)
            entries[key]=entry
        def save():
            try:
                tax=float(entries["tax_rate"].get())
                if tax<0 or tax>100:
                    raise ValueError("Tax rate must be between 0 and 100.")
                for key,entry in entries.items():
                    self.db.conn.execute(
                        "INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key,entry.get().strip()),
                    )
                self.db.conn.commit()
                self.db.log(self.user["id"],"UPDATE_SETTINGS","Hotel settings")
                messagebox.showinfo("Saved","Hotel settings saved.")
            except (ValueError,sqlite3.IntegrityError) as exc:
                messagebox.showerror("Invalid settings",str(exc))
        ttk.Button(form,text="Save Settings",command=save).grid(row=len(keys),column=0,columnspan=2,pady=15)

    def backup_view(self):
        self.clear()
        self.title("Database Backup")
        frame=ttk.Frame(self.content,padding=25)
        frame.pack(fill="both",expand=True)
        def backup():
            destination=filedialog.askdirectory(title="Choose backup folder")
            if not destination:return
            try:
                path=self.db.backup(destination)
                self.db.log(self.user["id"],"DATABASE_BACKUP",path)
                messagebox.showinfo("Backup created",path)
            except Exception as exc:
                messagebox.showerror("Backup failed",str(exc))
        def restore():
            source=filedialog.askopenfilename(title="Select backup",filetypes=[("SQLite database","*.db")])
            if not source:return
            if not messagebox.askyesno("Confirm restore","Restoring will replace the current database. Continue?"):
                return
            try:
                self.db.restore(source)
                self.db.log(self.user["id"],"DATABASE_RESTORE",source)
                messagebox.showinfo("Restore complete","Database restored successfully.")
            except Exception as exc:
                messagebox.showerror("Restore failed",str(exc))
        ttk.Button(frame,text="Create Backup",command=backup).grid(row=0,column=0,padx=10,pady=10)
        ttk.Button(frame,text="Restore from Backup",command=restore).grid(row=0,column=1,padx=10,pady=10)


if __name__ == "__main__":
    app = HotelApp()
    app.mainloop()
