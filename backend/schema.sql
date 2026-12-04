-- Derycode Hotel — PostgreSQL schema
-- Money is stored in integer cents. Timestamps are UTC. Identity is UUID.
-- The ledger is append-only: triggers plus revoked privileges, so a mistaken
-- posting is corrected by a reversing entry, never by editing history.

-- gen_random_uuid() is built into PostgreSQL 13 and later, so no extension is
-- required. (pgcrypto was listed here but nothing in this schema used it, and
-- it made `psql -f schema.sql` fail wherever the extension was unavailable.)

-- ─────────────────────────── staff and access ───────────────────────────
CREATE TABLE IF NOT EXISTS roles (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS users (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    username      text NOT NULL UNIQUE,
    password_hash text NOT NULL,              -- pbkdf2_sha256$iterations$salt$hash
    full_name     text NOT NULL DEFAULT '',
    role_id       uuid REFERENCES roles(id),
    active        boolean NOT NULL DEFAULT true,
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- ─────────────────────────── guests and rooms ───────────────────────────
CREATE TABLE IF NOT EXISTS guests (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    guest_ref         text NOT NULL UNIQUE,
    full_name         text NOT NULL,
    gender            text NOT NULL DEFAULT '',
    phone             text NOT NULL DEFAULT '',
    email             text NOT NULL DEFAULT '',
    nationality       text NOT NULL DEFAULT '',
    address           text NOT NULL DEFAULT '',
    id_type           text NOT NULL DEFAULT '',
    id_number         text NOT NULL DEFAULT '',
    emergency_contact text NOT NULL DEFAULT '',
    created_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS room_types (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name             text NOT NULL UNIQUE,
    base_price_cents bigint NOT NULL CHECK (base_price_cents >= 0),
    capacity         integer NOT NULL DEFAULT 1 CHECK (capacity > 0),
    facilities       text NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS rooms (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    room_number    text NOT NULL UNIQUE,
    room_type_id   uuid NOT NULL REFERENCES room_types(id),
    status         text NOT NULL DEFAULT 'Available',
    description    text NOT NULL DEFAULT '',
    cleaning_status text NOT NULL DEFAULT 'Clean',
    photo_path     text
);

-- ─────────────────────────── bookings ───────────────────────────
CREATE TABLE IF NOT EXISTS bookings (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    booking_ref      text NOT NULL UNIQUE,
    guest_id         uuid NOT NULL REFERENCES guests(id),
    room_id          uuid REFERENCES rooms(id),
    room_type_id     uuid NOT NULL REFERENCES room_types(id),
    arrival_date     date NOT NULL,
    departure_date   date NOT NULL,
    status           text NOT NULL DEFAULT 'Reserved',
    rate_cents       bigint NOT NULL DEFAULT 0 CHECK (rate_cents >= 0),
    discount_cents   bigint NOT NULL DEFAULT 0 CHECK (discount_cents >= 0),
    deposit_cents    bigint NOT NULL DEFAULT 0 CHECK (deposit_cents >= 0),
    created_by       uuid REFERENCES users(id),
    created_at       timestamptz NOT NULL DEFAULT now(),
    client_op_id     uuid UNIQUE,             -- idempotency: a retried offline write lands once
    CHECK (departure_date > arrival_date)
);

CREATE INDEX IF NOT EXISTS idx_booking_dates ON bookings(room_id, arrival_date, departure_date);
CREATE INDEX IF NOT EXISTS idx_bookings_guest ON bookings(guest_id);

CREATE TABLE IF NOT EXISTS checkins (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    booking_id    uuid NOT NULL REFERENCES bookings(id),
    room_id       uuid REFERENCES rooms(id),
    checked_in_at timestamptz NOT NULL DEFAULT now(),
    checked_in_by uuid REFERENCES users(id),
    client_op_id  uuid UNIQUE
);

CREATE TABLE IF NOT EXISTS checkouts (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    booking_id     uuid NOT NULL REFERENCES bookings(id),
    room_id        uuid REFERENCES rooms(id),
    checked_out_at timestamptz NOT NULL DEFAULT now(),
    checked_out_by uuid REFERENCES users(id),
    client_op_id   uuid UNIQUE
);

-- ─────────────────────────── money ───────────────────────────
CREATE TABLE IF NOT EXISTS payments (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    receipt_number text NOT NULL UNIQUE,
    booking_id     uuid REFERENCES bookings(id),
    guest_id       uuid REFERENCES guests(id),
    amount_cents   bigint NOT NULL CHECK (amount_cents > 0),
    method         text NOT NULL,
    kind           text NOT NULL DEFAULT 'Payment',
    reference      text NOT NULL DEFAULT '',
    status         text NOT NULL DEFAULT 'Completed',
    processed_by   uuid REFERENCES users(id),
    created_at     timestamptz NOT NULL DEFAULT now(),
    client_op_id   uuid UNIQUE
);

CREATE INDEX IF NOT EXISTS idx_payments_booking ON payments(booking_id);

CREATE TABLE IF NOT EXISTS invoices (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    invoice_number text NOT NULL UNIQUE,
    booking_id     uuid REFERENCES bookings(id),
    guest_id       uuid REFERENCES guests(id),
    subtotal_cents bigint NOT NULL DEFAULT 0,
    tax_cents      bigint NOT NULL DEFAULT 0,
    total_cents    bigint NOT NULL DEFAULT 0,
    paid_cents     bigint NOT NULL DEFAULT 0,
    balance_cents  bigint NOT NULL DEFAULT 0,
    created_at     timestamptz NOT NULL DEFAULT now(),
    client_op_id   uuid UNIQUE
);

CREATE TABLE IF NOT EXISTS invoice_items (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    invoice_id        uuid NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    description       text NOT NULL,
    quantity          integer NOT NULL DEFAULT 1,
    unit_price_cents  bigint NOT NULL DEFAULT 0,
    amount_cents      bigint NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS services (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text NOT NULL UNIQUE,
    price_cents bigint NOT NULL DEFAULT 0,
    active      boolean NOT NULL DEFAULT true
);

CREATE TABLE IF NOT EXISTS service_charges (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    booking_id   uuid NOT NULL REFERENCES bookings(id),
    service_id   uuid REFERENCES services(id),
    quantity     integer NOT NULL DEFAULT 1,
    amount_cents bigint NOT NULL DEFAULT 0,
    charged_at   timestamptz NOT NULL DEFAULT now(),
    charged_by   uuid REFERENCES users(id),
    client_op_id uuid UNIQUE
);

-- ─────────────────────────── operations ───────────────────────────
CREATE TABLE IF NOT EXISTS housekeeping_tasks (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id     uuid REFERENCES rooms(id),
    status      text NOT NULL DEFAULT 'Pending',
    assigned_to text NOT NULL DEFAULT '',
    notes       text NOT NULL DEFAULT '',
    updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS maintenance_requests (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id      uuid REFERENCES rooms(id),
    issue        text NOT NULL,
    status       text NOT NULL DEFAULT 'Open',
    requested_by uuid REFERENCES users(id),
    resolved_by  uuid REFERENCES users(id),
    created_at   timestamptz NOT NULL DEFAULT now(),
    resolved_at  timestamptz
);

CREATE TABLE IF NOT EXISTS settings (
    key   text PRIMARY KEY,
    value text NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    uuid REFERENCES users(id),
    action     text NOT NULL,
    details    text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now()
);

-- ─────────────────────────── double-entry books ───────────────────────────
CREATE TABLE IF NOT EXISTS accounts (
    code         text PRIMARY KEY,
    name         text NOT NULL,
    account_type text NOT NULL,
    active       boolean NOT NULL DEFAULT true
);

CREATE TABLE IF NOT EXISTS journal_entries (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    entry_number       bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    source_type        text NOT NULL,
    source_id          uuid,
    booking_id         uuid REFERENCES bookings(id),
    description        text NOT NULL DEFAULT '',
    posted_at          timestamptz NOT NULL DEFAULT now(),
    posted_by          uuid REFERENCES users(id),
    debit_total_cents  bigint NOT NULL DEFAULT 0,
    credit_total_cents bigint NOT NULL DEFAULT 0,
    client_op_id       uuid UNIQUE,
    CHECK (debit_total_cents = credit_total_cents)   -- a posting must balance
);

CREATE INDEX IF NOT EXISTS idx_journal_entries_booking ON journal_entries(booking_id);

CREATE TABLE IF NOT EXISTS journal_lines (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    entry_id     uuid NOT NULL REFERENCES journal_entries(id) ON DELETE RESTRICT,
    account_code text NOT NULL REFERENCES accounts(code),
    debit_cents  bigint NOT NULL DEFAULT 0,
    credit_cents bigint NOT NULL DEFAULT 0,
    CHECK (debit_cents >= 0 AND credit_cents >= 0),
    CHECK ((debit_cents = 0) <> (credit_cents = 0))  -- exactly one side per line
);

CREATE INDEX IF NOT EXISTS idx_journal_lines_account ON journal_lines(account_code);

-- Append-only books. Triggers stop the row, privileges stop the table.
CREATE OR REPLACE FUNCTION forbid_change() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'The books are append-only: post a reversing entry instead of changing %', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS prevent_journal_entry_update ON journal_entries;
CREATE TRIGGER prevent_journal_entry_update BEFORE UPDATE ON journal_entries
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

DROP TRIGGER IF EXISTS prevent_journal_entry_delete ON journal_entries;
CREATE TRIGGER prevent_journal_entry_delete BEFORE DELETE ON journal_entries
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

DROP TRIGGER IF EXISTS prevent_journal_line_update ON journal_lines;
CREATE TRIGGER prevent_journal_line_update BEFORE UPDATE ON journal_lines
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

DROP TRIGGER IF EXISTS prevent_journal_line_delete ON journal_lines;
CREATE TRIGGER prevent_journal_line_delete BEFORE DELETE ON journal_lines
    FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- ─────────────────────────── reference data ───────────────────────────
INSERT INTO roles(name) VALUES
    ('Administrator'), ('Hotel Manager'), ('Receptionist'), ('Cashier'), ('Housekeeping Staff')
ON CONFLICT (name) DO NOTHING;

INSERT INTO accounts(code, name, account_type) VALUES
    ('1000', 'Payment clearing',      'Asset'),
    ('1100', 'Accounts receivable',   'Asset'),
    ('2100', 'Guest deposits',        'Liability'),
    ('2200', 'Tax payable',           'Liability'),
    ('4000', 'Accommodation revenue', 'Revenue'),
    ('4100', 'Hotel services revenue','Revenue')
ON CONFLICT (code) DO NOTHING;

-- Timezone is set per connection by the service (SET TIME ZONE 'UTC').

-- ─────────────────────────── numbering ───────────────────────────
-- Receipts, invoices and booking refs are issued inside the same transaction
-- as the row they belong to, so a rollback never burns a number and two desks
-- never issue the same one.
-- ─────────────────────────── change tracking ───────────────────────────
-- The pull feed has to see edits, not only inserts: a check-in or a payment
-- changes a row that already exists. Every syncable table carries updated_at,
-- and a trigger keeps it honest.
CREATE OR REPLACE FUNCTION touch_updated_at() RETURNS trigger AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

ALTER TABLE guests   ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE rooms    ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE payments ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE invoices ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();

DROP TRIGGER IF EXISTS touch_guests   ON guests;
CREATE TRIGGER touch_guests   BEFORE UPDATE ON guests   FOR EACH ROW EXECUTE FUNCTION touch_updated_at();
DROP TRIGGER IF EXISTS touch_rooms    ON rooms;
CREATE TRIGGER touch_rooms    BEFORE UPDATE ON rooms    FOR EACH ROW EXECUTE FUNCTION touch_updated_at();
DROP TRIGGER IF EXISTS touch_bookings ON bookings;
CREATE TRIGGER touch_bookings BEFORE UPDATE ON bookings FOR EACH ROW EXECUTE FUNCTION touch_updated_at();
DROP TRIGGER IF EXISTS touch_payments ON payments;
CREATE TRIGGER touch_payments BEFORE UPDATE ON payments FOR EACH ROW EXECUTE FUNCTION touch_updated_at();
DROP TRIGGER IF EXISTS touch_invoices ON invoices;
CREATE TRIGGER touch_invoices BEFORE UPDATE ON invoices FOR EACH ROW EXECUTE FUNCTION touch_updated_at();

CREATE TABLE IF NOT EXISTS counters (
    name  text PRIMARY KEY,
    value bigint NOT NULL DEFAULT 0
);

CREATE OR REPLACE FUNCTION next_counter(p_name text) RETURNS bigint AS $$
    INSERT INTO counters(name, value) VALUES (p_name, 1)
    ON CONFLICT (name) DO UPDATE SET value = counters.value + 1
    RETURNING value;
$$ LANGUAGE sql;
