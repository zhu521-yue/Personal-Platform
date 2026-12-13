"""只缓存公开题录，登录凭据和用户资料不进入工作台缓存。"""
import json
from datetime import date, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from backend.common.config import PRIVATE_DIR

DATA = Path(__file__).with_name("data")
CACHE = PRIVATE_DIR / "workspace-feed.json"
BEIJING = timezone(timedelta(hours=8))
DOMAINS = ("finance", "law", "ai", "ml")
LIMITS = {"papers": 10, "events": 3, "labs": 5}
HOSTS = {
    "papers": {"arxiv.org", "faxuejia.ruc.edu.cn"},
    "events": {"www.pbc.gov.cn", "www.court.gov.cn", "openai.com", "research.google"},
    "labs": {"www.anthropic.com", "deepmind.google"},
}


def read(path: Path, default):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def select(rows: list, kind: str, today: date) -> list[dict]:
    """优先使用较新记录。同一天保持来源排序，同一链接只展示一次。"""
    unique = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            url, title, source = row["url"], row["title"].strip(), row["source"].strip()
            published = date.fromisoformat(row["date"])
            link = urlsplit(url)
        except (AttributeError, TypeError, KeyError, ValueError):
            continue
        if (not title or not source or published > today or link.scheme != "https"
                or link.netloc not in HOSTS[kind] or link.path in ("", "/")
                or not url.isprintable() or " " in url or "\\" in url):
            continue
        if kind == "events" and (today - published).days > 30:
            continue
        unique.setdefault(url, {"title": title, "source": source, "url": url,
                                "date": published.isoformat()})
    return sorted(unique.values(), key=lambda row: row["date"], reverse=True)[:LIMITS[kind]]


def load(day: date, cache: Path = CACHE) -> tuple[date | None, dict]:
    """恢复上次统一发布的内容。兼容旧文件中只有各栏目 checked 的格式。"""
    record = read(cache, {})
    saved = record.get("domains", record)
    try:
        published = date.fromisoformat(record.get("cycle"))
    except (TypeError, ValueError):
        published = None
    if published and published > day:
        published = None
    events = read(DATA / "events.json", {})
    domains = {}
    checks = []
    for domain in DOMAINS:
        initial = {"papers": read(DATA / f"{domain}.json", []), "events": events.get(domain, [])}
        if domain in ("ai", "ml"):
            initial["labs"] = read(DATA / f"{domain}_labs.json", [])
        domains[domain] = {}
        for kind, seed in initial.items():
            rows, checked = None, None
            try:
                batch = saved[domain][kind]
                # 已保存的栏目不再混入初始数据，重启也不能改变列表内容或顺序。
                rows = select(batch["items"], kind, published or day)
                last = date.fromisoformat(batch.get("checked"))
                if last <= day:
                    checked = last.isoformat()
                    checks.append(last)
            except (AttributeError, KeyError, ValueError, TypeError):
                pass
            domains[domain][kind] = {
                "items": select(seed, kind, day) if rows is None else rows, "checked": checked,
            }
    if "domains" not in record and checks:
        published = max(checks)
    return published, domains


def save(day: date, domains: dict, cache: Path = CACHE) -> None:
    """日期和四个领域一起覆盖，磁盘只保留最新一期。"""
    cache.parent.mkdir(parents=True, exist_ok=True)
    temp = cache.with_suffix(".tmp")
    data = {"cycle": day.isoformat(), "domains": domains}
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temp.replace(cache)
