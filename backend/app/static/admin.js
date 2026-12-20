"use strict";

const loginView = document.querySelector("#login-view");
const appView = document.querySelector("#app-view");
const loginForm = document.querySelector("#login-form");
const loginError = document.querySelector("#login-error");
const notice = document.querySelector("#notice");
const planDialog = document.querySelector("#plan-dialog");
const routerDialog = document.querySelector("#router-dialog");
const planForm = document.querySelector("#plan-form");
const routerForm = document.querySelector("#router-form");

let accessToken = null;
let refreshToken = null;
let plans = [];
let routers = [];
let vouchers = [];
let devices = [];
let firmwareImages = [];
let noticeTimer;
let refreshPromise = null;

function showNotice(message, isError = false) {
  window.clearTimeout(noticeTimer);
  notice.textContent = message;
  notice.classList.toggle("error", isError);
  notice.hidden = false;
  noticeTimer = window.setTimeout(() => { notice.hidden = true; }, 5000);
}

function formatBytes(bytes) {
  if (bytes < 1024 * 1024) return `${new Intl.NumberFormat().format(bytes)} B`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

function showLogin(message = "") {
  accessToken = null;
  refreshToken = null;
  appView.hidden = true;
  loginView.hidden = false;
  loginForm.reset();
  loginError.textContent = message;
}

function refreshAccessToken() {
  if (!refreshToken) return Promise.resolve(false);
  if (!refreshPromise) {
    refreshPromise = fetch("/auth/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
    }).then(async (response) => {
      if (!response.ok) return false;
      const tokens = await response.json();
      accessToken = tokens.access_token;
      refreshToken = tokens.refresh_token;
      return true;
    }).catch(() => false).finally(() => {
      refreshPromise = null;
    });
  }
  return refreshPromise;
}

async function request(path, options = {}, canRefresh = true) {
  const headers = new Headers(options.headers || {});
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  if (options.body && !(options.body instanceof URLSearchParams) && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(path, { ...options, headers });
  if (response.status === 401 && canRefresh && path !== "/auth/token" && path !== "/auth/refresh") {
    if (await refreshAccessToken()) return request(path, options, false);
    showLogin("Session expired. আবার sign in করুন।");
    throw new Error("Session expired");
  }
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") message = body.detail;
      else if (Array.isArray(body.detail)) message = body.detail.map((item) => item.msg).join(", ");
    } catch {
      // Keep the HTTP status when the server does not return JSON.
    }
    throw new Error(message);
  }
  if (response.status === 204) return null;
  return response.json();
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (className) node.className = className;
  return node;
}

function addCell(row, content, className) {
  const cell = document.createElement("td");
  if (content instanceof Node) cell.append(content);
  else cell.textContent = content === undefined || content === null || content === "" ? "—" : String(content);
  if (className) cell.className = className;
  row.append(cell);
  return cell;
}

function formatPrice(paisa) {
  return new Intl.NumberFormat("en-BD", { style: "currency", currency: "BDT" }).format(paisa / 100);
}

