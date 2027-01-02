"use strict";
/* Orbit front end: plain JS, no build step. */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
/* One icon set: 24 px grid, 2 px round strokes, in the colour of the text beside it. */
const ICONS = {
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>', x: '<path d="M6 6l12 12M18 6L6 18"/>',
  alert: '<path d="M12 4L2.8 19.5h18.4L12 4z"/><path d="M12 10v4.5M12 17v.01"/>',
  info: '<path d="M12 11v8M12 5.5v.01"/>', bang: '<path d="M12 4.5v9M12 18.5v.01"/>',
  phone: '<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/>',
  plug: '<path d="M9 3v5M15 3v5M6.5 8h11v3.5a5.5 5.5 0 0 1-11 0V8zM12 17v4"/>',
  coffee: '<path d="M4 9h12v6a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5V9zM16 10.5h1.5a2.75 2.75 0 0 1 0 5.5H16M8 3v2.5M12 3v2.5"/>',
  light: '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.6 10.8c.7.6 1.1 1.3 1.1 2.2h5c0-.9.4-1.6 1.1-2.2A6 6 0 0 0 12 3z"/>',
  home: '<path d="M4 11l8-7 8 7M6 9.5V20h12V9.5"/>', level: '<path d="M3 17l9 4 9-4M3 12.5l9 4 9-4M12 3L3 7.5l9 4 9-4L12 3z"/>',
  expand: '<path d="M14.5 4H20v5.5M9.5 20H4v-5.5M20 4l-6.5 6.5M4 20l6.5-6.5"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3A4 4 0 0 0 13 5.3l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3A4 4 0 0 0 11 18.7l1-1"/>',
  box: '<path d="M3.5 7.5L12 3l8.5 4.5v9L12 21l-8.5-4.5v-9zM3.5 7.5L12 12l8.5-4.5M12 12v9"/>',
  spool: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/>',
  spark: '<path d="M12 3l2 7 7 2-7 2-2 7-2-7-7-2 7-2 2-7z"/>',
  more: '<path stroke-width="3" d="M5.5 12h.01M12 12h.01M18.5 12h.01"/>', play: '<path d="M8 5l11 7-11 7V5z"/>',
};
const icon = (name, size = 16) => `<svg class="ic" viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true">${ICONS[name]}</svg>`;
const fmtDate = (t) => t ? new Date(t * 1000).toLocaleString() : "";
const srcTag = (src) => {
  const [kind, conf] = String(src || "").split(":");
  const label = kind === "community" ? `Looked up${conf ? ` ${conf}%` : ""}` : (SRC_LABEL[kind] || kind);
  return `<span class="src ${esc(kind)}">${esc(label)}</span>`;
};
const SRC_LABEL = { community: "Looked up", calibrated: "Calibrated", tested: "Proven in a print", manual: "You set", imported: "Imported", printer: "Printer limit",
  manufacturer: "Manufacturer", baseline: "Material default", estimate: "Estimate" };

const state = { meta: null, printers: [], filaments: [], profiles: [], current: null,
  calTest: null, calProfile: null };

async function api(path, opts = {}) {
  const o = { ...opts };
  if (o.json !== undefined) {
    o.body = JSON.stringify(o.json);
    o.headers = { "Content-Type": "application/json" };
    o.method = o.method || "POST";
    delete o.json;
  }
  const r = await fetch(path, o);
  const ct = r.headers.get("content-type") || "";
  const body = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) {
    let msg = body?.error || body?.detail || body || r.statusText;
    if (Array.isArray(msg)) msg = msg.map((d) => `${d.loc?.slice(-1)[0]}: ${d.msg}`).join("; ");
    throw new Error(msg);
  }
  return body;
}

function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "show" + (err ? " err" : "");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.className = ""), err ? 5000 : 2500);
}
const guard = (fn) => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message, true); } };

document.addEventListener("keydown", (ev) => {
  const d = ev.key === "Escape" && $("details.menu[open]");
  if (d) { d.open = false; $("summary", d).focus(); }
});
document.addEventListener("click", (ev) => $$("details.menu[open]").forEach((d) => { if (!d.contains(ev.target)) d.open = false; }));

/* sliders: the coloured part follows the knob */
document.addEventListener("input", (ev) => { const r = ev.target; if (r.type === "range") r.style.setProperty("--at", `${100 * (r.value - r.min) / (r.max - r.min)}%`); });

/* On a narrow window the tabs scroll sideways: keep the open one in sight. */
const tabInSight = (b) => { if (b) b.parentElement.scrollLeft = b.offsetLeft - b.parentElement.offsetLeft - (b.parentElement.clientWidth - b.offsetWidth) / 2; };

/* ---------- dialog ---------- */
function openDialog(html, onSubmit) {
  const dlg = $("#dlg"), form = $("#dlg-form");
  form.oninput = form.onchange = null;  // every dialog starts clean: the previous one's handlers don't carry over
  form.innerHTML = html;
  form.onsubmit = async (ev) => {
    const btn = ev.submitter;
    if (!btn || btn.value === "cancel") return;
    ev.preventDefault();
    try { if ((await onSubmit(new FormData(form), form, btn.value)) !== false) dlg.close(); }
    catch (e) { toast(e.message, true); }
  };
  dlg.showModal();
  return form;
}

/* ---------- navigation ---------- */
const SETTINGS_TABS = { health: () => renderHealth(), orca: () => renderBackup(), backup: () => renderBackup(), connect: () => renderConnect(), ai: () => renderAI(),
  look: () => renderLook(), updates: () => renderUpdates(), upgrades: () => renderUpgrades() };

function show(view) {
  if (SETTINGS_TABS[view]) { state.settingsTab = view; view = "settings"; }  // old names: "backup", "ai"
  if (!$("#view-" + view)) view = "filaments";
  $$("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  tabInSight($("#tabs .active"));
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + view));
  ({ filaments: renderFilaments, profiles: loadProfiles, calibrate: renderCalibrate, printers: renderPrinters,
    spools: renderSpools, friends: renderFriends, settings: renderSettings })[view]?.();
  if (view === "printers" || view === "spools") drawFit();
  try { localStorage.setItem("ff-view", view); } catch {}
  window.scrollTo({ top: 0, behavior: "smooth" });
}
$$("#tabs button").forEach((b) => (b.onclick = () => show(b.dataset.view)));
$("#brand").onclick = (ev) => { ev.preventDefault(); show("filaments"); };

function renderSettings() {
  const tab = state.settingsTab || "health";
  $$("[data-stab]").forEach((b) => b.classList.toggle("active", b.dataset.stab === tab));
  tabInSight($("#settings-tabs .active"));
  $$("[data-stab-pane]").forEach((x) => (x.hidden = x.dataset.stabPane !== tab));
  SETTINGS_TABS[tab]();
}
$$("[data-stab]").forEach((b) => (b.onclick = () => { state.settingsTab = b.dataset.stab; renderSettings(); }));

/* ---------- NASA backgrounds: Hubble galaxy pictures behind everything ---------- */
function applyBackground(bg) {
  const photo = $("#sky-photo"), tag = $("#nasa-tag"), bar = $("#nasa-bar"), cur = bg?.current;
  $("#bg-shuffle").hidden = !["random", "favourites"].includes(bg?.mode);
  if (!cur) { photo.classList.remove("on"); bar.hidden = true; document.body.classList.remove("has-photo"); viewPicture(false); return; }
  const url = `/api/backgrounds/image/${encodeURIComponent(cur.id)}`;
  if (photo.dataset.id === cur.id) return;
  const img = new Image();
  img.onload = () => {
    photo.style.backgroundImage = `url("${url}")`;
    photo.dataset.id = cur.id;
    photo.classList.add("on");
    document.body.classList.add("has-photo");
    tag.href = cur.page;
    tag.title = `${cur.title}\nCredit: ${cur.credit}\n${cur.date ? `Published ${cur.date} · ` : ""}Open on images.nasa.gov`;
    tag.textContent = `Image: NASA · ${cur.title}`;
    bar.hidden = false;
  };
  img.onerror = () => { photo.classList.remove("on"); bar.hidden = true; };  // offline and not saved yet: stars
  img.src = url;
}

/* "View picture": hide Orbit and show the whole photo; click anywhere, the button or Esc to come back. */
function viewPicture(on) {
  document.body.classList.toggle("viewing", on);
  $("#bg-view").textContent = on ? "Back to Orbit" : "View picture";
}
$("#bg-view").onclick = (ev) => { ev.stopPropagation(); viewPicture(!document.body.classList.contains("viewing")); };
$("#bg-shuffle").onclick = guard(async (ev) => {
  ev.stopPropagation();
  const res = await api("/api/backgrounds/shuffle", { json: {} });
  applyBackground(res);
  if ($("#look-body")?.offsetParent) renderLook();
});
document.addEventListener("click", (ev) => {
  if (document.body.classList.contains("viewing") && !ev.target.closest("#nasa-bar")) viewPicture(false);
}, true);
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && document.body.classList.contains("viewing")) { ev.preventDefault(); viewPicture(false); }
});

async function loadBackground() {
  let bg = await api("/api/backgrounds").catch(() => null);
  if (!bg) return;
  if (bg.mode !== "stars" && !bg.items.length) bg = await api("/api/backgrounds/refresh", { json: {} }).catch(() => bg);
  applyBackground(bg);
  return bg;
}

/* ======================= USAGE CHARTS (Spools → Usage) =======================
   One measure per chart, one axis each (grams, cost). Bars in one validated coral (#e8714f on the dark
   surface); a filament's own colour appears as a dot beside its name, never as the bar colour. */
const fmtG = (g) => (g >= 1000 ? `${(g / 1000).toFixed(g >= 10000 ? 0 : 1)} kg` : `${Math.round(g)} g`);

function niceMax(v) {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v)), n = v / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
}

/* Vertical bars over time, with a hover tooltip per bar. */
function weekBars(weeks, key, fmt, label) {
  const W = 760, H = 220, L = 46, B = 26, T = 10, R = 8;
  const max = niceMax(Math.max(...weeks.map((w) => w[key]), 0));
  const bw = (W - L - R) / weeks.length, gap = bw - Math.min(bw * 0.56, 30);  // thin bars, centred in their week
  const y = (v) => T + (H - T - B) * (1 - v / max);
  const ticks = [0, max / 2, max];
  const every = Math.ceil(weeks.length / 8);
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}">
    ${ticks.map((t) => `<line class="grid" x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}"/>
      <text class="axis" x="${L - 8}" y="${y(t) + 4}" text-anchor="end">${esc(fmt(t))}</text>`).join("")}
    ${weeks.map((w, i) => {
      const x = L + i * bw + gap / 2, h = (H - T - B) - (y(w[key]) - T), d = new Date(w.week + "T12:00");
      const lab = d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
      return `<g class="hit" data-tip="Week of ${esc(lab)}: ${esc(fmt(w[key]))}${w.prints ? ` · ${w.prints} print${w.prints > 1 ? "s" : ""}` : ""}">
        <rect class="hover-area" x="${L + i * bw}" y="${T}" width="${bw}" height="${H - T - B}"/>
        ${w[key] > 0 ? `<path class="bar" d="M${x},${H - B} v${-Math.max(h - 4, 0)} q0,-4 4,-4 h${bw - gap - 8} q4,0 4,4 v${Math.max(h - 4, 0)} z"/>` : ""}
        ${i % every === 0 ? `<text class="axis" x="${x + (bw - gap) / 2}" y="${H - 8}" text-anchor="middle">${esc(lab)}</text>` : ""}
      </g>`; }).join("")}
    <line class="base" x1="${L}" x2="${W - R}" y1="${H - B}" y2="${H - B}"/>
  </svg>`;
}

/* Ranked horizontal bars (by filament / by printer), direct-labelled. */
function rankBars(items, money) {
  const top = items.slice(0, 8), rest = items.slice(8);
  if (rest.length) top.push({ name: `Other (${rest.length})`, grams: rest.reduce((a, x) => a + x.grams, 0), cost: rest.reduce((a, x) => a + x.cost, 0), prints: rest.reduce((a, x) => a + x.prints, 0) });
  const max = Math.max(...top.map((x) => x.grams), 1);
  return `<div class="rank">${top.map((x) => `<div class="rank-row" data-tip="${esc(x.name)}: ${esc(fmtG(x.grams))}${x.cost ? ` · ${esc(money(x.cost))}` : ""} · ${x.prints} print${x.prints === 1 ? "" : "s"}">
      <span class="rank-name">${x.colour ? `<span class="swatch" style="background:${esc(x.colour)}"></span>` : ""}${esc(x.name)}</span>
      <span class="rank-track"><span class="rank-fill" style="width:${(100 * x.grams / max).toFixed(1)}%"></span></span>
      <span class="rank-val">${esc(fmtG(x.grams))}</span></div>`).join("")}</div>`;
}

async function renderUsage() {
  const box = $("#usage-body");
  const weeks = state.usageWeeks || 12;
  const s = await api(`/api/usage/stats?weeks=${weeks}`);
  const money = (v) => (s.currency ? `${v.toFixed(2)} ${s.currency}` : v.toFixed(2));
  const hasCost = s.cost > 0;
  const avg = s.prints ? s.total_g / s.prints : 0;
  box.innerHTML = `
    <div class="seg small-seg" role="tablist">${[[4, "4 weeks"], [12, "12 weeks"], [26, "6 months"], [52, "A year"]].map(([w, l]) =>
      `<button type="button" data-weeks="${w}" class="${w === weeks ? "active" : ""}">${l}</button>`).join("")}</div>
    ${!s.prints ? `<div class="empty-state"><b>No prints counted yet</b>Once Orca reports prints (export or send with the hook on), they show up here.</div>` : `
    <div class="tiles">
      <div class="tile"><small>Filament used</small><b>${esc(fmtG(s.total_g))}</b></div>
      <div class="tile"><small>Prints</small><b>${s.prints}</b></div>
      <div class="tile"><small>Per print</small><b>${esc(fmtG(avg))}</b></div>
      <div class="tile"><small>Cost</small><b>${hasCost ? esc(money(s.cost)) : "—"}</b>
        ${hasCost && s.priced_share < 1 ? `<span class="small muted">${Math.round(s.priced_share * 100)}% of prints have a price</span>` : !hasCost ? `<span class="small muted">add prices on filaments</span>` : ""}</div>
    </div>
    <div class="card chart-card"><div class="chart-title">Filament per week <span class="small muted">grams</span></div>${weekBars(s.weeks, "grams", fmtG, "Filament used per week")}</div>
    ${hasCost ? `<div class="card chart-card"><div class="chart-title">Cost per week <span class="small muted">${esc(s.currency || "")}</span></div>${weekBars(s.weeks, "cost", (v) => v.toFixed(v < 10 ? 2 : 0), "Filament cost per week")}</div>` : ""}
    <div class="cards wide">
      <div class="card chart-card"><div class="chart-title">By filament</div>${rankBars(s.by_filament, money)}</div>
      <div class="card chart-card"><div class="chart-title">By printer</div>${rankBars(s.by_printer, money)}</div>
    </div>
    <details class="quiet"><summary>Show as a table</summary>
      <table class="settings"><tr class="small muted"><td>Week of</td><td>Filament</td><td>Prints</td><td>Cost</td></tr>
        ${s.weeks.slice().reverse().map((w) => `<tr><td>${esc(new Date(w.week + "T12:00").toLocaleDateString())}</td><td>${esc(fmtG(w.grams))}</td>
          <td>${w.prints}</td><td>${w.cost ? esc(money(w.cost)) : "—"}</td></tr>`).join("")}</table></details>`}`;
  $$("[data-weeks]", box).forEach((b) => (b.onclick = guard(() => { state.usageWeeks = Number(b.dataset.weeks); return renderUsage(); })));
  wireTips(box);
}

/* One floating tooltip for every [data-tip] mark: bigger hit areas than the marks themselves. */
function wireTips(root) {
  let tip = $("#chart-tip");
  if (!tip) { tip = document.createElement("div"); tip.id = "chart-tip"; tip.hidden = true; document.body.appendChild(tip); }
  $$("[data-tip]", root).forEach((el) => {
    el.onmousemove = (ev) => { tip.textContent = el.dataset.tip; tip.hidden = false;
      tip.style.left = `${Math.min(ev.clientX + 14, innerWidth - tip.offsetWidth - 8)}px`; tip.style.top = `${ev.clientY + 14}px`; el.classList.add("on"); };
    el.onmouseleave = () => { tip.hidden = true; el.classList.remove("on"); };
  });
}

$$("[data-sptab]").forEach((b) => (b.onclick = guard(async () => {
  state.spoolTab = b.dataset.sptab;
  $$("[data-sptab]").forEach((x) => x.classList.toggle("active", x === b));
  $("#view-spools .fit-slot").hidden = state.spoolTab === "usage";
  $("#spools-body").hidden = state.spoolTab !== "spools";
  $("#usage-body").hidden = state.spoolTab !== "usage";
  if (state.spoolTab === "usage") await renderUsage(); else await renderSpools();
})));

/* Will it fit? The plate just sliced in Orca against the spool in each toolhead. */
const FIT_LABEL = { ok: "Fits", tight: "Tight", short: "Not enough", unknown: "No spool tracked" };
const ago = (t) => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : `${Math.round(m / 60)} h ago`; };

async function drawFit() {
  const slots = $$(".view.active .fit-slot:not([hidden])");
  if (!slots.length) return;
  const r = await api("/api/fit").catch(() => null);
  if (!r) return;
  const html = !r.found ? `<div class="fit-card empty"><b>Will it fit?</b> <span class="small muted">${esc(r.message)}</span></div>` :
    `<div class="fit-card ${r.verdict}">
      <div class="fit-head"><b>Will it fit?</b><span class="pill ${{ ok: "high", tight: "medium", short: "low", unknown: "" }[r.verdict]}">${
        { ok: "Yes, everything fits", tight: "Yes, but it's tight", short: "No: not enough filament", unknown: "Some toolheads have no spool tracked" }[r.verdict]}</span>
        <span class="small muted">Sliced ${ago(r.sliced_at)}${r.printer ? ` · ${esc(r.printer.split(" (")[0])}` : ""}${r.print_time ? ` · ${esc(r.print_time)}` : ""} · ${Math.round(r.total_g)} g in total</span></div>
      <div class="fit-rows">${r.slots.map((s) => {
        const pct = s.left_g ? Math.min(100, Math.round(100 * s.needs_g / Math.max(s.left_g, 0.1))) : 0;
        return `<div class="fit-row ${s.verdict}">
          <span class="swatch" style="background:${esc(s.colour || "#ccc")}"></span>
          <div class="fit-what"><b>T${s.slot}</b> ${esc(s.preset || "")}
            <div class="small muted">${s.spool ? `${esc(s.spool)}: ${Math.round(s.left_g)} g left` : "No spool picked for this toolhead"}${s.mismatch ? ` · <span class="warn-text" style="display:inline">Orbit has ${esc(s.loaded)} loaded here</span>` : ""}</div></div>
          <div class="fit-bar">${s.left_g != null ? `<div class="bar-meter ${s.verdict === "ok" ? "" : "low"}"><span style="width:${pct}%"></span></div>
            <div class="small"><b>${Math.round(s.needs_g)} g</b> needed${s.after_g != null ? ` · ${s.after_g >= 0 ? `${Math.round(s.after_g)} g left after` : `${Math.round(-s.after_g)} g short`}` : ""}</div>`
            : `<div class="small"><b>${Math.round(s.needs_g)} g</b> needed</div>`}</div>
          <span class="pill ${{ ok: "high", tight: "medium", short: "low", unknown: "" }[s.verdict]}">${FIT_LABEL[s.verdict]}</span>
        </div>`; }).join("")}</div>
    </div>`;
  slots.forEach((el) => { if (el.innerHTML !== html) el.innerHTML = html; });
}

/* Settings → Health check: everything Orbit needs, and a button to fix each. */
const HEALTH_FIX = {
  username: () => usernameDialog(false, () => renderHealth()),
  setup: () => printerSetupDialog(false),
  link: () => linkOrcaDialog(null),
  hook_on: async () => { await api("/api/settings/hook", { method: "PUT", json: { auto: true } }); toast("The hook is added to your process presets"); },
  spools: () => show("spools"),
  printers: () => show("printers"),
  plugin: () => pluginDialog(),
  phone: () => phoneDialog(),
  backup_now: async () => { await api("/api/backups/now", { json: {} }); toast("Backed up"); },
  update: () => { state.settingsTab = "updates"; renderSettings(); },
  bg_refresh: async () => { const r = await api("/api/backgrounds/refresh", { json: {} }); applyBackground(r); toast(r.error || `${r.items.length} pictures from NASA`, !!r.error); },
  ai: () => { state.settingsTab = "ai"; renderSettings(); },
};

function healthBadge(h) {
  const b = $("#health-badge");
  if (!b) return;
  b.hidden = !h.problems;
  b.textContent = h.problems;
  b.className = "badge " + h.worst;
  b.title = h.problems ? `${h.problems} thing${h.problems > 1 ? "s" : ""} to fix: Settings → Health check` : "";
}

async function checkHealth() {
  const h = await api("/api/health").catch(() => null);
  if (h) healthBadge(h);
  return h;
}

async function renderHealth() {
  const box = $("#health-body");
  const h = await checkHealth();
  if (!h) return;
  const mark = { ok: icon("check"), warn: icon("bang"), bad: icon("x"), info: icon("info") };
  box.innerHTML = `<div class="health-head ${h.worst}">
      <div class="health-orb">${h.problems ? h.problems : icon("check", 24)}</div>
      <div><div class="title">${h.problems ? `${h.problems} thing${h.problems > 1 ? "s" : ""} to look at` : "All systems go"}</div>
        <div class="small muted">Orbit ${esc(h.version)} · checked just now</div></div>
      <button type="button" id="hc-again">Check again</button>
    </div>
    <div class="health-list">${h.checks.map((c) => `<div class="hc ${c.status}">
      <span class="hc-icon">${mark[c.status]}</span>
      <div class="hc-text"><b>${esc(c.title)}</b><div class="small muted">${esc(c.detail)}</div></div>
      ${c.fix ? `<button type="button" class="${c.status === "bad" || c.status === "warn" ? "primary" : ""}" data-fix="${esc(c.fix)}">${esc(c.fix_label || "Fix")}</button>` : ""}
    </div>`).join("")}</div>`;
  $("#hc-again").onclick = guard(() => renderHealth());
  $$("[data-fix]", box).forEach((b) => (b.onclick = guard(async () => {
    await HEALTH_FIX[b.dataset.fix]?.();
    if (["hook_on", "backup_now", "bg_refresh"].includes(b.dataset.fix)) renderHealth();
  })));
}

/* Settings → Updates */
async function installUpdate() {
  if (!confirm("Update Orbit now? It closes and reopens by itself in a few seconds. Your data isn't touched.")) return;
  const r = await api("/api/updates/install", { json: {} });
  toast(r.message);
  document.body.insertAdjacentHTML("beforeend", `<div class="updating"><div><b>Updating to Orbit ${esc(r.version)}…</b>
    <p class="muted">It reopens by itself. You can close this window.</p></div></div>`);
}

/* GitHub's release text, as plain lines and bullets (its "Full Changelog" link says nothing to most people) */
function releaseNotes(text) {
  const lines = String(text || "").split(/\r?\n/).filter((l) => l.trim() && !/full changelog/i.test(l) && !/^\s*<!--.*-->\s*$/.test(l));
  const plain = (l) => esc(l.replace(/^#+\s*/, "").replace(/\*\*(.+?)\*\*/g, "$1").replace(/\[(.+?)\]\(.+?\)/g, "$1").trim());
  let out = "", list = false;
  for (const l of lines) {
    const item = l.match(/^\s*[-*]\s+(.*)/);
    if (!!item !== list) { out += item ? "<ul>" : "</ul>"; list = !!item; }
    out += item ? `<li>${plain(item[1])}</li>` : `<p>${plain(l)}</p>`;
  }
  return out ? `<div class="notes-text">${out}${list ? "</ul>" : ""}</div>` : "";
}

async function renderUpdates(force = false) {
  const box = $("#updates-body");
  box.innerHTML = `<div class="card muted">Checking…</div>`;
  const u = await api(`/api/updates${force ? "?force=true" : ""}`);
  box.innerHTML = `<div class="card">
      <div class="title">Orbit ${esc(u.current)} ${u.build === "source" ? `<span class="tag">from source</span>` : ""}</div>
      <p class="${u.available ? "" : "muted"}">${u.available ? `<b>Orbit ${esc(u.latest)} is available.</b>`
        : u.error ? esc(u.error) : u.latest ? "You have the latest version." : "No releases found yet."}
        ${u.checked_at ? `<span class="small muted">Checked ${fmtDate(u.checked_at)}.</span>` : ""}</p>
      ${u.available && releaseNotes(u.notes) ? `<details class="quiet" open><summary>What's new</summary>${releaseNotes(u.notes)}</details>` : ""}
      <div class="actions">
        ${u.available ? (u.can_install ? `<button type="button" class="primary" id="up-go">Update now</button>`
          : `<a class="btn primary" href="${esc(u.page || "#")}" target="_blank" rel="noopener noreferrer">Download it</a>`) : ""}
        <button type="button" id="up-check">Check now</button>
        ${u.page ? `<a class="btn" href="${esc(u.page)}" target="_blank" rel="noopener noreferrer">Release page</a>` : ""}
      </div>
      <p class="small muted">Orbit checks for a new version a few times a day and tells you. Updating swaps in the new version and
        reopens it; your filaments, profiles, spools and settings stay as they are (and there's a daily backup).</p>
    </div>`;
  $("#up-check").onclick = guard(() => renderUpdates(true));
  if ($("#up-go")) $("#up-go").onclick = guard(installUpdate);
  renderAppCard(box);
  box.insertAdjacentHTML("beforeend", `<div class="card coffee-card"><div class="title">Enjoying Orbit?</div>
    <p class="muted">Orbit is free and made by one person. If it's saved you a spool or two, a coffee keeps the updates coming.</p>
    <div class="actions"><a class="btn primary" href="https://buymeacoffee.com/reyobu" target="_blank" rel="noopener noreferrer">${icon("coffee")} Buy me a coffee</a></div></div>`);
}

/* Settings → Updates: start at login, and Quit (Linux desktops without a tray icon need it). */
async function renderAppCard(box) {
  const d = await api("/api/settings/desktop");
  if (!d.can_login && !d.can_quit) return;
  box.insertAdjacentHTML("beforeend", `<div class="card" id="app-card">
      <div class="title">Orbit on this computer</div>
      ${d.can_login ? `<label class="opt"><input type="checkbox" class="switch" id="app-login" ${d.login ? "checked" : ""}>
        <span>${esc(d.login_label)} <small class="muted">starts quietly in the background, so Orca's print counting always works</small></span></label>` : ""}
      ${d.can_quit ? `<div class="actions"><button type="button" class="danger" id="app-quit">Quit Orbit</button></div>
      <p class="small muted">Closing the window keeps Orbit running in the background (for Orca, your phone and backups).
        Quit stops it completely; open Orbit again from your app menu or desktop.</p>` : ""}
    </div>`);
  if ($("#app-login")) $("#app-login").onchange = guard(async (e) => {
    const r = await api("/api/settings/desktop", { method: "PUT", json: { login: e.target.checked } });
    e.target.checked = r.login;
  });
  if ($("#app-quit")) $("#app-quit").onclick = guard(async () => {
    if (!confirm("Quit Orbit? Orca won't count prints until you open it again.")) return;
    await api("/api/quit", { method: "POST" });
    document.body.innerHTML = `<div class="card" style="max-width:420px;margin:20vh auto;text-align:center">
      <div class="title">Orbit has quit</div><p class="muted">You can close this window.</p></div>`;
  });
}

/* Settings → Background: newest Hubble pictures, one of your choice, or plain stars. */
const BG_EVERY = { 0: "Each time Orbit starts", 300: "Every 5 minutes", 600: "Every 10 minutes", 1800: "Every 30 minutes",
  3600: "Every hour", 18000: "Every 5 hours", 86400: "Every 24 hours" };

async function renderLook() {
  const bg = await api("/api/backgrounds");
  const box = $("#look-body");
  const mode = bg.mode, random = mode === "random" || mode === "favourites";
  const filter = state.bgFilter || "all";
  const shown = bg.items.filter((x) => filter === "all" || (filter === "fav" ? x.favourite : (x.kind || "space") === filter));
  const count = (k) => bg.items.filter((x) => (x.kind || "space") === k).length;
  box.innerHTML = `<div class="card">
      <div class="title">Effects</div>
      <label class="opt"><input type="checkbox" class="switch" id="low-fx" ${document.body.classList.contains("low-fx") ? "checked" : ""}>
        <span><b>Reduce effects</b> <span class="small muted">No frosted glass or animations. Easier on older graphics cards
        and laptop batteries; the background picture stays.</span></span></label>
    </div>
    <div class="card">
      <div class="title">Background</div>
      <p class="muted">Galaxies, nebulae and star clusters from the Hubble and Webb space telescopes, and SpaceX rocket launches, from NASA's public image library.
        Orbit checks for new ones once a day, and keeps the ones it has shown so they work offline.</p>
      <div class="choice-row">
        ${[["random", "Random", "Any of the pictures below"],
           ["favourites", "Random favourites", `Only the ones you've hearted (${bg.favourites.length})`],
           ["pick", "One picture", "Click one below and keep it"],
           ["stars", "Plain stars", "No photo, just the starfield"]].map(([k, t, d]) => `
          <label class="choice"><input type="radio" name="bg-mode" value="${k}" ${mode === k ? "checked" : ""}><span><b>${t}</b><small>${d}</small></span></label>`).join("")}
      </div>
      <div class="bg-kinds"><span class="small muted">Pictures to use:</span>
        <label class="opt"><input type="checkbox" data-kind="space" ${bg.kinds.includes("space") ? "checked" : ""}>
        <span>Deep space
          <span class="small muted">(Hubble and Webb: galaxies, nebulae, star clusters)</span></span></label>
        <label class="opt"><input type="checkbox" data-kind="launch" ${bg.kinds.includes("launch") ? "checked" : ""}>
        <span>Rocket launches
          <span class="small muted">(SpaceX Falcon 9, Falcon Heavy, Dragon, Starship)</span></span></label></div>
      ${random ? `<div class="bg-timer">
        <label>Change the picture <select id="bg-every">${bg.every_choices.map((s) =>
          `<option value="${s}" ${bg.every === s ? "selected" : ""}>${BG_EVERY[s] || `Every ${s} s`}</option>`).join("")}</select></label>
        <button type="button" id="bg-shuffle-now">Shuffle now</button>
        <span class="small muted">${bg.next_change_at ? `Next one at ${esc(new Date(bg.next_change_at * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }))}
          · real time, so it keeps counting while Orbit is closed` : bg.every === 0 ? "A new one each time you start Orbit" : ""}</span>
      </div>` : ""}
      ${bg.note ? `<p class="small warn-text">${esc(bg.note)}</p>` : ""}
      <p class="small muted">${bg.items.length ? `${bg.items.length} picture${bg.items.length === 1 ? "" : "s"} from NASA` : "No pictures yet"}${bg.fetched_at ? `, checked ${fmtDate(bg.fetched_at)}` : ""}.
        ${bg.error ? `<span class="warn-text" style="display:inline">${esc(bg.error)}.</span>` : ""}
        <button type="button" class="link" id="bg-refresh">Check NASA now</button></p>
    </div>
    ${bg.items.length ? `<div class="gallery-bar">
        <div class="seg">${[["all", `All (${bg.items.length})`], ["space", `Deep space (${count("space")})`], ["launch", `Launches (${count("launch")})`],
          ["fav", `&#9829; Favourites (${bg.favourites.length})`]].map(([k, l]) =>
          `<button type="button" data-bg-filter="${k}" class="${filter === k ? "active" : ""}">${l}</button>`).join("")}</div>
        <span class="small muted">Click a picture to show it now · tap the heart to add it to your favourites</span>
      </div>
      <div class="gallery">${shown.map((x) => `
      <div class="shot ${bg.current?.id === x.id ? "on" : ""}" title="${esc(x.title)} · ${esc(x.credit)}">
        <button type="button" class="shot-pick" data-bg="${esc(x.id)}" aria-label="Show ${esc(x.title)}">
          <img loading="lazy" alt="" src="${esc(x.saved ? `/api/backgrounds/image/${encodeURIComponent(x.id)}` : x.thumb || "")}">
          <span>${esc(x.title)}<small>${esc(x.date)}</small></span>
        </button>
        <button type="button" class="heart ${x.favourite ? "on" : ""}" data-fav="${esc(x.id)}" aria-pressed="${x.favourite}"
          title="${x.favourite ? "Remove from favourites" : "Add to favourites"}">${x.favourite ? "&#9829;" : "&#9825;"}</button>
      </div>`).join("") || (filter === "fav" ? `<div class="empty-state"><b>No favourites yet</b>Tap the heart on pictures you like.</div>`
        : `<div class="empty-state"><b>None of these yet</b>Click <i>Check NASA now</i> to fetch them.</div>`)}</div>`
      : `<div class="empty-state"><b>No NASA pictures yet</b>Orbit needs the internet once to fetch them. Click <i>Check NASA now</i>.</div>`}`;
  const save = async (json) => { const res = await api("/api/settings/background", { method: "PUT", json }); applyBackground(res); renderLook(); };
  $$("[name=bg-mode]", box).forEach((r) => (r.onchange = guard(async () => {
    if (r.value === "pick" && !bg.current) return toast("Click a picture below to choose it", true);
    await save({ mode: r.value, id: r.value === "pick" ? bg.current?.id : null });
  })));
  if ($("#bg-every")) $("#bg-every").onchange = guard(async (e) => save({ mode, every: Number(e.target.value) }));
  if ($("#bg-shuffle-now")) $("#bg-shuffle-now").onclick = guard(async () => { applyBackground(await api("/api/backgrounds/shuffle", { json: {} })); renderLook(); });
  $$("[data-bg]", box).forEach((b) => (b.onclick = guard(async () => save({ mode: "pick", id: b.dataset.bg }))));
  $$("[data-fav]", box).forEach((b) => (b.onclick = guard(async () => {
    const res = await api(`/api/backgrounds/favourites/${encodeURIComponent(b.dataset.fav)}`, { json: {} });
    applyBackground(res); renderLook();
  })));
  $$("[data-bg-filter]", box).forEach((b) => (b.onclick = () => { state.bgFilter = b.dataset.bgFilter; renderLook(); }));
  $$("[data-kind]", box).forEach((c) => (c.onchange = guard(async () => {
    const kinds = $$("[data-kind]", box).filter((x) => x.checked).map((x) => x.dataset.kind);
    if (!kinds.length) { c.checked = true; return toast("Keep at least one kind of picture", true); }
    const res = await api("/api/settings/background-kinds", { method: "PUT", json: { kinds } });
    applyBackground(res); renderLook();
  })));
  $("#bg-refresh").onclick = guard(async () => {
    const res = await api("/api/backgrounds/refresh", { json: {} });
    toast(res.error ? res.error : `${res.items.length} pictures from NASA`, !!res.error);
    applyBackground(res); renderLook();
  });
  $("#low-fx").onchange = (ev) => {
    try { localStorage.setItem("orbit-low-fx", ev.target.checked ? "1" : "0"); } catch {}
    applyEffects();
    toast(ev.target.checked ? "Effects reduced" : "Effects back on");
  };
}

