# -*- coding: utf-8 -*-
"""arXiv 速览：数据层。

只用 arXiv 官方 API（export.arxiv.org），无需 Key：
  search_query=cat:<分类> AND submittedDate:[<起> TO <止>]
  sortBy=submittedDate, sortOrder=descending

arXiv 官方建议请求间隔 ≥3 秒，因此逐分类顺序抓取并限速，失败按指数退避重试。
"""
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_URL = "https://export.arxiv.org/api/query"
UA = "arxiv-digest/1.0 (personal research digest)"

NS = {
    "a": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
}

# 常用计算机/AI 分类；顺序即网页中分类筛选项的顺序
CATEGORY_NAMES = {
    "cs.AI": "人工智能",
    "cs.CL": "计算语言学",
    "cs.LG": "机器学习",
    "cs.CV": "计算机视觉",
    "cs.MA": "多智能体",
    "cs.IR": "信息检索",
    "cs.CR": "密码学与安全",
    "cs.SE": "软件工程",
    "cs.DB": "数据库",
    "cs.DC": "分布式与并行计算",
    "cs.NI": "网络与互联网",
    "cs.RO": "机器人",
    "cs.HC": "人机交互",
    "cs.NE": "神经与进化计算",
    "cs.GT": "博弈论",
    "cs.SI": "社会与信息网络",
}

DEFAULT_CATS = ["cs.AI", "cs.CL", "cs.LG", "cs.CV", "cs.MA", "cs.IR", "cs.CR", "cs.SE"]


def resolve_cats(spec=None):
    """把 "cs.AI,cs.CL" 或 "ai" / "all" 解析成分类代码列表。"""
    if not spec:
        return list(DEFAULT_CATS)
    spec = spec.strip()
    if spec.lower() == "all":
        return list(CATEGORY_NAMES)
    out = []
    for raw in re.split(r"[,，\s]+", spec):
        s = raw.strip()
        if not s:
            continue
        low = s.lower()
        if low == "ai":
            s = "cs.AI"
        elif low == "nlp":
            s = "cs.CL"
        elif low == "ml":
            s = "cs.LG"
        elif low == "cv":
            s = "cs.CV"
        elif not s.startswith("cs."):
            s = "cs." + s
        if s not in out:
            out.append(s)
    return out or list(DEFAULT_CATS)


def group_label(code):
    """网页上显示的分类名，如 "cs.AI · 人工智能"。"""
    name = CATEGORY_NAMES.get(code)
    return f"{code} · {name}" if name else code


def _window(run_date, days):
    end = datetime.strptime(run_date, "%Y-%m-%d").replace(hour=23, minute=59)
    days = max(1, int(days))
    start = (end - timedelta(days=days - 1)).replace(hour=0, minute=0)
    return start.strftime("%Y%m%d%H%M"), end.strftime("%Y%m%d%H%M")


def _clean(text):
    return re.sub(r"\s+", " ", (text or "")).strip()


def _entry_to_paper(e, code):
    raw_id = (e.findtext("a:id", default="", namespaces=NS) or "").rsplit("/abs/", 1)[-1]
    raw_id = raw_id.strip()
    if not raw_id:
        return None
    arxiv_id = re.sub(r"v\d+$", "", raw_id)
    title = _clean(e.findtext("a:title", default="", namespaces=NS))
    if not title:
        return None
    abstract = _clean(e.findtext("a:summary", default="", namespaces=NS))

    names = [_clean(n.text) for n in e.findall("a:author/a:name", NS)]
    names = [n for n in names if n]
    authors = ", ".join(names[:8]) + (" 等" if len(names) > 8 else "")

    published = (e.findtext("a:published", default="", namespaces=NS) or "").strip()
    updated = (e.findtext("a:updated", default="", namespaces=NS) or "").strip()
    prim = e.find("arxiv:primary_category", NS)
    primary = prim.get("term") if prim is not None else code
    comment = _clean(e.findtext("arxiv:comment", default="", namespaces=NS))[:200]

    return {
        "cat": code,
        "journal": group_label(code),
        "arxiv_id": arxiv_id,
        "version": raw_id,
        "title": title,
        "abstract": abstract,
        "authors": authors,
        "affiliation": "",
        "primary": primary,
        "comment": comment,
        "link": f"https://arxiv.org/abs/{arxiv_id}",
        "pdf": f"https://arxiv.org/pdf/{arxiv_id}",
        "published": published,
        "updated": updated,
        "date": published[:10] if published else "",
        "issue": published[:10] if published else "",
    }


def fetch_category(code, start, end, max_results, timeout=45):
    """抓一个分类，返回 (papers, err)。"""
    query = f"cat:{code} AND submittedDate:[{start} TO {end}]"
    url = BASE_URL + "?" + urllib.parse.urlencode({
        "search_query": query,
        "start": 0,
        "max_results": max(1, int(max_results)),
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    })
    last_err = ""
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            root = ET.fromstring(data)
            out = []
            for e in root.findall("a:entry", NS):
                p = _entry_to_paper(e, code)
                if p:
                    out.append(p)
            return out, ""
        except urllib.error.HTTPError as e:
            last_err = f"HTTP {e.code}"
            time.sleep(5 * (attempt + 1))
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
            time.sleep(3 * (attempt + 1))
    return [], last_err


def collect(cats, run_date, days=4, per_cat=8, delay=3.0, timeout=45):
    """逐分类抓取并去重。返回 (papers, failed, empty)。"""
    start, end = _window(run_date, days)
    print(f"  arXiv 抓取：{len(cats)} 个分类，窗口 {start} ~ {end}，每类上限 {per_cat}")
    papers, failed, empty = [], {}, []
    for i, code in enumerate(cats):
        if i:
            time.sleep(max(0.0, delay))
        items, err = fetch_category(code, start, end, per_cat, timeout=timeout)
        if err:
            failed[code] = err
            print(f"  [{group_label(code)}] 抓取失败：{err}")
            continue
        items = items[:per_cat]
        if not items:
            empty.append(code)
        papers.extend(items)
        print(f"  [{group_label(code)}] {len(items)} 篇")
    # 跨分类去重：同一预印本可能被多个分类交叉收录，保留首次出现
    seen, uniq = set(), []
    for p in papers:
        if p["arxiv_id"] in seen:
            continue
        seen.add(p["arxiv_id"])
        uniq.append(p)
    print(f"  arXiv 共 {len(uniq)} 篇（去重后；{len(empty)} 个分类本期无新文章）")
    return uniq, failed, empty


def trim_total(papers, cats, limit):
    """按分类轮转截断，避免某一类刷屏挤掉其他类。limit<=0 表示不限制。"""
    if not limit or len(papers) <= limit:
        return papers
    buckets = {c: [] for c in cats}
    for p in papers:
        buckets.setdefault(p["cat"], []).append(p)
    picked, idx = [], 0
    while len(picked) < limit:
        added = False
        for c in cats:
            if idx < len(buckets.get(c, [])):
                picked.append(buckets[c][idx])
                added = True
                if len(picked) >= limit:
                    break
        if not added:
            break
        idx += 1
    chosen = {id(p) for p in picked}
    return [p for p in papers if id(p) in chosen]
