#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把当天 arXiv / SCI / 中文核心 / GitHub 热门 四份速览 + 橘鸦 AI 早报 合成一个多标签单文件页面。

设计要点：
- 每个来源各自是一份完整的独立 HTML（含自己的样式与筛选脚本），直接内嵌会
  互相污染 class / id。这里用 iframe + srcdoc 完全隔离，原件交互（搜索、分区
  徽标、筛选行）全部保留，不需要改动各流水线的 render_html.py。
- 内容以 base64 存放并由前端解码写入 srcdoc，避开 data: URL 的浏览器限制，
  也避免转义把 </script> 之类打断。
- 各源产物可以落在不同目录（GitHub 速览仍在它自己的工作区），由 root 指定。
- 资讯（https://daily.juya.uk/rss.xml）没有独立渲染页，这里直接抓 RSS、解析成
  结构化条目后原生渲染；抓取失败时退回本地缓存，页面上如实标注。
- 产物是单个 HTML 文件，零外部请求。
"""
import argparse
import base64
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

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

NEWS_RSS = "https://daily.juya.uk/rss.xml"
NEWS_NAME = "AI 早报"
NEWS_SHORT = "资讯"
NEWS_COLOR = "#c026d3"
# 这两个默认值在 main() 里按实际 outdir 重建（--news-cache-xml/--news-cache-json 可显式覆盖）
NEWS_CACHE_XML = os.path.join(HOME, ".work", "news_juya.xml")
NEWS_CACHE_JSON = os.path.join(HOME, "data", "news-juya.json")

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
# 资讯源：橘鸦 AI 早报（RSS）。每期是一天的资讯，正文按 h2 分类、h3 分条，
# 条目带 #N 编号、若干段落和相关链接，这里解析成结构化条目后原生渲染。
# ----------------------------------------------------------------------------
def _plain(s):
    s = re.sub(r"<br\s*/?>", " ", s or "")
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def _host(url):
    try:
        return (urllib.parse.urlsplit(url).hostname or url).replace("www.", "")
    except Exception:
        return url


def _parse_issue(enc):
    """把一期正文拆成 [(section, item)]；概览（目录）丢弃，其余按 h3 取正文。"""
    items, sections = [], []
    parts = re.split(r"<h2[^>]*>(.*?)</h2>", enc or "", flags=re.S)
    for i in range(1, len(parts), 2):
        name = _plain(parts[i])
        body = parts[i + 1] if i + 1 < len(parts) else ""
        if not name or name == "概览" or "<h3" not in body:
            continue
        if name not in sections:
            sections.append(name)
        chunks = re.split(r"<h3[^>]*>(.*?)</h3>", body, flags=re.S)
        for j in range(1, len(chunks), 2):
            head = chunks[j]
            blk = chunks[j + 1] if j + 1 < len(chunks) else ""
            m = re.search(r"<code>#(\d+)</code>", head)
            num = int(m.group(1)) if m else 0
            title = re.sub(r"\s*#\d+\s*$", "", _plain(head)).strip()
            if not title:
                continue
            lm = re.search(r'<a[^>]+href="([^"]+)"', head)
            link = lm.group(1) if lm else ""
            paras = [_plain(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", blk, flags=re.S)]
            paras = [p for p in paras if p and not p.rstrip("：: ").endswith("相关链接")]
            links = [u for u in dict.fromkeys(re.findall(r'<a[^>]+href="([^"]+)"', blk))
                     if u.startswith("http")]
            if not link and links:
                link = links[0]
            items.append({"num": num, "section": name, "title": title, "link": link,
                          "paras": paras, "links": links[:4]})
    return items, sections


def fetch_news(date, timeout=30):
    """抓 RSS 并解析。失败则退回本地缓存（页面标注 stale），都拿不到返回 None。"""
    raw, stale, err = None, False, ""
    try:
        req = urllib.request.Request(
            NEWS_RSS, headers={"User-Agent": "Mozilla/5.0 (compatible; DailyDigest/1.0)"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
    except Exception as e:  # 网络/超时/证书等一律退缓存
        err = f"{type(e).__name__}: {e}"
        if os.path.exists(NEWS_CACHE_XML):
            with open(NEWS_CACHE_XML, encoding="utf-8") as f:
                raw = f.read()
            stale = True
        else:
            print(f"WARN 资讯抓取失败且无缓存：{err}", file=sys.stderr)
            return None

    if not stale:
        try:
            os.makedirs(os.path.dirname(NEWS_CACHE_XML), exist_ok=True)
            with open(NEWS_CACHE_XML, "w", encoding="utf-8") as f:
                f.write(raw)
        except Exception:
            pass

    try:
        ch = ET.fromstring(raw).find("channel")
    except Exception as e:
        err = err or f"parse: {e}"
        print(f"WARN RSS 解析失败：{e}", file=sys.stderr)
        return None

    enc_ns = "{http://purl.org/rss/1.0/modules/content/}encoded"
    issues = []
    for it in ch.findall("item"):
        enc = it.find(enc_ns)
        items, sections = _parse_issue(enc.text if enc is not None else "")
        if not items:
            continue
        issues.append({
            "date": _plain(it.findtext("title")) or "",
            "url": (it.findtext("link") or "").strip(),
            "pub": (it.findtext("pubDate") or "").strip(),
            "sections": sections,
            "items": items,
        })
    issues.sort(key=lambda x: x["date"], reverse=True)
    if not issues:
        print("WARN RSS 里没有可用条目", file=sys.stderr)
        return None

    data = {"issues": issues, "stale": stale, "error": err,
            "fetched_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M")}
    try:
        os.makedirs(os.path.dirname(NEWS_CACHE_JSON), exist_ok=True)
        with open(NEWS_CACHE_JSON, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass
    return data


def _issue_label(issue_date, date):
    """期号标签：当期返回「今日」，其余返回「12 月 13 日」。"""
    if not issue_date:
        return "—"
    if issue_date == date:
        return "今日"
    try:
        d = dt.date.fromisoformat(issue_date)
        return f"{d.month} 月 {d.day} 日"
    except Exception:
        return issue_date


def render_news_pane(news, date):
    """资讯标签页：全部期号原生渲染（默认只显示最新一期），带日期/分类/关键词筛选。"""
    if not news or not news.get("issues"):
        return ('<div class="news"><div class="aggempty">今天没取到「橘鸦 AI 早报」：'
                'RSS 抓取失败且本地没有可用缓存。</div></div>')

    issues = news["issues"]
    latest = issues[0]
    opts = []
    for it in issues:
        tag = "今日" if it["date"] == date else it["date"]
        opts.append(f'<option value="{html.escape(it["date"])}">{html.escape(tag)}'
                    f'（{len(it["items"])} 条）</option>')

    blocks = []
    for it in issues:
        cards = []
        for n in it["items"]:
            ps = "".join(f"<p>{html.escape(p)}</p>" for p in n["paras"])
            ps_html = f'<div class="nps">{ps}</div>' if ps else ""
            links_html = ""
            if n["links"]:
                ls = "".join(
                    f'<a href="{html.escape(u)}" target="_blank" rel="noopener">'
                    f'{html.escape(_host(u))}</a>' for u in n["links"][:3])
                links_html = f'<div class="nlinks">相关：{ls}</div>'
            hay = html.escape(" ".join([n["title"], n["section"], " ".join(n["paras"])]).lower())
            num = f'#{n["num"]}' if n["num"] else "·"
            cards.append(
                f'<article class="ncard" data-sec="{html.escape(n["section"])}" data-text="{hay}">'
                f'<div class="nhead"><span class="nnum">{num}</span>'
                f'<h3 class="ntitle"><a href="{html.escape(n["link"])}" target="_blank" '
                f'rel="noopener">{html.escape(n["title"])}</a></h3></div>'
                f'<div class="nmeta"><span class="am atag">{html.escape(n["section"])}</span></div>'
                f'{ps_html}{links_html}</article>'
            )
        head = (
            f'<div class="nissue-head"><b>{html.escape(NEWS_NAME)} {html.escape(it["date"])}</b>'
            f'<a href="{html.escape(it["url"])}" target="_blank" rel="noopener">整期原文 ↗</a></div>'
        )
        hidden = "" if it is latest else " hidden"
        blocks.append(f'<div class="nissue" data-issue="{html.escape(it["date"])}"{hidden}>'
                      f'{head}{"".join(cards)}</div>')

    note = ""
    if news.get("stale"):
        note = (f'<div class="nstale">RSS 抓取失败（{html.escape(news.get("error") or "")}），'
                f'显示 {html.escape(news.get("fetched_at") or "")} 的本地缓存。</div>')
    elif news.get("error"):
        note = f'<div class="nstale">RSS 抓取异常：{html.escape(news["error"])}</div>'

    bar = (
        '<div class="nbar">'
        '<input id="newsQ" type="search" placeholder="搜索标题 / 正文" autocomplete="off">'
        f'<select id="newsDate">{"".join(opts)}</select>'
        '<select id="newsSec"><option value="all">全部分类</option></select>'
        f'<span class="aggn" id="newsCount">{len(latest["items"])} 条</span>'
        '</div>'
    )
    foot = (f'<div class="nfoot">来源：<a href="https://daily.juya.uk/" target="_blank" '
            f'rel="noopener">daily.juya.uk</a> · RSS 同步于 {html.escape(news.get("fetched_at") or "")}'
            f' · 共 {len(issues)} 期 / {sum(len(i["items"]) for i in issues)} 条，可选日期回看</div>')
    return f'<div class="news">{bar}{note}{"".join(blocks)}{foot}</div>'


def _news_cards_for_agg(items, issue_date, date):
    """汇总页里的资讯卡片：不参与评分排名，用 #N 作序号。"""
    cards = []
    label = _issue_label(issue_date, date)
    for n in items:
        ps = "".join(f"<p>{html.escape(p)}</p>" for p in n["paras"])
        ps_html = f'<div class="anps">{ps}</div>' if ps else ""
        links_html = ""
        if n["links"]:
            ls = "".join(f'<a href="{html.escape(u)}" target="_blank" rel="noopener">'
                         f'{html.escape(_host(u))}</a>' for u in n["links"][:2])
            links_html = f'<div class="nlinks">相关：{ls}</div>'
        else:
            links_html = (f'<a class="alink" href="{html.escape(n["link"])}" target="_blank" '
                          f'rel="noopener">原文 ↗</a>' if n["link"] else "")
        hay = html.escape(" ".join([n["title"], n["section"], " ".join(n["paras"])]).lower())
        num = f'#{n["num"]}' if n["num"] else "·"
        cards.append(
            f'<article class="aggcard" data-src="news" data-group="news" data-score="0" '
            f'data-text="{hay}">'
            f'<div class="arank">{num}</div><div class="abody">'
            f'<div class="ahead"><span class="asrc" style="color:{NEWS_COLOR}">资讯</span>'
            f'<h3 class="atitle"><a href="{html.escape(n["link"])}" target="_blank" '
            f'rel="noopener">{html.escape(n["title"])}</a></h3></div>'
            f'<div class="ameta"><span class="am atag">{html.escape(n["section"])}</span>'
            f'<span class="am">早报 {html.escape(label)}</span></div>'
            f'{ps_html}{links_html}</div></article>'
        )
    return cards


