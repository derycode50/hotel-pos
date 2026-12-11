// Derycode Hotel · Restaurant and bar, shared by the front desk, manager and
// directors consoles. Loaded after system.js and uses its api(), state,
// money(), esc(), ref(), session, canManage() and isCeo().
(function () {
  const st = () => window.__pos || (window.__pos = {
    cats: [], menu: [], tabs: [], lines: [],
    ready: false, sel: { outlet: "restaurant", tab: null }, notice: "",
  });

  const M = (n) => (typeof money === "function" ? money(n) : "UGX " + Number(n || 0).toLocaleString());
  const day = (d) => new Date(d).toISOString().slice(0, 10);
  const today = () => day(Date.now());
  const lineTotal = (l) => Number(l.qty || 0) * Number(l.unit_price || 0);
  const tabTotal = (id) => st().lines.filter((l) => l.tab_id === id).reduce((a, l) => a + lineTotal(l), 0);
  const openTabs = () => st().tabs.filter((t) => t.status === "Open");
  const isManager = () => (typeof canManage === "function" ? canManage() : false);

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
    if (s.sel.tab && !s.tabs.some((t) => t.id === s.sel.tab && t.status === "Open")) s.sel.tab = null;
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
    const table = (document.getElementById("pos-table") || {}).value || "";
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
    s.sel.tab = row.id;
    await load();
    render();
  }

  async function addItem(itemId) {
    const s = st();
    if (!s.sel.tab) throw new Error("Open a bill first, or tap one from the list.");
    const item = s.menu.find((m) => m.id === itemId);
    if (!item) return;
    const existing = s.lines.find((l) => l.tab_id === s.sel.tab && l.item_id === itemId);
    if (existing) {
      await api(`pos_tab_items?id=eq.${existing.id}`, { method: "PATCH", body: { qty: Number(existing.qty) + 1 } });
    } else {
      await api("pos_tab_items", {
        method: "POST",
        body: { tab_id: s.sel.tab, item_id: item.id, name: item.name, qty: 1, unit_price: Number(item.price) },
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
    const tab = s.tabs.find((t) => t.id === s.sel.tab);
    if (!tab) throw new Error("Pick a bill to settle.");
    const lines = s.lines.filter((l) => l.tab_id === tab.id);
    if (!lines.length) throw new Error("Nothing on this bill yet.");
    const total = lines.reduce((a, l) => a + lineTotal(l), 0);
    const method = (document.getElementById("pos-method") || {}).value || "Cash";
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
    s.sel.tab = null;
    await load();
    render();
  }

  async function voidTab() {
    const s = st();
    const tab = s.tabs.find((t) => t.id === s.sel.tab);
    if (!tab) return;
    if (!confirm(`Void ${tab.tab_ref}? No money is recorded and the bill disappears from the open list.`)) return;
    await api(`pos_tabs?id=eq.${tab.id}`, { method: "PATCH", body: { status: "Void", closed_at: new Date().toISOString() } });
    s.sel.tab = null;
    await load();
    render();
  }

  function menuModal() {
    if (typeof openModal !== "function") return;
    openModal("Add a menu item", [
      { name: "name", label: "Item", required: true },
      { name: "price", label: "Price", type: "number", step: "500", required: true, value: 0 },
      { name: "outlet", label: "Sold in", type: "select", options: [{ value: "restaurant", label: "Restaurant" }, { value: "bar", label: "Bar" }] },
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

  function render() {
    const body = document.getElementById("pos-body");
    if (!body) return;
    const s = st();
    const tools = document.getElementById("pos-tools");

    if (!s.ready) {
      if (tools) tools.innerHTML = "";
      body.innerHTML = `<div class="table-wrap" style="padding:18px">
        <p><strong>Restaurant and bar are not switched on yet.</strong></p>
        <p class="sub">${esc(s.notice)}</p>
        <p class="sub">The hotel side, the room rack and the reports are unaffected.</p>
      </div>`;
      return;
    }

    const outlet = s.sel.outlet;
    const menu = s.menu.filter((m) => m.outlet === outlet && m.active !== false);
    const tabs = openTabs().filter((t) => t.outlet === outlet);
    const sel = s.tabs.find((t) => t.id === s.sel.tab && t.status === "Open") || null;
    const lines = sel ? s.lines.filter((l) => l.tab_id === sel.id) : [];
    const total = lines.reduce((a, l) => a + lineTotal(l), 0);

    if (tools) {
      tools.innerHTML = `
        <button class="ghost" data-pos="outlet" data-v="restaurant" ${outlet === "restaurant" ? "disabled" : ""}>Restaurant</button>
        <button class="ghost" data-pos="outlet" data-v="bar" ${outlet === "bar" ? "disabled" : ""}>Bar</button>
        ${isManager() ? `<button class="ghost" data-pos="menu">Add menu item</button>` : ""}`;
    }

    const kpi = [
      ["Open bills", String(tabs.length)],
      ["Open value", M(tabs.reduce((a, t) => a + tabTotal(t.id), 0))],
      ["Restaurant today", M(todayBy("Restaurant"))],
      ["Bar today", M(todayBy("Bar"))],
    ].map(([k, v]) => `<div class="kpi"><span>${k}</span><strong>${esc(v)}</strong></div>`).join("");

    const tabRows = tabs.map((t) => `<tr>
        <td><button class="ghost" data-pos="select" data-id="${t.id}">${esc(t.tab_ref)}</button></td>
        <td>${esc(t.table_no || "-")}</td>
        <td class="num">${M(tabTotal(t.id))}</td>
        <td class="muted">${new Date(t.opened_at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}</td>
      </tr>`).join("");

    const lineRows = lines.map((l) => `<tr>
        <td>${esc(l.name)}</td>
        <td class="num">${Number(l.qty)}</td>
        <td class="num">${M(l.unit_price)}</td>
        <td class="num">${M(lineTotal(l))}</td>
        <td><button class="ghost" data-pos="del" data-id="${l.id}">Remove</button></td>
      </tr>`).join("");

    const menuButtons = menu.map((m) => `<button class="ghost" data-pos="add" data-id="${m.id}" style="text-align:left;margin:0 6px 6px 0">
        ${esc(m.name)}<br><span class="muted">${M(m.price)}</span>
      </button>`).join("");

    body.innerHTML = `
      <div class="kpis">${kpi}</div>
      <div class="row" style="gap:10px;align-items:flex-end;margin:14px 0">
        <label class="sub">Table or room<input id="pos-table" placeholder="e.g. 4" style="width:110px"></label>
        <button class="primary" data-pos="open">Open a ${outlet === "bar" ? "bar" : "restaurant"} bill</button>
      </div>
      <div class="row" style="gap:16px;align-items:flex-start">
        <div class="table-wrap" style="flex:1 1 320px">
          <h3 style="margin:0 0 8px">Open bills</h3>
          <table><thead><tr><th>Bill</th><th>Table</th><th class="num">Value</th><th>Opened</th></tr></thead>
          <tbody>${tabRows || `<tr><td colspan="4" class="muted">No open bills. Open one to start selling.</td></tr>`}</tbody></table>
        </div>
        <div class="table-wrap" style="flex:1 1 360px">
          <h3 style="margin:0 0 8px">${sel ? esc(sel.tab_ref) + " · " + esc(sel.table_no || "no table") : "Pick a bill"}</h3>
          <table><thead><tr><th>Item</th><th class="num">Qty</th><th class="num">Price</th><th class="num">Line</th><th></th></tr></thead>
          <tbody>${lineRows || `<tr><td colspan="5" class="muted">${sel ? "Nothing on this bill yet. Tap the menu below." : "Select a bill from the list."}</td></tr>`}</tbody></table>
          <p class="num" style="margin:10px 0 0"><strong>Total ${M(total)}</strong></p>
          ${sel ? `<div class="row" style="gap:8px;margin-top:10px">
            <select id="pos-method">${["Cash", "MTN Mobile Money", "Airtel Money", "Bank transfer", "Debit card", "Credit card"].map((m) => `<option>${m}</option>`).join("")}</select>
            <button class="primary" data-pos="settle">Settle and print</button>
            ${isManager() ? `<button class="ghost" data-pos="void">Void bill</button>` : ""}
          </div>` : ""}
        </div>
      </div>
      <div class="section-head" style="margin-top:18px"><h2>${outlet === "bar" ? "Bar" : "Restaurant"} menu</h2></div>
      <div>${menuButtons || `<p class="muted">No items on this menu yet.${isManager() ? " Use Add menu item above." : " Ask the manager to add some."}</p>`}</div>`;
  }

  document.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-pos]");
    if (!btn) return;
    const act = btn.dataset.pos;
    try {
      if (act === "outlet") { st().sel.outlet = btn.dataset.v; st().sel.tab = null; render(); }
      if (act === "open") await openTab();
      if (act === "select") { st().sel.tab = btn.dataset.id; render(); }
      if (act === "add") await addItem(btn.dataset.id);
      if (act === "del") await removeLine(btn.dataset.id);
      if (act === "settle") await settle();
      if (act === "void") await voidTab();
      if (act === "menu") menuModal();
    } catch (err) { alert(err.message); }
  });

  window.POS = { load, render, kpis };
})();
