"use strict";
// Tokens: access token in memory only; refresh token in sessionStorage (cleared when the tab closes).
// All dynamic text is inserted with textContent, never innerHTML.
let accessToken = null;

const $ = (id) => document.getElementById(id);
function el(tag, attrs, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "onclick" || k === "onsubmit") node[k] = v; else if (v !== false && v != null) node.setAttribute(k, v);
  }
  for (const kid of kids.flat()) node.append(kid instanceof Node ? kid : document.createTextNode(String(kid ?? "")));
  return node;
}
function notify(message, kind) { const n = $("notice"); n.textContent = message || ""; n.className = kind || ""; }

async function refresh() {
  const token = sessionStorage.getItem("sb_refresh");
  if (!token) return false;
  const r = await fetch("/auth/refresh", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: token }) });
  if (!r.ok) { sessionStorage.removeItem("sb_refresh"); return false; }
  const data = await r.json();
  accessToken = data.access_token; sessionStorage.setItem("sb_refresh", data.refresh_token);
  return true;
}
async function api(path, { method = "GET", body } = {}, retry = true) {
  const headers = { Authorization: "Bearer " + accessToken };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const r = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  if (r.status === 401 && retry && await refresh()) return api(path, { method, body }, false);
  if (r.status === 401) { showLogin(); throw new Error("Session expired; please log in again"); }
  if (r.status === 204) return null;
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const d = data.detail;
    throw new Error(typeof d === "string" ? d : Array.isArray(d) ? d.map((x) => x.msg).join("; ") : "Request failed (" + r.status + ")");
  }
  return data;
}

function table(columns, rows, actions) {
  const head = el("tr", {}, columns.map((c) => el("th", {}, c)), actions ? el("th", {}, "") : []);
  const body = rows.map((row) => el("tr", {}, columns.map((c) => el("td", {}, row[c] === null || row[c] === undefined ? "" : String(row[c]))), actions ? el("td", {}, actions(row)) : []));
  return el("div", { class: "table-wrap" }, el("table", {}, el("thead", {}, head), el("tbody", {}, body)));
}
function form(fields, onSubmit, submitLabel) {
  const inputs = {};
  const labels = fields.map((f) => {
    const input = f.options
      ? el("select", { name: f.name }, f.options.map((o) => el("option", { value: o.value }, o.label)))
      : el("input", { name: f.name, type: f.type || "text", required: f.required !== false, placeholder: f.placeholder || false, min: f.min ?? false, step: f.step ?? false });
    inputs[f.name] = input;
    return el("label", {}, f.label, input);
  });
  return el("form", { onsubmit: async (e) => {
    e.preventDefault();
    const values = {}; for (const f of fields) values[f.name] = inputs[f.name].value;
    try { await onSubmit(values); e.target.reset(); } catch (err) { notify(err.message, "error"); }
  } }, labels, el("button", { type: "submit" }, submitLabel || "Save"));
}
const num = (v) => (v === "" ? null : Number(v));
const act = (label, fn, cls) => el("button", { class: cls || false, onclick: async () => { try { await fn(); } catch (e) { notify(e.message, "error"); } } }, label);