/* Settings → Phone & plugin: the two ways to reach Orbit from outside this window. */
async function renderConnect() {
  const [ph, plug] = await Promise.all([api("/api/settings/phone"), api("/api/orca/plugin").catch(() => ({ connected: false }))]);
  $("#connect-body").innerHTML = `<div class="cards wide">
    <div class="card feature">
      <div class="title">${icon("phone", 20)} Phone</div>
      <p class="muted">Scan swatches with your phone and load them into a toolhead from there.</p>
      <p class="small">${ph.enabled ? (ph.running ? `<span class="ok-text"><span class="sdot ok"></span> On</span> at ${esc(ph.ip)}:${ph.port}` : `<span class="bad-text"><span class="sdot bad"></span> Couldn't start</span>`)
        : `<span class="muted"><span class="sdot off"></span> Off</span>`}</p>
      <div class="actions"><button type="button" class="primary" id="cn-phone">${ph.enabled ? "Pair a phone / settings" : "Set up"}</button></div>
    </div>
    <div class="card feature">
      <div class="title">${icon("plug", 20)} Orca plugin</div>
      <p class="muted">Puts the filament you pick for a toolhead straight into Orca's filament slot, without restarting Orca.</p>
      <p class="small">${plug.connected ? `<span class="ok-text"><span class="sdot ok"></span> Connected</span> (plugin ${esc(plug.version || "")})`
        : `<span class="muted"><span class="sdot off"></span> Not connected.</span> It starts with Orca once installed.`}
        ${plug.outdated ? `<br><span class="warn-text" style="display:inline">An older version (${esc(plug.version)}) is installed: update it to start with Orca by itself.</span>` : ""}</p>
      <div class="actions"><button type="button" class="primary" id="cn-plugin">${plug.connected ? "Details" : "Set up"}</button></div>
    </div>
  </div>`;
  $("#cn-phone").onclick = () => phoneDialog();
  $("#cn-plugin").onclick = () => pluginDialog();
}

/* ======================= FILAMENTS ======================= */
async function loadFilaments() { state.filaments = await api("/api/filaments"); }

/* Lists you can search, sort and page through (Filaments, Spools). Sort and page size are remembered. */
const LIST_SORTS = [["new", "Newest first"], ["old", "Oldest first"], ["az", "Name A–Z"], ["za", "Name Z–A"]];
const LIST_SIZES = [10, 25, 50, 100];

function listPrefs(key) {
  state.lists ||= {};
  if (!state.lists[key]) {
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(`orbit-list-${key}`) || "{}"); } catch {}
    state.lists[key] = { q: "", sort: saved.sort || "new", size: LIST_SIZES.includes(saved.size) ? saved.size : 25, page: 1 };
  }
  return state.lists[key];
}

function listView(key, items, { name, created, text }) {
  const p = listPrefs(key);
  const words = p.q.toLowerCase().split(/\s+/).filter(Boolean);
  let out = words.length ? items.filter((x) => { const t = text(x).toLowerCase(); return words.every((w) => t.includes(w)); }) : items.slice();
  const byName = (a, b) => name(a).localeCompare(name(b), undefined, { sensitivity: "base", numeric: true });
  const byDate = (a, b) => (created(a) || 0) - (created(b) || 0);
  out.sort({ az: byName, za: (a, b) => byName(b, a), old: byDate, new: (a, b) => byDate(b, a) }[p.sort] || byName);
  const pages = Math.max(1, Math.ceil(out.length / p.size));
  p.page = Math.min(Math.max(1, p.page), pages);
  return { items: out.slice((p.page - 1) * p.size, p.page * p.size), total: out.length, all: items.length, pages, page: p.page, size: p.size };
}

/* The bar: search, sort, how many a page. Drawn once, so typing never loses focus. */
function listBar(key, box, placeholder, redraw) {
  if (box.dataset.ready === key) return;
  const p = listPrefs(key);
  box.dataset.ready = key;
  box.innerHTML = `<input type="search" data-l="q" placeholder="${esc(placeholder)}" value="${esc(p.q)}" autocomplete="off">
    <label>Sort <select data-l="sort">${LIST_SORTS.map(([k, l]) => `<option value="${k}" ${p.sort === k ? "selected" : ""}>${l}</option>`).join("")}</select></label>
    <label>Show <select data-l="size">${LIST_SIZES.map((n) => `<option value="${n}" ${p.size === n ? "selected" : ""}>${n}</option>`).join("")}</select> a page</label>`;
  const save = () => { try { localStorage.setItem(`orbit-list-${key}`, JSON.stringify({ sort: p.sort, size: p.size })); } catch {} };
  let t = null;
  box.querySelector("[data-l=q]").oninput = (ev) => { clearTimeout(t); t = setTimeout(() => { p.q = ev.target.value; p.page = 1; redraw(); }, 120); };
  box.querySelector("[data-l=sort]").onchange = (ev) => { p.sort = ev.target.value; p.page = 1; save(); redraw(); };
  box.querySelector("[data-l=size]").onchange = (ev) => { p.size = Number(ev.target.value); p.page = 1; save(); redraw(); };
}

function listPager(key, v, box, redraw, noun) {
  box.innerHTML = v.all ? `<span class="small muted">${v.total ? `${(v.page - 1) * v.size + 1}–${(v.page - 1) * v.size + v.items.length} of ${v.total}` : "0"} ${noun}${v.total !== v.all ? ` (matching, of ${v.all})` : ""}</span>
    ${v.pages > 1 ? `<div class="pager-nav">
      <button type="button" class="small" data-lp="${v.page - 1}" ${v.page <= 1 ? "disabled" : ""}>‹ Previous</button>
      <span class="small">Page ${v.page} of ${v.pages}</span>
      <button type="button" class="small" data-lp="${v.page + 1}" ${v.page >= v.pages ? "disabled" : ""}>Next ›</button></div>` : ""}` : "";
  box.querySelectorAll("[data-lp]").forEach((b) => (b.onclick = () => {
    listPrefs(key).page = Number(b.dataset.lp); redraw();
    box.closest("section")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }));
}

async function renderFilaments() {
  await loadFilaments();
  listBar("filaments", $("#fil-controls"), "Search brand, name, colour, material…", drawFilaments);
  drawFilaments();
}

function drawFilaments() {
  const el = $("#filament-list");
  const fname = (f) => [f.brand, f.name].filter(Boolean).join(" ");
  const v = listView("filaments", state.filaments, { name: fname, created: (f) => f.created || f.id,
    text: (f) => [f.brand, f.name, f.material, f.colour_name, f.store].join(" ") });
  listPager("filaments", v, $("#fil-pager"), drawFilaments, "filaments");
  if (!state.filaments.length) {
    el.innerHTML = `<div class="empty" style="grid-column:1/-1">No filaments yet. Add the first spool you bought.</div>`;
    return;
  }
  if (!v.total) { el.innerHTML = `<div class="empty" style="grid-column:1/-1">Nothing matches that search.</div>`; return; }
  const items = v.items;
  el.innerHTML = items.map((f) => {
    const spec = f.spec || {};
    const temp = spec.nozzle_min || spec.nozzle_max ? `${spec.nozzle_min ?? "?"}–${spec.nozzle_max ?? "?"} °C` : "";
    return `<div class="card">
      <div class="title"><span class="swatch" style="background:${esc(f.colour_hex || "#ccc")}"></span>
        ${esc([f.brand, f.name].filter(Boolean).join(" "))}</div>
      <div class="meta"><span class="tag">${esc(f.material)}</span> ${esc(f.colour_name || "")}
        ${f.profile_count ? `· ${f.profile_count} profile${f.profile_count > 1 ? "s" : ""}` : ""}</div>
      <dl class="kv">
        ${f.purchased_on ? `<dt>Bought</dt><dd>${esc(f.purchased_on)}${f.store ? " · " + esc(f.store) : ""}</dd>` : ""}
        ${f.price ? `<dt>Price</dt><dd>${esc(f.price)} ${esc(f.currency || "")}${f.weight_g ? ` / ${esc(f.weight_g)} g` : ""}</dd>` : ""}
        <dt>Spools</dt><dd>${esc(f.spools_left ?? f.spools ?? 1)} left of ${esc(f.spools ?? 1)}</dd>
        ${temp ? `<dt>Spec</dt><dd>${esc(temp)}</dd>` : ""}
        ${f.url ? `<dt>Link</dt><dd><a href="${esc(f.url)}" target="_blank" rel="noopener noreferrer">store page</a></dd>` : ""}
      </dl>
      ${f.notes ? `<p class="small muted">${esc(f.notes)}</p>` : ""}
      <div class="actions">
        <button class="${f.profile_count ? "" : "primary"}" data-act="profile" data-id="${f.id}">Make profile</button>
        <button data-act="edit" data-id="${f.id}">Edit</button>
        <button class="danger end" data-act="del" data-id="${f.id}">Delete</button>
      </div></div>`;
  }).join("") || `<p class="muted">Nothing matches.</p>`;
}

$("#add-filament").onclick = () => filamentForm();
$("#filament-list").onclick = guard(async (ev) => {
  const b = ev.target.closest("button[data-act]");
  if (!b) return;
  const f = state.filaments.find((x) => x.id == b.dataset.id);
  if (b.dataset.act === "edit") filamentForm(f);
  if (b.dataset.act === "profile") makeProfileDialog(f);
  if (b.dataset.act === "del" && confirm(`Delete ${f.name}? Its profiles are kept.`)) {
    await api(`/api/filaments/${f.id}`, { method: "DELETE" });
    renderFilaments();
  }
});

function filamentForm(f = {}) {
  const spec = f.spec || {};
  const mats = state.meta.materials.map((m) =>
    `<option ${m.name === (f.material || "PLA") ? "selected" : ""}>${esc(m.name)}</option>`).join("");
  const v = (x) => esc(x ?? "");
  const form = openDialog(`
    <h2>${f.id ? "Edit filament" : "Add filament"}</h2>
    <details class="aibox" ${f.id ? "" : "open"}>
      <summary>Fill in with AI from a link, PDF, photo or text</summary>
      <p class="small muted" style="margin:6px 0 8px">Best sources: the maker's product page, the technical data sheet (PDF), or a photo of
        the spool label. Values found on the page get a green outline; amber means check it yourself.</p>
      <div class="row two">
        <div><label>Store or product page link</label><input type="url" id="ai-url" placeholder="https://…"></div>
        <div><label>…or a PDF / photo / saved page</label><input type="file" id="ai-file" accept=".pdf,image/*,.html,.htm,.txt"></div>
      </div>
      <div><label>…or paste the product text</label><textarea id="ai-text" rows="2"></textarea></div>
      <div class="actions" style="margin-top:8px"><button type="button" class="primary" id="ai-go">Read it</button>
        <span id="ai-msg" class="small muted" style="align-self:center"></span></div>
      <div id="ai-found"></div>
    </details>
    <div class="row fit">
      <div><label>Brand</label><input name="brand" value="${v(f.brand)}" placeholder="e.g. Polymaker"></div>
      <div><label>Name *</label><input name="name" required value="${v(f.name)}" placeholder="e.g. PolyTerra PLA"></div>
      <div><label>Material</label><select name="material">${mats}</select></div>
    </div>
    <div class="row fit">
      <div><label>Colour name</label><input name="colour_name" value="${v(f.colour_name)}"></div>
      <div><label>Colour</label><input type="color" name="colour_hex" value="${v(f.colour_hex || "#808080")}"></div>
      <div><label>Diameter (mm)</label><input type="number" step="0.01" name="diameter" value="${v(f.diameter ?? 1.75)}"></div>
      <div><label>Spool weight (g)</label><input type="number" name="weight_g" value="${v(f.weight_g ?? 1000)}"></div>
    </div>
    <div class="row fit">
      <div><label>Price</label><input type="number" step="0.01" name="price" value="${v(f.price)}"></div>
      <div><label>Currency</label><input name="currency" value="${v(f.currency)}" placeholder="USD"></div>
      <div><label>Bought on</label><input type="date" name="purchased_on" value="${v(f.purchased_on)}"></div>
      <div><label>Store</label><input name="store" value="${v(f.store)}"></div>
    </div>
    <div class="row fit">
      <div><label>Spools bought</label><input type="number" name="spools" min="0" value="${v(f.spools ?? 1)}"></div>
      <div><label>Spools left</label><input type="number" name="spools_left" min="0" value="${v(f.spools_left ?? f.spools ?? 1)}"></div>
    </div>
    <div><label>Store page link</label><input type="url" name="url" value="${v(f.url)}" placeholder="https://…"></div>
    <h3>Manufacturer specs (from the spool or store page)</h3>
    <p class="small muted">Anything you fill in here beats the generic material defaults. Leave blank if unknown.</p>
    <div class="row">
      <div><label>Nozzle min °C</label><input type="number" name="spec.nozzle_min" value="${v(spec.nozzle_min)}"></div>
      <div><label>Nozzle max °C</label><input type="number" name="spec.nozzle_max" value="${v(spec.nozzle_max)}"></div>
      <div><label>Bed min °C</label><input type="number" name="spec.bed_min" value="${v(spec.bed_min)}"></div>
      <div><label>Bed max °C</label><input type="number" name="spec.bed_max" value="${v(spec.bed_max)}"></div>
      <div><label>Density g/cm³</label><input type="number" step="0.01" name="spec.density" value="${v(spec.density)}"></div>
      <div><label>Max flow mm³/s</label><input type="number" step="0.5" name="spec.max_volumetric_speed" value="${v(spec.max_volumetric_speed)}"></div>
    </div>
    <div><label>Notes</label><textarea name="notes" rows="2">${v(f.notes)}</textarea></div>
    <div class="actions"><button class="primary" value="save">Save</button><button value="cancel" formnovalidate>Cancel</button></div>
  `, async (fd) => {
    const body = { spec: {} };
    for (const [k, val] of fd.entries()) {
      if (k.startsWith("spec.")) { if (val !== "") body.spec[k.slice(5)] = Number(val); }
      else body[k] = val === "" ? null : val;
    }
    for (const k of ["diameter", "weight_g", "price", "spools", "spools_left"])
      if (body[k] != null) body[k] = Number(body[k]);
    await api(f.id ? `/api/filaments/${f.id}` : "/api/filaments", { method: f.id ? "PUT" : "POST", json: body });
    toast("Saved");
    renderFilaments();
  });
  wireAIFill(form);
}

const FIELD_LABEL = { brand: "Brand", product_name: "Name", material: "Material", colour_name: "Colour",
  diameter: "Diameter", nozzle_min: "Nozzle min", nozzle_max: "Nozzle max", bed_min: "Bed min", bed_max: "Bed max",
  density: "Density", max_volumetric_speed: "Max flow", max_print_speed: "Max print speed", weight_g: "Weight",
  drying: "Drying", price: "Price", currency: "Currency" };
const FORM_TARGET = { brand: "brand", product_name: "name", colour_name: "colour_name", diameter: "diameter",
  weight_g: "weight_g", price: "price", currency: "currency", nozzle_min: "spec.nozzle_min",
  nozzle_max: "spec.nozzle_max", bed_min: "spec.bed_min", bed_max: "spec.bed_max", density: "spec.density",
  max_volumetric_speed: "spec.max_volumetric_speed" };

function wireAIFill(form) {
  const go = $("#ai-go", form);
  if (!go) return;
  go.onclick = async () => {
    const msg = $("#ai-msg", form), found = $("#ai-found", form);
    const st = await api("/api/ai/status").catch(() => null);
    if (!st || st.state !== "ready") {
      msg.innerHTML = `AI isn't running. <a href="#" id="ai-goto">Set it up in the AI tab</a>.`;
      $("#ai-goto", form).onclick = (e) => { e.preventDefault(); $("#dlg").close(); show("ai"); };
      return;
    }
    const fd = new FormData();
    const url = $("#ai-url", form).value.trim(), file = $("#ai-file", form).files[0], text = $("#ai-text", form).value;
    if (url) fd.append("url", url); else if (file) fd.append("file", file); else if (text.trim()) fd.append("text", text);
    else { msg.textContent = "Add a link, a file or some text first."; return; }
    go.disabled = true;
    msg.textContent = "Reading… (can take a minute without a graphics card)";
    found.innerHTML = "";
    try {
      const r = await api("/api/ai/extract", { method: "POST", body: fd });
      const set = (name, value, status) => {
        const el = form.elements[name];
        if (!el || value == null) return;
        el.value = value;
        el.classList.remove("ai-verified", "ai-unverified");
        el.classList.add(status === "verified" ? "ai-verified" : "ai-unverified");
      };
      for (const [k, v] of Object.entries(r.fields)) {
        if (v.status !== "rejected" && FORM_TARGET[k]) set(FORM_TARGET[k], v.value, v.status);
      }
      if (r.form.material) set("material", r.form.material, r.fields.material?.status || "unverified");
      if (r.form.notes) {
        const n = form.elements.notes;
        if (!n.value.includes(r.form.notes)) n.value = (n.value ? n.value + "\n" : "") + r.form.notes;
      }
      const rows = Object.entries(r.fields);
      msg.textContent = rows.length ? `Found ${rows.filter(([, v]) => v.status !== "rejected").length} values. Check them, then Save.`
        : "Nothing useful found. Try another source.";
      found.innerHTML = rows.length ? `<ul class="found">${rows.map(([k, v]) => `<li>
        <span class="st ${v.status}">${v.status === "verified" ? "found on page" : v.status === "unverified" ? "check" : "ignored"}</span>
        <b>${esc(FIELD_LABEL[k] || k)}:</b> ${esc(v.value)}
        ${v.quote ? `<span class="muted">— “${esc(v.quote)}”</span>` : ""}
        ${v.reason ? `<span class="muted">(${esc(v.reason)})</span>` : ""}</li>`).join("")}</ul>` : "";
    } catch (e) {
      msg.innerHTML = `<span style="color:var(--bad)">${esc(e.message)}</span>`;
    } finally { go.disabled = false; }
  };
}

function printerOptions(selected) {
  return `<option value="">No printer</option>` + state.printers.map((p) =>
    `<option value="${p.id}" ${p.id == selected ? "selected" : ""}>${esc(p.name)}</option>`).join("");
}

async function makeProfileDialog(f) {
  await loadPrinters();
  openDialog(`
    <h2>New profile for ${esc([f.brand, f.name].filter(Boolean).join(" "))}</h2>
    <p class="muted">Starts from ${esc(f.material)} defaults, applies the specs you entered, then caps anything your printer can't do.</p>
    <div class="row two">
      <div><label>Printer</label><select name="printer_id">${printerOptions(state.printers[0]?.id)}</select></div>
      <div><label>Profile name (optional)</label><input name="name" placeholder="auto"></div>
    </div>
    <div class="actions"><button class="primary" value="go">Create profile</button><button value="cancel" formnovalidate>Cancel</button></div>
  `, async (fd) => {
    const p = await api("/api/profiles", { json: {
      filament_id: f.id, printer_id: fd.get("printer_id") ? Number(fd.get("printer_id")) : null,
      name: fd.get("name") || null } });
    if (p.orca_added) toast(p.orca_added);
    state.current = p.id;
    show("profiles");
  });
}

/* ---------- import Orca presets (.json) ---------- */
async function importPresets(fileList) {
  const files = [...fileList].filter((f) => /\.(json|zip)$/i.test(f.name));
  if (!files.length) { toast("Pick OrcaSlicer filament .json files (or a .zip of them)", true); return; }
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f));
  const r = await api("/api/orca/import-file", { method: "POST", body: fd });
  const ok = r.results.filter((x) => !x.error), bad = r.results.filter((x) => x.error);
  const what = (x) => x.new_profile ? (x.new_filament ? "new filament + profile" : "new profile") :
    (x.changed.length ? `updated ${x.changed.length} setting${x.changed.length > 1 ? "s" : ""}` : "already up to date");
  if (ok.length === 1 && !bad.length) {
    toast(`Imported ${ok[0].name}: ${what(ok[0])}`);
    state.current = ok[0].profile_id;
    show("profiles");
    return;
  }
  openDialog(`<h2>Import results</h2>
    <ul class="found">${r.results.map((x) => `<li>${x.error
      ? `<span class="st rejected">failed</span> <b>${esc(x.file)}</b>: ${esc(x.error)}`
      : `<span class="st verified">ok</span> <b>${esc(x.name)}</b>: ${esc(what(x))}`}</li>`).join("")}</ul>
    <div class="actions"><button value="cancel" class="primary">OK</button></div>`, () => {});
  show("filaments");
}

$("#import-json").onclick = () => $("#import-json-file").click();
/* After scanning a swatch: 1) in the app? 2) in Orca? 3) which toolhead? */
async function swatchCheck(link, fromPhone = null) {
  let c = await api("/api/swatch/check", { json: { link } });
  const st = { app: c.app.status === "same", orca: false, done: false };
  const form = openDialog(`<div id="sc"></div>`, () => {});
  const box = $("#sc", form);
  const label = (k) => state.meta.fields.find((f) => f.key === k)?.label || k;
  const refresh = async () => { c = await api("/api/swatch/check", { json: { link } }); st.orca = st.orca || (c.orca.installed && c.orca.up_to_date); draw(); };
  st.orca = c.orca.installed && c.orca.up_to_date;

  const step = (n, title, done, active, body) => `<div class="sc-step ${done ? "done" : ""} ${active ? "active" : ""}">
    <div class="sc-head"><span class="num">${done ? icon("check") : n}</span><b>${title}</b></div>${active || done ? `<div class="sc-body">${body}</div>` : ""}</div>`;

  const draw = () => {
    const sw = c.swatch, a = c.app, o = c.orca;
    const appBody = a.status === "missing" ? (a.can_add === false
        ? `<p>This is a quick-scan swatch, which only holds the name, and <b>${esc(sw.name.split(" @")[0])}</b> isn't in this app.
            It was made on another computer: ask for a full-settings swatch or the profile's .json.</p>`
        : `<p>Not in Orbit yet.</p>
        <div class="actions"><button type="button" class="primary" data-sc="add">Add it to the app</button></div>`)
      : a.status === "same" || st.app ? `<p>In the app${a.status === "same" && !sw.short ? ", with the same values as the swatch" : ""}.</p>`
      : `<p>In the app, but these values are different from the swatch:</p>
        <table class="settings changes">${a.diffs.map((d) => `<tr><td>${esc(d.label)}</td>
          <td class="nowrap">app <b>${esc(d.app ?? "—")}</b> · swatch <b>${esc(d.swatch ?? "—")}</b></td></tr>`).join("")}</table>
        <div class="actions"><button type="button" class="primary" data-sc="update">Use the swatch's values</button>
          <button type="button" data-sc="keep">Keep the app's</button></div>`;
    const orcaBody = st.orca ? `<p>In Orca${o.installed && o.up_to_date ? " and up to date" : ""}.${o.orca_running ? " Restart Orca if it was just installed." : ""}</p>`
      : `<p>${o.installed ? (o.copies > 1 ? `In Orca ${o.copies} times; installing tidies it up.` : "In Orca, but older than the app's version.") : "Not in Orca yet."}</p>
        <div class="actions">${state.meta.orca_active_dir ? `<button type="button" class="primary" data-sc="install">${o.installed ? "Update in Orca" : "Install into Orca"}</button>` :
          `<span class="small muted">Orca's folder wasn't found; use Export on the profile page.</span>`}
          <button type="button" data-sc="skip-orca">Skip</button></div>`;
    const printers = c.printers.map((pr) => `<div class="sc-printer"><div class="small muted">${esc(pr.name)}${pr.matches ? "" : " (not the printer this swatch was made for)"}</div>
        <div class="toolheads">${Object.entries(pr.loaded).map(([n, v]) => `<button type="button" class="toolhead ${fromPhone && fromPhone.printer_id === pr.id && String(fromPhone.toolhead) === n ? "phone-pick" : ""}" data-th="${pr.id}:${n}">
          <b>T${n}</b><span class="small">${v ? esc(v.name.split(" @")[0]) : "empty"}</span>
          ${v?.colour ? `<span class="swatch" style="background:${esc(v.colour)}"></span>` : ""}</button>`).join("")}</div></div>`).join("");
    const phonePr = fromPhone?.toolhead ? c.printers.find((x) => x.id === fromPhone.printer_id) : null;
    const thBody = st.done ? `<p>${esc(st.done)}</p>` : `${phonePr ? `<p>${icon("phone")} Your phone chose <b>${esc(phonePr.name.split(" (")[0])} T${fromPhone.toolhead}</b>
        (highlighted). Click it to confirm, or pick another.</p>` : fromPhone ? `<p>${icon("phone")} Your phone said you're just adding it.</p>` : ""}
      <p>Which toolhead is it loaded in?</p>${printers}
        <div class="actions"><button type="button" data-sc="no-load">Just adding it, not loading it</button></div>`;

    box.innerHTML = `<h2 style="display:flex;gap:10px;align-items:center"><span class="swatch" style="width:22px;height:22px;background:${esc(sw.colour || "#ccc")}"></span>
        ${esc(sw.name.split(" @")[0])}</h2>
      <p class="small muted" style="margin-top:-6px">${esc(sw.material || "")}${sw.nozzle ? ` · ${esc(sw.nozzle)} °C` : ""}${sw.printer ? ` · for ${esc(sw.printer)}` : ""}
        ${sw.calibrated.length ? ` · ${sw.calibrated.length} settings calibrated` : ""}</p>
      ${c.app.profile_id && !st.done && !(st.app && st.orca) ? `<div class="actions" style="margin-top:0">
        <button type="button" class="primary" data-sc="load-now">Already a profile? Load it into a toolhead</button></div>` : ""}
      ${step(1, "In Orbit", st.app, !st.app, appBody)}
      ${step(2, "In OrcaSlicer", st.orca, st.app && !st.orca, orcaBody)}
      ${step(3, "Loaded in a toolhead", !!st.done, st.app && st.orca, thBody)}
      <div class="actions">${st.done && c.app.profile_id ? `<button type="button" class="primary" data-sc="open">Open the profile</button>` : ""}
        <button value="cancel" formnovalidate>Close</button></div>`;

    box.querySelectorAll("[data-sc]").forEach((b) => (b.onclick = guard(async () => {
      const act = b.dataset.sc;
      if (act === "add" || act === "update") {
        await api("/api/swatch/apply", { json: { link, action: act } });
        toast(act === "add" ? "Added to the app" : "Updated from the swatch");
        st.app = true; await refresh(); loadProfiles(); renderFilaments();
      } else if (act === "keep") { st.app = true; draw(); }
      else if (act === "load-now") { st.app = true; st.orca = true; draw(); }
      else if (act === "install") {
        const r = await api(`/api/profiles/${c.app.profile_id}/install`, { json: { target_dir: state.meta.orca_active_dir } });
        toast(r.message); st.orca = true; await refresh();
      } else if (act === "skip-orca") { st.orca = true; draw(); }
      else if (act === "no-load") { st.done = "Added; not loaded in a toolhead."; draw(); }
      else if (act === "open") { $("#dlg").close(); state.current = c.app.profile_id; show("profiles"); }
    })));
    box.querySelectorAll("[data-th]").forEach((b) => (b.onclick = guard(async () => {
      const [prid, n] = b.dataset.th.split(":");
      const r = await api(`/api/printers/${prid}/toolheads/${n}`, { method: "PUT",
        json: { profile_id: c.app.profile_id, push_to_orca: true } });
      st.done = `Loaded in toolhead ${n}. ${r.orca?.message || ""}`;
      await refresh();
      if (r.orca?.how === "plugin") followOrcaCommand(r.orca.command.id, (msg) => { st.done = msg; draw(); });
      await spoolPick(box, c.app.profile_id, prid, n);
    })));
  };
  draw();
}

/* Watch a load the Orca plugin is doing, and report how it went. */
async function followOrcaCommand(id, report) {
  for (let i = 0; i < 40; i++) {
    await new Promise((r) => setTimeout(r, 750));
    const st = await api("/api/orca/plugin").catch(() => null);
    const c = st?.commands.find((x) => x.id === id);
    if (!c) return;
    if (c.state === "done") { report(`✓ Loaded in Orca: filament slot ${c.slot} is now ${c.label}. No restart needed.`); toast("Loaded in Orca"); return; }
    if (c.state === "failed") { report(`Orca couldn't load it into slot ${c.slot}: ${c.error}. Pick it on Orca's Prepare tab instead.`); return; }
  }
  report("Orca hasn't picked it up yet. Is the Orbit Link plugin running in Orca? (Settings → Phone & plugin)");
}

/* Which spool is it? Shown after loading a filament in a toolhead. */
async function spoolPick(box, profileId, prid, n) {
  const list = await api(`/api/spools?profile_id=${profileId}`);
  const el = document.createElement("div");
  el.className = "sc-step active";
  const draw = (msg) => {
    el.innerHTML = `<div class="sc-head"><span class="num">#</span><b>Which spool?</b></div><div class="sc-body">${msg || (list.length
      ? `<p>Pick the spool you loaded, so prints come off the right one.</p><div class="toolheads">${list.map((sp) =>
          `<button type="button" class="toolhead" data-sp="${sp.id}"><b>#${sp.number}</b><span class="small">${spoolLeft(sp)}</span></button>`).join("")}
          <button type="button" class="toolhead" data-sp="new"><b>+ New</b><span class="small">a new spool</span></button></div>`
      : `<p>No spools of this yet. Is it a new spool?</p><div class="actions"><button type="button" class="primary" data-sp="new">Add spool #1 (1 kg)</button></div>`)}</div>`;
    el.querySelectorAll("[data-sp]").forEach((b) => (b.onclick = guard(async () => {
      let id = b.dataset.sp;
      if (id === "new") id = (await api("/api/spools", { json: { profile_id: profileId } }))[0].id;
      await api(`/api/printers/${prid}/toolheads/${n}`, { method: "PUT", json: { profile_id: profileId, spool_id: Number(id) } });
      const sp = (await api(`/api/spools?profile_id=${profileId}`)).find((x) => x.id == id);
      draw(`<p>Spool <b>${esc(sp.label)}</b> is in T${n}. Orca prints will be taken off it.</p>`);
    })));
  };
  if (list.length === 1) {
    draw(`<p>Spool <b>${esc(list[0].label)}</b> (${spoolLeft(list[0])}) is in T${n}.</p>`);
  } else draw();
  const actions = box.querySelector(":scope > .actions");
  box.insertBefore(el, actions);
}

const spoolLeft = (sp) => sp.remaining_g == null ? "? g" : `${Math.round(sp.remaining_g)} g left`;

$("#import-link").onclick = () => {
  let stream = null, timer = null, busy = false;
  const stop = () => { clearInterval(timer); timer = null; stream?.getTracks().forEach((t) => t.stop()); stream = null; };
  const form = openDialog(`<h2>Scan a QR swatch</h2>
    <p class="small muted">Hold the swatch up to your webcam, upload a photo of it, or paste the link your phone shows when it scans one.</p>
    <div class="scan-wrap"><video id="scan-video" playsinline muted></video><canvas id="scan-canvas" hidden></canvas></div>
    <div class="actions"><button type="button" class="primary" id="scan-cam">Use webcam</button>
      <label class="btn">Upload a photo<input type="file" id="scan-photo" accept="image/*" hidden></label></div>
    <p id="scan-msg" class="small"></p>
    <details style="margin-top:8px"><summary class="small">Paste a swatch link instead</summary>
      <textarea id="scan-link" rows="3" placeholder="https://vlottiz.github.io/VlottizFillimentHub/#1*..."></textarea>
      <div class="actions"><button type="button" id="scan-link-go">Import link</button></div></details>
    <div class="actions"><button value="cancel" formnovalidate>Close</button></div>`, () => {});
  const msg = (t, bad) => { const m = $("#scan-msg", form); m.textContent = t; m.style.color = bad ? "var(--bad)" : ""; };
  const done = async (link) => {
    stop(); $("#dlg").close();
    const tag = /#t\*([2-9A-HJ-NP-Z]{8})\*\d+$/i.exec(link);
    if (tag) return openSpoolByTag(tag[1]);
    await swatchCheck(link);
  };
  $("#dlg").addEventListener("close", stop, { once: true });

  const send = async (blob, importNow) => {
    const fd = new FormData();
    fd.append("file", blob, "swatch.jpg");
    fd.append("import_now", importNow ? "true" : "false");
    return api("/api/scan-swatch", { method: "POST", body: fd });
  };
  $("#scan-cam", form).onclick = guard(async () => {
    if (!navigator.mediaDevices?.getUserMedia) { msg("This browser can't use the webcam here; upload a photo instead.", true); return; }
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment", width: { ideal: 1920 }, height: { ideal: 1080 } } });
    } catch (e) { msg("Couldn't open the webcam (" + e.message + "). Upload a photo instead.", true); return; }
    const video = $("#scan-video", form), canvas = $("#scan-canvas", form);
    video.srcObject = stream; await video.play();
    msg("Looking for the QR code… hold the swatch flat, filling about half the picture.");
    timer = setInterval(async () => {
      if (busy || !video.videoWidth) return;
      busy = true;
      canvas.width = video.videoWidth; canvas.height = video.videoHeight;
      canvas.getContext("2d").drawImage(video, 0, 0);
      const blob = await new Promise((r) => canvas.toBlob(r, "image/jpeg", 0.9));
      try { const r = await send(blob, false); await done(r.link); }
      catch { /* not found yet, keep looking */ }
      finally { busy = false; }
    }, 700);
  });
  $("#scan-photo", form).onchange = guard(async (ev) => {
    const f = ev.target.files[0]; if (!f) return;
    msg("Reading the photo…");
    try { const r = await send(f, false); await done(r.link); }
    catch (e) { msg(e.message, true); }
  });
  $("#scan-link-go", form).onclick = guard(async () => {
    const link = $("#scan-link", form).value.trim();
    if (!link) { msg("Paste the link first.", true); return; }
    await done(link);
  });
};
$("#import-json-file").onchange = guard(async (ev) => { await importPresets(ev.target.files); ev.target.value = ""; });

// Drag .json files anywhere onto the app to import them.
let dragDepth = 0;
const hasFiles = (ev) => [...(ev.dataTransfer?.types || [])].includes("Files");
window.addEventListener("dragenter", (ev) => {
  if (!hasFiles(ev) || $("#dlg").open) return;
  dragDepth++; $("#drop-overlay").classList.add("show");
});
window.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; $("#drop-overlay").classList.remove("show"); } });
window.addEventListener("dragover", (ev) => { if (hasFiles(ev)) ev.preventDefault(); });
window.addEventListener("drop", guard(async (ev) => {
  if (!hasFiles(ev)) return;
  ev.preventDefault();
  dragDepth = 0; $("#drop-overlay").classList.remove("show");
  if ($("#dlg").open) return;  // dropping onto a dialog's own file box is handled there
  await importPresets(ev.dataTransfer.files);
}));

/* ======================= PROFILES ======================= */
async function loadProfiles() {
  state.profiles = await api("/api/profiles");
  listBar("profiles", $("#profile-controls"), "Search profiles…", drawProfileList);
  drawProfileFilters();
  drawProfileList();
  // what's in Orca (normal / HF): for the filters and the little marks in the list
  api("/api/orca/installed").then((rows) => {
    state.orcaMap = Object.fromEntries(rows.map((r) => [r.id, r]));
    drawProfileList();
  }).catch(() => {});
  if (state.current && state.profiles.some((p) => p.id === state.current)) renderProfile(state.current);
}

