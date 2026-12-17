# -*- coding: utf-8 -*-
"""抓取万方「正式出版」的期刊论文（含中文摘要）。

背景：部分期刊（如《计算机工程与应用》）的万方 RSS 只返回网络首发条目，
且 description 为空，拿不到摘要。万方详情页对搜索引擎 UA 会返回服务端
渲染版，中文摘要就在 HTML 里；正式期文章 ID 形如
    <刊代码><年:4><期:2><序号:3>      例：jsjgcyyy202620001
因此可按「年 + 期 + 序号」枚举某一期的全部文章。

局限：依赖对方对爬虫 UA 的预渲染行为与 ID 命名规律，若万方调整策略会失效，
调用方需保留 RSS 兜底。
"""
import html
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

SPIDER_UA = ("Mozilla/5.0 (compatible; Baiduspider/2.0; "
             "+http://www.baidu.com/search/spider.html)")
BASE = "https://d.wanfangdata.com.cn/periodical/"


def _get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": SPIDER_UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "ignore")
    except Exception:
        return None


def _clean(s):
    s = html.unescape(s or "")
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def fetch_article(code, year, issue, seq):
    """取单篇；不存在返回 None。"""
    pid = f"{code}{year}{issue:02d}{seq:03d}"
    page = _get(BASE + pid)
    if not page:
        return None
    m = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S)
    title = _clean(m.group(1)) if m else ""
    if not title:
        return None
    ma = re.search(r"摘要[:：]</span>\s*<span>(.*?)</span>", page, re.S)
    abstract = _clean(ma.group(1)) if ma else ""
    mp = re.search(r"</h2>\s*<div>(.*?)</div>\s*<div>(.*?)</div>", page, re.S)
    authors = _clean(mp.group(1)) if mp else ""
    affiliation = _clean(mp.group(2)) if mp else ""
    return {"title": title, "abstract": abstract, "authors": authors,
            "affiliation": affiliation,
            "link": BASE + pid, "pid": pid, "seq": seq}


def fetch_meta(pid, timeout=25):
    """只取作者与作者单位（用于补齐 RSS 条目缺失的元数据）。"""
    page = _get(BASE + pid, timeout=timeout)
    if not page:
        return None
    mp = re.search(r"</h2>\s*<div>(.*?)</div>\s*<div>(.*?)</div>", page, re.S)
    if not mp:
        return None
    return {"authors": _clean(mp.group(1)), "affiliation": _clean(mp.group(2))}


def find_latest_issue(code, year, start_issue=None, lookback=26):
    """向下探测，返回存在文章的最大期号。

    start_issue 默认按半月刊估算（当月*2+2），lookback 默认 26 期，
    以覆盖月刊（全年 12 期）——月刊最新期号常落在 15 以下，
    若窗口过窄会探测不到任何期号，导致整本刊被漏抓。
    """
    if start_issue is None:
        start_issue = datetime.now().month * 2 + 2
    for iss in range(start_issue, max(0, start_issue - lookback), -1):
        if fetch_article(code, year, iss, 1):
            return iss
    return None


def fetch_issue(code, year, issue, max_seq=60, workers=6):
    """并发枚举一期文章，按序号排序返回。"""
    out = []
    if not issue:
        return out
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(fetch_article, code, year, issue, s)
                   for s in range(1, max_seq + 1)]
        for f in futures:
            r = f.result()
            if r:
                out.append(r)
    out.sort(key=lambda x: x["seq"])
    return out
