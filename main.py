import os
import csv
import html
from http.client import HTTPException
import sqlite3
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from datetime import datetime, timedelta
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from urllib.parse import urlparse
import webbrowser

from PIL import Image, ImageTk

from hotel_app import Database, APP_DIR, money
from repository import make_repository

from update_checker import fetch_newer_release, release_page_url


APP_VERSION = "1.5.0-beta.4"


class HotelApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.option_add("*Font", ("Segoe UI", 11))
        self.title(f"Derycode Hotel Management {APP_VERSION}")
        icon_path = Path(APP_DIR) / "assets" / "DerycodeHotel.ico"
        # A missing or unreadable icon must never stop the hotel opening: this
        # used to raise TclError on any install that shipped without assets.
        try:
            if icon_path.is_file():
                self.iconbitmap(default=str(icon_path))
        except tk.TclError:
            pass
        self.geometry("1280x820")
        self.minsize(1080, 700)
        # The seam: HOTEL_BACKEND picks the data layer (sqlite, api, firebase).
        # Unset, this is the same local Database() the app has always used.
        self.db = make_repository()
        self.user = None
        self.update_result_queue = Queue()
        self.update_check_in_progress = False
        self.configure(bg="#edf2f7")
        self.login()

    def colors(self):
        palettes = {
            "Ocean": {
                "bg": "#edf2f7", "card": "#ffffff", "text": "#17324d",
                "muted": "#66788a", "primary": "#17324d", "accent": "#138a91",
                "border": "#d9e2ec",
            },
            "Forest": {
                "bg": "#edf4ef", "card": "#ffffff", "text": "#214536",
                "muted": "#66786d", "primary": "#214536", "accent": "#488b63",
                "border": "#d5e3d8",
            },
            "Sunset": {
                "bg": "#f8f1ec", "card": "#ffffff", "text": "#573a35",
                "muted": "#88736c", "primary": "#573a35", "accent": "#d27a49",
                "border": "#eadbd2",
            },
            "Slate": {
                "bg": "#edf0f3", "card": "#ffffff", "text": "#303c4a",
                "muted": "#6d7885", "primary": "#303c4a", "accent": "#547da5",
                "border": "#d8dee5",
            },
            "Warm Luxury": {
                "bg": "#f5f1e8", "card": "#fffdf7", "text": "#26352d",
                "muted": "#756f64", "primary": "#1f382f", "accent": "#8e6d3c",
                "border": "#e1d8c8",
            },
        }
        return palettes.get(self.db.setting("theme"), palettes["Warm Luxury"])

    @staticmethod
    def normalize_website_url(value):
        value = value.strip()
        if not value:
            raise ValueError("Enter the website admin dashboard address.")
        if "://" not in value:
            value = "https://" + value
        parsed = urlparse(value)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("Enter a valid website address beginning with http:// or https://.")
        if parsed.username or parsed.password:
            raise ValueError("Do not include a username or password in the website address.")
        return value

    def load_image(self, path, size):
        try:
            with Image.open(path) as image:
                image.thumbnail(size, Image.Resampling.LANCZOS)
                return ImageTk.PhotoImage(image.convert("RGBA"), master=self)
        except (OSError, Image.DecompressionBombError) as exc:
            messagebox.showwarning("Image unavailable", f"Could not load the selected image:\n{exc}")
            return None

    @staticmethod
    def validate_image(path):
        try:
            with Image.open(path) as image:
                image.verify()
        except (OSError, Image.DecompressionBombError) as exc:
            raise ValueError(f"Choose a valid image file.\n{exc}") from exc

    def configure_styles(self, colors):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TFrame", background=colors["bg"])
        style.configure("TLabel", background=colors["bg"], foreground=colors["text"],
                        font=("Segoe UI", 11))
        style.configure("TButton", background=colors["card"], foreground=colors["text"],
                        padding=(14, 10), font=("Segoe UI", 11, "bold"))
        style.map("TButton", background=[("active", colors["border"])],
                  foreground=[("disabled", colors["muted"])])
        style.configure("Primary.TButton", background=colors["accent"], foreground="white",
                        padding=(16, 11), font=("Segoe UI", 12, "bold"))
        style.map("Primary.TButton", background=[("active", colors["primary"])],
                  foreground=[("active", "white")])
        style.configure("TEntry", padding=9, fieldbackground=colors["card"],
                        foreground=colors["text"])
        style.configure("TCombobox", padding=8, fieldbackground=colors["card"],
                        foreground=colors["text"])
        style.configure("Treeview", rowheight=38, font=("Segoe UI", 11),
                        background=colors["card"], fieldbackground=colors["card"],
                        foreground=colors["text"])
        style.map("Treeview", background=[("selected", colors["accent"])],
                  foreground=[("selected", "white")])
        style.configure("Treeview.Heading", font=("Segoe UI", 11, "bold"),
                        background=colors["bg"], foreground=colors["text"], padding=(10, 11))
        style.map("Treeview.Heading", background=[("active", colors["border"])])
        style.configure("TNotebook", background=colors["bg"], borderwidth=0)
        style.configure("TNotebook.Tab", padding=(18, 11), font=("Segoe UI", 11, "bold"))
        style.map("TNotebook.Tab", background=[("selected", colors["card"])])

    def login(self):
        for child in self.winfo_children():
            child.destroy()
        colors = self.colors()
        self.configure(bg=colors["bg"])
        self.configure_styles(colors)
        frame = tk.Frame(self, bg=colors["card"], highlightbackground=colors["border"],
                         highlightthickness=1, padx=38, pady=32)
        frame.place(relx=.5, rely=.5, anchor="center")
        self.logo_image = None
        logo_path = self.db.setting("logo_path")
        if logo_path and os.path.isfile(logo_path):
            self.logo_image = self.load_image(logo_path, (76, 76))
        brand = tk.Frame(frame, bg=colors["card"])
        brand.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 15))
        if self.logo_image:
            tk.Label(brand, image=self.logo_image, bg=colors["card"]).pack(side="left", padx=(0, 12))
        tk.Label(brand, text="Welcome back", font=("Segoe UI", 25, "bold"),
                 bg=colors["card"], fg=colors["text"]).pack(side="left")
        tk.Frame(frame, bg=colors["accent"], height=4).grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(0, 18)
        )
        tk.Label(frame, text=self.db.setting("hotel_name"),
                 font=("Segoe UI", 12), bg=colors["card"], fg=colors["muted"]).grid(
                     row=2, column=0, columnspan=2, sticky="w", pady=(3, 20)
                 )
        tk.Label(frame, text="USERNAME", font=("Segoe UI", 10, "bold"),
                 bg=colors["card"], fg=colors["muted"]).grid(row=3, column=0, columnspan=2, sticky="w")
        username = ttk.Entry(frame, width=34)
        username.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(5, 14))
        tk.Label(frame, text="PASSWORD", font=("Segoe UI", 10, "bold"),
                 bg=colors["card"], fg=colors["muted"]).grid(row=5, column=0, columnspan=2, sticky="w")
        password = ttk.Entry(frame, width=34, show="*")
        password.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(5, 4))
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

        ttk.Button(frame, text="Sign in", style="Primary.TButton",
                   command=authenticate).grid(row=7, column=0, columnspan=2, sticky="ew", pady=(18, 0))
        password.bind("<Return>", authenticate)

    def build_shell(self):
        for child in self.winfo_children():
            child.destroy()
        colors = self.colors()
        self.configure(bg=colors["bg"])
        self.configure_styles(colors)
        self.columnconfigure(0, weight=0)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)
        nav = tk.Frame(self, bg=colors["primary"], width=270)
        nav.grid(row=0, column=0, sticky="nsew")
        nav.grid_propagate(False)
        brand = tk.Frame(nav, bg=colors["primary"])
        brand.pack(fill="x", padx=18, pady=(22, 2))
        logo_path = self.db.setting("logo_path")
        self.logo_image = self.load_image(logo_path, (50, 50)) if logo_path and os.path.isfile(logo_path) else None
        if self.logo_image:
            tk.Label(brand, image=self.logo_image, bg=colors["primary"]).pack(side="left", padx=(0, 10))
        tk.Label(brand, text=self.db.setting("hotel_name"), fg="white", bg=colors["primary"],
                 font=("Segoe UI", 16, "bold"), wraplength=165 if self.logo_image else 230,
                 justify="left").pack(side="left", fill="x", expand=True)
        tk.Label(nav, text="HOTEL OPERATIONS", fg="#b9c9d8", bg=colors["primary"],
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=21, pady=(0, 22))
        groups = [
            ("OVERVIEW", [("Front Desk", self.front_desk), ("Dashboard", self.dashboard)]),
            ("GUEST MANAGEMENT", [("Guests", self.guests), ("Bookings", self.bookings)]),
            ("FRONT DESK", [("Check-in", self.checkin), ("Check-out", self.checkout)]),
            ("ROOM MANAGEMENT", [
                ("Rooms", self.rooms), ("Housekeeping", self.housekeeping),
                ("Maintenance", self.maintenance),
            ]),
            ("FINANCIAL MANAGEMENT", [
                ("Payments", self.payments), ("Accounting", self.accounting),
                ("Reports", self.reports),
            ]),
            ("ADMINISTRATION", [
                ("Users", self.users), ("Website Admin", self.website_admin),
                ("Settings", self.settings), ("Database Backup", self.backup_view),
            ]),
        ]
        role = self.user["role"]
        allowed = {
            "Housekeeping Staff": {"Dashboard", "Rooms", "Housekeeping", "Maintenance", "Database Backup"},
            "Receptionist": {"Front Desk", "Dashboard", "Rooms", "Guests", "Bookings", "Check-in", "Check-out", "Payments", "Reports", "Housekeeping", "Maintenance"},
            "Cashier": {"Front Desk", "Dashboard", "Guests", "Payments", "Reports", "Database Backup"},
            "Accountant": {"Dashboard", "Accounting", "Reports", "Database Backup"},
        }
        self.allowed_pages = allowed.get(role)
        self.nav_buttons = {}
        self.nav_groups = {}
        self.nav_page_groups = {}
        for group_name, items in groups:
            visible_items = [
                (text, command) for text, command in items
                if self.allowed_pages is None or text in self.allowed_pages
            ]
            if not visible_items:
                continue
            expanded = group_name in ("OVERVIEW", "FINANCIAL MANAGEMENT")
            group_button = tk.Button(
                nav, text=f"{'v' if expanded else '>'}  {group_name}",
                anchor="w", padx=16, pady=9, bd=0, fg="#c8d3c9",
                bg=colors["primary"], activebackground=colors["primary"],
                activeforeground="white", font=("Segoe UI", 10, "bold"),
                cursor="hand2", command=lambda name=group_name: self.toggle_nav_group(name),
            )
            group_button.pack(fill="x", padx=8, pady=(6, 1))
            links = tk.Frame(nav, bg=colors["primary"])
            self.nav_groups[group_name] = {
                "button": group_button, "frame": links, "expanded": expanded,
            }
            if expanded:
                links.pack(fill="x")
            for text, command in visible_items:
                button = tk.Button(
                    links, text=text, anchor="w", padx=22, pady=9, bd=0,
                    fg="white", bg=colors["primary"],
                    activebackground=colors["accent"], activeforeground="white",
                    font=("Segoe UI", 12, "bold"), cursor="hand2",
                    command=lambda label=text, action=command: self.show_page(label, action),
                )
                button.pack(fill="x", padx=10, pady=1)
                self.nav_buttons[text] = button
                self.nav_page_groups[text] = group_name

        account = tk.Frame(nav, bg=colors["primary"])
        account.pack(side="bottom", fill="x", padx=18, pady=16)
        tk.Frame(account, bg=colors["border"], height=1).pack(fill="x", pady=(0, 12))
        tk.Label(account, text=self.user["full_name"], fg="white", bg=colors["primary"],
                 font=("Segoe UI", 12, "bold"), anchor="w").pack(fill="x")
        tk.Label(account, text=role, fg="#b9c9d8", bg=colors["primary"],
                 font=("Segoe UI", 11), anchor="w").pack(fill="x", pady=(3, 10))
        tk.Button(account, text="Sign out", anchor="w", padx=0, pady=6, bd=0,
                  fg="#ffd2d2", bg=colors["primary"], activebackground=colors["primary"],
                  activeforeground="white", font=("Segoe UI", 11, "bold"), cursor="hand2",
                  command=self.logout).pack(fill="x")

        main = tk.Frame(self, bg=colors["bg"])
        main.grid(row=0, column=1, sticky="nsew")
        main.rowconfigure(1, weight=1)
        main.columnconfigure(0, weight=1)
        topbar = tk.Frame(main, bg=colors["card"], height=64)
        topbar.grid(row=0, column=0, sticky="ew")
        topbar.grid_propagate(False)
        tk.Button(
            topbar, text="Menu", command=lambda: nav.grid() if not nav.winfo_ismapped() else nav.grid_remove(),
            bd=0, padx=14, pady=8, bg=colors["card"], fg=colors["text"],
            activebackground=colors["border"], cursor="hand2",
            font=("Segoe UI", 11, "bold"),
        ).pack(side="left", padx=(14, 4))
        tk.Label(topbar, text="Front desk & operations", bg=colors["card"],
                 fg=colors["text"], font=("Segoe UI", 12, "bold")).pack(
                     side="left", padx=8
                 )
        ttk.Button(
            topbar, text="Check for Updates",
            command=lambda: self.check_for_updates(manual=True),
        ).pack(side="left", padx=(14, 4))
        tk.Label(topbar, text=datetime.now().strftime("%a, %d %b %Y"),
                 bg=colors["card"], fg=colors["muted"],
                 font=("Segoe UI", 11)).pack(side="right", padx=26)
        self.update_status_var = tk.StringVar(value="")
        tk.Label(
            topbar, textvariable=self.update_status_var, bg=colors["card"],
            fg=colors["muted"], font=("Segoe UI", 10), anchor="e",
        ).pack(side="right", padx=(0, 10))
        content = tk.Frame(main, bg=colors["bg"])
        content.grid(row=1, column=0, sticky="nsew")
        content.rowconfigure(0, weight=1)
        content.columnconfigure(0, weight=1)
        self.content = content
        self.page_actions = {}
        # A front-desk shift starts on the rack, not on a summary of it.
        if self.allowed_pages is None or "Front Desk" in self.allowed_pages:
            self.show_page("Front Desk", self.front_desk)
        else:
            self.show_page("Dashboard", self.dashboard)
        self.after(1200, self.check_for_updates)

    def check_for_updates(self, manual=False):
        if self.update_check_in_progress:
            if manual:
                self.update_status_var.set("Update check already running.")
            return
        if not manual:
            previous = self.db.setting("last_update_check")
            if previous:
                try:
                    checked_at = datetime.fromisoformat(previous)
                except ValueError:
                    checked_at = None
                if checked_at and datetime.now() - checked_at < timedelta(hours=24):
                    return

        self.update_check_in_progress = True
        self.update_status_var.set("Checking for updates...")
        Thread(
            target=self._fetch_updates,
            args=(manual,),
            daemon=True,
        ).start()
        self.after(150, self._poll_update_results)

    def _fetch_updates(self, manual):
        try:
            release = fetch_newer_release(APP_VERSION)
        except (HTTPException, OSError, ValueError) as exc:
            self.update_result_queue.put((manual, None, str(exc)))
        else:
            self.update_result_queue.put((manual, release, None))

    def _poll_update_results(self):
        try:
            manual, release, error = self.update_result_queue.get_nowait()
        except Empty:
            self.after(150, self._poll_update_results)
            return

        self.update_check_in_progress = False
        if error is not None:
            self.update_status_var.set("Update check failed. Click to retry.")
            if manual:
                messagebox.showerror("Update check failed", error)
            return

        check_time_error = None
        try:
            self.db.conn.execute(
                """INSERT INTO settings(key,value) VALUES ('last_update_check',?)
                   ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
                (datetime.now().isoformat(timespec="seconds"),),
            )
            self.db.conn.commit()
        except sqlite3.Error as exc:
            self.db.conn.rollback()
            check_time_error = str(exc)
        check_time_note = (
            ""
            if check_time_error is None
            else f" Update-check time could not be saved: {check_time_error}"
        )

        if not release:
            self.update_status_var.set(
                f"You're up to date.{check_time_note}"
            )
            if manual:
                messagebox.showinfo(
                    "No updates",
                    f"You are using the latest available version.{check_time_note}",
                )
            return

        tag = release["tag_name"]
        name = release.get("name") or tag
        open_release = messagebox.askyesno(
            "Update available",
            f"{name} ({tag}) is available.\n\n"
            "Open the official GitHub release page to review and download it? "
            "The app will not install the update automatically.",
        )
        if not open_release:
            self.update_status_var.set(f"Update available: {tag}.{check_time_note}")
            return
        try:
            opened = webbrowser.open(release_page_url(tag), new=2)
        except (OSError, webbrowser.Error) as exc:
            self.update_status_var.set(
                f"Could not open the release page.{check_time_note}"
            )
            messagebox.showerror("Could not open release page", str(exc))
            return
        if not opened:
            self.update_status_var.set(
                f"Could not open the release page.{check_time_note}"
            )
            messagebox.showerror(
                "Could not open release page",
                "Open https://github.com/derycode50/hotel-pos/releases to download the update.",
            )
            return
        self.update_status_var.set(f"Opened release page for {tag}.{check_time_note}")

    def toggle_nav_group(self, group_name):
        group = self.nav_groups[group_name]
        should_expand = not group["expanded"]
        if should_expand:
            for name, other_group in self.nav_groups.items():
                if name != group_name and other_group["expanded"]:
                    other_group["expanded"] = False
                    other_group["frame"].pack_forget()
                    other_group["button"].configure(text=f">  {name}")
        group["expanded"] = should_expand
        if group["expanded"]:
            group["frame"].pack(fill="x")
        else:
            group["frame"].pack_forget()
        marker = "v" if group["expanded"] else ">"
        group["button"].configure(text=f"{marker}  {group_name}")

    def show_page(self, label, command):
        colors = self.colors()
        for name, button in self.nav_buttons.items():
            button.configure(bg=colors["accent"] if name == label else colors["primary"])
        group_name = self.nav_page_groups.get(label)
        if group_name and not self.nav_groups[group_name]["expanded"]:
            self.toggle_nav_group(group_name)
        command()

    def open_dashboard_action(self, action, page):
        page()
        callback = self.page_actions.get(action)
        if callback:
            callback()

    def create_treeview(self, parent, columns, height=None, padx=0, pady=0):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True, padx=padx, pady=pady)
        options = {"columns": columns, "show": "headings"}
        if height is not None:
            options["height"] = height
        tree = ttk.Treeview(frame, **options)
        vsb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        hsb = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        colors = self.colors()
        tree.tag_configure("odd", background=colors["card"])
        tree.tag_configure("even", background=colors["bg"])
        return tree

    @staticmethod
    def insert_table_rows(tree, rows):
        for index, row in enumerate(rows):
            tag = "even" if index % 2 else "odd"
            tree.insert("", "end", values=tuple(row), tags=(tag,))

    def clear(self):
        for child in self.content.winfo_children():
            child.destroy()

    def page_title(self, text):
        colors = self.colors()
        heading = tk.Frame(self.content, bg=colors["bg"])
        heading.pack(fill="x", padx=28, pady=(24, 14))
        tk.Label(heading, text=text, font=("Segoe UI", 25, "bold"),
                 bg=colors["bg"], fg=colors["text"]).pack(anchor="w")

    def logout(self):
        self.db.log(self.user["id"], "LOGOUT", "Successful logout")
        self.user = None
        self.login()

    def table(self, columns, rows, height=14):
        tree = self.create_treeview(self.content, columns, height=height, padx=25, pady=10)
        for col in columns:
            tree.heading(col, text=col.replace("_", " ").title())
            tree.column(col, width=max(100, 150 if len(col) > 12 else 100), anchor="w")
        self.insert_table_rows(tree, rows)
        return tree

    # ── front desk: the room rack ────────────────────────────────────────────
    def room_rack_rows(self):
        """Every room once, with whoever is in it right now."""
        return self.db.conn.execute(
            """
            SELECT r.id, r.room_number, r.status, r.cleaning_status,
                   rt.name AS room_type,
                   b.id AS booking_id, b.booking_ref, b.rate, b.departure_date,
                   g.full_name,
                   COALESCE((SELECT SUM(p.amount) FROM payments p
                              WHERE p.booking_id = b.id AND p.status = 'Completed'), 0) AS paid
              FROM rooms r
              JOIN room_types rt ON rt.id = r.room_type_id
              LEFT JOIN bookings b ON b.id = (
                    SELECT id FROM bookings WHERE room_id = r.id AND status = 'Checked In'
                     ORDER BY id DESC LIMIT 1)
              LEFT JOIN guests g ON g.id = b.guest_id
             ORDER BY CAST(r.room_number AS INTEGER), r.room_number
            """
        ).fetchall()

    @staticmethod
    def room_tile_style(row, colors):
        """One glance has to be enough: colour is the status."""
        if (row["status"] or "") == "Under Maintenance":
            return "#fdecec", "#c53030", "MAINTENANCE"
        if row["booking_id"]:
            return "#e8f1fb", "#2f6fb5", "IN HOUSE"
        if (row["cleaning_status"] or "") == "Dirty" or row["status"] == "Dirty":
            return "#fff6e5", "#b7791f", "DIRTY"
        if (row["status"] or "") == "Reserved":
            return "#f3eefc", "#6b46c1", "RESERVED"
        return "#ffffff", "#2f855a", "READY"

    def front_desk(self):
        """The screen the desk actually lives on: rooms, not menus."""
        self.clear()
        colors = self.colors()
        today = datetime.now().date().isoformat()
        stats = self.db.dashboard_stats(today)
        currency = self.db.setting("currency") or "UGX"

        head = tk.Frame(self.content, bg=colors["bg"])
        head.pack(fill="x", padx=24, pady=(16, 6))
        left = tk.Frame(head, bg=colors["bg"])
        left.pack(side="left")
        tk.Label(left, text="Front Desk", font=("Segoe UI", 24, "bold"),
                 bg=colors["bg"], fg=colors["text"]).pack(anchor="w")
        tk.Label(
            left,
            text=(f"{stats['occupied']} of {stats['total_rooms']} rooms occupied"
                  f"   ·   {stats['arrivals']} arriving   ·   {stats['departures']} leaving"
                  f"   ·   {currency} {stats['revenue_today']:,.0f} taken today"),
            font=("Segoe UI", 11), bg=colors["bg"], fg=colors["muted"],
        ).pack(anchor="w", pady=(2, 0))

        right = tk.Frame(head, bg=colors["bg"])
        right.pack(side="right")
        tk.Label(right, text=datetime.now().strftime("%a %d %b, %H:%M"),
                 font=("Segoe UI", 12, "bold"), bg=colors["bg"], fg=colors["text"]).pack(anchor="e")
        pending = self.db.pending_writes() if hasattr(self.db, "pending_writes") else 0
        tk.Label(right, text=(f"{pending} waiting to sync" if pending else "in sync"),
                 font=("Segoe UI", 10), bg=colors["bg"],
                 fg="#b7791f" if pending else colors["muted"]).pack(anchor="e")

        body = tk.Frame(self.content, bg=colors["bg"])
        body.pack(fill="both", expand=True, padx=20, pady=(4, 4))
        body.columnconfigure(0, weight=5)
        body.columnconfigure(1, weight=2, minsize=300)
        body.rowconfigure(0, weight=1)

        # ── the rack ──
        rack_card = tk.Frame(body, bg=colors["card"], highlightbackground=colors["border"],
                             highlightthickness=1)
        rack_card.grid(row=0, column=0, sticky="nsew")
        rack_card.rowconfigure(1, weight=1)
        rack_card.columnconfigure(0, weight=1)
        strip = tk.Frame(rack_card, bg=colors["card"])
        strip.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 6))
        tk.Label(strip, text="ROOM RACK", font=("Segoe UI", 10, "bold"),
                 bg=colors["card"], fg=colors["muted"]).pack(side="left")
        for label, colour in (("Ready", "#2f855a"), ("In house", "#2f6fb5"),
                              ("Dirty", "#b7791f"), ("Maintenance", "#c53030")):
            chip = tk.Label(strip, text=f"  {label}  ", bg=colour, fg="white",
                            font=("Segoe UI", 8, "bold"))
            chip.pack(side="right", padx=3)

        canvas = tk.Canvas(rack_card, bg=colors["card"], highlightthickness=0)
        scroll = ttk.Scrollbar(rack_card, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        canvas.grid(row=1, column=0, sticky="nsew", padx=(6, 0), pady=(0, 8))
        scroll.grid(row=1, column=1, sticky="ns", pady=(0, 8))
        tiles = tk.Frame(canvas, bg=colors["card"])
        window = canvas.create_window((0, 0), window=tiles, anchor="nw")
        tiles.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window, width=e.width))
        canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(int(-e.delta / 120), "units"))

        rows = self.room_rack_rows()
        per_row = 5
        for index, row in enumerate(rows):
            background, edge, chip_text = self.room_tile_style(row, colors)
            tile = tk.Frame(tiles, bg=background, highlightbackground=edge,
                            highlightthickness=1, cursor="hand2")
            tile.grid(row=index // per_row, column=index % per_row, padx=6, pady=6, sticky="nsew")
            tiles.columnconfigure(index % per_row, weight=1, uniform="rack")
            tk.Frame(tile, bg=edge, height=3).pack(fill="x")
            inner = tk.Frame(tile, bg=background)
            inner.pack(fill="both", expand=True, padx=10, pady=8)
            top = tk.Frame(inner, bg=background)
            top.pack(fill="x")
            tk.Label(top, text=row["room_number"], font=("Segoe UI", 19, "bold"),
                     bg=background, fg=colors["text"]).pack(side="left")
            tk.Label(top, text=chip_text, font=("Segoe UI", 7, "bold"), bg=edge,
                     fg="white").pack(side="right")
            tk.Label(inner, text=row["room_type"], font=("Segoe UI", 9),
                     bg=background, fg=colors["muted"], anchor="w").pack(fill="x")
            guest = row["full_name"] or ("Not assigned" if not row["booking_id"] else "")
            tk.Label(inner, text=guest, font=("Segoe UI", 10, "bold" if row["full_name"] else "normal"),
                     bg=background, fg=colors["text"], anchor="w",
                     wraplength=150).pack(fill="x", pady=(6, 0))
            if row["booking_id"]:
                owed = float(row["rate"] or 0) - float(row["paid"] or 0)
                if owed > 0.5:
                    tk.Label(inner, text=f"owes {currency} {owed:,.0f}", font=("Segoe UI", 9, "bold"),
                             bg=background, fg="#c53030", anchor="w").pack(fill="x")
                else:
                    tk.Label(inner, text="settled", font=("Segoe UI", 9), bg=background,
                             fg="#2f855a", anchor="w").pack(fill="x")
            for widget in (tile, inner, top):
                widget.bind("<Button-1>", lambda e, r=row: self.room_actions(r))

        # ── today's movements ──
        side = tk.Frame(body, bg=colors["bg"])
        side.grid(row=0, column=1, sticky="nsew", padx=(12, 0))
        side.rowconfigure(0, weight=1)
        side.rowconfigure(1, weight=1)
        side.columnconfigure(0, weight=1)
        self.desk_list(
            side, 0, "ARRIVING TODAY",
            self.db.conn.execute(
                """SELECT g.full_name, r.room_number, b.booking_ref
                     FROM bookings b JOIN guests g ON g.id = b.guest_id
                     LEFT JOIN rooms r ON r.id = b.room_id
                    WHERE b.arrival_date = ? AND b.status IN ('Confirmed','Reserved')
                    ORDER BY b.id""", (today,)).fetchall(),
            ("guest", "room"), self.checkin, "No arrivals left today",
        )
        self.desk_list(
            side, 1, "LEAVING TODAY",
            self.db.conn.execute(
                """SELECT g.full_name, r.room_number, b.booking_ref
                     FROM bookings b JOIN guests g ON g.id = b.guest_id
                     LEFT JOIN rooms r ON r.id = b.room_id
                    WHERE b.departure_date = ? AND b.status = 'Checked In'
                    ORDER BY b.id""", (today,)).fetchall(),
            ("guest", "room"), self.checkout, "Nobody due out",
        )

        bar = tk.Frame(self.content, bg=colors["bg"])
        bar.pack(fill="x", padx=24, pady=(0, 10))
        for label, page in (("New booking", self.bookings), ("Register guest", self.guests),
                            ("Take payment", self.payments), ("Housekeeping", self.housekeeping)):
            ttk.Button(bar, text=label, command=page).pack(side="left", padx=(0, 6))

    def desk_list(self, parent, row, title, rows, fields, page, empty):
        """A short list with a count, because the desk needs numbers, not prose."""
        colors = self.colors()
        card = tk.Frame(parent, bg=colors["card"], highlightbackground=colors["border"],
                        highlightthickness=1)
        card.grid(row=row, column=0, sticky="nsew", pady=(0, 10))
        head = tk.Frame(card, bg=colors["card"])
        head.pack(fill="x", padx=12, pady=(10, 4))
        tk.Label(head, text=title, font=("Segoe UI", 10, "bold"), bg=colors["card"],
                 fg=colors["muted"]).pack(side="left")
        tk.Label(head, text=str(len(rows)), font=("Segoe UI", 11, "bold"), bg=colors["card"],
                 fg=colors["text"]).pack(side="right")
        if not rows:
            tk.Label(card, text=empty, font=("Segoe UI", 10), bg=colors["card"],
                     fg=colors["muted"]).pack(anchor="w", padx=12, pady=(0, 12))
            return
        for item in rows[:6]:
            line = tk.Frame(card, bg=colors["card"], cursor="hand2")
            line.pack(fill="x", padx=12, pady=2)
            name = item[fields[0]] if fields[0] in item.keys() else ""
            room = item[fields[1]] if fields[1] in item.keys() else ""
            tk.Label(line, text=name, font=("Segoe UI", 11), bg=colors["card"],
                     fg=colors["text"], anchor="w").pack(side="left")
            tk.Label(line, text=room or "", font=("Segoe UI", 10, "bold"), bg=colors["card"],
                     fg=colors["accent"]).pack(side="right")
            line.bind("<Button-1>", lambda e, target=page: target())
        if len(rows) > 6:
            tk.Label(card, text=f"+{len(rows) - 6} more", font=("Segoe UI", 9),
                     bg=colors["card"], fg=colors["muted"]).pack(anchor="w", padx=12, pady=(2, 10))
        else:
            tk.Frame(card, bg=colors["card"], height=6).pack()

    def room_actions(self, row):
        """One click on a room offers only what that room needs."""
        colors = self.colors()
        window = tk.Toplevel(self)
        window.title(f"Room {row['room_number']}")
        window.configure(bg=colors["bg"])
        window.geometry("360x300")
        window.transient(self)
        tk.Label(window, text=f"Room {row['room_number']}", font=("Segoe UI", 18, "bold"),
                 bg=colors["bg"], fg=colors["text"]).pack(anchor="w", padx=18, pady=(16, 0))
        tk.Label(window, text=f"{row['room_type']}   ·   {row['status']}",
                 font=("Segoe UI", 10), bg=colors["bg"], fg=colors["muted"]).pack(anchor="w", padx=18)
        if row["booking_id"]:
            tk.Label(window, text=f"{row['full_name']}   ({row['booking_ref']})",
                     font=("Segoe UI", 11, "bold"), bg=colors["bg"],
                     fg=colors["text"]).pack(anchor="w", padx=18, pady=(10, 0))

        actions = []
        if row["booking_id"]:
            actions += [("Check this guest out", self.checkout), ("Take a payment", self.payments)]
        else:
            actions += [("Check a guest in", self.checkin), ("Book this room", self.bookings)]
        actions += [("Room and cleaning", self.housekeeping), ("Maintenance", self.maintenance)]
        for label, page in actions:
            def go(target=page):
                window.destroy()
                self.show_page(getattr(target, "__name__", "Dashboard").replace("_", " ").title(), target)
            ttk.Button(window, text=label, command=go).pack(fill="x", padx=18, pady=4)
        ttk.Button(window, text="Close", command=window.destroy).pack(fill="x", padx=18, pady=(10, 4))

    def dashboard(self):
        self.clear()
        colors = self.colors()
        conn = self.db.conn
        today = datetime.now().date().isoformat()
        stats = self.db.dashboard_stats(today)
        maintenance = conn.execute(
            "SELECT COUNT(*) FROM maintenance_requests WHERE status='Open'"
        ).fetchone()[0]
        dirty_rooms = conn.execute(
            "SELECT COUNT(*) FROM rooms WHERE cleaning_status='Dirty' OR status='Dirty'"
        ).fetchone()[0]

        header = tk.Frame(self.content, bg=colors["bg"])
        header.pack(fill="x", padx=28, pady=(20, 10))
        tk.Label(header, text="Dashboard", font=("Segoe UI", 25, "bold"),
                 bg=colors["bg"], fg=colors["text"]).pack(side="left")
        tk.Label(header, text=datetime.now().strftime("%A, %d %B %Y"),
                 font=("Segoe UI", 12), bg=colors["bg"], fg=colors["muted"]).pack(
                     side="right", pady=10
                 )

        missing_profile = [
            label for key, label in (
                ("business_legal_name", "legal business name"),
                ("hotel_phone", "telephone"),
                ("hotel_email", "email"),
            ) if not self.db.setting(key).strip()
        ]
        if missing_profile and self.user["role"] == "Administrator":
            setup = tk.Frame(self.content, bg="#fff5df", highlightbackground="#f0d59a", highlightthickness=1)
            setup.pack(fill="x", padx=25, pady=(10, 2))
            tk.Label(setup, text="Complete your business profile",
                     bg="#fff5df", fg="#6f5011", font=("Segoe UI", 12, "bold")).pack(side="left", padx=14, pady=12)
            tk.Label(setup, text="Add " + ", ".join(missing_profile),
                     bg="#fff5df", fg="#6f5011", font=("Segoe UI", 11)).pack(side="left")
            ttk.Button(setup, text="Set up profile", command=self.settings).pack(side="right", padx=10, pady=5)

        quick_actions = tk.Frame(self.content, bg=colors["bg"])
        quick_actions.pack(fill="x", padx=23, pady=(8, 2))
        tk.Label(quick_actions, text="QUICK ACTIONS", font=("Segoe UI", 10, "bold"),
                 bg=colors["bg"], fg=colors["muted"]).pack(side="left", padx=(2, 8))
        actions = [
            ("New Booking", "Bookings", "new_booking", self.bookings),
            ("Register Guest", "Guests", "register_guest", self.guests),
            ("Check-in", "Check-in", None, self.checkin),
            ("Check-out", "Check-out", None, self.checkout),
            ("Record Payment", "Payments", "record_payment", self.payments),
            ("Add Room", "Rooms", "add_room", self.rooms),
        ]
        for label, required_page, action, page in actions:
            if self.allowed_pages is not None and required_page not in self.allowed_pages:
                continue
            ttk.Button(
                quick_actions, text=label,
                command=lambda name=action, page_command=page:
                    self.open_dashboard_action(name, page_command) if name else page_command(),
            ).pack(side="left", padx=3)

        cards = tk.Frame(self.content, bg=colors["bg"])
        cards.pack(fill="x", padx=20, pady=(5, 2))
        currency = self.db.setting("currency") or "UGX"
        values = [
            ("R", "Total rooms", stats["total_rooms"], "In inventory"),
            ("O", "Occupied rooms", stats["occupied"], "Currently occupied"),
            ("A", "Available rooms", stats["available"], "Ready to assign"),
            ("B", "Reserved rooms", stats["reserved"], "Upcoming stays"),
            ("%", "Occupancy", f"{stats['occupancy']}%", "Occupied / total"),
            ("+", "Today's arrivals", stats["arrivals"], "Expected check-ins"),
            ("-", "Today's departures", stats["departures"], "Expected check-outs"),
            ("$", "Revenue today", f"{currency} {stats['revenue_today']:,.0f}", "Completed payments"),
            ("$", "Revenue this month", f"{currency} {stats['revenue_month']:,.0f}", "Month to date"),
            ("!", "Outstanding", f"{currency} {stats['outstanding']:,.0f}", "Estimated unpaid balances"),
        ]
        for index, (icon, label, value, note) in enumerate(values):
            column = index % 5
            card = tk.Frame(
                cards, bg=colors["card"],
                highlightbackground=colors["border"], highlightthickness=1,
            )
            card.grid(row=index // 5, column=column, padx=5, pady=5, sticky="nsew")
            cards.columnconfigure(column, weight=1, uniform="dashboard_cards")
            tk.Frame(card, bg=colors["accent"], height=3).pack(fill="x")
            top = tk.Frame(card, bg=colors["card"])
            top.pack(fill="x", padx=10, pady=(7, 0))
            tk.Label(top, text=icon, font=("Segoe UI", 10, "bold"),
                     bg=colors["primary"], fg="white", width=2, pady=3).pack(side="left")
            tk.Label(top, text=label, font=("Segoe UI", 10, "bold"),
                     bg=colors["card"], fg=colors["muted"]).pack(side="left", padx=7)
            tk.Label(card, text=str(value), font=("Segoe UI", 17, "bold"),
                     bg=colors["card"], fg=colors["text"]).pack(anchor="w", padx=12, pady=(3, 0))
            tk.Label(card, text=note, font=("Segoe UI", 10),
                     bg=colors["card"], fg=colors["muted"]).pack(anchor="w", padx=12, pady=(0, 9))

        middle = tk.Frame(self.content, bg=colors["bg"])
        middle.pack(fill="x", padx=25, pady=(7, 4))
        trend_panel = tk.Frame(middle, bg=colors["card"], highlightbackground=colors["border"], highlightthickness=1)
        trend_panel.pack(side="left", fill="both", expand=True, padx=(0, 8))
        chart_header = tk.Frame(trend_panel, bg=colors["card"])
        chart_header.pack(fill="x", padx=14, pady=(9, 2))
        tk.Label(chart_header, text="Performance trends", font=("Segoe UI", 14, "bold"),
                 bg=colors["card"], fg=colors["text"]).pack(side="left")
        chart_mode = tk.StringVar(value="Revenue - 7 days")
        chart_picker = ttk.Combobox(
            chart_header, textvariable=chart_mode, state="readonly", width=24,
            values=(
                "Revenue - 7 days", "Revenue - 30 days", "Monthly revenue",
                "Occupancy - 7 days", "Bookings - 7 days",
            ),
        )
        chart_picker.pack(side="right")
        chart = tk.Canvas(trend_panel, height=165, bg=colors["card"], highlightthickness=0)
        chart.pack(fill="x", padx=10, pady=(0, 7))
        chart_state = {"labels": [], "values": [], "mode": chart_mode.get()}

        def chart_data(mode):
            current_day = datetime.now().date()
            if mode == "Monthly revenue":
                month_indexes = [
                    current_day.year * 12 + current_day.month - 1 - offset
                    for offset in range(5, -1, -1)
                ]
                months = []
                for month_index in month_indexes:
                    year, month_zero_based = divmod(month_index, 12)
                    months.append(datetime(year, month_zero_based + 1, 1).date())
                first_month = months[0].strftime("%Y-%m")
                last_month = months[-1].strftime("%Y-%m")
                rows = conn.execute(
                    """SELECT substr(created_at,1,7) AS period,COALESCE(SUM(amount),0) AS total
                       FROM payments WHERE status='Completed' AND substr(created_at,1,7)>=?
                         AND substr(created_at,1,7)<=? GROUP BY substr(created_at,1,7)""",
                    (first_month, last_month),
                ).fetchall()
                totals = {row["period"]: float(row["total"]) for row in rows}
                return [month.strftime("%b") for month in months], [
                    totals.get(month.strftime("%Y-%m"), 0) for month in months
                ]

            days = [
                current_day - timedelta(days=offset)
                for offset in range(6, -1, -1)
            ]
            start_day = days[0].isoformat()
            end_day = days[-1].isoformat()
            if mode == "Occupancy - 7 days":
                occupancy_values = []
                for day in days:
                    count = conn.execute(
                        """SELECT COUNT(DISTINCT c.room_id)
                           FROM checkins c LEFT JOIN checkouts co ON co.booking_id=c.booking_id
                           WHERE date(c.checked_in_at)<=?
                             AND (co.checked_out_at IS NULL OR date(co.checked_out_at)>?)""",
                        (day.isoformat(), day.isoformat()),
                    ).fetchone()[0]
                    occupancy_values.append(count)
                return [day.strftime("%a") for day in days], occupancy_values

            if mode == "Bookings - 7 days":
                rows = conn.execute(
                    """SELECT substr(created_at,1,10) AS period,COUNT(*) AS total
                       FROM bookings WHERE substr(created_at,1,10)>=?
                         AND substr(created_at,1,10)<=? GROUP BY substr(created_at,1,10)""",
                    (start_day, end_day),
                ).fetchall()
            elif mode == "Revenue - 30 days":
                days = [
                    current_day - timedelta(days=offset)
                    for offset in range(29, -1, -1)
                ]
                start_day = days[0].isoformat()
                rows = conn.execute(
                    """SELECT substr(created_at,1,10) AS period,COALESCE(SUM(amount),0) AS total
                       FROM payments WHERE status='Completed' AND substr(created_at,1,10)>=?
                         AND substr(created_at,1,10)<=? GROUP BY substr(created_at,1,10)""",
                    (start_day, end_day),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT substr(created_at,1,10) AS period,COALESCE(SUM(amount),0) AS total
                       FROM payments WHERE status='Completed' AND substr(created_at,1,10)>=?
                         AND substr(created_at,1,10)<=? GROUP BY substr(created_at,1,10)""",
                    (start_day, end_day),
                ).fetchall()
            totals = {row["period"]: float(row["total"]) for row in rows}
            label_format = "%d" if mode == "Revenue - 30 days" else "%a"
            return [day.strftime(label_format) for day in days], [
                totals.get(day.isoformat(), 0) for day in days
            ]

        def draw_chart(_event=None):
            chart.delete("all")
            labels = chart_state["labels"]
            values = chart_state["values"]
            if not labels or not any(values):
                chart.create_text(
                    max(chart.winfo_width(), 360) / 2, 80,
                    text="No activity recorded for this period",
                    fill=colors["muted"], font=("Segoe UI", 11),
                )
                return
            width = max(chart.winfo_width(), 360)
            left, right, top, bottom = 24, width - 18, 18, 128
            step = (right - left) / len(values)
            maximum = max(values) or 1
            chart.create_line(left, bottom, right, bottom, fill=colors["border"])
            for index, (label, value) in enumerate(zip(labels, values)):
                bar_width = max(3, step * 0.56)
                x = left + index * step + (step - bar_width) / 2
                bar_height = max(0, (bottom - top) * value / maximum)
                if value:
                    chart.create_rectangle(
                        x, bottom - bar_height, x + bar_width, bottom,
                        fill=colors["accent"], outline="",
                    )
                if len(labels) <= 10 or index % 5 == 0 or index == len(labels) - 1:
                    chart.create_text(
                        x + bar_width / 2, 146, text=label,
                        fill=colors["muted"], font=("Segoe UI", 10),
                    )

        def update_chart(_event=None):
            chart_state["mode"] = chart_mode.get()
            chart_state["labels"], chart_state["values"] = chart_data(chart_mode.get())
            draw_chart()

        chart.bind("<Configure>", draw_chart)
        chart_picker.bind("<<ComboboxSelected>>", update_chart)
        chart.after_idle(update_chart)

        activity_panel = tk.Frame(middle, bg=colors["card"], width=340,
                                  highlightbackground=colors["border"], highlightthickness=1)
        activity_panel.pack(side="right", fill="both")
        activity_panel.pack_propagate(False)
        tk.Label(activity_panel, text="Operations", font=("Segoe UI", 14, "bold"),
                 bg=colors["card"], fg=colors["text"]).pack(anchor="w", padx=14, pady=(10, 8))
        for label, count in (("Rooms needing cleaning", dirty_rooms), ("Open maintenance requests", maintenance)):
            row = tk.Frame(activity_panel, bg=colors["card"])
            row.pack(fill="x", padx=14, pady=5)
            tk.Label(row, text=label, bg=colors["card"], fg=colors["muted"],
                     font=("Segoe UI", 11)).pack(side="left")
            tk.Label(row, text=str(count), bg=colors["card"], fg=colors["accent"],
                     font=("Segoe UI", 13, "bold")).pack(side="right")
        tk.Label(activity_panel, text="Outstanding balance",
                 bg=colors["card"], fg=colors["muted"], font=("Segoe UI", 11)).pack(anchor="w", padx=14, pady=(10, 0))
        tk.Label(activity_panel, text=f"{currency} {stats['outstanding']:,.0f}",
                 bg=colors["card"], fg=colors["text"], font=("Segoe UI", 17, "bold")).pack(anchor="w", padx=14, pady=(2, 12))

        rows = conn.execute(
            """SELECT b.booking_ref,g.full_name,r.room_number,b.arrival_date,b.departure_date,b.status
               FROM bookings b JOIN guests g ON g.id=b.guest_id LEFT JOIN rooms r ON r.id=b.room_id
               ORDER BY b.id DESC LIMIT 12"""
        ).fetchall()
        tk.Label(self.content, text="Recent bookings", font=("Segoe UI", 15, "bold"),
                 bg=colors["bg"], fg=colors["text"]).pack(anchor="w", padx=28, pady=(10, 0))
        if rows:
            self.table(
                ("booking_ref", "full_name", "room_number", "arrival_date", "departure_date", "status"),
                [tuple(r) for r in rows], 4,
            )
        else:
            tk.Label(
                self.content, text="No bookings yet. Create a reservation to get started.",
                font=("Segoe UI", 11), bg=colors["bg"], fg=colors["muted"],
            ).pack(anchor="w", padx=26, pady=10)

    def rooms(self):
        self.clear()
        self.page_title("Room Management")
        toolbar = ttk.Frame(self.content)
        toolbar.pack(fill="x", padx=25)
        status_filter = tk.StringVar(value="All")
        ttk.Label(toolbar, text="Status").pack(side="left")
        ttk.Combobox(toolbar, textvariable=status_filter, values=["All", "Available", "Reserved", "Occupied", "Dirty", "Cleaning", "Under Maintenance", "Out of Service"], width=20,
                     state="readonly").pack(side="left", padx=5)
        table = None

        def refresh():
            nonlocal table
            if status_filter.get() == "All":
                rows = self.db.conn.execute(
                    "SELECT r.room_number,rt.name,r.status,r.cleaning_status,r.photo_path,r.description "
                    "FROM rooms r JOIN room_types rt ON rt.id=r.room_type_id ORDER BY r.room_number"
                ).fetchall()
            else:
                rows = self.db.conn.execute(
                    "SELECT r.room_number,rt.name,r.status,r.cleaning_status,r.photo_path,r.description "
                    "FROM rooms r JOIN room_types rt ON rt.id=r.room_type_id WHERE r.status=? ORDER BY r.room_number",
                    (status_filter.get(),),
                ).fetchall()
            for child in table_frame.winfo_children():
                child.destroy()
            table = self.create_treeview(
                table_frame, ("number","type","status","cleaning","photo","description")
            )
            for col in ("number","type","status","cleaning","photo","description"):
                table.heading(col, text="Photo" if col == "photo" else col.title())
                table.column(col, width=110 if col == "photo" else 180)
            display_rows = [
                (row["room_number"], row["name"], row["status"], row["cleaning_status"],
                 "Added" if row["photo_path"] else "None", row["description"] or "")
                for row in rows
            ]
            self.insert_table_rows(table, display_rows)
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
            photo_path = tk.StringVar()

            def choose_photo():
                path = filedialog.askopenfilename(
                    title="Choose room photo",
                    filetypes=[("Image files", "*.png *.jpg *.jpeg *.webp *.gif *.bmp")],
                )
                if path:
                    try:
                        self.validate_image(path)
                    except ValueError as exc:
                        messagebox.showerror("Invalid room photo", str(exc))
                        return
                    photo_path.set(path)

            ttk.Label(dialog, text="Room photo").grid(row=3, column=0, padx=10, pady=8, sticky="w")
            ttk.Entry(dialog, textvariable=photo_path, width=27, state="readonly").grid(
                row=3, column=1, padx=(10, 4), pady=8, sticky="ew"
            )
            ttk.Button(dialog, text="Browse", command=choose_photo).grid(
                row=3, column=2, padx=(0, 10), pady=8
            )

            def save():
                number = fields["number"].get().strip()
                if not number or not type_var.get():
                    messagebox.showerror("Validation", "Room number and type are required.")
                    return
                try:
                    type_id = int(type_var.get().split(" - ", 1)[0])
                    self.db.conn.execute(
                        "INSERT INTO rooms(room_number,room_type_id,status,description,cleaning_status,photo_path) "
                        "VALUES (?,?,?,?,'Ready',?)",
                        (number, type_id, "Available", fields["description"].get().strip(),
                         photo_path.get().strip() or None),
                    )
                    self.db.conn.commit()
                    self.db.log(self.user["id"], "CREATE_ROOM", number)
                    dialog.destroy()
                    refresh()
                except sqlite3.IntegrityError:
                    messagebox.showerror("Duplicate", "That room number already exists.")
            ttk.Button(dialog, text="Save", style="Primary.TButton", command=save).grid(
                row=4, column=0, columnspan=3, pady=12
            )

        def selected_room_number():
            if not table or not table.selection():
                messagebox.showwarning("Select a room", "Select a room first.")
                return None
            return table.item(table.selection()[0], "values")[0]

        def set_room_photo():
            room_number = selected_room_number()
            if not room_number:
                return
            path = filedialog.askopenfilename(
                title=f"Choose photo for room {room_number}",
                filetypes=[("Image files", "*.png *.jpg *.jpeg *.webp *.gif *.bmp")],
            )
            if not path:
                return
            try:
                self.validate_image(path)
                self.db.conn.execute(
                    "UPDATE rooms SET photo_path=? WHERE room_number=?", (path, room_number)
                )
                self.db.conn.commit()
            except (ValueError, sqlite3.Error) as exc:
                self.db.conn.rollback()
                messagebox.showerror("Room photo could not be saved", str(exc))
                return
            try:
                self.db.log(self.user["id"], "UPDATE_ROOM_PHOTO", room_number)
            except sqlite3.Error as exc:
                messagebox.showerror("Photo saved, audit log failed", str(exc))
            refresh()

        def view_room_photo():
            room_number = selected_room_number()
            if not room_number:
                return
            room = self.db.conn.execute(
                "SELECT photo_path FROM rooms WHERE room_number=?", (room_number,)
            ).fetchone()
            if not room or not room["photo_path"]:
                messagebox.showinfo("No room photo", f"No photo has been added for room {room_number}.")
                return
            if not os.path.isfile(room["photo_path"]):
                messagebox.showerror(
                    "Room photo unavailable",
                    "The saved photo file could not be found. Select a new photo for this room.",
                )
                return
            image = self.load_image(room["photo_path"], (1000, 700))
            if image is None:
                return
            dialog = tk.Toplevel(self)
            dialog.title(f"Room {room_number} photo")
            dialog.transient(self)
            preview = tk.Label(dialog, image=image, bg=self.colors()["card"])
            preview.image = image
            preview.pack(padx=16, pady=16)

        self.page_actions["add_room"] = add_room
        ttk.Button(toolbar, text="Add Room", command=add_room).pack(side="left", padx=(10,0))
        ttk.Button(toolbar, text="Add / Change Photo", command=set_room_photo).pack(side="left", padx=5)
        ttk.Button(toolbar, text="View Photo", command=view_room_photo).pack(side="left", padx=5)
        ttk.Button(toolbar, text="Refresh", command=refresh).pack(side="left", padx=5)
        refresh()

    def guests(self):
        self.clear()
        self.page_title("Guest Management")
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
            table = self.create_treeview(
                frame, ("ref","name","phone","email","nationality","id_type","id_number","created")
            )
            for col in ("ref","name","phone","email","nationality","id_type","id_number","created"):
                table.heading(col, text=col.title())
                table.column(col, width=135)
            self.insert_table_rows(table, rows)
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
                # Seconds are not fine enough: two guests registered back to back
                # in the same second collided on the UNIQUE guest_ref.
                ref = f"G-{datetime.now().strftime('%Y%m%d%H%M%S%f')}"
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
        self.page_actions["register_guest"] = add_guest
        ttk.Button(self.content, text="Register Guest", command=add_guest).pack(anchor="w", padx=25, pady=(5,0))
        refresh()

    def bookings(self):
        self.clear()
        self.page_title("Room Booking")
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
            table = self.create_treeview(
                table_frame, ("id","ref","guest","room","arrival","departure","status","charge","deposit")
            )
            for col in ("id","ref","guest","room","arrival","departure","status","charge","deposit"):
                table.heading(col, text=col.title())
                table.column(col, width=125)
            self.insert_table_rows(table, rows)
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
                default = {
                    "arrival": datetime.now().date().isoformat(),
                    # tomorrow, so the prefilled form is a valid stay rather than
                    # one the app refuses with "departure must be after arrival"
                    "departure": (datetime.now().date() + timedelta(days=1)).isoformat(),
                }.get(key, "0")
                fields[key].insert(0, default)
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
        self.page_actions["new_booking"] = create_booking
        ttk.Button(toolbar, text="New Reservation", command=create_booking).pack(side="left")
        ttk.Button(toolbar, text="Refresh", command=refresh).pack(side="left", padx=5)
        refresh()

    def checkin(self):
        self.clear()
        self.page_title("Check-in")
        frame = ttk.Frame(self.content)
        frame.pack(fill="both", expand=True, padx=25)
        rows = self.db.conn.execute(
            """SELECT b.id,b.booking_ref,g.full_name,r.room_number,b.arrival_date,b.status
               FROM bookings b JOIN guests g ON g.id=b.guest_id LEFT JOIN rooms r ON r.id=b.room_id
               WHERE b.status='Confirmed' ORDER BY b.arrival_date"""
        ).fetchall()
        table = self.create_treeview(frame, ("id","ref","guest","room","arrival","status"))
        for col in ("id","ref","guest","room","arrival","status"):
            table.heading(col, text=col.title())
            table.column(col, width=180)
        self.insert_table_rows(table, rows)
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
        self.page_title("Check-out")
        frame = ttk.Frame(self.content)
        frame.pack(fill="both", expand=True, padx=25)
        rows = self.db.conn.execute(
            """SELECT b.id,b.booking_ref,g.full_name,r.room_number,b.departure_date,b.status
               FROM bookings b JOIN guests g ON g.id=b.guest_id LEFT JOIN rooms r ON r.id=b.room_id
               WHERE b.status='Checked In' ORDER BY b.departure_date"""
        ).fetchall()
        table = self.create_treeview(frame, ("id","ref","guest","room","departure","status"))
        for col in ("id","ref","guest","room","departure","status"):
            table.heading(col, text=col.title())
            table.column(col, width=180)
        self.insert_table_rows(table, rows)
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
        self.page_title("Payments")
        toolbar = ttk.Frame(self.content)
        toolbar.pack(fill="x", padx=25)
        frame = ttk.Frame(self.content)
        frame.pack(fill="both", expand=True, padx=25, pady=10)
        table = None

        def refresh():
            nonlocal table
            rows = self.db.conn.execute(
                """SELECT p.id,p.receipt_number,g.full_name,p.amount,p.method,p.kind,p.status,p.created_at,u.username
                   FROM payments p LEFT JOIN guests g ON g.id=p.guest_id LEFT JOIN users u ON u.id=p.processed_by
                   ORDER BY p.id DESC"""
            ).fetchall()
            for child in frame.winfo_children():
                child.destroy()
            table = self.create_treeview(
                frame, ("receipt","guest","amount","method","kind","status","date","employee")
            )
            for col in ("receipt","guest","amount","method","kind","status","date","employee"):
                table.heading(col, text=col.title())
                table.column(col, width=145)
            for index, row in enumerate(rows):
                tag = "even" if index % 2 else "odd"
                table.insert("", "end", iid=str(row["id"]), values=tuple(row)[1:], tags=(tag,))

        def print_receipt():
            if not table or not table.selection():
                messagebox.showwarning("Select payment", "Select a payment to create its receipt.")
                return
            payment_id = int(table.selection()[0])
            payment = self.db.conn.execute(
                """SELECT p.receipt_number,p.amount,p.method,p.kind,p.created_at,
                          g.full_name,g.phone,b.booking_ref
                   FROM payments p
                   LEFT JOIN guests g ON g.id=p.guest_id
                   LEFT JOIN bookings b ON b.id=p.booking_id
                   WHERE p.id=?""",
                (payment_id,),
            ).fetchone()
            if not payment:
                messagebox.showerror("Receipt unavailable", "The selected payment no longer exists.")
                return
            default_name = f"{payment['receipt_number']}.html"
            path = filedialog.asksaveasfilename(
                title="Save printable receipt",
                initialfile=default_name,
                defaultextension=".html",
                filetypes=[("Printable receipt (HTML)", "*.html")],
            )
            if not path:
                return
            logo_path = self.db.setting("logo_path")
            logo = ""
            if logo_path and os.path.isfile(logo_path):
                logo_uri = Path(logo_path).resolve().as_uri()
                logo = f'<img class="logo" src="{html.escape(logo_uri, quote=True)}" alt="Business logo">'
            profile = [
                self.db.setting("business_legal_name"),
                self.db.setting("hotel_address"),
                self.db.setting("hotel_phone"),
                self.db.setting("hotel_email"),
                self.db.setting("website"),
                ("Tax ID: " + self.db.setting("tax_id")) if self.db.setting("tax_id") else "",
            ]
            profile_html = "".join(
                f"<div>{html.escape(value)}</div>" for value in profile if value
            )
            amount = f"{self.db.setting('currency')} {float(payment['amount']):,.2f}"
            receipt_html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Receipt {html.escape(payment['receipt_number'])}</title>