const views = {
  async Plans(view) {
    const plans = await api("/hotspot/plans");
    view.append(form([
      { label: "Name", name: "name" }, { label: "Price (paisa)", name: "price_paisa", type: "number", min: 0 },
      { label: "Minutes", name: "duration_minutes", type: "number", min: 1 }, { label: "Down kbps", name: "download_kbps", type: "number", required: false },
      { label: "Up kbps", name: "upload_kbps", type: "number", required: false }, { label: "Data MB", name: "data_limit_mb", type: "number", required: false },
      { label: "Devices", name: "device_limit", type: "number", min: 1 },
    ], async (v) => { await api("/hotspot/plans", { method: "POST", body: { name: v.name, price_paisa: num(v.price_paisa), duration_minutes: num(v.duration_minutes), download_kbps: num(v.download_kbps), upload_kbps: num(v.upload_kbps), data_limit_mb: num(v.data_limit_mb), device_limit: num(v.device_limit) || 1 } }); notify("Plan created", "ok"); show("Plans"); }, "Create plan"));
    view.append(table(["id", "name", "price_paisa", "duration_minutes", "download_kbps", "upload_kbps", "data_limit_mb", "device_limit", "is_active"], plans));
  },
  async Vouchers(view) {
    const plans = await api("/hotspot/plans");
    const vouchers = await api("/hotspot/vouchers");
    view.append(form([
      { label: "Plan", name: "plan_id", options: plans.map((p) => ({ value: p.id, label: p.name })) },
      { label: "Quantity (max 100)", name: "quantity", type: "number", min: 1 },
    ], async (v) => { const made = await api("/hotspot/vouchers", { method: "POST", body: { plan_id: Number(v.plan_id), quantity: Number(v.quantity) } }); notify(made.length + " voucher(s) issued", "ok"); show("Vouchers"); }, "Issue vouchers"));
    view.append(table(["id", "code", "plan_id", "expires_at", "redeemed_at", "redeemed_by"], vouchers));
  },
  async Routers(view) {
    const models = await api("/router-models");
    const devices = await api("/router-devices");
    view.append(el("h2", {}, "Router models"));
    view.append(form([
      { label: "Vendor", name: "vendor" }, { label: "Model", name: "model" }, { label: "Hardware revision", name: "hardware_revision" },
      { label: "OpenWrt target", name: "openwrt_target", placeholder: "ath79/generic" }, { label: "Profile", name: "profile" },
    ], async (v) => { await api("/router-models", { method: "POST", body: v }); notify("Model added (unverified)", "ok"); show("Routers"); }, "Add model"));
    view.append(table(["id", "vendor", "model", "hardware_revision", "openwrt_target", "profile", "supported"], models, (m) => [
      m.supported ? act("Unverify", async () => { await api("/router-models/" + m.id + "/unverify", { method: "POST" }); show("Routers"); }, "danger")
        : act("Verify", async () => {
          const layout = prompt("Flash layout (e.g. 16M NOR, 2 MTD)"); if (!layout) return;
          const evidence = prompt("Evidence (ToH link and test notes, 20+ chars)"); if (!evidence) return;
          await api("/router-models/" + m.id + "/verify", { method: "POST", body: { flash_layout: layout, evidence } }); show("Routers");
        }),
    ]));
    view.append(el("h2", {}, "Deployed routers"));
    view.append(form([
      { label: "Model", name: "router_model_id", options: models.map((m) => ({ value: m.id, label: m.vendor + " " + m.model + " " + m.hardware_revision })) },
      { label: "Name", name: "name" }, { label: "MAC address", name: "hardware_id", placeholder: "aa:bb:cc:dd:ee:ff" },
    ], async (v) => {
      const d = await api("/router-devices", { method: "POST", body: { router_model_id: Number(v.router_model_id), name: v.name, hardware_id: v.hardware_id } });
      await show("Routers"); showSecret(d);
    }, "Enroll router"));
    view.append(table(["id", "name", "hardware_id", "key_version", "is_active", "firmware_version", "last_seen_at"], devices, (d) => [
      act("Rotate key", async () => { if (confirm("Rotate key? The router must be updated.")) { const r = await api("/router-devices/" + d.id + "/rotate-key", { method: "POST" }); await show("Routers"); showSecret(r); } }),
      act("Reboot", async () => { await api("/router-devices/" + d.id + "/commands", { method: "POST", body: { command_type: "reboot" } }); notify("Reboot queued", "ok"); }),
      act("Deactivate", async () => { if (confirm("Deactivate this router?")) { await api("/router-devices/" + d.id + "/deactivate", { method: "POST" }); show("Routers"); } }, "danger"),
    ]));
  },
  async Sessions(view) {
    const sessions = await api("/hotspot/sessions");
    view.append(table(["id", "client_mac", "router_id", "plan_id", "status", "started_at", "expires_at", "bytes_used", "ended_reason"], sessions, (s) =>
      s.status === "active" ? act("Revoke", async () => { await api("/hotspot/sessions/" + s.id + "/revoke", { method: "POST" }); show("Sessions"); }, "danger") : []));
  },
  async Customers(view) { view.append(table(["id", "email", "full_name", "phone", "created_at"], await api("/customers"))); },
  async Orders(view) { view.append(table(["id", "plan_id", "amount_paisa", "currency", "status", "created_at", "paid_at"], await api("/payments/orders"))); },
  async Firmware(view) {
    const models = (await api("/router-models")).filter((m) => m.supported);
    const builds = await api("/firmware/builds");
    if (models.length) {
      view.append(form([
        { label: "Verified model", name: "router_model_id", options: models.map((m) => ({ value: m.id, label: m.vendor + " " + m.model + " " + m.hardware_revision })) },
        { label: "OpenWrt release", name: "openwrt_version", placeholder: "23.05.5" },
        { label: "Extra packages (space separated)", name: "packages", required: false },
      ], async (v) => { await api("/firmware/builds", { method: "POST", body: { router_model_id: Number(v.router_model_id), openwrt_version: v.openwrt_version, packages: v.packages.split(/\s+/).filter(Boolean) } }); notify("Build queued", "ok"); show("Firmware"); }, "Queue build"));
    } else view.append(el("p", {}, "No router model is verified yet. Verify an exact hardware revision first."));
    view.append(table(["id", "router_model_id", "openwrt_version", "status", "image_filename", "image_sha256", "created_at"], builds));
  },
  async Audit(view) { view.append(table(["id", "created_at", "actor_user_id", "action", "target", "detail"], await api("/audit-logs"))); },
};

