// Management dashboard: read-only view of the desk's Firestore mirror.
// Loads with no backend at all (demo mode) so the layout can be reviewed
// before a project exists.

const cfg = window.HOTEL_CONFIG || {};
const money = (cents) => `${cfg.currency || "UGX"} ${Math.round((cents || 0) / 100).toLocaleString()}`;
const today = () => new Date().toISOString().slice(0, 10);
const dayName = (iso) => new Date(iso + "T00:00:00").toLocaleDateString(undefined, { weekday: "short" });

let db = null, auth = null;

// ── demo data, shaped exactly like the desk's documents ──────────────────────
function demo() {
  const t = today();
  const plus = (n) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);
  return {
    rooms: Array.from({ length: 24 }, (_, i) => ({
      room_number: String(101 + i), status: i % 7 === 0 ? "Under Maintenance" : "Available",
      room_type: i < 8 ? "Standard" : i < 18 ? "Deluxe" : "Suite",
    })),
    bookings: [
      { booking_ref: "BK-1", guest_name: "Amina Kembabazi", room_number: "104", room_type: "Standard",
        arrival_date: plus(-2), departure_date: t, status: "Checked In", rate_cents: 24000000, deposit_cents: 12000000 },
      { booking_ref: "BK-2", guest_name: "Tendo Mukasa", room_number: "112", room_type: "Deluxe",
        arrival_date: plus(-1), departure_date: plus(2), status: "Checked In", rate_cents: 42000000, deposit_cents: 0 },
      { booking_ref: "BK-3", guest_name: "Grace Atim", room_number: "120", room_type: "Suite",
        arrival_date: t, departure_date: plus(3), status: "Confirmed", rate_cents: 56000000, deposit_cents: 20000000 },
      { booking_ref: "BK-4", guest_name: "Peter Okello", room_number: "108", room_type: "Standard",
        arrival_date: t, departure_date: plus(1), status: "Confirmed", rate_cents: 24000000, deposit_cents: 0 },
      { booking_ref: "BK-5", guest_name: "Sarah Nabbosa", room_number: "116", room_type: "Deluxe",
        arrival_date: plus(-4), departure_date: plus(-1), status: "Checked Out", rate_cents: 38000000, deposit_cents: 0 },
    ],
    payments: [
      { receipt_number: "RCPT-1", booking_ref: "BK-1", guest_ref: "G-1", amount_cents: 12000000, method: "Cash", created_at: plus(-2) },
      { receipt_number: "RCPT-2", booking_ref: "BK-3", guest_ref: "G-3", amount_cents: 20000000, method: "MTN Mobile Money", created_at: t },
      { receipt_number: "RCPT-3", booking_ref: "BK-5", guest_ref: "G-5", amount_cents: 38000000, method: "Debit card", created_at: plus(-1) },
      { receipt_number: "RCPT-4", booking_ref: "BK-2", guest_ref: "G-2", amount_cents: 15000000, method: "Cash", created_at: t },
    ],
  };
}

async function loadDemo() {
  return demo();
}

async function loadFirestore(tenant) {
  const { collection, getDocs } = await import("https://www.gstatic.com/firebasejs/10.12.2/firebase-firestore.js");
  const grab = async (name) => (await getDocs(collection(db, `hotels/${tenant}/${name}`)))
    .docs.map((d) => d.data());
  const [rooms, bookings, payments] = await Promise.all([grab("rooms"), grab("bookings"), grab("payments")]);
  return { rooms, bookings, payments };
}