const PROFILE_FILTERS = {
  orca: [["", "Anywhere"], ["in", "In Orca"], ["out", "Not in Orca"]],
  hf: [["", "Any hotend"], ["hf_orca", "HF preset in Orca"], ["hf_cal", "HF calibrated"], ["no_hf", "No HF preset"]],
};
function drawProfileFilters() {
  const box = $("#profile-filters");
  const f = (state.profileFilter = state.profileFilter || { material: "", orca: "", hf: "" });
  const mats = [...new Set(state.profiles.map((p) => p.material).filter(Boolean))].sort();
  if (f.material && !mats.includes(f.material)) f.material = "";
  const sel = (key, label, opts) => `<label>${label}</label><select data-pf="${key}" aria-label="${label}">${opts.map(([v, l]) => `<option value="${esc(v)}" ${f[key] === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
  if (!box.closest("#profile-controls")) $("#profile-controls [data-l=q]").after(box);  // beside the search box
  box.innerHTML = `<details class="menu" ${$("details", box)?.open ? "open" : ""}><summary class="btn"></summary><div class="menu-pop filter-pop">
    ${sel("material", "Material", [["", "All materials"], ...mats.map((m) => [m, m])])}${sel("orca", "In Orca", PROFILE_FILTERS.orca)}${sel("hf", "High flow", PROFILE_FILTERS.hf)}
    <button type="button" data-clear>Clear filters</button></div></details>`;
  const count = () => {
    const n = Object.values(f).filter(Boolean).length;
    $("summary", box).textContent = n ? `Filter · ${n}` : "Filter";
    $("summary", box).classList.toggle("on", !!n);
    $("[data-clear]", box).disabled = !n;
  };
  count();
  $("[data-clear]", box).onclick = clearProfileFilters;
  box.onchange = (ev) => {
    const k = ev.target.dataset.pf;
    if (!k) return;
    f[k] = ev.target.value; listPrefs("profiles").page = 1;
    count();
    drawProfileList();
  };
}
function clearProfileFilters() {
  state.profileFilter = null; listPrefs("profiles").page = 1;
  const menu = $("#profile-filters details");
  if (menu) menu.open = false;
  drawProfileFilters(); drawProfileList();
}
function profileMatches(p) {
  const f = state.profileFilter || {}, o = state.orcaMap?.[p.id];
  if (f.material && p.material !== f.material) return false;
  if (f.orca && o && (f.orca === "in") !== !!(o.in_orca || o.hf_in_orca)) return false;
  if (f.hf === "hf_orca" && o && !o.hf_in_orca) return false;
  if (f.hf === "no_hf" && o && o.hf_in_orca) return false;
  if (f.hf === "hf_cal" && o && !o.hf_calibrated) return false;
  return true;
}

function drawProfileList() {
  const el = $("#profile-list");
  const v = listView("profiles", state.profiles.filter(profileMatches), { name: (p) => p.name, created: (p) => p.created || p.id,
    text: (p) => [p.name, p.material, p.printer_name, p.brand, p.filament_name].join(" ") });
  listPager("profiles", v, $("#profile-pager"), drawProfileList, "profiles");
  if (!state.profiles.length) {
    el.innerHTML = `<div class="empty">No profiles yet.</div>`;
    return;
  }
  if (!v.total) {
    const on = Object.values(state.profileFilter || {}).some(Boolean);
    el.innerHTML = `<div class="empty">Nothing matches${listPrefs("profiles").q ? " that search" : ""}${listPrefs("profiles").q && on ? " with" : ""}${on ? " those filters" : ""}.${on ? ` <button type="button" class="link" data-clear>Clear filters</button>` : ""}</div>`;
    if (on) $("[data-clear]", el).onclick = clearProfileFilters;
    return;
  }
  el.innerHTML = v.items.map((p) => {
    const o = state.orcaMap?.[p.id];
    const marks = o ? `${o.in_orca || o.hf_in_orca ? `<span class="in-orca" title="In Orca${o.in_orca && o.hf_in_orca ? " (normal + HF)" : o.hf_in_orca ? " (HF only)" : ""}">${icon("check")}</span>` : ""}${o.hf_in_orca ? nozzleIcon("high_flow", 16) : ""}` : "";
    return `
    <div class="item ${p.id === state.current ? "active" : ""}" data-id="${p.id}">
      <div class="name"><span class="swatch" style="background:${esc(p.colour_hex || "#ccc")}"></span><span class="grow" title="${esc(p.name)}">${esc(p.name.split(" @")[0])}</span>${marks}</div>
      <div class="small muted">${p.trial_of ? `<span class="tag trial">trial</span> ` : ""}${esc(p.material || "")} · ${esc((p.printer_name || "no printer").split(" (")[0])} · ${p.confidence}% confident</div>
    </div>`;
  }).join("");
}
$("#profile-list").onclick = (ev) => {
  const it = ev.target.closest(".item");
  if (!it) return;
  state.current = Number(it.dataset.id);
  $$("#profile-list .item").forEach((x) => x.classList.toggle("active", x === it));
  renderProfile(state.current);
};

function gaugeColour(v) { return v >= 80 ? "var(--good)" : v >= 60 ? "var(--warn)" : "var(--bad)"; }

const STATUS_LABEL = { diagnosed: "suggestions only", trial: "trial being tested", fixed: "fixed ✓",
  not_better: "trial didn't help", kept: "kept as its own profile" };

function changeRows(changes) {
  const label = (k) => state.meta.fields.find((f) => f.key === k)?.label || k;
  return `<table class="settings changes">${changes.filter((c) => !c.companion).map((c) => `<tr>
    <td><b>${esc(label(c.key))}</b><div class="small muted">${esc(c.why)}</div></td>
    <td class="nowrap">${esc(c.old ?? "printer's")} → <b>${esc(c.new)}</b></td></tr>`).join("")}</table>`;
}

function problemCard(t) {
  const issues = (t.diagnosis?.issues || []).map((i) => i.title || i.id).join(", ") || "Nothing found";
  return `<div class="card" style="margin-bottom:8px">
    <div class="title">${esc(issues)} <span class="muted small">${esc(fmtDate(t.created))}</span>
      <span class="tag">${esc(STATUS_LABEL[t.status] || t.status)}</span></div>
    ${t.description ? `<div class="small muted">“${esc(t.description)}”</div>` : ""}
    ${t.changes?.length ? `<div class="small">${t.changes.filter((c) => !c.companion).map((c) =>
      `${esc(c.key)}: ${esc(c.old ?? "printer's")} → <b>${esc(c.new)}</b>`).join(" · ")}</div>` : ""}
    ${t.photos?.length ? `<div class="photos">${t.photos.map((ph) =>
      `<a href="/photos/${encodeURIComponent(ph)}" target="_blank"><img src="/photos/${encodeURIComponent(ph)}" alt="problem photo"></a>`).join("")}</div>` : ""}
    ${t.status === "trial" && t.trial_profile_id ? `<button class="link small" data-open-profile="${t.trial_profile_id}">Open the trial profile</button>` : ""}
  </div>`;
}

function trialBanner(p) {
  if (!p.trial) return "";
  const s = p.trial.session, orig = p.trial.original;
  return `<div class="notes trial-banner">
    <b>Trial profile</b>: a copy of <button class="link" data-open-profile="${orig?.id}">${esc(orig?.name || "the original")}</button>
    with these changes${s?.diagnosis?.issues?.length ? ` to fix <b>${esc(s.diagnosis.issues.map((i) => i.title || i.id).join(", "))}</b>` : ""}:
    ${s?.changes?.length ? changeRows(s.changes) : ""}
    ${s?.diagnosis?.process?.some((x) => x.key) ? `<p class="small" style="margin:6px 0 0"><b>Walls for this trial</b> (set them in Orca's
      print settings too): ${s.diagnosis.process.filter((x) => x.key).map((x) => `${esc(x.setting)} <b>${esc(x.number)}</b>`).join(", ")}</p>` : ""}
    <ol class="small"><li>Export or install it (or download the bundle) and print the same model again.</li>
      <li>Compare the two prints, then:</li></ol>
    <div class="actions">
      <button class="primary" data-trial="better">${icon("check")} It's better: copy into the original</button>
      <button data-trial="not_better">${icon("x")} Not better: delete the trial</button>
      <button data-trial="keep">Keep as its own profile</button></div>
  </div>`;
}

async function fixDialog(p) {
  const [issues, st] = await Promise.all([api("/api/issues"), api("/api/ai/status").catch(() => null)]);
  const aiReady = st?.state === "ready";
  const form = openDialog(`<h2>Fix a print problem</h2>
    <p class="small muted">Add a photo of the problem and a sentence or two about it. ${aiReady
      ? "The AI looks at it and picks the likely problem; the app then suggests small, safe setting changes."
      : "The AI isn't running, so pick the problem yourself (or start the AI in the AI tab)."}</p>
    <label>Photos of the problem</label>
    <div class="drop"><input type="file" name="photos" accept="image/*" multiple></div>
    <div id="fix-thumbs" class="photos"></div>
    <label style="margin-top:10px">What's wrong?</label>
    <textarea name="description" rows="2" placeholder="e.g. Lots of thin strings between the two towers, and the top looks a bit rough."></textarea>
    <div class="row two" style="margin-top:10px">
      <label class="opt"><input type="radio" name="how" value="ai" ${aiReady ? "checked" : "disabled"}>
        <span>Let the AI look at it</span></label>
      <label class="opt"><input type="radio" name="how" value="me" ${aiReady ? "" : "checked"}>
        <span>I'll pick the problem</span></label>
    </div>
    <div id="fix-pick" class="issue-pick" ${aiReady ? "hidden" : ""}>${issues.map((i) => `<label class="opt"><input type="checkbox" name="issue" value="${esc(i.id)}">
        <span><b>${esc(i.title)}</b>
      <span class="small muted">${esc(i.looks_like)}</span></span></label>`).join("")}</div>
    <div class="actions"><button class="primary" type="button" id="fix-go">Find the problem</button>
      <button value="cancel" formnovalidate>Close</button></div>
    <div id="fix-result"></div>`, () => {});

  const sync = () => { $("#fix-pick", form).hidden = form.elements.how.value !== "me"; };
  [...form.querySelectorAll("input[name=how]")].forEach((r) => (r.onchange = sync));
  form.elements.photos.onchange = () => {
    $("#fix-thumbs", form).innerHTML = [...form.elements.photos.files].map((f) => `<img src="${URL.createObjectURL(f)}" alt="">`).join("");
  };
  // Review step: untick wrong guesses / add the right problem, then make a trial (your original isn't touched).
  const drawReview = (s) => {
    const box = $("#fix-result", form), d = s.diagnosis;
    const ids = new Set(d.issues.map((i) => i.id));
    box.innerHTML = `<h3>What it found <span class="small muted">: untick anything that's wrong</span></h3>
      ${d.issues.length ? d.issues.map((i) => `<label class="opt"><input type="checkbox" name="keep" value="${esc(i.id)}" checked>
        <span><b>${esc(i.title)}</b> ${i.confidence != null ? `<span class="tag">${Math.round(i.confidence * 100)}% sure</span>` : ""}
        ${i.evidence ? `<span class="small muted">${esc(i.evidence)}</span>` : ""}</span></label>`).join("")
        : `<p>No clear problem found. ${esc(d.summary || "")} Try a closer, well-lit photo, or add the problem below.</p>`}
      ${d.summary && d.issues.length ? `<p class="small">${esc(d.summary)}</p>` : ""}
      <div class="row two" style="align-items:end">
        <div><label>Add a problem it missed</label><select name="add"><option value="">…</option>${issues
          .filter((i) => !ids.has(i.id)).map((i) => `<option value="${esc(i.id)}">${esc(i.title)}</option>`).join("")}</select></div>
        <div><button type="button" id="fix-replan">Update suggestions</button></div>
      </div>
      ${s.changes.length ? `<h3>Filament changes (for the trial profile)</h3>${changeRows(s.changes)}` : d.issues.length
        ? `<p class="small">No filament setting changes for this; see the print settings and tips below.</p>` : ""}
      ${d.process?.length ? `<h3>Change in Orca's print (process) settings</h3><table class="settings changes">${d.process.map((x) => `<tr>
        <td><b>${esc(x.setting)}</b><div class="small muted">${esc(x.why)}</div></td><td><b>${esc(x.value)}</b>
        ${x.key ? `<div class="small muted">${x.current != null ? `now ${esc(x.current)} · ` : ""}saved in the trial's Walls</div>` : ""}</td></tr>`).join("")}</table>` : ""}
      ${d.issues.some((i) => i.tips?.length) ? `<h3>Tips</h3><ul class="small">${[...new Set(d.issues.flatMap((i) => i.tips || []))]
        .map((t) => `<li>${esc(t)}</li>`).join("")}</ul>` : ""}
      <div class="actions">${s.changes.length || d.process?.some((x) => x.key) ? `<button class="primary" type="button" id="fix-trial">Make a trial profile with these changes</button>` : ""}</div>
      <p class="small muted">The trial is a copy; your original profile isn't touched until you say the trial printed better.</p>`;
    $("#fix-replan", form).onclick = guard(async () => {
      const keep = [...form.querySelectorAll("input[name=keep]:checked")].map((c) => c.value);
      if (form.elements.add.value) keep.push(form.elements.add.value);
      drawReview(await api(`/api/troubleshoots/${s.id}/replan`, { json: { issues: keep } }));
    });
    form.querySelectorAll("input[name=keep]").forEach((c) => (c.onchange = () => $("#fix-replan", form).click()));
    form.elements.add.onchange = () => $("#fix-replan", form).click();
    $("#fix-trial", form)?.addEventListener("click", guard(async () => {
      const t = await api(`/api/troubleshoots/${s.id}/trial`, { method: "POST" });
      $("#dlg").close(); state.current = t.id; show("profiles");
    }));
  };

  $("#fix-go", form).onclick = async () => {
    const box = $("#fix-result", form), btn = $("#fix-go", form);
    const fd = new FormData();
    fd.append("description", form.elements.description.value);
    for (const f of form.elements.photos.files) fd.append("photos", f);
    const me = form.elements.how.value === "me";
    if (me) {
      const picked = [...form.querySelectorAll("input[name=issue]:checked")].map((c) => c.value);
      if (!picked.length) { box.innerHTML = `<p class="small" style="color:var(--bad)">Tick at least one problem.</p>`; return; }
      fd.append("issues", picked.join(","));
      fd.append("use_ai", "false");
    } else if (!form.elements.photos.files.length && !form.elements.description.value.trim()) {
      box.innerHTML = `<p class="small" style="color:var(--bad)">Add a photo or describe the problem.</p>`; return;
    }
    btn.disabled = true;
    box.innerHTML = `<p class="small muted">${me ? "Working it out…" : "The AI is looking at it… (up to a minute without a graphics card)"}</p>`;
    try {
      const first = await api(`/api/profiles/${p.id}/diagnose`, { method: "POST", body: fd });
      drawReview(first);
      renderProfile(p.id);
    } catch (e) {
      box.innerHTML = `<p class="small" style="color:var(--bad)">${esc(e.message)}</p>`;
    } finally { btn.disabled = false; }
  };
}

const WALL_SRC = { manual: ["You set", "manual"], vfa: ["VFA test", "calibrated"], fix: ["Trial", "imported"],
  tested: ["Proven in a print", "tested"], imported: ["Imported", "imported"] };

function wallsCard(p) {
  const w = p.walls || { values: {}, sources: {}, note: "" };
  const check = Object.fromEntries((p.wall_check || []).map((c) => [c.key, c]));
  const rows = state.meta.wall_fields.map((f) => {
    const v = w.values[f.key], src = WALL_SRC[w.sources[f.key]], c = check[f.key];
    return `<tr><td>${esc(f.label)} ${f.unit ? `<span class="muted small">(${esc(f.unit)})</span>` : ""}
        <div class="small muted">Orca: ${esc(f.where)}</div></td>
      <td><input data-wall="${esc(f.key)}" type="text" inputmode="decimal" value="${esc(v ?? "")}" data-orig="${esc(v ?? "")}"
        placeholder="not set"></td>
      <td>${src ? `<span class="src ${src[1]}">${esc(src[0])}</span>` : ""}</td>
      <td class="small">${c ? (c.ok ? `<span style="color:var(--good)">${icon("check")} needs ${c.needs} of ${c.max ?? "?"} mm³/s</span>`
        : `<span style="color:var(--bad)">${icon("alert")} ${esc(c.message)}</span>`) : ""}</td></tr>`;
  }).join("");
  return `<h2>Walls</h2>
    <div class="card walls-card">
      <p class="small muted" style="margin-top:0">What to use for this filament's walls. Orca applies these from its <b>print settings</b>
        (not the filament preset), so set them there when you print with this filament. They're also written into the filament's
        Notes in Orca so you can see them. Your VFA test fills in the outer wall speed.</p>
      <table class="walls-table">${rows}</table>
      <label style="margin-top:8px">Wall notes</label>
      <input data-wall-note value="${esc(w.note || "")}" placeholder="e.g. silk: walls slow and steady">
      <div class="actions"><button type="button" id="pf-walls-save">Save walls</button></div>
    </div>`;
}

const HF_SRC = { calibrated: ["Calibrated", "calibrated"], set: ["You set", "manual"], estimate: ["Estimate", "imported"] };

function highFlowCard(p) {
  const hf = p.high_flow;
  if (!hf) return "";
  const using = hf.toolheads?.length;
  const rows = hf.rows.map((r) => {
    const src = HF_SRC[r.source];
    const mine = r.source === "calibrated" || r.source === "set";
    return `<tr><td>${esc(r.label)} ${r.unit ? `<span class="muted small">(${esc(r.unit)})</span>` : ""}</td>
      <td class="muted">${esc(r.standard ?? "—")}</td>
      <td><input data-hf="${esc(r.key)}" type="text" inputmode="decimal" value="${esc(mine ? r.high_flow : "")}"
        data-orig="${esc(mine ? r.high_flow : "")}" placeholder="${esc(r.high_flow ?? "same")}"></td>
      <td>${src ? `<span class="src ${src[1]}">${esc(src[0])}</span>` : `<span class="small muted">same as standard</span>`}</td></tr>`;
  }).join("");
  // which High flow values are still an estimate or the standard one, and the test that sets each
  const HF_TEST = { filament_max_volumetric_speed: "max_flow", pressure_advance: "pressure_advance",
    nozzle_temperature: "temperature", filament_retraction_length: "retraction", filament_flow_ratio: "flow_yolo" };
  const todo = hf.rows.filter((r) => HF_TEST[r.key] && r.source !== "calibrated" && r.source !== "set");
  const todoHtml = todo.length ? `<div class="hf-todo"><b>Still to calibrate on a high-flow toolhead:</b>
      ${todo.map((r) => `<button type="button" class="chip-btn" data-hf-test="${HF_TEST[r.key]}">${esc(r.label)}${r.source === "estimate" ? " (estimate)" : ""} ›</button>`).join("")}</div>`
    : `<p class="small hf-done">${icon("check")} Every High flow value is calibrated.</p>`;
  const body = `
      ${using ? todoHtml : ""}
      <p class="small muted" style="margin-top:0">A high-flow hotend (like the Phaetus Liber) melts plastic faster, so this filament
        gets its own values there. Orca gets a second preset, <b>${esc(hf.orca_name)}</b>, and a toolhead marked High flow on the
        Printers page loads that one. Max flow starts as an estimate from the maker's lab results; calibrate on a high-flow
        toolhead (pick <b>High flow</b> on the Calibrate page) to replace the estimates. Leave a box empty to use the estimate
        or the standard value.</p>
      ${hf.warning ? `<p class="note bad">${icon("alert")} ${esc(hf.warning)}</p>` : ""}
      ${using ? `<p class="small">High-flow toolheads: ${hf.toolheads.map((t) => `<span class="chip">${esc(t.printer.split(" (")[0])} T${t.toolhead}</span>`).join(" ")}</p>` : ""}
      <table class="walls-table hf-table"><tr><th></th><th class="with-icon">${nozzleIcon("standard", 16)} Standard</th><th class="with-icon">${nozzleIcon("high_flow", 16)} High flow</th><th></th></tr>${rows}</table>
      <div class="actions"><button type="button" id="pf-hf-save">Save high flow values</button></div>`;
  return using || hf.calibrated
    ? `<h2 class="with-icon">${nozzleIcon("high_flow", 22)} High flow hotend</h2><div class="card walls-card">${body}</div>`
    : `<details class="quiet hf-details"><summary class="with-icon">${nozzleIcon("high_flow", 18)} High flow hotend values</summary><div class="card walls-card">${body}</div></details>`;
}

function wireHighFlow(p, el) {
  $$("[data-hf-test]", el).forEach((b) => (b.onclick = () => {
    state.calProfile = p.id; state.calTest = b.dataset.hfTest; state.calNozzle = "high_flow"; show("calibrate");
  }));
  const btn = $("#pf-hf-save", el);
  if (!btn) return;
  btn.onclick = guard(async () => {
    const values = {};
    for (const i of $$("input[data-hf]", el)) {
      const v = i.value.trim().replace(",", ".");
      if (v === i.dataset.orig) continue;
      if (v && !Number.isFinite(Number(v))) throw new Error(`${v} isn't a number`);
      values[i.dataset.hf] = v ? Number(v) : null;
    }
    await api(`/api/profiles/${p.id}/high-flow`, { method: "PUT", json: { values } });
    toast("High flow values saved.");
    renderProfile(p.id);
  });
}

function wireWalls(p, el) {
  const btn = $("#pf-walls-save", el);
  if (!btn) return;
  btn.onclick = guard(async () => {
    const values = {};
    $$("input[data-wall]", el).forEach((i) => { if (i.value.trim() !== i.dataset.orig) values[i.dataset.wall] = i.value.trim() || null; });
    await api(`/api/profiles/${p.id}/walls`, { method: "PUT", json: { values, note: $("input[data-wall-note]", el).value } });
    toast("Walls saved");
    renderProfile(p.id);
  });
}

/* Look up what others use: Orca's own profiles, and the web read by the AI. */
/* Find settings: compare the profile with Orca's own profiles (and the web), and pick what to use. */
async function lookupDialog(p) {
  const [ls, st] = await Promise.all([api("/api/settings/lookup"), api("/api/ai/status").catch(() => null)]);
  state.aiReady = st?.state === "ready";
  const form = openDialog(`<h2>Find settings</h2>
    <p class="lead">For <b>${esc(p.name.split(" @")[0])}</b>. Orbit looks at what others use for this filament and suggests values.
      Nothing changes until you choose.</p>
    <div class="choice-row">
      <label class="choice"><input type="radio" name="where" value="orca" checked>
        <span><b>Orca's profiles</b><small>Instant, works offline</small></span></label>
      <label class="choice ${state.aiReady ? "" : "off"}"><input type="radio" name="where" value="web" ${state.aiReady ? "" : "disabled"}>
        <span><b>Orca + the web</b><small>${state.aiReady ? `The AI reads pages (${esc(ls.engine)}), about a minute` : "Needs the AI (set it up in the AI tab)"}</small></span></label>
    </div>
    <div class="actions"><button type="button" class="primary" id="lk-go">Find settings</button><button value="cancel" formnovalidate>Close</button></div>
    <div id="lk-out"></div>
    <details class="quiet"><summary>Web search settings</summary>
      <p class="small muted">Without a key Orbit uses DuckDuckGo, which sometimes blocks apps. A free Brave Search API key (2,000
        searches a month) is more reliable. It's stored only on this computer.</p>
      <div class="row"><div><label>Brave Search API key</label><input id="lk-key" type="password" placeholder="${ls.brave_key_set ? "saved (leave blank to keep)" : "optional"}"></div></div>
      <div class="actions"><button type="button" id="lk-key-save">Save key</button>${ls.brave_key_set ? `<button type="button" id="lk-key-clear">Remove key</button>` : ""}</div>
    </details>`, () => {});
  $("#lk-key-save", form).onclick = guard(async () => {
    const v = $("#lk-key", form).value.trim();
    if (!v) return toast("Paste a key first", true);
    await api("/api/settings/lookup", { method: "PUT", json: { brave_key: v } });
    toast("Saved"); lookupDialog(p);
  });
  if ($("#lk-key-clear", form)) $("#lk-key-clear", form).onclick = guard(async () => {
    await api("/api/settings/lookup", { method: "PUT", json: { brave_key: null } }); toast("Removed"); lookupDialog(p);
  });
  $("#lk-go", form).onclick = guard(async () => {
    const web = form.elements.where.value === "web", btn = $("#lk-go", form);
    btn.disabled = true; btn.textContent = web ? "Searching… about a minute" : "Looking…";
    let r;
    try { r = await api(`/api/profiles/${p.id}/lookup`, { json: { web } }); }
    finally { btn.disabled = false; btn.textContent = "Search again"; }
    showLookup(form, p, r);
  });
}

function showLookup(form, p, r) {
  const confOf = (src) => { const [k, c] = String(src || "baseline").split(":");
    return c ? Number(c) : (state.meta.source_confidence[k] ?? 40); };
  const fmt = (v) => (v == null ? "—" : Number(v) === Math.round(v) ? String(Math.round(v)) : String(+Number(v).toFixed(3)));
  const level = (c) => (c >= 70 ? "high" : c >= 45 ? "medium" : "low");
  const rows = Object.entries(r.settings).map(([key, c]) => {
    const mine = ["calibrated", "tested"].includes(c.current_source);
    const same = fmt(c.value) === fmt(c.current);
    const group = same ? "same" : mine ? "mine" : c.confidence > confOf(c.current_source) ? "better" : "other";
    return { key, c, mine, group };
  });
  const by = (g) => rows.filter((x) => x.group === g);
  const unit = (label) => { const m = /\(([^)]+)\)\s*$/.exec(label); return m ? m[1] : ""; };
  const name = (label) => label.replace(/\s*\([^)]+\)\s*$/, "");
  const row = ({ key, c, mine, group }) => `<label class="lk-row ${mine ? "mine" : ""}">
      <input type="checkbox" data-lk="${esc(key)}" ${group === "better" ? "checked" : ""} ${mine ? "data-mine" : ""}>
      <span class="lk-name">${esc(name(c.label))}${unit(c.label) ? ` <small>${esc(unit(c.label))}</small>` : ""}</span>
      <span class="lk-change"><span class="now" title="Yours now">${esc(fmt(c.current))}</span><span class="arrow">→</span><b class="new">${esc(fmt(c.value))}</b></span>
      <span class="lk-why"><span class="pill ${level(c.confidence)}">${{ high: "High", medium: "Medium", low: "Low" }[level(c.confidence)]} · ${c.confidence}%</span>
        <small>${c.agree} of ${c.of} source${c.of > 1 ? "s" : ""} agree${c.from.length > 1 ? `: ${c.from.map((f) => `${esc(fmt(f.value))}<sup>${f.source + 1}</sup>`).join(", ")}` : ` <sup>${c.from[0]?.source + 1}</sup>`}
        · yours is ${c.current_source ? srcTag(c.current_source) : "unset"}</small>
        ${mine ? `<small class="warn-text">Your own ${c.current_source === "tested" ? "tested value" : "calibration"}: tick only if you want to replace it.</small>` : ""}</span>
    </label>`;
  const section = (title, hint, list, open = true) => list.length ? `<div class="lk-group"><div class="lk-head"><b>${title}</b>
      <span class="small muted">${hint}</span></div>${open ? list.map(row).join("") : ""}</div>` : "";
  const better = by("better"), same = by("same");
  $("#lk-out", form).innerHTML = `
    ${r.notes.map((n) => `<p class="note">${esc(n)}</p>`).join("")}
    ${!rows.length ? `<div class="empty-state"><b>Nothing found</b> for ${esc([r.filament.brand, r.filament.name].filter(Boolean).join(" "))}.
        ${r.filament.brand ? "" : "Add the brand on the filament so Orca's brand profiles can be matched."}</div>` : `
    <div class="lk-summary"><b>${better.length ? `${better.length} suggested change${better.length > 1 ? "s" : ""}` : "No changes needed"}</b>
      from ${r.sources.length} source${r.sources.length === 1 ? "" : "s"}${same.length ? `, ${same.length} already match yours` : ""}.
      <span class="lk-select">Select <button type="button" class="link" data-sel="better">suggested</button>
        <button type="button" class="link" data-sel="all">all</button> <button type="button" class="link" data-sel="none">none</button></span></div>
    ${section("Suggested changes", "more trustworthy than what you have now", better)}
    ${section("Other suggestions", "less certain than your current values", by("other"))}
    ${section("Your calibrations", "kept unless you tick them", by("mine"))}
    ${same.length ? `<p class="small muted">Already the same as yours: ${same.map((x) => esc(name(x.c.label))).join(", ")}.</p>` : ""}
    <div class="sticky-actions"><button type="button" class="primary" id="lk-apply"></button>
      <span class="small muted">Then install it into Orca again to use the new values.</span></div>`}
    ${r.sources.length ? `<details class="quiet"><summary>Where these came from (${r.sources.length})</summary>
      <ol class="small lk-sources">${r.sources.map((s) => `<li>
        ${s.url ? `<a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.title)}</a>` : esc(s.title)}
        <span class="muted">· ${esc({ orca: "OrcaSlicer's own profile", maker: "the maker's site", community: "Printables/MakerWorld",
          forum: "forum / Reddit", web: "website" }[s.kind] || s.kind)} · for ${esc(s.fits)}</span></li>`).join("")}</ol>
      <p class="small muted"><b>How sure is it?</b> Each source counts by how trustworthy it is (the maker's own site most, then
        Orca's profiles, Printables/MakerWorld, forums, other sites), a bit more when it's for your printer. The more of that weight
        agrees, the higher the confidence, up to 90%. Only your own calibration or a real print reaches 100%.</p>
      <p class="small muted">Searched for: ${esc(r.query)}</p></details>` : ""}`;
  const apply = $("#lk-apply", form);
  if (!apply) return;
  const count = () => {
    const n = $$("[data-lk]:checked", form).length;
    apply.textContent = n ? `Use ${n} selected` : "Select values to use";
    apply.disabled = !n;
  };
  $$("[data-lk]", form).forEach((b) => (b.onchange = count));
  $$("[data-sel]", form).forEach((b) => (b.onclick = () => {
    $$("[data-lk]", form).forEach((x) => { x.checked = b.dataset.sel === "all" ? !x.hasAttribute("data-mine")
      : b.dataset.sel === "better" ? rows.find((y) => y.key === x.dataset.lk).group === "better" : false; });
    count();
  }));
  count();
  apply.onclick = guard(async () => {
    const values = {}, confidence = {}, replace_mine = [];
    $$("[data-lk]:checked", form).forEach((b) => {
      const k = b.dataset.lk;
      values[k] = r.settings[k].value; confidence[k] = r.settings[k].confidence;
      if (b.hasAttribute("data-mine")) replace_mine.push(k);
    });
    if (replace_mine.length && !confirm(`Replace your own ${replace_mine.length > 1 ? "calibrations" : "calibration"} with the looked-up value? (The old one stays in the profile's history.)`)) return;
    const res = await api(`/api/profiles/${p.id}/lookup/apply`, { json: { values, confidence, replace_mine } });
    toast(`Updated ${res.changed.length} setting${res.changed.length === 1 ? "" : "s"}.`);
    $("#dlg").close();
    renderProfile(p.id);
  });
}

function todoPanel(p) {
  const todo = p.confidence.todo || [];
  if (!todo.length) {
    return `<div class="notes" style="border-left:3px solid var(--good)"><b>100% — every key setting is calibrated or proven in a print.</b></div>`;
  }
  const label = (k) => state.meta.fields.find((f) => f.key === k)?.label || k;
  const testTitle = (id) => state.meta.tests.find((t) => t.id === id)?.title || id;
  const confirmable = todo.filter((t) => !t.test).map((t) => t.key);
  return `<div class="notes todo">
    <b>To reach 100%</b> <span class="muted small">(biggest gains first)</span>
    <ul>${todo.map((t) => `<li>
      <span class="gain">+${t.gain}%</span> <b>${esc(label(t.key))}</b>
      ${srcTag(t.source)}
      ${t.test
        ? `<button class="link" data-run-test="${esc(t.test)}">Run ${esc(testTitle(t.test))}</button>
           <span class="muted small">or</span> <button class="link" data-confirm="${esc(t.key)}">it's proven in a print</button>`
        : `<button class="link" data-confirm="${esc(t.key)}">${icon("check")} It worked in a print</button>
           ${t.tip ? `<div class="small muted">${esc(t.tip)}</div>` : ""}`}
    </li>`).join("")}</ul>
    ${confirmable.length > 1 ? `<button data-confirm="${esc(confirmable.join(","))}">${icon("check")} All of these worked in a real print</button>` : ""}
  </div>`;
}

async function qrDialog(p) {
  const qs = await api("/api/settings/qr");
  let size = 0, style = "two_colour", thickness = 5, code = "full";
  const form = openDialog(`<h2>Print a QR swatch</h2>
    <p class="small muted">A plate with a QR code on top. Scan it with your phone or the app's <b>Scan swatch</b> to bring this
      filament up: is it in the app, is it in Orca, and which toolhead is it in.</p>
    <div class="qr-wrap"><div id="qr-img" class="qr-img"></div>
      <div style="flex:1;min-width:220px">
        <div><label>What the code holds</label><select name="code">
          <option value="full">Full settings: works on anyone's phone or app</option>
          <option value="short">Quick scan: just the name (smaller plate, only for this app)</option></select></div>
        <div class="row two">
          <div><label>Style</label><select name="style">
            <option value="two_colour">Two-colour (best scanning)</option>
            <option value="hollow">Hollowed out (one colour)</option></select></div>
          <div><label>Size (mm)</label><input name="size" type="number" min="30" max="250" step="1" value=""></div>
          <div><label>Thickness (mm)</label><input name="thickness" type="number" min="2" max="10" step="0.5" value="5"></div>
        </div>
        <div><label>Text printed under the code (blank for none)</label><input name="label" maxlength="80"></div>
        <p class="small" id="qr-info"></p>
        <p class="small muted" id="qr-style-tip"></p>
      </div>
    </div>
    <div class="actions"><a class="btn primary" id="qr-dl" href="#">Download .3mf</a>
      <a class="btn" id="qr-open" href="#" target="_blank" rel="noopener">Open the scan page</a>
      <button value="cancel" formnovalidate>Close</button></div>
    <details style="margin-top:14px"><summary class="small">Where the QR code points</summary>
      <p class="small muted">The scan page lives in your GitHub repo's <code>docs</code> folder. Turn it on once: GitHub → your repo →
        Settings → Pages → Source: <b>Deploy from a branch</b>, Branch: <b>main</b>, folder <b>/docs</b> → Save.</p>
      <label>Scan page address</label><input id="qr-base" value="${esc(qs.base_url)}">
      <div class="actions"><button type="button" id="qr-base-save">Save address</button></div>
    </details>`, () => {});
  const tips = {
    two_colour: "In Orca, give the “QR code and name (second colour)” part a dark matte filament in another toolhead. Phones read best with a matte, light base: silk and other shiny filaments reflect light and make the code hard to read, so if this filament is silk, try a white or grey matte plate with a small strip of the silk on the side. Turn ironing off for the top.",
    hollow: "One colour: the dark squares are cut almost all the way through, so their shadows make the code. Scan in even light; a lighter filament works best.",
  };
  const refresh = guard(async () => {
    if (form.elements.code.value !== code) { code = form.elements.code.value; form.elements.size.value = ""; }
    size = Number(form.elements.size.value) || 0;  // 0 = the smallest plate with 1.5 mm squares
    style = form.elements.style.value;
    thickness = Number(form.elements.thickness.value) || 5;
    const q = await api(`/api/profiles/${p.id}/qr?size=${size || 30}&code=${code}`);
    if (!form.elements.size.value) form.elements.size.placeholder = `${q.min_size_mm} (smallest)`;
    if (form.elements.label.dataset.init !== "1") { form.elements.label.value = q.label; form.elements.label.dataset.init = "1"; }
    $("#qr-img", form).innerHTML = q.svg;
    $("#qr-info", form).innerHTML = `${q.modules}×${q.modules} QR on a <b>${q.size_mm} mm</b> plate, <b>${q.module_mm} mm</b> per square.
      ${size && size < q.min_size_mm ? `<span style="color:var(--warn)">Made bigger than ${size} mm so no square is under ${q.min_module_mm} mm.</span>`
        : `<span class="muted">Squares are never under ${q.min_module_mm} mm, so phones can read them off a print.</span>`}`;
    $("#qr-style-tip", form).textContent = tips[style];
    $("#qr-dl", form).href = `/api/profiles/${p.id}/swatch.3mf?style=${style}&size=${q.size_mm}&thickness=${thickness}&code=${code}` +
      `&label=${encodeURIComponent(form.elements.label.value)}`;
    $("#qr-open", form).href = q.url;
  });
  form.oninput = (ev) => { if (ev.target.id !== "qr-base") refresh(); };
  $("#qr-base-save", form).onclick = guard(async () => {
    await api("/api/settings/qr", { method: "PUT", json: { base_url: $("#qr-base", form).value } });
    toast("Saved"); refresh();
  });
  refresh();
}

