# -*- coding: utf-8 -*-
"""SCI 期刊周报：数据层。

来源目录：D:\\3.专业\\个人\\期刊文章\\SCI期刊目录_计算机科学_中科院2025_JCR2025.xlsx
抓取策略：
  1) Crossref 按 ISSN 拉「近 N 天」新上线条目（元数据齐全，但不含摘要）
  2) Semantic Scholar 批量接口按 DOI 补摘要（一次 500 个）
  3) 仍缺摘要的用 OpenAlex 单篇查一次兜底
  4) 仍然拿不到摘要的丢弃（与中文刊规则一致）
"""
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402

paths.load_dotenv()
BASE = paths.BASE
XLSX = paths.default_xlsx()

UA = "journal-digest/1.0 (mailto:jinpi@example.com)"
HEADERS = {"User-Agent": UA}
HEADERS_JSON = {"User-Agent": UA, "Content-Type": "application/json"}

# 期刊目录里登记的是 Print/eISSN，但 Crossref 只认 ISSN-L 时的映射。
# 例：J. Ind. Inf. Integr. 目录 2467-964X，Crossref/OpenAlex 的 ISSN-L 为 2452-414X。
CROSSREF_ISSN_ALIASES = {
    "2467-964X": "2452-414X",  # Journal of Industrial Information Integration
    "2543-1536": "2542-6605",  # Internet of Things (Elsevier)
    "2468-5925": "2352-8648",  # Digital Communications and Networks
}


def openalex_key():
    """每次现读，便于 --env 或运行时补配置后立刻生效。"""
    return os.environ.get("OPENALEX_KEY", "").strip()


# ---------------------------------------------------------------- 期刊目录
def load_journals(zones=(1, 2), xlsx=None):
    """读取目录，返回 [{name, issn, zone, if, top, oa, url, publisher}]。"""
    import openpyxl
    xlsx = xlsx or XLSX
    if not os.path.exists(xlsx):
        raise SystemExit(
            f"找不到期刊目录：{xlsx}\n"
            "请用 --xlsx 指定路径，或设置环境变量 SCI_XLSX。")
    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    out = []
    for r in ws.iter_rows(min_row=2, values_only=True):
        if not r or not r[1]:
            continue
        name = str(r[1]).strip()
        issn_raw = str(r[2] or "").strip()
        m = re.search(r"\d{4}-?\d{3}[\dXx]", issn_raw)
        if not m:
            continue
        issn = m.group(0).upper()
        if len(issn) == 8:
            issn = issn[:4] + "-" + issn[4:]
        z = str(r[6] or "")
        mz = re.match(r"(\d)区", z)
        zone = int(mz.group(1)) if mz else 0
        if zones and zone not in zones:
            continue
        out.append({
            "name": name,
            "issn": issn,
            "zone": zone,
            "zone_text": z,
            "impact": str(r[3] or ""),
            "top": str(r[7] or "") == "是",
            "oa": str(r[9] or "") == "是",
            "url": str(r[11] or ""),
            "publisher": str(r[12] or ""),
        })
    wb.close()
    return out


# ---------------------------------------------------------------- Crossref
def _openalex_inverted_abstract(inv):
    """把 OpenAlex 的 abstract_inverted_index 还原成纯文本摘要。"""
    if not inv:
        return ""
    pos = {}
    for word, idxs in inv.items():
        for i in idxs:
            pos[i] = word
    return re.sub(r"\s+", " ", " ".join(pos[i] for i in sorted(pos))).strip()


def openalex_new(issn, since, per_journal=10, timeout=30):
    """Crossref 没收录该 ISSN 时，用 OpenAlex 按来源 ISSN 查近期论文。

    返回与 crossref_new 一致的 (items, err) 结构，由 _crossref_item 继续解析。
    OpenAlex 免费层不支持 from_created_date（403），因此按出版日期过滤；
    无新条目时返回 ([], None)，表示「本期无新文章」而非抓取失败。
    """
    q = urllib.parse.urlencode({
        "filter": f"primary_location.source.issn:{issn},from_publication_date:{since},type:article",
        "sort": "publication_date:desc",
        "per-page": str(max(20, per_journal * 2)),
        "mailto": "jinpi@example.com",
    })
    url = f"https://api.openalex.org/works?{q}"
    key = openalex_key()
    if key:
        url += f"&api_key={key}"
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read())
            items = []
            for w in data.get("results", []):
                doi = (w.get("doi") or "").strip()
                title = (w.get("title") or "").strip()
                if not doi or not title:
                    continue
                date = w.get("publication_date") or ""
                dp = [[int(x) for x in date.split("-")]] if date else [[]]
                src = (w.get("primary_location") or {}).get("source") or {}
                items.append({
                    "DOI": doi.rsplit("/", 1)[-1],
                    "title": [title],
                    "type": "journal-article",
                    "created": {"date-parts": dp},
                    "published": {"date-parts": dp},
                    "container-title": [src.get("display_name", "")],
                    "author": [
                        {"given": (a.get("author") or {}).get("given_name", ""),
                         "family": (a.get("author") or {}).get("family_name", "")}
                        for a in (w.get("authorships") or [])[:12]
                    ],
                    "abstract": _openalex_inverted_abstract(w.get("abstract_inverted_index")),
                })
            return items, None
        except urllib.error.HTTPError as e:
            err = f"OpenAlexHTTP{e.code}"
            if e.code not in (429, 500, 502, 503, 504):
                break
            time.sleep(2 ** attempt + random.uniform(0, 1.5))
        except Exception as e:
            err = type(e).__name__
            time.sleep(2 ** attempt + random.uniform(0, 1.5))
    return [], err or "OpenAlex未知错误"