// ── the numbers ─────────────────────────────────────────────────────────────
function summarise({ rooms, bookings, payments }) {
  const t = today();
  const paidBy = {};
  payments.forEach((p) => {
    if ((p.status || "Completed") !== "Completed") return;
    paidBy[p.booking_ref] = (paidBy[p.booking_ref] || 0) + (p.amount_cents || 0);
  });
  const live = bookings.filter((b) => b.status !== "Cancelled");
  const inHouse = live.filter((b) => b.status === "Checked In");
  const arrivals = live.filter((b) => b.arrival_date === t && ["Confirmed", "Reserved"].includes(b.status));
  const departures = inHouse.filter((b) => b.departure_date === t);
  const revenueToday = payments
    .filter((p) => (p.created_at || "").slice(0, 10) === t)
    .reduce((sum, p) => sum + (p.amount_cents || 0), 0);
  const arrears = live
    .filter((b) => b.status === "Checked In" || b.status === "Confirmed")
    .map((b) => ({ ...b, owed: (b.rate_cents || 0) - (paidBy[b.booking_ref] || 0) }))
    .filter((b) => b.owed > 50)
    .sort((a, b) => b.owed - a.owed);

  const days = Array.from({ length: 14 }, (_, i) => {
    const iso = new Date(Date.now() - (13 - i) * 864e5).toISOString().slice(0, 10);
    const total = payments
      .filter((p) => (p.created_at || "").slice(0, 10) === iso)
      .reduce((sum, p) => sum + (p.amount_cents || 0), 0);
    return { iso, total };
  });

  const methods = {};
  payments.filter((p) => (p.created_at || "").slice(0, 10) === t)
    .forEach((p) => { methods[p.method || "Cash"] = (methods[p.method || "Cash"] || 0) + (p.amount_cents || 0); });

  const occupied = rooms.filter((r) => inHouse.some((b) => b.room_number === r.room_number)).length;
  return { rooms, live, inHouse, arrivals, departures, revenueToday, arrears, days, methods, occupied, payments };
}

// ── rendering ───────────────────────────────────────────────────────────────
const el = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function render(d) {
  const occupancy = d.rooms.length ? Math.round((d.occupied / d.rooms.length) * 100) : 0;
  el("kpis").innerHTML = [
    ["Occupancy", `${occupancy}%`, `${d.occupied} of ${d.rooms.length} rooms`],
    ["In house", d.inHouse.length, "guests sleeping tonight"],
    ["Arriving", d.arrivals.length, "expected today"],
    ["Leaving", d.departures.length, "due out today"],
    ["Taken today", money(d.revenueToday), "completed payments"],
    ["Unpaid", money(d.arrears.reduce((s, b) => s + b.owed, 0)), `${d.arrears.length} bookings`],
  ].map(([label, value, note], i) => `
    <article class="kpi ${i === 5 && d.arrears.length ? "alert" : ""}">
      <div class="label">${esc(label)}</div>
      <div class="value">${esc(value)}</div>
      <div class="note">${esc(note)}</div>
    </article>`).join("");

  const peak = Math.max(...d.days.map((x) => x.total), 1);
  el("chart").innerHTML = d.days.map((day) => `
    <div class="bar-col" title="${esc(day.iso)}: ${esc(money(day.total))}">
      <div class="bar" style="height:${Math.max(2, Math.round((day.total / peak) * 130))}px"></div>
      <div class="tick">${esc(dayName(day.iso))}</div>
    </div>`).join("");
  el("revenue-total").textContent = `${money(d.days.reduce((s, x) => s + x.total, 0))} in 14 days`;

  const methodTotal = Object.values(d.methods).reduce((s, v) => s + v, 0) || 1;
  el("methods").innerHTML = Object.entries(d.methods).length
    ? Object.entries(d.methods).sort((a, b) => b[1] - a[1]).map(([name, amount]) => `
      <div class="method">
        <span>${esc(name)}</span><span>${esc(money(amount))}</span>
        <div class="track"><div class="fill" style="width:${Math.round((amount / methodTotal) * 100)}%"></div></div>
      </div>`).join("")
    : `<p class="empty">No payments yet today.</p>`;

  const rows = (list, render) => list.length
    ? list.map(render).join("")
    : `<p class="empty">Nothing here.</p>`;

  el("arrivals-count").textContent = `${d.arrivals.length}`;
  el("arrivals").innerHTML = rows(d.arrivals, (b) => `
    <div class="row"><span class="who">${esc(b.guest_name)}</span><span class="amt">${esc(b.room_number || "unassigned")}</span>
      <span class="meta">${esc(b.room_type || "")} · ${esc(b.booking_ref)}</span></div>`);

  el("departures-count").textContent = `${d.departures.length}`;
  el("departures").innerHTML = rows(d.departures, (b) => `
    <div class="row"><span class="who">${esc(b.guest_name)}</span><span class="amt">${esc(b.room_number || "")}</span>
      <span class="meta">${esc(b.booking_ref)}</span></div>`);

  el("arrears-total").textContent = money(d.arrears.reduce((s, b) => s + b.owed, 0));
  el("arrears").innerHTML = rows(d.arrears.slice(0, 8), (b) => `
    <div class="row"><span class="who">${esc(b.guest_name)}</span>
      <span class="amt owed">${esc(money(b.owed))}</span>
      <span class="meta">room ${esc(b.room_number || "—")} · ${esc(b.status)}</span></div>`);

  el("payments").innerHTML = rows(
    [...d.payments].sort((a, b) => String(b.created_at).localeCompare(String(a.created_at))).slice(0, 8),
    (p) => `<div class="row"><span class="who">${esc(money(p.amount_cents))}</span>
      <span class="amt">${esc(p.method || "")}</span>
      <span class="meta">${esc(p.receipt_number)} · ${esc(p.booking_ref || "")}</span></div>`);

  el("stamp").textContent = `Updated ${new Date().toLocaleTimeString()}`;
}