const renderProfile = guard(async (id) => {
  await loadPrinters();
  const p = await api(`/api/profiles/${id}`);
  const el = $("#profile-detail");
  const conf = p.confidence;
  const fields = state.meta.fields;
  const known = new Set(fields.map((f) => f.key));
  const groups = [...new Set(fields.map((f) => f.group))];
  const extra = Object.keys(p.settings).filter((k) => !known.has(k)).sort();

  const row = (key, label, unit, step) => {
    const val = p.settings[key];
    const src = p.sources[key];
    const c = conf.settings[key];
    const isText = typeof val === "string" && isNaN(Number(val));
    const range = c && c.low != null && src !== "calibrated"
      ? `<span class="range">likely ${c.low}–${c.high}</span>` : "";
    return `<tr><td>${esc(label)} ${unit ? `<span class="muted small">(${esc(unit)})</span>` : ""}</td>
      <td><input data-key="${esc(key)}" ${isText ? "" : `type="text" inputmode="decimal"`} value="${esc(val ?? "")}"
         data-orig="${esc(val ?? "")}" ${step ? `data-step="${step}"` : ""}></td>
      <td>${src ? srcTag(src) : ""}</td>
      <td>${range}</td></tr>`;
  };

  // bed plates the way Orca shows them: one row per plate, first layer and other layers side by side
  const cell = (key) => {
    const val = p.settings[key];
    return `<input data-key="${esc(key)}" type="text" inputmode="decimal" value="${esc(val ?? "")}" data-orig="${esc(val ?? "")}"
      data-step="1" aria-label="${esc(fields.find((f) => f.key === key)?.label || key)}">`;
  };
  const plateTable = (fs) => `<h3>Bed temperature <span class="small muted">(°C; 0 = not for this plate)</span></h3>
    <table class="settings plates"><tr><th></th><th>First layer</th><th>Other layers</th><th></th></tr>
    ${fs.filter((f) => !f.key.endsWith("_initial_layer")).map((f) => `<tr><td>${esc(f.label)}</td>
      <td>${cell(f.key + "_initial_layer")}</td><td>${cell(f.key)}</td>
      <td>${p.sources[f.key] ? srcTag(p.sources[f.key]) : ""}</td></tr>`).join("")}</table>`;

  const sp = p.speed;
  const tab = state.profileTab || "overview";
  el.innerHTML = `
    <div class="hero">
      <div class="gauge" style="--v:${conf.overall};--gc:${gaugeColour(conf.overall)}" title="How sure Orbit is about these settings overall"><span>${conf.overall}%</span></div>
      <div class="hero-main">
        <input id="pf-name" class="title-input" value="${esc(p.name)}" aria-label="Profile name">
        <div class="chips">
          <span class="chip" title="Its name in OrcaSlicer">Orca: ${esc(p.orca_name)}</span>
          <span id="pf-orca-status" class="chip orca-status"></span>
          ${p.loaded_in?.length ? `<span class="chip live">Loaded in ${p.loaded_in.map((l) => `${esc(l.printer.split(" (")[0])} T${l.toolhead}`).join(", ")}</span>` : ""}
          ${p.linked?.length ? `<button type="button" class="chip linked" id="pf-linked" title="Calibrations are shared with: ${esc(p.linked.map((l) => l.name).join(", "))}">🔗 Linked with ${p.linked.length}</button>` : ""}
        </div>
      </div>
    </div>

    <div class="actions main-actions">
      <button class="primary save-btn" id="pf-save" hidden>Save changes</button>
      <button class="primary" id="pf-install">Add to Orca</button>
      <button id="pf-cal">Calibrate</button>
      <button id="pf-lookup" title="See what Orca's own profiles and people online use for this filament">Find settings</button>
      <button id="pf-fix">Fix a print problem</button>
      <details class="menu"><summary class="btn">More</summary><div class="menu-pop">
        <button type="button" id="pf-share">Share with a friend</button>
        <button type="button" id="pf-qr">Print QR swatch</button>
        <a class="btn" href="/api/profiles/${p.id}/export">Export .json</a>
        <button type="button" id="pf-preview">Show JSON</button>
        <button type="button" id="pf-rebuild" title="Recalculate from material, specs and printer. Your edits and calibrations are kept.">Rebuild from specs</button>
        <button type="button" id="pf-link" title="Filaments that print alike share calibration results">Link with similar profiles</button>
        <button type="button" id="pf-dup">Duplicate</button>
        <button type="button" id="pf-uninstall" hidden>Remove from Orca</button>
        <button type="button" class="danger" id="pf-del">Delete</button>
      </div></details>
    </div>

    ${trialBanner(p)}

    <div class="seg" role="tablist">
      ${[["overview", "Overview"], ["settings", "Settings"], ["history", "History"]].map(([k, l]) =>
        `<button type="button" role="tab" data-ptab="${k}" class="${tab === k ? "active" : ""}">${l}</button>`).join("")}
    </div>

    <div class="ptab" data-pane="overview" ${tab === "overview" ? "" : "hidden"}>
      ${todoPanel(p)}
      <h2>Speed</h2>
      <div class="stats">
        <div><small>Fastest at ${sp.layer_height} mm layers × ${sp.line_width} mm lines</small><b>${sp.effective_max_speed ?? "?"} mm/s</b></div>
        <div><small>Filament flow allows</small><b>${sp.flow_limited_speed ?? "?"} mm/s</b></div>
        <div><small>Printer max</small><b>${sp.machine_max_speed ?? "?"} mm/s</b></div>
        <div><small>Limited by</small><b>${esc(sp.limited_by || "?")}</b></div>
      </div>
      ${spoolsCard(p)}
      ${wallsCard(p)}
      ${highFlowCard(p)}
      ${p.notes?.length ? `<div class="notes"><ul>${p.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul></div>` : ""}
    </div>

    <div class="ptab" data-pane="settings" ${tab === "settings" ? "" : "hidden"}>
      <p class="small muted">Edit any value: a <b>Save changes</b> button appears at the top. If it's in Orca, its presets there (normal and HF) are updated too
        when "keep them up to date" is on in Settings → Orca; otherwise press <b>Update in Orca</b>. The HF preset shares
        everything except its High flow values below.</p>
      <div class="row two">
        <div><label>Printer</label><select id="pf-printer">${printerOptions(p.printer_id)}</select></div>
        <div><label>Orca parent preset</label><input id="pf-inherits" value="${esc(p.inherits || "")}"
          title="The Orca system preset this inherits from. Leave blank for a standalone preset."></div>
      </div>
      <details class="quiet"><summary>What do the coloured tags mean?</summary>
        <div class="legend">${Object.entries(SRC_LABEL).map(([k, v]) => `<span class="src ${k}">${v}</span>`).join("")}</div>
        <p class="small muted">Each value shows where it came from. Your own calibrations and proven prints are the most trustworthy;
          material defaults the least. "likely" shows the range the value probably falls in.</p></details>
      ${groups.map((g) => {
        if (g === "Bed temperature") return plateTable(fields.filter((f) => f.group === g));
        const rows = fields.filter((f) => f.group === g).map((f) => row(f.key, f.label, f.unit, f.step)).join("");
        return `<h3>${esc(g)}</h3><table class="settings">${rows}</table>`;
      }).join("")}
      ${extra.length ? `<h3>Other settings</h3><table class="settings">${extra.map((k) => row(k, k, "", null)).join("")}</table>` : ""}
    </div>

    <div class="ptab" data-pane="history" ${tab === "history" ? "" : "hidden"}>
      ${p.troubleshoots?.length ? `<h2>Print problems</h2>${p.troubleshoots.map(problemCard).join("")}` : ""}
      <h2>Calibrations</h2>
      ${p.calibrations.length ? p.calibrations.map(calCard).join("") : `<p class="muted">No calibrations yet.</p>`}
      <h2>Changes</h2>
      <ul class="history">${p.versions.map((v, i) => `<li>${esc(fmtDate(v.created))} — ${esc(v.reason || "")}
        ${i > 0 ? `<button class="link" data-restore="${v.id}">restore</button>` : `<span class="tag">current</span>`}</li>`).join("")}</ul>
      ${p.exports.length ? `<h2>Exports</h2><ul class="history">${p.exports.map((x) =>
        `<li>${esc(fmtDate(x.created))} — ${esc(x.target)}</li>`).join("")}</ul>` : ""}
    </div>
  `;
  $$("[data-ptab]", el).forEach((b) => (b.onclick = () => {
    state.profileTab = b.dataset.ptab;
    $$("[data-ptab]", el).forEach((x) => x.classList.toggle("active", x === b));
    $$("[data-pane]", el).forEach((x) => (x.hidden = x.dataset.pane !== b.dataset.ptab));
  }));
  $$(".menu-pop button, .menu-pop a", el).forEach((b) => b.addEventListener("click", () => b.closest("details").open = false));
  // Save appears once something changed: the name, printer, parent preset or any setting
  const dirty = () => { $("#pf-save", el).hidden = false; };
  ["#pf-name", "#pf-printer", "#pf-inherits"].forEach((sel) => $(sel, el).addEventListener("input", dirty));
  $$("table.settings input", el).forEach((inp) => inp.addEventListener("input", dirty));

  $$("table.settings input", el).forEach((inp) =>
    (inp.oninput = () => inp.classList.toggle("changed", inp.value !== inp.dataset.orig)));

  $("#pf-save").onclick = guard(async () => {
    const settings = {};
    $$("table.settings input.changed", el).forEach((inp) => {
      const v = inp.value.trim();
      settings[inp.dataset.key] = v === "" ? null : (isNaN(Number(v)) ? v : Number(v));
    });
    await api(`/api/profiles/${p.id}`, { method: "PUT", json: {
      name: $("#pf-name").value, inherits: $("#pf-inherits").value,
      printer_id: Number($("#pf-printer").value) || 0, settings } });
    toast("Saved");
    loadProfiles();
  });
  $("#pf-rebuild").onclick = guard(async () => {
    await api(`/api/profiles/${p.id}`, { method: "PUT", json: { printer_id: Number($("#pf-printer").value) || 0 } });
    await api(`/api/profiles/${p.id}/rebuild`, { method: "POST" });
    toast("Rebuilt");
    loadProfiles();
  });
  $("#pf-link").onclick = guard(() => linkDialog(p));
  if ($("#pf-linked")) $("#pf-linked").onclick = guard(() => linkDialog(p));
  $("#pf-dup").onclick = guard(async () => {
    const d = await api(`/api/profiles/${p.id}/duplicate`, { method: "POST" });
    if (d.orca_added) toast(d.orca_added);
    state.current = d.id;
    loadProfiles();
  });
  $("#pf-del").onclick = guard(async () => {
    if (!confirm(`Delete profile "${p.name}" from this app?`)) return;
    const st = await api(`/api/profiles/${p.id}/orca-status`).catch(() => null);
    if (st?.installed && confirm("It's also installed in Orca. Remove it from Orca too? (OK = remove, Cancel = leave it in Orca)")) {
      await api(`/api/profiles/${p.id}/uninstall`, { method: "POST" });
    }
    await api(`/api/profiles/${p.id}`, { method: "DELETE" });
    state.current = null;
    $("#profile-detail").innerHTML = `<p class="muted">Deleted.</p>`;
    loadProfiles();
  });
  $("#pf-qr").onclick = () => qrDialog(p);
  $("#pf-share").onclick = () => shareDialog(p);
  $("#pf-add-spool") && ($("#pf-add-spool").onclick = () => spoolForm({ profile_id: p.id }, () => renderProfile(p.id)));
  wireWalls(p, el);
  wireHighFlow(p, el);
  $("#pf-fix").onclick = () => fixDialog(p);
  $("#pf-lookup").onclick = () => lookupDialog(p);
  $$("[data-trial]", el).forEach((b) => (b.onclick = guard(async () => {
    const result = b.dataset.trial;
    if (result === "not_better" && !confirm("Delete this trial profile? The original stays as it was.")) return;
    const r = await api(`/api/profiles/${p.id}/trial/result`, { json: { result } });
    toast(result === "better" ? "Changes copied into the original and marked proven in a print"
      : result === "keep" ? "Kept as its own profile" : "Trial deleted; the original is unchanged");
    state.current = r.id || null;
    loadProfiles();
  })));
  $$("[data-open-profile]", el).forEach((b) => (b.onclick = () => {
    state.current = Number(b.dataset.openProfile); loadProfiles();
  }));
  $$("[data-run-test]", el).forEach((b) => (b.onclick = () => {
    state.calProfile = p.id; state.calTest = b.dataset.runTest; show("calibrate");
  }));
  $$("[data-confirm]", el).forEach((b) => (b.onclick = guard(async () => {
    const keys = b.dataset.confirm.split(",");
    await api(`/api/profiles/${p.id}/confirm`, { json: { keys } });
    toast("Marked as proven in a print");
    loadProfiles();
  })));
  $("#pf-preview").onclick = guard(async () => {
    const j = await api(`/api/profiles/${p.id}/preview`);
    openDialog(`<h2>Orca preset preview</h2><pre class="json">${esc(JSON.stringify(j, null, 2))}</pre>
      <div class="actions"><button value="cancel">Close</button></div>`, () => {});
  });
  $("#pf-install").onclick = guard(async () => {
    const b = $("#pf-install");
    if (b.dataset.state === "in") {  // "✓ In Orca": click takes it out again (backed up in Orca snapshots)
      const r = await api(`/api/profiles/${p.id}/uninstall`, { method: "POST" });
      toast(r.message);
      showOrcaStatus(p);
    } else if (b.dataset.state === "stale") {  // update what's there: the same presets
      const r = await api(`/api/profiles/${p.id}/install`, { json: { target_dir: state.meta.orca_active_dir || state.meta.orca_filament_dirs[0],
        which: b.dataset.kinds === "standard,high_flow" ? "both" : b.dataset.kinds } });
      toast(r.message);
      showOrcaStatus(p);
    } else installDialog(p);
  });
  $("#pf-uninstall").onclick = guard(async () => {
    if (!confirm(`Remove "${p.orca_name || p.name}" from Orca? It stays in this app, and the Orca file is backed up in Orca snapshots.`)) return;
    const r = await api(`/api/profiles/${p.id}/uninstall`, { method: "POST" });
    toast(r.message);
    showOrcaStatus(p);
  });
  showOrcaStatus(p);
  $("#pf-cal").onclick = () => { state.calProfile = p.id; show("calibrate"); };
  $$("[data-restore]", el).forEach((b) => (b.onclick = guard(async () => {
    await api(`/api/profiles/${p.id}/restore/${b.dataset.restore}`, { method: "POST" });
    toast("Restored");
    loadProfiles();
  })));
});

// "remove entry" on calibration results: one handler for every page that shows them.
document.addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-delcal]");
  if (!b) return;
  ev.preventDefault();
  const applied = b.dataset.applied === "1";
  const refresh = () => {
    if ($("#view-calibrate").classList.contains("active")) renderCalTest();
    else if (state.current) renderProfile(state.current);
  };
  openDialog(`<h2>Remove this result?</h2>
    ${applied ? `<p>This result changed the profile. You can undo that change too, or keep the new value and just remove the log entry.</p>
      <p class="small muted">Undo only touches the values this calibration set, and skips any you've edited again since.</p>`
      : `<p>This result was only logged, so the profile won't change.</p>`}
    <div class="actions">
      ${applied ? `<button class="primary" value="undo">Remove and undo the change</button>` : ""}
      <button class="${applied ? "" : "primary"}" value="remove">${applied ? "Just remove the entry" : "Remove"}</button>
      <button value="cancel" formnovalidate>Cancel</button></div>`,
  async (_fd, _form, choice) => {
    const undo = choice === "undo";
    const r = await api(`/api/calibrations/${b.dataset.delcal}?undo=${undo}`, { method: "DELETE" });
    const names = (keys) => keys.map((k) => state.meta.fields.find((f) => f.key === k)?.label || k).join(", ");
    toast(undo ? (r.reverted.length ? `Removed and undid: ${names(r.reverted)}` : "Removed (nothing left to undo)")
      + (r.kept.length ? `. Kept your later edits to ${names(r.kept)}` : "") : "Entry removed");
    refresh();
  });
});

function calCard(c) {
  const t = state.meta.tests.find((x) => x.id === c.test);
  return `<div class="card" style="margin-bottom:8px">
    <div class="title">${esc(t?.title || c.test)} <span class="muted small">${esc(fmtDate(c.created))}</span>
      ${c.applied ? `<span class="src calibrated">applied</span>` : `<span class="tag">logged only</span>`}</div>
    ${c.setting ? `<div class="small">${esc(c.setting)}: ${esc(c.old_value ?? "—")} → <b>${esc(c.new_value ?? "—")}</b></div>` : ""}
    ${c.notes ? `<div class="small muted">${esc(c.notes)}</div>` : ""}
    ${c.photos?.length ? `<div class="photos">${c.photos.map((ph) =>
      `<a href="/photos/${encodeURIComponent(ph)}" target="_blank"><img src="/photos/${encodeURIComponent(ph)}" alt="calibration photo"></a>`).join("")}</div>` : ""}
    <button type="button" class="link small" data-delcal="${c.id}" data-applied="${c.applied ? 1 : 0}">remove entry</button>
  </div>`;
}

async function showOrcaStatus(p) {
  const box = $("#pf-orca-status"), btn = $("#pf-install"), rm = $("#pf-uninstall");
  if (!box) return;
  let st;
  try { st = await api(`/api/profiles/${p.id}/orca-status`); } catch { return; }
  if (!$("#pf-orca-status") || state.current !== p.id) return;  // moved on to another profile
  const n = st.copies.length, kinds = st.kinds || [], ok = st.all_up_to_date;
  const what = kinds.length === 2 ? " (normal + HF)" : kinds[0] === "high_flow" ? " (HF only)" : "";
  box.className = "chip orca-status " + (!kinds.length ? "none" : ok ? "ok" : "stale");
  box.textContent = !kinds.length ? "Not in Orca yet"
    : ok ? `✓ In Orca, up to date${what}`
    : n > 1 ? `In Orca ${n} times (Update tidies it up)`
    : `Changed since added${what}: update it`;
  btn.dataset.state = !kinds.length ? "out" : ok ? "in" : "stale";
  btn.dataset.kinds = kinds.join(",");
  btn.textContent = !kinds.length ? "Add to Orca" : ok ? "✓ In Orca" : "Update in Orca";
  btn.title = ok ? "Click to remove it from Orca (the file is backed up in Orca snapshots)" : "";
  rm.hidden = !kinds.length || ok;
  if (st.orca_running && kinds.length && !ok) box.textContent += " (Orca is open: restart it after)";
}

async function installDialog(p) {
  const dirs = state.meta.orca_filament_dirs;
  const st = await api(`/api/profiles/${p.id}/orca-status`).catch(() => ({}));
  // which presets: both when your toolheads are a mix of high flow and standard
  const pick = st.any_high_flow ? (st.has_standard_toolheads ? "both" : "high_flow") : "standard";
  const opt = (v, label, hint) => `<label class="choice"><input type="radio" name="which" value="${v}" ${v === pick ? "checked" : ""}>
    <span><span>${v === "both" ? nozzleIcon("standard", 20) + nozzleIcon("high_flow", 20) : nozzleIcon(v, 20)}</span> <b>${label}</b> <span class="small muted">${hint}</span></span></label>`;
  if (!dirs.length) {
    openDialog(`<h2>Install into Orca</h2>
      <p>Couldn't find OrcaSlicer's user preset folder${state.meta.orca_config_dir ? ` under <code>${esc(state.meta.orca_config_dir)}</code>` : ""}.</p>
      <p>Use <b>Export .json for Orca</b> instead, then in Orca: <b>File → Import → Import Configs…</b> and pick the file.</p>
      <p class="small muted">If Orca lives somewhere else, start this app with the ORCA_CONFIG_DIR environment variable set to that folder.</p>
      <div class="actions"><button value="cancel">Close</button></div>`, () => {});
    return;
  }
  openDialog(`<h2>Add to Orca</h2>
    <label>Which presets</label>
    <div class="choice-row which-row">
      ${opt("standard", "Normal", "for standard hotends")}
      ${opt("high_flow", "High flow", "HF values, for high-flow hotends")}
      ${opt("both", "Both", "when some toolheads are high flow and some aren't")}
    </div>
    <p>Writes <b>${esc(st.in_bundle ? p.name : (p.orca_name || p.name))}</b> into ${st.in_bundle
      ? `Orbit's sub-menu in Orca (<b>Bundle presets</b>)` : "Orca's user filament folder"}. If this profile is already in Orca it's
    updated in place, and any older copies of it (e.g. under its old name, or from an imported bundle) are removed, so it never shows
    up twice. Anything the app replaces or removes is backed up in <b>Settings → Backups → Snapshots</b> first.</p>
    <label>Orca account folder</label>
    <select name="dir">${dirs.map((d) => `<option value="${esc(d)}" ${d === state.meta.orca_active_dir ? "selected" : ""}>${esc(d)}${
      d === state.meta.orca_active_dir ? "  (the one Orca is using now)" : ""}</option>`).join("")}</select>
    <p class="small muted">Orca uses "default" when you're not logged in, and your account's folder when you are. The app picks the one
    Orca is using. <b>Close Orca first</b>, or restart it afterwards: it only reads this folder when it starts.</p>
    ${p.printer?.orca_printer ? `<p class="small muted">It will show up when <b>${esc(p.printer.orca_printer)}</b> is the selected printer.</p>`
      : `<p class="small" style="color:var(--warn)">This profile has no printer, so Orca may not know which printer it's for. Pick one on the profile page.</p>`}
    <div class="actions"><button class="primary" value="go">Add to Orca</button><button value="cancel" formnovalidate>Cancel</button></div>`,
  async (fd) => {
    const r = await api(`/api/profiles/${p.id}/install`, { json: { target_dir: fd.get("dir"), which: fd.get("which") } });
    toast(r.message);
    showOrcaStatus(p);
  });
}

/* ======================= CALIBRATE ======================= */
async function renderCalibrate() {
  state.profiles = await api("/api/profiles");
  const sel = $("#cal-profile");
  if (!state.profiles.length) {
    sel.innerHTML = "";
    $("#cal-body").innerHTML = `<div class="empty">Make a profile first, then come back to calibrate it.</div>`;
    return;
  }
  const pid = state.calProfile && state.profiles.some((p) => p.id === state.calProfile)
    ? state.calProfile : (state.current || state.profiles[0].id);
  state.calProfile = pid;
  sel.innerHTML = state.profiles.map((p) =>
    `<option value="${p.id}" ${p.id === pid ? "selected" : ""}>${esc(p.name)}</option>`).join("");
  await renderCalTest();
}
$("#cal-profile").onchange = () => { state.calProfile = Number($("#cal-profile").value); renderCalTest(); };

const HEIGHT_DIAGRAM = `<svg viewBox="0 0 220 170" class="diagram" role="img" aria-label="Measure from the bed up to where the change happens">
  <rect x="10" y="150" width="200" height="10" rx="2" fill="var(--line)"/>
  <text x="110" y="168" font-size="9" text-anchor="middle" fill="var(--muted)">bed side / bottom of print</text>
  <rect x="70" y="20" width="60" height="130" fill="var(--panel-2)" stroke="var(--muted)"/>
  ${[...Array(12).keys()].map((i) => `<line x1="70" x2="130" y1="${30 + i * 10}" y2="${30 + i * 10}" stroke="var(--line)"/>`).join("")}
  <rect x="70" y="66" width="60" height="10" fill="var(--accent)" opacity=".35"/>
  <line x1="62" x2="134" y1="71" y2="71" stroke="var(--accent)" stroke-width="2" stroke-dasharray="4 3"/>
  <text x="138" y="68" font-size="10" fill="var(--accent)">the change</text>
  <text x="138" y="80" font-size="10" fill="var(--accent)">happens here</text>
  <line x1="40" x2="40" y1="148" y2="73" stroke="var(--text)" stroke-width="1.5" marker-end="url(#arr)" marker-start="url(#arr)"/>
  <text x="34" y="115" font-size="10" fill="var(--text)" text-anchor="middle" transform="rotate(-90 34 115)">measure this</text>
  <defs><marker id="arr" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
    <path d="M0 0L10 5L0 10z" fill="var(--text)"/></marker></defs>
</svg>`;

const renderCalTest = guard(async () => {
  const p = await api(`/api/profiles/${state.calProfile}`);
  const tests = state.meta.tests;
  const done = new Set(p.calibrations.filter((c) => c.applied || c.test === "vfa").map((c) => c.test));
  if (!state.calTest) state.calTest = (tests.find((t) => !done.has(t.id) && !t.alt) || tests[0]).id;
  const t = tests.find((x) => x.id === state.calTest);
  const hfRows = Object.fromEntries((p.high_flow?.rows || []).map((r) => [r.key, r]));
  const hfOn = !!(p.high_flow?.toolheads?.length) || state.calNozzle === "high_flow";
  if (!hfOn) state.calNozzle = "standard";
  const onHf = state.calNozzle === "high_flow";
  const cur = !t.setting ? null : onHf ? (hfRows[t.setting]?.high_flow ?? p.settings[t.setting]) : p.settings[t.setting];
  const label = state.meta.fields.find((f) => f.key === t.setting)?.label || t.setting;

  const inputHtml = (i) => {
    const show = i.show_if ? `data-show-if="${esc(i.show_if[0])}=${esc(i.show_if[1])}"` : "";
    if (i.type === "choice") {
      return `<div ${show}><label>${esc(i.label)}</label><select name="${esc(i.key)}">${i.options.map(([v, l]) =>
        `<option value="${esc(v)}" ${v === i.default ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></div>`;
    }
    // Plain text box: accepts any decimal, negatives and comma decimals (0,04). Checked by the server.
    return `<div ${show}><label>${esc(i.label)}</label><input type="text" inputmode="decimal" autocomplete="off"
      name="${esc(i.key)}" value="${esc(i.default ?? "")}" placeholder="${esc(i.placeholder ?? "")}"></div>`;
  };

  $("#cal-body").innerHTML = `
    <p class="muted">Suggested order: temperature → flow → pressure advance → retraction → max flow. Export to Orca between steps so each
    test prints with the latest values.</p>
    <div class="steps">${tests.map((x) => `<div class="step ${x.id === t.id ? "active" : ""} ${done.has(x.id) ? "done" : ""}" data-test="${x.id}">
      <div class="n">${x.alt ? esc(x.alt) : "Step " + x.order}</div><div>${esc(x.title)}</div></div>`).join("")}</div>
    <div class="detail">
      <h2>${esc(t.title)}</h2>
      ${hfOn ? `<div class="hf-pick"><label>Printed on</label>
        <div class="seg">${[["standard", "Standard hotend"], ["high_flow", "High flow hotend"]].map(([v, l]) =>
          `<button type="button" data-cal-nozzle="${v}" class="with-icon ${(state.calNozzle || "standard") === v ? "active" : ""}">${nozzleIcon(v, 20)} ${l}</button>`).join("")}</div>
        <p class="small muted">${onHf ? `The result goes into this filament's <b>High flow</b> values (its "HF …" preset in Orca); the standard ones stay as they are.
          Print the test on a high-flow toolhead with the HF preset selected.` : "The result goes into this filament's normal values."}</p></div>` : ""}
      ${t.setting ? `<p class="small muted">Current ${esc(label)}${onHf ? " on high flow" : ""}: <b>${esc(cur ?? "not set")}</b>
        ${onHf ? (hfRows[t.setting] && hfRows[t.setting].source !== "same" ? srcTag({ estimate: "estimate", set: "manual" }[hfRows[t.setting].source] || hfRows[t.setting].source) : "")
          : p.sources[t.setting] ? srcTag(p.sources[t.setting]) : ""}</p>` : ""}

      <div class="guide">
        <div class="gstep"><span class="num">1</span><div><b>Print it</b>
          <p>In OrcaSlicer: <b>${esc(t.orca_menu)}</b>, with this filament profile selected.</p>
          <ul>${t.setup.map((h) => `<li>${esc(h)}</li>`).join("")}</ul></div></div>
        <div class="gstep"><span class="num">2</span><div><b>What you'll get</b><p>${esc(t.what_you_get)}</p></div></div>
        <div class="gstep"><span class="num">3</span><div><b>How to judge or measure it</b>
          <ul>${t.measure.map((h) => `<li>${esc(h)}</li>`).join("")}</ul>
          ${t.measure_height ? `<div class="diagram-wrap">${HEIGHT_DIAGRAM}
            <p class="small muted">Put one caliper jaw on the bottom of the print and the other at the point where the change happens.
            Measure from the bottom of the print, not the top. A ruler works if you don't have calipers.</p></div>` : ""}</div></div>
        <div class="gstep"><span class="num">4</span><div><b>What to type in</b><p>${esc(t.enter)}</p>
          <p class="example"><b>Example:</b> ${esc(t.example)}</p></div></div>
      </div>

      <form id="cal-form" novalidate>
        <div class="row">${t.inputs.map(inputHtml).join("")}</div>
        <div id="cal-result" class="result muted">Enter your reading to see the new value.</div>
        <label>Photos of the print (optional, for your records${state.meta.photo_tests.includes(t.id) ? ", or for the AI to read" : ""})</label>
        <div class="drop"><input type="file" name="photos" accept="image/*" multiple></div>
        <div id="cal-thumbs" class="photos"></div>
        ${state.meta.photo_tests.includes(t.id) ? `<div class="actions" style="margin-top:6px">
          <button type="button" id="cal-read">Read my photo with the AI</button>
          <span class="small muted">Picks the best ${t.id === "temperature" ? "block" : t.id === "pressure_advance" ? "V (Pattern test only)" : "square"}
            from the photo and fills in its label for you to check. Close-up, straight on, good light.</span></div>
          <div id="cal-ai" class="small"></div>` : ""}
        <label style="margin-top:10px">Notes</label>
        <textarea name="notes" rows="2" placeholder="What you saw, which toolhead, anything odd…"></textarea>
        <label class="opt"><input type="checkbox" name="unsure">
        <span>Not sure: log it with the photos but don't change the profile yet</span></label>
        <div class="actions"><button class="primary" type="submit">Save result</button></div>
      </form>
    </div>
    <h2>Past results for this profile</h2>
    ${p.calibrations.length ? p.calibrations.map(calCard).join("") : `<p class="muted">None yet.</p>`}
  `;

  $$(".step").forEach((s) => (s.onclick = () => { state.calTest = s.dataset.test; renderCalTest(); }));
  $$("[data-cal-nozzle]").forEach((b) => (b.onclick = () => { state.calNozzle = b.dataset.calNozzle; renderCalTest(); }));
  const form = $("#cal-form");
  const visible = (i) => !i.show_if || form.elements[i.show_if[0]].value === i.show_if[1];
  const syncVisible = () => $$("[data-show-if]", form).forEach((el) => {
    const [k, v] = el.dataset.showIf.split("=");
    el.style.display = form.elements[k].value === v ? "" : "none";
  });
  const readInputs = () => Object.fromEntries(t.inputs.filter(visible).map((i) => [i.key, form.elements[i.key].value.trim()]));
  const needsInput = () => t.inputs.filter(visible).some((i) => i.default === undefined && !form.elements[i.key].value.trim());
  const box = $("#cal-result", form);  // this step's own box, so a late reply can't land on the next step
  const preview = async () => {
    if (!form.isConnected) return;
    if (needsInput()) {
      box.className = "result muted"; box.textContent = "Enter your reading to see the new value."; return;
    }
    try {
      const r = await api(`/api/profiles/${p.id}/calibrations/preview`, { json: { test: t.id, inputs: readInputs(), nozzle: state.calNozzle || "standard" } });
      box.className = "result";
      box.innerHTML = (r.setting
        ? `New ${esc(label)}: <b>${esc(r.new)}</b> <span class="muted">(was ${esc(r.old ?? "not set")})</span><br><span class="small muted">${esc(r.explanation)}</span>`
        : esc(r.explanation)) +
        (r.extra?._warning ? `<div class="small" style="color:var(--bad);margin-top:6px">${icon("alert")} ${esc(r.extra._warning)}</div>` : "");
    } catch (e) { box.className = "result"; box.innerHTML = `<span style="color:var(--bad)">${esc(e.message)}</span>`; }
  };
  let timer;
  const onEdit = (ev) => {
    if (ev.target.name === "notes" || ev.target.type === "file" || ev.target.type === "checkbox") return;
    syncVisible();
    clearTimeout(timer);
    timer = setTimeout(preview, 250);
  };
  form.oninput = onEdit;
  form.onchange = onEdit;
  syncVisible();
  if ($("#cal-read", form)) $("#cal-read", form).onclick = guard(async () => {
    if (!form.elements.photos.files.length) return toast("Add a photo of the print first", true);
    const btn = $("#cal-read", form), out = $("#cal-ai", form);
    const fd = new FormData();
    fd.append("test", t.id);
    for (const f of form.elements.photos.files) fd.append("photos", f);
    btn.disabled = true; btn.textContent = "Reading… (up to a minute)";
    try {
      const r = await api(`/api/profiles/${p.id}/calibrations/read-photo`, { method: "POST", body: fd });
      if (r.value == null) {
        out.innerHTML = `<p style="color:var(--bad)">${esc(r.problem)}</p>${r.reason ? `<p class="muted">${esc(r.reason)}</p>` : ""}`;
        return;
      }
      if (t.id === "pressure_advance" && form.elements.method) form.elements.method.value = "pattern";
      form.elements[r.input].value = r.value;
      syncVisible();
      out.innerHTML = `<p>The AI picked <b>${esc(r.value)}</b> <span class="tag">${esc(r.certainty)} certainty</span>.
        ${esc(r.reason)}</p><p class="muted">Labels it read: ${esc(r.labels_seen.join(", ") || "none")}. Check the print yourself
        before saving; if you disagree, change the number.</p>`;
      preview();
    } finally { btn.disabled = false; btn.textContent = "Read my photo with the AI"; }
  });
  form.elements.photos.addEventListener("change", () => {
    $("#cal-thumbs").innerHTML = [...form.elements.photos.files].map((f) =>
      `<img src="${URL.createObjectURL(f)}" alt="">`).join("");
  });
  form.onsubmit = guard(async (ev) => {
    ev.preventDefault();
    clearTimeout(timer);
    if (needsInput() && !form.elements.unsure.checked) { toast("Fill in your reading first", true); return; }
    const fd = new FormData();
    fd.append("test", t.id);
    fd.append("inputs", JSON.stringify(readInputs()));
    fd.append("notes", form.elements.notes.value);
    fd.append("apply", form.elements.unsure.checked ? "false" : "true");
    fd.append("nozzle", state.calNozzle || "standard");
    for (const f of form.elements.photos.files) fd.append("photos", f);
    await api(`/api/profiles/${p.id}/calibrations`, { method: "POST", body: fd });
    toast(form.elements.unsure.checked || !t.setting ? "Logged (profile unchanged)"
      : "Saved and applied. Export to Orca before the next test.");
    const next = tests.find((x) => x.order > t.order && !x.alt);
    state.calTest = next ? next.id : t.id;
    renderCalTest();
  });
  if (!needsInput()) preview();
});

/* ======================= PRINTERS ======================= */
const PRINTER_FIELDS = [
  ["orca_printer", "Orca printer preset name", "text"],
  ["kinematics", "Kinematics", "text"],
  ["toolheads", "Toolheads", "number"],
  ["nozzle_diameter", "Nozzle (mm)", "number"],
  ["max_velocity", "Max speed (mm/s)", "number"],
  ["max_accel", "Max accel (mm/s²)", "number"],
  ["square_corner_velocity", "Square corner velocity", "number"],
  ["nozzle_max_temp", "Hotend max temp (°C)", "number"],
  ["bed_max_temp", "Bed max temp (°C)", "number"],
  ["hotend_max_flow", "Hotend max flow (mm³/s)", "number"],
  ["hf_max_flow", "High flow hotend max flow (mm³/s)", "number"],
  ["max_extrude_cross_section", "Max extrude cross-section", "number"],
  ["bed_x", "Bed X (mm)", "number"], ["bed_y", "Bed Y (mm)", "number"], ["bed_z", "Height (mm)", "number"],
];

async function loadPrinters() { state.printers = await api("/api/printers"); }

async function renderPrinters() {
  await loadPrinters();
  try { state.spoolNames = Object.fromEntries((await api("/api/spools?include_done=true")).map((s) => [s.id, `Spool #${s.number} · ${spoolLeft(s)}`])); } catch {}
  const val = (p, k) => (p.data[k] != null && p.data[k] !== "" ? esc(p.data[k]) : null);
  $("#printer-list").innerHTML = state.printers.map((p) => `
    <div class="card printer">
      <div class="title">${esc(p.name)} ${p.data.orca_link ? `<span class="tag live" title="Settings and loaded filaments follow Orca">Linked to Orca</span>` : ""}</div>
      <div class="p-cols"><div class="p-side">
      <div class="stats compact">
        <div><small>Toolheads</small><b>${val(p, "toolheads") ?? "1"}</b></div>
        <div><small>Nozzle</small><b>${val(p, "nozzle_diameter") ?? "?"} mm</b></div>
        <div><small>Max speed</small><b>${val(p, "max_velocity") ?? "?"}${val(p, "max_velocity") ? " mm/s" : ""}</b></div>
        <div><small>Bed</small><b>${val(p, "bed_x") ?? "?"}×${val(p, "bed_y") ?? "?"}</b></div>
      </div>
      ${(p.data.toolheads || 0) > 0 ? `<h3>Loaded now <span class="hint">Click a toolhead to change it</span></h3><div class="toolheads">${
        [...Array(Number(p.data.toolheads)).keys()].map((i) => { const v = (p.data.loaded || {})[String(i + 1)];
          return `<div class="toolhead static pickable" data-pick-th="${p.id}:${i + 1}" title="Choose what's in T${i + 1}">
            <b>${v?.colour ? `<span class="swatch" style="background:${esc(v.colour)}"></span>` : `<span class="swatch none"></span>`}T${i + 1}${nozzleIcon((p.data.nozzles || {})[String(i + 1)] || "standard", 20)}</b>
            <span class="small">${v ? esc(v.name.split(" @")[0]) : `<span class="muted">empty</span>`}</span>
            ${v?.spool_id ? `<span class="small muted">${esc(state.spoolNames?.[v.spool_id] || "")}</span>` : ""}
            ${v?.source === "orca" ? `<span class="small muted">from Orca${v.profile_id ? "" : " · not in Orbit"}</span>` : ""}
            ${v && (p.data.nozzles || {})[String(i + 1)] === "high_flow" && hfNotFor(v.name) ? `<span class="small hf-warn" title="${esc(hfNotFor(v.name))}">${icon("alert")} not for high flow</span>` : ""}
            ${v ? `<button type="button" class="link small" data-unload="${p.id}:${i + 1}">Unload</button>` : ""}</div>`; }).join("")}</div>` : ""}
      <div class="print-sync" data-sync="${p.id}"><span class="muted small">Checking the printer…</span></div>
      </div><div class="live" data-live="${p.id}" hidden></div></div>
      <div class="upgrades" data-upgrades="${p.id}" hidden></div>
      <details class="quiet"><summary>All printer details</summary>
        <dl class="kv">${PRINTER_FIELDS.map(([k, l]) => `<dt>${esc(l)}</dt><dd>${val(p, k) ?? `<span class="muted">not set</span>`}</dd>`).join("")}</dl>
        ${p.data.notes ? `<p class="small muted">${esc(p.data.notes)}</p>` : ""}
      </details>
      <div class="actions">
        <button data-act="edit" data-id="${p.id}">Edit</button>
        ${p.data.orca_link ? `<button data-act="unlink" data-id="${p.id}">Unlink from Orca</button>`
          : `<button data-act="link" data-id="${p.id}">Link to Orca</button>`}
        <button data-act="cfg" data-id="${p.id}" title="Read temperature and speed limits from a Klipper printer.cfg">Import printer.cfg</button>
        <button class="danger end" data-act="del" data-id="${p.id}">Delete</button>
      </div></div>`).join("") || `<div class="empty"><b>No printers yet.</b> Link one from Orca, or add it by hand.</div>`;
  state.printers.forEach((p) => drawPrintSync(p));
  drawUpgrades();
}

/* ---------- upgrades: the light bar and the stepper driver fan. Only the ones you said you have are shown. ---------- */
const hasUpgrade = (pid, kind) => state.upgrades?.printers[pid]?.[kind];
async function loadUpgrades() { state.upgrades = await api("/api/upgrades"); }

async function drawUpgrades() {
  await loadUpgrades();
  for (const p of state.printers) {
    const box = document.querySelector(`[data-upgrades="${p.id}"]`);
    if (!box) continue;
    const mine = Object.keys(state.upgrades.kinds).filter((k) => hasUpgrade(p.id, k));
    box.hidden = !mine.length;
    box.innerHTML = mine.map((k) => `<div class="upgrade" data-upgrade="${k}"><span class="muted small">Checking the ${esc(state.upgrades.kinds[k].label.toLowerCase())}…</span></div>`).join("");
    mine.forEach((k) => drawUpgrade(p, k));
  }
  clearInterval(state.upgradeTimer);
  state.upgradeTimer = setInterval(() => {
    if (document.hidden || !$("#view-printers").classList.contains("active")) return;
    $$("[data-upgrades] [data-upgrade]").forEach((el) => {
      if (el.contains(document.activeElement) || el.dataset.busy) return;  // you're using it: don't redraw under your hands
      const p = state.printers.find((x) => x.id == el.parentElement.dataset.upgrades);
      if (p) drawUpgrade(p, el.dataset.upgrade);
    });
  }, 5000);
}

async function drawUpgrade(p, kind, live) {
  const el = document.querySelector(`[data-upgrades="${p.id}"] [data-upgrade="${kind}"]`);
  if (!el) return;
  const label = state.upgrades.kinds[kind].label;
  if (!live) {
    if (el.dataset.busy) return;
    el.dataset.busy = "1";
    try { live = await api(`/api/printers/${p.id}/upgrades/${kind}`); }
    catch (e) {
      el.innerHTML = `<div class="live-head"><span class="sdot bad"></span><b>${esc(label)}</b><span class="small muted">${esc(e.message)}</span></div>
        <div class="live-controls"><button type="button" data-find>Find it</button><button type="button" data-set>Settings</button></div>`;
      $("[data-find]", el).onclick = guard(async (ev) => { await findUpgrade(p, kind, ev.target); drawUpgrades(); });
      $("[data-set]", el).onclick = () => show("upgrades");
      return;
    } finally { delete el.dataset.busy; }
    if (el.contains(document.activeElement)) return;
  }
  const send = guard(async (change) => {
    el.dataset.busy = "1";
    try { live = await api(`/api/printers/${p.id}/upgrades/${kind}`, { json: change }); }
    finally { delete el.dataset.busy; }
    drawUpgrade(p, kind, live);
  });
  const graphs = $("[data-graphs]", el);  // the graphs stay as they are: only the readings around them change
  el.innerHTML = (kind === "status_bar" ? barHtml : fanHtml)(live, label);
  if (kind === "driver_fan") {
    if (graphs) $("[data-graphs]", el).replaceWith(graphs);
    drawFanGraphs(p, $("[data-graphs]", el));
  }
  (kind === "status_bar" ? barWire : fanWire)(el, live, send, p);
}

