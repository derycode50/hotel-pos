"""Every business rule that must hold for the hotel, in one place.

The desktop app can be replaced, the till can be replaced, but a booking that
double-books a room, a payment that posts to the wrong account, or a ledger
that does not balance must be impossible here.
"""
from datetime import date, datetime, timezone
from uuid import UUID

from psycopg import Connection

CLEARING = "1000"
RECEIVABLE = "1100"
DEPOSITS = "2100"
TAX = "2200"
ACCOMMODATION = "4000"
SERVICES = "4100"


class BusinessError(Exception):
    """A refusal the desk should see in plain words, not a stack trace."""


def _next_number(conn: Connection, prefix: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    n = conn.execute("SELECT next_counter(%s) AS n", (f"{prefix}:{stamp}",)).fetchone()["n"]
    return f"{prefix}-{stamp}-{n:03d}"


def post_journal(
    conn: Connection,
    *,
    source_type: str,
    source_id: str | None,
    booking_id: str | None,
    description: str,
    user_id: str | None,
    lines: list[tuple[str, int, int]],
    client_op_id: str | None = None,
) -> dict:
    """Write one balanced entry. Refuses to post an unbalanced or empty entry."""
    if not lines:
        raise BusinessError("A journal entry needs at least two lines.")
    debit = sum(d for _, d, _ in lines)
    credit = sum(c for _, _, c in lines)
    if debit != credit:
        raise BusinessError(f"The entry does not balance: debit {debit} against credit {credit}.")

    entry = conn.execute(
        """
        INSERT INTO journal_entries
            (source_type, source_id, booking_id, description, posted_by,
             debit_total_cents, credit_total_cents, client_op_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id, entry_number, posted_at
        """,
        (source_type, source_id, booking_id, description, user_id, debit, credit, client_op_id),
    ).fetchone()

    for code, d, c in lines:
        conn.execute(
            "INSERT INTO journal_lines (entry_id, account_code, debit_cents, credit_cents) VALUES (%s, %s, %s, %s)",
            (entry["id"], code, d, c),
        )
    return entry


def room_is_free(conn: Connection, room_id: str, arrival: date, departure: date, exclude: str | None = None) -> bool:
    """Half-open overlap: a guest leaving on the 10th frees the room for the 10th."""
    row = conn.execute(
        """
        SELECT 1
          FROM bookings
         WHERE room_id = %s
           AND status IN ('Reserved', 'Checked In')
           AND arrival_date < %s
           AND departure_date > %s
           AND (%s::uuid IS NULL OR id <> %s::uuid)
         LIMIT 1
        """,
        (room_id, departure, arrival, exclude, exclude),
    ).fetchone()
    return row is None


def create_booking(conn: Connection, data: dict) -> dict:
    arrival = data["arrival_date"]
    departure = data["departure_date"]
    if departure <= arrival:
        raise BusinessError("Departure must be after arrival.")

    if data.get("client_op_id"):
        existing = conn.execute(
            "SELECT id, booking_ref FROM bookings WHERE client_op_id = %s", (data["client_op_id"],)
        ).fetchone()
        if existing:
            return existing          # the retry lands on the booking already made

    # A desk that has never seen the server's UUIDs names the guest and room the
    # way a receptionist does; resolve those to ids before anything else.
    if data.get("guest_ref") and not data.get("guest_id"):
        row = conn.execute("SELECT id FROM guests WHERE guest_ref = %s",
                           (data["guest_ref"],)).fetchone()
        if not row:
            raise BusinessError("That guest is not on this server yet.")
        data["guest_id"] = str(row["id"])
    if data.get("room_number") and not data.get("room_id"):
        row = conn.execute("SELECT id, room_type_id FROM rooms WHERE room_number = %s",
                           (data["room_number"],)).fetchone()
        if not row:
            raise BusinessError("That room is not on this server yet.")
        data["room_id"] = str(row["id"])
        data["room_type_id"] = str(row["room_type_id"])

    room_id = data.get("room_id")
    room_type_id = data["room_type_id"]

    if room_id:
        room = conn.execute(
            "SELECT id, room_type_id FROM rooms WHERE id = %s FOR UPDATE", (room_id,)
        ).fetchone()
        if room is None:
            raise BusinessError("That room does not exist.")
        if not room_is_free(conn, room_id, arrival, departure):
            raise BusinessError("The selected room is already reserved for those dates.")
        room_type_id = room["room_type_id"]
    else:
        # Pick the first free room of the type, locked so two desks cannot take it.
        free = conn.execute(
            """
            SELECT r.id
              FROM rooms r
             WHERE r.room_type_id = %s
               AND NOT EXISTS (
                    SELECT 1 FROM bookings b
                     WHERE b.room_id = r.id
                       AND b.status IN ('Reserved', 'Checked In')
                       AND b.arrival_date < %s
                       AND b.departure_date > %s)
             ORDER BY r.room_number
             LIMIT 1
             FOR UPDATE
            """,
            (room_type_id, departure, arrival),
        ).fetchone()
        if free is None:
            raise BusinessError("No free room of that type for those dates.")
        room_id = free["id"]

    rate = conn.execute(
        "SELECT base_price_cents FROM room_types WHERE id = %s", (room_type_id,)
    ).fetchone()
    if rate is None:
        raise BusinessError("That room type does not exist.")
    nights = (departure - arrival).days
    gross = rate["base_price_cents"] * nights
    discount = int(data.get("discount_cents") or 0)
    if discount > gross:
        raise BusinessError("The discount is larger than the room charge.")
    rate_cents = gross - discount
    deposit = int(data.get("deposit_cents") or 0)

    booking = conn.execute(
        """
        INSERT INTO bookings
            (booking_ref, guest_id, room_id, room_type_id, arrival_date, departure_date,
             rate_cents, discount_cents, deposit_cents, created_by, client_op_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id, booking_ref, arrival_date, departure_date, rate_cents
        """,
        (_next_number(conn, "BK"), data["guest_id"], room_id, room_type_id, arrival, departure,
         rate_cents, discount, deposit, data.get("user_id"), data.get("client_op_id")),
    ).fetchone()

    if deposit:
        receipt = _next_number(conn, "RCP")
        conn.execute(
            """
            INSERT INTO payments (receipt_number, booking_id, guest_id, amount_cents, method, kind, processed_by)
            VALUES (%s, %s, %s, %s, %s, 'Deposit', %s)
            """,
            (receipt, booking["id"], data["guest_id"], deposit, data.get("method", "Cash"), data.get("user_id")),
        )
        post_journal(
            conn,
            source_type="Deposit",
            source_id=booking["id"],
            booking_id=booking["id"],
            description=f"Deposit for {booking['booking_ref']}",
            user_id=data.get("user_id"),
            lines=[(CLEARING, deposit, 0), (DEPOSITS, 0, deposit)],
        )
    return booking


def record_payment(conn: Connection, data: dict) -> dict:
    if data.get("client_op_id"):
        existing = conn.execute(
            "SELECT id, receipt_number FROM payments WHERE client_op_id = %s", (data["client_op_id"],)
        ).fetchone()
        if existing:
            return existing

    booking = conn.execute(
        "SELECT id, guest_id, status FROM bookings WHERE id = %s FOR UPDATE", (data["booking_id"],)
    ).fetchone()
    if booking is None:
        raise BusinessError("That booking does not exist.")

    amount = int(data["amount_cents"])
    if amount <= 0:
        raise BusinessError("A payment must be greater than zero.")
    receipt = _next_number(conn, "RCP")
    payment = conn.execute(
        """
        INSERT INTO payments
            (receipt_number, booking_id, guest_id, amount_cents, method, kind, reference, processed_by, client_op_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id, receipt_number, created_at
        """,
        (receipt, booking["id"], booking["guest_id"], amount, data["method"], data.get("kind", "Payment"),
         data.get("reference", ""), data.get("user_id"), data.get("client_op_id")),
    ).fetchone()

    post_journal(
        conn,
        source_type="Payment",
        source_id=payment["id"],
        booking_id=booking["id"],
        description=f"{data['method']} payment {receipt}",
        user_id=data.get("user_id"),
        lines=[(CLEARING, amount, 0), (RECEIVABLE, 0, amount)],
    )
    return payment


def check_in(conn: Connection, data: dict) -> dict:
    booking = conn.execute(
        "SELECT id, room_id, status FROM bookings WHERE id = %s FOR UPDATE", (data["booking_id"],)
    ).fetchone()
    if booking is None:
        raise BusinessError("That booking does not exist.")
    if booking["status"] == "Checked In":
        raise BusinessError("This guest is already checked in.")
    if booking["status"] in ("Checked Out", "Cancelled"):
        raise BusinessError("That booking is closed.")

    room_id = data.get("room_id") or booking["room_id"]
    row = conn.execute(
        "INSERT INTO checkins (booking_id, room_id, checked_in_by, client_op_id) VALUES (%s, %s, %s, %s) RETURNING id, checked_in_at",
        (booking["id"], room_id, data.get("user_id"), data.get("client_op_id")),
    ).fetchone()
    conn.execute("UPDATE bookings SET status = 'Checked In' WHERE id = %s", (booking["id"],))
    if room_id:
        conn.execute("UPDATE rooms SET status = 'Occupied' WHERE id = %s", (room_id,))
    return row


def checkout(conn: Connection, data: dict) -> dict:
    booking = conn.execute(
        "SELECT * FROM bookings WHERE id = %s FOR UPDATE", (data["booking_id"],)
    ).fetchone()
    if booking is None:
        raise BusinessError("That booking does not exist.")
    if booking["status"] == "Checked Out":
        raise BusinessError("This booking is already checked out.")
    if booking["status"] == "Cancelled":
        raise BusinessError("That booking was cancelled.")
    if booking["status"] != "Checked In":
        raise BusinessError("Check the guest in before checking them out.")

    charges = conn.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) AS total FROM service_charges WHERE booking_id = %s",
        (booking["id"],),
    ).fetchone()["total"]
    subtotal = booking["rate_cents"] + charges
    tax = 0                       # set by the hotel's own tax rule when configured
    total = subtotal + tax
    paid = conn.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) AS total FROM payments WHERE booking_id = %s AND status = 'Completed'",
        (booking["id"],),
    ).fetchone()["total"]

    final_payment = int(data.get("final_payment_cents") or 0)
    if final_payment > total - paid:
        raise BusinessError(
            f"The balance is only {total - paid} cents; take the excess as a separate payment."
        )
    if final_payment:
        record_payment(conn, {
            "booking_id": booking["id"],
            "amount_cents": final_payment,
            "method": data.get("payment_method", "Cash"),
            "user_id": data.get("user_id"),
            "client_op_id": data.get("client_op_id"),
        })
        paid += final_payment

    invoice_number = _next_number(conn, "INV")
    invoice = conn.execute(
        """
        INSERT INTO invoices (invoice_number, booking_id, guest_id, subtotal_cents, tax_cents,
                              total_cents, paid_cents, balance_cents)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id, invoice_number, total_cents, balance_cents
        """,
        (invoice_number, booking["id"], booking["guest_id"], subtotal, tax, total, paid, total - paid),
    ).fetchone()

    if booking["rate_cents"]:
        conn.execute(
            "INSERT INTO invoice_items (invoice_id, description, quantity, unit_price_cents, amount_cents) VALUES (%s, %s, 1, %s, %s)",
            (invoice["id"], f"Accommodation {booking['arrival_date']} to {booking['departure_date']}",
             booking["rate_cents"], booking["rate_cents"]),
        )
    if charges:
        conn.execute(
            "INSERT INTO invoice_items (invoice_id, description, quantity, unit_price_cents, amount_cents) VALUES (%s, %s, 1, %s, %s)",
            (invoice["id"], "Hotel services", charges, charges),
        )

    lines = [(RECEIVABLE, total, 0)]
    if booking["rate_cents"]:
        lines.append((ACCOMMODATION, 0, booking["rate_cents"]))
    if charges:
        lines.append((SERVICES, 0, charges))
    if tax:
        lines.append((TAX, 0, tax))

    # A deposit taken at booking time sits in Guest deposits (2100) and was
    # never applied to the receivable. Apply it now, otherwise the books claim
    # the guest still owes money the hotel already holds.
    deposits_held = conn.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) AS total FROM payments "
        "WHERE booking_id = %s AND kind = 'Deposit' AND status = 'Completed'",
        (booking["id"],),
    ).fetchone()["total"]
    applied_deposit = min(total, deposits_held)
    if applied_deposit:
        lines.append((DEPOSITS, applied_deposit, 0))
        lines.append((RECEIVABLE, 0, applied_deposit))
    post_journal(
        conn,
        source_type="Invoice",
        source_id=invoice["id"],
        booking_id=booking["id"],
        description=f"Invoice {invoice_number}",
        user_id=data.get("user_id"),
        lines=lines,
    )

    row = conn.execute(
        "INSERT INTO checkouts (booking_id, room_id, checked_out_by) VALUES (%s, %s, %s) RETURNING id, checked_out_at",
        (booking["id"], booking["room_id"], data.get("user_id")),
    ).fetchone()
    conn.execute("UPDATE bookings SET status = 'Checked Out' WHERE id = %s", (booking["id"],))
    if booking["room_id"]:
        conn.execute("UPDATE rooms SET status = 'Available', cleaning_status = 'Dirty' WHERE id = %s", (booking["room_id"],))
    return {**row, "invoice_number": invoice["invoice_number"], "balance_cents": invoice["balance_cents"]}


