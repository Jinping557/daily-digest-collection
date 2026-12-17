# -*- coding: utf-8 -*-
"""
期刊速览流水线（参照 daily-arXiv-ai-enhanced 的设计思路）
1. 抓取万方 RSS
2. AI 精读提炼：一句话结论 + 问题/方法/结果三行 + 主题标签 + 评分
3. 输出 digest.json（供网页渲染与增量复用）+ Markdown 报告

用法:
  python journal_digest.py                 # 全量
  python journal_digest.py --limit 12      # 调试：每个期刊最多取 N 篇
  python journal_digest.py --no-ai         # 跳过 AI，仅规则提炼（离线兜底）
  python journal_digest.py --date 2026-11-16
"""
import os
import sys
import json
import re
import time
import argparse
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from glob import glob

from affiliation import clean_affiliation

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import paths  # noqa: E402
import tag_vocab  # noqa: E402

paths.load_dotenv()

JOURNALS = [
    ("计算机学报", "jsjxb", "https://apps.wanfangdata.com.cn/perios/rss/jsjxb"),
    ("软件学报", "rjxb", "https://apps.wanfangdata.com.cn/perios/rss/rjxb"),
    ("计算机研究与发展", "jsjyjyfz", "https://apps.wanfangdata.com.cn/perios/rss/jsjyjyfz"),
    ("自动化学报", "zdhxb", "https://apps.wanfangdata.com.cn/perios/rss/zdhxb"),
    ("计算机科学与探索", "jsjkxyts", "https://apps.wanfangdata.com.cn/perios/rss/jsjkxyts"),
    ("计算机应用", "jsjyy", "https://apps.wanfangdata.com.cn/perios/rss/jsjyy"),
    ("计算机科学", "jsjkx", "https://apps.wanfangdata.com.cn/perios/rss/jsjkx"),
    ("计算机工程与应用", "jsjgcyyy", "https://apps.wanfangdata.com.cn/perios/rss/jsjgcyyy"),
    ("计算机工程", "jsjgc", "https://apps.wanfangdata.com.cn/perios/rss/jsjgc"),
    ("信息安全学报", "xxaqxb", "https://apps.wanfangdata.com.cn/perios/rss/xxaqxb"),
    # 注：原 zwxxzs 为无效代码（返回 HTML），中文信息学报正确代码为 zwxxxb
    ("中文信息学报", "zwxxxb", "https://apps.wanfangdata.com.cn/perios/rss/zwxxxb"),
]

# 关注方向（用于评分权重与兴趣高亮）
INTERESTS = [
    "大语言模型与智能体",
    "智慧文旅/知识图谱/推荐系统",
    "数据安全与隐私",
    "系统体系结构与网络",
]

TAG_VOCAB = list(tag_vocab.BASE)

