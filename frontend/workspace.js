"use strict";

const byId = (id) => document.getElementById(id);
const session = byId("session");
const workspace = byId("workspace");
const statusText = byId("status");
const retry = byId("retry");
const back = document.querySelector(".switch");
const dialog = document.querySelector("dialog");
const feedback = dialog.querySelector(".feedback");
const logout = byId("logout");
const accountButton = byId("account");
const accountName = byId("account-name");

document.querySelector(".sidebar").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  const account = button === accountButton;
  const name = account ? accountName.textContent : button.textContent.trim();
  byId("dialog-title").textContent = account ? "个人账号" : name;
  byId("dialog-body").textContent = account ? "当前登录账号为 " + name : name + "暂未开放。";
  logout.hidden = !account;
  byId("dismiss").hidden = account;
  feedback.textContent = "";
  dialog.showModal();
});

function reset() {
  workspaceFeed.clear();
  dialog.close();
  accountName.textContent = "";
  accountButton.removeAttribute("title");
  byId("dialog-body").textContent = "";
  workspace.hidden = true;
  session.hidden = false;
  statusText.textContent = "正在确认登录状态…";
  logout.disabled = retry.disabled = false;
  retry.hidden = back.hidden = true;
}

async function checkUser() {
  reset();
  try {
    const user = await auth.currentUser();
    if (!user) {
      location.replace(location.protocol === "file:" ? "./index.html" : "./");
      return;
    }
    const name = user.login_name?.trim() || user.nickname.trim() || "个人账号";
    accountName.textContent = name;
    accountButton.title = name;
    session.hidden = true;
    workspace.hidden = false;
    workspaceFeed.start(checkUser);
  } catch (error) {
    statusText.textContent = error.message;
    retry.textContent = error.status === 403 ? "退出登录" : "重新验证";
    retry.onclick = error.status === 403 ? signOut : checkUser;
    retry.hidden = back.hidden = false;
  }
}

async function signOut() {
  retry.disabled = logout.disabled = true;
  feedback.textContent = "";
  try {
    await auth.logout();
    reset();
    location.replace("./");
  } catch (error) {
    const message = dialog.open ? feedback : statusText;
    message.textContent = "退出失败。" + error.message;
    retry.disabled = logout.disabled = false;
  }
}

logout.addEventListener("click", signOut);
window.addEventListener("pagehide", reset);
window.addEventListener("pageshow", checkUser);
