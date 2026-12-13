"use strict";

const workspaceFeed = (() => {
  const content = document.getElementById("domain-content");
  const entry = document.getElementById("feed-entry");
  let timer;
  let nextRead = 0;
  let active;
  let snapshot;
  let loading = false;
  let failed = false;

  function makeLink(item) {
    if (!item?.title || !item.source || !item.date || !URL.canParse(item.url)) return null;
    const url = new URL(item.url);
    if (url.protocol !== "https:" || url.username || url.password) return null;
    const node = entry.content.firstElementChild.cloneNode(true);
    const link = node.querySelector("a");
    link.href = url.href;
    link.title = item.title + "（在新标签页打开）";
    node.querySelector(".entry-title").textContent = item.title;
    node.querySelector(".entry-meta span").textContent = item.source;
    const date = node.querySelector("time");
    date.dateTime = date.textContent = item.date;
    return node;
  }

  function panel(section) {
    const title = section.querySelector("h2");
    const key = title.id;
    const parts = content.content.cloneNode(true);
    parts.querySelector("header").prepend(title);
    if (key !== "ai" && key !== "ml") parts.querySelector('[data-kind="labs"]').remove();
    const filters = parts.querySelector(".filters");
    filters.setAttribute("aria-label", title.textContent + "内容类型");
    const reading = parts.querySelector(".reading");
    const status = parts.querySelector(".feed-status");
    const retry = parts.querySelector(".retry-feed");
    const list = parts.querySelector("ol");
    section.append(parts);
    let kind = "papers";
    let previous;

    function render() {
      const group = snapshot?.domains[key];
      const batch = group?.[kind];
      const rows = batch?.items || [];
      for (const button of filters.children) {
        button.setAttribute("aria-pressed", String(button.dataset.kind === kind));
        const count = group?.[button.dataset.kind]?.items.length;
        button.dataset.count = count || "";
      }
      // 例行检查无变化时保留滚动位置和键盘焦点。
      const signature = JSON.stringify(rows);
      if (signature !== previous) {
        list.replaceChildren(...rows.map(makeLink).filter(Boolean));
        previous = signature;
      }
      retry.hidden = !failed;
      if (failed) {
        status.textContent = rows.length ? "更新失败，已保留上次内容。" : "暂时无法获取领域动态。";
      } else if (!snapshot || (loading && !rows.length)) {
        status.textContent = "正在加载…";
      } else if (!rows.length) {
        status.textContent = kind === "events" ? "近 30 天暂无相关动态。" : "暂无可用内容。";
      } else if (batch.checked !== snapshot.cycle_date) {
        status.textContent = snapshot.refreshing ? "正在更新，当前显示上次内容。" :
          (batch.checked ? "当前显示 " + batch.checked + " 的内容。" : "当前显示本地保存的内容。");
      } else {
        status.textContent = "";
      }
    }

    filters.addEventListener("click", (event) => {
      const button = event.target.closest("button");
      if (!button || button.dataset.kind === kind) return;
      kind = button.dataset.kind;
      reading.scrollTop = 0;
      render();
    });
    retry.addEventListener("click", load);
    return { render, reset() {
      kind = "papers";
      reading.scrollTop = 0;
      render();
    } };
  }

  const panels = Array.from(document.querySelectorAll(".domain"), panel);
  function display() {
    for (const item of panels) item.render();
  }

  async function load() {
    if (!active || loading) return;
    const session = active;
    clearTimeout(timer);
    loading = true;
    failed = false;
    display();
    try {
      const data = await auth.workspaceFeed();
      if (session !== active) return;
      if (!data?.domains) throw new Error();
      snapshot = data;
    } catch (error) {
      if (session !== active) return;
      if (error.status === 401 || error.status === 403) {
        session.recheck();
        return;
      }
      failed = true;
    }
    if (session !== active) return;
    loading = false;
    display();
    // 每日边界由服务端以带时区的时间给出。这里仅查询本站已经发布的数据。
    const now = Date.now();
    const scheduled = Date.parse(snapshot?.next_refresh_at);
    nextRead = failed ? now + 60000 : snapshot.refreshing ? now + 5000 :
      (Number.isFinite(scheduled) ? scheduled + 1000 : now + 3600000);
    timer = setTimeout(load, Math.max(5000, nextRead - now));
  }

  // 休眠、后台标签页的定时器可能被延后，恢复可见时补查一次。
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && active && Date.now() >= nextRead) load();
  });

  return {
    start(recheck) {
      active = { recheck };
      load();
    },
    clear() {
      clearTimeout(timer);
      nextRead = 0;
      active = snapshot = null;
      loading = failed = false;
      for (const item of panels) item.reset();
    },
  };
})();