# ---------------------------------------------------------------- 配置（.env 优先）
def _load_dotenv(path):
    """极简 .env 读取：KEY=VALUE，忽略注释；不覆盖已存在的环境变量。"""
    if not os.path.exists(path):
        return
    try:
        with open(path, encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    except Exception as e:
        print(f"  ! 读取 .env 失败：{e}")


# .env 已由上面的 paths.load_dotenv() 按多位置优先级读取

LLM_BASE_URL = os.environ.get("DIGEST_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
LLM_MODEL = os.environ.get("DIGEST_MODEL", "deepseek-flash")
LLM_API_KEY = os.environ.get("DIGEST_API_KEY", "")
LLM_MAX_TOKENS = int(os.environ.get("DIGEST_MAX_TOKENS", "4000"))
# 思考模式："" 用服务商默认；"disabled" 关闭（抽取式任务更省）；"enabled" 开启
LLM_THINKING = os.environ.get("DIGEST_THINKING", "").strip().lower()
LLM_REASONING_EFFORT = os.environ.get("DIGEST_REASONING_EFFORT", "").strip().lower()

PER_CALL = int(os.environ.get("DIGEST_BATCH", "6"))   # 每次请求处理的论文数
WORKERS = int(os.environ.get("DIGEST_WORKERS", "4"))  # 并发线程数

# 非论文条目（投稿指南、征稿启事等），抓取时剔除
# 注：「投稿须知」等变体同样需要剔除——正式期目录里会混入投稿须知条目
JUNK_PATTERN = re.compile(
    r"投稿指南|投稿须知|投稿要求|征稿|征文|启事|编委会|编者按|更正|致歉|声明|广告|目录|封面|招聘|会议通知|征订单|订阅"
)


# ---------------------------------------------------------------- 跨期去重
DATA_DIR = paths.default_data_dir()
SEEN_PATH = os.path.join(DATA_DIR, "seen.json")


def normalize_title(t):
    """标题归一化：去空格与标点，便于跨期比对。"""
    t = re.sub(r"[\s\u3000]+", "", t or "")
    t = re.sub(r"[^\w\u4e00-\u9fff]+", "", t)
    return t.lower()


def load_seen():
    if not os.path.exists(SEEN_PATH):
        return {}
    try:
        with open(SEEN_PATH, encoding="utf-8") as f:
            return json.load(f).get("papers", {})
    except Exception:
        return {}


def save_seen(seen):
    os.makedirs(os.path.dirname(SEEN_PATH), exist_ok=True)
    with open(SEEN_PATH, "w", encoding="utf-8") as f:
        json.dump({"updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
                   "count": len(seen), "papers": seen},
                  f, ensure_ascii=False, indent=0)


def seed_seen_from_history(roots=None):
    """从历史 digest.json 与旧版 Markdown 报告回填索引。

    同时扫描去重索引目录与输出目录：换机器时把这两个目录一起带走即可续接历史。
    """
    roots = roots or [DATA_DIR, paths.default_outdir()]
    seen = {}

    def put(title, date, journal=""):
        k = normalize_title(title)
        if not k:
            return
        cur = seen.get(k)
        if cur is None:
            seen[k] = {"first": date, "last": date, "title": title, "journal": journal}
        else:
            # first 取最早、last 取最晚，保证同日重跑不被误判为重复
            if date < cur["first"]:
                cur["first"] = date
            if date > cur["last"]:
                cur["last"] = date
            if journal and not cur.get("journal"):
                cur["journal"] = journal

    for root in roots:
        for d in sorted(glob(os.path.join(root, "data", "*"))):
            f = os.path.join(d, "digest.json")
            date = os.path.basename(d)
            if not os.path.isfile(f) or not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
                continue
            try:
                with open(f, encoding="utf-8") as fh:
                    dig = json.load(fh)
            except Exception:
                continue
            for p in dig.get("papers", []):
                put(p.get("title", ""), date, p.get("journal", ""))

        for path in sorted(glob(os.path.join(root, "期刊周报_*.md"))):
            m = re.search(r"(\d{4}-\d{2}-\d{2})", os.path.basename(path))
            if not m:
                continue
            date = m.group(1)
            try:
                with open(path, encoding="utf-8") as fh:
                    for line in fh:
                        s = line.strip()
                        mm = re.match(r"^\d+\.\s+\*\*(.+?)\*\*\s*$", s)
                        if mm:
                            put(mm.group(1).strip(), date)
                        mm2 = re.match(r"^\|\s*[\d.—]+\s*\|\s*\[(.+?)\]\(.*?\)\s*\|", s)
                        if mm2:
                            put(mm2.group(1).strip(), date)
            except Exception:
                continue
    return seen


def split_repeats(papers, run_date, include_seen=False, roots=None):
    """把本期论文拆成『新增』与『此前已推送』。同日重跑不视为重复。"""
    if include_seen:
        return papers, []
    seen = load_seen()
    if not seen:
        seen = seed_seen_from_history(roots)
        save_seen(seen)
        print(f"  去重索引初始化完成：{len(seen)} 条历史标题")
    new, repeat = [], []
    for p in papers:
        rec = seen.get(normalize_title(p["title"]))
        if rec is None:
            new.append(p)
            continue
        last = rec.get("last") or rec.get("date") or ""
        first = rec.get("first") or last
        # 仅当「最近一次推送」早于本次日期才算往期重复；同日重跑不算
        if last and last < run_date:
            p["first_seen"] = first
            p["last_seen"] = last
            repeat.append(p)
        else:
            new.append(p)
    return new, repeat


def remember(papers, run_date):
    """把本期推送的论文记入索引（保留最初的日期）。"""
    seen = load_seen()
    changed = 0
    for p in papers:
        k = normalize_title(p["title"])
        if not k:
            continue
        cur = seen.get(k)
        if cur is None:
            seen[k] = {"first": run_date, "last": run_date,
                       "title": p["title"], "journal": p["journal"]}
            changed += 1
        elif cur.get("last") != run_date:
            cur["last"] = run_date
            cur.setdefault("first", run_date)
            cur.setdefault("title", p["title"])
            cur.setdefault("journal", p["journal"])
            changed += 1
    if changed:
        save_seen(seen)
    return changed


# ---------------------------------------------------------------- 抓取
def clean_html(raw):
    if not raw:
        return ""
    text = re.sub(r"<[^>]+>", "", raw)
    for a, b in (("&nbsp;", " "), ("&lt;", "<"), ("&gt;", ">"),
                 ("&amp;", "&"), ("&quot;", '"'), ("&apos;", "'")):
        text = text.replace(a, b)
    return re.sub(r"\s+", " ", text).strip()


def extract_issue(link, code):
    if not link:
        return "", ""
    # 网络首发：code_YYYY-NNNNN（内部编号，无明确日期）
    m = re.search(r"/periodical/" + re.escape(code) + r"_(\d{4})-\d+", link)
    if m:
        return f"{m.group(1)}年网络首发", "online"
    # 在线优先：code + YYYYMMDD + 序号
    m = re.search(r"/periodical/" + re.escape(code) + r"(\d{4})(\d{2})(\d{2})\d{2,}", link)
    if m:
        return f"{m.group(1)}年{int(m.group(2))}月{int(m.group(3))}日在线优先", "online"
    # 常规期次：code + YYYY + 期号(2位) + 文章序号
    m = re.search(r"/periodical/" + re.escape(code) + r"(\d{4})(\d{2})\d{3,}", link)
    if m:
        return f"{m.group(1)}年第{int(m.group(2))}期", "regular"
    return "", ""



# 该刊 RSS 只返回网络首发（无摘要），改为抓「正式出版」的当期目录
FORMAL_JOURNALS = {
    "计算机工程与应用": {"max_seq": 60},
}


def fetch_formal(name, code, limit):
    """抓取该刊最新正式期的文章（含摘要）。失败返回空列表，由调用方回退 RSS。"""
    try:
        import formal_issue
        year = datetime.now().year
        cfg = FORMAL_JOURNALS.get(name, {})
        issue = formal_issue.find_latest_issue(code, year,
                                               start_issue=cfg.get("start_issue"))
        if not issue:
            return []
        arts = formal_issue.fetch_issue(code, year, issue,
                                        max_seq=cfg.get("max_seq", 60))
    except Exception as e:
        print(f"  ! {name} 正式期抓取失败（{type(e).__name__}），回退 RSS")
        return []
    out = []
    for a in arts:
        if JUNK_PATTERN.search(a["title"]):
            continue
        out.append({
            "journal": name,
            "code": code,
            "title": a["title"],
            "abstract": a["abstract"],
            "link": a["link"],
            "issue": f"{year}年第{issue}期",
            "issue_kind": "regular",
            "pubdate": "",
            "authors": a.get("authors", ""),
            "affiliation": clean_affiliation(a.get("affiliation", "")),
            "source": "formal",
        })
    if out:
        print(f"  [{name}] 正式出版 {year}年第{issue}期，{len(out)} 篇")
    # 无摘要的不收录
    # 注意：这里不按 limit 截断。正式期目录是「整期」语义，
    # 截断会让该期排在 limit 之后的文章永远无法推送（下一期发布后又整体跳期）。
    return with_abstract(out, name)


def with_abstract(items, name="", verbose=True):
    """过滤掉没有摘要的条目（无摘要无法提炼，也不值得推送）。"""
    kept = [p for p in items if (p.get("abstract") or "").strip()]
    dropped = len(items) - len(kept)
    if dropped and name and verbose:
        print(f"  [{name}] 跳过无摘要 {dropped} 篇")
    return kept


def fetch_rss(name, code, url):
    """抓 RSS 原始条目（不截断、不过滤），返回 (items, err)。"""
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        with urllib.request.urlopen(req, timeout=40) as resp:
            content = resp.read()
        if content.startswith(b"\xef\xbb\xbf"):
            content = content[3:]
        root = ET.fromstring(content)
        items = []
        for node in root.findall(".//item"):
            title = abstract = link = pub = ""
            for child in node:
                tag = child.tag.lower()
                if tag == "title":
                    title = child.text or ""
                elif tag == "description":
                    abstract = child.text or ""
                elif tag in ("link", "guid") and not link:
                    link = child.text or ""
                elif tag == "pubdate":
                    pub = child.text or ""
            title = clean_html(title)
            if not title or title == name:
                continue
            if JUNK_PATTERN.search(title):
                continue
            abstract = clean_html(abstract)
            issue, kind = extract_issue(link, code)
            items.append({
                "journal": name,
                "code": code,
                "title": title,
                "abstract": abstract,
                "link": link,
                "issue": issue,
                "issue_kind": kind,
                "pubdate": pub,
            })
        return items, ""
    except Exception as e:
        return [], f"{type(e).__name__}: {e}"


def fetch_one(name, code, url, limit):
    """抓一本刊：必要时补抓「正式出版」当期。"""
    items, err = fetch_rss(name, code, url)
    kept = with_abstract(items, name, verbose=False) if items else []

    forced = name in FORMAL_JOURNALS
    # 未去重前若整期都是网络首发（或一条可用摘要都没有），改抓正式出版
    all_online = bool(items) and all(i.get("issue_kind") == "online" for i in items)
    # 摘要覆盖率过低也说明 RSS 拿不到可用内容（多为网络首发条目无摘要），
    # 此时正式期目录是唯一能拿到摘要的来源，必须回退过去，否则整刊基本推不出去。
    coverage = (len(kept) / len(items)) if items else 0.0
    low_coverage = bool(items) and coverage < 0.5
    reason = ("预设" if forced else
              ("全为网络首发" if all_online else
               ("RSS 摘要覆盖率过低" if low_coverage else
                ("RSS 无可用条目" if not kept else ""))))
    if forced or all_online or low_coverage or (items and not kept):
        formal = fetch_formal(name, code, limit)
        if formal:
            if not forced:
                print(f"  [{name}] {reason}，已改抓正式出版")
            # 与 RSS 可用条目合并去重，两条来源互补，避免漏推
            merged = list(formal)
            seen_t = {normalize_title(p["title"]) for p in merged}
            for p in kept:
                k = normalize_title(p["title"])
                if k not in seen_t:
                    merged.append(p)
                    seen_t.add(k)
            return merged, ""
        if not kept and items:
            print(f"  [{name}] {reason}，正式期亦无结果，回退 RSS")

    if not kept and items:
        print(f"  [{name}] 跳过无摘要 {len(items)} 篇")
    return kept[:limit], err


def enrich_authors(papers, workers=6):
    """按文章 ID 取详情页，补齐作者与作者单位（RSS 不提供这两项）。"""
    need = [p for p in papers if not (p.get("authors") or "").strip()]
    if not need:
        return 0
    try:
        import formal_issue
    except Exception:
        return 0

    def work(p):
        pid = (p.get("link") or "").rstrip("/").split("/")[-1]
        if not pid:
            return
        m = formal_issue.fetch_meta(pid)
        if m:
            if m.get("authors"):
                p["authors"] = m["authors"]
            if m.get("affiliation"):
                p["affiliation"] = clean_affiliation(m["affiliation"])

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(work, need))
    got = sum(1 for p in need if (p.get("authors") or "").strip())
    print(f"  作者信息补齐 {got}/{len(need)} 篇")
    return got


def fetch_all(limit):
    papers, failures = [], {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(fetch_one, n, c, u, limit): n for n, c, u in JOURNALS}
        for fut in as_completed(futures):
            name = futures[fut]
            items, err = fut.result()
            if err:
                failures[name] = err
            papers.extend(items)
            print(f"  [{name}] {len(items)} 篇" + (f"  ERR {err}" if err else ""))

    order = {n: i for i, (n, _, _) in enumerate(JOURNALS)}
    papers.sort(key=lambda p: order[p["journal"]])
    # 标题去重（保留首次出现）
    seen, uniq = set(), []
    for p in papers:
        key = re.sub(r"[\s　]+", "", p["title"]).lower()
        if key in seen:
            continue
        seen.add(key)
        uniq.append(p)
    return uniq, failures


# ---------------------------------------------------------------- AI 提炼
PROMPT_HEAD = """你是计算机领域的资深审稿人。请为下面每篇论文写一张"速读卡片"，目标是读者只看这几行就能判断是否值得读原文。只输出 JSON 数组，不要解释文字、不要 markdown 代码块。

铁律（违反即视为无效）：
1. one 禁止复述标题，禁止"提出X，提升Y"句式。必须写出该文独特做法（具体机制名/关键技术选择）以及它实际换来什么，让人觉得"这跟别的文章不一样"。
2. result 必须写成**不看原文也能看懂**的句子：说清「哪个指标 + 在什么数据集/场景 + 升还是降 + 数值 + 单位」。
   - 反面（禁止）：DUO+3.5/2.2pp；URPC+2.5/3.4pp；5.8M/11.7G —— 只有缩写和数字堆叠，读者无法理解。
   - 正面：在两个水下数据集上，检测精度分别提升 3.5 和 2.2 个百分点，模型仅 5.8M 参数、11.7G 计算量。
   - 正面：准确率平均提升 8.1%，顽固率平均降低 6.8%。
   - 多组结果只详写最关键的两组，其余用"等"概括；没有数字时写"未给量化结果"。
   - result 里必须出现中文说明词（如"准确率""时延""参数量""百分点"），不能只剩英文缩写与数字。
3. method 至少包含一个具体技术名词（模型名/算法名/框架名/关键结构），禁止"构建框架""优化策略""提出方法"这类空壳。
4. reason 要说清为什么值得读、或为什么降权，禁止"方法创新""效果显著""系统性强""有一定价值"等套话。
5. tags 必须能从摘要内容直接判定，禁止凭标题联想。优先归入最贴近的既有标签，例如：点云/图像分割/超分辨率/目标检测/图像分类→计算机视觉；粒子群/差分进化/多目标规划→多目标优化；设备或工业状态监测→故障诊断；心电/脑电/影像辅助诊断→医学影像；只有确实无法归类时才用"其他"。
6. score 校准：6.0=常规增量改进；7.0=有明确新点且验证充分；8.0=新问题或新范式、实验扎实；9.0 及以上极少给。综述类上限 7.0，纯工程调优/应用类上限 6.5，摘要信息不足的不超过 5.0。同批内要拉开区分度，平均分落在 6.5-7.2。
7. 与关注方向的贴合度会体现在分数里：{interests}。

字段：i（序号）、one（≤45字）、problem（≤35字）、method（≤60字）、result（≤60字，须含中文指标说明）、tags（2-4个，只能从词表选）、score（数值）、reason（≤25字）。
标签词表：{tags}

输出示例：
[{{"i":1,"one":"...","problem":"...","method":"...","result":"...","tags":["大模型","安全"],"score":7.5,"reason":"..."}}]
"""

SURVEY_WORDS = ("综述", "研究进展", "进展与", "回顾", "述评", "现状与趋势")
CN_CHAR = re.compile(r"[\u4e00-\u9fff]")
NO_NUMBER = ("未给量化结果", "未提供量化", "摘要未给出", "无量化结果")


def result_ok(text):
    """结果须能被独立读懂：含中文指标说明，而不是只有缩写和数字。"""
    t = (text or "").strip()
    if not t:
        return False
    if any(p in t for p in NO_NUMBER):
        return True
    return len(CN_CHAR.findall(t)) >= 6


def build_prompt(batch, offset):
    parts = [PROMPT_HEAD.format(interests="、".join(INTERESTS), tags="、".join(TAG_VOCAB))]
    for k, p in enumerate(batch, 1):
        abs_text = p["abstract"] if p["abstract"] else "（该条 RSS 未提供摘要）"
        parts.append(f"\n【第{k}篇】\n标题：{p['title']}\n摘要：{abs_text[:1200]}")
    parts.append(f"\n共 {len(batch)} 篇，请输出长度为 {len(batch)} 的 JSON 数组，i 从 1 到 {len(batch)}。")
    return "\n".join(parts)


def call_llm(prompt, retries=3):
    """调用 OpenAI 兼容接口（DeepSeek / 智谱 / 其他），由 .env 配置。"""
    if not LLM_API_KEY:
        raise RuntimeError("DIGEST_API_KEY 未设置（请在 .env 中配置）")
    body = {
        "model": LLM_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.25,
        "max_tokens": LLM_MAX_TOKENS,
        "stream": False,
    }
    # 思考模式开关：本任务是抽取式改写，思考 token 会占掉绝大部分输出预算
    if LLM_THINKING in ("enabled", "disabled"):
        body["thinking"] = {"type": LLM_THINKING}
    if LLM_REASONING_EFFORT in ("low", "high", "max"):
        body["reasoning_effort"] = LLM_REASONING_EFFORT
    payload = json.dumps(body).encode("utf-8")
    url = LLM_BASE_URL + "/chat/completions"
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=payload, headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + LLM_API_KEY,
            })
            with urllib.request.urlopen(req, timeout=240) as resp:
                data = json.loads(resp.read())
            msg = data["choices"][0]["message"]
            content = msg.get("content") or ""
            # 部分推理模型会把正文放在 reasoning_content，content 为空时兜底
            if not content.strip() and msg.get("reasoning_content"):
                content = msg["reasoning_content"]
            return content
        except Exception as e:
            last = e
            time.sleep(2.0 * (attempt + 1))
    raise last


