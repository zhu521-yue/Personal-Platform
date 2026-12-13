"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("account-form");
const username = byId("username");
const password = byId("password");
const confirmation = byId("confirm");
const feedback = byId("feedback");
const submit = byId("submit");
const toggle = byId("switch");
const dialog = document.querySelector("dialog");
const feishuButton = document.querySelector('[data-provider="feishu"]');
const fields = [username, password, confirmation];
let registering = false;

function explain(title, body) {
  byId("dialog-title").textContent = title;
  byId("dialog-body").textContent = body;
  dialog.showModal();
}

function busy(active) {
  form.setAttribute("aria-busy", String(active));
  for (const button of [submit, toggle, feishuButton]) button.disabled = active;
  for (const field of fields) field.readOnly = active;
  submit.textContent = active ? "请稍候…" : registering ? "注册并登录" : "登录";
}

function mark(field, error = "") {
  field.setAttribute("aria-invalid", String(Boolean(error)));
  byId(field.id + "-error").textContent = error;
}

function validate() {
  const name = username.value.trim();
  const length = [...password.value].length;
  mark(username, !name ? "请输入账号。" : /^[A-Za-z0-9_]{4,32}$/.test(name)
    ? "" : "账号须为 4–32 位英文字母、数字或下划线。");
  mark(password, !length ? "请输入密码。" : registering && (length < 8 || length > 128)
    ? "请设置 8–128 个字符的密码。" : "");
  mark(confirmation, registering && confirmation.value !== password.value ? "两次输入的密码不一致。" : "");
  const invalid = form.querySelector('[aria-invalid="true"]');
  invalid?.focus();
  return !invalid;
}

for (const field of fields) {
  field.addEventListener("input", () => {
    mark(field);
    if (field === password) mark(confirmation);
    feedback.textContent = "";
  });
}

function setVisibility(button, visible) {
  const field = byId(button.getAttribute("aria-controls"));
  field.type = visible ? "text" : "password";
  const label = field === password ? "密码" : "确认密码";
  button.setAttribute("aria-label", (visible ? "隐藏" : "显示") + label);
  button.querySelector("use").setAttribute("href", visible ? "#visible" : "#concealed");
}
const reveals = document.querySelectorAll(".reveal");
for (const button of reveals) {
  button.addEventListener("click", () => {
    const field = byId(button.getAttribute("aria-controls"));
    setVisibility(button, field.type === "password");
  });
}
function clearSecrets() {
  for (const button of reveals) setVisibility(button, false);
  password.value = confirmation.value = "";
}
window.addEventListener("pagehide", clearSecrets);

toggle.addEventListener("click", () => {
  registering = !registering;
  byId("mode").textContent = registering ? "注册账号" : "账号登录";
  document.title = (registering ? "注册" : "登录") + " · 锋锋工作台";
  username.placeholder = registering ? "4–32 位，字母、数字、_" : "请输入账号";
  password.placeholder = registering ? "请设置 8–128 位密码" : "请输入密码";
  password.autocomplete = registering ? "new-password" : "current-password";
  byId("help").hidden = registering;
  byId("confirm-field").hidden = confirmation.disabled = !registering;
  confirmation.required = registering;
  byId("divider").textContent = registering ? "也可以直接登录" : "其他登录方式";
  byId("switch-label").textContent = registering ? "已有账号？" : "还没有账号？";
  toggle.textContent = registering ? "返回登录" : "立即注册";
  feedback.textContent = "";
  clearSecrets();
  fields.forEach((field) => mark(field));
  busy(false);
  username.focus();
});

byId("help").addEventListener("click", () => {
  explain("登录帮助", (auth.enabled ? "" : "当前为前端预览，请用虚构信息体验表单。\n\n") +
    "已有账号请沿用原登录方式。忘记密码时请联系管理员。\n\n首次通过飞书授权会创建独立账号，不会自动合并已有的普通账号。请使用有权访问此应用的飞书身份。");
});

feishuButton.addEventListener("click", () => {
  if (!auth.authorizeFeishu()) {
    explain("飞书登录", "当前为静态预览。请打开完整登录页，再前往飞书授权。");
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (submit.disabled || !validate()) return;
  if (!auth.enabled) {
    clearSecrets();
    explain("表单校验通过", "当前为前端预览，账号和密码未发送。连接认证服务后即可" +
      (registering ? "注册账号。" : "登录工作台。"));
    return;
  }
  busy(true);
  feedback.textContent = "";
  try {
    await auth.authenticate(registering, {
      username: username.value.trim().toLowerCase(), password: password.value,
    });
    clearSecrets();
    location.replace("./workspace.html");
  } catch (error) {
    busy(false);
    if (error.status === 409) {
      mark(username, error.message);
      username.focus();
    } else {
      feedback.textContent = error.message;
      if (error.status === 401) {
        clearSecrets();
        password.focus();
      }
    }
  }
});

async function start() {
  const errors = new Map([
    ["cancelled", "已取消授权，你可以选择其他登录方式。"],
    ["expired", "授权已过期，请重新登录。"],
    ["verification", "飞书登录校验未通过（20049）。请重新发起授权，或使用普通账号登录。"],
    ["forbidden", "此飞书身份没有应用使用权限，请切换身份或使用普通账号。"],
    ["disabled", "账号已停用，请联系管理员。"],
    ["unavailable", "飞书登录暂不可用，请稍后重试或使用普通账号。"],
    ["conflict", "该身份已绑定其他账号，请检查后重试。"],
    ["failed", "授权失败，请重新登录或使用其他方式。"],
  ]);
  const url = new URL(location.href);
  if (url.searchParams.has("auth_error")) {
    feedback.textContent = errors.get(url.searchParams.get("auth_error")) || errors.get("failed");
    url.searchParams.delete("auth_error");
    history.replaceState(null, "", url);
  }
  if (!auth.enabled) return busy(false);
  busy(true);
  try {
    if (await auth.currentUser()) {
      location.replace("./workspace.html");
      return;
    }
  } catch (error) {
    feedback.textContent = error.message;
  }
  busy(false);
}
window.addEventListener("pageshow", start);
