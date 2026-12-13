"""中国人民大学《法学家》当期论文，按期刊公布的刊出日期和目录顺序展示。"""
import re
from datetime import date, datetime, timedelta, timezone
from html import unescape

import httpx

JOURNAL = "https://faxuejia.ruc.edu.cn"
ISSUE = JOURNAL + "/CN/1005-0221/current.shtml"
# 论文详情页以起始页码结尾。第 0 页是封面和目录，另一个同名链接只标注“摘要”。
ARTICLE = re.compile(
    r"""<a\b[^>]*?\bhref=["'](?:https://faxuejia\.ruc\.edu\.cn)?"""
    r"""(/CN/Y[0-9]{4}/V[0-9]+/I[0-9]+/[1-9][0-9]*)["'][^>]*>(.*?)</a>""",
    re.IGNORECASE | re.DOTALL,
)


def parse_issue(page: str) -> list[dict]:
    match = re.search(r"刊出日期\s*[：:]\s*(\d{4}-\d{2}-\d{2})", page)
    if not match:
        return []
    try:
        published = date.fromisoformat(match[1])
    except ValueError:
        return []
    if published > datetime.now(timezone(timedelta(hours=8))).date():
        return []

    papers = {}
    for path, raw in ARTICLE.findall(page):
        title = " ".join(unescape(re.sub(r"<[^>]+>", "", raw)).split())
        if not title or title in {"摘要", "PDF全文", "全文"} or path in papers:
            continue
        papers[path] = {"title": title, "url": JOURNAL + path,
                        "source": "法学家", "date": published.isoformat()}
    return list(papers.values())[:20]


async def fetch_law(client: httpx.AsyncClient) -> list[dict]:
    response = await client.get(ISSUE)
    response.raise_for_status()
    return parse_issue(response.text)