def parse_json_array(text):
    if not text:
        return None
    t = text.strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    start, end = t.find("["), t.rfind("]")
    if start == -1 or end == -1:
        return None
    frag = t[start:end + 1]
    try:
        return json.loads(frag)
    except Exception:
        frag = re.sub(r",\s*([\]}])", r"\1", frag)
        try:
            return json.loads(frag)
        except Exception:
            return None


FALLBACK_SPLIT = re.compile(r"[.。;；]")


def rule_fallback(p):
    """AI 不可用时的规则提炼：按语义断句抽取，而非硬截断。"""
    ab = p["abstract"]
    if not ab:
        return {
            "one": p["title"], "problem": "", "method": "", "result": "",
            "tags": ["其他"], "score": 0, "reason": "RSS 未提供摘要",
            "ai": False,
        }
    sents = [s.strip() for s in FALLBACK_SPLIT.split(ab) if len(s.strip()) > 8]
    method = ""
    for s in sents:
        if any(k in s for k in ("提出", "设计", "构建", "实现", "引入", "采用", "本文")):
            method = s
            break
    if not method and sents:
        method = sents[0]
    result = sents[-1] if len(sents) > 1 else ""
    problem = sents[0] if sents else ""
    return {
        "one": (method or p["title"])[:60],
        "problem": problem[:40],
        "method": method[:70],
        "result": result[:45],
        "tags": ["其他"],
        "score": 0,
        "reason": "规则提炼（AI 未参与）",
        "ai": False,
    }


