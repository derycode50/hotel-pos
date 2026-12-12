// Derycode Hotel · Restaurant and bar, shared by the front desk, manager and
// directors consoles. Loaded after system.js and uses its api(), state,
// money(), esc(), ref(), session, canManage() and isCeo().
(function () {
  const st = () => window.__pos || (window.__pos = {
    cats: [], menu: [], tabs: [], lines: [],
    ready: false, sel: { outlet: "restaurant", tabs: {} }, notice: "",
  });

  const M = (n) => (typeof money === "function" ? money(n) : "UGX " + Number(n || 0).toLocaleString());
  const day = (d) => new Date(d).toISOString().slice(0, 10);
  const today = () => day(Date.now());
  const lineTotal = (l) => Number(l.qty || 0) * Number(l.unit_price || 0);
  const tabTotal = (id) => st().lines.filter((l) => l.tab_id === id).reduce((a, l) => a + lineTotal(l), 0);
  const openTabs = () => st().tabs.filter((t) => t.status === "Open");
  const isManager = () => (typeof canManage === "function" ? canManage() : false);

  // The restaurant and the bar are separate tills on separate tabs, so each
  // keeps its own selected bill. Rooms live on Room management, not here.
  const cur = (o) => st().sel.tabs[o || st().sel.outlet] || null;
  const setCur = (id, o) => { st().sel.tabs[o || st().sel.outlet] = id || null; };

  async function load() {
    const s = st();
    const [cats, menu, tabs, lines] = await Promise.all([
      api("menu_categories?select=*&order=sort_order").catch(() => null),
      api("menu_items?select=*&order=name").catch(() => null),
      api("pos_tabs?select=*&order=opened_at.desc&limit=300").catch(() => null),
      api("pos_tab_items?select=*&order=created_at").catch(() => null),
    ]);
    s.cats = cats || [];
    s.menu = menu || [];
    s.tabs = tabs || [];
    s.lines = lines || [];
    s.ready = Boolean(cats && menu && tabs && lines);
    s.notice = s.ready
      ? ""
      : "The restaurant and bar tables are not in this database yet. Run sql/003_restaurant_bar.sql in the Supabase SQL editor once, then reload this page. The hotel side keeps working meanwhile.";
    Object.keys(s.sel.tabs).forEach((o) => {
      const id = s.sel.tabs[o];
      if (id && !s.tabs.some((t) => t.id === id && t.status === "Open")) s.sel.tabs[o] = null;
    });
  }

  // Money taken today by outlet, read from the one payments ledger.
  function todayBy(kind) {
    const t = today();
    return (state.payments || [])
      .filter((p) => p.status === "Completed" && p.kind === kind && (p.created_at || "").slice(0, 10) === t)
      .reduce((a, p) => a + Number(p.amount || 0), 0);
  }

  // Two tiles for the manager and directors dashboards.
  function kpis() {
    const s = st();
    if (!s.ready) return [];
    return [
      ["Restaurant today", M(todayBy("Restaurant"))],
      ["Bar today", M(todayBy("Bar"))],
      ["Open bills", M(openTabs().reduce((a, t) => a + tabTotal(t.id), 0))],
    ];
  }

  async function openTab() {
    const s = st();
    const table = (document.getElementById("pos-table-" + outlet) || document.getElementById("pos-table") || {}).value || "";
    const outlet = s.sel.outlet;
    const me = (state.me && state.me.id) || null;
    const [row] = await api("pos_tabs?select=*", {
      method: "POST",
      headers: { Prefer: "return=representation" },
      body: {
        tab_ref: (typeof ref === "function" ? ref(outlet === "bar" ? "BAR" : "REST") : String(Date.now())),
        outlet, table_no: table || null, opened_by: me, status: "Open",
      },
    });
    setCur(row.id, outlet);
    await load();
    render();
  }

  async function addItem(itemId) {
    const s = st();
    if (!cur()) throw new Error("Open a bill first, or tap one from the list.");
    const item = s.menu.find((m) => m.id === itemId);
    if (!item) return;
    const existing = s.lines.find((l) => l.tab_id === cur() && l.item_id === itemId);
    if (existing) {
      await api(`pos_tab_items?id=eq.${existing.id}`, { method: "PATCH", body: { qty: Number(existing.qty) + 1 } });
    } else {
      await api("pos_tab_items", {
        method: "POST",
        body: { tab_id: cur(), item_id: item.id, name: item.name, qty: 1, unit_price: Number(item.price) },
      });
    }
    await load();
    render();
  }

  async function removeLine(id) {
    await api(`pos_tab_items?id=eq.${id}`, { method: "DELETE" });
    await load();
    render();
  }

  async function settle() {
    const s = st();
    const tab = s.tabs.find((t) => t.id === cur());
    if (!tab) throw new Error("Pick a bill to settle.");
    const lines = s.lines.filter((l) => l.tab_id === tab.id);
    if (!lines.length) throw new Error("Nothing on this bill yet.");
    const total = lines.reduce((a, l) => a + lineTotal(l), 0);
    const method = (document.getElementById("pos-method-" + tab.outlet) || document.getElementById("pos-method") || {}).value || "Cash";
    await api("payments", {
      method: "POST",
      body: {
        receipt_number: (typeof ref === "function" ? ref(tab.outlet === "bar" ? "BAR" : "REST") : String(Date.now())),
        guest_id: tab.guest_id || null,
        amount: total,
        method,
        kind: tab.outlet === "bar" ? "Bar" : "Restaurant",
        status: "Completed",
        processed_by: (session && session.user ? session.user.email : null),
        tab_id: tab.id,
      },
    });
    await api(`pos_tabs?id=eq.${tab.id}`, { method: "PATCH", body: { status: "Closed", closed_at: new Date().toISOString() } });
    setCur(null);
    await load();
    render();
  }

  async function voidTab() {
    const s = st();
    const tab = s.tabs.find((t) => t.id === cur());
    if (!tab) return;
    if (!confirm(`Void ${tab.tab_ref}? No money is recorded and the bill disappears from the open list.`)) return;
    await api(`pos_tabs?id=eq.${tab.id}`, { method: "PATCH", body: { status: "Void", closed_at: new Date().toISOString() } });
    setCur(null);
    await load();
    render();
  }

  function menuModal(outlet) {
    if (typeof openModal !== "function") return;
    const sell = outlet === "bar" ? "bar" : "restaurant";
    openModal("Add a menu item", [
      { name: "name", label: "Item", required: true },
      { name: "price", label: "Price", type: "number", step: "500", required: true, value: 0 },
      { name: "outlet", label: "Sold in", type: "select", options: [{ value: "restaurant", label: "Restaurant", selected: sell === "restaurant" }, { value: "bar", label: "Bar", selected: sell === "bar" }] },
      { name: "category", label: "Category" },
    ], async () => {
      const f = (typeof formData === "function") ? formData() : {};
      if (!f.name) throw new Error("Give the item a name.");
      let categoryId = null;
      if (f.category) {
        const found = st().cats.find((c) => c.name.toLowerCase() === String(f.category).toLowerCase());
        if (found) categoryId = found.id;
        else {
          const [c] = await api("menu_categories?select=*", { method: "POST", headers: { Prefer: "return=representation" }, body: { name: f.category, outlet: f.outlet } });
          categoryId = c.id;
        }
      }
      await api("menu_items", { method: "POST", body: { name: f.name, price: Number(f.price), outlet: f.outlet, category_id: categoryId, active: true } });
      if (typeof closeModal === "function") closeModal();
      await load();
      render();
    });
  }

  function render(forced) {
    const s = st();
    const outlet = forced === "bar" || forced === "restaurant" ? forced : s.sel.outlet;
    s.sel.outlet = outlet;
    const body = document.getElementById("pos-body-" + outlet) || document.getElementById("pos-body");
    if (!body) return;
    const tools = document.getElementById("pos-tools-" + outlet) || document.getElementById("pos-tools");

    if (!s.ready) {
      if (tools) tools.innerHTML = "";
      body.innerHTML = `<div class="notice">
        <strong>Restaurant and bar are not switched on yet</strong>
        <p style="margin:0 0 6px">${esc(s.notice)}</p>
        <p style="margin:0" class="sub">The room rack, bookings, payments and reports are unaffected.</p>
      </div>`;
      return;
    }

    const menu = s.menu.filter((m) => m.outlet === outlet && m.active !== false);
    const tabs = openTabs().filter((t) => t.outlet === outlet);
    const sel = s.tabs.find((t) => t.id === cur(outlet) && t.status === "Open") || null;
    const lines = sel ? s.lines.filter((l) => l.tab_id === sel.id) : [];
    const total = lines.reduce((a, l) => a + lineTotal(l), 0);
    const label = outlet === "bar" ? "Bar" : "Restaurant";

    if (tools) {
      tools.innerHTML = `
        <label class="sub" style="display:flex;align-items:center;gap:8px">Table
          <input id="pos-table-${outlet}" placeholder="e.g. 4" style="width:104px">
        </label>
        <button class="primary" data-pos="open">Open a ${label.toLowerCase()} bill</button>
        ${isManager() ? `<button class="ghost" data-pos="menu">Add menu item</button>` : ""}`;
    }

    const kpi = [
      ["Open bills", String(tabs.length)],
      ["Open value", M(tabs.reduce((a, t) => a + tabTotal(t.id), 0))],
      [`${label} today`, M(todayBy(label))],
    ].map(([k, v]) => `<div class="kpi"><span>${k}</span><strong>${esc(v)}</strong></div>`).join("");

    const tabChips = tabs.length
      ? tabs.map((t) => `<button class="tab-chip ${sel && sel.id === t.id ? "on" : ""}" data-pos="select" data-id="${t.id}">
          <span><span class="ref">${esc(t.tab_ref)}</span><br><span class="meta">${esc(t.table_no ? "Table " + t.table_no : "No table")} · ${new Date(t.opened_at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}</span></span>
          <span class="val">${M(tabTotal(t.id))}</span>
        </button>`).join("")
      : `<div class="empty"><strong>No open bills</strong>Open one to start selling.</div>`;

    const billLines = lines.length
      ? lines.map((l) => `<div class="bill-line">
          <span><span class="nm">${esc(l.name)}</span><br><span class="qt">${Number(l.qty)} × ${M(l.unit_price)}</span></span>
          <span class="am">${M(lineTotal(l))}</span>
          <button data-pos="del" data-id="${l.id}" title="Remove line">Remove</button>
        </div>`).join("")
      : `<div class="empty"><strong>${sel ? "Nothing on this bill yet" : "No bill selected"}</strong>${sel ? "Tap a menu item to add it." : "Pick a bill on the left, or open a new one."}</div>`;

    const menuCards = menu.length
      ? menu.map((m) => `<button class="menu-item ${m.outlet === "bar" ? "bar" : ""}" data-pos="add" data-id="${m.id}">
          <strong>${esc(m.name)}</strong><span>${M(m.price)}</span>
        </button>`).join("")
      : `<div class="empty"><strong>No items yet</strong>${isManager() ? "Use Add menu item to build this menu." : "Ask the manager to add items."}</div>`;

    body.innerHTML = `
      <div class="kpis">${kpi}</div>
      <div class="pos-grid" style="margin-top:14px">
        <div class="pos-panel">
          <header><h3>${label} menu</h3><span class="sub">${menu.length} item${menu.length === 1 ? "" : "s"}</span></header>
          <div class="body"><div class="menu-grid">${menuCards}</div></div>
        </div>
        <div class="pos-panel">
          <header><h3>${sel ? esc(sel.tab_ref) : "Open bills"}</h3>
            <span class="sub">${tabs.length} open</span></header>
          <div class="body">
            ${sel ? `
              <div style="margin-bottom:6px"><span class="tag">${esc(sel.table_no ? "Table " + sel.table_no : "No table")}</span></div>
              ${billLines}
              <div class="bill-total"><span>Total</span><strong>${M(total)}</strong></div>
              <div style="display:grid;gap:8px;margin-top:12px">
                <select id="pos-method-${outlet}">${["Cash", "MTN Mobile Money", "Airtel Money", "Bank transfer", "Debit card", "Credit card"].map((m) => `<option>${m}</option>`).join("")}</select>
                <button class="primary" data-pos="settle" ${lines.length ? "" : "disabled"}>Settle ${M(total)}</button>
                <div class="row" style="gap:8px">
                  <button class="ghost" data-pos="back" style="flex:1">Back to bills</button>
                  ${isManager() ? `<button class="ghost" data-pos="void" style="flex:1">Void bill</button>` : ""}
                </div>
              </div>` : `
              ${tabChips}`}
          </div>
        </div>
      </div>`;
  }

  document.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-pos]");
    if (!btn) return;
    const act = btn.dataset.pos;
    try {
      if (act === "outlet") { st().sel.outlet = btn.dataset.v; render(btn.dataset.v); }
      if (act === "open") await openTab();
      if (act === "select") { setCur(btn.dataset.id); render(); }
      if (act === "add") await addItem(btn.dataset.id);
      if (act === "del") await removeLine(btn.dataset.id);
      if (act === "settle") await settle();
      if (act === "void") await voidTab();
      if (act === "menu") menuModal(st().sel.outlet);
      if (act === "back") { setCur(null); render(); }
    } catch (err) { alert(err.message); }
  });

  window.POS = { load, render, kpis, outlet: () => st().sel.outlet };
})();