function formatDate(value) {
  if (!value) return "No expiry";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

function renderPlans() {
  const body = document.querySelector("#plans-body");
  body.replaceChildren();
  for (const plan of plans) {
    const row = document.createElement("tr");
    const nameCell = document.createElement("td");
    nameCell.append(element("strong", plan.name));
    nameCell.append(element("span", `${plan.device_limit} device${plan.device_limit === 1 ? "" : "s"}`, "subtext"));
    addCell(row, nameCell);
    addCell(row, formatPrice(plan.price_paisa));
    addCell(row, `${plan.duration_minutes} min`);
    addCell(row, `${plan.download_kbps || "∞"} / ${plan.upload_kbps || "∞"} kbps`);
    addCell(row, element("span", plan.is_active ? "Active" : "Paused", `badge ${plan.is_active ? "active" : "paused"}`));
    const action = element("button", "Edit", "row-action");
    action.type = "button";
    action.addEventListener("click", () => openPlanEditor(plan));
    addCell(row, action);
    body.append(row);
  }
  document.querySelector("#plans-empty").hidden = plans.length > 0;
  document.querySelector("#plan-count").textContent = String(plans.filter((plan) => plan.is_active).length);
  const select = document.querySelector("#voucher-plan");
  const selected = select.value;
  select.replaceChildren();
  for (const plan of plans.filter((item) => item.is_active)) {
    const option = element("option", `${plan.name} · ${formatPrice(plan.price_paisa)}`);
    option.value = String(plan.id);
    select.append(option);
  }
  if (plans.some((plan) => String(plan.id) === selected && plan.is_active)) select.value = selected;
  document.querySelector("#voucher-form button[type=submit]").disabled = select.options.length === 0;
}

function renderRouters() {
  const body = document.querySelector("#routers-body");
  body.replaceChildren();
  for (const router of routers) {
    const row = document.createElement("tr");
    const hardwareCell = document.createElement("td");
    hardwareCell.append(element("strong", `${router.vendor} ${router.model}`));
    if (router.notes) hardwareCell.append(element("span", router.notes, "subtext"));
    addCell(row, hardwareCell);
    addCell(row, router.hardware_revision);
    addCell(row, router.openwrt_target);
    addCell(row, router.profile);
    addCell(row, element("span", router.supported ? "Verified" : "Unverified", `badge ${router.supported ? "supported" : "unsupported"}`));
    const action = element("button", "Edit", "row-action");
    action.type = "button";
    action.addEventListener("click", () => openRouterEditor(router));
    addCell(row, action);
    body.append(row);
  }
  document.querySelector("#routers-empty").hidden = routers.length > 0;
  document.querySelector("#router-count").textContent = String(routers.length);
  const modelSelect = document.querySelector("#enrollment-model");
  const selectedModel = modelSelect.value;
  modelSelect.replaceChildren();
  for (const router of routers.filter((item) => item.supported)) {
    const option = element("option", `${router.vendor} ${router.model} · ${router.hardware_revision}`);
    option.value = String(router.id);
    modelSelect.append(option);
  }
  if (routers.some((router) => String(router.id) === selectedModel && router.supported)) {
    modelSelect.value = selectedModel;
  }
  document.querySelector("#enrollment-form button[type=submit]").disabled = modelSelect.options.length === 0;

  const firmwareModelSelect = document.querySelector("#firmware-model");
  const selectedFirmwareModel = firmwareModelSelect.value;
  firmwareModelSelect.replaceChildren();
  for (const router of routers) {
    const option = element("option", `${router.vendor} ${router.model} · ${router.hardware_revision} · ${router.openwrt_target}/${router.profile}`);
    option.value = String(router.id);
    firmwareModelSelect.append(option);
  }
  if (routers.some((router) => String(router.id) === selectedFirmwareModel)) {
    firmwareModelSelect.value = selectedFirmwareModel;
  }
  document.querySelector("#firmware-form button[type=submit]").disabled = routers.length === 0;
}

function renderFirmwareImages() {
  const body = document.querySelector("#firmware-body");
  body.replaceChildren();
  const modelById = new Map(routers.map((model) => [model.id, model]));
  for (const image of firmwareImages) {
    const model = modelById.get(image.router_model_id);
    const row = document.createElement("tr");
    const profile = document.createElement("td");
    profile.append(element("strong", `${image.vendor} ${image.model} · ${image.hardware_revision}`));
    profile.append(element("span", `${image.openwrt_target} / ${image.profile}`, "subtext"));
    addCell(row, profile);
    const file = document.createElement("td");
    file.append(element("strong", image.filename));
    file.append(element("span", `${image.firmware_version} · ${image.image_type} · ${formatBytes(image.size_bytes)}`, "subtext"));
    addCell(row, file);
    const hash = element("code", `${image.sha256.slice(0, 12)}…`);
    hash.title = image.sha256;
    addCell(row, hash);
    addCell(row, element("span", image.is_verified ? "Verified" : "Unverified", `badge ${image.is_verified ? "supported" : "unsupported"}`));
    const actions = document.createElement("td");
    const download = element("button", "Download", "row-action");
    download.type = "button";
    download.addEventListener("click", () => downloadFirmware(image));
    actions.append(download);
    const verify = element("button", image.is_verified ? "Remove approval" : "Verify", "row-action");
    verify.type = "button";
    verify.disabled = !image.is_verified && !model?.supported;
    if (verify.disabled) verify.title = "Verify the router hardware profile before approving this image";
    verify.addEventListener("click", () => openVerificationEditor(image));
    actions.append(verify);
    row.append(actions);
    body.append(row);
  }
  document.querySelector("#firmware-empty").hidden = firmwareImages.length > 0;
}

function renderDevices() {
  const body = document.querySelector("#devices-body");
  body.replaceChildren();
  for (const device of devices) {
    const row = document.createElement("tr");
    const hardwareCell = document.createElement("td");
    hardwareCell.append(element("strong", device.router_model));
    addCell(row, hardwareCell);
    addCell(row, device.device_uid || "—");
    addCell(row, device.firmware_version || "—");
    addCell(row, element("span", device.is_enrolled ? "Enrolled" : "Awaiting claim", `badge ${device.is_enrolled ? "active" : ""}`));
    let licenseStatus = "Not issued";
    let licenseClass = "";
    if (device.license_active) {
      licenseStatus = "Active";
      licenseClass = "active";
    } else if (device.license_revoked_at) {
      licenseStatus = "Revoked";
      licenseClass = "paused";
    } else if (device.license_expires_at && new Date(device.license_expires_at).getTime() <= Date.now()) {
      licenseStatus = "Expired";
      licenseClass = "expired";
    }
    addCell(row, element("span", licenseStatus, `badge ${licenseClass}`));
    addCell(row, device.license_expires_at ? formatDate(device.license_expires_at) : "No expiry");
    addCell(row, formatDate(device.last_seen_at));

    const actions = document.createElement("td");
    if (device.is_enrolled && device.is_active) {
      const issue = element("button", "Issue / renew", "row-action");
      issue.type = "button";
      issue.addEventListener("click", () => openLicenseEditor(device));
      actions.append(issue);
      const hasUnrevokedLicense = !device.license_revoked_at && (device.license_active || device.license_expires_at);
      if (hasUnrevokedLicense) {
        const revoke = element("button", "Revoke", "row-action revoke-action");
        revoke.type = "button";
        revoke.addEventListener("click", () => revokeDeviceLicense(device));
        actions.append(revoke);
      }
    }
    row.append(actions);
    body.append(row);
  }
  document.querySelector("#devices-empty").hidden = devices.length > 0;
}

function renderVouchers() {
  const body = document.querySelector("#vouchers-body");
  body.replaceChildren();
  const planNames = new Map(plans.map((plan) => [plan.id, plan.name]));
  for (const voucher of vouchers) {
    const row = document.createElement("tr");
    addCell(row, element("strong", voucher.code));
    addCell(row, planNames.get(voucher.plan_id) || `Plan ${voucher.plan_id}`);
    addCell(row, formatDate(voucher.created_at));
    addCell(row, formatDate(voucher.expires_at));
    const expired = voucher.expires_at && new Date(voucher.expires_at).getTime() <= Date.now();
    const state = voucher.redeemed_at ? "Redeemed" : expired ? "Expired" : "Unused";
    addCell(row, element("span", state, `badge ${voucher.redeemed_at ? "redeemed" : expired ? "expired" : "active"}`));
    body.append(row);
  }
  document.querySelector("#vouchers-empty").hidden = vouchers.length > 0;
  document.querySelector("#voucher-count").textContent = String(vouchers.length);
}

async function loadDashboard() {
  [plans, routers, vouchers, devices, firmwareImages] = await Promise.all([
    request("/hotspot/plans"),
    request("/router-models"),
    request("/hotspot/vouchers?limit=100"),
    request("/router-devices"),
    request("/firmware-images"),
  ]);
  renderPlans();
  renderRouters();
  renderVouchers();
  renderDevices();
  renderFirmwareImages();
}

async function signIn(email, password) {
  const credentials = new URLSearchParams({ username: email, password });
  const response = await fetch("/auth/token", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: credentials,
  });
  if (!response.ok) {
    let message = "Sign in failed. Check your email and password.";
    try {
      const body = await response.json();
      if (body.detail) message = body.detail;
    } catch {
      // Keep the standard sign-in error for non-JSON responses.
    }
    throw new Error(message);
  }
  const tokens = await response.json();
  accessToken = tokens.access_token;
  refreshToken = tokens.refresh_token;
  const user = await request("/auth/me");
  if (!user.is_admin) {
    showLogin("Administrator access is required.");
    throw new Error("Administrator access is required.");
  }
  document.querySelector("#account-email").textContent = user.email;
  loginView.hidden = true;
  appView.hidden = false;
  await loadDashboard();
}

