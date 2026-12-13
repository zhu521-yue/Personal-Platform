"""厂商的研究发布页。只从每条记录中取题名、日期和该项的官方详情链接。"""
import re
from datetime import datetime
from html import unescape

import httpx


def publication(title: str, url: str, source: str, published: str, fmt: str) -> dict:
    text = unescape(re.sub(r"<[^>]+>", " ", title))
    return {"title": " ".join(text.split()), "url": url, "source": source,
            "date": datetime.strptime(published.strip(), fmt).date().isoformat()}


async def anthropic(client: httpx.AsyncClient) -> list[dict]:
    response = await client.get("https://www.anthropic.com/research")
    response.raise_for_status()
    results = []
    for card in re.findall(r"<article\b[^>]*>(.*?)</article>", response.text, re.S):
        date = re.search(r"<time[^>]*>([^<]+)</time>", card)
        link = re.search(r'<a\b[^>]*href="(/research/[\w-]+)"[^>]*>(.*?)</a>', card, re.S)
        if date and link:
            try:
                results.append(publication(link[2], "https://www.anthropic.com" + link[1],
                                           "Anthropic", date[1], "%b %d, %Y"))
            except ValueError:
                continue
    return results


async def deepmind(client: httpx.AsyncClient) -> list[dict]:
    response = await client.get("https://deepmind.google/research/publications/")
    response.raise_for_status()
    results = []
    for url, card in re.findall(
        r'''href=["']?(https://deepmind\.google/research/publications/\d+/)["']?[^>]*>(.*?)</a>''',
        response.text, re.S,
    ):
        date = re.search(r"list-group__date[^>]*>([^<]+)</span>", card)
        title = re.search(r"list-group__description[^>]*>(.*?)</span>", card, re.S)
        if date and title:
            try:
                results.append(publication(title[1], url, "Google DeepMind", date[1], "%d %B %Y"))
            except ValueError:
                continue
    return results