def crossref_new(issn, since, per_journal=10, timeout=30):
    """取该 ISSN 在 since 之后创建的条目。

    返回 (items, err)：err 为 None 表示成功（items 可能为空，表示该刊确实
    没有新文章）；err 非空表示请求本身失败（限流/网络/服务端错误）。

    早期版本在捕获异常后直接 return []，把「请求失败」和「该刊确实无新文章」
    混为一谈——限流时该刊会被永久误判为无新文章，且因为不再重试而永久漏收。
    这里必须把两者区分开，让 collect() 有机会重试并如实上报失败。
    """
    crossref_issn = CROSSREF_ISSN_ALIASES.get(issn, issn)
    url = (f"https://api.crossref.org/journals/{crossref_issn}/works"
           f"?filter=from-created-date:{since}"
           f"&rows={max(20, per_journal * 2)}&sort=created&order=desc"
           f"&select=DOI,title,author,created,published,container-title,abstract,type")
    last_err = None
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read())
            return data.get("message", {}).get("items", []), None
        except urllib.error.HTTPError as e:
            if e.code == 404:
                # Crossref 只认 ISSN-L；别名也 404 说明该刊根本不在 Crossref。
                # 改用 OpenAlex 按 ISSN 查，避免把「换库可查」误报成抓取失败。
                if crossref_issn != issn:
                    return openalex_new(crossref_issn, since, per_journal, timeout)
                return openalex_new(issn, since, per_journal, timeout)
            last_err = f"HTTP{e.code}"
            # 429/5xx 属可恢复错误，退避重试；指数退避 + 抖动，避免同步重试再撞限流
            time.sleep(min(20, 2 ** attempt) + random.uniform(0, 1.5))
        except Exception as e:
            last_err = type(e).__name__
            time.sleep(min(20, 2 ** attempt) + random.uniform(0, 1.5))
    return [], last_err or "未知错误"


def _crossref_item(it, jr):
    title = (it.get("title") or [""])[0].strip()
    if not title:
        return None
    if (it.get("type") or "").lower() not in ("journal-article", ""):
        return None
    doi = (it.get("DOI") or "").strip()
    if not doi:
        return None
    authors = []
    for a in it.get("author") or []:
        nm = " ".join(x for x in [a.get("given"), a.get("family")] if x).strip()
        if nm:
            authors.append(nm)
    pub = it.get("published") or it.get("created") or {}
    date_parts = (pub.get("date-parts") or [[None]])[0]
    date = "-".join(f"{p:02d}" if i else str(p)
                    for i, p in enumerate(date_parts) if p) if date_parts else ""
    return {
        "journal": jr["name"],
        "issn": jr["issn"],
        "zone": jr["zone"],
        "zone_text": jr["zone_text"],
        "impact": jr["impact"],
        "top": jr["top"],
        "title": re.sub(r"\s+", " ", title),
        "abstract": _clean_abstract(it.get("abstract") or ""),
        "authors": ", ".join(authors[:8]) + (" 等" if len(authors) > 8 else ""),
        "affiliation": "",
        "link": f"https://doi.org/{doi}",
        "doi": doi.lower(),
        "date": date,
        "issue": date,
        "issue_kind": "regular",
    }