function openPlanEditor(plan = null) {
  planForm.reset();
  planForm.elements.id.value = plan ? String(plan.id) : "";
  document.querySelector("#plan-dialog-title").textContent = plan ? "Edit plan" : "New plan";
  planForm.elements.name.value = plan?.name || "";
  planForm.elements.price_paisa.value = plan?.price_paisa ?? "";
  planForm.elements.duration_minutes.value = plan?.duration_minutes ?? "";
  planForm.elements.download_kbps.value = plan?.download_kbps ?? "";
  planForm.elements.upload_kbps.value = plan?.upload_kbps ?? "";
  planForm.elements.data_limit_mb.value = plan?.data_limit_mb ?? "";
  planForm.elements.device_limit.value = plan?.device_limit ?? 1;
  planForm.elements.is_active.checked = plan ? plan.is_active : true;
  planDialog.showModal();
}

function openRouterEditor(router = null) {
  routerForm.reset();
  routerForm.elements.id.value = router ? String(router.id) : "";
  document.querySelector("#router-dialog-title").textContent = router ? "Edit router" : "Add router";
  for (const field of ["vendor", "model", "hardware_revision", "openwrt_target", "profile", "notes"]) {
    routerForm.elements[field].value = router?.[field] || "";
  }
  routerForm.elements.supported.checked = router?.supported || false;
  routerDialog.showModal();
}