const BAR_STATE = { offline: "No printer", idle: "Ready" };
const sentence = (v) => { const t = String(v || ""); return t.charAt(0).toUpperCase() + t.slice(1); };
const ownPage = (live) => `<a class="small" href="http://${esc(live.host)}/" target="_blank" rel="noopener noreferrer">All its settings</a>`;

function barHtml(b, label) {
  const fx = b.effects.find((e) => e.id === b.look.effect), groups = [...new Set(b.effects.map((e) => e.group))];
  const opts = (list) => list.map((e) => `<option value="${e.id}" ${e.id === b.look.effect ? "selected" : ""}>${esc(e.name)}${e.flashy ? " (flashes)" : ""}</option>`).join("");
  return `<div class="live-head"><span class="sdot ${b.link ? "ok" : "off"}"></span><b>${esc(label)}</b>
      <span class="small muted">${b.link ? esc(BAR_STATE[String(b.state).toLowerCase()] || sentence(b.state)) : "The bar can't see the printer"}</span>${ownPage(b)}</div>
    <div class="upgrade-row">
      <label class="opt"><input type="checkbox" class="switch" data-on ${b.on ? "checked" : ""}>
        <span>Light</span></label>
      ${b.night == null ? "" : `<label class="opt"><input type="checkbox" class="switch" data-night ${b.night ? "checked" : ""}>
        <span>Night mode</span></label>`}
      <label class="slide">Brightness <input type="range" min="1" max="100" value="${esc(b.master)}" style="--at:${esc(b.master)}%" data-master><output>${esc(b.master)}%</output></label>
    </div>
    <div class="upgrade-row">
      <select data-manual aria-label="What the bar shows"><option value="0" ${b.manual ? "" : "selected"}>Follow the printer</option>
        <option value="1" ${b.manual ? "selected" : ""}>Always one effect</option></select>
      ${!b.manual ? "" : `<select data-effect aria-label="Effect">${b.triple ? `<option value="" selected>Three in one (set on its page)</option>` : ""}${
          groups.length > 1 ? groups.map((g) => `<optgroup label="${esc(g)}">${opts(b.effects.filter((e) => e.group === g))}</optgroup>`).join("") : opts(b.effects)}</select>
        ${b.triple ? "" : `${(fx?.colours ?? 2) > 0 ? `<input type="color" data-colour="c1" value="#${esc(b.look.c1)}" aria-label="First colour">` : ""}
        ${(fx?.colours ?? 2) > 1 ? `<input type="color" data-colour="c2" value="#${esc(b.look.c2)}" aria-label="Second colour">` : ""}
        <label class="slide">Speed <input type="range" min="1" max="100" value="${esc(b.look.speed)}" style="--at:${esc(b.look.speed)}%" data-speed></label>`}`}
    </div>`;
}

function barWire(el, b, send) {
  const on = (sel, fn) => { const x = $(sel, el); if (x) x.onchange = () => { x.blur(); fn(x); }; };
  on("[data-on]", (x) => send({ on: x.checked }));
  on("[data-night]", (x) => send({ night: x.checked }));
  on("[data-master]", (x) => send({ master: Number(x.value) }));
  $("[data-master]", el).oninput = (ev) => { ev.target.nextElementSibling.textContent = `${ev.target.value}%`; };
  on("[data-manual]", (x) => send({ manual: x.value === "1" }));
  on("[data-speed]", (x) => send({ look: { speed: Number(x.value) } }));
  on("[data-effect]", (x) => {
    if (x.value === "") return;
    const e = b.effects.find((y) => y.id === Number(x.value));
    send({ look: { effect: e.id, ...(e.c1 ? { c1: e.c1, c2: e.c2 } : {}) } });  // start from the effect's own colours
  });
  $$("[data-colour]", el).forEach((c) => (c.onchange = () => { c.blur(); send({ look: { [c.dataset.colour]: c.value.slice(1) } }); }));
}

function fanHtml(f, label) {
  const deg = (v) => (v == null ? "–" : `${Math.round(v)} °C`);
  const doing = f.testing ? "Testing" : f.failsafe ? "Lost the printer: full speed" : f.stalled ? "The fan isn't turning"
    : !f.printer_ok ? "The fan can't see the printer" : f.cooling ? `Cooling down, ${Math.ceil(f.cooldown_left / 60)} min at most` : f.fan > 0 ? "Cooling the drivers" : "Off, drivers are cool";
  const bad = f.failsafe || f.stalled || !f.printer_ok;
  return `<div class="live-head"><span class="sdot ${bad ? "bad" : "ok"}"></span><b>${esc(label)}</b>
      <span class="small ${bad ? "warn-text" : "muted"}" style="display:inline">${esc(doing)}</span>${ownPage(f)}</div>
    <div class="stats compact">
      <div><small>Drivers</small><b title="Only known while the motors are on">${deg(f.driver_temp)}</b></div>
      <div><small>Chamber</small><b>${deg(f.chamber_temp)}</b></div>
      <div><small>Fan</small><b>${Math.round(f.fan ?? 0)}%</b></div>
      <div><small>Speed</small><b>${esc(f.rpm ?? "–")} rpm</b></div></div>
    <div class="fan-graphs" data-graphs></div>
    <div class="live-controls">
      <button type="button" data-tune>${f.curves ? "Fan curves" : "Target temperature"}</button>
      ${f.testing ? `<button type="button" data-test="0">Stop test</button>`
        : [30, 50, 100].map((n) => `<button type="button" data-test="${n}" title="Run the fan at ${n}% for 10 seconds">Test ${n}%</button>`).join("")}
    </div>`;
}

/* The fan's last minutes or hours: temperatures, fan speed and rpm on the same time line, read together. */
const FAN_RANGES = [[10, "10 min"], [60, "1 h"], [360, "6 h"], [1440, "24 h"], [10080, "7 days"]];
const FAN_CHARTS = [
  { title: "Temperature", unit: "°C", lines: [["Drivers", 1, "c1"], ["Chamber", 2, "c2"]] },
  { title: "Fan", unit: "%", lines: [["Fan", 3, "c3"]], max: 100 },
  { title: "Speed", unit: "rpm", lines: [["Speed", 4, "c3"]] },
];

async function drawFanGraphs(p, box) {
  if (!box || box.dataset.hover) return;  // you're reading a value: leave the graph still
  let mins = state.fanMins;
  if (!mins) { try { mins = Number(localStorage.getItem("orbit-fan-range")); } catch {} }
  if (!FAN_RANGES.some(([m]) => m === mins)) mins = 10;
  state.fanMins = mins;
  const was = (box.dataset.drawn || "").split(" ");  // a day or a week barely moves in 5 seconds: redraw it once a minute
  if (mins >= 1440 && Number(was[0]) === mins && Date.now() - was[1] < 60000) return;
  const d = await api(`/api/printers/${p.id}/upgrades/driver_fan/history?minutes=${mins}`).catch(() => null);
  if (!d || box.dataset.hover || d.minutes !== state.fanMins || !box.isConnected) return;
  const read = d.points.filter((r) => r.slice(1).some((v) => v != null)).length;
  if (!box.firstChild) {
    box.innerHTML = `<div class="graph-bar"><span class="graph-heading">History</span><div class="seg small-seg">${FAN_RANGES.map(([m, l]) =>
      `<button type="button" data-mins="${m}">${l}</button>`).join("")}</div></div><div class="graph-row"></div>`;
    $$("[data-mins]", box).forEach((b) => (b.onclick = () => {
      state.fanMins = Number(b.dataset.mins);
      try { localStorage.setItem("orbit-fan-range", b.dataset.mins); } catch {}
      drawFanGraphs(p, box);
    }));
  }
  $$("[data-mins]", box).forEach((b) => b.classList.toggle("active", Number(b.dataset.mins) === mins));
  box.dataset.drawn = `${mins} ${Date.now()}`;
  const row = $(".graph-row", box);
  if (read < 2) { row.innerHTML = `<p class="small muted graph-wait">Collecting readings… The graph fills in while Orbit is open.</p>`; return; }
  if (!$(".graph", row)) row.innerHTML = FAN_CHARTS.map(() => `<figure class="graph"></figure>`).join("");
  $$(".graph", row).forEach((el, i) => (el.innerHTML = lineGraph(FAN_CHARTS[i], d, el.clientWidth || 320)));
  wireGraphs(box, d);
}

function lineGraph(c, d, W) {
  const H = 132, L = 38, R = 6, T = 8, B = 22, n = d.points.length;
  const vals = d.points.flatMap((r) => c.lines.map(([, k]) => r[k])).filter((v) => v != null);
  let lo = 0, hi = c.max || niceMax(Math.max(...vals, 1));
  if (c.lines.length > 1) {  // temperatures: the part of the scale that's in use, in whole tens
    lo = Math.floor((Math.min(...vals) - 2) / 10) * 10; hi = Math.ceil((Math.max(...vals) + 2) / 10) * 10;
    if ((hi - lo) % 20) hi += 10;
  }
  const x = (i) => L + (W - L - R) * (i / (n - 1)), y = (v) => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const runs = (k) => {  // unbroken stretches: a gap in the readings is a gap in the line
    const out = []; let run = [];
    d.points.forEach((r, i) => { if (r[k] != null) run.push([x(i), y(r[k])]); else if (run.length) { out.push(run); run = []; } });
    if (run.length) out.push(run);
    return out;
  };
  const path = (run) => `M${run.map(([a, b]) => `${a.toFixed(1)},${b.toFixed(1)}`).join("L")}${run.length === 1 ? "h.1" : ""}`;
  const last = (k) => { for (let i = n - 1; i >= 0; i--) if (d.points[i][k] != null) return d.points[i][k]; return null; };
  const ago = d.minutes > 1440 ? `${d.minutes / 1440} days ago` : d.minutes >= 60 ? `${d.minutes / 60} h ago` : `${d.minutes} min ago`;
  return `<figcaption><b>${c.title}</b> <span class="muted">${c.unit}</span>
      ${c.lines.length > 1 ? `<span class="graph-keys">${c.lines.map(([l, , cls]) => `<span><i class="key ${cls}"></i>${l}</span>`).join("")}</span>` : ""}</figcaption>
    <svg class="chart line" viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="${c.title}, from ${ago} to now. Now: ${
      c.lines.map(([l, k]) => `${l} ${last(k) ?? "unknown"} ${c.unit}`).join(", ")}">
      ${[lo, (lo + hi) / 2, hi].map((t) => `<line class="grid" x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}"/>
        <text class="axis" x="${L - 8}" y="${y(t) + 4}" text-anchor="end">${t.toLocaleString()}</text>`).join("")}
      <text class="axis" x="${L}" y="${H - 4}">${ago}</text><text class="axis" x="${W - R}" y="${H - 4}" text-anchor="end">Now</text>
      ${c.lines.map(([, k, cls]) => runs(k).map((run) => `${c.lines.length === 1 && run.length > 1
        ? `<path class="wash ${cls}" d="${path(run)}V${y(lo)}H${run[0][0].toFixed(1)}Z"/>` : ""}<path class="series ${cls}" d="${path(run)}"/>`).join("")).join("")}
      <line class="cross" y1="${T}" y2="${H - B}" hidden/></svg>`;
}

function wireGraphs(box, d) {
  wireTips(box);  // makes the shared tooltip
  const tip = $("#chart-tip"), svgs = $$("svg.line", box), n = d.points.length;
  const off = () => { delete box.dataset.hover; tip.hidden = true; svgs.forEach((s) => $(".cross", s).setAttribute("hidden", "")); };
  svgs.forEach((svg) => {
    svg.onpointermove = (ev) => {
      const b = svg.getBoundingClientRect(), L = 38, R = 6, w = b.width - L - R;
      const i = Math.max(0, Math.min(n - 1, Math.round((ev.clientX - b.left - L) / w * (n - 1)))), r = d.points[i];
      box.dataset.hover = "1";
      svgs.forEach((s) => { const c = $(".cross", s), W = s.viewBox.baseVal.width, x = L + (W - L - R) * (i / (n - 1)); c.removeAttribute("hidden"); c.setAttribute("x1", x); c.setAttribute("x2", x); });
      tip.innerHTML = `<div class="tip-time">${esc(new Date(r[0] * 1000).toLocaleString([], { ...(d.minutes >= 1440 ? { weekday: "short", month: "short", day: "numeric" } : {}), hour: "numeric", minute: "2-digit", ...(d.minutes < 60 ? { second: "2-digit" } : {}) }))}</div>
        ${FAN_CHARTS.flatMap((c) => c.lines.map(([l, k, cls]) => `<div class="tip-row"><i class="key ${cls}"></i><b>${r[k] == null ? "–" : `${Math.round(r[k]).toLocaleString()} ${c.unit}`}</b><span>${l}</span></div>`)).join("")}`;
      tip.hidden = false;
      tip.style.left = `${ev.clientX + 16 + tip.offsetWidth > innerWidth ? ev.clientX - 16 - tip.offsetWidth : ev.clientX + 16}px`;
      tip.style.top = `${Math.min(ev.clientY + 16, innerHeight - tip.offsetHeight - 8)}px`;
    };
    svg.onpointerleave = svg.onpointercancel = off;
  });
}

function fanWire(el, f, send, p) {
  $$("[data-test]", el).forEach((b) => (b.onclick = () => { b.blur(); send({ test: Number(b.dataset.test) }); }));
  $("[data-tune]", el).onclick = () => fanDialog(p, f);
}

function fanDialog(p, f) {
  const c = f.curves;
  const points = (name, rows) => `<div class="curve">${rows.map(([t, s], i) => `<div><label>Point ${i + 1}</label>
      <span><input name="${name}T${i}" type="number" step="1" required value="${esc(t)}" aria-label="Temperature"> °C</span>
      <span><input name="${name}P${i}" type="number" step="1" min="0" max="100" required value="${esc(s)}" aria-label="Fan speed"> %</span></div>`).join("")}</div>`;
  const target = `<div><label>Target temperature (°C)</label><input name="target" type="number" step="1" min="20" max="110" required value="${esc(f.target)}"></div>`;
  const form = openDialog(!c ? `<h2>Driver fan on ${esc(p.name)}</h2><p class="muted">The fan changes its speed to hold the stepper drivers at this temperature.</p>${target}
      <div class="actions"><button class="primary" value="save">Save</button><button value="cancel" formnovalidate>Cancel</button></div>`
    : `<h2>Driver fan on ${esc(p.name)}</h2>
      <div><label>How the fan is controlled</label><select name="mode"><option value="0" ${c.mode ? "" : "selected"}>Fan curve</option>
        <option value="1" ${c.mode ? "selected" : ""}>Hold a target temperature</option></select></div>
      <div data-when="1">${target}</div>
      <div data-when="0"><h3>While the drivers are on</h3>${points("d", c.driver)}
        <div><label>Fan off below (°C)</label><input name="driver_off" type="number" step="1" required value="${esc(c.driver_off)}"></div></div>
      <h3>After a print</h3>
      <label class="opt"><input type="checkbox" class="switch" name="cooldown" ${c.cooldown ? "checked" : ""}>
        <span>Keep cooling, by chamber temperature</span></label>
      <div data-cool>${points("c", c.chamber)}
        <div class="row"><div><label>Stop below (°C)</label><input name="chamber_off" type="number" step="1" required value="${esc(c.chamber_off)}"></div>
          <div><label>Stop after (minutes)</label><input name="cooldown_min" type="number" step="1" min="1" max="240" required value="${esc(c.cooldown_min)}"></div></div></div>
      <div class="actions"><button class="primary" value="save">Save</button><button value="cancel" formnovalidate>Cancel</button></div>`,
  async (fd) => {
    const n = (k) => Number(fd.get(k)), rows = (k, len) => [...Array(len).keys()].map((i) => [n(`${k}T${i}`), n(`${k}P${i}`)]);
    const change = !c ? { target: n("target") } : { mode: n("mode"), target: n("target"), driver: rows("d", c.driver.length), driver_off: n("driver_off"),
      cooldown: fd.has("cooldown"), chamber: rows("c", c.chamber.length), chamber_off: n("chamber_off"), cooldown_min: n("cooldown_min") };
    const live = await api(`/api/printers/${p.id}/upgrades/driver_fan`, { json: change });
    toast("Saved on the fan");
    drawUpgrade(p, "driver_fan", live);
  });
  if (!c) return;
  const sync = () => {
    $$("[data-when]", form).forEach((x) => (x.hidden = x.dataset.when !== form.elements.mode.value));
    $("[data-cool]", form).hidden = !form.elements.cooldown.checked;
  };
  form.onchange = sync;
  sync();
}

/* Look for it on the network. True when its address is now known. */
async function findUpgrade(p, kind, btn) {
  const label = state.upgrades.kinds[kind].label.toLowerCase();
  if (btn) { btn.disabled = true; btn.textContent = "Looking…"; }
  try {
    const { found } = await api(`/api/printers/${p.id}/upgrades/${kind}/find`, { json: {} });
    if (found.length === 1) { toast(`Found the ${label} at ${found[0]}`); return true; }
    toast(found.length ? `Found ${found.length}: ${found.join(", ")}. Type the right one in Settings → Upgrades.`
      : `No ${label} found. Check it's on and on the same Wi-Fi, or type its address.`, true);
    return false;
  } finally { if (btn) { btn.disabled = false; btn.textContent = "Find it"; } }
}

/* Settings → Upgrades: what each printer has. Not ticked: nothing about it shows anywhere. */
async function renderUpgrades() {
  await Promise.all([loadPrinters(), loadUpgrades()]);
  const kinds = Object.entries(state.upgrades.kinds);
  $("#upgrades-body").innerHTML = state.printers.map((p) => `<div class="card"><div class="title">${esc(p.name)}</div>
    <p class="small muted">Switch on what this printer has. Its controls then show on the Printers page.</p>
    ${kinds.map(([k, d]) => { const mine = hasUpgrade(p.id, k); return `<div class="upgrade-set" data-p="${p.id}" data-k="${k}">
      <label class="opt"><input type="checkbox" class="switch" ${mine ? "checked" : ""}>
        <span><b>${esc(d.label)}</b>
        <span class="small muted" style="display:block">${esc(d.about)}</span></span></label>
      <div class="upgrade-row" ${mine ? "" : "hidden"}>
        <input type="text" placeholder="Address, e.g. 192.168.1.60" aria-label="${esc(d.label)} address" value="${esc(mine?.host || "")}">
        <button type="button" data-save>Save</button><button type="button" data-find>Find it</button>
        <a class="small" href="${esc(d.url)}" target="_blank" rel="noopener noreferrer">Firmware</a></div></div>`; }).join("")}</div>`).join("")
    || `<div class="empty"><b>No printers yet.</b> Add one on the Printers page first.</div>`;
  $$("#upgrades-body .upgrade-set").forEach((row) => {
    const p = state.printers.find((x) => x.id == row.dataset.p), k = row.dataset.k, url = `/api/printers/${p.id}/upgrades/${k}`;
    const host = $("input[type=text]", row);
    const find = async () => { if (await findUpgrade(p, k, $("[data-find]", row))) renderUpgrades(); };
    $(".switch", row).onchange = guard(async (ev) => {
      const on = ev.target.checked;
      await api(url, { method: "PUT", json: { installed: on, ...(on ? { host: host.value } : {}) } });
      $(".upgrade-row", row).hidden = !on;
      await loadUpgrades();
      if (on && !host.value) await find();
    });
    $("[data-save]", row).onclick = guard(async () => {
      await api(url, { method: "PUT", json: { installed: true, host: host.value } });
      if (host.value.trim()) await api(url);  // is it really there?
      toast("Saved");
      renderUpgrades();
    });
    $("[data-find]", row).onclick = guard(find);
  });
}

/* Counting prints from the printer itself (Moonraker's job history): works however the print was sent. */
async function drawPrintSync(p) {
  const box = document.querySelector(`[data-sync="${p.id}"]`);
  if (!box) return;
  let st;
  try { st = await api(`/api/printers/${p.id}/jobs`); } catch (e) { st = { ok: false, error: e.message }; }
  const uncounted = (st.jobs || []).filter((j) => !j.counted && j.status !== "in_progress").length;
  box.innerHTML = st.ok
    ? `<span class="sdot ok"></span><span><b>Counting prints from the printer</b>
         <span class="small muted">${esc(st.host)}${st.source === "orca" ? " (from Orca)" : ""} · every print, however it was sent</span></span>
       <button type="button" class="link small" data-jobs="${p.id}">Recent prints${uncounted ? ` · ${uncounted} not counted` : ""}</button>`
    : `<span class="sdot ${st.host ? "bad" : "off"}"></span><span><b>${st.host ? "Can't reach the printer" : "Not counting prints from the printer"}</b>
         <span class="small muted">${esc(st.host ? st.error : "Add its network address so every print is counted, even ones Orca's hook misses.")}</span></span>
       <button type="button" class="link small" data-jobs="${p.id}">${st.host ? "Fix" : "Set up"}</button>`;
  box.querySelector("[data-jobs]").onclick = guard(() => printerJobsDialog(p, st));
  if (st.ok) drawLive(p);
}

/* Live: the printer's camera (full screen on request), its lights, Home and Level bed. */
const PRINT_STATE = { printing: "Printing", paused: "Paused", complete: "Finished", cancelled: "Cancelled", error: "Error", standby: "Ready" };
state.camTimers = state.camTimers || {};

async function drawLive(p) {
  const box = document.querySelector(`[data-live="${p.id}"]`);
  if (!box) return;
  let live;
  try { live = await api(`/api/printers/${p.id}/live`); } catch (e) { box.hidden = true; return; }
  clearInterval(state.camTimers[p.id]);
  const cam = live.webcams[0];
  const busy = live.action?.state === "running";
  const printing = live.state === "printing" || live.state === "paused";
  const flip = cam ? [cam.flip_h ? "scaleX(-1)" : "", cam.flip_v ? "scaleY(-1)" : "", cam.rotation ? `rotate(${cam.rotation}deg)` : ""].join(" ").trim() : "";
  const camHtml = !cam && live.still ? `<div class="cam" data-cam><img alt="Camera" data-still>
        <span class="cam-name">Camera picture</span><span class="cam-age" hidden></span>
        <button type="button" class="cam-full" data-cam-full title="Full screen">${icon("expand")} Full screen</button></div>`
    : !cam ? `<div class="cam none"><span class="small muted">No camera found on the printer.</span></div>`
    : cam.service === "iframe" ? `<div class="cam" data-cam><iframe src="${esc(cam.stream)}" title="${esc(cam.name)}" loading="lazy"></iframe>
        <button type="button" class="cam-full" data-cam-full title="Full screen">${icon("expand")} Full screen</button></div>`
    : `<div class="cam" data-cam><img alt="${esc(cam.name)}" ${flip ? `style="transform:${flip}"` : ""}
          src="${esc(cam.service.startsWith("mjpeg") || !cam.snapshot ? cam.stream || cam.snapshot : cam.snapshot)}">
        <span class="cam-name">${esc(cam.name)}</span>
        <button type="button" class="cam-full" data-cam-full title="Full screen">${icon("expand")} Full screen</button></div>`;
  box.hidden = false;
  box.innerHTML = `
    <div class="live-head"><b>${esc(PRINT_STATE[live.state] || live.state)}</b>
      ${printing && live.file ? `<span class="small muted">${esc(live.file)} · ${live.progress}%</span>` : ""}
      ${live.action ? `<span class="small ${live.action.state === "error" ? "warn-text" : "muted"}" style="display:inline">
        ${live.action.state === "running" ? `${esc(live.action.label)}… (${esc(live.action.message || "")})`
          : live.action.state === "done" ? `${esc(live.action.label)}: done` : esc(live.action.message)}</span>` : ""}</div>
    ${camHtml}
    <div class="live-controls">
      ${live.lights.map((l) => `<button type="button" class="${l.on ? "on" : ""}" data-light="${esc(l.object)}" title="${esc(l.object)}">
        ${icon("light")} ${esc(sentence(l.name.replace(/_/g, " ")))}: ${l.on ? "on" : l.on === false ? "off" : "?"}</button>`).join("")}
      <button type="button" data-ctl="home" ${printing || busy ? "disabled" : ""} title="${printing ? "Not while printing" : "Move every axis home (G28)"}">${icon("home")} Home</button>
      <button type="button" data-ctl="level" ${printing || busy || !live.level_steps.length ? "disabled" : ""}
        title="${!live.level_steps.length ? "No bed levelling in this printer's Klipper setup" : printing ? "Not while printing" : live.level_steps.join(" → ")}">${icon("level")} Level bed</button>
    </div>`;
  const img = box.querySelector(".cam img:not([data-still])");
  if (img && cam && !cam.service.startsWith("mjpeg") && cam.snapshot) {  // no live stream: a fresh snapshot every second
    state.camTimers[p.id] = setInterval(() => {
      if (!document.body.contains(img)) return clearInterval(state.camTimers[p.id]);
      if (!document.hidden) img.src = `${cam.snapshot}${cam.snapshot.includes("?") ? "&" : "?"}t=${Date.now()}`;
    }, 1000);
  }
  const still = box.querySelector("img[data-still]");
  if (still) {  // a still picture the printer keeps updating while its camera is on: fetch a fresh one every 2 s
    const ageEl = box.querySelector(".cam-age");
    const load = async () => {
      if (!document.body.contains(still)) return clearInterval(state.camTimers[p.id]);
      if (document.hidden) return;
      try {
        const r = await fetch(`/api/printers/${p.id}/camera.jpg?t=${Date.now()}`);
        if (!r.ok) throw new Error();
        const age = Number(r.headers.get("X-Picture-Age"));
        const wake = r.headers.get("X-Camera-Wake") || "";
        const url = URL.createObjectURL(await r.blob());
        const old = still.src; still.src = url; if (old.startsWith("blob:")) URL.revokeObjectURL(old);
        const stale = Number.isFinite(age) && age > 30;
        ageEl.hidden = !stale;
        if (stale) ageEl.textContent = wake === "waking" || wake === "ok" ? "Waking the camera… a live picture follows in a few seconds."
          : `Picture from ${age < 3600 ? `${Math.round(age / 60) || 1} min` : `${Math.round(age / 3600)} h`} ago: the camera is asleep`
            + (wake.startsWith("failed") ? ` and didn't wake (${wake.slice(8)}). Wake it in the Snapmaker app or Orca's Device tab (▶).` : ".");
      } catch { ageEl.hidden = false; ageEl.textContent = "The camera picture didn't load."; }
    };
    load();
    state.camTimers[p.id] = setInterval(load, 2000);
  }
  if (img) img.onerror = () => { img.replaceWith(Object.assign(document.createElement("span"), { className: "small muted", textContent: "The camera didn't load (is the printer on?)" })); };
  box.querySelector("[data-cam-full]")?.addEventListener("click", () => {
    const el = box.querySelector("[data-cam]");
    if (document.fullscreenElement) document.exitFullscreen(); else el.requestFullscreen?.();
  });
  box.querySelectorAll("[data-light]").forEach((b) => (b.onclick = guard(async () => {
    await api(`/api/printers/${p.id}/control`, { json: { action: "light", light: b.dataset.light } });
    drawLive(p);
  })));
  box.querySelectorAll("[data-ctl]").forEach((b) => (b.onclick = guard(async () => {
    const what = b.dataset.ctl;
    if (what === "level" && !confirm(`Level the bed on ${p.name}? It homes, then probes the bed:\n${live.level_steps.join(" → ")}\n\nMake sure the bed is clear.`)) return;
    if (what === "home" && !confirm(`Home ${p.name}? Every axis moves to its end stop. Make sure nothing is in the way.`)) return;
    await api(`/api/printers/${p.id}/control`, { json: { action: what } });
    toast(what === "home" ? "Homing…" : "Levelling the bed…");
    drawLive(p);
  })));
  if (busy) setTimeout(() => { if (document.body.contains(box)) drawLive(p); }, 3000);
}

const JOB_STATUS = { completed: "Finished", cancelled: "Cancelled", error: "Failed", klippy_shutdown: "Stopped",
  klippy_disconnect: "Stopped", server_exit: "Stopped", in_progress: "Printing now" };