def _clean_abstract(raw):
    if not raw:
        return ""
    s = re.sub(r"<[^>]+>", " ", raw)
    s = (s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
          .replace("&quot;", '"').replace("&apos;", "'").replace("&nbsp;", " "))
    s = re.sub(r"^\s*(Abstract|ABSTRACT)[:：]?\s*", "", s)
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------- 摘要补全
def s2_batch_abstracts(dois, chunk=200):
    """Semantic Scholar 批量取摘要。"""
    got = {}
    for i in range(0, len(dois), chunk):
        part = dois[i:i + chunk]
        body = json.dumps({"ids": ["DOI:" + d for d in part]}).encode()
        for attempt in range(3):
            try:
                req = urllib.request.Request(
                    "https://api.semanticscholar.org/graph/v1/paper/batch"
                    "?fields=abstract,title",
                    data=body, headers=HEADERS_JSON)
                with urllib.request.urlopen(req, timeout=90) as resp:
                    arr = json.loads(resp.read())
                for d, rec in zip(part, arr):
                    if rec and rec.get("abstract"):
                        got[d] = re.sub(r"\s+", " ", rec["abstract"]).strip()
                break
            except Exception:
                if attempt == 2:
                    break
                time.sleep(3 * (attempt + 1))
        time.sleep(1.2)   # 未鉴权接口限速较严
    return got


def openalex_abstract(doi, timeout=25):
    url = f"https://api.openalex.org/works/doi:{doi}?mailto=jinpi@example.com"
    key = openalex_key()
    if key:
        url += f"&api_key={key}"
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                d = json.loads(resp.read())
            inv = d.get("abstract_inverted_index")
            if not inv:
                return ""
            pos = {}
            for word, idxs in inv.items():
                for p in idxs:
                    pos[p] = word
            return re.sub(r"\s+", " ", " ".join(pos[i] for i in sorted(pos))).strip()
        except Exception:
            if attempt == 1:
                return ""
            time.sleep(1.5)
    return ""


def fill_abstracts(papers):
    """补齐摘要：S2 批量 → OpenAlex 单篇 → 丢弃无摘要。"""
    need = [p for p in papers if not p["abstract"]]
    if need:
        got = s2_batch_abstracts([p["doi"] for p in need])
        for p in need:
            if p["doi"] in got:
                p["abstract"] = got[p["doi"]]
        still = [p for p in need if not p["abstract"]]
        print(f"  S2 补回 {len(need) - len(still)}/{len(need)} 篇")
        if still:
            fixed = 0
            with ThreadPoolExecutor(max_workers=16) as pool:
                futs = {pool.submit(openalex_abstract, p["doi"]): p for p in still}
                for f in as_completed(futs):
                    p = futs[f]
                    a = f.result()
                    if a:
                        p["abstract"] = a
                        fixed += 1
            print(f"  OpenAlex 再补 {fixed}/{len(still)} 篇")
    return [p for p in papers if p["abstract"]]


# ---------------------------------------------------------------- 汇总
def collect(journals, days=7, per_journal=10, workers=12):
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    print(f"  Crossref 抓取：{len(journals)} 本刊，since={since}")
    papers, empty = [], []
    failed = {}          # 刊名 -> 失败原因（限流/网络/404），供如实上报
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(crossref_new, j["issn"], since, per_journal): j
                for j in journals}
        results = {}
        for f in as_completed(futs):
            j = futs[f]
            items, err = f.result()
            results[j["name"]] = (items, err)
            done += 1
            if done % 20 == 0:
                print(f"    进度 {done}/{len(journals)}")

    # 一轮失败（多为 429 限流）的刊重试一次：限流是暂时的，不该被当成「无新文章」
    retry = [(n, r[1]) for n, r in results.items() if r[1] and r[1] != "HTTP404"]
    if retry:
        print(f"  首轮失败 {len(retry)} 本（多为限流），重试一次…")
        jmap = {j["name"]: j for j in journals}

        def _retry(item):
            n, err = item
            j = jmap[n]
            time.sleep(random.uniform(1.0, 3.0))
            items, err2 = crossref_new(j["issn"], since, per_journal)
            return n, items, err2

        with ThreadPoolExecutor(max_workers=4) as pool:
            for n, items, err2 in pool.map(_retry, retry):
                results[n] = (items, err2)

    for j in journals:
        items, err = results.get(j["name"], (None, "无结果"))
        if err:
            failed[j["name"]] = err
            empty.append(j["name"])
            continue
        cnt = 0
        for it in items or []:
            p = _crossref_item(it, j)
            if not p:
                continue
            papers.append(p)
            cnt += 1
            if cnt >= per_journal:
                break
        if not cnt:
            empty.append(j["name"])
    # DOI 去重
    seen, uniq = set(), []
    for p in papers:
        if p["doi"] in seen:
            continue
        seen.add(p["doi"])
        uniq.append(p)
    print(f"  Crossref 共 {len(uniq)} 篇（{len(empty)} 本刊本期无新文章"
          f"{'，其中抓取失败 ' + str(len(failed)) + ' 本' if failed else ''}）")
    return uniq, empty, failed