async function refresh(tenant) {
  const pill = el("mode-pill");
  try {
    const data = db ? await loadFirestore(tenant) : await loadDemo();
    render(summarise(data));
    pill.textContent = db ? "live" : "demo data";
    pill.className = `pill${db ? "" : " warn"}`;
    el("branch-line").textContent = `${cfg.hotelName || "Hotel"} · ${tenant}`;
  } catch (err) {
    pill.textContent = "cannot read";
    pill.className = "pill warn";
    console.error(err);
  }
}

async function boot() {
  const tenants = cfg.tenants && cfg.tenants.length ? cfg.tenants : ["main-hotel"];
  el("branch").innerHTML = tenants.map((t) => `<option value="${esc(t)}">${esc(t)}</option>`).join("");
  el("branch").addEventListener("change", (e) => refresh(e.target.value));
  if (cfg.hotelName) el("hotel-name").textContent = cfg.hotelName;

  if (cfg.firebase && cfg.firebase.projectId) {
    const [{ initializeApp }, authMod, fsMod] = await Promise.all([
      import("https://www.gstatic.com/firebasejs/10.12.2/firebase-app.js"),
      import("https://www.gstatic.com/firebasejs/10.12.2/firebase-auth.js"),
      import("https://www.gstatic.com/firebasejs/10.12.2/firebase-firestore.js"),
    ]);
    const app = initializeApp(cfg.firebase);
    auth = authMod.getAuth(app);
    db = fsMod.getFirestore(app);

    authMod.onAuthStateChanged(auth, (user) => {
      el("login").hidden = !!user;
      el("signout").hidden = !user;
      if (user) refresh(el("branch").value || tenants[0]);
    });
    el("signout").addEventListener("click", () => authMod.signOut(auth));
    el("login").querySelector("form").addEventListener("submit", async (e) => {
      e.preventDefault();
      el("login-error").textContent = "";
      try {
        await authMod.signInWithEmailAndPassword(auth, el("email").value, el("password").value);
      } catch (err) {
        el("login-error").textContent = "That email and password do not match a manager account.";
      }
    });
    return;
  }
  el("login").hidden = true;
  refresh(tenants[0]);
}

window.addEventListener("error", (e) => {
  const pill = document.getElementById("mode-pill");
  if (pill) pill.textContent = "ERR: " + e.message;
});
boot().catch((err) => {
  const pill = document.getElementById("mode-pill");
  if (pill) pill.textContent = "ERR: " + err.message;
});