async function printerJobsDialog(p, st) {
  const draw = (st) => {
    const jobs = st.jobs || [];
    return `<h2>Prints on ${esc(p.name)}</h2>
      <p class="muted">Orbit reads the printer's own print history every minute and takes what each print used off the
        loaded spools, per toolhead. That covers prints Orca's hook misses: project files, Orca's calibration prints, and
        prints started from the printer's screen. Cancelled or failed prints count only what they used.</p>
      <label>Printer address on your network
        <input name="host" value="${esc((p.data || {}).host || "")}" placeholder="${esc(st.source === "orca" && st.host ? `${st.host} (from Orca)` : "e.g. 192.168.1.50")}" autocomplete="off"></label>
      <p class="small muted">The IP shown on the U1's screen (Settings → Network), or the one in Orca's printer settings.
        Leave it blank to use the one saved in Orca.</p>
      <div class="job-status">${st.ok ? `<span class="sdot ok"></span> Connected to ${esc(st.base || st.host)}`
        : `<span class="sdot ${st.host ? "bad" : "off"}"></span> ${esc(st.error || "Not connected")}`}</div>
      ${jobs.length ? `<div class="job-list">${jobs.map((j) => `
        <div class="job-row">
          <span><b>${esc(j.name)}</b><small class="muted">${esc(JOB_STATUS[j.status] || j.status)}${j.status !== "completed" && j.status !== "in_progress" ? ` · used ${j.share}%` : ""}
            · ${esc(fmtDate(j.end || j.start))}</small></span>
          ${j.counted ? `<span class="tag live">counted</span>` : j.status === "in_progress" ? `<span class="tag">counts when done</span>`
            : `<button type="button" class="small" data-count="${esc(j.job_id)}" title="From before Orbit watched the printer: count it if you haven't adjusted the spool by hand">Count it</button>`}
        </div>`).join("")}</div>
        <p class="small muted">Prints from before Orbit started watching aren't counted by themselves, in case you already fixed
          the spool by hand. Press <b>Count it</b> for any that weren't.</p>` : ""}
      <div class="actions"><button class="primary" value="save">Save and check</button><button value="cancel" formnovalidate>Close</button></div>`;
  };
  const form = openDialog(draw(st), async (fd) => {
    const next = await api(`/api/printers/${p.id}/host`, { method: "PUT", json: { host: fd.get("host") || null } });
    await loadPrinters();
    p = state.printers.find((x) => x.id === p.id) || p;
    form.innerHTML = draw(next);
    toast(next.ok ? "Connected: prints are counted from the printer" : next.error, !next.ok);
    drawPrintSync(p);
    return false;
  });
  form.onclick = guard(async (ev) => {
    const b = ev.target.closest("[data-count]");
    if (!b) return;
    const r = await api(`/api/printers/${p.id}/jobs/${encodeURIComponent(b.dataset.count)}/count`, { method: "POST" });
    toast(r.how === "hook" ? "It was already counted by Orca's hook: linked" : "Counted");
    form.innerHTML = draw(await api(`/api/printers/${p.id}/jobs`));
    drawPrintSync(p);
  });
}
$("#add-printer").onclick = () => printerSetupDialog(false);
$("#printer-list").addEventListener("click", guard(async (ev) => {
  const pick = !ev.target.closest("[data-unload]") && ev.target.closest("[data-pick-th]");
  if (pick) {
    const [prid, n] = pick.dataset.pickTh.split(":").map(Number);
    return toolheadDialog(state.printers.find((x) => x.id === prid), n);
  }
  const u = ev.target.closest("[data-unload]");
  if (!u) return;
  const [prid, n] = u.dataset.unload.split(":");
  await api(`/api/printers/${prid}/toolheads/${n}`, { method: "PUT", json: { profile_id: null } });
  renderPrinters();
}));
$("#printer-list").onclick = guard(async (ev) => {
  const b = ev.target.closest("button[data-act]");
  if (!b) return;
  const p = state.printers.find((x) => x.id == b.dataset.id);
  if (b.dataset.act === "edit") printerForm(p);
  if (b.dataset.act === "cfg") klipperDialog(p);
  if (b.dataset.act === "link") linkOrcaDialog(p);
  if (b.dataset.act === "unlink") { await api(`/api/printers/${p.id}/unlink-orca`, { json: {} }); toast("Unlinked"); renderPrinters(); }
  if (b.dataset.act === "del" && confirm(`Delete ${p.name}?`)) {
    await api(`/api/printers/${p.id}`, { method: "DELETE" });
    renderPrinters();
  }
});

$("#link-orca-printer").onclick = () => linkOrcaDialog(null);

/* Say which filament is in a toolhead: your profiles (ones already in Orca first), the spool, and Orca's slot. */
async function toolheadDialog(pr, n) {
  const [profs, plug] = await Promise.all([api("/api/orca/installed"), api("/api/orca/plugin").catch(() => ({ connected: false }))]);
  const cur = (pr.data.loaded || {})[String(n)] || null;
  const rank = (x) => (x.in_orca ? 0 : 2) + (x.printer_id === pr.id ? 0 : 1);
  profs.sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
  const opt = (x) => `<option value="${x.id}" ${cur?.profile_id === x.id ? "selected" : ""}>${esc(x.name.split(" @")[0])}${x.material ? ` (${esc(x.material)})` : ""}${x.printer_id && x.printer_id !== pr.id ? " · other printer" : ""}</option>`;
  const inOrca = profs.filter((x) => x.in_orca), notIn = profs.filter((x) => !x.in_orca);
  const form = openDialog(`<h2>${esc(pr.name.split(" (")[0])}: what's in T${n}?</h2>
    ${!profs.length ? `<p>You don't have any filament profiles yet. Make one from a filament on the Filaments page, or import your
      Orca presets (Filaments → Import .json).</p><div class="actions"><button value="cancel" formnovalidate>Close</button></div>` : `
    <div class="row two">
      <div><label class="with-icon">Hotend in T${n} <span id="th-noz-icon">${nozzleIcon((pr.data.nozzles || {})[String(n)] || "standard", 22)}</span></label><select name="nozzle">
        <option value="standard">Standard</option>
        <option value="high_flow" ${(pr.data.nozzles || {})[String(n)] === "high_flow" ? "selected" : ""}>High flow (e.g. Phaetus Liber)</option>
      </select></div>
      <div><label>Filament</label><select name="profile">
      <option value="">— empty —</option>
      ${inOrca.length ? `<optgroup label="Already in Orca">${inOrca.map(opt).join("")}</optgroup>` : ""}
      ${notIn.length ? `<optgroup label="Not in Orca yet">${notIn.map(opt).join("")}</optgroup>` : ""}
    </select></div></div>
    <p id="th-hf" class="small" hidden></p>
    <div id="th-spool" style="margin-top:10px"></div>
    <label class="opt"><input type="checkbox" name="push" checked>
        <span>Also put it in Orca's filament slot ${n} <span class="small muted">${plug.connected ? "(right away: the Orca plugin is connected)"
        : pr.data.orca_link ? "(if Orca is closed, it's set for when you open it; if Orca is open, it needs the Orca plugin)"
        : "(link this printer to Orca first: Link to Orca)"}</span></span></label>
    ${cur?.source === "orca" ? `<p class="small muted">Right now this comes from Orca${cur.profile_id ? "" : ` ("${esc(cur.name)}", which isn't in this app)`}.
      What you pick here stays until you change that slot in Orca again.</p>` : ""}
    <div class="actions"><button class="primary" value="save">Save</button><button value="cancel" formnovalidate>Cancel</button></div>`}`,
  async (fd) => {
    const pid = Number(fd.get("profile")) || null;
    const sp = fd.get("spool");
    const nozzle = fd.get("nozzle") || "standard";
    if (nozzle !== ((pr.data.nozzles || {})[String(n)] || "standard")) {
      await api(`/api/printers/${pr.id}/toolheads/${n}/nozzle`, { method: "PUT", json: { type: nozzle } });
    }
    const r = await api(`/api/printers/${pr.id}/toolheads/${n}`, { method: "PUT", json: {
      profile_id: pid, spool_id: sp && sp !== "new" ? Number(sp) : null, push_to_orca: !!pid && fd.get("push") === "on" } });
    if (pid && sp === "new") {
      const made = await api("/api/spools", { json: { profile_id: pid } });
      await api(`/api/printers/${pr.id}/toolheads/${n}`, { method: "PUT", json: { profile_id: pid, spool_id: made[0].id } });
    }
    renderPrinters();
    const o = r.orca;
    if (r.nozzle_warning) toast(r.nozzle_warning, true);
    else if (!o) toast(pid ? `T${n} set` : `T${n} emptied`);
    else if (o.how === "plugin") followOrcaCommand(o.command.id, (msg) => toast(msg, msg.startsWith("Orca couldn't") || msg.startsWith("Orca hasn't")));
    else toast(`T${n} set. ${o.message}`, o.how !== "file");
  });
  if (!profs.length) return;
  const spoolBox = async () => {
    const pid = Number(form.elements.profile.value);
    if (!pid) { $("#th-spool", form).innerHTML = ""; return; }
    const sps = await api(`/api/spools?profile_id=${pid}`);
    $("#th-spool", form).innerHTML = `<label>Spool</label><select name="spool">
      <option value="">${sps.length ? "— don't track a spool —" : "— no spools of this yet —"}</option>
      ${sps.map((x) => `<option value="${x.id}" ${cur?.spool_id === x.id || sps.length === 1 ? "selected" : ""}>${esc(x.label)} · ${spoolLeft(x)}</option>`).join("")}
      <option value="new">+ a new spool</option></select>`;
  };
  const hfBox = () => {
    const box = $("#th-hf", form);
    const x = profs.find((y) => y.id === Number(form.elements.profile.value));
    const hf = form.elements.nozzle.value === "high_flow";
    const why = hf && x ? hfNotFor(`${x.name} ${x.material || ""}`) : null;
    box.hidden = !hf;
    $("#th-noz-icon", form).innerHTML = nozzleIcon(form.elements.nozzle.value, 22);
    box.className = why ? "small note bad" : "small muted";
    box.innerHTML = why ? `${icon("alert")} ${esc(why)}`
      : `A high-flow toolhead gets this filament's <b>High flow</b> values (its own preset in Orca, starting with "HF").
         Calibrate on this toolhead and pick <b>High flow</b> on the Calibrate page to fine-tune them.`;
  };
  form.elements.profile.onchange = guard(async () => { hfBox(); await spoolBox(); });
  form.elements.nozzle.onchange = hfBox;
  hfBox();
  spoolBox();
}

/* A hotend nozzle with plastic flowing out: a few arrows for Standard, lots for High flow. */
function nozzleIcon(kind, size = 20) {
  const hf = kind === "high_flow";
  const arrow = (x, y, h) => `<path d="M${x} ${y}v${h}m-2.2 -2.4l2.2 2.4l2.2 -2.4"/>`;
  // Standard: two arrows. High flow: five, longer in the middle, a stream of plastic.
  const arrows = hf ? [[6, 23, 7], [11, 23, 10], [16, 23, 12], [21, 23, 10], [26, 23, 7]] : [[12, 23, 8], [20, 23, 8]];
  const label = hf ? "High flow hotend" : "Standard hotend";
  return `<svg class="nozzle-icon ${hf ? "hf" : "std"}" viewBox="0 0 32 37" width="${size}" height="${Math.round(size * 37 / 32)}"
    role="img" aria-label="${label}"><title>${label}</title>
    <path class="body" d="M8 1h16v5h-3v4h6v4l-7 6h-8l-7-6v-4h6V6H8z"/>
    <g class="flow" fill="none" stroke-linecap="round" stroke-linejoin="round" stroke-width="2">${arrows.map((a) => arrow(...a)).join("")}</g>
  </svg>`;
}

/* Filaments the hotend maker says not to run in a high-flow hotend (same list as the server's). */
function hfNotFor(text) {
  const t = String(text || "");
  if (/\b(tpu|tpe|flex\w*)\b/i.test(t)) return "The hotend maker doesn't recommend TPU and other flexible filaments in a high-flow hotend: they can clog it or feed badly. Use a standard toolhead for this one.";
  if (/wood|\bbamboo\b|\bcork\b/i.test(t)) return "The hotend maker doesn't recommend wood-filled filaments in a high-flow hotend: they can clog it. Use a standard toolhead for this one.";
  if (/(\b|[-_ ])(cf|gf)\d*\b|carbon|glass[- ]?fib|fibre|fiber/i.test(t)) return "The hotend maker doesn't recommend carbon or glass fibre filaments in a high-flow hotend: they can clog it. Use a standard toolhead for this one.";
  return null;
}

async function pluginDialog() {
  const st = await api("/api/orca/plugin");
  openDialog(`<h2>Orca plugin: Orbit Link</h2>
    <p>${st.connected ? `<b style="color:var(--good)"><span class="sdot ok"></span> Connected</b> (plugin ${esc(st.version || "")}${st.how === "auto" ? ", started with Orca" : ""}).`
      : `<b class="muted"><span class="sdot off"></span> Not connected.</b> Is Orca open? (Install it with the steps below.)`}</p>
    ${st.outdated ? `<p class="note">Orca has an older Orbit Link (${esc(st.version)}). Version ${esc(st.latest)} starts by itself when Orca
      opens, so there's no ▶ to click. Download it below, remove the old one in Orca's Plugins window, and install the new one.</p>` : ""}
    <p class="muted">With it running, choosing a toolhead here (after scanning a swatch, or from your phone) also puts that filament
      into the same filament slot in OrcaSlicer, with no restart. A filament Orca doesn't have yet is added to your VlottizFF
      bundle and reloaded live. Needs <b>OrcaSlicer 2.5.2 or newer</b> (Help → About).</p>
    <ol>
      <li><a class="btn" href="/api/orca/plugin/file" download>Download the plugin</a> (<code>orbit_link.py</code>).</li>
      <li>In Orca, open the <b>Plugins</b> dialog and install it from that file (<b>Install plugin</b>). Already have it (it was called
        <b>Filament Forge Link</b> before)? Remove the old one first.</li>
      <li>Orca asks whether the plugin may connect to <code>http://127.0.0.1</code> (Orbit, on this computer only) and run in
        the background: <b>allow</b> both.</li>
      <li>That's it: from now on it <b>starts by itself whenever Orca opens</b> and runs until you close Orca. If it ever shows
        as not connected, open Orca's Plugins, expand <b>Orbit Link</b> and click ▶ to start it by hand.</li>
    </ol>
    <p class="small muted">Filaments you pick here while Orca is closed wait, and go into Orca as soon as it opens.
      With Orca closed, the app sets the slot in Orca's settings instead, so you don't need the plugin for that.</p>
    <p class="small muted">If the filament preset in that slot has unsaved changes, Orca asks what to do with them first; that's
      normal. Slot changes you make in Orca still show up here by themselves (Printers → Link from Orca).</p>
    ${st.commands.length ? `<h3>Recent</h3><ul class="small">${st.commands.slice().reverse().map((c) =>
      `<li>${esc(c.label)} → slot ${c.slot}: <b>${esc(c.state)}</b>${c.error ? ` (${esc(c.error)})` : ""}</li>`).join("")}</ul>` : ""}
    <div class="actions"><button value="cancel" formnovalidate>Close</button></div>`, () => {});
}

async function phoneDialog() {
  const s = await api("/api/settings/phone");
  const form = openDialog(`<h2>Phone</h2>
    <p class="muted">Scan swatches with your phone, pick the toolhead on the phone, and confirm here. Your phone and this PC must be on
      the same Wi-Fi. Only the phone page is reachable from the network, and only with your pairing code.</p>
    <label class="opt"><input type="checkbox" class="switch" name="on" ${s.enabled ? "checked" : ""}>
        <span>Let my phone connect</span></label>
    ${s.enabled ? (s.running ? `<p class="small" style="color:var(--good)">On, at ${esc(s.ip)}:${s.port}.</p>`
      : `<p class="small" style="color:var(--bad)">Couldn't open port ${s.port}${s.error ? `: ${esc(s.error)}` : ""}.</p>`) : ""}
    ${s.enabled && !s.ip ? `<p class="small" style="color:var(--bad)">This PC doesn't seem to be on a network.</p>` : ""}
    ${s.enabled && s.ips.length > 1 ? `<div style="margin:8px 0"><label>This PC's address on your Wi-Fi</label>
      <select name="host">${s.ips.map((x) => `<option value="${esc(x.ip)}" ${x.ip === s.ip ? "selected" : ""}>${esc(x.ip)} · ${esc(x.hint)}</option>`).join("")}</select>
      <div class="small muted">This PC has ${s.ips.length} network addresses. Pick the one on the same network as your phone: it usually
        starts like your phone's Wi-Fi address (phone: Settings → Wi-Fi → your network → IP address). Scan the new code after changing it.</div></div>` : ""}
    ${s.enabled && s.pair_svg ? `<div class="qr-wrap"><div class="qr-img">${s.pair_svg}</div><div style="flex:1;min-width:220px">
        <ol class="small">
          <li>Scan this code with your phone's camera. It opens the swatch page and remembers this PC.</li>
          <li>From now on, scanning a swatch with your phone shows <b>Already a profile? Load it into a toolhead</b> and
            <b>New filament? Send it to my PC</b>.</li>
          <li>New filaments show a banner here: click <b>Review</b> to add it, install it into Orca and load it.</li>
        </ol>
        <p class="small muted">The first time, Windows may ask whether to allow Orbit on private networks: choose
          <b>Allow</b> (private networks only).</p>
        <p class="small muted">Phone page: <a href="${esc(s.phone_url)}" target="_blank" rel="noopener">${esc(s.phone_url)}</a></p>
      </div></div>
      <details class="small" style="margin-top:6px"><summary><b>Phone says "Webpage not available" or "unreachable"?</b></summary>
        <ul>
          <li><b>Wrong address:</b> ${s.ips.length > 1 ? "try another address above, then scan the new code" : "the phone can't find this PC at " + esc(s.ip)}.
            The phone's own Wi-Fi address should start with the same first three numbers (e.g. 192.168.50.x).</li>
          <li><b>Different network:</b> the phone must be on the same Wi-Fi as this PC, not mobile data or a <b>guest</b> Wi-Fi
            (guest networks keep devices apart). Some mesh routers also have "AP/client isolation": turn it off.</li>
          <li><b>Windows firewall:</b> if you didn't click Allow the first time, open <b>Windows Security → Firewall → Allow an app through
            firewall</b> and tick <b>Private</b> for Orbit (or FilamentForge, if you had the old one). Your Wi-Fi should be set as a <b>Private</b> network in Windows.</li>
          <li><b>Test:</b> open the phone page link above on the phone's browser by typing it in. If that loads, scan the pairing code again.</li>
        </ul></details>
      <div class="actions"><button type="button" id="ph-new">Unpair all phones (new code)</button></div>` : ""}
    <div class="actions"><button value="cancel" formnovalidate>Close</button></div>`, () => {});
  form.elements.on.onchange = guard(async () => {
    await api("/api/settings/phone", { method: "PUT", json: { enabled: form.elements.on.checked } });
    phoneDialog();
  });
  if (form.elements.host) form.elements.host.onchange = guard(async () => {
    await api("/api/settings/phone", { method: "PUT", json: { enabled: true, host: form.elements.host.value } });
    toast("Address changed: scan the new code with your phone"); phoneDialog();
  });
  if ($("#ph-new", form)) $("#ph-new", form).onclick = guard(async () => {
    if (!confirm("Every paired phone will need to scan the new code. Continue?")) return;
    await api("/api/settings/phone/new-token", { json: {} });
    toast("New code made; scan it with your phone"); phoneDialog();
  });
}

async function linkOrcaDialog(target) {
  const r = await api("/api/orca/printers");
  const rows = r.printers.map((x) => `<label class="pick"><input type="radio" name="op" value="${esc(x.name)}" ${x.current ? "checked" : ""}>
      <span><b>${esc(x.name)}</b>${x.current ? ` <span class="tag">selected in Orca now</span>` : ""}${x.linked_to ? ` <span class="tag live">linked</span>` : ""}
      <span class="small muted" style="display:block">${[x.fields.toolheads && `${x.fields.toolheads} toolhead${x.fields.toolheads > 1 ? "s" : ""}`,
        x.fields.nozzle_diameter && `${x.fields.nozzle_diameter} mm nozzle`, x.fields.bed_x && `${x.fields.bed_x}×${x.fields.bed_y} bed`,
        x.fields.max_velocity && `${x.fields.max_velocity} mm/s`].filter(Boolean).join(" · ")}</span></span></label>`).join("");
  openDialog(`<h2>${target ? `Link ${esc(target.name)} to Orca` : "Link a printer from Orca"}</h2>
    ${!r.found ? `<p>Orca's settings folder wasn't found on this computer. Open Orca once, then try again.</p>`
      : !r.printers.length ? `<p>No printers found in Orca. Add your printer in Orca first.</p>` : `
    <p class="muted">Pick the printer as it's set up in Orca. Its settings come across, and the app then follows Orca:
      when you change a filament slot or the printer's settings in Orca, it updates here within a few seconds.</p>
    <div class="picks">${rows}</div>`}
    <div class="actions">${r.printers.length ? `<button class="primary" value="link">Link</button>` : ""}<button value="cancel" formnovalidate>Cancel</button></div>`,
  async (fd) => {
    const name = fd.get("op");
    if (!name) { toast("Pick a printer", true); return false; }
    const pr = await api("/api/printers/link-orca", { json: { orca_printer: name, printer_id: target?.id ?? null } });
    toast(`${pr.name} linked to Orca`);
    renderPrinters();
  });
}

/* ======================= PRINTER SETUP (first start, or Printers → Add printer) =======================
   1. Find it in Orca's own printer list (instant, offline).  2. Klipper? Add printer.cfg for the real limits.
   3. Check the details; the AI can look up anything still missing on the web.  */
const SETUP_FIELDS = PRINTER_FIELDS.filter(([k]) => !["orca_printer", "square_corner_velocity", "max_extrude_cross_section", "hf_max_flow"].includes(k));
const SRC_NAME = { orca: "Orca", builtin: "maker specs", cfg: "printer.cfg", web: "web", you: "you" };

async function printerSetupDialog(first = false) {
  const status = await api("/api/settings/printer-setup").catch(() => ({ example_id: null }));
  const st = { stage: "find", pick: null, name: "", fields: {}, src: {}, pages: [], cfgNote: "", results: [], upgrades: new Set() };
  await loadUpgrades();
  const form = openDialog(`<div id="ps"></div>`, () => false);
  const box = $("#ps", form);
  const finish = async () => { await api("/api/settings/printer-setup", { method: "PUT", json: { done: true } }); };
  const merge = (fields, src, onlyEmpty = false) => {
    for (const [k, v] of Object.entries(fields || {})) {
      if (v == null || v === "") continue;
      if (onlyEmpty && st.fields[k] != null && st.fields[k] !== "") continue;
      st.fields[k] = v; st.src[k] = src;
    }
  };
  const draw = () => {
    const steps = `<div class="ps-steps">${[["find", "Printer"], ["klipper", "Klipper"], ["details", "Details"]].map(([k, l], i) =>
      `<span class="${st.stage === k ? "on" : ""}">${i + 1}. ${l}</span>`).join("")}</div>`;
    if (st.stage === "find") {
      box.innerHTML = `${steps}<h2>${first ? "Which printer do you have?" : "Add a printer"}</h2>
        <p class="lead">Orbit fills in your printer's details for you. Start typing its name, like <i>Centauri</i>, <i>X1 Carbon</i> or <i>U1</i>.</p>
        <input id="ps-q" type="search" placeholder="Printer make or model…" autocomplete="off" value="${esc(st.q || "")}">
        <div id="ps-results" class="picks"></div>
        <div class="actions">
          <button type="button" class="primary" id="ps-next" ${st.pick ? "" : "disabled"}>Next</button>
          <button type="button" id="ps-manual">My printer isn't listed</button>
          ${first ? `<button type="button" class="link" id="ps-skip">Skip for now</button>` : `<button value="cancel" formnovalidate>Cancel</button>`}
        </div>`;
      const list = () => {
        $("#ps-results", box).innerHTML = st.results.length ? st.results.map((r) => `<label class="pick">
            <input type="radio" name="ps-pick" value="${esc(r.name)}" ${st.pick === r.name ? "checked" : ""}>
            <span><b>${esc(r.name)}</b><span class="small muted" style="display:block">${r.user ? "your own preset in Orca"
              : r.builtin ? `${esc(r.vendor)} · from Orbit's list (maker's specs: check them on the next steps)` : `${esc(r.vendor)} · from Orca's printer list`}</span></span></label>`).join("")
          : st.q ? `<p class="small muted">Nothing in Orca's list matches “${esc(st.q)}”.${st.orcaFound === false ? " (OrcaSlicer wasn't found on this computer.)" : ""} Try fewer words, or use <b>My printer isn't listed</b>.</p>` : "";
        $$("[name=ps-pick]", box).forEach((r) => (r.onchange = () => { st.pick = r.value; $("#ps-next", box).disabled = false; }));
      };
      let t = null;
      $("#ps-q", box).oninput = (ev) => {
        clearTimeout(t);
        t = setTimeout(guard(async () => {
          st.q = ev.target.value.trim();
          const r = st.q ? await api(`/api/printer-catalog?q=${encodeURIComponent(st.q)}`) : { results: [] };
          st.results = r.results; st.orcaFound = r.orca_found; list();
        }), 200);
      };
      list();
      $("#ps-q", box).focus();
      $("#ps-next", box).onclick = guard(async () => {
        const d = await api(`/api/printer-catalog/details?name=${encodeURIComponent(st.pick)}`);
        st.fields = {}; st.src = {};
        merge(d.fields, d.builtin ? "builtin" : "orca");
        st.name = d.name;
        if (!d.builtin) st.fields.orca_printer = st.pick;
        st.stage = "klipper"; draw();
      });
      $("#ps-manual", box).onclick = () => { st.pick = null; st.fields = {}; st.src = {}; st.name = st.q || ""; st.stage = "klipper"; draw(); };
      if ($("#ps-skip", box)) $("#ps-skip", box).onclick = guard(async () => { await finish(); $("#dlg").close(); toast("You can add your printer any time on Printers"); });
    } else if (st.stage === "klipper") {
      box.innerHTML = `${steps}<h2>Does it run Klipper?</h2>
        <p class="lead">Klipper printers keep their exact limits (speeds, temperatures, toolheads) in a file called <code>printer.cfg</code>.
          Adding it makes your profiles match your printer exactly. Not sure? Skip this, it's optional.</p>
        <details class="quiet" open><summary>How to get printer.cfg</summary>
          <ol class="small">
            <li>Find your printer's IP address on its screen (usually <b>Settings → Network</b> or <b>Wi-Fi</b>).</li>
            <li>On this computer, type that address into a web browser. Your printer's web page opens (<b>Mainsail</b> or <b>Fluidd</b>).</li>
            <li>Mainsail: click <b>Machine</b> in the left menu. Fluidd: click <b>{…} Configuration</b>.</li>
            <li>Find <b>printer.cfg</b> and download it, plus any files it includes (they're listed at its top as
              <code>[include …]</code>).</li>
          </ol>
          <p class="small muted">Snapmaker U1, Voron, Sovol SV08 and Qidi printers run Klipper with Mainsail or Fluidd. Bambu Lab and Prusa
            printers, and the Elegoo Centauri Carbon, don't give you a printer.cfg: skip this step.</p></details>
        <div class="drop"><input type="file" id="ps-cfg" multiple accept=".cfg,.conf,.txt"></div>
        <p id="ps-cfg-msg" class="small">${st.cfgNote}</p>
        <div class="actions"><button type="button" class="primary" id="ps-next">${st.cfgNote ? "Next" : "Skip, it's not Klipper"}</button>
          <button type="button" class="link" id="ps-back">Back</button></div>`;
      $("#ps-cfg", box).onchange = guard(async (ev) => {
        const fd = new FormData();
        for (const f of ev.target.files) fd.append("files", f);
        const r = await api("/api/klipper/parse", { method: "POST", body: fd });
        const n = Object.keys(r.fields).length;
        merge(r.fields, "cfg");
        st.cfgNote = n ? `✓ Read ${n} setting${n > 1 ? "s" : ""} from your config.` : "No [printer] or [extruder] sections in those files.";
        draw();
      });
      $("#ps-next", box).onclick = () => { st.stage = "details"; draw(); };
      $("#ps-back", box).onclick = () => { st.stage = "find"; draw(); };
    } else {
      const missing = SETUP_FIELDS.filter(([k]) => st.fields[k] == null || st.fields[k] === "");
      box.innerHTML = `${steps}<h2>Check the details</h2>
        <p class="lead">${missing.length ? `${missing.length} detail${missing.length > 1 ? "s are" : " is"} still empty. Fill in what you know, or let the AI look it up.`
          : "Everything's filled in. Check it looks right, then save."}</p>
        <div><label>Name</label><input id="ps-name" value="${esc(st.name)}" placeholder="e.g. Elegoo Centauri Carbon" required></div>
        <div class="row" style="margin-top:12px">${SETUP_FIELDS.map(([k, l, t]) => `<div class="${st.fields[k] == null || st.fields[k] === "" ? "empty-field" : ""}">
          <label>${esc(l)} ${st.src[k] ? `<span class="chip tiny">${SRC_NAME[st.src[k]]}</span>` : ""}</label>
          ${k === "kinematics" ? `<select data-f="${k}"><option value="">—</option>${["corexy", "cartesian", "delta", "hbot"].map((v) =>
            `<option ${st.fields[k] === v ? "selected" : ""}>${v}</option>`).join("")}</select>`
            : `<input data-f="${k}" type="text" inputmode="decimal" value="${esc(st.fields[k] ?? "")}">`}</div>`).join("")}</div>
        <div class="card ai-card">
          <b>Look it up on the web</b>
          <p class="small muted">The AI reads spec pages for your printer and fills the empty boxes. It only uses numbers written on those pages,
            and shows where each came from.</p>
          <div class="actions" style="margin-top:6px"><button type="button" id="ps-ai">Find missing details</button></div>
          <div id="ps-ai-out" class="small">${st.pages.length ? `From: ${st.pages.map((x) => `<a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer">${esc(x.title)}</a>`).join(" · ")}` : ""}</div>
        </div>
        <h3>Upgrades</h3>
        <p class="small muted">Tick what it has to control it from Orbit. You can change this later in Settings → Upgrades.</p>
        ${Object.entries(state.upgrades.kinds).map(([k, d]) => `<label class="opt"><input type="checkbox" data-upg="${k}" ${st.upgrades.has(k) ? "checked" : ""}>
        <span>${esc(d.label)} <span class="small muted">${esc(d.about)}</span></span></label>`).join("")}
        ${status.example_id ? `<label class="opt" style="margin-top:12px"><input type="checkbox" id="ps-rm-example" ${(st.fields.orca_printer || "").startsWith("Snapmaker U1") ? "" : "checked"}>
        <span>Remove the example Snapmaker U1 that Orbit starts with</span></label>` : ""}
        <div class="actions"><button type="button" class="primary" id="ps-save">Save printer</button>
          <button type="button" class="link" id="ps-back">Back</button></div>`;
      const read = () => {
        st.name = $("#ps-name", box).value.trim();
        st.upgrades = new Set($$("[data-upg]:checked", box).map((x) => x.dataset.upg));
        $$("[data-f]", box).forEach((el) => {
          const v = el.value.trim(), k = el.dataset.f;
          const val = v === "" ? null : k === "kinematics" ? v : Number(v.replace(",", "."));
          if (val !== st.fields[k] && !(val == null && st.fields[k] == null)) { st.fields[k] = val; st.src[k] = val == null ? undefined : "you"; }
        });
      };
      $("#ps-back", box).onclick = () => { read(); st.stage = "klipper"; draw(); };
      $("#ps-ai", box).onclick = guard(async () => {
        read();
        if (!st.name) return toast("Type the printer's name first", true);
        const b = $("#ps-ai", box); b.disabled = true; b.textContent = "Searching… (about a minute)";
        try {
          const r = await api("/api/printers/ai-lookup", { json: { model: st.name } });
          const vals = Object.fromEntries(Object.entries(r.specs).map(([k, v]) => [k, v.value]));
          const before = Object.keys(st.fields).filter((k) => st.fields[k] != null).length;
          merge(vals, "web", true);
          st.pages = r.pages;
          const added = Object.keys(st.fields).filter((k) => st.fields[k] != null).length - before;
          toast(r.pages.length ? `Filled ${added} detail${added === 1 ? "" : "s"} from ${r.pages.length} page${r.pages.length > 1 ? "s" : ""}` : "No spec pages found for that name", !r.pages.length);
          draw();
        } catch (e) { b.disabled = false; b.textContent = "Find missing details"; $("#ps-ai-out", box).innerHTML = `<span class="warn-text">${esc(e.message)}</span>`; }
      });
      $("#ps-save", box).onclick = guard(async () => {
        read();
        if (!st.name) return toast("Give the printer a name", true);
        const data = { ...st.fields, toolheads: st.fields.toolheads || 1 };
        const pr = await api("/api/printers", { json: { name: st.name, data } });
        for (const k of st.upgrades) await api(`/api/printers/${pr.id}/upgrades/${k}`, { method: "PUT", json: { installed: true } });
        if ($("#ps-rm-example", box)?.checked && status.example_id) await api(`/api/printers/${status.example_id}`, { method: "DELETE" });
        await finish();
        $("#dlg").close();
        toast(`${pr.name} added`);
        await loadPrinters(); show("printers");
      });
    }
  };
  draw();
}

function printerForm(p) {
  openDialog(`<h2>${p.id ? "Edit printer" : "Add printer"}</h2>
    <div><label>Name</label><input name="name" required value="${esc(p.name)}"></div>
    <div class="row" style="margin-top:10px">${PRINTER_FIELDS.map(([k, l, t]) => `<div><label>${esc(l)}</label>
      <input name="${k}" type="${t}" step="any" value="${esc(p.data[k] ?? "")}"></div>`).join("")}</div>
    <p class="small muted">"Orca printer preset name" must match the printer's name in Orca exactly (e.g. Snapmaker U1 (0.4 nozzle));
      exported filaments are made for that printer.</p>
    <div style="margin-top:10px"><label>Notes</label><textarea name="notes" rows="2">${esc(p.data.notes ?? "")}</textarea></div>
    <div class="actions"><button class="primary" value="save">Save</button><button value="cancel" formnovalidate>Cancel</button></div>`,
  async (fd) => {
    const data = { ...p.data };
    for (const [k, , t] of PRINTER_FIELDS) {
      const v = fd.get(k);
      data[k] = v === "" ? null : t === "number" ? Number(v) : v;
    }
    data.notes = fd.get("notes");
    await api(p.id ? `/api/printers/${p.id}` : "/api/printers", { method: p.id ? "PUT" : "POST",
      json: { name: fd.get("name"), data } });
    toast("Saved");
    renderPrinters();
  });
}

function klipperDialog(p) {
  let parsed = null;
  const form = openDialog(`<h2>Import Klipper config into ${esc(p.name)}</h2>
    <p class="muted">Pick <code>printer.cfg</code> plus any files it includes (hold Ctrl/Cmd to pick several). On the U1 you can download them
    from the printer's web interface (Fluidd/Mainsail → Machine/Config).</p>
    <div class="drop"><input type="file" name="files" multiple accept=".cfg,.conf,.txt"></div>
    <div id="cfg-preview" style="margin-top:10px"></div>
    <div class="actions"><button class="primary" value="apply" id="cfg-apply" disabled>Apply to printer</button>
      <button value="cancel" formnovalidate>Cancel</button></div>`,
  async () => {
    if (!parsed) return false;
    await api(`/api/printers/${p.id}`, { method: "PUT", json: { name: p.name, data: { ...p.data, ...parsed.fields } } });
    toast("Printer updated. Use Rebuild on profiles to apply the new limits.");
    renderPrinters();
  });
  form.elements.files.onchange = guard(async () => {
    const fd = new FormData();
    for (const f of form.elements.files.files) fd.append("files", f);
    parsed = await api("/api/klipper/parse", { method: "POST", body: fd });
    const s = parsed.summary;
    $("#cfg-preview").innerHTML = `
      <dl class="kv">${Object.entries(parsed.fields).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("") ||
        "<dt>Nothing found</dt><dd>No [printer] or [extruder] sections in those files.</dd>"}</dl>
      ${s.extruders.length ? `<p class="small muted">Toolheads: ${s.extruders.map((e) =>
        `${esc(e.name)} (max ${esc(e.max_temp ?? "?")} °C${e.pressure_advance != null ? `, PA ${esc(e.pressure_advance)}` : ""})`).join(", ")}</p>` : ""}`;
    $("#cfg-apply").disabled = !Object.keys(parsed.fields).length;
  });
}

/* ======================= SPOOLS ======================= */
function spoolBar(sp) {
  const pct = sp.percent ?? 0;
  return `<div class="bar-meter ${sp.low ? "low" : ""}"><span style="width:${pct}%"></span></div>
    <div class="small"><b>${spoolLeft(sp)}</b>${sp.net_g ? ` of ${Math.round(sp.net_g)} g` : ""}${sp.percent != null ? ` · ${sp.percent}%` : ""}</div>`;
}

function spoolsCard(p) {
  const list = (p.spools || []).filter((s) => s.status === "active");
  return `<h2>Spools</h2><div class="card">
    ${list.length ? `<div class="spool-row">${list.map((sp) => `<div class="spool-mini"><b>#${sp.number}</b> ${spoolBar(sp)}
      ${sp.loaded_in.length ? `<div class="small muted">in ${sp.loaded_in.map((l) => `T${l.toolhead}`).join(", ")}</div>` : ""}</div>`).join("")}</div>`
      : `<p class="small muted" style="margin-top:0">No spools of this filament yet.</p>`}
    <div class="actions"><button type="button" id="pf-add-spool">+ Add spool</button>
      <button type="button" onclick="show('spools')">All spools</button></div></div>`;
}

async function spoolForm(sp, after) {
  if (!state.profiles.length) state.profiles = await api("/api/profiles");
  const profs = state.profiles.filter((p) => !p.trial_of);
  const edit = !!sp.id;
  openDialog(`<h2>${edit ? `Edit ${esc(sp.label)}` : "Add spools"}</h2>
    ${edit ? "" : `<div><label>Filament (profile)</label><select name="profile_id" required>${profs.map((p) =>
      `<option value="${p.id}" ${p.id == sp.profile_id ? "selected" : ""}>${esc(p.name.split(" @")[0])}</option>`).join("")}</select></div>`}
    <div class="row" style="margin-top:10px">
      ${edit ? `<div><label>Number</label><input name="number" type="number" min="1" value="${esc(sp.number)}"></div>`
        : `<div><label>How many spools</label><input name="count" type="number" min="1" max="50" value="1"></div>`}
      <div><label>Filament on a full spool (g)</label><input name="net_g" type="text" inputmode="decimal" value="${esc(sp.net_g ?? 1000)}"></div>
      <div><label>Empty spool weight (g)</label><input name="tare_g" type="text" inputmode="decimal" value="${esc(sp.tare_g ?? "")}" placeholder="e.g. 180"></div>
      <div><label>Left now (g)</label><input name="remaining_g" type="text" inputmode="decimal" value="${esc(sp.remaining_g ?? "")}" placeholder="full"></div>
      <div><label>Price paid for this spool</label><input name="price" type="text" inputmode="decimal" value="${esc(sp.price ?? "")}" placeholder="from the filament log"></div>
    </div>
    <p class="small muted">The empty spool weight lets you weigh the spool on a kitchen scale to see what's really left.
      Weigh an empty spool of the same brand, or check the maker's site (cardboard spools are often 120–180 g, plastic 180–250 g).</p>
    <div><label>Notes</label><input name="notes" value="${esc(sp.notes ?? "")}" placeholder="e.g. opened March, dried 6 h"></div>
    <div class="actions"><button class="primary" value="save">${edit ? "Save" : "Add"}</button><button value="cancel" formnovalidate>Cancel</button></div>`,
  async (fd) => {
    const num = (k) => { const v = String(fd.get(k) ?? "").trim().replace(",", "."); return v === "" ? null : Number(v); };
    const body = { net_g: num("net_g"), tare_g: num("tare_g"), remaining_g: num("remaining_g"), price: num("price"), notes: fd.get("notes") };
    if (edit) {
      body.number = num("number");
      await api(`/api/spools/${sp.id}`, { method: "PUT", json: body });
      toast("Saved");
    } else {
      const made = await api("/api/spools", { json: { ...body, profile_id: Number(fd.get("profile_id")), count: num("count") || 1 } });
      toast(`Added ${made.map((m) => "#" + m.number).join(", ")}`);
    }
    (after || renderSpools)();
  });
}

function weighDialog(sp) {
  openDialog(`<h2>Weigh ${esc(sp.label)}</h2>
    <p class="muted">Put the spool on the scale, filament and all. Enter what it reads.</p>
    <div class="row"><div><label>Scale reading (g)</label><input name="gross" type="text" inputmode="decimal" required autofocus></div>
      <div><label>Empty spool weight (g)</label><input name="tare" type="text" inputmode="decimal" value="${esc(sp.tare_g ?? "")}" placeholder="if you know it"></div></div>
    <p class="small muted">The app thinks ${spoolLeft(sp)}. No empty spool to weigh? Leave that box blank:
      weigh a <b>new</b> spool before using it and the app works out the empty weight, or weigh before and after printing and
      the app checks the scale against what Orca counted.</p>
    <div class="actions"><button class="primary" value="save">Save</button><button value="cancel" formnovalidate>Cancel</button></div>`,
  async (fd) => {
    const n = (v) => (String(v ?? "").trim() === "" ? null : Number(String(v).replace(",", ".")));
    const r = await api(`/api/spools/${sp.id}/weigh`, { json: { gross_g: n(fd.get("gross")), tare_g: n(fd.get("tare")) } });
    renderSpools();
    if (r.mode === "compare") {
      const off = r.off_g, pct = r.counted_g ? Math.round((100 * off) / r.counted_g) : null;
      openDialog(`<h2>${esc(sp.label)}: scale vs Orca</h2>
        <dl class="kv"><dt>Scale says you used</dt><dd><b>${r.scale_used_g} g</b></dd>
          <dt>Orca counted</dt><dd><b>${r.counted_g} g</b></dd>
          <dt>Difference</dt><dd>${off > 0 ? "+" : ""}${off} g${pct != null ? ` (${pct > 0 ? "+" : ""}${pct}%)` : ""}</dd>
          <dt>Left now</dt><dd><b>${spoolLeft(r)}</b></dd></dl>
        <p class="small muted">${!r.counted_g ? "Orca counted nothing in between: check the post-processing hook is set in the process you print with."
          : Math.abs(pct) <= 5 ? "Orca's count is close. Nothing to fix."
          : off > 0 ? "You used more than Orca counted: failed prints, purges or tests you didn't export. Mark failed prints on the Spools page, and check the filament's density in Orca."
          : "You used less than Orca counted: prints you exported but didn't print. Mark them as didn't print on the Spools page."}</p>
        <div class="actions"><button value="cancel" formnovalidate>OK</button></div>`, () => {});
      return false;  // keep the dialog open: it now shows the comparison
    }
    toast(r.message || `${Math.round(r.remaining_g)} g left`);
  });
}

const money = (v, cur) => `${cur && cur.length === 1 ? cur : ""}${Number(v).toFixed(2)}${cur && cur.length > 1 ? " " + cur : ""}`;

function dryLine(sp) {
  const d = sp.dry;
  if (d.days == null) return `Not opened yet · re-dry every ${d.every_days} days once open`;
  const since = `${Math.floor(d.days)} day${Math.floor(d.days) === 1 ? "" : "s"} since ${d.from === "dried" ? "drying" : "opening"}`;
  return d.due ? `⚠ Time to dry: ${since} (${esc(sp.material || "this material")} every ${d.every_days})${d.how ? ` · ${esc(d.how)}` : ""}`
    : `${since} · dry again in ${Math.ceil(d.every_days - d.days)} days`;
}

function dryDialog(sp) {
  const m = /(\d+)\s*-?\s*(\d+)?\s*°C.*?(\d+)\s*-?\s*(\d+)?\s*h/.exec(sp.dry.how || "");
  openDialog(`<h2>Dried ${esc(sp.label)}</h2>
    <p class="muted">${sp.dry.how ? `For ${esc(sp.material || "this")}: ${esc(sp.dry.how)}.` : ""} Saving this restarts the re-dry countdown
      (every ${sp.dry.every_days} days for ${esc(sp.material || "this material")}).</p>
    <div class="row"><div><label>Temperature (°C)</label><input name="temp" type="text" inputmode="decimal" value="${m ? esc(m[2] || m[1]) : ""}"></div>
      <div><label>Hours</label><input name="hours" type="text" inputmode="decimal" value="${m ? esc(m[4] || m[3]) : ""}"></div></div>
    <div><label>Notes</label><input name="notes" placeholder="e.g. food dehydrator, 12% humidity after"></div>
    ${sp.last_dried ? `<p class="small muted">Last dried ${fmtDate(sp.last_dried.created)}${sp.last_dried.hours ? `: ${sp.last_dried.hours} h at ${sp.last_dried.temp_c} °C` : ""}.</p>` : ""}
    <div class="actions"><button class="primary" value="save">Save</button><button value="cancel" formnovalidate>Cancel</button></div>`,
  async (fd) => {
    const n = (v) => (String(v ?? "").trim() === "" ? null : Number(String(v).replace(",", ".")));
    await api(`/api/spools/${sp.id}/dry`, { json: { temp_c: n(fd.get("temp")), hours: n(fd.get("hours")), notes: fd.get("notes") } });
    toast("Saved: re-dry countdown restarted");
    renderSpools();
  });
}

const USE_STATUS = { counted: "Counted", not_printed: "Didn't print", failed: "Failed" };

/* A spool's tags. The 3D-printed tag opens the filament's profile; the NFC tag is this exact spool
   (what's left, weigh it, load it into a toolhead, which also sets Orca's slot). */