function showSecret(device) {
  const box = el("div", {}, el("strong", {}, "Router secret for " + device.name + " (shown once; copy it to the router now):"), el("code", { class: "secret" }, device.device_secret_hex));
  $("view").prepend(box);
}
async function show(name) {
  notify("");
  for (const b of document.querySelectorAll("button.tab")) b.classList.toggle("active", b.dataset.tab === name);
  const view = $("view"); view.replaceChildren();
  try { await views[name](view); } catch (e) { notify(e.message, "error"); }
}
function showLogin() { accessToken = null; sessionStorage.removeItem("sb_refresh"); $("app").hidden = true; $("login").hidden = false; $("logout").hidden = true; }
function showApp() {
  $("login").hidden = true; $("app").hidden = false; $("logout").hidden = false;
  const tabs = $("tabs"); tabs.replaceChildren();
  for (const name of Object.keys(views)) tabs.append(el("button", { class: "tab", "data-tab": name, onclick: () => show(name) }, name));
  show("Plans");
}
let pendingMfaToken = null;
async function completeLogin(data) {
  accessToken = data.access_token; sessionStorage.setItem("sb_refresh", data.refresh_token);
  try { await api("/router-models"); showApp(); } catch { alert("This account is not an administrator."); showLogin(); }
}
function showMfaStep(on) {
  pendingMfaToken = on ? pendingMfaToken : null;
  $("login-form").hidden = on; $("mfa-form").hidden = !on;
  if (!on) $("mfa-form").reset();
}
$("login-form").onsubmit = async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  const r = await fetch("/auth/token", { method: "POST", body: new URLSearchParams({ username: f.get("email"), password: f.get("password") }) });
  if (!r.ok) { alert(r.status === 429 ? "Too many attempts; try again later." : "Login failed"); return; }
  const data = await r.json();
  e.target.reset();
  if (data.mfa_required) { pendingMfaToken = data.mfa_token; showMfaStep(true); return; }
  await completeLogin(data);
};
$("mfa-form").onsubmit = async (e) => {
  e.preventDefault();
  const code = String(new FormData(e.target).get("code") || "").trim();
  // Six digits is an authenticator code; anything else is treated as a recovery code.
  const isTotp = /^\d{6}$/.test(code);
  const body = isTotp ? { mfa_token: pendingMfaToken, code } : { mfa_token: pendingMfaToken, recovery_code: code };
  const r = await fetch(isTotp ? "/auth/mfa/verify" : "/auth/mfa/recovery", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) {
    const detail = (await r.json().catch(() => ({}))).detail;
    alert(r.status === 429 ? "Account locked after repeated failures. Try again later." : (detail || "Verification failed"));
    if (r.status === 401 && /expired|Invalid or expired/i.test(detail || "")) showMfaStep(false);
    return;
  }
  showMfaStep(false);
  await completeLogin(await r.json());
};
$("mfa-cancel").onclick = () => showMfaStep(false);
$("logout").onclick = async () => { try { await api("/auth/logout", { method: "POST" }); } catch { /* ignore */ } showLogin(); };
(async () => { if (await refresh()) showApp(); })();