def render_agg(entries, news=None, date=""):
    """汇总标签页：资讯在最前（按期、不排名），其后四源混排按得分降序。"""
    latest = news["issues"][0] if news and news.get("issues") else None
    if not entries and not latest:
        return '<div class="agg"><div class="aggempty">今天五个源都没有新内容。</div></div>'

    counts = {}
    for e in entries:
        counts[e["key"]] = counts.get(e["key"], 0) + 1

    total = len(entries) + (len(latest["items"]) if latest else 0)
    chips = [f'<button class="achip on" data-src="all">全部 {total}</button>']
    if latest:
        chips.append(
            f'<button class="achip" data-src="news"><i style="background:{NEWS_COLOR}"></i>'
            f'资讯 {len(latest["items"])}</button>'
        )
    for src in SOURCES:
        n = counts.get(src["key"], 0)
        if n:
            chips.append(
                f'<button class="achip" data-src="{src["key"]}">'
                f'<i style="background:{src["color"]}"></i>{html.escape(src["short"])} {n}</button>'
            )

    parts = []
    if latest:
        parts.append(
            f'<div class="aggsec" data-group="news"><b>今日资讯</b>'
            f'<span>AI 早报 {html.escape(_issue_label(latest["date"], date))} · '
            f'{len(latest["items"])} 条</span></div>'
        )
        parts.extend(_news_cards_for_agg(latest["items"], latest["date"], date))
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
    latest_news = news["issues"][0] if news and news.get("issues") else None
    news_items = latest_news["items"] if latest_news else []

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
    if news:
        issue_chip = (_issue_label(latest_news["date"], date) if latest_news else "—")
        tabs.append(
            f'<button class="tab" data-key="news" role="tab" aria-selected="false">'
            f'<i class="dot" style="background:{NEWS_COLOR}"></i>'
            f'<span class="lbl-full">{NEWS_NAME}</span><span class="lbl-short">{NEWS_SHORT}</span>'
            f'<span class="chip">{html.escape(issue_chip)}</span></button>'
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
    if news:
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

/* —— 资讯：橘鸦 AI 早报（原生渲染，按期/分类/关键词筛选） —— */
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
#newsDate, #newsSec {{
  height:31px; max-width:46%; border:1px solid var(--line); border-radius:8px; padding:0 4px;
  font:inherit; font-size:12px; color:#4b5563; background:#fff; cursor:pointer;
}}
.nissue[hidden] {{ display:none; }}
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
.nmeta {{ display:flex; gap:4px; margin-top:5px; }}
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
  #newsDate, #newsSec {{ flex:1 1 0; max-width:none; min-width:0; height:30px; font-size:11.5px; }}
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
/* 资讯页筛选：切换期号、按分类与关键词过滤当前期 */
(function () {{
  var box = document.querySelector('.news');
  if (!box) return;
  var q = document.getElementById('newsQ');
  var dsel = document.getElementById('newsDate');
  var ssel = document.getElementById('newsSec');
  var cnt = document.getElementById('newsCount');
  var issues = Array.prototype.slice.call(box.querySelectorAll('.nissue'));

  function curIssue() {{
    return issues.filter(function (x) {{ return !x.hidden; }})[0] || issues[0];
  }}
  function rebuildSections() {{
    var keep = ssel.value, seen = [];
    var cards = curIssue() ? curIssue().querySelectorAll('.ncard') : [];
    Array.prototype.forEach.call(cards, function (c) {{
      var s = c.dataset.sec;
      if (s && seen.indexOf(s) < 0) seen.push(s);
    }});
    var opts = ['<option value="all">全部分类</option>'];
    seen.forEach(function (s) {{
      opts.push('<option value="' + s + '">' + s + '</option>');
    }});
    ssel.innerHTML = opts.join('');
    ssel.value = seen.indexOf(keep) >= 0 ? keep : 'all';
  }}
  function apply() {{
    var issue = curIssue();
    if (!issue) return;
    var kws = (q.value || '').trim().toLowerCase().split(/\\s+/).filter(Boolean);
    var sec = ssel.value || 'all';
    var n = 0;
    Array.prototype.forEach.call(issue.querySelectorAll('.ncard'), function (c) {{
      var ok = (sec === 'all' || c.dataset.sec === sec)
        && kws.every(function (k) {{ return (c.dataset.text || '').indexOf(k) >= 0; }});
      c.hidden = !ok;
      if (ok) n += 1;
    }});
    if (cnt) cnt.textContent = n + ' 条';
  }}
  dsel.addEventListener('change', function () {{
    issues.forEach(function (x) {{ x.hidden = x.dataset.issue !== dsel.value; }});
    rebuildSections();
    apply();
  }});
  ssel.addEventListener('change', apply);
  q.addEventListener('input', apply);
  rebuildSections();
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
        + f"|news={len(news_items)}|news_issues={len(news['issues']) if news else 0}"
        + f"|news_latest={(latest_news['date'] if latest_news else '-')}"
        + f"|news_stale={int(bool(news and news.get('stale')))}|date={date}"
    )
    if news and news.get("stale"):
        print(f"WARN 资讯用本地缓存：{news.get('error')}")
    return out


def main():
    global GH_ROOT, NEWS_RSS, NEWS_CACHE_XML, NEWS_CACHE_JSON
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--outdir", default=HOME,
                    help="合集页与 arXiv/SCI/中文核心 三源产物所在目录（默认 %(default)s）")
    ap.add_argument("--gh-root", default=GH_ROOT,
                    help="GitHub 热门速览产物所在目录（默认 %(default)s）")
    ap.add_argument("--news-rss", default=NEWS_RSS, help="资讯 RSS 地址")
    ap.add_argument("--news-cache-xml", default=None,
                    help="资讯 RSS 缓存 XML 路径（默认 <outdir>/.work/news_juya.xml）")
    ap.add_argument("--news-cache-json", default=None,
                    help="资讯解析结果缓存 JSON 路径（默认 <outdir>/data/news-juya.json）")
    a = ap.parse_args()
    outdir = os.path.abspath(a.outdir)
    GH_ROOT = os.path.abspath(a.gh_root)
    SOURCES[3]["root"] = GH_ROOT
    NEWS_RSS = a.news_rss
    NEWS_CACHE_XML = os.path.abspath(a.news_cache_xml or os.path.join(outdir, ".work", "news_juya.xml"))
    NEWS_CACHE_JSON = os.path.abspath(a.news_cache_json or os.path.join(outdir, "data", "news-juya.json"))
    out = build(outdir, a.date)
    sys.exit(0 if out else 1)


if __name__ == "__main__":
    main()
