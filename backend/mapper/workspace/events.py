"""工作台动态只采集官方发布的标题、日期和原文链接。"""
import asyncio
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import urljoin

import httpx

SOURCES = {
    "finance": ("中国人民银行", "https://www.pbc.gov.cn/goutongjiaoliu/113456/113469/index.html"),
    "law": ("最高人民法院", "https://www.court.gov.cn/zixun/gengduo/104.html"),
    "ai": ("OpenAI", "https://openai.com/zh-Hans-CN/news/rss.xml"),
    "ml": ("Google Research", "https://research.google/blog/rss/"),
}

# 两个官方栏目都在 title 属性中给出完整标题，链接文字可能被截断。
LISTINGS = {
    "finance": re.compile(
        r'<a href="(?P<path>/goutongjiaoliu/113456/113469/\d+/index\.html)"[^>]*'
        r' title="(?P<title>[^"]+)"[^>]*>[^<]*</a>\s*</font>\s*<span[^>]*>(?P<day>[\d-]+)</span>'
    ),
    "law": re.compile(
        r'<a title="(?P<title>[^"]+)"[^>]* href="(?P<path>/zixun/xiangqing/\d+\.html)"[^>]*>'
        r'[^<]*</a>\s*<i class="date">(?P<day>[\d-]+)</i>'
    ),
}
FINANCE_TOPIC = re.compile("货币|金融|信贷|利率|融资|支付|市场|外汇|存款|贷款|人民币|债券|证券")
RESEARCH = {
    "ai": ("https://openai.com/zh-Hans-CN/index/", {"研究", "Research", "Publication"}),
    "ml": ("https://research.google/blog/",
           {"Machine Intelligence", "Generative AI", "Open Source Models & Datasets"}),
}


def _entries(domain: str, content: bytes):
    _, url = SOURCES[domain]
    if domain in LISTINGS:
        for match in LISTINGS[domain].finditer(content.decode("utf-8")):
            title = unescape(match["title"])
            if domain == "finance" and not FINANCE_TOPIC.search(title):
                continue
            yield title, match["day"], urljoin(url, match["path"])
        return

    # 只收研究栏目，不将公司新闻、招聘、广告等混入研究动态。
    prefix, tags = RESEARCH[domain]
    for item in ET.fromstring(content).iter("item"):
        if not any(tag.text in tags for tag in item.findall("category")):
            continue
        link = item.findtext("link", "").strip()
        if not link.startswith(prefix) or not re.fullmatch(r"[\w-]+/?", link[len(prefix):]):
            continue
        try:
            day = parsedate_to_datetime(item.findtext("pubDate", "")).date()
        except (TypeError, ValueError, OverflowError):
            continue
        yield item.findtext("title", ""), day.isoformat(), link


async def _fetch(client: httpx.AsyncClient, domain: str, today: date) -> list[dict]:
    source, url = SOURCES[domain]
    entries = {}
    try:
        response = await client.get(url, follow_redirects=False)
        response.raise_for_status()
        for title, day, link in _entries(domain, response.content):
            try:
                published = date.fromisoformat(day)
            except ValueError:
                continue
            title = " ".join(title.split())
            if title and published <= today:
                entries[link] = {"title": title, "source": source, "date": published.isoformat(),
                                 "url": link}
    except (httpx.HTTPError, UnicodeDecodeError, ET.ParseError):
        # 单一来源中断时允许上层继续使用该领域最近一次有效数据。
        return []
    return sorted(entries.values(), key=lambda item: item["date"], reverse=True)[:3]


async def fetch_events(client: httpx.AsyncClient, domains: list[str]) -> dict[str, list[dict]]:
    today = datetime.now(timezone(timedelta(hours=8))).date()
    groups = await asyncio.gather(*(_fetch(client, domain, today) for domain in domains))
    return dict(zip(domains, groups))