function openLicenseEditor(device) {
  const form = document.querySelector("#license-form");
  form.reset();
  form.elements.device_id.value = String(device.id);
  document.querySelector("#license-device-label").textContent = `${device.router_model} · ${device.device_uid}`;
  document.querySelector("#license-dialog").showModal();
}

function openVerificationEditor(image) {
  const form = document.querySelector("#verify-form");
  form.reset();
  form.elements.artifact_id.value = String(image.id);
  form.elements.action.value = image.is_verified ? "unverify" : "verify";
  document.querySelector("#verify-dialog-title").textContent = image.is_verified ? "Remove image approval" : "Verify image";
  document.querySelector("#verify-submit").textContent = image.is_verified ? "Remove approval" : "Approve image";
  document.querySelector("#verify-image-label").textContent = `${image.vendor} ${image.model} · ${image.hardware_revision} · SHA-256 ${image.sha256}`;
  document.querySelector("#verify-dialog").showModal();
}

async function downloadFirmware(image) {
  const path = `/firmware-images/${image.id}/download`;
  const fetchImage = () => fetch(path, { headers: { Authorization: `Bearer ${accessToken}` } });
  try {
    let response = await fetchImage();
    if (response.status === 401) {
      if (!(await refreshAccessToken())) {
        showLogin("Session expired. আবার sign in করুন।");
        throw new Error("Session expired");
      }
      response = await fetchImage();
    }
    if (!response.ok) throw new Error(`Download failed (${response.status})`);
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = element("a");
    link.href = url;
    link.download = image.filename;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    showNotice(error.message, true);
  }
}

