// Warsha dashboard: plain JavaScript, no framework.

const STATUS = {
  received: "Received", diagnosing: "Diagnosing", waiting_parts: "Waiting parts",
  repairing: "Repairing", ready: "Ready", delivered: "Delivered", cancelled: "Cancelled",
};
const NEXT = {
  received: ["diagnosing", "cancelled"], diagnosing: ["repairing", "waiting_parts", "cancelled"],
  waiting_parts: ["repairing", "cancelled"], repairing: ["ready", "waiting_parts"],
  ready: ["delivered"], delivered: [], cancelled: [],
};
const STEPS = ["received", "diagnosing", "repairing", "ready", "delivered"];

const $ = (s) => document.querySelector(s);
let token = null, me = null, filter = "", query = "", cursor = null, chat = [], current = null;

// ---------- helpers ----------
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (n) => Number(n).toLocaleString("en-US");
const pill = (s) => `<span class="pill" style="--c:var(--s-${s})">${STATUS[s]}</span>`;
function ago(iso) {
  const m = Math.round((Date.now() - new Date(iso)) / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m} min ago`;
  if (m < 1440) return `${Math.round(m / 60)} h ago`;
  return `${Math.round(m / 1440)} d ago`;
}
const when = (iso) => new Date(iso).toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });

function toast(html, err = false) {
  const t = document.createElement("div");
  t.className = "toast" + (err ? " err" : "");
  t.innerHTML = html;
  $("#toasts").append(t);
  setTimeout(() => t.remove(), 3500);
}

// fetch with the access token; if it expired, refresh once and retry
async function api(path, options = {}, retry = true) {
  const headers = { ...(options.headers || {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (options.json) { headers["Content-Type"] = "application/json"; options.body = JSON.stringify(options.json); }
  const res = await fetch(path, { ...options, headers });
  if (res.status === 401 && retry && (await refresh())) return api(path, options, false);
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = typeof data.detail === "string" ? data.detail : (data.detail || []).map((e) => `${e.loc.at(-1)}: ${e.msg}`).join(", ");
    throw new Error(msg || `Error ${res.status}`);
  }
  return data;
}

async function refresh() {
  const res = await fetch("/api/auth/refresh", { method: "POST" });
  if (!res.ok) return false;
  token = (await res.json()).access_token;
  return true;
}

// ---------- login ----------
$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = new URLSearchParams({ username: $("#email").value, password: $("#password").value });
  const res = await fetch("/api/auth/login", { method: "POST", body });
  const data = await res.json();
  if (!res.ok) { $("#login-error").textContent = data.detail; return; }
  token = data.access_token;
  start();
});

$("#logout").onclick = async () => {
  await fetch("/api/auth/logout", { method: "POST" });
  token = null;
  show("login");
};

function show(view) {
  $("#login-view").hidden = view !== "login";
  $("#app-view").hidden = view !== "app";
}

async function start() {
  me = await api("/api/auth/me");
  $("#who").innerHTML = `<b>${esc(me.name)}</b> · ${me.role}`;
  show("app");
  loadStats();
  loadOrders();
}

// ---------- stats ----------
async function loadStats(flash = false) {
  const s = await api("/api/stats");
  $("#stats").innerHTML = [
    ["Open orders", s.open_orders, ""],
    ["Ready for pickup", s.ready_for_pickup, "hot"],
    ["Delivered today", s.delivered_today, ""],
    ["Revenue this month (SYP)", money(s.revenue_this_month), ""],
  ].map(([l, n, c]) => `<div class="stat ${c}${flash ? " flash" : ""}"><div class="num">${n}</div><div class="lbl">${l}</div></div>`).join("");

  $("#tabs").innerHTML = [["", "All", Object.values(s.by_status).reduce((a, b) => a + b, 0)],
    ...Object.keys(STATUS).filter((k) => k !== "cancelled").map((k) => [k, STATUS[k], s.by_status[k]])]
    .map(([k, l, n]) => `<button class="tab ${k === filter ? "on" : ""}" data-s="${k}">${l}<span class="n">${n}</span></button>`).join("");
  document.querySelectorAll(".tab").forEach((b) => (b.onclick = () => { filter = b.dataset.s; loadStats(); loadOrders(); }));
}

// ---------- orders table ----------
async function loadOrders(more = false) {
  const params = new URLSearchParams({ limit: 15 });
  if (filter) params.set("status", filter);
  if (query) params.set("q", query);
  if (more && cursor) params.set("cursor", cursor);
  const page = await api(`/api/orders?${params}`);
  cursor = page.next_cursor;
  $("#more").hidden = !cursor;
  const html = page.items.map((o) => `
    <tr data-code="${o.code}" class="${current === o.code ? "sel" : ""}">
      <td class="code">${o.code}</td>
      <td>${esc(o.customer.name)}<div class="sub mono">${o.customer.phone}</div></td>
      <td>${esc(o.device)}<div class="sub">${esc(o.issue.slice(0, 42))}${o.issue.length > 42 ? "…" : ""}</div></td>
      <td>${pill(o.status)}</td>
      <td class="sub opt">${esc(o.technician?.name.split(" ")[0] || "—")}</td>
      <td class="price">${money(o.price)}</td>
      <td class="sub opt">${ago(o.events.at(-1)?.created_at || o.created_at)}</td>
    </tr>`).join("");
  if (more) $("#rows").insertAdjacentHTML("beforeend", html);
  else $("#rows").innerHTML = html || `<tr><td colspan="7" class="empty">No orders here.</td></tr>`;
  document.querySelectorAll("#rows tr[data-code]").forEach((r) => (r.onclick = () => openOrder(r.dataset.code)));
}
$("#more").onclick = () => loadOrders(true);

let searchTimer;
$("#search").addEventListener("input", (e) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => { query = e.target.value.trim(); loadOrders(); }, 250);
});

// ---------- one order (drawer) ----------
async function openOrder(code) {
  current = code;
  const o = await api(`/api/orders/${code}`);
  const at = STEPS.indexOf(o.status === "waiting_parts" ? "diagnosing" : o.status);
  const link = `${location.origin}/t/${o.code}`;
  $("#drawer").innerHTML = `
    <header>
      <div style="flex:1"><h3>${o.code}</h3><div style="margin-top:4px">${pill(o.status)}</div></div>
      <button class="btn ghost" id="close-drawer">Close <kbd>Esc</kbd></button>
    </header>
    <div class="body">
      <div>
        <div class="stepper">${STEPS.map((s, i) => `<div class="${i < at ? "done" : i === at ? "now" : ""}"></div>`).join("")}</div>
        <div class="step-labels">${STEPS.map((s) => `<span>${STATUS[s]}</span>`).join("")}</div>
      </div>
      <div class="next-actions">
        ${NEXT[o.status].map((s) => `<button class="btn ${s === "cancelled" ? "ghost" : "primary"}" data-next="${s}">${s === "cancelled" ? "Cancel order" : "Move to " + STATUS[s]}</button>`).join("") || `<span class="muted">This order is closed.</span>`}
      </div>
      <dl class="kv">
        <dt>Customer</dt><dd>${esc(o.customer.name)} · <span class="mono">${o.customer.phone}</span></dd>
        <dt>Device</dt><dd>${esc(o.device)}</dd>
        <dt>Problem</dt><dd>${esc(o.issue)}</dd>
        <dt>Price</dt><dd class="mono">${money(o.price)} SYP</dd>
        <dt>Technician</dt><dd>${esc(o.technician?.name || "Not assigned")}</dd>
      </dl>
      <div>
        <div class="section-title">Customer tracking link</div>
        <div class="share"><a href="${link}" target="_blank">${link}</a><button class="btn" id="copy">Copy</button></div>
      </div>
      <div>
        <div class="section-title">History</div>
        <ul class="timeline">${o.events.slice().reverse().map((e) => `
          <li style="--c:var(--s-${e.status})"><b>${STATUS[e.status]}</b>${e.note ? ` · <span class="muted">${esc(e.note)}</span>` : ""}<time>${when(e.created_at)}</time></li>`).join("")}
        </ul>
      </div>
    </div>`;
  $("#drawer").classList.add("open");
  $("#scrim").classList.add("on");
  document.querySelectorAll("#rows tr").forEach((r) => r.classList.toggle("sel", r.dataset.code === code));
  $("#close-drawer").onclick = closeDrawer;
  $("#copy").onclick = () => { navigator.clipboard?.writeText(link); toast("Link copied"); };
  document.querySelectorAll("[data-next]").forEach((b) => (b.onclick = () => moveTo(o.code, b.dataset.next)));
}

async function moveTo(code, status) {
  try {
    await api(`/api/orders/${code}/status`, { method: "POST", json: { status } });
    toast(`<span class="mono">${code}</span> → ${STATUS[status]}${["ready", "waiting_parts"].includes(status) ? " · SMS sent to customer" : ""}`);
    await openOrder(code);
    loadStats(true);
    loadOrders();
  } catch (e) { toast(esc(e.message), true); }
}

function closeDrawer() {
  current = null;
  $("#drawer").classList.remove("open");
  $("#scrim").classList.remove("on");
  document.querySelectorAll("#rows tr").forEach((r) => r.classList.remove("sel"));
}
$("#scrim").onclick = closeDrawer;

// ---------- new order / import ----------
function modal(html) {
  const m = document.createElement("div");
  m.className = "modal";
  m.innerHTML = `<div class="box">${html}</div>`;
  m.onclick = (e) => { if (e.target === m) m.remove(); };
  document.body.append(m);
  return m;
}

function newOrder() {
  const m = modal(`
    <h3>New order</h3>
    <form class="form" id="new-form">
      <div class="grid2">
        <div><label>Customer name</label><input name="customer_name" required></div>
        <div><label>Phone</label><input name="phone" placeholder="09XXXXXXXX" required></div>
      </div>
      <div class="grid2">
        <div><label>Device</label><input name="device" required></div>
        <div><label>Estimated price (SYP)</label><input name="price" type="number" min="0" value="0"></div>
      </div>
      <div><label>Problem</label><textarea name="issue" required></textarea></div>
      <div class="error" id="new-error"></div>
      <div class="row-end"><button type="button" class="btn ghost" id="cancel">Cancel</button><button class="btn accent">Create order</button></div>
    </form>`);
  m.querySelector("input").focus();
  m.querySelector("#cancel").onclick = () => m.remove();
  m.querySelector("form").onsubmit = async (e) => {
    e.preventDefault();
    const data = Object.fromEntries(new FormData(e.target));
    data.price = Number(data.price || 0);
    try {
      // the idempotency key makes a double click or a retry safe
      const o = await api("/api/orders", { method: "POST", json: data, headers: { "Idempotency-Key": crypto.randomUUID() } });
      m.remove();
      toast(`Created <span class="mono">${o.code}</span> · SMS sent to customer`);
      loadStats(true);
      await loadOrders();
      openOrder(o.code);
    } catch (err) { m.querySelector("#new-error").textContent = err.message; }
  };
}

function importCsv() {
  const m = modal(`
    <h3>Import orders from CSV</h3>
    <p class="muted" style="margin-top:0">Columns: <span class="mono">customer_name, phone, device, issue, price</span>. Good rows are imported; bad rows are listed with the reason.</p>
    <input type="file" id="csv" accept=".csv">
    <div class="report" id="report" style="margin-top:12px"></div>
    <div class="row-end" style="display:flex;justify-content:flex-end;margin-top:12px"><button class="btn" id="done">Close</button></div>`);
  m.querySelector("#done").onclick = () => m.remove();
  m.querySelector("#csv").onchange = async (e) => {
    const body = new FormData();
    body.append("file", e.target.files[0]);
    try {
      const r = await api("/api/orders/import", { method: "POST", body });
      m.querySelector("#report").innerHTML =
        `<div class="good"><b>${r.imported}</b> orders imported</div>` +
        r.rejected.map((x) => `<div class="bad"><b>Line ${x.line}</b> · ${x.errors.map(esc).join("; ")}</div>`).join("");
      loadStats(true);
      loadOrders();
    } catch (err) { m.querySelector("#report").innerHTML = `<div class="bad">${esc(err.message)}</div>`; }
  };
}
$("#new-btn").onclick = newOrder;
$("#import-btn").onclick = importCsv;

// ---------- assistant ----------
function toggleAi(open = $("#ai").hidden) {
  $("#ai").hidden = !open;
  $("#layout").classList.toggle("with-ai", open);
  if (open) $("#ai-input").focus();
}
$("#ai-toggle").onclick = () => toggleAi();
$("#ai-close").onclick = () => toggleAi(false);
document.querySelectorAll("#suggest button").forEach((b) => (b.onclick = () => ask(b.textContent)));
$("#ai-form").onsubmit = (e) => { e.preventDefault(); ask($("#ai-input").value); };

// escape, then allow **bold** and make order codes clickable
const linkCodes = (text) => esc(text)
  .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
  .replace(/\b(WR-[A-Z0-9]{5})\b/g, `<a href="#" class="mono" data-open="$1">$1</a>`);

async function ask(text) {
  text = text.trim();
  if (!text) return;
  $("#suggest")?.remove();
  $("#ai-input").value = "";
  chat.push({ role: "user", content: text });
  $("#msgs").insertAdjacentHTML("beforeend", `<div class="msg me">${esc(text)}</div><div class="msg bot" id="thinking"><span class="typing"><i></i><i></i><i></i></span></div>`);
  $("#msgs").scrollTop = 1e9;
  try {
    const r = await api("/api/assistant/chat", { method: "POST", json: { messages: chat.slice(-12) } });
    chat.push({ role: "assistant", content: r.reply });
    $("#thinking").outerHTML = `<div class="msg bot">
      ${r.actions.length ? `<div class="actions">${r.actions.map((a) => `<span class="act ${a.ok ? "ok" : "no"}"><b>${a.tool}</b> ${esc(a.summary)}</span>`).join("")}</div>` : ""}
      <div class="text">${linkCodes(r.reply)}</div></div>`;
    if (r.actions.some((a) => a.ok && ["create_order", "change_status"].includes(a.tool))) {
      loadStats(true);
      loadOrders();
      if (current) openOrder(current);
    }
  } catch (e) {
    $("#thinking").outerHTML = `<div class="msg bot" style="color:var(--s-cancelled)">${esc(e.message)}</div>`;
  }
  $("#msgs").scrollTop = 1e9;
}
$("#msgs").addEventListener("click", (e) => {
  const code = e.target.dataset?.open;
  if (code) { e.preventDefault(); openOrder(code); }
});

// ---------- keyboard ----------
document.addEventListener("keydown", (e) => {
  const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName);
  if (e.key === "Escape") { closeDrawer(); document.querySelector(".modal")?.remove(); }
  if (typing || !token) return;
  if (e.key === "/") { e.preventDefault(); toggleAi(true); }
  if (e.key.toLowerCase() === "n") { e.preventDefault(); newOrder(); }
});

// ---------- boot: restore the session from the refresh cookie ----------
(async () => {
  if (await refresh()) start(); else show("login");
})();
