"use strict";
// Access token lives in memory only; refresh token in sessionStorage (cleared when the tab closes).
// All dynamic text uses textContent, never innerHTML.
let accessToken = null;
let pendingMfaToken = null;

const $ = (id) => document.getElementById(id);
const show = (id, on) => { $(id).hidden = !on; };

function say(id, text) { $(id).textContent = text || ""; }

async function readDetail(response) {
  try { return (await response.json()).detail; } catch { return undefined; }
}

async function api(path, { method = "GET", body } = {}) {
  const headers = { Authorization: "Bearer " + accessToken };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const r = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  if (r.status === 401) { showSignedOut(); throw new Error("Please sign in again."); }
  if (!r.ok) throw new Error((await readDetail(r)) || ("Request failed (" + r.status + ")"));
  return r.status === 204 ? null : r.json();
}

async function refreshSession() {
  const stored = sessionStorage.getItem("sb_refresh");
  if (!stored) return false;
  const r = await fetch("/auth/refresh", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: stored }) });
  if (!r.ok) { sessionStorage.removeItem("sb_refresh"); return false; }
  const data = await r.json();
  accessToken = data.access_token;
  sessionStorage.setItem("sb_refresh", data.refresh_token);
  return true;
}

function showSignedOut() {
  accessToken = null;
  sessionStorage.removeItem("sb_refresh");
  show("account-section", false);
  show("logout", false);
  show("login-section", true);
}

async function startSession(tokens) {
  accessToken = tokens.access_token;
  sessionStorage.setItem("sb_refresh", tokens.refresh_token);
  await loadAccount();
}

async function loadAccount() {
  const me = await api("/auth/me");
  $("acct-email").textContent = me.email;
  let profile = null;
  try { profile = await api("/customers/me"); } catch { /* admins and non-customers have no profile */ }
  $("acct-name").textContent = profile?.full_name || "—";
  $("acct-phone").textContent = profile?.phone || "—";
  renderMfa(me.mfa_enabled);
  show("login-section", false);
  show("reset-section", false);
  show("account-section", true);
  show("logout", true);
}

function renderMfa(enabled) {
  $("acct-mfa").textContent = enabled ? "On" : "Off";
  show("mfa-off", !enabled);
  show("mfa-on", enabled);
  show("mfa-setup", false);
}

function showCodes(codes) {
  const list = $("codes-list");
  list.replaceChildren(...codes.map((c) => {
    const li = document.createElement("li");
    li.textContent = c;
    return li;
  }));
  show("codes", true);
}

// --- Sign in ---

$("login-form").onsubmit = async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  say("account-message", "");
  const r = await fetch("/auth/token", { method: "POST", body: new URLSearchParams({ username: f.get("email"), password: f.get("password") }) });
  if (!r.ok) { alert(r.status === 429 ? "Too many attempts. Try again later." : "Sign-in failed."); return; }
  const data = await r.json();
  e.target.reset();
  if (data.mfa_required) {
    pendingMfaToken = data.mfa_token;
    show("login-form", false); show("mfa-form", true);
    return;
  }
  await startSession(data);
};

$("mfa-form").onsubmit = async (e) => {
  e.preventDefault();
  const code = String(new FormData(e.target).get("code") || "").trim();
  const isTotp = /^\d{6}$/.test(code);
  const body = isTotp ? { mfa_token: pendingMfaToken, code } : { mfa_token: pendingMfaToken, recovery_code: code };
  const r = await fetch(isTotp ? "/auth/mfa/verify" : "/auth/mfa/recovery", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) {
    const detail = await readDetail(r);
    alert(r.status === 429 ? "Account locked after repeated failures. Try again later." : (detail || "Verification failed."));
    if (r.status === 401 && /expired/i.test(detail || "")) { show("mfa-form", false); show("login-form", true); }
    return;
  }
  e.target.reset();
  pendingMfaToken = null;
  show("mfa-form", false); show("login-form", true);
  await startSession(await r.json());
};
$("mfa-cancel").onclick = () => { pendingMfaToken = null; show("mfa-form", false); show("login-form", true); };

// --- Forgot password and reset link ---

$("forgot-form").onsubmit = async (e) => {
  e.preventDefault();
  const email = String(new FormData(e.target).get("email") || "").trim();
  await fetch("/auth/password/forgot", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email }) });
  // Same message whether or not the account exists.
  say("forgot-message", "If an account exists for that email, a reset link has been sent.");
  e.target.reset();
};

function resetTokenFromHash() {
  const match = /^#reset=([A-Za-z0-9_-]{20,200})$/.exec(location.hash);
  return match ? match[1] : null;
}

$("reset-form").onsubmit = async (e) => {
  e.preventDefault();
  const token = resetTokenFromHash();
  if (!token) { say("reset-message", "This reset link is missing or malformed."); return; }
  const newPassword = String(new FormData(e.target).get("new_password") || "");
  const r = await fetch("/auth/password/reset", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token, new_password: newPassword }) });
  // Remove the token from the address bar whatever the outcome.
  history.replaceState(null, "", location.pathname);
  if (!r.ok) { say("reset-message", (await readDetail(r)) || "This reset link is invalid or has expired."); return; }
  e.target.reset();
  show("reset-section", false);
  show("login-section", true);
  say("forgot-message", "Password updated. Sign in with your new password.");
};

// --- Two-step sign-in management ---

$("mfa-start").onclick = async () => {
  try {
    const setup = await api("/auth/mfa/setup", { method: "POST" });
    $("mfa-secret").textContent = setup.secret;
    show("mfa-setup", true);
    say("account-message", "Enter the code from your app to finish.");
  } catch (err) { say("account-message", err.message); }
};

$("mfa-confirm-form").onsubmit = async (e) => {
  e.preventDefault();
  const code = String(new FormData(e.target).get("code") || "").trim();
  try {
    const result = await api("/auth/mfa/confirm", { method: "POST", body: { code } });
    e.target.reset();
    renderMfa(true);
    showCodes(result.recovery_codes);
    say("account-message", "Two-step sign-in is on.");
  } catch (err) { say("account-message", err.message); }
};

$("regen-form").onsubmit = async (e) => {
  e.preventDefault();
  const code = String(new FormData(e.target).get("code") || "").trim();
  try {
    const result = await api("/auth/mfa/recovery-codes", { method: "POST", body: { code } });
    e.target.reset();
    showCodes(result.recovery_codes);
    say("account-message", "New recovery codes generated. The old ones no longer work.");
  } catch (err) { say("account-message", err.message); }
};

$("disable-form").onsubmit = async (e) => {
  e.preventDefault();
  const code = String(new FormData(e.target).get("code") || "").trim();
  try {
    await api("/auth/mfa/disable", { method: "POST", body: { code } });
    e.target.reset();
    renderMfa(false);
    say("account-message", "Two-step sign-in is off.");
  } catch (err) { say("account-message", err.message); }
};

$("codes-done").onclick = () => { $("codes-list").replaceChildren(); show("codes", false); };

$("logout").onclick = async () => {
  try { await api("/auth/logout", { method: "POST" }); } catch { /* the session may already be gone */ }
  showSignedOut();
};

// --- Start ---

(async function start() {
  if (resetTokenFromHash()) {
    show("login-section", false);
    show("reset-section", true);
    return;
  }
  if (await refreshSession()) {
    try { await loadAccount(); return; } catch { showSignedOut(); }
  }
})();