<style>
body{{font:15px Arial,sans-serif;color:#243447;margin:0;background:#f1f4f8}}
.receipt{{max-width:680px;margin:32px auto;padding:36px;background:#fff;border:1px solid #dce3eb}}
.brand{{text-align:center;border-bottom:2px solid #138a91;padding-bottom:20px;margin-bottom:24px}}
.logo{{max-width:140px;max-height:80px;object-fit:contain;display:block;margin:0 auto 12px}}
h1{{font-size:23px;margin:0 0 8px}} .muted{{color:#637386;line-height:1.55}}
.number{{font-size:20px;font-weight:bold;margin:24px 0}}
.line{{display:flex;justify-content:space-between;border-bottom:1px solid #e6ebf0;padding:12px 0}}
.total{{font-size:20px;font-weight:bold;border:0}} .footer{{margin-top:28px;text-align:center;color:#637386}}
@media print{{body{{background:#fff}}.receipt{{margin:0 auto;border:0}}}}
</style></head><body><main class="receipt">
<header class="brand">{logo}<h1>{html.escape(self.db.setting('hotel_name'))}</h1>
<div class="muted">{profile_html}</div></header>
<div class="number">Payment receipt: {html.escape(payment['receipt_number'])}</div>
<div class="line"><span>Guest</span><strong>{html.escape(payment['full_name'] or 'Guest')}</strong></div>
<div class="line"><span>Booking</span><strong>{html.escape(payment['booking_ref'] or '-')}</strong></div>
<div class="line"><span>Payment type</span><strong>{html.escape(payment['kind'])}</strong></div>
<div class="line"><span>Method</span><strong>{html.escape(payment['method'])}</strong></div>
<div class="line"><span>Date</span><strong>{html.escape(payment['created_at'])}</strong></div>
<div class="line total"><span>Amount paid</span><strong>{html.escape(amount)}</strong></div>
<div class="footer">Thank you for staying with us.</div>
</main></body></html>"""
            try:
                with open(path, "w", encoding="utf-8") as receipt_file:
                    receipt_file.write(receipt_html)
            except OSError as exc:
                messagebox.showerror("Receipt could not be saved", str(exc))
                return
            if not webbrowser.open_new_tab(Path(path).resolve().as_uri()):
                messagebox.showwarning(
                    "Receipt saved",
                    f"The receipt was saved, but could not be opened automatically:\n{path}",
                )
                return
            messagebox.showinfo("Receipt ready", "Use your browser's Print command to print it or save it as PDF.")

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
                    booking_id = int(booking_var.get().split(" - ",1)[0])
                    receipt = self.db.record_payment(
                        booking_id, self.user["id"], value, method_var.get()
                    )
                    dialog.destroy()
                    refresh()
                    messagebox.showinfo(
                        "Payment saved",
                        f"Payment {receipt} was recorded. Select it and choose Print Receipt.",
                    )
                except (ValueError, sqlite3.Error) as exc:
                    messagebox.showerror("Payment failed", str(exc))
            ttk.Button(dialog, text="Record Payment", command=save).grid(row=3, column=0, columnspan=2, pady=10)

        self.page_actions["record_payment"] = record_payment
        ttk.Button(toolbar, text="Record Payment", command=record_payment).pack(side="left")
        ttk.Button(toolbar, text="Print Selected Receipt", command=print_receipt).pack(side="left", padx=5)
        ttk.Button(toolbar, text="Refresh", command=refresh).pack(side="left", padx=5)
        refresh()

    def housekeeping(self):
        self.clear()
        self.page_title("Housekeeping")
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
            table = self.create_treeview(frame, ("room","status","cleaning","description"))
            for col in ("room","status","cleaning","description"):
                table.heading(col, text=col.title())
                table.column(col, width=220)
            self.insert_table_rows(table, rows)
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
        self.page_title("Maintenance")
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
            table = self.create_treeview(frame, ("room","issue","status","created","resolved"))
            for col in ("room","issue","status","created","resolved"):
                table.heading(col, text=col.title())
                table.column(col, width=180)
            self.insert_table_rows(table, rows)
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
        self.page_title("Reports")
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
            table=self.create_treeview(frame,columns)
            for col in columns:
                table.heading(col,text=col.title())
                table.column(col,width=150)
            self.insert_table_rows(table, rows)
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

    def accounting(self):
        self.clear()
        self.page_title("Accounting")
        colors = self.colors()
        coverage = self.db.accounting_coverage()
        unposted = coverage["unposted_payments"] + coverage["unposted_invoices"]
        notice_text = (
            f"{coverage['unposted_payments']} completed payments and "
            f"{coverage['unposted_invoices']} invoices have no journal entry. "
            "Reconcile legacy records before using the ledger as a complete statement."
            if unposted else
            "All non-zero payments and invoices are journal-posted. Historical opening balances still need review."
        )
        notice = tk.Label(
            self.content, text=notice_text, anchor="w", justify="left",
            wraplength=950, bg=colors["card"], fg="#8a4c00" if unposted else colors["muted"],
            padx=14, pady=10,
        )
        notice.pack(fill="x", padx=25, pady=(0, 8))

        notebook = ttk.Notebook(self.content)
        notebook.pack(fill="both", expand=True, padx=25, pady=(0, 16))
        balance_tab = ttk.Frame(notebook)
        journal_tab = ttk.Frame(notebook)
        accounts_tab = ttk.Frame(notebook)
        notebook.add(balance_tab, text="Trial Balance")
        notebook.add(journal_tab, text="Journal Entries")
        notebook.add(accounts_tab, text="Chart of Accounts")

        filters = ttk.Frame(balance_tab)
        filters.pack(fill="x", padx=8, pady=8)
        start_var = tk.StringVar()
        end_var = tk.StringVar()
        ttk.Label(filters, text="From (YYYY-MM-DD)").pack(side="left", padx=(0, 5))
        ttk.Entry(filters, textvariable=start_var, width=14).pack(side="left", padx=(0, 12))
        ttk.Label(filters, text="To (YYYY-MM-DD)").pack(side="left", padx=(0, 5))
        ttk.Entry(filters, textvariable=end_var, width=14).pack(side="left", padx=(0, 12))
        balance_status = tk.Label(
            balance_tab, anchor="w", bg=colors["bg"], fg=colors["text"],
            font=("Segoe UI", 11, "bold"),
        )
        balance_status.pack(fill="x", padx=10, pady=(0, 6))
        balance_columns = (
            "code", "account", "type", "period_debits", "period_credits",
            "debit_balance", "credit_balance",
        )
        balance_table = self.create_treeview(balance_tab, balance_columns, padx=8, pady=(0, 8))
        for column, heading, width in (
            ("code", "Code", 85),
            ("account", "Account", 220),
            ("type", "Type", 115),
            ("period_debits", "Debits", 135),
            ("period_credits", "Credits", 135),
            ("debit_balance", "Debit Balance", 135),
            ("credit_balance", "Credit Balance", 135),
        ):
            balance_table.heading(column, text=heading)
            balance_table.column(column, width=width, anchor="w")

        journal_toolbar = ttk.Frame(journal_tab)
        journal_toolbar.pack(fill="x", padx=8, pady=8)
        journal_columns = (
            "entry_number", "posted_at", "source", "description",
            "debits", "credits", "posted_by",
        )
        journal_table = self.create_treeview(journal_tab, journal_columns, padx=8, pady=(0, 8))
        for column, heading, width in (
            ("entry_number", "Entry", 150),
            ("posted_at", "Date", 155),
            ("source", "Source", 95),
            ("description", "Description", 270),
            ("debits", "Debits", 130),
            ("credits", "Credits", 130),
            ("posted_by", "Posted By", 170),
        ):
            journal_table.heading(column, text=heading)
            journal_table.column(column, width=width, anchor="w")

        account_columns = ("code", "name", "account_type", "status")
        accounts_table = self.create_treeview(accounts_tab, account_columns, padx=8, pady=8)
        for column, heading, width in (
            ("code", "Code", 100), ("name", "Account", 300),
            ("account_type", "Type", 160), ("status", "Status", 120),
        ):
            accounts_table.heading(column, text=heading)
            accounts_table.column(column, width=width, anchor="w")

        current_export_rows = []

        def display_amount(value):
            return f"{self.db.setting('currency')} {value:,.2f}"

        def refresh_balance():
            nonlocal current_export_rows
            for item in balance_table.get_children():
                balance_table.delete(item)
            current_export_rows = []
            balance_status.configure(text="Generating trial balance...", fg=colors["muted"])
            try:
                start = start_var.get().strip()
                end = end_var.get().strip()
                if start:
                    start = datetime.strptime(start, "%Y-%m-%d").date().isoformat()
                if end:
                    end = datetime.strptime(end, "%Y-%m-%d").date().isoformat()
                if start and end and start > end:
                    raise ValueError("The start date must be on or before the end date.")
                report = self.db.trial_balance(start or None, end or None)
            except (ValueError, sqlite3.Error) as exc:
                balance_status.configure(text="Trial balance not generated.", fg="#a33030")
                messagebox.showerror("Trial balance unavailable", str(exc))
                return

            for account in report["accounts"]:
                row = (
                    account["code"], account["name"], account["account_type"],
                    display_amount(account["debits"]), display_amount(account["credits"]),
                    display_amount(account["debit_balance"]),
                    display_amount(account["credit_balance"]),
                )
                current_export_rows.append(row)
                balance_table.insert("", "end", values=row)
            debits = report["total_debit_balance"]
            credits = report["total_credit_balance"]
            state = "BALANCED" if debits == credits else "OUT OF BALANCE — investigate; no adjustments were made"
            balance_status.configure(
                text=f"{state}    Debit balances: {display_amount(debits)}    "
                     f"Credit balances: {display_amount(credits)}",
                fg=colors["accent"] if debits == credits else "#a33030",
            )

        def export_balance():
            if not current_export_rows:
                messagebox.showinfo("Nothing to export", "Generate a trial balance before exporting.")
                return
            path = filedialog.asksaveasfilename(
                defaultextension=".csv", filetypes=[("CSV", "*.csv")],
                title="Export trial balance",
            )
            if not path:
                return
            try:
                with open(path, "w", newline="", encoding="utf-8-sig") as output:
                    writer = csv.writer(output)
                    writer.writerow(balance_columns)
                    writer.writerows(current_export_rows)
                messagebox.showinfo("Export complete", path)
            except OSError as exc:
                messagebox.showerror("Export failed", str(exc))

        def refresh_journal():
            for item in journal_table.get_children():
                journal_table.delete(item)
            for entry in self.db.journal_entries():
                journal_table.insert(
                    "", "end", iid=str(entry["id"]),
                    values=(
                        entry["entry_number"], entry["posted_at"], entry["source_type"],
                        entry["description"],
                        display_amount(money(entry["debit_cents"]) / 100),
                        display_amount(money(entry["credit_cents"]) / 100),
                        entry["posted_by"],
                    ),
                )

        def view_journal_lines():
            selection = journal_table.selection()
            if not selection:
                messagebox.showwarning("Journal entry", "Select an entry to inspect its posting lines.")
                return
            entry_number = journal_table.item(selection[0], "values")[0]
            lines = self.db.journal_entry_lines(entry_number)
            dialog = tk.Toplevel(self)
            dialog.title(f"Journal Entry {entry_number}")
            dialog.geometry("620x360")
            columns = ("account", "name", "debit", "credit")
            table = self.create_treeview(dialog, columns, padx=12, pady=12)
            for column, heading, width in (
                ("account", "Account", 100), ("name", "Name", 230),
                ("debit", "Debit", 125), ("credit", "Credit", 125),
            ):
                table.heading(column, text=heading)
                table.column(column, width=width, anchor="w")
            self.insert_table_rows(table, [
                (
                    line["account_code"], line["name"],
                    display_amount(money(line["debit_cents"]) / 100),
                    display_amount(money(line["credit_cents"]) / 100),
                )
                for line in lines
            ])

        ttk.Button(filters, text="Apply", command=refresh_balance).pack(side="left")
        ttk.Button(filters, text="Export CSV", command=export_balance).pack(side="left", padx=6)
        ttk.Button(journal_toolbar, text="View Lines", command=view_journal_lines).pack(side="left")
        ttk.Button(journal_toolbar, text="Refresh", command=refresh_journal).pack(side="left", padx=6)

        for account in self.db.chart_of_accounts():
            accounts_table.insert(
                "", "end",
                values=(
                    account["code"], account["name"], account["account_type"],
                    "Active" if account["active"] else "Inactive",
                ),
            )
        refresh_balance()
        refresh_journal()

    def website_admin(self):
        self.clear()
        self.page_title("Website Admin")
        colors = self.colors()
        panel = tk.Frame(
            self.content, bg=colors["card"],
            highlightbackground=colors["border"], highlightthickness=1,
        )
        panel.pack(fill="x", padx=26, pady=10)
        tk.Label(
            panel, text="Open your website's admin dashboard",
            font=("Segoe UI", 16, "bold"), bg=colors["card"], fg=colors["text"],
        ).pack(anchor="w", padx=20, pady=(18, 5))
        tk.Label(
            panel,
            text="Enter the admin login address. Sign in on the website; this app does not store website passwords.",
            font=("Segoe UI", 11), bg=colors["card"], fg=colors["muted"],
        ).pack(anchor="w", padx=20, pady=(0, 14))
        url_var = tk.StringVar(value=self.db.setting("website_admin_url"))
        url_entry = ttk.Entry(panel, textvariable=url_var)
        url_entry.pack(fill="x", padx=20, pady=(0, 14))
        status = tk.Label(panel, text="", font=("Segoe UI", 11),
                          bg=colors["card"], fg=colors["muted"])
        status.pack(anchor="w", padx=20, pady=(0, 10))

        def save_url():
            try:
                url = self.normalize_website_url(url_var.get())
                self.db.conn.execute(
                    "INSERT INTO settings(key,value) VALUES ('website_admin_url',?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (url,),
                )
                self.db.conn.commit()
            except (ValueError, sqlite3.Error) as exc:
                self.db.conn.rollback()
                messagebox.showerror("Invalid dashboard address", str(exc))
                return None
            url_var.set(url)
            try:
                self.db.log(self.user["id"], "UPDATE_WEBSITE_ADMIN_URL", url)
            except sqlite3.Error as exc:
                messagebox.showerror("Address saved, audit log failed", str(exc))
            status.configure(text="Admin dashboard address saved.")
            return url

        def open_dashboard():
            url = save_url()
            if not url:
                return
            if not webbrowser.open_new_tab(url):
                messagebox.showerror(
                    "Could not open website",
                    "The admin address was saved, but no browser could open it.",
                )
                return
            status.configure(text="Opened in your default web browser. The app remains open.")

        actions = ttk.Frame(panel)
        actions.pack(fill="x", padx=20, pady=(0, 18))
        ttk.Button(actions, text="Save Address", command=save_url).pack(side="left")
        ttk.Button(actions, text="Open Admin Dashboard", style="Primary.TButton",
                   command=open_dashboard).pack(side="left", padx=8)

    def users(self):
        if self.user["role"] != "Administrator":
            messagebox.showerror("Permission denied", "Only administrators can manage users.")
            return
        self.clear()
        self.page_title("User Management")
        frame = ttk.Frame(self.content)
        frame.pack(fill="both", expand=True, padx=25, pady=10)

        def refresh():
            rows=self.db.conn.execute(
                "SELECT u.id,u.username,u.full_name,r.name,u.active "
                "FROM users u JOIN roles r ON r.id=u.role_id ORDER BY u.username"
            ).fetchall()
            for child in frame.winfo_children(): child.destroy()
            table=self.create_treeview(frame,("id","username","name","role","active"))
            for col in ("id","username","name","role","active"):
                table.heading(col,text=col.title())
                table.column(col,width=180)
            self.insert_table_rows(table, rows)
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
        self.page_title("Business Profile & Settings")
        notebook = ttk.Notebook(self.content)
        notebook.pack(fill="both", expand=True, padx=25, pady=(0, 10))
        profile_tab = ttk.Frame(notebook, padding=18)
        operations_tab = ttk.Frame(notebook, padding=18)
        notebook.add(profile_tab, text="Business profile")
        notebook.add(operations_tab, text="Operations & appearance")
        entries = {}

        profile_fields = [
            ("hotel_name", "Property display name"),
            ("business_legal_name", "Legal business name"),
            ("hotel_address", "Business address"),
            ("hotel_phone", "Telephone"),
            ("hotel_email", "Email"),
            ("website", "Website"),
            ("website_admin_url", "Website admin dashboard URL"),
            ("business_registration", "Business registration number"),
            ("tax_id", "Tax identification number"),
            ("logo_path", "Logo file"),
        ]
        for i, (key, label) in enumerate(profile_fields):
            ttk.Label(profile_tab, text=label).grid(row=i, column=0, sticky="w", pady=6)
            entry = ttk.Entry(profile_tab, width=48)
            entry.insert(0, self.db.setting(key))
            entry.grid(row=i, column=1, sticky="ew", padx=10, pady=6)
            entries[key] = entry
            if key == "logo_path":
                def choose_logo(target=entry):
                    path = filedialog.askopenfilename(
                        title="Choose business logo",
                        filetypes=[("Image files", "*.png *.jpg *.jpeg *.webp *.gif *.bmp")],
                    )
                    if path:
                        try:
                            self.validate_image(path)
                        except ValueError as exc:
                            messagebox.showerror("Invalid logo image", str(exc))
                            return
                        target.delete(0, "end")
                        target.insert(0, path)
                ttk.Button(profile_tab, text="Browse", command=choose_logo).grid(
                    row=i, column=2, padx=(0, 8), pady=6
                )
        ttk.Label(
            profile_tab,
            text="This information appears in the dashboard and printed receipts.",
            foreground="#66788a",
        ).grid(row=len(profile_fields), column=0, columnspan=3, sticky="w", pady=(8, 0))
        profile_tab.columnconfigure(1, weight=1)

        operation_fields = [
            ("currency", "Currency code"),
            ("tax_rate", "Tax rate (%)"),
            ("check_in_time", "Check-in time (HH:MM)"),
            ("check_out_time", "Check-out time (HH:MM)"),
        ]
        for i, (key, label) in enumerate(operation_fields):
            ttk.Label(operations_tab, text=label).grid(row=i, column=0, sticky="w", pady=8)
            entry = ttk.Entry(operations_tab, width=32)
            entry.insert(0, self.db.setting(key))
            entry.grid(row=i, column=1, sticky="w", padx=10, pady=8)
            entries[key] = entry
        ttk.Label(operations_tab, text="Application theme").grid(row=4, column=0, sticky="w", pady=8)
        theme = ttk.Combobox(
            operations_tab, state="readonly", width=29,
            values=("Warm Luxury", "Ocean", "Forest", "Sunset", "Slate"),
        )
        theme.set(self.db.setting("theme") or "Warm Luxury")
        theme.grid(row=4, column=1, sticky="w", padx=10, pady=8)
        entries["theme"] = theme

        def save():
            try:
                if not entries["hotel_name"].get().strip():
                    raise ValueError("Property display name is required.")
                if not entries["currency"].get().strip():
                    raise ValueError("Currency code is required.")
                admin_url = entries["website_admin_url"].get().strip()
                if admin_url:
                    entries["website_admin_url"].delete(0, "end")
                    entries["website_admin_url"].insert(
                        0, self.normalize_website_url(admin_url)
                    )
                tax = float(entries["tax_rate"].get())
                if tax < 0 or tax > 100:
                    raise ValueError("Tax rate must be between 0 and 100.")
                for key in ("check_in_time", "check_out_time"):
                    try:
                        datetime.strptime(entries[key].get().strip(), "%H:%M")
                    except ValueError:
                        raise ValueError(f"{key.replace('_', ' ').title()} must use HH:MM (24-hour) format.")
                self.db.conn.execute("BEGIN")
                for key,entry in entries.items():
                    self.db.conn.execute(
                        "INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key,entry.get().strip()),
                    )
                self.db.conn.commit()
            except (ValueError, sqlite3.Error) as exc:
                self.db.conn.rollback()
                messagebox.showerror("Invalid settings",str(exc))
                return
            try:
                self.db.log(self.user["id"],"UPDATE_SETTINGS","Hotel settings")
                messagebox.showinfo("Saved","Hotel settings saved.")
                self.build_shell()
            except sqlite3.Error as exc:
                messagebox.showerror("Settings saved, audit log failed", str(exc))

        ttk.Button(self.content, text="Save Business Profile", command=save).pack(pady=(0, 14))

    def backup_view(self):
        self.clear()
        self.page_title("Database Backup")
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
