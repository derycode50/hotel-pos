// Derycode Hotel: the real system. Data lives in Postgres (Supabase), not in the browser.
const CFG = window.HOTEL_SB || {};
const SCHEMA = "hotel";
const LS = "dery.hotel.session";

let session = JSON.parse(localStorage.getItem(LS) || "null");
let state = { rooms: [], bookings: [], guests: [], payments: [], settings: {} };
let view = "desk";

const $ = (id) => document.getElementById(id);
const money = (n) => `${state.settings.currency || "UGX"} ${Number(n || 0).toLocaleString()}`;
const today = () => new Date().toISOString().slice(0, 10);
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function headers(extra = {}) {
  const h = { apikey: CFG.key, "Accept-Profile": SCHEMA, "Content-Type": "application/json", ...extra };
  if (session && session.access_token) h.Authorization = `Bearer ${session.access_token}`;
  return h;
}

async function refreshSession() {
  if (!session || !session.refresh_token) return false;
  const res = await fetch(`${CFG.url}/auth/v1/token?grant_type=refresh_token`, {
    method: "POST",
    headers: { apikey: CFG.key, "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: session.refresh_token }),
  });
  if (!res.ok) return false;
  session = await res.json();
  localStorage.setItem(LS, JSON.stringify(session));
  return true;
}

async function api(path, opts = {}, retried = false) {
  const res = await fetch(`${CFG.url}/rest/v1/${path}`, {
    method: opts.method || "GET",
    headers: headers(opts.headers),
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (res.status === 401 && !retried) {
    if (await refreshSession()) return api(path, opts, true);
    signOut();
    throw new Error("Session expired, sign in again.");
  }
  if (!res.ok) {
    const text = await res.text();
    let msg = text;
    try { const j = JSON.parse(text); msg = j.message || j.hint || text; } catch (e) {}
    throw new Error(msg || `Request failed (${res.status})`);
  }
  const text = await res.text();
  return text ? JSON.parse(text) : null;
}

async function login(email, password) {
  const res = await fetch(`${CFG.url}/auth/v1/token?grant_type=password`, {
    method: "POST",
    headers: { apikey: CFG.key, "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error_description || body.msg || "Sign in failed.");
  session = body;
  localStorage.setItem(LS, JSON.stringify(session));
}

function signOut() {
  session = null;
  localStorage.removeItem(LS);
  $("app").hidden = true;
  $("login").hidden = false;
}

async function load() {
  const [rooms, bookings, guests, payments, settings] = await Promise.all([
    api("rooms?select=id,room_number,status,cleaning_status,notes,room_type_id,room_types(name,base_rate)&order=room_number"),
    api("bookings?select=id,booking_ref,guest_id,room_id,arrival_date,departure_date,status,rate,deposit,created_at,guests(full_name,phone),rooms(room_number)&order=id.desc&limit=500"),
    api("guests?select=id,guest_ref,full_name,phone,email,nationality,id_number,created_at&order=id.desc&limit=500"),
    api("payments?select=id,receipt_number,booking_id,guest_id,amount,method,kind,status,created_at,bookings(booking_ref),guests(full_name)&order=id.desc&limit=500"),
    api("settings?select=key,value"),
  ]);
  state = { rooms: rooms || [], bookings: bookings || [], guests: guests || [], payments: payments || [], settings: {} };
  (settings || []).forEach((r) => { state.settings[r.key] = r.value; });
  $("hotel-name").textContent = state.settings.hotel_name || "Derycode Hotel";
  $("sync-pill").textContent = "live";
  $("sync-pill").classList.add("live");
  render();
}

const paidFor = (bookingId) =>
  state.payments.filter((p) => p.booking_id === bookingId && p.status === "Completed")
    .reduce((sum, p) => sum + Number(p.amount || 0), 0);

const inHouse = () => state.bookings.filter((b) => b.status === "Checked In");
const balanceOf = (b) => Number(b.rate || 0) - paidFor(b.id);

function stats() {
  const t = today();
  const booked = state.bookings.filter((b) => b.status !== "Cancelled");
  const revenueToday = state.payments
    .filter((p) => p.status === "Completed" && (p.created_at || "").slice(0, 10) === t)
    .reduce((s, p) => s + Number(p.amount || 0), 0);
  const outstanding = booked.filter((b) => b.status !== "Checked Out").reduce((s, b) => s + Math.max(0, balanceOf(b)), 0);
  return {
    rooms: state.rooms.length,
    occupied: inHouse().length,
    arrivals: state.bookings.filter((b) => b.status === "Confirmed" && b.arrival_date === t).length,
    departures: state.bookings.filter((b) => b.status === "Checked In" && b.departure_date === t).length,
    revenueToday,
    outstanding,
    guests: state.guests.length,
    dirty: state.rooms.filter((r) => r.cleaning_status === "Dirty" || r.status === "Dirty").length,
  };
}

function render() {
  if (view === "desk") renderDesk();
  if (view === "bookings") renderBookings();
  if (view === "guests") renderGuests();
  if (view === "payments") renderPayments();
  if (view === "reports") renderReports();
}

function renderDesk() {
  const s = stats();
  const occupancy = s.rooms ? Math.round((s.occupied / s.rooms) * 100) : 0;
  $("kpis").innerHTML = [
    ["Rooms", s.rooms], ["Occupied", `${s.occupied} (${occupancy}%)`], ["Arrivals today", s.arrivals],
    ["Departures today", s.departures], ["Cash today", money(s.revenueToday)], ["Outstanding", money(s.outstanding)],
  ].map(([k, v]) => `<div class="kpi"><span>${k}</span><strong>${esc(v)}</strong></div>`).join("");

  $("rack").innerHTML = state.rooms.map((r) => {
    const stay = state.bookings.find((b) => b.room_id === r.id && b.status === "Checked In");
    const next = state.bookings
      .filter((b) => b.room_id === r.id && b.status === "Confirmed" && b.arrival_date >= today())
      .sort((a, b) => a.arrival_date.localeCompare(b.arrival_date))[0];
    const cls = r.status === "Under Maintenance" ? "maint" : stay ? "inhouse" : (r.cleaning_status === "Dirty" ? "dirty" : "ready");
    const label = r.status === "Under Maintenance" ? "Maintenance" : stay ? "In house" : (r.cleaning_status === "Dirty" ? "Dirty" : "Ready");
    return `<div class="tile ${cls}">
      <div class="tile-top"><strong>${esc(r.room_number)}</strong><span class="tag">${label}</span></div>
      <p class="muted">${esc(r.room_types ? r.room_types.name : "")}</p>
      ${stay ? `<p>${esc(stay.guests ? stay.guests.full_name : "")}</p><p class="muted">out ${esc(stay.departure_date)}</p>` : ""}
      ${!stay && next ? `<p class="muted">next ${esc(next.arrival_date)}</p>` : ""}
      <div class="tile-actions">
        ${stay ? `<button class="mini" data-act="checkout" data-id="${stay.id}">Check out</button>`
               : `<button class="mini" data-act="checkin" data-id="${r.id}">Check in</button>`}
        <button class="mini ghost" data-act="pay" data-id="${r.id}">Payment</button>
      </div>
    </div>`;
  }).join("") || `<p class="muted">No rooms yet. Add your first room.</p>`;
}

function renderBookings() {
  const rows = state.bookings.map((b) => `<tr>
    <td>${esc(b.booking_ref)}</td>
    <td>${esc(b.guests ? b.guests.full_name : "")}</td>
    <td>${esc(b.rooms ? b.rooms.room_number : "-")}</td>
    <td>${esc(b.arrival_date)} → ${esc(b.departure_date)}</td>
    <td><span class="status ${b.status.replace(/\s+/g, "").toLowerCase()}">${esc(b.status)}</span></td>
    <td class="num">${money(b.rate)}</td>
    <td class="num">${money(balanceOf(b))}</td>
    <td>${b.status === "Confirmed" ? `<button class="mini" data-act="checkin-booking" data-id="${b.id}">Check in</button>` : ""}
        ${b.status === "Checked In" ? `<button class="mini" data-act="checkout" data-id="${b.id}">Check out</button>` : ""}</td>
  </tr>`).join("");
  $("tbl-bookings").innerHTML = `<thead><tr><th>Ref</th><th>Guest</th><th>Room</th><th>Stay</th><th>Status</th><th class="num">Rate</th><th class="num">Balance</th><th></th></tr></thead><tbody>${rows || `<tr><td colspan="8" class="muted">No bookings yet.</td></tr>`}</tbody>`;
}

function renderGuests() {
  const rows = state.guests.map((g) => `<tr>
    <td>${esc(g.full_name)}</td><td>${esc(g.phone || "")}</td><td>${esc(g.email || "")}</td>
    <td>${esc(g.nationality || "")}</td><td>${esc(g.id_number || "")}</td>
    <td class="muted">${esc((g.created_at || "").slice(0, 10))}</td></tr>`).join("");
  $("tbl-guests").innerHTML = `<thead><tr><th>Name</th><th>Phone</th><th>Email</th><th>Nationality</th><th>ID</th><th>Added</th></tr></thead><tbody>${rows || `<tr><td colspan="6" class="muted">No guests yet.</td></tr>`}</tbody>`;
}

function renderPayments() {
  const rows = state.payments.map((p) => `<tr>
    <td>${esc(p.receipt_number)}</td>
    <td>${esc(p.guests ? p.guests.full_name : "")}</td>
    <td>${esc(p.bookings ? p.bookings.booking_ref : "-")}</td>
    <td>${esc(p.kind)}</td><td>${esc(p.method)}</td>
    <td class="num">${money(p.amount)}</td>
    <td class="muted">${esc((p.created_at || "").slice(0, 16).replace("T", " "))}</td></tr>`).join("");
  $("tbl-payments").innerHTML = `<thead><tr><th>Receipt</th><th>Guest</th><th>Booking</th><th>Type</th><th>Method</th><th class="num">Amount</th><th>When</th></tr></thead><tbody>${rows || `<tr><td colspan="7" class="muted">No payments yet.</td></tr>`}</tbody>`;
}

function renderReports() {
  const s = stats();
  const occupancy = s.rooms ? Math.round((s.occupied / s.rooms) * 100) : 0;
  $("report-kpis").innerHTML = [
    ["Occupancy today", `${occupancy}%`], ["Rooms in house", `${s.occupied} of ${s.rooms}`],
    ["Cash taken today", money(s.revenueToday)], ["Outstanding balances", money(s.outstanding)],
    ["Registered guests", s.guests], ["Rooms to clean", s.dirty],
  ].map(([k, v]) => `<div class="kpi"><span>${k}</span><strong>${esc(v)}</strong></div>`).join("");

  const days = [];
  for (let i = 13; i >= 0; i--) {
    const d = new Date(Date.now() - i * 864e5).toISOString().slice(0, 10);
    const total = state.payments.filter((p) => p.status === "Completed" && (p.created_at || "").slice(0, 10) === d)
      .reduce((sum, p) => sum + Number(p.amount || 0), 0);
    days.push({ d, total });
  }
  const max = Math.max(1, ...days.map((x) => x.total));
  $("chart").innerHTML = days.map((x) => `<div class="bar-wrap" title="${x.d}: ${money(x.total)}">
    <div class="bar" style="height:${Math.round((x.total / max) * 100)}%"></div>
    <span>${x.d.slice(8)}</span></div>`).join("");
}

// ── modal ────────────────────────────────────────────────────────────────────
let onSave = null;
function openModal(title, fields, save) {
  $("modal-title").textContent = title;
  $("modal-body").innerHTML = fields.map((f) => {
    const common = `id="f-${f.name}" name="${f.name}" ${f.required ? "required" : ""}`;
    if (f.type === "select") {
      return `<label>${f.label}<select ${common}>${f.options.map((o) => `<option value="${esc(o.value)}" ${o.selected ? "selected" : ""}>${esc(o.label)}</option>`).join("")}</select></label>`;
    }
    return `<label>${f.label}<input ${common} type="${f.type || "text"}" value="${esc(f.value ?? "")}" ${f.step ? `step="${f.step}"` : ""}></label>`;
  }).join("");
  $("modal-error").textContent = "";
  $("modal").hidden = false;
  onSave = save;
  const first = $("modal-body").querySelector("input,select");
  if (first) first.focus();
}

function closeModal() { $("modal").hidden = true; onSave = null; }

async function guard(fn) {
  try { $("modal-error").textContent = ""; await fn(); }
  catch (e) { $("modal-error").textContent = e.message; }
}

function formData() {
  const out = {};
  $("modal-body").querySelectorAll("input,select").forEach((el) => { out[el.name] = el.value; });
  return out;
}

const ref = (prefix) => `${prefix}-${new Date().toISOString().replace(/\D/g, "").slice(0, 14)}-${Math.floor(Math.random() * 900 + 100)}`;

// ── actions ──────────────────────────────────────────────────────────────────
function newBooking() {
  if (!state.guests.length) return openModal("Add a guest first", [], () => {});
  openModal("New booking", [
    { name: "guest_id", label: "Guest", type: "select", required: true, options: state.guests.map((g) => ({ value: g.id, label: `${g.full_name}${g.phone ? " · " + g.phone : ""}` })) },
    { name: "room_id", label: "Room", type: "select", required: true, options: state.rooms.map((r) => ({ value: r.id, label: `${r.room_number} · ${r.room_types ? r.room_types.name : ""}` })) },
    { name: "arrival_date", label: "Arrival", type: "date", required: true, value: today() },
    { name: "departure_date", label: "Departure", type: "date", required: true, value: new Date(Date.now() + 864e5).toISOString().slice(0, 10) },
    { name: "rate", label: "Rate", type: "number", step: "1000", required: true, value: 180000 },
    { name: "deposit", label: "Deposit taken", type: "number", step: "1000", value: 0 },
  ], async () => {
    const f = formData();
    if (f.departure_date <= f.arrival_date) throw new Error("Departure must be after arrival.");
    const clash = state.bookings.find((b) => String(b.room_id) === String(f.room_id) && !["Cancelled", "Checked Out"].includes(b.status)
      && f.arrival_date < b.departure_date && f.departure_date > b.arrival_date);
    if (clash) throw new Error(`Room is already booked ${clash.arrival_date} to ${clash.departure_date}.`);
    const [booking] = await api("bookings?select=id,booking_ref", {
      method: "POST", headers: { Prefer: "return=representation" },
      body: { booking_ref: ref("BK"), guest_id: Number(f.guest_id), room_id: Number(f.room_id), arrival_date: f.arrival_date, departure_date: f.departure_date, rate: Number(f.rate), deposit: Number(f.deposit || 0), status: "Confirmed" },
    });
    if (Number(f.deposit) > 0) {
      await api("payments", { method: "POST", body: { receipt_number: ref("RCPT"), booking_id: booking.id, guest_id: Number(f.guest_id), amount: Number(f.deposit), method: "Cash", kind: "Deposit", status: "Completed", processed_by: session.user.email } });
    }
    closeModal(); await load();
  });
}

async function checkIn(bookingId) {
  const b = state.bookings.find((x) => x.id === bookingId);
  if (!b) return;
  await api(`bookings?id=eq.${bookingId}`, { method: "PATCH", body: { status: "Checked In" } });
  if (b.room_id) await api(`rooms?id=eq.${b.room_id}`, { method: "PATCH", body: { status: "Occupied" } });
  await load();
}

async function checkOut(bookingId) {
  const b = state.bookings.find((x) => x.id === bookingId);
  if (!b) return;
  const balance = balanceOf(b);
  openModal(`Check out ${b.guests ? b.guests.full_name : "guest"}`, [
    { name: "amount", label: `Final payment (balance ${money(balance)})`, type: "number", step: "1000", value: balance > 0 ? balance : 0 },
    { name: "method", label: "Method", type: "select", options: ["Cash", "MTN Mobile Money", "Airtel Money", "Bank transfer", "Debit card", "Credit card"].map((m) => ({ value: m, label: m })) },
  ], async () => {
    const f = formData();
    const amount = Number(f.amount || 0);
    if (amount > 0) {
      await api("payments", { method: "POST", body: { receipt_number: ref("RCPT"), booking_id: b.id, guest_id: b.guest_id, amount, method: f.method, kind: "Checkout", status: "Completed", processed_by: session.user.email } });
    }
    await api(`bookings?id=eq.${b.id}`, { method: "PATCH", body: { status: "Checked Out" } });
    if (b.room_id) await api(`rooms?id=eq.${b.room_id}`, { method: "PATCH", body: { status: "Dirty", cleaning_status: "Dirty" } });
    closeModal(); await load();
  });
}

function recordPayment(roomId) {
  const open = state.bookings.filter((b) => !["Cancelled", "Checked Out"].includes(b.status) && (!roomId || String(b.room_id) === String(roomId)));
  if (!open.length) return openModal("No open booking", [], () => {});
  openModal("Record payment", [
    { name: "booking_id", label: "Booking", type: "select", required: true, options: open.map((b) => ({ value: b.id, label: `${b.booking_ref} · ${b.guests ? b.guests.full_name : ""} · balance ${money(balanceOf(b))}` })) },
    { name: "amount", label: "Amount", type: "number", step: "1000", required: true, value: 0 },
    { name: "method", label: "Method", type: "select", options: ["Cash", "MTN Mobile Money", "Airtel Money", "Bank transfer", "Debit card", "Credit card"].map((m) => ({ value: m, label: m })) },
    { name: "kind", label: "Type", type: "select", options: [{ value: "Payment", label: "Payment" }, { value: "Deposit", label: "Deposit" }, { value: "Checkout", label: "Checkout" }] },
  ], async () => {
    const f = formData();
    const b = state.bookings.find((x) => String(x.id) === String(f.booking_id));
    if (Number(f.amount) <= 0) throw new Error("Enter an amount.");
    await api("payments", { method: "POST", body: { receipt_number: ref("RCPT"), booking_id: b.id, guest_id: b.guest_id, amount: Number(f.amount), method: f.method, kind: f.kind, status: "Completed", processed_by: session.user.email } });
    closeModal(); await load();
  });
}

function newGuest() {
  openModal("Add guest", [
    { name: "full_name", label: "Full name", required: true },
    { name: "phone", label: "Phone" },
    { name: "email", label: "Email", type: "email" },
    { name: "nationality", label: "Nationality", value: "Ugandan" },
    { name: "id_number", label: "ID or passport number" },
  ], async () => {
    const f = formData();
    await api("guests", { method: "POST", body: { guest_ref: ref("G"), ...f } });
    closeModal(); await load();
  });
}

function newRoom() {
  const types = [...new Set(state.rooms.map((r) => r.room_types && r.room_types.name).filter(Boolean))];
  openModal("Add room", [
    { name: "room_number", label: "Room number", required: true },
    { name: "type", label: "Room type", type: "select", options: (types.length ? types : ["Standard", "Deluxe", "Suite"]).map((t) => ({ value: t, label: t })) },
    { name: "status", label: "Status", type: "select", options: ["Available", "Under Maintenance"].map((s) => ({ value: s, label: s })) },
  ], async () => {
    const f = formData();
    const existing = state.rooms.find((r) => r.room_types && r.room_types.name === f.type);
    let typeId = existing ? existing.room_type_id : null;
    if (!typeId) {
      const [t] = await api("room_types?select=id", { method: "POST", headers: { Prefer: "return=representation" }, body: { name: f.type, base_rate: 180000 } });
      typeId = t.id;
    }
    await api("rooms", { method: "POST", body: { room_number: f.room_number, room_type_id: typeId, status: f.status, cleaning_status: "Ready" } });
    closeModal(); await load();
  });
}

// ── wiring ───────────────────────────────────────────────────────────────────
document.addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-act]");
  if (!btn) return;
  const id = Number(btn.dataset.id);
  try {
    if (btn.dataset.act === "checkin") {
      const b = state.bookings.find((x) => x.room_id === id && x.status === "Confirmed");
      if (b) await checkIn(b.id); else alert("No confirmed booking for this room.");
    }
    if (btn.dataset.act === "checkin-booking") await checkIn(id);
    if (btn.dataset.act === "checkout") await checkOut(id);
    if (btn.dataset.act === "pay") recordPayment(id);
  } catch (err) { alert(err.message); }
});

$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("login-error").textContent = "";
  try {
    await login($("email").value.trim(), $("password").value);
    await start();
  } catch (err) { $("login-error").textContent = err.message; }
});

$("signout").addEventListener("click", signOut);
$("modal-cancel").addEventListener("click", closeModal);
$("modal-form").addEventListener("submit", (e) => { e.preventDefault(); if (onSave) guard(onSave); });
$("btn-new-booking").addEventListener("click", newBooking);
$("btn-new-booking-2").addEventListener("click", newBooking);
$("btn-new-guest").addEventListener("click", newGuest);
$("btn-new-room").addEventListener("click", newRoom);
$("btn-new-payment").addEventListener("click", () => recordPayment(null));

document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => {
  view = t.dataset.view;
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
  document.querySelectorAll(".view").forEach((v) => { v.hidden = v.id !== `view-${view}`; });
  render();
}));

async function start() {
  $("login").hidden = true;
  $("app").hidden = false;
  $("who").textContent = session.user ? session.user.email : "";
  await load();
}

(async function boot() {
  if (!session || !session.access_token) return;
  if (session.expires_at && Date.now() / 1000 > session.expires_at - 60) {
    if (!(await refreshSession())) return signOut();
  }
  try { await start(); } catch (e) { $("login-error").textContent = e.message; signOut(); }
})();