function numberOrNull(value) {
  return value === "" ? null : Number(value);
}

async function revokeDeviceLicense(device) {
  if (!window.confirm(`Revoke hotspot license for ${device.router_model}?`)) return;
  try {
    await request(`/router-devices/${device.id}/license`, { method: "DELETE" });
    await loadDashboard();
    showNotice("Router license revoked.");
  } catch (error) {
    showNotice(error.message, true);
  }
}

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  loginError.textContent = "";
  const button = loginForm.querySelector("button[type=submit]");
  button.disabled = true;
  try {
    await signIn(loginForm.elements.email.value.trim(), loginForm.elements.password.value);
  } catch (error) {
    loginError.textContent = error.message;
    showLogin(error.message);
  } finally {
    button.disabled = false;
  }
});

document.querySelector("#firmware-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const submitButton = event.submitter;
  submitButton.disabled = true;
  try {
    await request("/firmware-images", { method: "POST", body: new FormData(form) });
    form.reset();
    await loadDashboard();
    showNotice("Custom image uploaded and marked unverified until tested.");
  } catch (error) {
    showNotice(error.message, true);
  } finally {
    submitButton.disabled = false;
  }
});

document.querySelector("#verify-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const submitButton = event.submitter;
  submitButton.disabled = true;
  const id = form.elements.artifact_id.value;
  const unverify = form.elements.action.value === "unverify";
  try {
    await request(`/firmware-images/${id}${unverify ? "/verification" : "/verify"}`, {
      method: unverify ? "DELETE" : "POST",
      body: JSON.stringify({ verification_notes: form.elements.verification_notes.value.trim() }),
    });
    document.querySelector("#verify-dialog").close();
    await loadDashboard();
    showNotice(unverify ? "Firmware approval removed." : "Firmware image approved for this router profile.");
  } catch (error) {
    showNotice(error.message, true);
  } finally {
    submitButton.disabled = false;
  }
});

document.querySelector("#enrollment-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const submitButton = event.submitter;
  submitButton.disabled = true;
  document.querySelector("#claim-result").hidden = true;
  try {
    const enrollment = await request("/router-devices/enrollments", {
      method: "POST",
      body: JSON.stringify({ router_model_id: Number(form.elements.router_model_id.value) }),
    });
    document.querySelector("#claim-code-value").textContent = enrollment.claim_code;
    document.querySelector("#claim-result").hidden = false;
    await loadDashboard();
    showNotice("One-time enrollment code created. Share it securely with the customer.");
  } catch (error) {
    showNotice(error.message, true);
  } finally {
    submitButton.disabled = false;
  }
});

document.querySelector("#copy-claim-code").addEventListener("click", async () => {
  const code = document.querySelector("#claim-code-value").textContent;
  try {
    await navigator.clipboard.writeText(code);
    showNotice("Claim code copied.");
  } catch {
    showNotice("Could not copy automatically. Select and copy the claim code manually.", true);
  }
});

document.querySelector("#license-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const submitButton = event.submitter;
  submitButton.disabled = true;
  const payload = {};
  if (form.elements.expires_at.value) {
    payload.expires_at = new Date(form.elements.expires_at.value).toISOString();
  }
  try {
    await request(`/router-devices/${form.elements.device_id.value}/license`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    document.querySelector("#license-dialog").close();
    await loadDashboard();
    showNotice("Router hotspot license activated.");
  } catch (error) {
    showNotice(error.message, true);
  } finally {
    submitButton.disabled = false;
  }
});