async function tagDialog(sp) {
  const t = await api(`/api/spools/${sp.id}/tag`);
  const form = openDialog(`<h2>Tags for ${esc(sp.label)}</h2>
    <div class="tag-cols">
      <div class="tag-col">
        <div class="tag-kind">3D-printed tag</div>
        <p class="small muted">${t.printed_opens === "profile" ? "Opens the filament's <b>profile</b> when scanned: its settings, ready for Orca."
          : "This filament has no profile yet, so it opens the spool for now."}</p>
        <div class="tag-preview"><div class="qr-img">${t.printed_svg}</div>
          <div><div class="tag-number">#${t.number}</div><div class="small">${esc(sp.name)}</div></div></div>
        <div class="actions"><a class="btn primary" href="/api/spools/${sp.id}/tag.3mf" download>Download .3mf</a></div>
        <p class="small muted">About ${Math.ceil(t.size_mm)} mm wide, with the number and filament under the QR code. Two colours (a filament
          per part in Orca), or one colour with hollow squares.</p>
      </div>
      <div class="tag-col">
        <div class="tag-kind">NFC tag <span class="chip tiny">this spool</span></div>
        <p class="small muted">Tap your phone on it to open <b>this exact spool</b>: what's left, weigh it, or load it into a toolhead
          (which also puts it in Orca's slot). Works with NTAG213/215/216 stickers or cards: this link is ${t.nfc_bytes} bytes.</p>
        <details class="quiet" open><summary>Write it with your Android phone</summary>
          <div class="tag-preview"><div class="qr-img small-qr">${t.write_svg}</div>
            <p class="small">Scan this with your phone's camera, tap <b>Write NFC tag</b>, then hold the tag to the back of the phone.
              Needs Chrome on Android.</p></div></details>
        <details class="quiet"><summary>With an NFC app (iPhone or Android)</summary>
          <ol class="small"><li>Install <b>NFC Tools</b> (free).</li><li><b>Write → Add a record → URL/URI</b>, paste this link:</li></ol>
          <div class="copyline"><code id="nfc-url">${esc(t.url)}</code><button type="button" id="nfc-copy">Copy</button></div>
          <ol class="small" start="3"><li><b>Write</b>, and hold the tag to your phone.</li></ol></details>
        <details class="quiet"><summary>With a USB encoder</summary>
          <p class="small muted">Most encoder software can write a URL record (paste the link above), or load one of these:</p>
          <div class="actions"><a class="btn" href="/api/spools/${sp.id}/tag.ndef" download>NDEF message (.ndef)</a>
            <a class="btn" href="/api/spools/${sp.id}/tag.ndef?tlv=true" download>Tag memory (.bin)</a>
            <a class="btn" href="/api/spools/tags.csv" download>All spools (.csv)</a></div></details>
        <p class="small muted" style="margin-top:10px">No NFC yet? A <a href="/api/spools/${sp.id}/tag.svg" target="_blank" rel="noopener">paper label</a>
          (62 × 29 mm) carries the same spool link as a QR code. Tag ID <code>${esc(t.uid)}</code> never changes.</p>
      </div>
    </div>
    <div class="actions"><button value="cancel" formnovalidate>Close</button></div>`, () => {});
  $("#nfc-copy", form).onclick = async () => {
    try { await navigator.clipboard.writeText(t.url); toast("Link copied"); }
    catch { getSelection().selectAllChildren($("#nfc-url", form)); toast("Press Ctrl+C to copy"); }
  };
}

/* Scanned a spool tag on this computer: show that spool. */
async function openSpoolByTag(uid) {
  const sp = await api(`/api/spools/by-tag/${encodeURIComponent(uid)}`);
  if (sp.status !== "active") $("#spool-all").checked = true;
  show("spools");
  await renderSpools();
  const card = $(`[data-spool-card="${sp.id}"]`);
  if (card) { card.scrollIntoView({ behavior: "smooth", block: "center" }); card.classList.add("flash"); setTimeout(() => card.classList.remove("flash"), 2400); }
  toast(`${sp.label}: ${spoolLeft(sp)}`);
}

function spoolCard(sp) {
  return `<div class="card spool ${sp.status !== "active" ? "done" : ""}" data-spool-card="${sp.id}">
        <div class="title"><span class="swatch" style="background:${esc(sp.colour || "#ccc")}"></span> ${esc(sp.name)} <span class="muted">#${sp.number}</span>
          ${sp.status !== "active" ? `<span class="tag">${esc(sp.status)}</span>` : ""}</div>
        <div class="small muted">${esc(sp.material || "")}${sp.loaded_in.length ? ` · in ${sp.loaded_in.map((l) => `${esc(l.printer.split(" (")[0])} T${l.toolhead}`).join(", ")}` : ""}</div>
        ${spoolBar(sp)}
        <div class="small muted">${sp.prints ? `${sp.prints} print${sp.prints > 1 ? "s" : ""}, ${sp.printed_g} g${sp.printed_cost != null ? ` (${money(sp.printed_cost, sp.currency)})` : ""}` : "No prints counted yet"}${sp.notes ? ` · ${esc(sp.notes)}` : ""}</div>
        <div class="small ${sp.dry.due ? "dry-due" : "muted"}">${dryLine(sp)}</div>
        <div class="actions">
          <button type="button" data-spool="weigh" data-id="${sp.id}">Weigh</button>
          <button type="button" data-spool="tag" data-id="${sp.id}" title="Print a tag with this spool's number and QR code">Tag</button>
          <button type="button" data-spool="dry" data-id="${sp.id}">Dried</button>
          <button type="button" data-spool="edit" data-id="${sp.id}">Edit</button>
          <details class="menu"><summary class="btn icon-only" aria-label="More for ${esc(sp.label)}" title="More">${icon("more")}</summary><div class="menu-pop">
            ${sp.status === "active" ? `<button type="button" data-spool="empty" data-id="${sp.id}">Used up</button>`
              : `<button type="button" data-spool="active" data-id="${sp.id}">Back in use</button>`}
            <button type="button" class="danger" data-spool="del" data-id="${sp.id}">Delete</button></div></details>
        </div></div>`;
}

function drawSpoolCards() {
  const box = $("#spool-cards");
  if (!box) return;
  const v = listView("spools", state.spools || [], { name: (sp) => `${sp.name} ${String(sp.number).padStart(4, "0")}`,
    created: (sp) => sp.created || sp.id, text: (sp) => [sp.name, sp.label, sp.material, sp.colour_name, sp.notes, sp.uid].join(" ") });
  listPager("spools", v, $("#spool-pager"), drawSpoolCards, "spools");
  box.innerHTML = v.items.map(spoolCard).join("") || (state.spools?.length
    ? `<div class="empty">Nothing matches that search.</div>`
    : `<div class="empty">No spools yet. Add one with <b>+ Add spool</b>, or pick a spool when you scan a swatch.</div>`);
  $$("[data-spool]").forEach((b) => (b.onclick = guard(async () => {
    const sp = state.spools.find((x) => x.id == b.dataset.id), act = b.dataset.spool;
    if (act === "weigh") return weighDialog(sp);
    if (act === "tag") return tagDialog(sp);
    if (act === "edit") return spoolForm(sp);
    if (act === "dry") return dryDialog(sp);
    if (act === "del") { if (!confirm(`Delete ${sp.label}? Its print history stays.`)) return; await api(`/api/spools/${sp.id}`, { method: "DELETE" }); }
    if (act === "empty" || act === "active") await api(`/api/spools/${sp.id}`, { method: "PUT", json: { status: act } });
    renderSpools();
  })));
}