def enrich_batch(batch, offset, use_ai):
    if not use_ai:
        return [rule_fallback(p) for p in batch]
    try:
        raw = call_llm(build_prompt(batch, offset))
        arr = parse_json_array(raw)
        if not arr:
            raise ValueError("JSON 解析失败")
        by_i = {}
        for obj in arr:
            try:
                by_i[int(obj.get("i"))] = obj
            except Exception:
                continue
        out = []
        missing = []            # 记录没拿到结果的篇目位置，稍后单独补提炼
        for k, p in enumerate(batch, 1):
            obj = by_i.get(k)
            if not obj or not obj.get("one"):
                out.append(None)
                missing.append(k - 1)
                continue
            tags = [t for t in (obj.get("tags") or []) if t in TAG_VOCAB][:4] or ["其他"]
            try:
                score = float(obj.get("score", 0))
            except Exception:
                score = 0.0
            score = max(0.0, min(10.0, score))
            # 硬约束：综述类上限 7.0
            if any(w in p["title"] for w in SURVEY_WORDS):
                score = min(score, 7.0)
            res_text = str(obj.get("result", ""))[:120]
            # result 若只有缩写与数字、没有中文说明，视为不合格，稍后单独重提炼
            if len(batch) > 1 and not result_ok(res_text):
                out.append(None)
                missing.append(k - 1)
                continue
            out.append({
                "one": str(obj.get("one", ""))[:90],
                "problem": str(obj.get("problem", ""))[:80],
                "method": str(obj.get("method", ""))[:120],
                "result": res_text,
                "tags": tags,
                "score": round(score, 1),
                "reason": str(obj.get("reason", ""))[:60],
                "ai": True,
            })

        # 补齐未返回结果的篇目：单独重试，仍失败才降级
        if missing:
            print(f"    ~ offset {offset} 有 {len(missing)} 篇未解析，单独补提炼")
            for idx in missing:
                single = enrich_batch([batch[idx]], offset + idx, use_ai)
                out[idx] = single[0]
        return out
    except Exception as e:
        # 推理模型可能因输出预算被推理占用而截断，二分重试而非整批丢弃
        if len(batch) > 1:
            mid = len(batch) // 2
            print(f"    ! offset {offset} {type(e).__name__}，拆为 {mid}+{len(batch)-mid} 重试")
            return (enrich_batch(batch[:mid], offset, use_ai) +
                    enrich_batch(batch[mid:], offset + mid, use_ai))
        print(f"    ! offset {offset} 单篇失败（{type(e).__name__}），降级规则提炼")
        return [rule_fallback(p) for p in batch]