document.querySelector("#logout-button").addEventListener("click", async () => {
  try {
    await request("/auth/logout", { method: "POST" });
  } catch {
    // Clear the in-memory session even if the server is unreachable.
  }
  showLogin();
});

document.querySelectorAll("[data-tab]").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll("[data-tab]").forEach((item) => item.classList.toggle("active", item === tab));
    for (const name of ["plans", "vouchers", "routers", "firmware", "licenses"]) {
      document.querySelector(`#panel-${name}`).hidden = tab.dataset.tab !== name;
    }
  });
});

document.querySelectorAll("[data-open-dialog]").forEach((button) => {
  button.addEventListener("click", () => {
    if (button.dataset.openDialog === "plan-dialog") openPlanEditor();
    if (button.dataset.openDialog === "router-dialog") openRouterEditor();
  });
});

document.querySelectorAll("[data-close-dialog]").forEach((button) => {
  button.addEventListener("click", () => button.closest("dialog").close());
});

planForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const submitButton = event.submitter;
  submitButton.disabled = true;
  const id = planForm.elements.id.value;
  const payload = {
    name: planForm.elements.name.value.trim(),
    price_paisa: Number(planForm.elements.price_paisa.value),
    duration_minutes: Number(planForm.elements.duration_minutes.value),
    download_kbps: numberOrNull(planForm.elements.download_kbps.value),
    upload_kbps: numberOrNull(planForm.elements.upload_kbps.value),
    data_limit_mb: numberOrNull(planForm.elements.data_limit_mb.value),
    device_limit: Number(planForm.elements.device_limit.value),
    is_active: planForm.elements.is_active.checked,
  };
  try {
    await request(id ? `/hotspot/plans/${id}` : "/hotspot/plans", {
      method: id ? "PATCH" : "POST",
      body: JSON.stringify(payload),
    });
    planDialog.close();
    await loadDashboard();
    showNotice(id ? "Plan updated." : "Plan created.");
  } catch (error) {
    showNotice(error.message, true);
  } finally {
    submitButton.disabled = false;
  }
});

routerForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const submitButton = event.submitter;
  submitButton.disabled = true;
  const id = routerForm.elements.id.value;
  const payload = {
    vendor: routerForm.elements.vendor.value.trim(),
    model: routerForm.elements.model.value.trim(),
    hardware_revision: routerForm.elements.hardware_revision.value.trim(),
    openwrt_target: routerForm.elements.openwrt_target.value.trim(),
    profile: routerForm.elements.profile.value.trim(),
    notes: routerForm.elements.notes.value.trim() || null,
    supported: routerForm.elements.supported.checked,
  };
  try {
    if (id) {
      await request(`/router-models/${id}`, { method: "PATCH", body: JSON.stringify(payload) });
    } else {
      const { supported, ...createPayload } = payload;
      await request("/router-models", { method: "POST", body: JSON.stringify(createPayload) });
    }
    routerDialog.close();
    await loadDashboard();
    showNotice(id ? "Router updated." : "Router added as unsupported until verified.");
  } catch (error) {
    showNotice(error.message, true);
  } finally {
    submitButton.disabled = false;
  }
});

document.querySelector("#voucher-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const submitButton = event.submitter;
  submitButton.disabled = true;
  const payload = {
    plan_id: Number(form.elements.plan_id.value),
    quantity: Number(form.elements.quantity.value),
  };
  if (form.elements.expires_at.value) {
    payload.expires_at = new Date(form.elements.expires_at.value).toISOString();
  }
  try {
    const issued = await request("/hotspot/vouchers", { method: "POST", body: JSON.stringify(payload) });
    vouchers = [...issued, ...vouchers].slice(0, 100);
    renderVouchers();
    form.elements.quantity.value = "10";
    form.elements.expires_at.value = "";
    showNotice(`${issued.length} voucher${issued.length === 1 ? "" : "s"} issued.`);
  } catch (error) {
    showNotice(error.message, true);
  } finally {
    submitButton.disabled = false;
  }
});
