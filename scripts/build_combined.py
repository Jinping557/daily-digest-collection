#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把当天 arXiv / SCI / 中文核心 / GitHub 热门 四份速览 + AIHOT 24 小时动态 合成一个多标签单文件页面。

设计要点：
- 每个来源各自是一份完整的独立 HTML（含自己的样式与筛选脚本），直接内嵌会
  互相污染 class / id。这里用 iframe + srcdoc 完全隔离，原件交互（搜索、分区
  徽标、筛选行）全部保留，不需要改动各流水线的 render_html.py。
- 内容以 base64 存放并由前端解码写入 srcdoc，避开 data: URL 的浏览器限制，
  也避免转义把 </script> 之类打断。
- 各源产物可以落在不同目录（GitHub 速览仍在它自己的工作区），由 root 指定。
- 资讯（AIHOT 公开 JSON 接口 https://aihot.news/api/v1/items，mode=all&window=24h）
  没有独立渲染页，这里按 cursor 翻页抓全过去 24 小时的全部公开动态，归一化后
  原生渲染；抓取失败时退回本地缓存，页面上如实标注。
- 产物是单个 HTML 文件，零外部请求。
"""
import argparse
import base64
import datetime as dt
import gzip
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

def _read_user_config():
    """读取 ~/.daily-digest/config.json（由 scripts/config.py 维护），读不到返回 {}。"""
    p = os.path.abspath(os.path.expanduser(os.environ.get("DIGEST_CONFIG") or "~/.daily-digest/config.json"))
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


_CFG = _read_user_config()

# 默认输出根目录与 GitHub 速览根目录，优先级：命令行参数 > 环境变量 > 用户配置 > 内置兜底。
HOME = os.environ.get("DIGEST_HOME") or _CFG.get("out_dir") or "/home/ysgz/Documents/期刊速览"
GH_ROOT = os.environ.get("DIGEST_GH_ROOT") or _CFG.get("gh_dir") or "/home/ysgz/WorkBuddy/2026-12-05-04-36-14"

# 资讯源：AIHOT（https://aihot.news）公开 JSON 接口。程序化同步/推送按官方文档用
# JSON 接口（不要用给 Agent 的 Markdown 地址），必须带 Accept-Encoding: gzip。
NEWS_API = "https://aihot.news/api/v1/items"
NEWS_SITE = "https://aihot.news/"
NEWS_NAME = "AIHOT 动态"
NEWS_SHORT = "资讯"
NEWS_COLOR = "#c026d3"
NEWS_UA = "aihot-api/2.0.0"
NEWS_MODE = "all"       # 全部公开动态（含精选与未精选）
NEWS_WINDOW = "24h"     # 过去 24 小时
NEWS_PAGE_LIMIT = 100   # 单页条数上限
NEWS_MAX_PAGES = 50     # 翻页安全上限（每次运行实际只发几页，远低于 150 次/小时的限流）
BJ_TZ = dt.timezone(dt.timedelta(hours=8))
# AIHOT 分类键 → 页面中文标签（与 aihot.news 站点分类一致）
NEWS_CAT_LABELS = {
    "ai-models": "模型",
    "ai-products": "产品",
    "industry": "行业",
    "paper": "论文",
    "tip": "教程",
    "opinion": "观点",
}
NEWS_CAT_ORDER = ["模型", "产品", "行业", "论文", "教程", "观点"]
# 两个缓存默认值在 main() 里按实际 outdir 重建（--news-cache-raw/--news-cache-json 可显式覆盖）
NEWS_CACHE_RAW = os.path.join(HOME, ".work", "aihot_items.json")
NEWS_CACHE_JSON = os.path.join(HOME, "data", "news-aihot.json")

# 注入到每份来源页（只进合集的内嵌副本，不改原件）的窄屏样式。
# 四份来源页共用同一套版式骨架：header.top > .wrap > .brand(h1 + .sub) + .searchbox + .btn，
# 以及 .toolbar > .row > .chip，因此一套规则对四个源都生效。
MOBILE_PATCH = """<style id="wb-mobile-compact">
/* 手机端：页头压成两行（标题+摘要一行，搜索+按钮一行），筛选行改为单行横滑 */
@media (max-width:720px){
  html{-webkit-text-size-adjust:100%}
  header.top .wrap{flex-wrap:wrap !important;gap:6px !important;padding:7px 10px !important;align-items:center !important}
  header.top .brand{display:flex;align-items:flex-start;gap:8px;width:100%;min-width:0}
  header.top .brand h1{font-size:15px !important;line-height:1.4;margin:0 !important;white-space:nowrap;flex:0 0 auto}
  header.top .brand .sub{font-size:11px !important;line-height:1.35;margin:0 !important;flex:1 1 auto;min-width:0;
    display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
  header.top .spacer{display:none !important}
  header.top .searchbox{order:0 !important;flex:1 1 110px;width:auto !important;max-width:none !important;min-width:0}
  header.top .searchbox input{height:30px;padding:5px 9px 5px 29px !important;font-size:12.5px;border-radius:8px}
  header.top .searchbox svg{left:9px;width:13px;height:13px}
  header.top .btn{height:30px;padding:0 9px !important;font-size:11.5px;border-radius:8px;flex:0 0 auto}
  .toolbar{padding:6px 10px 2px !important}
  .toolbar .row{flex-wrap:nowrap !important;overflow-x:auto;overflow-y:hidden;margin-bottom:5px !important;
    padding-bottom:2px;-webkit-overflow-scrolling:touch;scrollbar-width:none}
  .toolbar .row::-webkit-scrollbar{display:none}
  .toolbar .row > *{flex:0 0 auto}
  .toolbar .chip{font-size:12px;padding:3px 9px}
  .toolbar .rowlabel{font-size:11px}
  .toolbar select{font-size:12px;padding:4px 6px}
  .toolbar .controls{gap:10px;font-size:11.5px}
  .toolbar .count{width:auto !important;font-size:11.5px}
  main.wrap{padding:0 10px 24px !important}
  .sec-head{margin:6px 0 8px !important}
  .sec-head h2{font-size:15px !important}
}
@media (max-width:420px){
  header.top .brand h1{font-size:14px !important}
  header.top .brand .sub{font-size:10.5px !important;-webkit-line-clamp:1}
  header.top #btnRandom{font-size:0 !important;width:32px;padding:0 !important}
  header.top #btnRandom::before{content:"\\1F3B2";font-size:14px}
}
</style>
"""


def compact_for_mobile(raw):
    """把窄屏样式注入内嵌副本；解析失败或已注入则原样返回。"""
    try:
        s = raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw
    if "wb-mobile-compact" in s:
        return raw
    if "</head>" in s:
        s = s.replace("</head>", MOBILE_PATCH + "</head>", 1)
    else:
        s = MOBILE_PATCH + s
    return s.encode("utf-8")

SOURCES = [
    # key / 标签名 / 窄屏短名 / HTML 文件名模板 / digest 相对路径 / 主色 / 计量单位 / 根目录（None=outdir）
    dict(key="arxiv", label="arXiv 预印本", short="arXiv", html="arXiv速览_{date}.html",
         digest="data/arxiv-{date}/digest.json", color="#7c5cff", unit="篇", root=None),
    dict(key="sci", label="SCI 期刊", short="SCI", html="SCI期刊速览_{date}.html",
         digest="data/sci-{date}/digest.json", color="#0f8f6f", unit="篇", root=None),
    dict(key="cn", label="中文核心期刊", short="中文核心", html="期刊速览_{date}.html",
         digest="data/{date}/digest.json", color="#c2410c", unit="篇", root=None),
    dict(key="github", label="GitHub 热门", short="GitHub", html="GitHub热门速览_{date}.html",
         digest="data/{date}/digest.json", color="#24292f", unit="个", root=GH_ROOT),
]


def load_stats(root, digest_rel, date):
    path = os.path.join(root, digest_rel.format(date=date))
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None
    papers = d.get("papers") or []
    return {
        "papers": len(papers),
        "fetched": d.get("fetched_total"),
        "repeats": len(d.get("repeats") or []),
        "units": len(d.get("journals") or d.get("boards") or []),
    }


def collect(outdir, date):
    items = []
    for src in SOURCES:
        root = src["root"] or outdir
        fname = src["html"].format(date=date)
        path = os.path.join(root, fname)
        st = load_stats(root, src["digest"], date)
        raw = None
        if os.path.exists(path):
            with open(path, "rb") as f:
                raw = f.read()
        items.append(
            {
                "key": src["key"],
                "label": src["label"],
                "short": src["short"],
                "unit": src["unit"],
                "file": fname,
                "path": path,
                "exists": raw is not None,
                "b64": base64.b64encode(compact_for_mobile(raw)).decode("ascii") if raw else "",
                "size_kb": round(len(raw) / 1024) if raw else 0,
                "color": src["color"],
                "stats": st,
            }
        )
    return items


def chip(it):
    st = it["stats"]
    if not it["exists"]:
        return '<span class="chip muted">未生成</span>'
    if not st:
        return '<span class="chip muted">无数据</span>'
    n = st["papers"]
    if n == 0:
        return '<span class="chip muted">本期无新内容</span>'
    return f'<span class="chip">{n} {it["unit"]}</span>'


def load_digest(outdir, date, src):
    root = src["root"] or outdir
    path = os.path.join(root, src["digest"].format(date=date))
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


SRC_ORDER = {s["key"]: i for i, s in enumerate(SOURCES)}


def _txt(v):
    return v.strip() if isinstance(v, str) else ""


def normalize_entry(p, src):
    """四源条目归一化：标题 / 期刊期次 / 分区 / 作者 / 标签 / 精读 / 中英文摘要 / 链接。

    字段取法与各源 render_html.py 的卡片模板保持一致：
    - 论文（arxiv/sci/cn）：title(原文) + title_zh、journal、issue、zone(+top)、authors、affiliation、
      one、problem/method/result/reason、abstract(原文)、abstract_zh
    - GitHub：full_name、stars/growth/forks/lang/lic/pushed_rel、tags、
      one、problem/how/use/watch/reason、desc(官方简介)
    """
    key = src["key"]
    try:
        score = float(p.get("score") or 0)
    except (TypeError, ValueError):
        score = 0.0

    meta = []  # [(文本, class)]
    title_zh = authors = abs_zh = abs_en = desc = ""
    zone = None
    top = False

    if key == "github":
        title = p.get("full_name") or "(未命名仓库)"
        meta.append((f'★ {int(p.get("stars") or 0):,}', "am"))
        if p.get("growth"):
            meta.append((f'+{int(p["growth"]):,}', "am up"))
        meta.append((f'🍴 {int(p.get("forks") or 0):,}', "am"))
        for v in (p.get("lang"), p.get("lic")):
            if v and v != "—":
                meta.append((v, "am"))
        if p.get("pushed_rel"):
            meta.append((f'更新于 {p["pushed_rel"]}', "am"))
        details = [("问题", p.get("problem")), ("做法", p.get("how")),
                   ("上手", p.get("use")), ("坑", p.get("watch")),
                   ("入选理由", p.get("reason"))]
        desc = _txt(p.get("desc"))
        link = p.get("url") or ""
    else:
        title = _txt(p.get("title")) or "(无标题)"
        title_zh = _txt(p.get("title_zh"))
        if title_zh == title:
            title_zh = ""
        if p.get("journal"):
            meta.append((p["journal"], "am"))
        if p.get("issue"):
            meta.append((p["issue"], "am"))
        zone = p.get("zone")
        top = bool(p.get("top"))
        if zone:
            meta.append((f'{zone} 区', f'am zone z{zone}'))
            if top:
                meta.append(("TOP", "am top"))
        details = [("问题", p.get("problem")), ("方法", p.get("method")),
                   ("结果", p.get("result")), ("入选理由", p.get("reason"))]
        a, f = _txt(p.get("authors")), _txt(p.get("affiliation"))
        authors = a + (f"　{f}" if f else "")
        if key == "cn":
            # 中文核心的 abstract 本身就是中文，没有 abstract_zh
            abs_zh = _txt(p.get("abstract_zh")) or _txt(p.get("abstract"))
        else:
            abs_zh = _txt(p.get("abstract_zh"))
            abs_en = _txt(p.get("abstract"))
        link = p.get("link") or ""

    tags = [t for t in (p.get("tags") or []) if t][:6]
    one = _txt(p.get("one"))
    hay = " ".join([title, title_zh, one, authors, " ".join(tags),
                    " ".join(t for t, _ in meta), abs_zh[:300], abs_en[:300]]).lower()

    return {
        "key": key, "short": src["short"], "color": src["color"],
        "order": SRC_ORDER.get(key, 99), "score": score,
        "title": title, "title_zh": title_zh, "authors": authors, "one": one,
        "meta": meta, "tags": tags,
        "details": [(lbl, _txt(txt)) for lbl, txt in details if _txt(txt)],
        "abs_zh": abs_zh, "abs_en": abs_en, "desc": desc,
        "link": link, "search": hay,
    }


def collect_entries(outdir, date):
    out = []
    for src in SOURCES:
        d = load_digest(outdir, date, src) or {}
        for p in d.get("papers") or []:
            out.append(normalize_entry(p, src))
    out.sort(key=lambda e: (-e["score"], e["order"]))
    return out


# ----------------------------------------------------------------------------
# 资讯源：AIHOT（https://aihot.news）公开 JSON 接口，抓过去 24 小时全部公开动态。
# 文档：https://aihot.news/aihot-skill/README.md（也可直接看 https://aihot.news/api/v1/agent）。
# - 程序化同步用 GET /api/v1/items?mode=all&window=24h&limit=100&by=timeline，
#   按 page.nextCursor 翻页直到 hasMore=false；
# - 请求必须带 Accept-Encoding: gzip（否则 406 compression_required），UA 用 aihot-api/2.0.0；
# - 限流：同一 IP 每小时 150 次（本脚本每次运行只发几页请求）；
# - 数据适用 AIHOT 公开使用规则：个人/公益/组织内部非商业免费，保留 attribution 与来源标注。
# ----------------------------------------------------------------------------
def _host(url):
    try:
        return (urllib.parse.urlsplit(url).hostname or url).replace("www.", "")
    except Exception:
        return url


def _iso_dt(s):
    """ISO8601（Z 结尾）→ 北京时间 datetime；失败返回 None。"""
    if not s:
        return None
    try:
        d = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(BJ_TZ)
    except Exception:
        return None


def _api_get(url, timeout=30):
    """请求 AIHOT JSON 接口：gzip 解压、429 按 Retry-After 重试、其它错误重试 1 次。"""
    last = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": NEWS_UA,
                "Accept": "application/json",
                "Accept-Encoding": "gzip",
            })
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429 and attempt < 3:
                wait = 2.0
                try:
                    wait = max(1.0, min(30.0, float(e.headers.get("Retry-After") or 2)))
                except Exception:
                    pass
                time.sleep(wait)
                continue
            if e.code >= 500 and attempt == 0:
                time.sleep(1.0)
                continue
            raise
        except Exception as e:
            last = e
            if attempt == 0:
                time.sleep(1.0)
                continue
            raise
    raise last


def _norm_aihot_item(x):
    """把 AIHOT 的 Item 归一化成页面内部卡片结构。"""
    links = x.get("links") or {}
    src = x.get("source") or {}
    attr = x.get("attribution") or {}
    cat = (x.get("category") or "").strip()
    disc = _iso_dt(x.get("discoveredAt") or x.get("publishedAt"))
    pub = _iso_dt(x.get("publishedAt"))
    title = (x.get("title") or x.get("originalTitle") or "").strip()
    summary = (x.get("summary") or "").strip()
    link = (links.get("aihot") or links.get("original") or "").strip()
    orig = (links.get("original") or "").strip()
    return {
        "id": x.get("id") or "",
        "section": NEWS_CAT_LABELS.get(cat, cat or "其他"),
        "cat": cat,
        "title": title,
        "link": link,
        "orig": orig if orig != link else "",
        "paras": [summary] if summary else [],
        "source": (src.get("name") or "").strip(),
        "time": disc.strftime("%m-%d %H:%M") if disc else "",
        "ts": int(disc.timestamp() * 1000) if disc else 0,
        "pub_time": pub.strftime("%m-%d %H:%M") if pub else "",
        "selected": bool(x.get("selected")),
        "score": x.get("score"),
        "reason": (x.get("reason") or "").strip(),
        "attr_name": attr.get("name") or "AIHOT",
        "attr_url": attr.get("url") or link,
    }


def fetch_news(date, timeout=30):
    """翻页抓过去 24 小时时间窗口内的全部公开动态。失败退回本地缓存（stale=True），都拿不到返回 None。"""
    raw_pages, stale, err, cached_at = [], False, "", ""
    try:
        cursor, pages = "", 0
        while pages < NEWS_MAX_PAGES:
            q = [("mode", NEWS_MODE), ("window", NEWS_WINDOW),
                 ("limit", str(NEWS_PAGE_LIMIT)), ("by", "timeline")]
            if cursor:
                q.append(("cursor", cursor))
            d = _api_get(NEWS_API + "?" + urllib.parse.urlencode(q), timeout=timeout)
            its = d.get("items") or []
            pg = d.get("page") or {}
            raw_pages.append(its)
            pages += 1
            cursor = pg.get("nextCursor") or ""
            if not pg.get("hasMore") or not cursor or not its:
                break
            time.sleep(0.15)  # 温和翻页，远低于每分钟 60 次的限流
    except Exception as e:  # 网络/超时/证书/限流等一律退缓存
        err = f"{type(e).__name__}: {e}"
        if os.path.exists(NEWS_CACHE_RAW):
            try:
                with open(NEWS_CACHE_RAW, encoding="utf-8") as f:
                    cd = json.load(f)
                raw_pages = cd.get("pages") or []
                cached_at = cd.get("fetched_at") or ""
                stale = True
            except Exception:
                raw_pages = []
        if stale and raw_pages:
            pass
        elif os.path.exists(NEWS_CACHE_JSON):
            try:
                with open(NEWS_CACHE_JSON, encoding="utf-8") as f:
                    saved = json.load(f)
                saved["stale"] = True
                saved["error"] = err
                return saved
            except Exception:
                print(f"WARN 资讯抓取失败且无缓存：{err}", file=sys.stderr)
                return None
        else:
            print(f"WARN 资讯抓取失败且无缓存：{err}", file=sys.stderr)
            return None

    items, seen = [], set()
    for page_items in raw_pages:
        for x in page_items or []:
            it = _norm_aihot_item(x)
            if not it["title"] or it["id"] in seen:
                continue
            seen.add(it["id"])
            items.append(it)
    items.sort(key=lambda z: (-(z["ts"] or 0),))  # 发现时间倒序，同时间保持接口原顺序
    if not items:
        print("WARN AIHOT 返回里没有可用条目", file=sys.stderr)
        return None

    if not stale:
        try:
            os.makedirs(os.path.dirname(NEWS_CACHE_RAW), exist_ok=True)
            with open(NEWS_CACHE_RAW, "w", encoding="utf-8") as f:
                json.dump({"fetched_at": dt.datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M"),
                           "query": {"mode": NEWS_MODE, "window": NEWS_WINDOW, "limit": NEWS_PAGE_LIMIT},
                           "pages": raw_pages}, f, ensure_ascii=False)
        except Exception:
            pass

    cats = [it["section"] for it in items]
    sections = [c for c in NEWS_CAT_ORDER if c in cats]
    sections += [c for c in dict.fromkeys(cats) if c not in sections]
    counts = {}
    for it in items:
        counts[it["section"]] = counts.get(it["section"], 0) + 1
    times = [it["ts"] for it in items if it["ts"]]
    fetched_at = cached_at if stale else dt.datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M")
    data = {
        "items": items,
        "sections": sections,
        "counts": counts,
        "selected": sum(1 for it in items if it["selected"]),
        "pages": len([p for p in raw_pages if p]),
        "window": NEWS_WINDOW,
        "range": {
            "from": dt.datetime.fromtimestamp(min(times) / 1000, BJ_TZ).strftime("%m-%d %H:%M") if times else "",
            "to": dt.datetime.fromtimestamp(max(times) / 1000, BJ_TZ).strftime("%m-%d %H:%M") if times else "",
        },
        "stale": stale,
        "error": err,
        "fetched_at": fetched_at,
    }
    if not stale:
        try:
            os.makedirs(os.path.dirname(NEWS_CACHE_JSON), exist_ok=True)
            with open(NEWS_CACHE_JSON, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
        except Exception:
            pass
    return data


def render_news_pane(news, date):
    """资讯标签页：AIHOT 过去 24 小时全部公开动态，原生渲染，带分类/精选/关键词筛选。"""
    if not news or not news.get("items"):
        return ('<div class="news"><div class="aggempty">今天没取到「AIHOT 动态」：'
                '接口抓取失败且本地没有可用缓存。</div></div>')

    items = news["items"]
    counts = news.get("counts") or {}
    sections = news.get("sections") or []
    sel_n = news.get("selected", 0)
    rng = news.get("range") or {}

    cards = []
    for n in items:
        ps = "".join(f"<p>{html.escape(p)}</p>" for p in n["paras"])
        ps_html = f'<div class="nps">{ps}</div>' if ps else ""
        links_html = ""
        if n["orig"]:
            links_html = (f'<div class="nlinks">原文：<a href="{html.escape(n["orig"])}" '
                          f'target="_blank" rel="noopener">{html.escape(_host(n["orig"]))}</a></div>')
        meta = [f'<span class="am atag">{html.escape(n["section"])}</span>']
        if n["selected"]:
            meta.append('<span class="am npick">精选</span>')
        if n["source"]:
            meta.append(f'<span class="am">{html.escape(n["source"])}</span>')
        if n["time"]:
            tip = f'原始发布：{n["pub_time"]}' if n["pub_time"] else ""
            meta.append(f'<span class="am" title="{html.escape(tip)}">{html.escape(n["time"])}</span>')
        hay = html.escape(" ".join([n["title"], n["section"], n["source"], " ".join(n["paras"])]).lower())
        cards.append(
            f'<article class="ncard" data-sec="{html.escape(n["section"])}" '
            f'data-sel="{1 if n["selected"] else 0}" data-text="{hay}">'
            f'<div class="nhead"><span class="nnum">·</span>'
            f'<h3 class="ntitle"><a href="{html.escape(n["link"])}" target="_blank" '
            f'rel="noopener">{html.escape(n["title"])}</a></h3></div>'
            f'<div class="nmeta">{"".join(meta)}</div>'
            f'{ps_html}{links_html}</article>'
        )

    head = (
        f'<div class="nissue-head"><b>{html.escape(NEWS_NAME)} · 过去 24 小时全部公开动态</b>'
        f'<a href="{html.escape(NEWS_SITE)}" target="_blank" rel="noopener">打开 aihot.news ↗</a></div>'
    )

    note = ""
    if news.get("stale"):
        note = (f'<div class="nstale">AIHOT 抓取失败（{html.escape(news.get("error") or "")}），'
                f'显示 {html.escape(news.get("fetched_at") or "")} 的本地缓存。</div>')
    elif news.get("error"):
        note = f'<div class="nstale">AIHOT 抓取异常：{html.escape(news["error"])}</div>'

    opts = "".join(
        f'<option value="{html.escape(s)}">{html.escape(s)}（{counts.get(s, 0)}）</option>'
        for s in sections)
    bar = (
        '<div class="nbar">'
        '<input id="newsQ" type="search" placeholder="搜索标题 / 摘要 / 来源" autocomplete="off">'
        f'<select id="newsSec"><option value="all">全部分类（{len(items)}）</option>{opts}</select>'
        '<select id="newsPick"><option value="all">全部动态</option><option value="1">仅精选</option></select>'
        f'<span class="aggn" id="newsCount">{len(items)} 条</span>'
        '</div>'
    )
    rng_txt = f'{rng.get("from", "")} ~ {rng.get("to", "")}' if rng.get("from") else ""
    foot = (
        f'<div class="nfoot">来源：<a href="{html.escape(NEWS_SITE)}" target="_blank" '
        f'rel="noopener">AIHOT（aihot.news）</a> · 过去 24 小时全部公开动态（mode=all，其中精选 {sel_n} 条）'
        f' · 抓取于 {html.escape(news.get("fetched_at") or "")}（北京时间）'
        + (f' · 覆盖 {html.escape(rng_txt)}' if rng_txt else '')
        + f' · 共 {len(items)} 条 / {news.get("pages", 1)} 页，按发现时间倒序；标题指向 AIHOT 站内阅读页，'
        '原文链接与 attribution 已保留。数据适用 AIHOT 公开使用规则，仅限个人非商业、公益非商业与组织内部使用。</div>'
    )
    return f'<div class="news">{bar}{note}{head}{"".join(cards)}{foot}</div>'


def _news_cards_for_agg(items):
    """汇总页里的资讯卡片：不参与评分排名，按发现时间倒序原样列出。"""
    cards = []
    for n in items:
        ps = "".join(f"<p>{html.escape(p)}</p>" for p in n["paras"])
        ps_html = f'<div class="anps">{ps}</div>' if ps else ""
        links_html = ""
        if n["orig"]:
            links_html = (f'<a class="alink" href="{html.escape(n["orig"])}" target="_blank" '
                          f'rel="noopener">原文 ↗</a>')
        meta = [f'<span class="am atag">{html.escape(n["section"])}</span>']
        if n["selected"]:
            meta.append('<span class="am npick">精选</span>')
        if n["source"]:
            meta.append(f'<span class="am">{html.escape(n["source"])}</span>')
        if n["time"]:
            meta.append(f'<span class="am">{html.escape(n["time"])}</span>')
        hay = html.escape(" ".join([n["title"], n["section"], n["source"], " ".join(n["paras"])]).lower())
        cards.append(
            f'<article class="aggcard" data-src="news" data-group="news" data-score="0" '
            f'data-text="{hay}">'
            f'<div class="arank">·</div><div class="abody">'
            f'<div class="ahead"><span class="asrc" style="color:{NEWS_COLOR}">资讯</span>'
            f'<h3 class="atitle"><a href="{html.escape(n["link"])}" target="_blank" '
            f'rel="noopener">{html.escape(n["title"])}</a></h3></div>'
            f'<div class="ameta">{"".join(meta)}</div>'
            f'{ps_html}{links_html}</div></article>'
        )
    return cards


def render_agg(entries, news=None, date=""):
    """汇总标签页：资讯在最前（过去 24h 全量、不排名），其后四源混排按得分降序。"""
    news_items = news["items"] if news and news.get("items") else None
    if not entries and not news_items:
        return '<div class="agg"><div class="aggempty">今天五个源都没有新内容。</div></div>'

    counts = {}
    for e in entries:
        counts[e["key"]] = counts.get(e["key"], 0) + 1

    total = len(entries) + (len(news_items) if news_items else 0)
    chips = [f'<button class="achip on" data-src="all">全部 {total}</button>']
    if news_items:
        chips.append(
            f'<button class="achip" data-src="news"><i style="background:{NEWS_COLOR}"></i>'
            f'资讯 {len(news_items)}</button>'
        )
    for src in SOURCES:
        n = counts.get(src["key"], 0)
        if n:
            chips.append(
                f'<button class="achip" data-src="{src["key"]}">'
                f'<i style="background:{src["color"]}"></i>{html.escape(src["short"])} {n}</button>'
            )

    parts = []
    if news_items:
        sel_n = news.get("selected", 0)
        parts.append(
            f'<div class="aggsec" data-group="news"><b>今日资讯</b>'
            f'<span>AIHOT 过去 24 小时全部动态 · {len(news_items)} 条（精选 {sel_n}）</span></div>'
        )
        parts.extend(_news_cards_for_agg(news_items))
    if entries:
        parts.append(
            f'<div class="aggsec" data-group="ranked"><b>四源精读</b>'
            f'<span>按评分降序 · {len(entries)} 条</span></div>'
        )

    for i, e in enumerate(entries, 1):
        bits = "".join(f'<span class="{cls}">{html.escape(t)}</span>' for t, cls in e["meta"])
        bits += "".join(f'<span class="am atag">{html.escape(t)}</span>' for t in e["tags"])

        # 精读默认展开，字段与源页一致（论文：问题/方法/结果/入选理由；仓库：问题/做法/上手/坑/入选理由）
        det = "".join(f"<dt>{lbl}</dt><dd>{html.escape(txt)}</dd>" for lbl, txt in e["details"])
        blocks = []
        if det:
            blocks.append(f'<details class="adet" open><summary>精读</summary><dl>{det}</dl></details>')
        if e["desc"]:
            blocks.append(f'<p class="adesc">官方简介：{html.escape(e["desc"])}</p>')
        if e["abs_zh"]:
            blocks.append(
                f'<details class="aabs"><summary>摘要（中文）</summary>'
                f'<p>{html.escape(e["abs_zh"])}</p></details>'
            )
        if e["abs_en"]:
            label = "原始摘要（英文）" if e["abs_zh"] else "原始摘要"
            blocks.append(
                f'<details class="aabs"><summary>{label}</summary>'
                f'<p>{html.escape(e["abs_en"])}</p></details>'
            )

        if e["link"]:
            title_html = (
                f'<h3 class="atitle"><a href="{html.escape(e["link"])}" target="_blank" '
                f'rel="noopener">{html.escape(e["title"])}</a></h3>'
            )
        else:
            title_html = f'<h3 class="atitle">{html.escape(e["title"])}</h3>'

        zh_html = f'<div class="atz">{html.escape(e["title_zh"])}</div>' if e["title_zh"] else ""
        au_html = f'<p class="aau">{html.escape(e["authors"])}</p>' if e["authors"] else ""

        parts.append(
            f'<article class="aggcard" data-src="{e["key"]}" data-group="ranked"'
            f' data-score="{e["score"]:.1f}" data-text="{html.escape(e["search"])}">'
            f'<div class="arank">{i}</div><div class="abody">'
            f'<div class="ahead">'
            f'<span class="asrc" style="color:{e["color"]}">{html.escape(e["short"])}</span>'
            f'{title_html}<span class="ascore">{e["score"]:.1f}</span></div>'
            f'{zh_html}<div class="ameta">{bits}</div>{au_html}'
            f'<p class="aone">{html.escape(e["one"])}</p>'
            f'{"".join(blocks)}</div></article>'
        )

    bar = (
        '<div class="aggbar">'
        '<input id="aggQ" type="search" placeholder="搜索标题 / 摘要 / 作者 / 标签" autocomplete="off">'
        '<select id="aggMin"><option value="0">全部评分</option><option value="7">≥ 7.0</option>'
        '<option value="7.5">≥ 7.5</option><option value="8">≥ 8.0</option></select>'
        f'<span class="aggn" id="aggCount">{total} 条</span>'
        f'<div class="aggchips">{"".join(chips)}</div>'
        '</div>'
    )
    return f'<div class="agg">{bar}{"".join(parts)}</div>'


def build(outdir, date):
    items = collect(outdir, date)
    ready = [i for i in items if i["exists"]]
    if not ready:
        print("四份速览均未生成，放弃合成", file=sys.stderr)
        return None

    entries = collect_entries(outdir, date)
    news = fetch_news(date)
    news_items = news["items"] if news and news.get("items") else []

    # 默认标签：有汇总内容时落到汇总，否则优先有内容的、篇数最多的那个源
    with_papers = [i for i in ready if (i["stats"] or {}).get("papers")]
    if entries or news_items:
        default = "agg"
    else:
        default = max(with_papers, key=lambda i: i["stats"]["papers"])["key"] if with_papers else ready[0]["key"]

    try:
        d = dt.date.fromisoformat(date)
        weekday = "周" + "一二三四五六日"[d.weekday()]
        date_zh = f"{d.year} 年 {d.month} 月 {d.day} 日 · {weekday}"
        date_short = f"{d.month} 月 {d.day} 日"
    except Exception:
        date_zh = date
        date_short = date

    tabs = []
    if entries or news_items:
        n_agg = len(entries) + len(news_items)
        tabs.append(
            f'<button class="tab" data-key="agg" role="tab" aria-selected="false">'
            f'<i class="dot" style="background:#1f2328"></i>'
            f'<span class="lbl-full">今日汇总</span><span class="lbl-short">汇总</span>'
            f'<span class="chip">{n_agg} 条</span></button>'
        )
    if news_items:
        tabs.append(
            f'<button class="tab" data-key="news" role="tab" aria-selected="false">'
            f'<i class="dot" style="background:{NEWS_COLOR}"></i>'
            f'<span class="lbl-full">{NEWS_NAME}</span><span class="lbl-short">{NEWS_SHORT}</span>'
            f'<span class="chip">{len(news_items)} 条</span></button>'
        )
    for it in items:
        dot = f'<i class="dot" style="background:{it["color"]}"></i>'
        tabs.append(
            f'<button class="tab" data-key="{it["key"]}" role="tab" aria-selected="false">'
            f'{dot}<span class="lbl-full">{html.escape(it["label"])}</span>'
            f'<span class="lbl-short">{html.escape(it["short"])}</span>{chip(it)}</button>'
        )

    panes = []
    if entries or news_items:
        panes.append(
            f'<section class="pane" data-key="agg" hidden>{render_agg(entries, news, date)}</section>'
        )
    if news_items:
        panes.append(
            f'<section class="pane" data-key="news" hidden>{render_news_pane(news, date)}</section>'
        )
    for it in items:
        if it["exists"]:
            pane = (
                f'<section class="pane" data-key="{it["key"]}" hidden>'
                f'<iframe title="{html.escape(it["label"])}" loading="lazy"></iframe>'
                f'<div class="pane-foot">'
                f'<span>{it["size_kb"]} KB · 独立页面：'
                f'<a href="{html.escape(os.path.relpath(it["path"], outdir))}" target="_blank" rel="noopener">{html.escape(it["file"])}</a></span>'
                f'</div></section>'
            )
        else:
            pane = (
                f'<section class="pane empty" data-key="{it["key"]}" hidden>'
                f'<div class="empty-box"><b>{html.escape(it["label"])}</b> 今天没有生成页面，'
                f'可能是对应流水线未运行或抓取失败。</div></section>'
            )
        panes.append(pane)

    payload = {it["key"]: it["b64"] for it in items if it["exists"]}
    head_bits = [f'{NEWS_NAME} {len(news_items)} 条'] if news_items else []
    head_bits += [f'{it["label"]} {(it["stats"] or {}).get("papers", 0)} {it["unit"]}' for it in ready]
    summary = "　".join(head_bits)

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>每日速览合集 {date}</title>
<style>
:root {{
  --bg:#f7f8fa; --panel:#ffffff; --line:#e5e7eb; --ink:#1f2328; --muted:#6b7280;
  --accent:#2563eb; --shadow:0 1px 2px rgba(16,24,40,.06),0 8px 24px rgba(16,24,40,.06);
}}
* {{ box-sizing:border-box; }}
html,body {{ height:100%; margin:0; }}
body {{
  height:100dvh; background:var(--bg); color:var(--ink); display:flex; flex-direction:column;
  font:14px/1.55 -apple-system,"PingFang SC","Microsoft YaHei",system-ui,sans-serif;
  overflow:hidden;
}}
header {{ flex:0 0 auto; padding:12px 18px 0; background:var(--bg); }}
.bar {{ display:flex; align-items:baseline; gap:10px; min-width:0; }}
h1 {{
  font-size:17px; margin:0; letter-spacing:.2px; white-space:nowrap;
  overflow:hidden; text-overflow:ellipsis;
}}
.date {{ color:var(--muted); font-size:12.5px; white-space:nowrap; }}
.date-full {{ display:inline; }}
.date-short {{ display:none; }}
.summary {{
  margin-left:auto; color:var(--muted); font-size:12px; white-space:nowrap;
  overflow:hidden; text-overflow:ellipsis;
}}
nav {{
  display:flex; gap:4px; padding:8px 0 0; overflow-x:auto; overflow-y:hidden;
  scrollbar-width:none; -webkit-overflow-scrolling:touch; scroll-snap-type:x proximity;
}}
nav::-webkit-scrollbar {{ display:none; }}
.tab {{
  flex:0 0 auto; display:inline-flex; align-items:center; gap:6px; padding:7px 13px;
  border-radius:9px 9px 0 0; border:1px solid transparent; border-bottom:none;
  background:transparent; color:var(--muted); font:inherit; font-size:13.5px;
  cursor:pointer; transition:.15s; white-space:nowrap; scroll-snap-align:start;
  -webkit-tap-highlight-color:transparent;
}}
.tab:hover {{ background:#eff1f5; color:var(--ink); }}
.tab[aria-selected="true"] {{
  background:var(--panel); border-color:var(--line); color:var(--ink); font-weight:600;
  box-shadow:0 -1px 0 var(--line) inset;
}}
.lbl-short {{ display:none; }}
.dot {{ width:7px; height:7px; border-radius:50%; display:inline-block; flex:0 0 auto; }}
.chip {{
  font-size:11px; padding:1px 6px; border-radius:999px; background:#eef2ff; color:#3b4a8c;
  font-weight:500; white-space:nowrap;
}}
.chip.muted {{ background:#f1f2f4; color:#8a8f98; }}
main {{
  flex:1; min-height:0; padding:0 18px calc(14px + env(safe-area-inset-bottom, 0px));
  display:flex;
}}
.stage {{
  flex:1; min-height:0; display:flex; background:var(--panel); border:1px solid var(--line);
  border-radius:0 12px 12px 12px; box-shadow:var(--shadow); overflow:hidden;
}}
.pane {{ flex:1; min-width:0; display:flex; flex-direction:column; }}
.pane[hidden] {{ display:none; }}
iframe {{ flex:1; width:100%; border:0; background:#fff; }}
.pane-foot {{
  flex:0 0 auto; border-top:1px solid var(--line); padding:5px 12px; font-size:11px;
  color:var(--muted); display:flex; justify-content:space-between; gap:8px; background:#fbfbfc;
  white-space:nowrap; overflow:hidden; text-overflow:ellipsis;
}}
.pane-foot a {{ color:var(--accent); text-decoration:none; }}
.pane-foot a:hover {{ text-decoration:underline; }}
.empty {{ align-items:center; justify-content:center; }}
.empty-box {{ color:var(--muted); text-align:center; padding:40px 22px; font-size:13px; }}

/* —— 汇总页：四源混排，按得分降序 —— */
.agg {{
  flex:1; min-height:0; overflow-y:auto; -webkit-overflow-scrolling:touch;
  background:var(--panel); padding:8px 12px 18px;
}}
.aggbar {{
  position:sticky; top:0; z-index:4; display:flex; flex-wrap:wrap; gap:5px;
  align-items:center; background:var(--panel); padding:2px 0 7px; margin:-2px 0 8px;
  border-bottom:1px solid var(--line);
}}
#aggQ {{
  flex:1 1 130px; min-width:0; height:31px; border:1px solid var(--line); border-radius:8px;
  padding:0 9px; font:inherit; font-size:12.5px; color:var(--ink); background:#fff;
}}
#aggQ:focus {{ outline:none; border-color:var(--accent); box-shadow:0 0 0 3px rgba(37,99,235,.12); }}
#aggMin {{
  height:31px; border:1px solid var(--line); border-radius:8px; padding:0 4px;
  font:inherit; font-size:12px; color:#4b5563; background:#fff; cursor:pointer;
}}
.aggn {{ font-size:11.5px; color:var(--muted); white-space:nowrap; }}
.aggchips {{
  display:flex; gap:4px; width:100%; overflow-x:auto; -webkit-overflow-scrolling:touch;
  scrollbar-width:none;
}}
.aggchips::-webkit-scrollbar {{ display:none; }}
.achip {{
  flex:0 0 auto; display:inline-flex; align-items:center; gap:4px; padding:3px 9px;
  border:1px solid var(--line); border-radius:999px; background:#fff; color:#4b5563;
  font:inherit; font-size:11.5px; cursor:pointer; white-space:nowrap;
}}
.achip.on {{ background:#eef2ff; border-color:#c7d2fe; color:#3730a3; font-weight:600; }}
.achip i {{ width:6px; height:6px; border-radius:50%; display:inline-block; }}
.aggcard {{
  display:flex; gap:8px; padding:9px 11px; margin-bottom:7px; background:#fff;
  border:1px solid var(--line); border-radius:10px;
}}
.aggcard[hidden] {{ display:none; }}
.arank {{
  flex:0 0 18px; text-align:right; padding-top:2px; font-size:11px; color:#9aa0a8;
  font-variant-numeric:tabular-nums;
}}
.abody {{ flex:1; min-width:0; }}
.ahead {{ display:flex; align-items:baseline; gap:6px; flex-wrap:wrap; }}
.asrc {{
  flex:0 0 auto; font-size:10px; line-height:1.5; padding:1px 5px;
  border:1px solid currentColor; border-radius:5px;
}}
.atitle {{ margin:0; flex:1 1 auto; min-width:0; font-size:14.5px; line-height:1.45; font-weight:650; }}
.atitle a {{ color:inherit; text-decoration:none; }}
.atitle a:hover {{ text-decoration:underline; }}
.atz {{ margin-top:2px; font-size:13px; line-height:1.5; color:#374151; }}
.aau {{
  margin:5px 0 0; font-size:11px; line-height:1.5; color:#9aa0a8;
  display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden;
}}
.ascore {{
  margin-left:auto; flex:0 0 auto; font-size:13.5px; font-weight:700; color:#b45309;
  font-variant-numeric:tabular-nums;
}}
.aone {{ margin:3px 0 0; font-size:12.5px; line-height:1.55; color:#4b5563; }}
.ameta {{ display:flex; flex-wrap:wrap; gap:4px; margin-top:6px; }}
.am {{
  font-size:10.5px; color:#6b7280; background:#f3f4f6; border-radius:5px; padding:1px 6px;
  max-width:100%; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
}}
.am.z {{ background:#ecfdf5; color:#047857; }}
.am.zone {{ font-weight:600; }}
.am.z1 {{ background:#fef2f2; color:#b91c1c; }}
.am.z2 {{ background:#fffbeb; color:#b45309; }}
.am.z3 {{ background:#ecfeff; color:#0e7490; }}
.am.z4 {{ background:#f3f4f6; color:#4b5563; }}
.am.top {{ background:#fef3c7; color:#92400e; }}
.am.up {{ background:#ecfdf5; color:#047857; }}
.am.atag {{ background:#eef2ff; color:#4338ca; }}
.am.npick {{ background:#fdf4ff; color:#a21caf; }}
.adet {{ margin-top:7px; }}
.adet summary {{ font-size:11.5px; color:var(--accent); cursor:pointer; list-style:none; }}
.adet summary::-webkit-details-marker {{ display:none; }}
.adet summary::after {{ content:" ›"; }}
.adet[open] summary::after {{ content:" ˅"; }}
.adet dl {{
  margin:5px 0 0; display:grid; grid-template-columns:52px 1fr; gap:3px 8px;
  font-size:12px; line-height:1.6;
}}
.adet dt {{ color:#9aa0a8; }}
.adet dd {{ margin:0; color:#374151; }}
.aabs {{ margin-top:6px; }}
.aabs summary {{ font-size:11.5px; color:#6b7280; cursor:pointer; list-style:none; }}
.aabs summary::-webkit-details-marker {{ display:none; }}
.aabs summary::after {{ content:" ›"; }}
.aabs[open] summary::after {{ content:" ˅"; }}
.aabs p {{ margin:4px 0 0; font-size:12px; line-height:1.65; color:#4b5563; }}
.adesc {{ margin:6px 0 0; font-size:12px; line-height:1.65; color:#4b5563; }}
.alink {{ display:inline-block; margin-top:6px; font-size:11px; color:var(--accent); text-decoration:none; }}
.alink:hover {{ text-decoration:underline; }}
.aggempty {{ color:var(--muted); text-align:center; padding:30px 10px; font-size:13px; }}
.aggsec {{
  display:flex; align-items:baseline; gap:8px; flex-wrap:wrap;
  margin:4px 0 7px; padding:0 2px; font-size:11.5px; color:var(--muted);
}}
.aggsec b {{ font-size:12.5px; color:#374151; font-weight:650; }}
.aggsec[hidden] {{ display:none; }}

/* —— 资讯：AIHOT 24 小时动态（原生渲染，按分类/精选/关键词筛选） —— */
.news {{
  flex:1; min-height:0; overflow-y:auto; -webkit-overflow-scrolling:touch;
  background:var(--panel); padding:8px 12px 20px;
}}
.nbar {{
  position:sticky; top:0; z-index:4; display:flex; flex-wrap:wrap; gap:5px; align-items:center;
  background:var(--panel); padding:2px 0 7px; margin:-2px 0 8px; border-bottom:1px solid var(--line);
}}
#newsQ {{
  flex:1 1 120px; min-width:0; height:31px; border:1px solid var(--line); border-radius:8px;
  padding:0 9px; font:inherit; font-size:12.5px; color:var(--ink); background:#fff;
}}
#newsQ:focus {{ outline:none; border-color:var(--accent); box-shadow:0 0 0 3px rgba(37,99,235,.12); }}
#newsSec, #newsPick {{
  height:31px; max-width:46%; border:1px solid var(--line); border-radius:8px; padding:0 4px;
  font:inherit; font-size:12px; color:#4b5563; background:#fff; cursor:pointer;
}}
.nissue-head {{
  display:flex; align-items:baseline; justify-content:space-between; gap:8px;
  margin:2px 0 8px; font-size:12px; color:#6b7280;
}}
.nissue-head b {{ font-size:12.5px; color:#374151; font-weight:650; }}
.nissue-head a {{ color:var(--accent); text-decoration:none; font-size:11px; white-space:nowrap; }}
.ncard {{
  padding:9px 11px; margin-bottom:7px; background:#fff; border:1px solid var(--line);
  border-radius:10px;
}}
.ncard[hidden] {{ display:none; }}
.nhead {{ display:flex; gap:6px; align-items:baseline; }}
.nnum {{
  flex:0 0 auto; font-size:10.5px; color:#b0b6bd; font-variant-numeric:tabular-nums;
  padding-top:2px;
}}
.ntitle {{ margin:0; font-size:14px; line-height:1.45; font-weight:650; }}
.ntitle a {{ color:inherit; text-decoration:none; }}
.ntitle a:hover {{ text-decoration:underline; }}
.nmeta {{ display:flex; flex-wrap:wrap; gap:4px; margin-top:5px; }}
.nps, .anps {{ margin-top:5px; }}
.nps p, .anps p {{ margin:0 0 4px; font-size:12.5px; line-height:1.62; color:#4b5563; }}
.nps p:last-child, .anps p:last-child {{ margin-bottom:0; }}
.nlinks {{ display:flex; flex-wrap:wrap; gap:8px; margin-top:5px; font-size:11px; color:#9aa0a8; }}
.nlinks a {{ color:var(--accent); text-decoration:none; }}
.nlinks a:hover {{ text-decoration:underline; }}
.nstale {{
  margin:0 0 8px; padding:6px 9px; font-size:11.5px; color:#92400e; background:#fef3c7;
  border:1px solid #fde68a; border-radius:8px;
}}
.nfoot {{ margin:14px 2px 0; font-size:11px; color:#9aa0a8; line-height:1.6; }}
.nfoot a {{ color:var(--accent); text-decoration:none; }}

/* —— 窄屏：外层标题行整条收起，只留一排标签作顶栏（标题/日期由内层页头提供） —— */
@media (max-width:720px) {{
  header {{ padding:4px 10px 0; }}
  .bar {{ display:none; }}
  nav {{ padding-top:0; gap:2px; }}
  .tab {{ padding:6px 10px; font-size:12.5px; gap:5px; border-radius:8px 8px 0 0; }}
  .lbl-full {{ display:none; }}
  .lbl-short {{ display:inline; }}
  .chip {{ font-size:10px; padding:0 5px; }}
  .dot {{ width:6px; height:6px; }}
  main {{ padding:0 10px calc(8px + env(safe-area-inset-bottom, 0px)); }}
  .stage {{ border-radius:0 10px 10px 10px; }}
  .pane-foot {{ padding:4px 10px; font-size:10.5px; }}
  .agg {{ padding:6px 8px 14px; }}
  .news {{ padding:6px 8px 16px; }}
  .nbar {{ gap:5px; }}
  #newsQ {{ flex:1 1 100%; height:30px; font-size:12.5px; }}
  #newsSec, #newsPick {{ flex:1 1 0; max-width:none; min-width:0; height:30px; font-size:11.5px; }}
  .nbar .aggn {{ margin-left:auto; }}
  .aggcard {{ padding:8px 9px; gap:6px; }}
  .ncard {{ padding:8px 10px; }}
  .ntitle {{ font-size:13.5px; }}
  .nps p, .anps p {{ font-size:12px; }}
  .arank {{ flex-basis:14px; font-size:10px; }}
  .atitle {{ font-size:13.5px; }}
  .atz {{ font-size:12px; }}
  .aau {{ font-size:10.5px; }}
  .aone {{ font-size:12px; }}
  .adet dl {{ grid-template-columns:48px 1fr; font-size:11.5px; }}
  .aabs p, .adesc {{ font-size:11.5px; }}
  .asrc {{ font-size:9.5px; }}
}}
@media (max-width:420px) {{
  .tab {{ padding:6px 8px; font-size:12px; }}
  .chip {{ font-size:9.5px; padding:0 4px; }}
}}
@media (display-mode:standalone) {{ header {{ padding-top:12px; }} }}
</style>
</head>
<body>
<header>
  <div class="bar">
    <h1>每日速览合集</h1>
    <span class="date"><span class="date-full">{html.escape(date_zh)}</span><span class="date-short">{html.escape(date_short)}</span></span>
    <span class="summary">{html.escape(summary)}</span>
  </div>
  <nav role="tablist">{''.join(tabs)}</nav>
</header>
<main><div class="stage">{''.join(panes)}</div></main>
<script id="payload" type="application/json">{json.dumps(payload)}</script>
<script>
(function () {{
  var data = JSON.parse(document.getElementById('payload').textContent);
  var tabs = Array.prototype.slice.call(document.querySelectorAll('.tab'));
  var panes = Array.prototype.slice.call(document.querySelectorAll('.pane'));
  var DEFAULT = {json.dumps(default)};

  function decode(b64) {{
    var bin = atob(b64), len = bin.length, bytes = new Uint8Array(len);
    for (var i = 0; i < len; i++) bytes[i] = bin.charCodeAt(i);
    return new TextDecoder('utf-8').decode(bytes);
  }}
  function ensure(key) {{
    var pane = panes.filter(function (p) {{ return p.dataset.key === key; }})[0];
    if (!pane) return;
    var f = pane.querySelector('iframe');
    if (f && !f.dataset.loaded && data[key]) {{
      f.srcdoc = decode(data[key]);
      f.dataset.loaded = '1';
    }}
  }}
  function show(key) {{
    var hit = false;
    tabs.forEach(function (t) {{
      var on = t.dataset.key === key;
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      if (on) hit = true;
    }});
    if (!hit) {{
      key = DEFAULT;
      tabs.forEach(function (t) {{ t.setAttribute('aria-selected', t.dataset.key === key ? 'true' : 'false'); }});
    }}
    panes.forEach(function (p) {{ p.hidden = p.dataset.key !== key; }});
    ensure(key);
    try {{ if (history.replaceState) history.replaceState(null, '', '#' + key); }} catch (e) {{}}
  }}
  tabs.forEach(function (t) {{
    t.addEventListener('click', function () {{ show(t.dataset.key); }});
  }});
  document.addEventListener('keydown', function (e) {{
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
    var i = tabs.findIndex(function (t) {{ return t.getAttribute('aria-selected') === 'true'; }});
    var n = (i + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
    show(tabs[n].dataset.key);
  }});
  show((location.hash || '').replace('#', '') || DEFAULT);
}})();
</script>
<script>
/* 汇总页筛选：关键词 / 来源 / 最低分；资讯不参与排名，命中项仅对精读条目重新编号 */
(function () {{
  var q = document.getElementById('aggQ');
  if (!q) return;
  var minSel = document.getElementById('aggMin');
  var chips = Array.prototype.slice.call(document.querySelectorAll('.achip'));
  var cards = Array.prototype.slice.call(document.querySelectorAll('.aggcard'));
  var secs = Array.prototype.slice.call(document.querySelectorAll('.aggsec'));
  var cnt = document.getElementById('aggCount');
  var src = 'all';

  function apply() {{
    var kws = (q.value || '').trim().toLowerCase().split(/\\s+/).filter(Boolean);
    var mv = parseFloat(minSel.value) || 0;
    var n = 0, rk = 0, seen = {{}};
    cards.forEach(function (c) {{
      var text = c.dataset.text || '';
      var isNews = c.dataset.group === 'news';
      var ok = (src === 'all' || c.dataset.src === src)
        && (isNews ? mv === 0 : (parseFloat(c.dataset.score) || 0) >= mv)
        && kws.every(function (k) {{ return text.indexOf(k) >= 0; }});
      c.hidden = !ok;
      if (!ok) return;
      n += 1;
      seen[c.dataset.group] = 1;
      if (!isNews) {{
        rk += 1;
        var r = c.querySelector('.arank');
        if (r) r.textContent = rk;
      }}
    }});
    if (cnt) cnt.textContent = n + ' 条';
    secs.forEach(function (s) {{ s.hidden = !seen[s.dataset.group]; }});
  }}

  q.addEventListener('input', apply);
  minSel.addEventListener('change', apply);
  chips.forEach(function (b) {{
    b.addEventListener('click', function () {{
      chips.forEach(function (x) {{ x.classList.toggle('on', x === b); }});
      src = b.dataset.src;
      apply();
    }});
  }});
  apply();
}})();
</script>
<script>
/* 资讯页筛选：按分类、精选与关键词过滤 AIHOT 24 小时动态 */
(function () {{
  var box = document.querySelector('.news');
  if (!box) return;
  var q = document.getElementById('newsQ');
  var ssel = document.getElementById('newsSec');
  var psel = document.getElementById('newsPick');
  var cnt = document.getElementById('newsCount');
  var cards = Array.prototype.slice.call(box.querySelectorAll('.ncard'));

  function apply() {{
    var kws = (q.value || '').trim().toLowerCase().split(/\\s+/).filter(Boolean);
    var sec = ssel ? (ssel.value || 'all') : 'all';
    var pick = psel ? psel.value : 'all';
    var n = 0;
    cards.forEach(function (c) {{
      var ok = (sec === 'all' || c.dataset.sec === sec)
        && (pick === 'all' || c.dataset.sel === '1')
        && kws.every(function (k) {{ return (c.dataset.text || '').indexOf(k) >= 0; }});
      c.hidden = !ok;
      if (ok) n += 1;
    }});
    if (cnt) cnt.textContent = n + ' 条';
  }}
  if (ssel) ssel.addEventListener('change', apply);
  if (psel) psel.addEventListener('change', apply);
  if (q) q.addEventListener('input', apply);
  apply();
}})();
</script>
</body>
</html>
"""

    os.makedirs(outdir, exist_ok=True)
    out = os.path.join(outdir, f"速览合集_{date}.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"OK  html={out}")
    print(
        "STAT|"
        + "|".join(f'{it["key"]}={(it["stats"] or {}).get("papers", 0)}' for it in items)
        + f"|news={len(news_items)}|news_window={NEWS_WINDOW}"
        + f"|news_selected={(news or {}).get('selected', 0)}"
        + f"|news_pages={(news or {}).get('pages', 0)}"
        + f"|news_fetched={(news or {}).get('fetched_at', '-')}"
        + f"|news_stale={int(bool(news and news.get('stale')))}|date={date}"
    )
    if news and news.get("stale"):
        print(f"WARN 资讯用本地缓存：{news.get('error')}")
    return out


def main():
    global GH_ROOT, NEWS_API, NEWS_WINDOW, NEWS_CACHE_RAW, NEWS_CACHE_JSON
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--outdir", default=HOME,
                    help="合集页与 arXiv/SCI/中文核心 三源产物所在目录（默认 %(default)s）")
    ap.add_argument("--gh-root", default=GH_ROOT,
                    help="GitHub 热门速览产物所在目录（默认 %(default)s）")
    ap.add_argument("--news-api", default=NEWS_API, help="AIHOT 资讯接口地址（默认 %(default)s）")
    ap.add_argument("--news-window", default=NEWS_WINDOW, choices=["24h", "7d"],
                    help="AIHOT 时间窗口（默认 %(default)s，即过去 24 小时）")
    ap.add_argument("--news-cache-raw", default=None,
                    help="AIHOT 原始响应缓存路径（默认 <outdir>/.work/aihot_items.json）")
    ap.add_argument("--news-cache-json", default=None,
                    help="资讯归一化结果缓存路径（默认 <outdir>/data/news-aihot.json）")
    a = ap.parse_args()
    outdir = os.path.abspath(a.outdir)
    GH_ROOT = os.path.abspath(a.gh_root)
    SOURCES[3]["root"] = GH_ROOT
    NEWS_API = a.news_api
    NEWS_WINDOW = a.news_window
    NEWS_CACHE_RAW = os.path.abspath(a.news_cache_raw or os.path.join(outdir, ".work", "aihot_items.json"))
    NEWS_CACHE_JSON = os.path.abspath(a.news_cache_json or os.path.join(outdir, "data", "news-aihot.json"))
    out = build(outdir, a.date)
    sys.exit(0 if out else 1)


if __name__ == "__main__":
    main()