def trial_balance(conn: Connection, start: date | None = None, end: date | None = None) -> list[dict]:
    return conn.execute(
        """
        SELECT a.code, a.name, a.account_type,
               COALESCE(SUM(l.debit_cents), 0)  AS debit_cents,
               COALESCE(SUM(l.credit_cents), 0) AS credit_cents,
               COALESCE(SUM(l.debit_cents - l.credit_cents), 0) AS net_cents
          FROM accounts a
          LEFT JOIN journal_lines l ON l.account_code = a.code
          LEFT JOIN journal_entries e ON e.id = l.entry_id
         WHERE (%s::date IS NULL OR e.posted_at >= %s::date)
           AND (%s::date IS NULL OR e.posted_at < (%s::date + 1))
         GROUP BY a.code, a.name, a.account_type
         ORDER BY a.code
        """,
        (start, start, end, end),
    ).fetchall()


def dashboard_stats(conn: Connection, today: date | None = None) -> dict:
    today = today or datetime.now(timezone.utc).date()
    row = conn.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM rooms) AS rooms_total,
          (SELECT COUNT(*) FROM rooms WHERE status = 'Occupied') AS rooms_occupied,
          (SELECT COUNT(*) FROM rooms WHERE status = 'Available') AS rooms_available,
          (SELECT COUNT(*) FROM bookings WHERE arrival_date = %s AND status = 'Reserved') AS arrivals_today,
          (SELECT COUNT(*) FROM bookings WHERE departure_date = %s AND status = 'Checked In') AS departures_today,
          (SELECT COALESCE(SUM(amount_cents), 0) FROM payments
            WHERE status = 'Completed' AND created_at::date = %s) AS revenue_today_cents,
          (SELECT COALESCE(SUM(balance_cents), 0) FROM invoices) AS outstanding_cents
        """,
        (today, today, today),
    ).fetchone()
    total = row["rooms_total"] or 0
    row["occupancy_percent"] = round((row["rooms_occupied"] / total) * 100, 1) if total else 0.0
    return row
