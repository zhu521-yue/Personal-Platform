"""更新独立于读请求运行，外部站点失败时保留每个栏目的上次成功结果。"""
import asyncio
import logging
from datetime import date, datetime, time, timedelta
from pathlib import Path

import httpx

from backend.mapper.workspace import events, labs, law, papers
from backend.mapper.workspace import feed as mapper

logger = logging.getLogger("uvicorn.error")
REFRESH_TIME = time(7)


def now_beijing() -> datetime:
    return datetime.now(mapper.BEIJING)


def cycle_date(now: datetime) -> date:
    """每期从北京时间 07:00 开始，持续到次日 07:00 前。"""
    return now.date() if now.time() >= REFRESH_TIME else now.date() - timedelta(days=1)


def next_refresh(now: datetime) -> datetime:
    return datetime.combine(cycle_date(now) + timedelta(days=1), REFRESH_TIME, mapper.BEIJING)


class Feed:
    def __init__(self, cache: Path = mapper.CACHE):
        self.cache = cache
        self.published, self.domains = mapper.load(cycle_date(now_beijing()), cache)
        self.attempted = self.published
        self.refreshing = False

    def due(self, now: datetime) -> bool:
        # 关机错过 07:00 时只补当天一期，不追溯历史。清晨启动则等待 07:00。
        return now.time() >= REFRESH_TIME and (
            self.attempted is None or self.attempted < now.date()
        )

    def response(self):
        now = now_beijing()
        return {
            "domains": self.domains, "refreshing": self.refreshing or self.due(now),
            "today": now.date().isoformat(), "cycle_date": cycle_date(now).isoformat(),
            "next_refresh_at": next_refresh(now).isoformat(),
        }

    async def refresh(self, client: httpx.AsyncClient) -> None:
        now = now_beijing()
        if self.refreshing or not self.due(now):
            return
        day = now.date()
        # 在第一次 await 前占用本期。失败的来源等下期再取，不在白天补发。
        self.attempted = day
        self.refreshing = True
        try:
            edition = await self.collect(client, day)
            # 写入失败时继续展示原内容，读请求永远不会看到半更新的面板。
            mapper.save(day, edition, self.cache)
            self.published, self.domains = day, edition
        finally:
            self.refreshing = False

    async def collect(self, client: httpx.AsyncClient, today: date) -> dict:
        edition = {key: {} for key in mapper.DOMAINS}

        def update(domain, kind, rows):
            current = self.domains[domain][kind]
            fresh = mapper.select(rows, kind, today)
            items = mapper.select(fresh + current["items"], kind, today)
            if not fresh:
                logger.warning("No new source data for %s/%s", domain, kind)
            edition[domain][kind] = {
                "items": items, "checked": today.isoformat() if fresh else current["checked"],
            }

        async def fetch(name, fn, *args):
            try:
                async with asyncio.timeout(20):
                    return await fn(client, *args)
            except Exception as exc:
                # 每个来源互相独立，不把外站响应写入日志。
                logger.warning("Feed %s unavailable: %s", name, type(exc).__name__)
                return None

        async def arxiv():
            # arXiv API 限制为单连接，连续请求至少间隔三秒。
            for i, key in enumerate(papers.CATEGORIES):
                if i:
                    await asyncio.sleep(3.1)
                update(key, "papers", await fetch(key, papers.fetch_papers, key) or [])

        async def journal_or_lab(domain, kind, fn):
            update(domain, kind, await fetch(domain, fn) or [])

        async def headlines():
            results = await fetch("events", events.fetch_events, list(mapper.DOMAINS)) or {}
            for key in mapper.DOMAINS:
                update(key, "events", results.get(key, []))

        await asyncio.gather(
            arxiv(), headlines(), journal_or_lab("law", "papers", law.fetch_law),
            journal_or_lab("ai", "labs", labs.anthropic),
            journal_or_lab("ml", "labs", labs.deepmind),
        )
        return edition

    async def run(self):
        async with httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(10, connect=5),
                                     follow_redirects=False) as client:
            while True:
                try:
                    await self.refresh(client)
                except Exception:
                    logger.exception("Workspace update failed")
                # 临近 07:00 时直接等到整点。定期核对本机时钟以适应休眠唤醒。
                now = now_beijing()
                delay = (next_refresh(now) - now).total_seconds()
                await asyncio.sleep(0 if self.due(now) else min(delay, 60))