def compact_issue_text(regular, online):
    """把多种期次/在线优先日期压缩成一行可读文本。"""
    parts = sorted(regular)
    months = set()
    netfirst = set()
    for s in online:
        m = re.match(r"(\d{4})年(\d+)月(\d+)日在线优先", s)
        if m:
            months.add((int(m.group(1)), int(m.group(2))))
        elif "网络首发" in s:
            netfirst.add(s)
    if months:
        years = sorted({y for y, _ in months})
        if len(years) == 1:
            ms = sorted({mo for _, mo in months})
            if len(ms) == 1:
                parts.append(f"{years[0]}年{ms[0]}月在线优先")
            else:
                parts.append(f"{years[0]}年{ms[0]}-{ms[-1]}月在线优先")
        else:
            parts.append("在线优先")
    parts.extend(sorted(netfirst))
    return "、".join(parts) if parts else "—"


# ---------------------------------------------------------------- 主流程
def resolve_reader(arg, stage, has_key, no_ai=False):
    """确定精读方式：api=调用大模型接口，model=由当前对话模型精读（两阶段）。

    优先级：--no-ai > 命令行 --reader > 交互询问 > 有无 Key 自动判断。
    stage 显式指定 export/merge 时只能是 model。
    """
    if no_ai:
        return "none"          # 规则提炼，不涉及任何模型
    if arg:
        reader = arg
    elif stage != "all":
        reader = "model"
    else:
        if not sys.stdin.isatty():
            reader = "api" if has_key else "model"
        else:
            print("\n  选择精读方式：")
            print("    1) api    —— 调用大模型接口提炼（需要已配置 DIGEST_API_KEY）")
            print("    2) model  —— 由当前对话模型精读（无需 Key，分两阶段交接）")
            while True:
                try:
                    ans = input("  请输入 1 或 2 [2]: ").strip()
                except (EOFError, KeyboardInterrupt):
                    ans = ""
                if ans in ("", "2", "model"):
                    reader = "model"
                    break
                if ans in ("1", "api"):
                    reader = "api"
                    break
                print("  无效输入，请输入 1 或 2。")
    if stage in ("export", "merge"):
        reader = "model"
    return reader


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--no-ai", action="store_true")
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    ap.add_argument("--include-seen", action="store_true",
                    help="不做过往期次去重，全部重新推送")
    ap.add_argument("--outdir", default="", help="网页与 digest 输出目录，默认当前工作目录")
    ap.add_argument("--data-dir", default="", help="去重索引目录，默认 ~/.journal-digest")
    ap.add_argument("--reader", choices=["api", "model"], default="",
                    help="精读方式：api=调用大模型接口；model=由当前对话模型精读（两阶段）")
    ap.add_argument("--stage", choices=["all", "export", "merge"], default="all",
                    help="model 模式的阶段：all=自动判断；export=只导任务包；merge=只合并结果")
    ap.add_argument("--batch-size", type=int, default=16, help="model 模式每片论文数")
    args = ap.parse_args()
    use_ai = not args.no_ai

    global DATA_DIR, SEEN_PATH
    DATA_DIR = (os.path.abspath(os.path.expanduser(args.data_dir))
                if args.data_dir else paths.default_data_dir())
    SEEN_PATH = os.path.join(DATA_DIR, "seen.json")
    outdir = (os.path.abspath(os.path.expanduser(args.outdir))
              if args.outdir else paths.default_outdir())
    os.makedirs(outdir, exist_ok=True)
    print(f"  配置来源：{paths.find_dotenv() or '（未找到 .env，使用环境变量或默认值）'}")

    # ---- 精读方式：--no-ai > 命令行指定 > 交互询问 > 依据 Key 自动判断 ----
    reader = resolve_reader(args.reader, args.stage, bool(LLM_API_KEY), args.no_ai)
    print(f"  精读方式：{reader}" if reader != "none" else "  精读方式：规则提炼（--no-ai）")

    # ---- model 模式的 merge 阶段：读回 Agent 写好的卡片并渲染，不重新抓取 ----
    if reader == "model" and args.stage == "merge":
        import model_reader
        from render_html import render_html
        digest, hit, missing = model_reader.merge(outdir, args.date)
        if missing:
            print(f"[merge] ✗ 缺少 {len(missing)} 个结果文件：{missing}")
            print("  请先完成这些分片，再执行 merge。")
            print("STAT|papers=0|ai=0|repeats=0|date=%s|stage=merge_failed" % args.date)
            sys.exit(3)
        papers = digest["papers"]
        journal_issues = {}
        for name, code, url in JOURNALS:
            js = [p for p in papers if p["journal"] == name]
            regular = sorted({p["issue"] for p in js if p.get("issue_kind") == "regular"})
            online = sorted({p["issue"] for p in js if p.get("issue_kind") == "online"})
            journal_issues[name] = {
                "count": len(js), "issues": regular, "online": online,
                "issue_text": compact_issue_text(regular, online),
                "failed": "", "no_abstract": bool(js) and all(not p.get("abstract") for p in js),
            }
        digest["journal_meta"] = journal_issues
        digest["model"] = "当前模型精读"
        out_data_dir = os.path.join(outdir, "data", args.date)
        os.makedirs(out_data_dir, exist_ok=True)
        with open(os.path.join(out_data_dir, "digest.json"), "w", encoding="utf-8") as f:
            json.dump(digest, f, ensure_ascii=False, indent=1)
        added = remember(papers, args.date)
        print(f"[merge] 精读结果 {hit}/{len(papers)} 篇，去重索引新增 {added} 条")
        html_path = render_html(digest, os.path.join(outdir, f"期刊速览_{args.date}.html"))
        print(f"OK  digest={out_data_dir}{os.sep}digest.json")
        print(f"OK  html={html_path}")
        print(f"STAT|papers={len(papers)}|ai={hit}|repeats={digest.get('repeat_skipped', 0)}"
              f"|date={args.date}|stage=merge")
        return

    print(f"[1/6] 抓取 RSS（每刊上限 {args.limit} 篇）...")
    fetched, failures = fetch_all(args.limit)
    print(f"  合计抓取 {len(fetched)} 篇，失败 {list(failures) or '无'}")

    print("[2/6] 过滤往期已推送...")
    papers, repeats = split_repeats(fetched, args.date, args.include_seen,
                                   roots=[DATA_DIR, outdir])
    print(f"  本期新增 {len(papers)} 篇，略过往期重复 {len(repeats)} 篇")

    print("[3/6] 补齐作者与作者单位...")
    enrich_authors(papers)

    # ---- model 模式：导出任务包后交给当前对话模型精读 ----
    if reader == "model":
        import model_reader
        import tag_vocab
        # 词表按本期摘要自动拓展：中文刊固定词表覆盖不到的方向（控制理论、通信、
        # 信息论与编码、图形学等）靠这一步补，避免论文被迫落到「其他」
        print("[4/6] 标签词表...")
        vocab = tag_vocab.extend(papers, args.date, data_dir=DATA_DIR)
        wdir, tasks = model_reader.export(outdir, args.date, papers, {
            "date": args.date,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "interests": INTERESTS,
            "journals": [n for n, _, _ in JOURNALS],
            "journal_meta": {},
            "fetched_total": len(fetched),
            "repeat_skipped": len(repeats),
            "repeats": [{"title": p["title"], "journal": p["journal"],
                         "first_seen": p.get("first_seen", ""),
                         "link": p.get("link", "")} for p in repeats],
        }, batch_size=args.batch_size, vocab=vocab)

        print(f"[5/6] 导出精读任务包 → {wdir}")
        print(f"  {len(papers)} 篇已切成 {len(tasks)} 片，另有 {os.path.basename(wdir)}/INSTRUCTIONS.md 说明")
        print("  ▸ 请让当前对话模型按 INSTRUCTIONS.md 逐片精读，结果写成同目录的 out_XX.json")
        print(f"  ▸ 全部写完后执行：--reader model --stage merge --date {args.date}")
        print("STAT|papers=%d|ai=0|repeats=%d|date=%s|stage=export" %
              (len(papers), len(repeats), args.date))
        return

    print(f"[4/6] AI 精读提炼（{LLM_MODEL if use_ai else '已禁用，走规则提炼'} @ {LLM_BASE_URL}）...")
    batches = [papers[i:i + PER_CALL] for i in range(0, len(papers), PER_CALL)]
    results = [None] * len(papers)
    done = 0
    if use_ai:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            futures = {
                pool.submit(enrich_batch, b, idx * PER_CALL, use_ai): idx * PER_CALL
                for idx, b in enumerate(batches)
            }
            for fut in as_completed(futures):
                off = futures[fut]
                res = fut.result()
                for j, r in enumerate(res):
                    if off + j < len(results):
                        results[off + j] = r
                done += 1
                print(f"  批次 {done}/{len(batches)} 完成")
    else:
        for idx, b in enumerate(batches):
            for j, r in enumerate(enrich_batch(b, idx * PER_CALL, False)):
                results[idx * PER_CALL + j] = r

    ai_ok = 0
    for p, r in zip(papers, results):
        p.update(r or rule_fallback(p))
        if p.get("ai"):
            ai_ok += 1
    print(f"  AI 成功 {ai_ok}/{len(papers)} 篇")

    print("[5/6] 写入 digest.json ...")
    out_data_dir = os.path.join(outdir, "data", args.date)
    os.makedirs(out_data_dir, exist_ok=True)

    journal_issues = {}
    for name, code, url in JOURNALS:
        js = [p for p in papers if p["journal"] == name]
        regular = sorted({p["issue"] for p in js if p["issue_kind"] == "regular"})
        online = sorted({p["issue"] for p in js if p["issue_kind"] == "online"})
        journal_issues[name] = {
            "count": len(js),
            "issues": regular,
            "online": online,
            "issue_text": compact_issue_text(regular, online),
            "failed": failures.get(name, ""),
            "no_abstract": bool(js) and all(not p["abstract"] for p in js),
        }

    digest = {
        "date": args.date,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "model": LLM_MODEL if use_ai else "rule-based",
        "interests": INTERESTS,
        "journals": [n for n, _, _ in JOURNALS],
        "journal_meta": journal_issues,
        "papers": papers,
        "fetched_total": len(fetched),
        "repeat_skipped": len(repeats),
        "repeats": [{"title": p["title"], "journal": p["journal"],
                     "first_seen": p.get("first_seen", ""),
                     "link": p.get("link", "")} for p in repeats],
    }
    with open(os.path.join(out_data_dir, "digest.json"), "w", encoding="utf-8") as f:
        json.dump(digest, f, ensure_ascii=False, indent=1)

    added = remember(papers, args.date)
    print(f"  去重索引更新：新增 {added} 条")

    print("[6/6] 生成交互式网页 ...")
    from render_html import render_html
    html_path = render_html(digest, os.path.join(outdir, f"期刊速览_{args.date}.html"))

    print(f"OK  digest={out_data_dir}{os.sep}digest.json")
    print(f"OK  html={html_path}")
    print(f"STAT|papers={len(papers)}|ai={ai_ok}|repeats={len(repeats)}|date={args.date}")


if __name__ == "__main__":
    main()
