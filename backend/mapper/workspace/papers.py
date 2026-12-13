"""按 arXiv 主分类获取最新提交，排除仅交叉列出的文章。"""
import re
from xml.etree import ElementTree

import httpx

CATEGORIES = {"finance": "q-fin.*", "ai": "cs.AI", "ml": "cs.LG"}


async def fetch_papers(client: httpx.AsyncClient, domain: str) -> list[dict]:
    category = CATEGORIES[domain]
    response = await client.get("https://export.arxiv.org/api/query", params={
        "search_query": f"cat:{category}", "start": 0, "max_results": 60,
        "sortBy": "submittedDate", "sortOrder": "descending",
    })
    response.raise_for_status()
    papers = []
    for entry in ElementTree.fromstring(response.content).findall("{*}entry"):
        primary = entry.find("{*}primary_category")
        if primary is None:
            continue
        term = primary.get("term", "")
        if not (term == category or (domain == "finance" and term.startswith("q-fin."))):
            continue
        # 各版本指向同一篇的摘要页，那里也有 PDF 和修订历史。
        match = re.fullmatch(r"https?://arxiv\.org/abs/(\d{4}\.\d{4,5})(?:v\d+)?",
                             entry.findtext("{*}id", ""))
        title = " ".join(entry.findtext("{*}title", "").split())
        if match and title:
            papers.append({
                "title": title, "url": "https://arxiv.org/abs/" + match[1],
                "source": "arXiv · " + term, "date": entry.findtext("{*}published", "")[:10],
            })
    return papers