async function renderSpools() {
  const all = $("#spool-all").checked;
  if (!state.useSize) { try { state.useSize = Number(localStorage.getItem("orbit-prints-per-page")) || 10; } catch { state.useSize = 10; } }
  const [list, usePage, hook, restock] = await Promise.all([api(`/api/spools?include_done=${all}`),
    api(`/api/usage/page?size=${state.useSize}&page=${state.usePage || 1}`), api("/api/usage/hook"), api("/api/restock")]);
  const use = usePage.items;
  state.usePage = usePage.page;
  state.spools = list;
  const groups = {};
  list.forEach((sp) => (groups[sp.name] ||= []).push(sp));
  $("#spools-body").innerHTML = `
    <div class="list-controls" id="spool-controls"></div>
    <div class="cards" id="spool-cards"></div>
    <div class="pager list-pager" id="spool-pager"></div>

    ${restock.length ? `<h2>Running low</h2><div class="card"><table class="settings">${restock.map((r) => `<tr>
        <td><span class="swatch" style="background:${esc(r.colour || "#ccc")}"></span> <b>${esc(r.name)}</b>
          <div class="small muted">${esc(r.spools.join(", "))}</div></td>
        <td class="nowrap"><b>${Math.round(r.left_g)} g</b> left</td>
        <td>${r.store_url ? `<a href="${esc(r.store_url)}" target="_blank" rel="noopener noreferrer">Buy more</a>` : `<span class="small muted">no store link (add it on the filament)</span>`}
          ${r.price_per_g != null ? `<div class="small muted">last paid ${money(r.price_per_g * 1000, r.currency)}/kg</div>` : ""}</td></tr>`).join("")}</table>
      <p class="small muted" style="margin-bottom:0">Filaments with under 150 g (or 20% of a spool) left and no full spool waiting.</p></div>` : ""}

    <h2>Recent prints</h2>
    <div class="card">
    ${use.length ? `<table class="settings usage">${use.map((u) => `<tr class="${u.status !== "counted" ? "muted" : ""}">
        <td>${esc(u.job || "Print")}<div class="small muted">${fmtDate(u.created)} · T${u.slot}</div></td>
        <td>${esc(u.filament || "?")}<div class="small">
          <select data-use-spool="${u.id}"><option value="">no spool</option>${list.filter((sp) => !u.profile_id || sp.profile_id === u.profile_id || sp.id === u.spool_id).map((sp) =>
            `<option value="${sp.id}" ${sp.id === u.spool_id ? "selected" : ""}>${esc(sp.label)}</option>`).join("")}</select></div></td>
        <td class="nowrap"><b>${u.counted_g.toFixed(1)} g</b>${u.counted_g !== u.grams ? `<div class="small muted">of ${u.grams.toFixed(1)} g</div>` : ""}
          ${u.cost != null ? `<div class="small">${money(u.cost, u.currency)}</div>` : ""}</td>
        <td class="nowrap small">${esc(USE_STATUS[u.status])}${u.status === "failed" ? ` at ${esc(u.data.percent)}%` : ""}<div class="use-acts">
          ${u.status !== "not_printed" ? `<button type="button" class="link small" data-use="not_printed" data-id="${u.id}">didn't print</button>` : ""}
          ${u.status !== "failed" ? `<button type="button" class="link small" data-use="failed" data-id="${u.id}">failed part way</button>` : ""}
          ${u.status !== "counted" ? `<button type="button" class="link small" data-use="counted" data-id="${u.id}">printed fully</button>` : ""}</div></td>
      </tr>`).join("")}</table>
      ${(() => { const c = use.filter((u) => u.cost != null && u.status !== "not_printed"); return c.length
        ? `<p class="small muted" style="margin-bottom:0">${c.length === 1 ? "This print" : `These ${c.length} prints`}: <b>${money(c.reduce((a, u) => a + u.cost, 0), c[0].currency)}</b> of filament.</p>`
        : `<p class="small muted" style="margin-bottom:0">Add a price on the filament (or the spool) to see what each print costs.</p>`; })()}
      <div class="pager">
        <label class="small">Show <select id="use-size">${[10, 25, 50, 100].map((n) => `<option value="${n}" ${usePage.size === n ? "selected" : ""}>${n}</option>`).join("")}</select> a page</label>
        <span class="small muted">${(usePage.page - 1) * usePage.size + 1}–${(usePage.page - 1) * usePage.size + use.length} of ${usePage.total}</span>
        ${usePage.pages > 1 ? `<div class="pager-nav">
          <button type="button" class="small" data-use-page="${usePage.page - 1}" ${usePage.page <= 1 ? "disabled" : ""}>‹ Newer</button>
          <span class="small">Page ${usePage.page} of ${usePage.pages}</span>
          <button type="button" class="small" data-use-page="${usePage.page + 1}" ${usePage.page >= usePage.pages ? "disabled" : ""}>Older ›</button>
        </div>` : ""}
      </div>` : `<p class="small muted" style="margin:0">No prints counted yet. Link your printer on the Printers page (or set up the Orca hook below), then print.</p>`}
    </div>

    <h2>Count prints from Orca automatically</h2>
    <div class="card">
      <p class="small" style="margin-top:0">Orca can run Orbit after every slice you <b>export or send to the printer</b>. It reads how many grams
        each filament slot uses and takes them off the spool loaded in that toolhead. It only reads the G-code, never changes it.</p>
      <label class="opt"><input type="checkbox" class="switch" id="hook-auto" ${hook.auto ? "checked" : ""}>
        <span><b>Keep it in all my Orca process presets</b> <span class="small muted">(checks every 30 s, and adds it to new ones)</span></span></label>
      ${hook.auto ? `<p class="small" style="margin:6px 0">${hook.presets.length
        ? `${hook.presets.filter((x) => x.has_hook).length} of ${hook.presets.length} of your process presets have it.
           ${hook.presets.some((x) => !x.has_hook) ? "The rest get it within 30 seconds." : ""}`
        : "You don't have any process presets of your own yet."}
        ${hook.recently_added.length ? `<span class="muted">Added lately: ${hook.recently_added.slice(0, 5).map(esc).join(", ")}.</span>` : ""}</p>
      ${hook.current_is_system ? `<p class="small" style="color:var(--warn)">Orca is using <b>${esc(hook.current_process)}</b>, one of Orca's own
        process presets, which can't be changed. In Orca, save it as your own (the save icon next to the process), and it gets the line.</p>` : ""}
      <p class="small muted">Orca reads presets when it starts: if you just made a new process preset, restart Orca once for it to
        pick up the line.</p>` : ""}
      <label class="opt"><input type="checkbox" class="switch" id="hook-ask" ${hook.ask_when_short ? "checked" : ""}>
        <span><b>Ask "Print anyway?" when a spool won't last the print</b> <span class="small muted">(answering No stops Orca sending it)</span></span></label>
      <details class="small"><summary>Or add it by hand</summary>
      <ol class="small">
        <li>In Orca, open the <b>process</b> (print settings) and turn on <b>Advanced</b> view.</li>
        <li>Go to <b>Others → Post-processing Scripts</b> and paste this line:</li>
      </ol>
      <div class="copyline"><code id="hook-cmd">${esc(hook.command)}</code><button type="button" id="hook-copy">Copy</button></div>
      <ol class="small" start="3">
        <li>Save the process preset. Do it for each process preset you print with.</li>
      </ol></details>
      <p class="small muted">If Orbit isn't open when you export, the print is counted the next time it starts.
        Slicing alone counts nothing; only export or send does. If a print fails, mark it above so the spool gets the rest back.</p>
    </div>`;

  listBar("spools", $("#spool-controls"), "Search spools: name, material, colour, notes…", drawSpoolCards);
  drawSpoolCards();
  $$("[data-use]").forEach((b) => (b.onclick = guard(async () => {
    const body = { status: b.dataset.use };
    if (body.status === "failed") {
      const pct = prompt("How far did it get? (percent, e.g. 40)", "50");
      if (pct === null) return;
      body.percent = Number(String(pct).replace("%", "").replace(",", "."));
    }
    await api(`/api/usage/${b.dataset.id}`, { method: "PUT", json: body });
    renderSpools();
  })));
  $$("[data-use-page]").forEach((b) => (b.onclick = () => { state.usePage = Number(b.dataset.usePage); renderSpools(); }));
  if ($("#use-size")) $("#use-size").onchange = (ev) => {
    state.useSize = Number(ev.target.value); state.usePage = 1;
    try { localStorage.setItem("orbit-prints-per-page", String(state.useSize)); } catch {}
    renderSpools();
  };
  $$("[data-use-spool]").forEach((sel) => (sel.onchange = guard(async () => {
    await api(`/api/usage/${sel.dataset.useSpool}`, { method: "PUT", json: { spool_id: sel.value ? Number(sel.value) : null } });
    renderSpools();
  })));
  $("#hook-ask").onchange = guard(async (ev) => {
    await api("/api/settings/hook", { method: "PUT", json: { ask_when_short: ev.target.checked } });
    toast(ev.target.checked ? "Orca will ask before printing with too little filament" : "Off: you'll just get a warning");
  });
  $("#hook-auto").onchange = guard(async (ev) => {
    const r = await api("/api/settings/hook", { method: "PUT", json: { auto: ev.target.checked } });
    toast(r.auto ? `On: ${r.presets.filter((x) => x.has_hook).length} of ${r.presets.length} process presets have it` : "Off");
    renderSpools();
  });
  $("#hook-copy").onclick = async () => {
    try { await navigator.clipboard.writeText(hook.command); toast("Copied"); }
    catch { getSelection().selectAllChildren($("#hook-cmd")); toast("Press Ctrl+C to copy"); }
  };
}
$("#add-spool").onclick = () => spoolForm({});
$("#spool-all").onchange = () => renderSpools();
$("#count-gcode").onclick = () => $("#count-gcode-file").click();
$("#count-gcode-file").onchange = guard(async (ev) => {
  const f = ev.target.files[0];
  if (!f) return;
  const fd = new FormData(); fd.append("file", f);
  ev.target.value = "";
  const r = await api("/api/usage/gcode", { method: "POST", body: fd });
  toast(r.message);
  renderSpools();
});

/* Follow Orca: when a filament slot or a linked printer changes in Orca, update what's on screen. */
async function followOrca() {
  if (document.visibilityState !== "visible") return;
  try {
    drawFit();
    const r = await api("/api/orca/live");
    if (r.alerts !== state.alertCount) { state.alertCount = r.alerts; showAlerts(); }
    if (!r.changed?.length) return;
    const view = localStorage.getItem("ff-view");
    if ($("#dlg").open) return;
    if (view === "printers") renderPrinters();
    else if (view === "spools") renderSpools();
    else if (view === "profiles" && state.current) renderProfile(state.current);
  } catch {}
}
setInterval(followOrca, 3000);

/* "New filament detected" → make the filament (log entry), a profile and a spool, loaded in that toolhead. */
async function newFilamentDialog(a, after) {
  const info = await api(`/api/orca/preset?name=${encodeURIComponent(a.data.orca_name)}`);
  const f = info.filament || {};
  const pr = state.printers.find((x) => x.id === a.data.printer_id);
  const where = pr ? `${pr.name.split(" (")[0]} T${a.data.slot}` : `T${a.data.slot}`;
  const colour = f.colour_hex || a.data.colour || "#cccccc";
  openDialog(`<h2>New filament on ${esc(where)}</h2>
    <p class="muted">Orca has <b>${esc(info.name)}</b> in this slot. ${info.generic
      ? "That's a generic preset, so tell the app what the filament really is."
      : info.found ? "Details are filled in from Orca's preset; check them." : "Orca's preset file wasn't found, so fill in what you know."}</p>
    <div class="row">
      <div><label>Brand</label><input name="brand" value="${esc(f.brand || "")}" placeholder="e.g. Polymaker"></div>
      <div><label>Name</label><input name="name" required value="${esc(info.generic ? "" : f.name || info.name)}" placeholder="e.g. PolyTerra PLA"></div>
      <div><label>Material</label><select name="material" required>${state.meta.materials.map((m) =>
        `<option ${m.name === (f.material || "PLA") ? "selected" : ""}>${esc(m.name)}</option>`).join("")}</select></div>
      <div><label>Colour</label><div style="display:flex;gap:6px"><input type="color" name="colour_hex" value="${esc(colour.slice(0, 7))}" style="width:48px;padding:2px">
        <input name="colour_name" value="${esc(f.colour_name || "")}" placeholder="e.g. Silver"></div></div>
      <div><label>Price (optional)</label><input name="price" type="text" inputmode="decimal" placeholder="e.g. 13"></div>
      <div><label>Weight on the spool, g (optional)</label><input name="spool_g" type="text" inputmode="decimal" placeholder="e.g. 1000"></div>
    </div>
    <p class="small muted">With a weight, it's also added to your <b>Spools</b> (filament level) and set as the spool in ${esc(where)}.
      It goes into your <b>Filaments</b> log either way.</p>
    <label class="opt"><input type="checkbox" name="profile" checked>
        <span>Also make a profile ${info.found && !info.generic ? `with Orca's ${info.settings_count} settings for it` : "(from the material's starting values)"}</span></label>
    <div class="actions"><button class="primary" value="save">Save</button><button value="cancel" formnovalidate>Not now</button></div>`,
  async (fd) => {
    const num = (k) => { const v = String(fd.get(k) || "").trim().replace(",", "."); return v ? Number(v) : null; };
    const r = await api("/api/orca/adopt", { json: {
      orca_name: a.data.orca_name, printer_id: a.data.printer_id, slot: a.data.slot, alert_id: a.id,
      make_profile: fd.get("profile") === "on", spool_g: num("spool_g"),
      filament: { brand: fd.get("brand") || null, name: fd.get("name"), material: fd.get("material"),
        colour_hex: fd.get("colour_hex"), colour_name: fd.get("colour_name") || null, price: num("price"),
        weight_g: num("spool_g") && num("spool_g") >= 1000 ? num("spool_g") : null, spec: f.spec || {} } } });
    toast(`Added ${fd.get("name")}${r.profile_id ? " and its profile" : ""}${r.spool ? `, spool ${r.spool.label}` : ""}`);
    after?.();
    if (r.profile_id) { state.current = r.profile_id; show("profiles"); } else show("filaments");
  });
}

async function showAlerts() {
  const box = $("#alerts");
  const list = state.alertCount ? await api("/api/alerts") : [];
  box.hidden = !list.length;
  box.innerHTML = list.map((a) => `<div class="alert ${esc(a.kind)}"><span>${icon({ phone: "phone", phone_loaded: "phone", share: "box", new_filament: "spool", update: "spark" }[a.kind] || "alert")} ${esc(a.message)}${a.kind === "fan" ? ` <span class="small muted nowrap">${fmtDate(a.created)}</span>` : ""}</span>
    <span>${a.kind === "phone" ? `<button type="button" class="primary" data-review="${a.id}">Review</button> ` : ""}
    ${a.kind === "new_filament" ? `<button type="button" class="primary" data-newfil="${a.id}">Yes</button>
      <button type="button" data-newfil-no="${a.id}">No</button>` : ""}
    ${a.kind === "share" ? `<button type="button" class="primary" data-open-friends="${a.id}">Open</button> ` : ""}
    ${a.kind === "fan" ? `<button type="button" class="primary" data-open-printers>Open</button> ` : ""}
    ${a.kind === "update" ? `<button type="button" class="primary" data-update="${a.id}">Update now</button> ` : ""}
    ${a.kind === "new_filament" ? "" : `<button type="button" class="link" data-alert="${a.id}">dismiss</button>`}</span></div>`).join("");
  const done = () => { state.alertCount = Math.max(0, (state.alertCount || 1) - 1); showAlerts(); };
  $$("[data-update]", box).forEach((b) => (b.onclick = guard(async () => {
    await api(`/api/alerts/${b.dataset.update}/seen`, { json: {} });
    state.settingsTab = "updates"; show("settings");
  })));
  $$("[data-newfil]", box).forEach((b) => (b.onclick = guard(async () => {
    newFilamentDialog(list.find((x) => x.id == b.dataset.newfil), done);
  })));
  $$("[data-newfil-no]", box).forEach((b) => (b.onclick = guard(async () => {
    const a = list.find((x) => x.id == b.dataset.newfilNo);
    await api("/api/orca/ignore", { json: { orca_name: a.data.orca_name, alert_id: a.id } });
    toast(a.data.generic ? "OK. Generic presets ask again next time they're loaded." : "OK, won't ask about that one again");
    done();
  })));
  $$("[data-open-printers]", box).forEach((b) => (b.onclick = () => show("printers")));
  $$("[data-open-friends]", box).forEach((b) => (b.onclick = guard(async () => {
    await api(`/api/alerts/${b.dataset.openFriends}/seen`, { json: {} });
    state.alertCount = Math.max(0, (state.alertCount || 1) - 1);
    showAlerts();
    show("friends");
  })));
  $$("[data-review]", box).forEach((b) => (b.onclick = guard(async () => {
    const a = list.find((x) => x.id == b.dataset.review);
    await api(`/api/alerts/${a.id}/seen`, { json: {} });
    state.alertCount = Math.max(0, (state.alertCount || 1) - 1);
    showAlerts();
    await swatchCheck(a.data.link, { printer_id: a.data.printer_id, toolhead: a.data.toolhead });
  })));
  $$("[data-alert]", box).forEach((b) => (b.onclick = guard(async () => {
    await api(`/api/alerts/${b.dataset.alert}/seen`, { json: {} });
    state.alertCount = Math.max(0, (state.alertCount || 1) - 1);
    showAlerts();
  })));
}

/* ======================= FRIENDS (sharing) ======================= */
const SHARE_STATUS = { queued: "waiting to send", sent: "sent, waiting for them to open the app", delivered: "delivered ✓",
  failed: "couldn't deliver within a week", cancelled: "cancelled", new: "new: review it", accepted: "added to your app ✓", declined: "declined" };

async function shareDialog(p) {
  const [friends, st] = await Promise.all([api("/api/share/friends"), api("/api/share/settings")]);
  const linked = friends.filter((f) => f.status === "linked");
  openDialog(`<h2>Share ${esc(p.name.split(" @")[0])}</h2>
    ${!linked.length ? `<p>You haven't linked any friends yet. On the <b>Friends</b> page, make a friend link and send it to them.</p>
      <div class="actions"><button type="button" class="primary" onclick="document.getElementById('dlg').close(); show('friends')">Go to Friends</button>
      <button value="cancel" formnovalidate>Close</button></div>` : `
    <p class="muted">Sends this profile with its settings, where each value came from (calibrated, proven…) and its walls.
      It arrives as <b>${esc(st.my_name || "your username")}'s ${esc(p.name.split(" @")[0])}</b>; they choose whether to add it.
      Encrypted end to end.</p>
    ${!st.enabled ? `<p class="small" style="color:var(--bad)">Sharing is turned off: it'll wait and send when you turn it on (Friends page).</p>` : ""}
    <div class="picks">${linked.map((f) => `<label class="pick"><input type="checkbox" name="f" value="${f.id}"><span><b>${esc(f.name)}</b></span></label>`).join("")}</div>
    <div class="actions"><button class="primary" value="send">Send</button><button value="cancel" formnovalidate>Cancel</button></div>`}`,
  async (fd) => {
    const ids = fd.getAll("f").map(Number);
    if (!ids.length) { toast("Pick who to send it to", true); return false; }
    const r = await api("/api/share/send", { json: { profile_id: p.id, friend_ids: ids } });
    toast(r.shares.every((x) => x.status === "sent") ? "Sent" : "Saved: it'll be sent when sharing is on and online");
  });
}

/* A friend's filament: keep it in your spools (no printer needed). */
function shareToSpoolsDialog(i) {
  openDialog(`<h2>Save to my spools</h2>
    <p class="muted"><b>${esc(i.name.split(" @")[0])}</b> goes into your <b>Filaments</b> log, with a spool on <b>Spools</b> so you
      can track how much you have. No printer or profile needed; you can add a profile later.</p>
    <div class="row"><div><label>Filament on the spool (g)</label><input name="g" type="text" inputmode="decimal" value="1000"></div></div>
    <div class="actions"><button class="primary" value="save">Save</button><button value="cancel" formnovalidate>Cancel</button></div>`,
  async (fd) => {
    const g = Number(String(fd.get("g") || "1000").replace(",", "."));
    const r = await api(`/api/share/items/${i.id}/spool`, { json: { grams: g > 0 ? g : 1000 } });
    toast(`Saved: ${r.spool.label}`); renderFriends();
  });
}

/* A friend's filament as a profile on one of your printers (print settings belong to a printer). */
function shareProfileDialog(i) {
  const base = i.name.split(" @")[0];
  if (!state.printers.length) {
    const form = openDialog(`<h2>Add as a profile</h2>
      <p>A profile holds print settings, and those belong to a printer, so you need a printer first.</p>
      <p class="muted">Add yours on <b>Printers</b> (or link it from Orca), or keep this filament in your spools for now.</p>
      <div class="actions"><button type="button" class="primary" data-go="printers">Add a printer</button>
        ${i.imported_spool ? "" : `<button type="button" data-go="spools">Save to my spools instead</button>`}
        <button value="cancel" formnovalidate>Cancel</button></div>`, () => {});
    $$("[data-go]", form).forEach((b) => (b.onclick = () => {
      $("#dlg").close();
      if (b.dataset.go === "printers") show("printers"); else shareToSpoolsDialog(i);
    }));
    return;
  }
  openDialog(`<h2>Add as a profile</h2>
    <p class="muted"><b>${esc(base)}</b> becomes its own profile, and never changes yours.
      ${i.printer ? `${esc(i.friend)} made it on a <b>${esc(i.printer.split(" (")[0])}</b>.` : ""}</p>
    <div><label>Which printer will you use it on?</label><select name="printer" required>
      <option value="">Choose your printer…</option>
      ${state.printers.map((pr) => `<option value="${pr.id}">${esc(pr.name)}</option>`).join("")}</select></div>
    <div class="actions"><button class="primary" value="save">Add profile</button><button value="cancel" formnovalidate>Cancel</button></div>`,
  async (fd) => {
    const r = await api(`/api/share/items/${i.id}/accept`, { json: { printer_id: Number(fd.get("printer")) } });
    toast(`Added ${r.name.split(" @")[0]}`); renderFriends();
  });
}

async function renderFriends() {
  const [st, friends, items] = await Promise.all([api("/api/share/settings"), api("/api/share/friends"), api("/api/share/items")]);
  await loadPrinters();
  const inbox = items.filter((i) => i.direction === "in"), sent = items.filter((i) => i.direction === "out");
  $("#friends-body").innerHTML = `
    <div class="cards wide">
      <div class="card">
        <div class="title">Sharing</div>
        <label class="opt"><input type="checkbox" class="switch" id="sh-on" ${st.enabled ? "checked" : ""}>
        <span><b>File sharing on</b></span></label>
        <p class="small muted">While on and the app is open, it checks for profiles from friends every 30 seconds and sends yours.
          Off: nothing is sent or received; things you share wait until you turn it back on.</p>
        <p style="margin:8px 0 2px">Sharing as <b>${esc(st.my_name || "(no username yet)")}</b>
          <button type="button" class="link small" id="sh-username">change username</button></p>
        <p class="small muted" style="margin-top:0">Friends see what you share as "${esc(st.my_name || "Vlottiz")}'s Giantarm PLA Silk Silver".
          It's added as its own profile and never changes theirs.</p>
        <div class="actions"><button type="button" id="sh-sync">Check now</button></div>
        <details><summary class="small">How it works / relay</summary>
          <p class="small muted">Your app and your friend's talk through a relay (${esc(st.default_relay)} by default, free, no account).
            Everything is encrypted with a key that only the two of you have (it's in the friend link), so the relay only sees scrambled
            data. If your friend is offline the relay holds it for a while, and your app keeps re-sending every few hours until their app
            confirms it got it (up to a week). You can run your own ntfy relay and put its address here.</p>
          <label>Relay address</label>
          <div class="copyline"><input id="sh-relay" value="${esc(st.relay)}"><button type="button" id="sh-save">Save</button></div>
        </details>
      </div>
      <div class="card">
        <div class="title">Add a friend</div>
        <p class="small muted">Make a link and send it to <b>one</b> friend (text, Discord…). When they open it with Orbit running,
          you're linked, and stay linked.</p>
        <div class="actions"><button type="button" class="primary" id="sh-invite">Make a friend link</button></div>
        <div id="sh-link"></div>
        <label style="margin-top:12px">Got a link from a friend? Paste it here</label>
        <div class="copyline"><input id="sh-join-link" value="${esc(state.pendingFriendLink || "")}" placeholder="https://…#friend*…">
          <button type="button" class="primary" id="sh-join">Link up</button></div>
      </div>
    </div>

    <h2>Friends</h2>
    <div class="card">${friends.length ? `<table class="settings">${friends.map((f) => `<tr>
        <td><b>${esc(f.name)}</b><div class="small muted">${f.status === "linked" ? "linked" : "waiting for them to open your link"}
          ${f.last_seen ? ` · heard from ${fmtDate(f.last_seen)}` : ""}</div>
          ${f.error ? `<div class="small" style="color:var(--bad)">Last check failed: ${esc(f.error)}</div>` : ""}</td>
        <td>${f.new ? `<span class="tag live">${f.new} new</span>` : ""}</td>
        <td><button type="button" class="link small" data-unfriend="${f.id}">remove</button></td></tr>`).join("")}</table>`
      : `<p class="small muted" style="margin:0">No friends linked yet.</p>`}</div>

    <h2>Shared with you</h2>
    <div class="cards">${inbox.length ? inbox.map((i) => `<div class="card share-item">
        <div class="title"><span class="swatch" style="background:${esc(i.colour || "#ccc")}"></span>${esc((i.name || "").split(" @")[0])}</div>
        <div class="small muted">from ${esc(i.friend)} · ${fmtDate(i.created)}${i.material ? ` · ${esc(i.material)}` : ""}${i.printer ? ` · made on ${esc(i.printer.split(" (")[0])}` : ""}</div>
        <div class="small" style="margin-top:4px">${esc(SHARE_STATUS[i.status] || i.status)}${i.imported_spool && !i.imported_profile ? " · in your spools" : ""}</div>
        <div class="actions">
          ${["new", "accepted"].includes(i.status) && !i.imported_spool && !i.imported_profile ? `<button type="button" data-to-spools="${i.id}">Save to my spools</button>` : ""}
          ${["new", "accepted"].includes(i.status) && !i.imported_profile ? `<button type="button" class="primary" data-accept="${i.id}">Add as a profile</button>` : ""}
          ${i.imported_profile ? `<button type="button" data-open-prof="${i.imported_profile}">Open profile</button>` : ""}
          ${i.status === "new" ? `<button type="button" class="link" data-decline="${i.id}">Decline</button>` : ""}
        </div></div>`).join("") : `<div class="card"><p class="small muted" style="margin:0">Nothing yet.</p></div>`}</div>

    <h2>You shared</h2>
    <div class="card">${sent.length ? `<table class="settings">${sent.map((i) => `<tr>
        <td><b>${esc((i.name || "").split(" @")[0])}</b><div class="small muted">to ${esc(i.friend)} · ${fmtDate(i.created)}</div></td>
        <td class="small">${esc(SHARE_STATUS[i.status] || i.status)}</td>
        <td>${["queued", "sent"].includes(i.status) ? `<button type="button" class="link small" data-decline="${i.id}">cancel</button>` : ""}</td></tr>`).join("")}</table>`
      : `<p class="small muted" style="margin:0">Share a profile from its page: <b>Share with a friend</b>.</p>`}</div>`;

  const saveSettings = async (extra = {}) => api("/api/share/settings", { method: "PUT", json: {
    relay: $("#sh-relay").value, ...extra } });
  $("#sh-username").onclick = () => usernameDialog(false, () => renderFriends());
  $("#sh-on").onchange = guard(async () => { await saveSettings({ enabled: $("#sh-on").checked }); toast($("#sh-on").checked ? "Sharing on" : "Sharing off"); renderFriends(); });
  $("#sh-save").onclick = guard(async () => { await saveSettings(); toast("Relay address saved"); });
  $("#sh-sync").onclick = guard(async () => {
    const r = await api("/api/share/sync", { json: {} });
    toast(r.ok ? "Up to date" : r.message || r.errors.join("; "), !r.ok); renderFriends();
  });
  $("#sh-invite").onclick = guard(async () => {
    await saveSettings();
    const r = await api("/api/share/invite", { json: {} });
    $("#sh-link").innerHTML = `<div class="copyline"><code id="sh-link-text">${esc(r.link)}</code><button type="button" id="sh-copy">Copy</button>
      ${navigator.share ? `<button type="button" id="sh-send">Send…</button>` : ""}</div>
      <p class="small muted">One link per friend. It's private: whoever has it can link with you.</p>`;
    $("#sh-copy").onclick = async () => { try { await navigator.clipboard.writeText(r.link); toast("Copied"); }
      catch { getSelection().selectAllChildren($("#sh-link-text")); toast("Press Ctrl+C to copy"); } };
    if ($("#sh-send")) $("#sh-send").onclick = () => navigator.share({ title: "Orbit friend link", url: r.link }).catch(() => {});
  });
  $("#sh-join").onclick = guard(async () => {
    const link = $("#sh-join-link").value.trim();
    if (!link) return toast("Paste the link your friend sent", true);
    const r = await api("/api/share/join", { json: { link } });
    state.pendingFriendLink = null;
    toast(r.already ? `Already linked with ${r.friend.name}` : `Linked with ${r.friend.name}`);
    if (!st.enabled) toast(`Linked with ${r.friend.name}. Turn sharing on to send and receive.`);
    renderFriends();
  });
  $$("[data-unfriend]").forEach((b) => (b.onclick = guard(async () => {
    if (!confirm("Remove this friend? You'd need a new link to share again.")) return;
    await api(`/api/share/friends/${b.dataset.unfriend}`, { method: "DELETE" }); renderFriends();
  })));
  $$("[data-to-spools]").forEach((b) => (b.onclick = () => shareToSpoolsDialog(inbox.find((x) => x.id == b.dataset.toSpools))));
  $$("[data-accept]").forEach((b) => (b.onclick = () => shareProfileDialog(inbox.find((x) => x.id == b.dataset.accept))));
  $$("[data-decline]").forEach((b) => (b.onclick = guard(async () => {
    await api(`/api/share/items/${b.dataset.decline}/decline`, { json: {} }); renderFriends();
  })));
  $$("[data-open-prof]").forEach((b) => (b.onclick = () => { state.current = Number(b.dataset.openProf); show("profiles"); }));
  if (state.pendingFriendLink) $("#sh-join-link").focus();
}

/* ======================= ORCA & BACKUP ======================= */
/* Automatic backups: one a day kept 7 days, one a week kept 14 days. */
async function drawAutoBackups() {
  const box = $("#auto-backups");
  if (!box) return;
  const r = await api("/api/backups").catch(() => null);
  if (!r) { box.textContent = ""; return; }
  const label = (b) => `${new Date(b.date + "T12:00").toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })}${b.kind === "weekly" ? " · weekly" : ""}`;
  box.innerHTML = `<p style="margin:10px 0 6px"><b style="color:var(--text)">Automatic backups</b> · one every day, kept a week, plus
      one a week kept two weeks. ${r.backups.length ? "" : "The first one is made within a minute of starting."}</p>
    ${r.backups.length ? `<div class="backup-list">${r.backups.map((b) => `<div class="backup-row"><span>${label(b)}</span>
      <span>${(b.size / 1024).toFixed(0)} KB</span><button type="button" class="link" data-auto-restore="${esc(b.name)}">restore</button></div>`).join("")}</div>` : ""}
    <div class="actions" style="margin-top:8px"><button type="button" id="backup-now">Back up now</button></div>`;
  $("#backup-now").onclick = guard(async () => {
    const res = await api("/api/backups/now", { json: {} });
    toast(res.made.length ? "Backed up" : "Today's backup is already there"); drawAutoBackups();
  });
  $$("[data-auto-restore]", box).forEach((b) => (b.onclick = guard(async () => {
    if (!confirm("Replace everything in Orbit with this backup? (Your current data is kept as a safety copy first.)")) return;
    await api(`/api/backups/${encodeURIComponent(b.dataset.autoRestore)}/restore`, { json: {} });
    toast("Restored"); location.reload();
  })));
}

/* A long list, 20 at a time with Previous / Next (Settings: Orca presets, snapshots). */
const PAGED_SIZE = 20;
function pagedList(box, key, items, render, empty) {
  state.paged = state.paged || {};
  const pages = Math.max(1, Math.ceil(items.length / PAGED_SIZE));
  const page = Math.min(state.paged[key] || 1, pages);
  if (!items.length) { box.innerHTML = `<p class="muted">${esc(empty)}</p>`; return; }
  const from = (page - 1) * PAGED_SIZE;
  box.innerHTML = render(items.slice(from, from + PAGED_SIZE)) + (pages > 1 ? `<div class="pager list-pager">
      <span class="small muted">${from + 1}–${Math.min(from + PAGED_SIZE, items.length)} of ${items.length}</span>
      <div class="pager-nav"><button type="button" class="small" data-pg="${page - 1}" ${page <= 1 ? "disabled" : ""}>‹ Previous</button>
      <span class="small">Page ${page} of ${pages}</span>
      <button type="button" class="small" data-pg="${page + 1}" ${page >= pages ? "disabled" : ""}>Next ›</button></div></div>` : "");
  box.querySelectorAll("[data-pg]").forEach((b) => (b.onclick = (ev) => {
    ev.stopPropagation();
    state.paged[key] = Number(b.dataset.pg);
    pagedList(box, key, items, render, empty);
    box.previousElementSibling?.scrollIntoView({ behavior: "smooth", block: "start" });
  }));
}

async function renderBackup() {
  const m = state.meta;
  const scan = await api("/api/orca/scan");
  const group = await api("/api/settings/orca-group");
  const place = await api("/api/orca/place");
  await loadPrinters();
  $("#orca-body").innerHTML = `
    <div class="cards wide">
      <div class="card" style="grid-column:1/-1">
        <div class="title">Where your filaments go in Orca</div>
        <form id="place-form" class="place-choices">
          <label class="choice switch-row"><input type="checkbox" class="switch" name="in_bundle" ${place.in_bundle ? "checked" : ""}>
            <span><b>Put them in their own sub-menu</b>
            <span class="small muted">${place.in_bundle ? "On" : "Off"}: Orca's filament list shows
              ${place.in_bundle ? `one line, <b>Bundle presets › ${esc(place.bundle)}</b> (like OrcaGen), named exactly as in Orbit.`
                : "each filament as its own line in <b>User presets</b>, with your username in front."}
              Switching moves the ones already in Orca (old files are kept in Snapshots).</span></span></label>
          ${place.in_bundle ? `<label class="choice switch-row"><input type="checkbox" class="switch" name="by_material" ${place.by_material ? "checked" : ""}>
            <span><b>Split it by material</b>
            <span class="small muted">${place.by_material ? `On: one sub-menu per material, <b>${esc(place.bundle)} · PLA</b>, <b>${esc(place.bundle)} · PETG</b> and so on.`
              : `Off: all your filaments are in one sub-menu. On: one per material (<b>${esc(place.bundle)} · PLA</b>, <b>· PETG</b>…), side by side under Bundle presets.`}
              Switching moves the ones already in Orca.</span></span></label>` : ""}
          <label class="choice switch-row"><input type="checkbox" class="switch" name="auto_add" ${place.auto_add ? "checked" : ""}>
            <span><b>Add new profiles to Orca and keep them up to date</b>
            <span class="small muted">When you change a profile, its presets in Orca (normal and HF) are updated straight away. When you make or duplicate one it goes straight into
              ${!place.in_bundle ? "User presets" : place.by_material ? "its material's sub-menu" : esc(place.bundle)}, no need to press Add to Orca.</span></span></label>
          ${place.elsewhere ? `<p class="note small">${place.elsewhere === 1 ? "1 filament isn't" : `${place.elsewhere} filaments aren't`} where
            this says yet${place.in_bundle ? "" : ` (still in the ${esc(place.bundle)} sub-menu)`}.
            <button type="button" class="primary small" id="place-move">Move ${place.elsewhere === 1 ? "it" : "them"} now</button>
            <span class="muted">Each old file is kept in Snapshots below.</span></p>` : ""}
          ${place.orca_running ? `<p class="small muted">Orca is open: close it before switching, so your filament slots are moved too.</p>` : ""}
          <p class="small muted">Orca can't put sub-menus inside sub-menus, so splitting by material makes several Orbit sub-menus
            side by side. To sort your User presets by material: Orca → Preferences → <b>Group user filament presets → By type</b>.
            If you edit one of these in Orca and save it, Orca saves your edit as a new User preset: change filaments in Orbit instead.</p>
        </form>
      </div>
      <div class="card" style="grid-column:1/-1">
        <div class="title">Your group in Orca</div>
        <p class="small muted">Presets exported from this app are grouped under your own name, so they're easy to find in Orca's filament list.</p>
        <form id="group-form">
          <div class="row">
            <div><label>Username (group in Orca)</label><input name="name" value="${esc(group.name)}" readonly></div>
            <div style="align-self:end"><button type="button" id="change-username">Change username</button></div>
          </div>
          <label class="opt" ${place.in_bundle ? "hidden" : ""}><input type="checkbox" name="prefix_names"
            ${group.prefix_names ? "checked" : ""}>
        <span>Start preset names with it, so they sort together in Orca's filament list</span></label>
          <label class="opt"><input type="checkbox" name="as_vendor"
            ${group.as_vendor ? "checked" : ""}>
        <span>Use it as the vendor (Orca groups presets by vendor when you add or manage filaments)</span></label>
          <p class="small" style="margin-top:8px">Example: <b id="group-example"></b></p>
          <p class="small muted">The real brand stays in this app and in the preset name. Friends' filaments keep their name
          ("Vlottiz's …"), not yours.</p>
          <div class="actions"><button type="submit">Save</button>
            <a class="btn" href="/api/export-bundle">Download ${esc(group.name || "Orbit")} bundle</a></div>
          <p class="small muted" style="margin-top:8px">Orbit puts your filaments into Orca on this computer by itself. The bundle is
          for <b>another computer</b>: in Orca there, File → Import → Import Configs…, and pick the <code>.orca_filament</code> file.</p>
        </form>
      </div>
    </div>
    <h2>Filament presets in Orca (${scan.presets.length})</h2>
    <p class="small muted">User presets Orbit doesn't know yet (Orbit's own are in its sub-menu).</p>
    <div id="orca-presets"></div>`;
  $("#backup-body").innerHTML = `
    <div class="cards wide">
      <div class="card">
        <div class="title">OrcaSlicer folder</div>
        <p class="small">${m.orca_config_exists ? `Found at <code>${esc(m.orca_config_dir)}</code>`
          : `Not found${m.orca_config_dir ? ` at <code>${esc(m.orca_config_dir)}</code>` : ""}. Export files and use File → Import → Import Configs in Orca.`}</p>
        <p class="small muted">Orca updates normally keep your presets, but a preset can break if the system preset it inherits from gets renamed.
        Snapshots keep a copy of every user filament preset so you can always get them back.</p>
        <div class="actions"><button class="primary" id="snap">Snapshot Orca presets now</button></div>
      </div>
      <div class="card">
        <div class="title">This app's data</div>
        <p class="small muted">Everything (filament log, profiles, spools, history, calibration photos) in one zip.</p>
        <div id="auto-backups" class="small muted">Checking automatic backups…</div>
        <div class="actions">
          <a class="btn primary" href="/api/backup">Download backup</a>
          <a class="btn" href="/api/export-all">All profiles as Orca .json (zip)</a>
          <button id="restore">Restore backup…</button>
        </div>
        <p class="small muted" style="margin-top:10px">Import Orca filament presets (.json, several at once, or a .zip). You can
          also drag files anywhere onto the app.</p>
        <input type="file" id="imp-file" accept=".json,.zip" multiple>
      </div>
    </div>
    <h2>Snapshots (${scan.snapshots.length}${scan.snapshots.length >= 500 ? "+" : ""})</h2>
    <p class="small muted">A copy of each Orca preset file from before Orbit changed or removed it.</p>
    <div id="orca-snaps"></div>
  `;
  drawAutoBackups();
  pagedList($("#orca-presets"), "presets", scan.presets, (rows) => `<table class="settings">${rows.map((x) => `<tr>
      <td><b>${esc(x.name)}</b><div class="small muted">${esc(x.inherits ? "inherits " + x.inherits : "standalone")} · account ${esc(x.account)}</div></td>
      <td class="small muted">${esc(fmtDate(x.modified))}</td>
      <td><button data-imp="${esc(x.path)}">Import as profile</button></td></tr>`).join("")}</table>`, "None found.");
  pagedList($("#orca-snaps"), "snaps", scan.snapshots, (rows) => `<ul class="history">${rows.map((s) => `<li>${esc(fmtDate(s.created))} — ${esc(s.name)}
      <a href="/api/orca/snapshots/${s.id}">download</a></li>`).join("")}</ul>`, "No snapshots yet.");
  $("#snap").onclick = guard(async () => {
    const r = await api("/api/orca/snapshot", { method: "POST" });
    toast(r.saved ? `Saved ${r.saved} changed preset(s)` : "Nothing changed since the last snapshot");
    renderBackup();
  });
  $("#orca-presets").onclick = (ev) => { const b = ev.target.closest("[data-imp]"); if (b) importPath(b); };
  const importPath = guard(async (b) => {
    const p = await api("/api/orca/import-path", { json: { path: b.dataset.imp } });
    toast(`Imported ${p.name}: ${p.import.new_profile ? "new profile" : "updated existing profile"}`);
    state.current = p.id;
    show("profiles");
  });
  $("#imp-file").onchange = guard(async (ev) => importPresets(ev.target.files));
  const gf = $("#group-form");
  const example = () => {
    const n = gf.elements.name.value.trim();
    $("#group-example").textContent = (place.in_bundle ? `Bundle presets › ${n ? n + " " : ""}Orbit › ` : "") +
      (!place.in_bundle && gf.elements.prefix_names.checked && n ? n + " " : "") +
      "Giantarm PLA Silk Silver @Snapmaker U1" + (gf.elements.as_vendor.checked && n ? `  (vendor: ${n})` : "  (vendor: Giantarm)");
  };
  gf.oninput = example;
  $("#change-username").onclick = () => usernameDialog(false, () => renderBackup());
  example();
  const setPlace = async (body) => {
    const r = await api("/api/orca/place", { method: "PUT", json: body });
    if ("auto_add" in body) toast(r.auto_add ? `New and changed profiles now go straight into Orca` : "Orca is only changed when you press Add to Orca or Update in Orca");
    else toast(r.moved.length ? `Moved ${r.moved.length} filament${r.moved.length === 1 ? "" : "s"}${r.slots_updated ? ` and ${r.slots_updated} filament slot${r.slots_updated === 1 ? "" : "s"}` : ""}. `
      + (r.orca_running ? "Restart Orca to see them." : "They're there next time you open Orca.")
      : !r.in_bundle ? "Filaments now go into User presets"
      : r.by_material ? `Filaments now go into one sub-menu per material: ${r.bundle} · PLA, · PETG…` : `Filaments now go into Bundle presets › ${r.bundle}`);
    renderBackup();
  };
  $("#place-form").onchange = guard(async (ev) => {
    if (ev.target.name === "in_bundle") await setPlace({ in_bundle: ev.target.checked, move: true });
    if (ev.target.name === "auto_add") await setPlace({ auto_add: ev.target.checked });
    if (ev.target.name === "by_material") await setPlace({ by_material: ev.target.checked, move: true });
  });
  const mv = $("#place-move");
  if (mv) mv.onclick = guard(() => setPlace({ in_bundle: place.in_bundle, move: true }));
  gf.onsubmit = guard(async (ev) => {
    ev.preventDefault();
    await api("/api/settings/orca-group", { method: "PUT", json: {
      name: gf.elements.name.value, prefix_names: gf.elements.prefix_names.checked, as_vendor: gf.elements.as_vendor.checked } });
    toast("Saved. Export or install your presets again to update them in Orca.");
  });
  $("#restore").onclick = () => {
    const form = openDialog(`<h2>Restore backup</h2>
      <p>This replaces <b>everything</b> in the app with the backup. A safety copy of the current data is saved first.</p>
      <input type="file" name="file" accept=".zip" required>
      <div class="actions"><button class="primary" value="go">Restore</button><button value="cancel" formnovalidate>Cancel</button></div>`,
    async (fd) => {
      const r = await api("/api/backup/restore", { method: "POST", body: fd });
      toast("Restored. Safety copy: " + r.safety_copy);
      renderBackup();
    });
  };
}

/* ======================= AI ======================= */
const MODELS = [
  ["qwen2.5vl:7b", "Reads text and photos. ~6 GB. Recommended."],
  ["gemma3:4b", "Reads text and photos. ~3 GB. Lighter, a bit less accurate."],
  ["llama3.1:8b", "Text only. ~5 GB."],
  ["qwen2.5:7b", "Text only. ~5 GB."],
];
const BUSY = new Set(["checking", "downloading", "verifying", "extracting", "starting", "pulling"]);

function aiDot(st) {
  const d = $("#ai-dot");
  d.className = "dot " + (st.state === "ready" ? "ready" : st.state === "error" ? "error" : BUSY.has(st.state) ? "busy" : "");
}

async function pollAI() {
  clearTimeout(pollAI._t);
  const st = await api("/api/ai/status").catch(() => null);
  if (!st) return;
  aiDot(st);
  if (!$("#ai-body").hidden && $("#view-settings").classList.contains("active")) {
    drawAIStatus(st);
    if ((st.state === "ready") !== drawAsk.ready) drawAsk(st);  // the box unlocks as soon as the AI is up
  }
  if (BUSY.has(st.state) || st.busy) pollAI._t = setTimeout(pollAI, 1000);
}

function drawAIStatus(st) {
  const box = $("#ai-status");
  if (!box) return;
  const pct = st.progress != null ? Math.round(st.progress * 100) : null;
  box.innerHTML = `
    <div class="title">${st.state === "ready" ? `${icon("check", 20)} Ready` : st.state === "error" ? `${icon("alert", 20)} Problem` : BUSY.has(st.state) ? "Working…" : "Off"}</div>
    <p>${esc(st.message)}</p>
    ${BUSY.has(st.state) ? `<div class="progress ${pct == null ? "indeterminate" : ""}"><div style="width:${pct ?? 0}%"></div></div>
      <p class="small muted">${pct != null ? pct + "% " : ""}${esc(st.detail || "")}</p>` : ""}
    <dl class="kv small">
      <dt>Engine</dt><dd>${st.running ? `running at ${esc(st.url)}` : "not running"}</dd>
      ${st.gpu ? `<dt>Graphics</dt><dd>${esc(st.gpu)}</dd>` : ""}
      ${st.running ? `<dt>Model loaded</dt><dd>${st.loaded?.length ? `yes, using graphics memory (${esc(st.loaded.join(", "))})` : "no: graphics memory is free"}</dd>` : ""}
      <dt>Disk used</dt><dd>${st.disk_gb} GB</dd>
    </dl>
    <div class="actions">
      ${st.running || BUSY.has(st.state)
        ? `<button id="ai-stop">${BUSY.has(st.state) ? "Cancel" : "Stop"}</button>`
        : `<button class="primary" id="ai-start">${st.settings.mode === "bundled" && !st.installed ? "Download & start" : "Start"}</button>`}
      ${st.running && st.loaded?.length ? `<button id="ai-unload" title="The engine keeps running; your next question loads the model again (a few seconds)">Free graphics memory now</button>` : ""}
      ${st.disk_gb > 0 ? `<button class="danger" id="ai-remove">Remove AI files</button>` : ""}
    </div>`;
  $("#ai-start")?.addEventListener("click", guard(async () => { await api("/api/ai/start", { method: "POST" }); pollAI(); }));
  $("#ai-unload")?.addEventListener("click", guard(async () => {
    await api("/api/ai/unload", { method: "POST" }); toast("Graphics memory freed"); drawAIStatus(await api("/api/ai/status")); }));
  $("#ai-stop")?.addEventListener("click", guard(async () => {
    await api("/api/ai/settings", { method: "PUT", json: { enabled: false } }); pollAI(); }));
  $("#ai-remove")?.addEventListener("click", guard(async () => {
    if (!confirm(`Delete the AI engine and models (${st.disk_gb} GB)? You can download them again later.`)) return;
    await api("/api/ai/uninstall", { method: "POST" }); pollAI(); }));
}

async function renderAI() {
  const st = await api("/api/ai/status");
  const s = st.settings;
  const sel = (name, opts) => `<select name="${name}">${opts.map(([v, l]) =>
    `<option value="${v}" ${s[name] === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
  $("#ai-body").innerHTML = `
    <div class="card ask-card" id="ask-card"></div>
    <div class="cards wide">
      <div class="card" id="ai-status"></div>
      <div class="card">
        <div class="title">How it works</div>
        <ul class="small">
          <li>Runs a small AI model on <b>your</b> computer with Ollama. Nothing is sent to an AI company.</li>
          <li>It only runs while this app is open, and is stopped when you close the app.</li>
          <li>First start downloads the engine (~1.6 GB) and a model (3–6 GB). After that it starts in seconds.</li>
          <li>With an NVIDIA or AMD graphics card a page takes a few seconds. Without one, expect 30–90 seconds.</li>
        </ul>
      </div>
    </div>
    <div class="card" id="ai-spec"><div class="title">What your computer needs</div><p class="small muted">Checking this computer…</p></div>
    <h2>Settings</h2>
    <form id="ai-form" class="card">
      <div class="row">
        <div><label>How to run it</label>${sel("mode", [["bundled", "Built in (recommended)"], ["docker", "Docker container"],
          ["external", "My own Ollama"]])}</div>
        <div><label>Graphics card</label>${sel("gpu", [["auto", "Detect automatically"], ["nvidia", "NVIDIA"], ["amd", "AMD"], ["cpu", "None / CPU only"]])}</div>
        <div><label>Model</label><input name="model" list="ai-models" value="${esc(s.model)}"></div>
        <div><label>Context size (photos per request)</label><select name="context">${[[8192, "8k: 1 photo, least memory"],
          [16384, "16k: up to 4 photos (recommended)"], [32768, "32k: most room, needs ~2 GB more memory"]].map(([v, l]) =>
          `<option value="${v}" ${Number(s.context || 16384) === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
        <div><label>After each answer</label><select name="keep_loaded">${[["0", "Free graphics memory right away (slower follow-ups)"],
          ["2m", "Keep the model loaded for 2 minutes (recommended)"], ["10m", "Keep it loaded for 10 minutes"]].map(([v, l]) =>
          `<option value="${v}" ${String(s.keep_loaded || "2m") === v ? "selected" : ""}>${l}</option>`).join("")}</select></div>
        <div class="ext"><label>Your Ollama address</label><input name="external_url" value="${esc(s.external_url)}"></div>
      </div>
      <datalist id="ai-models">${MODELS.map(([m, d]) => `<option value="${m}">${esc(d)}</option>`).join("")}</datalist>
      <ul class="small muted">${MODELS.map(([m, d]) => `<li><code>${m}</code> — ${esc(d)}</li>`).join("")}</ul>
      <p class="small muted mode-note"></p>
      <div class="actions"><button class="primary" type="submit">Save settings</button></div>
    </form>`;
  const form = $("#ai-form");
  const notes = {
    bundled: "Downloads Ollama into this app's data folder and runs it in the background. No admin rights or Docker needed.",
    docker: "Needs Docker Desktop running. GPU works with NVIDIA cards only. The container is removed when the app closes; models are kept.",
    external: "Uses an Ollama you installed yourself. This app won't start or stop it.",
  };
  const sync = () => {
    $(".ext", form).style.display = form.elements.mode.value === "external" ? "" : "none";
    $(".mode-note", form).textContent = notes[form.elements.mode.value];
  };
  form.elements.mode.onchange = sync;
  sync();
  form.onsubmit = guard(async (ev) => {
    ev.preventDefault();
    const body = Object.fromEntries(new FormData(form).entries());
    if (body.context) body.context = Number(body.context);
    await api("/api/ai/settings", { method: "PUT", json: body });
    toast("Saved");
    pollAI();
  });
  drawAIStatus(st);
  aiDot(st);
  drawAsk(st);
  drawSpec();
  if (BUSY.has(st.state) || st.busy) pollAI();
}

/* Ask the AI: plain questions about printing, filament, Orca, or your own spools and printers. */
const ASK_EXAMPLES = ["What temperature should I print PETG at?", "How do I stop stringing?", "How much Rosewood do I have left?",
  "Do I need to dry my PLA?", "What does pressure advance do?", "Why is my first layer not sticking?"];

function askFormat(text) {
  // light formatting: **bold**, `code`, bullet and numbered lists, paragraphs
  const inline = (t) => esc(t).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>");
  const out = []; let list = null;
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    const m = line.match(/^(?:[-*•]|\d+[.)])\s+(.*)$/);
    if (m) { if (!list) { list = []; out.push(list); } list.push(inline(m[1])); continue; }
    list = null;
    if (line) out.push(`<p>${inline(line.replace(/^#+\s*/, ""))}</p>`);
  }
  return out.map((x) => Array.isArray(x) ? `<ul>${x.map((i) => `<li>${i}</li>`).join("")}</ul>` : x).join("");
}

function drawAsk(st) {
  const box = $("#ask-card");
  if (!box) return;
  const chat = state.aiChat || (state.aiChat = []);
  const ready = st.state === "ready";
  drawAsk.ready = ready;
  box.innerHTML = `
    <div class="title">Ask the AI</div>
    <p class="small muted">Questions about printing, filament, OrcaSlicer or Orbit. It also knows your printers, what's loaded and
      what's left on your spools. It runs on this computer: nothing is sent anywhere.</p>
    <div class="ask-log" id="ask-log">${chat.map((m) => `<div class="ask-msg ${m.role}">${m.role === "user" ? esc(m.content)
      : m.pending ? `<span class="ask-dots"><i></i><i></i><i></i></span> Thinking…` : m.error ? `<span class="warn-text" style="display:inline">${esc(m.content)}</span>`
      : askFormat(m.content)}</div>`).join("") || `<div class="ask-empty">${ready ? "Try one of these:" : "Start the AI helper below, then ask away. For example:"}
      <div class="ask-chips">${ASK_EXAMPLES.map((q) => `<button type="button" class="chip-btn" data-ask="${esc(q)}" ${ready ? "" : "disabled"}>${esc(q)}</button>`).join("")}</div></div>`}</div>
    <form class="ask-form" id="ask-form">
      <textarea name="q" rows="2" placeholder="${ready ? "Ask a question… (Enter to send, Shift+Enter for a new line)" : "The AI helper isn't running yet: start it below"}" ${ready ? "" : "disabled"}></textarea>
      <div class="ask-actions">
        <button class="primary" type="submit" ${ready ? "" : "disabled"}>Ask</button>
        ${chat.length ? `<button type="button" class="link small" id="ask-clear">Clear</button>` : ""}
      </div>
    </form>`;
  const log = $("#ask-log", box);
  log.scrollTop = log.scrollHeight;
  const form = $("#ask-form", box), ta = form.elements.q;
  const send = guard(async (q) => {
    q = (q || "").trim();
    if (!q || chat.some((m) => m.pending)) return;
    const history = chat.filter((m) => !m.pending && !m.error).map(({ role, content }) => ({ role, content }));
    chat.push({ role: "user", content: q }, { role: "assistant", pending: true, content: "" });
    drawAsk(st);
    try {
      const r = await api("/api/ai/ask", { json: { question: q, history } });
      Object.assign(chat[chat.length - 1], { pending: false, content: r.answer });
    } catch (e) {
      Object.assign(chat[chat.length - 1], { pending: false, error: true, content: e.message });
    }
    if ($("#ask-card")) drawAsk(st);
  });
  form.onsubmit = (ev) => { ev.preventDefault(); send(ta.value); };
  ta.onkeydown = (ev) => { if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); send(ta.value); } };
  $$("[data-ask]", box).forEach((b) => (b.onclick = () => send(b.dataset.ask)));
  $("#ask-clear", box)?.addEventListener("click", () => { state.aiChat = []; drawAsk(st); });
}

/* Minimum and recommended computer for the AI helper, against this computer. */
async function drawSpec() {
  const box = $("#ai-spec");
  if (!box) return;
  let r;
  try { r = await api("/api/ai/system"); } catch { box.innerHTML = `<div class="title">What your computer needs</div><p class="small muted">Couldn't check this computer.</p>`; return; }
  const i = r.info, g = (n, u) => (n == null ? "unknown" : `${n} ${u}`);
  const MARK = { ok: ["ok", icon("check", 12), "Great"], fine: ["fine", icon("check", 12), "Enough"], low: ["low", icon("bang", 12), "Too low"], unknown: ["unknown", "?", "Couldn't tell"] };
  const rows = [
    ["os", "System", "Windows 10/11, Linux or macOS 12+ (64-bit)", "Same", `${i.os} (${i.arch})`],
    ["ram", "Memory (RAM)", "8 GB", "16 GB or more", g(i.ram_gb, "GB")],
    ["disk", "Free disk space", "10 GB", "20 GB", g(i.disk_free_gb, "GB free")],
    ["cpu", "Processor", "4 cores, 64-bit (any PC from about 2015)", "8 cores", g(i.cpus, "cores")],
    ["vram", "Graphics card", "Not needed (slower without)", "NVIDIA or AMD with 8 GB", i.gpu === "cpu" ? "None found"
      : `${esc(i.gpu_name || i.gpu.toUpperCase())}${i.vram_gb ? `, ${i.vram_gb} GB` : ""}`],
  ];
  box.innerHTML = `<div class="title">What your computer needs
      <span class="tag ${r.overall === "low" ? "warn" : "live"}">${r.overall === "low" ? "Below the minimum" : r.overall === "ok" ? "Runs well here" : "Runs here"}</span></div>
    <table class="spec">
      <thead><tr><th></th><th>Minimum</th><th>Recommended</th><th>This computer</th></tr></thead>
      <tbody>${rows.map(([k, label, min, rec, have]) => { const [cls, sym, word] = MARK[r.rows[k]] || MARK.unknown;
        return `<tr><th>${label}</th><td>${min}</td><td>${rec}</td><td><span class="spec-mark ${cls}" title="${word}">${sym}</span> ${have}</td></tr>`; }).join("")}</tbody>
    </table>
    <p class="small muted">Expect it to be ${esc(r.speed)}. The first start downloads about 8 GB (the engine and the model).
      ${r.suggest_light_model ? `<b>With this much memory, pick <code>gemma3:4b</code> in Settings below:</b> it needs about half as much.` : ""}</p>`;
}

/* A swatch or friend link opened while the app is already open in this tab. */
window.addEventListener("hashchange", guard(async () => {
  const h = location.hash;
  if (h.startsWith("#friend=")) {
    state.pendingFriendLink = decodeURIComponent(h.slice(8));
    history.replaceState(null, "", location.pathname);
    show("friends");
  } else if (h.startsWith("#swatch=")) {
    const link = decodeURIComponent(h.slice(8));
    history.replaceState(null, "", location.pathname);
    await swatchCheck(link);
  } else if (/^#spool=[2-9A-HJ-NP-Z]{8}$/i.test(h)) {
    history.replaceState(null, "", location.pathname);
    await openSpoolByTag(h.slice(7).toUpperCase());
  }
}));

/* Your Orbit username: also your group name in Orca, and what friends see. */
async function usernameDialog(first, after) {
  const u = await api("/api/settings/username");
  const start = u.username || u.suggestion || "";
  const form = openDialog(`<h2>${first ? "Welcome to Orbit" : "Your username"}</h2>
    <p>${first ? "Pick a username. " : ""}It's the name your filaments get in OrcaSlicer, and the name friends see when you share.</p>
    <div><label>Username</label><input name="username" value="${esc(start)}" maxlength="40" required placeholder="e.g. Vlottiz" autofocus></div>
    <p class="small" style="margin-top:8px">In Orca: <b id="un-example"></b><br>Friends see: <b id="un-friend"></b></p>
    ${u.in_orca && !u.in_bundle ? `<label class="opt" id="un-move-row" hidden><input type="checkbox" name="move" checked>
        <span>Rename the ${u.in_orca} preset${u.in_orca === 1 ? "" : "s"} already in Orca to the new name (restart Orca afterwards)</span></label>` : ""}
    <p class="small muted">Letters, numbers, spaces and . + & - (up to 40). You can change it later.</p>
    <div class="actions"><button class="primary" value="save">Save</button>${first ? "" : `<button value="cancel" formnovalidate>Cancel</button>`}</div>`,
  async (fd) => {
    const r = await api("/api/settings/username", { method: "PUT",
      json: { username: fd.get("username"), move_orca: fd.get("move") === "on" } });
    toast(r.bundle_renamed ? `Saved: you're ${r.username}. In Orca it's now Bundle presets › ${r.bundle} (restart Orca to see it).`
      : r.moved?.length ? `Saved. Renamed ${r.moved.length} preset${r.moved.length === 1 ? "" : "s"} in Orca: restart Orca to see them.`
      : `Saved: you're ${r.username}`);
    after?.();
  });
  const upd = () => {
    const n = form.elements.username.value.trim() || "Username";
    $("#un-example", form).textContent = u.in_bundle ? `Bundle presets › ${n} Orbit › Giantarm PLA Silk Silver @Snapmaker U1`
      : `${n} Giantarm PLA Silk Silver @Snapmaker U1`;
    $("#un-friend", form).textContent = `${n}'s Giantarm PLA Silk Silver`;
    const row = $("#un-move-row", form);
    if (row) row.hidden = form.elements.username.value.trim() === start;
  };
  form.oninput = upd;
  upd();
  if (first) $("#dlg").addEventListener("cancel", (e) => e.preventDefault(), { once: true });  // Esc can't skip it
}

/* ---------- boot ---------- */
(async () => {
  try {
    state.meta = await api("/api/meta");
    await loadPrinters();
    const me = await api("/api/settings/username").catch(() => ({ confirmed: true }));
    let view = "filaments";
    try { view = localStorage.getItem("ff-view") || view; } catch {}
    const swatchLink = location.hash.startsWith("#swatch=") ? decodeURIComponent(location.hash.slice(8)) : "";
    const friendLink = location.hash.startsWith("#friend=") ? decodeURIComponent(location.hash.slice(8)) : "";
    const spoolTag = /^#spool=([2-9A-HJ-NP-Z]{8})$/i.exec(location.hash)?.[1];
    if (spoolTag) {
      history.replaceState(null, "", location.pathname);
      try { await openSpoolByTag(spoolTag); } catch (e) { toast(e.message, true); show(view); }
    } else if (friendLink) {
      history.replaceState(null, "", location.pathname);
      state.pendingFriendLink = friendLink;
      show("friends");
    } else if (swatchLink) {
      history.replaceState(null, "", location.pathname);  // don't import twice on reload
      show(view);
      try { await swatchCheck(swatchLink); } catch (e) { toast("Couldn't read the swatch: " + e.message, true); }
    } else {
      show(view);
    }
    pollAI();
    loadBackground();
    // a timed random background changes on its own: look every minute (only the list; the photo is cached)
    setInterval(() => { if (!document.hidden && !document.body.classList.contains("viewing")) loadBackground(); }, 60 * 1000);
    setTimeout(checkHealth, 4000);
    setInterval(checkHealth, 5 * 60 * 1000);
    const askPrinter = async () => {
      const ps = await api("/api/settings/printer-setup").catch(() => ({ done: true }));
      if (ps.done) return;
      if (!ps.example_id) {  // already using Orbit with your own printer: nothing to ask
        await api("/api/settings/printer-setup", { method: "PUT", json: { done: true } }).catch(() => {});
        return;
      }
      if (!$("#dlg").open) printerSetupDialog(true);
    };
    if (!me.confirmed && !$("#dlg").open) usernameDialog(true, () => { show(localStorage.getItem("ff-view") || "filaments"); askPrinter(); });
    else askPrinter();
  } catch (e) { toast("Couldn't reach the app server: " + e.message, true); }
})();


/* Linked profiles: filaments that print alike (say, four wood PLAs) share calibration results.
   Calibrate any one of them and the others get the same temperature, flow, pressure advance and so on. */
async function linkDialog(p) {
  const all = (await api("/api/profiles")).filter((x) => x.id !== p.id);
  const linked = new Set((p.linked || []).map((l) => l.id));
  const same = (x) => x.material === p.material && x.printer_id === p.printer_id;
  all.sort((a, b) => (linked.has(b.id) - linked.has(a.id)) || (same(b) - same(a)) || a.name.localeCompare(b.name));
  const calibrated = Object.values(p.sources || {}).filter((v) => v === "calibrated" || v === "tested").length;
  openDialog(`<h2>Link ${esc(p.name.split(" @")[0])} with similar profiles</h2>
    <p class="lead">For filaments that print alike, like four woods from the same maker. Calibrate any one of them and Orbit copies the
      result (temperature, flow, pressure advance, retraction, max flow…) to the others. Each keeps its own name, colour and spools.</p>
    ${all.length ? `<div class="picks link-picks">${all.map((x) => `<label class="pick">
        <input type="checkbox" name="m" value="${x.id}" ${linked.has(x.id) ? "checked" : ""}>
        <span><b>${esc(x.name)}</b><span class="small muted" style="display:block">${esc(x.material || "")}${same(x) ? " · same material and printer" : ""}${linked.has(x.id) ? " · linked now" : ""}</span></span></label>`).join("")}</div>`
      : `<p class="muted">No other profiles yet.</p>`}
    ${calibrated ? `<label class="opt"><input type="checkbox" name="copy">
        <span>Also copy this profile's ${calibrated} calibrated value${calibrated === 1 ? "" : "s"} to them now</span></label>` : ""}
    <p class="small muted">Linking only shares calibrations from now on (and now, if ticked). Untick everything to unlink.
      Install them into Orca again afterwards so Orca gets the new values.</p>
    <div class="actions"><button class="primary" value="save">Save</button><button value="cancel" formnovalidate>Cancel</button></div>`,
  async (fd) => {
    const members = fd.getAll("m").map(Number);
    const r = await api(`/api/profiles/${p.id}/links`, { method: "PUT", json: { members, copy_now: fd.get("copy") === "on" } });
    const copied = Object.values(r.copied || {}).reduce((a, c) => a + c.length, 0);
    toast(members.length ? `Linked with ${members.length}${copied ? `; copied ${copied} value${copied === 1 ? "" : "s"}` : ""}` : "Unlinked");
    state.current = p.id; loadProfiles();
  });
}

/* Profiles: the list scrolls on its own; keep it between the top bar and the end of the page */
function fitProfileList() {
  const a = document.querySelector("#view-profiles.active .split > aside");
  if (!a) return;
  if (getComputedStyle(a).position !== "sticky") { a.style.maxHeight = ""; return; }  // narrow screens: one column
  // Measured from the window and the open profile, never from the row they share: when the profile is short, the list
  // itself sets that row's height, and it would only grow a few pixels per scroll.
  const top = a.parentElement.getBoundingClientRect().top, room = innerHeight - 16 - (top + scrollY);
  const d = $("#profile-detail").getBoundingClientRect();
  const h = d.height <= room ? room : Math.min(innerHeight - 16 - Math.max(80, top), d.bottom - 80);
  a.style.maxHeight = Math.max(240, h) + "px";
}
let fitQueued = false;
const fitSoon = () => { if (!fitQueued) { fitQueued = true; requestAnimationFrame(() => { fitQueued = false; fitProfileList(); }); } };
addEventListener("scroll", fitSoon, { passive: true });
addEventListener("resize", fitSoon);
new MutationObserver(fitSoon).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class"] });


/* Nothing runs while Orbit is minimised or hidden in the tray: live camera streams stop and start again when you're back.
   (The timers on this page already skip their work while hidden.) */
document.addEventListener("visibilitychange", () => {
  const hidden = document.hidden;
  document.querySelectorAll(".cam img:not([data-still]), .cam iframe").forEach((el) => {
    if (hidden) {
      if (!el.getAttribute("src")) return;
      el.dataset.pausedSrc = el.getAttribute("src");
      el.removeAttribute("src");
    } else if (el.dataset.pausedSrc) {
      el.setAttribute("src", el.dataset.pausedSrc);
      delete el.dataset.pausedSrc;
    }
  });
});

/* Reduce effects: no frosted glass or animations (easier on older graphics cards and laptop batteries). */
function applyEffects() {
  let low = false;
  try { low = localStorage.getItem("orbit-low-fx") === "1"; } catch {}
  document.body.classList.toggle("low-fx", low);
  return low;
}
applyEffects();
