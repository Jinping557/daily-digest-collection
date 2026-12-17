# -*- coding: utf-8 -*-
"""GitHub 每日热门速览流水线。

  1. 抓取三个榜单（新晋飙升 / 今日热榜 / 稳定走热）——GitHub 官方 Search API
  2. 过滤黑产/NSFW/低质清单，补 README 正文
  3. 对比本地历史库：算星数增量，去重往期已推送（星数暴涨的允许"回归"重推）
  4. AI 精读提炼：一句话 + 问题/做法/上手/坑 + 标签 + 关注度评分
  5. 输出 digest.json（供网页渲染与增量复用）+ 单文件 HTML

用法:
  python github_digest.py                        # 全量（自动判断精读方式）
  python github_digest.py --limit 6 --no-ai      # 调试：快速验证通路
  python github_digest.py --reader model --stage export
  python github_digest.py --reader model --stage merge
  python github_digest.py --date 2026-12-05
"""
import os
import sys
import json
import math
import re
import time
import argparse
import urllib.request
import urllib.error
import urllib.parse
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import paths  # noqa: E402

paths.load_dotenv()

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) github-trending-digest/1.0"

# ---------------------------------------------------------------- 榜单定义
# 说明：github.com/trending 页面在国内常直连超时，这里全部走官方 Search API。
# sort=stars + created/pushed 时间窗，是"新不新 + 火不火"最稳的近似；真实日增量靠历史库算。
BOARDS = [
    {"id": "rising", "name": "🚀 新晋飙升", "desc": "近 7 天创建 · 星数增长最快",
     "days": 7, "query": "created:>={d} stars:>=100", "quota": 10},
    {"id": "today", "name": "🔥 今日热榜", "desc": "24 小时内仍在推送 · 总星数高",
     "days": 1, "query": "pushed:>={d} stars:>=3000", "quota": 9},
    {"id": "steady", "name": "📈 稳定走热", "desc": "近 30 天创建 · 持续被 star",
     "days": 30, "query": "created:>={d} stars:>=500 pushed:>={d3}", "quota": 8},
]

# 关注方向（体现在评分与页面兴趣预设里）
INTERESTS = [
    "AI Agent 与 MCP 工具链",
    "大模型训练 / 推理加速 / 多模态",
    "开发者工具与 CLI 效率",
    "数据处理与基础设施",
]

TAG_VOCAB = [
    "AI Agent", "LLM", "多模态", "RAG", "推理加速", "模型训练", "语音", "计算机视觉",
    "前端框架", "UI 组件", "后端框架", "数据库", "存储", "DevOps", "容器编排",
    "CLI 工具", "编辑器", "终端", "编程语言", "编译器", "构建工具", "网络", "安全",
    "逆向", "虚拟化", "移动端", "桌面端", "3D 图形", "音视频", "数据可视化",
    "爬虫", "自动化", "区块链", "嵌入式硬件", "教育教程", "清单资源", "其他",
]

# 不做硬性排除：命中只打标记，仓库照样进榜。
# 理由：这类项目能在 Search API 里冲上高星，本身就是当天榜单的信号（谁在刷、刷什么），
# 直接丢掉等于把「榜被污染」这个事实一起丢掉。
NSFW_RE = re.compile(
    r"nsfw|18\+|\badult\b|porn|hentai|r18|色情|成人|福利姬|约炮|裸聊", re.I)
SPAM_RE = re.compile(
    r"破解版|crack(ed)?\s|激活码|绿色版|免激活|"
    r"空投|airdrop|撸羊毛|薅羊毛|网赚|副业|引流|加微信|加qq|私聊|收徒|"
    r"免费领|白嫖|赚钱项目|日入|月入", re.I)

# 标记类型 → 卡片上显示的徽章文案 / 关注度上限
FLAG_LABEL = {"nsfw": "受限内容", "spam": "营销引流"}
FLAG_SCORE_CAP = {"nsfw": 4.0, "spam": 5.5}


def detect_flag(text):
    """返回 (kind, matched_word)；无命中返回 ("", "")。NSFW 优先于 spam。"""
    for kind, rx in (("nsfw", NSFW_RE), ("spam", SPAM_RE)):
        m = rx.search(text or "")
        if m:
            return kind, m.group(0)
    return "", ""

# 低质清单/教程：只有当星数足够大（确实被社区验证过）才收，并强制打「清单资源」标签
LIST_RE = re.compile(r"awesome|资源大全|资源合集|教程合集|学习路线|导航站|面试题|面经|cheat\s*sheet", re.I)
LIST_MIN_STARS = 8000

# 平台/无实体项目，对"看项目"没有意义的，直接丢
PLATFORM_RE = re.compile(r"^(dotfiles|my-)?(homebrew|npm|pypi)$", re.I)

README_CHARS = 3000

# README 抓取候选：按命中概率排序，命中即停。HEAD 指向仓库默认分支。
README_CANDIDATES = [
    ("HEAD", "README.md"), ("HEAD", "readme.md"), ("HEAD", "README.rst"),
    ("HEAD", "README"), ("HEAD", "README.MD"),
    ("main", "README.md"), ("master", "README.md"),
]
README_MAX_BYTES = 200000

# ---------------------------------------------------------------- 配置
LLM_BASE_URL = paths.env("GD_BASE_URL", "https://api.deepseek.com/v1", "DIGEST_BASE_URL").rstrip("/")
LLM_MODEL = paths.env("GD_MODEL", "deepseek-flash", "DIGEST_MODEL")
LLM_API_KEY = paths.env("GD_API_KEY", "", "DIGEST_API_KEY")
LLM_MAX_TOKENS = int(paths.env("GD_MAX_TOKENS", "4000", "DIGEST_MAX_TOKENS"))
LLM_THINKING = paths.env("GD_THINKING", "", "DIGEST_THINKING").lower()
LLM_REASONING_EFFORT = paths.env("GD_REASONING_EFFORT", "", "DIGEST_REASONING_EFFORT").lower()
PER_CALL = int(paths.env("GD_BATCH", "6", "DIGEST_BATCH"))
WORKERS = int(paths.env("GD_WORKERS", "4", "DIGEST_WORKERS"))

DATA_DIR = paths.default_data_dir()
HISTORY_PATH = os.path.join(DATA_DIR, "history.json")


# ---------------------------------------------------------------- 历史库（去重 + 星数基线）
def load_history():
    if not os.path.exists(HISTORY_PATH):
        return {}
    try:
        with open(HISTORY_PATH, encoding="utf-8") as f:
            return json.load(f).get("repos", {})
    except Exception:
        return {}


def save_history(repos):
    os.makedirs(os.path.dirname(HISTORY_PATH), exist_ok=True)
    with open(HISTORY_PATH, "w", encoding="utf-8") as f:
        json.dump({"updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
                   "count": len(repos), "repos": repos},
                  f, ensure_ascii=False, indent=0)


def remember(papers, run_date):
    """把本期推送的仓库记入历史库：保留 first，刷新 last 与星数基线。"""
    repos = load_history()
    changed = 0
    for p in papers:
        k = p["full_name"].lower()
        cur = repos.get(k)
        if cur is None:
            repos[k] = {"first": run_date, "last": run_date,
                        "stars": p["stars"], "name": p["full_name"]}
            changed += 1
        else:
            if cur.get("last") != run_date or cur.get("stars") != p["stars"]:
                changed += 1
            cur["last"] = run_date
            cur["stars"] = max(int(p["stars"]), int(cur.get("stars") or 0))
            cur["name"] = p["full_name"]
            cur.setdefault("first", run_date)
    if changed:
        save_history(repos)
    return changed


def split_repeats(papers, run_date, include_seen=False):
    """拆分『新增』与『往期已推送』。

    往期仓库默认不再推送；但若星数已比上次记录涨了 30% 以上（且至少 1000 颗），
    说明它又火了一轮，允许带 returning 标记重推。
    """
    if include_seen:
        return papers, []
    repos = load_history()
    new, repeat = [], []
    for p in papers:
        rec = repos.get(p["full_name"].lower())
        if rec is None:
            p["is_new"] = True
            p["growth"] = None
            new.append(p)
            continue
        last = rec.get("last") or ""
        last_stars = int(rec.get("stars") or 0)
        growth = int(p["stars"]) - last_stars if last_stars else None
        p["growth"] = growth if (growth is not None and growth >= 0) else None
        p["first_seen"] = rec.get("first") or last
        if last and last < run_date:
            big_jump = growth is not None and growth >= max(1000, int(last_stars * 0.3))
            if big_jump:
                p["returning"] = True
                new.append(p)
            else:
                p["last_seen"] = last
                repeat.append(p)
                continue
        else:
            # 同日重跑：不算重复，但保留既有增量
            p["is_new"] = not last_stars
            new.append(p)
    return new, repeat


# ---------------------------------------------------------------- 抓取
def api_get(url, timeout=40, retries=2):
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read()), dict(resp.headers)
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (403, 429):          # 触发限速，等一会儿再试
                time.sleep(6 * (attempt + 1))
                continue
            break
        except Exception as e:
            last = e
            time.sleep(2 * (attempt + 1))
    raise last


def search(query, per_page=30, sort="stars"):
    url = ("https://api.github.com/search/repositories?q="
           + urllib.parse.quote(query, safe=":>=")
           + f"&sort={sort}&order=desc&per_page={per_page}")
    data, _ = api_get(url)
    return data.get("items", [])


def rel_time(iso):
    """ISO 时间 → 「3 小时前」这类相对表述。"""
    if not iso:
        return ""
    try:
        t = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return ""
    delta = datetime.now(timezone.utc) - t
    sec = delta.total_seconds()
    if sec < 3600:
        return f"{max(1, int(sec // 60))} 分钟前"
    if sec < 86400:
        return f"{int(sec // 3600)} 小时前"
    return f"{int(sec // 86400)} 天前"


def clean_md(raw):
    """README 粗清洗：去 badge/图片/链接语法/html，压空白，截断。"""
    if not raw:
        return ""
    t = raw[:12000]
    t = re.sub(r"<!--.*?-->", " ", t, flags=re.S)
    t = re.sub(r"```.*?```", " ", t, flags=re.S)          # 代码块整段丢
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)           # 图片
    t = re.sub(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)", " ", t)  # badge 链接
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)        # 链接保留文字
    t = re.sub(r"<[^>]+>", " ", t)
    t = t.replace("\u00a0", " ").replace("\u3000", " ")
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.M)   # 去标题井号
    t = re.sub(r"^\s*[|>*-]{1,3}\s*", "", t, flags=re.M)
    t = re.sub(r"\|", " ", t)                             # 表格分隔符
    t = re.sub(r"[ \t]{2,}", " ", t)
    t = re.sub(r"\n{2,}", "\n", t)
    t = re.sub(r"[ ]+\n", "\n", t)
    return t.strip()[:README_CHARS]


def norm_repo(item, board_id):
    lic = ((item.get("license") or {}).get("spdx_id") or "") or "—"
    if lic.upper() in ("NOASSERTION", "NONE"):
        lic = "—" if lic == "None" else "非标准"
    flag_kind, flag_word = detect_flag(
        (item.get("full_name") or "") + " " + (item.get("description") or ""))
    return {
        "full_name": item.get("full_name", ""),
        "url": item.get("html_url", ""),
        "desc": (item.get("description") or "").strip(),
        "flag": flag_kind,
        "flag_word": flag_word,
        "stars": int(item.get("stargazers_count") or 0),
        "forks": int(item.get("forks_count") or 0),
        "lang": item.get("language") or "—",
        "lic": lic,
        "topics": (item.get("topics") or [])[:8],
        "created_at": item.get("created_at") or "",
        "pushed_at": item.get("pushed_at") or "",
        "pushed_rel": rel_time(item.get("pushed_at")),
        "fresh_days": (datetime.now(timezone.utc) -
                       datetime.strptime(item["created_at"], "%Y-%m-%dT%H:%M:%SZ")
                       .replace(tzinfo=timezone.utc)).days if item.get("created_at") else 0,
        "board": [board_id],
        "readme": "",
        "growth": None,
        "ai": False,
    }


def fetch_all(per_page=30):
    """抓三个榜单，合并同仓（一个仓库可同时在多个榜单），返回 (papers, meta)。"""
    today = datetime.now().date()
    merged, meta = {}, {}
    for b in BOARDS:
        d = (today - timedelta(days=b["days"])).isoformat()
        q = b["query"].format(d=d, d3=(today - timedelta(days=3)).isoformat())
        try:
            items = search(q, per_page=per_page)
            meta[b["id"]] = {"count": 0, "failed": "", "query": q}
        except Exception as e:
            meta[b["id"]] = {"count": 0, "failed": f"{type(e).__name__}: {e}", "query": q}
            print(f"  [{b['name']}] 抓取失败：{type(e).__name__}: {e}")
            continue
        kept = 0
        for it in items:
            full = it.get("full_name") or ""
            if not full or it.get("fork"):
                continue
            blob = full + " " + (it.get("description") or "")
            if LIST_RE.search(blob) and int(it.get("stargazers_count") or 0) < LIST_MIN_STARS:
                continue
            if PLATFORM_RE.match(full.split("/")[-1] or ""):
                continue
            key = full.lower()
            if key in merged:
                if b["id"] not in merged[key]["board"]:
                    merged[key]["board"].append(b["id"])
                continue
            merged[key] = norm_repo(it, b["id"])
            kept += 1
        meta[b["id"]]["count"] = kept
        print(f"  [{b['name']}] 抓 {len(items)} 条，留 {kept} 个")
    return list(merged.values()), meta


def fetch_readme(p):
    """抓 README 正文（raw.githubusercontent 不占 API 配额）。失败返回空串。
    按「最可能命中」的顺序试，命中即返回：先猜默认分支 HEAD，再猜文件名。
    条目一多（默认全量 90 个左右）就会踩到并发限速，所以单次超时压到 8s，
    404 直接换下一个、不做无谓等待。"""
    for branch, name in README_CANDIDATES:
        url = f"https://raw.githubusercontent.com/{p['full_name']}/{branch}/{name}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=8) as resp:
                raw = resp.read(README_MAX_BYTES).decode("utf-8", "ignore")
            txt = clean_md(raw)
            if txt:
                return txt
        except urllib.error.HTTPError:
            continue                      # 404：这个路径就是没有，别等
        except Exception:
            continue
    return ""


def enrich_readme(papers, workers=8):
    need = [p for p in papers if not p.get("readme")]
    if not need:
        return 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for p, txt in zip(need, pool.map(fetch_readme, need)):
            p["readme"] = txt
    got = sum(1 for p in need if p.get("readme"))
    print(f"  README 正文补齐 {got}/{len(need)} 个")
    return got


def heat_score(p):
    """预排序用的启发式热度（AI 打分之前的截断依据）。"""
    s = math.log10(max(p["stars"], 10)) * 2.0
    if p.get("growth"):
        s += min(p["growth"] / 800.0, 3.0)
    if "rising" in p["board"]:
        s += 1.2
    if p.get("fresh_days", 99) <= 3:
        s += 0.8
    return s


def pick(papers, limit=0):
    """排序本期条目；limit<=0 表示全部保留（默认）。
    顺序：先按各榜单配额出一轮（阅读有层次），其余按热度补在后面。"""
    buckets = {b["id"]: [] for b in BOARDS}
    for p in papers:
        for b in p["board"]:
            if b in buckets:
                buckets[b].append(p)
    for k in buckets:
        buckets[k].sort(key=heat_score, reverse=True)

    unlimited = limit <= 0
    chosen, seen = [], set()
    for b in BOARDS:
        n = 0
        for p in buckets[b["id"]]:
            if n >= b["quota"] or (not unlimited and len(chosen) >= limit):
                break
            if p["full_name"].lower() in seen:
                continue
            chosen.append(p)
            seen.add(p["full_name"].lower())
            n += 1
    rest = sorted([p for p in papers if p["full_name"].lower() not in seen],
                  key=heat_score, reverse=True)
    chosen.extend(rest if unlimited else rest[:max(limit - len(chosen), 0)])
    return chosen


# ---------------------------------------------------------------- AI 提炼
RULES = """铁律（违反即视为无效）：
1. one 禁止复述官方 description，禁止「一个XX的工具」这种空壳。必须写出它和同类项目不一样的地方（具体机制/形态/取舍），并点明谁该用。≤45字。
2. problem 说清它替代或补齐了什么，要有具体痛点，禁止「提升效率」这类泛话。≤40字。
3. how 必须出现至少一个具体技术名词（语言/框架/算法/关键结构/协议），禁止「采用先进技术」「优化架构」。≤60字。
4. use 写落地信息：安装方式、依赖、硬件/显存/显卡要求、能不能直接用于生产。要具体，禁止「简单易用」。≤50字。
5. watch 写风险：许可证限制、维护活跃度、Star 增长异常、实验性/未完成、下沉后可能弃坑。没有明显风险写「暂无明显风险」。≤40字。
6. reason 说清今天为什么值得看，禁止「值得关注」「很有价值」「功能强大」等套话。≤25字。
7. tags 只能从词表选 2-4 个，必须能从 README 内容判定，禁止凭仓库名联想。
8. score 校准：6.0=合格的工具/教程；7.0=有明确新点且能跑；8.0=解决真实痛点且工程成熟/新范式；9.0 及以上极少给。纯清单/教程类上限 6.5；README 缺失或信息不足不超过 5.0。同批要拉开区分度，平均分落在 6.5-7.2。
9. 星数高不等于分高：Star 暴涨的新仓若 README 只有宣传语、无代码结构说明，一律降权。
10. 与关注方向的贴合度体现在分数里：{interests}。
11. 若某仓库被标注「系统标记」，如实写它的性质，不许美化、不许装作没看见：营销引流/刷榜类在 watch 首句点明星数不可信；受限内容类只说定位与风险，不复述敏感细节。这两类 score 不超过 5.5，且仍要占一个位置，不得因标记而省略输出。"""

PROMPT_HEAD = """你是资深开源项目观察者。请为下面每个 GitHub 仓库写一张「速览卡」，目标是读者只看这几行就能判断要不要点开、要不要用。只输出 JSON 数组，不要解释文字、不要 markdown 代码块。

""" + RULES + """

字段：i（序号）、one、problem、how、use、watch（风险提示）、tags（2-4个，只能从词表选）、score（数值）、reason。
标签词表：{tags}

输出示例：
[{{"i":1,"one":"...","problem":"...","how":"...","use":"...","watch":"...","tags":["CLI 工具","AI Agent"],"score":7.6,"reason":"..."}}]
"""

CARD_FIELDS = ["one", "problem", "how", "use", "watch", "tags", "score", "reason"]

# 各字段的字数上限（超出按字数截断加省略号，保证版式不被撑破）
CARD_LIMITS = {"one": 45, "problem": 40, "how": 60, "use": 50, "watch": 40, "reason": 25}


def clamp_card(card):
    """把超长字段截断到上限。模型/接口输出经常略超，这里兜住版式。"""
    for k, lim in CARD_LIMITS.items():
        v = card.get(k)
        if isinstance(v, str) and len(v) > lim:
            card[k] = v[:lim - 1].rstrip("，、；,; ") + "…"
    return card


def build_prompt(batch):
    parts = [PROMPT_HEAD.format(interests="、".join(INTERESTS), tags="、".join(TAG_VOCAB))]
    for k, p in enumerate(batch, 1):
        body = p.get("readme") or p.get("desc") or "（该仓库未提供 README，仅有一条简介）"
        mark = ""
        if p.get("flag"):
            mark = (f"\n系统标记：{FLAG_LABEL.get(p['flag'], '可疑')}"
                    f"（简介命中「{p.get('flag_word', '')}」）")
        parts.append(
            f"\n【第{k}个】\n仓库：{p['full_name']}\n语言：{p['lang']} ｜ 星数：{p['stars']} ｜ "
            f"许可证：{p['lic']} ｜ 创建：{p['created_at'][:10]}\n"
            f"官方简介：{p['desc'] or '（无）'}\n"
            f"topics：{', '.join(p['topics']) or '（无）'}{mark}\n"
            f"README 摘录：\n{body[:README_CHARS]}"
        )
    parts.append(f"\n共 {len(batch)} 个，请输出长度为 {len(batch)} 的 JSON 数组，i 从 1 到 {len(batch)}。")
    return "\n".join(parts)


def call_llm(prompt, retries=3):
    if not LLM_API_KEY:
        raise RuntimeError("GD_API_KEY / DIGEST_API_KEY 未设置（请在 .env 中配置）")
    body = {
        "model": LLM_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.3,
        "max_tokens": LLM_MAX_TOKENS,
        "stream": False,
    }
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
                "Authorization": "Bearer " + LLM_API_KEY})
            with urllib.request.urlopen(req, timeout=240) as resp:
                data = json.loads(resp.read())
            msg = data["choices"][0]["message"]
            content = msg.get("content") or ""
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
    t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    s, e = t.find("["), t.rfind("]")
    if s == -1 or e == -1:
        return None
    frag = re.sub(r",\s*([\]}])", r"\1", t[s:e + 1])
    try:
        return json.loads(frag)
    except Exception:
        return None


NO_INFO = ("暂无明显风险", "未提供", "无", "—", "-")


def card_ok(obj):
    """一张卡最低质量线：one 有实质内容、watch 字段存在。"""
    if not obj:
        return False
    one = str(obj.get("one") or "").strip()
    if len(one) < 8:
        return False
    return True


def rule_fallback(p):
    """无 AI 时的规则提炼：只用官方简介与 README 首段拼装，质量明显更低。"""
    desc = (p.get("desc") or "").strip()
    rm = (p.get("readme") or "").strip()
    first = ""
    for line in rm.split("\n"):
        s = line.strip()
        if len(s) > 20 and not s.lower().startswith(("badge", "license", "install")):
            first = s
            break
    return {
        "one": (desc or first or p["full_name"])[:90],
        "problem": "",
        "how": "",
        "use": "",
        "watch": ("无 README 正文" if not rm else "规则提炼，未做风险评估"),
        "tags": ["其他"],
        "score": 0.0,
        "reason": "规则提炼（AI 未参与）",
        "ai": False,
    }


def normalize_card(obj, p):
    tags = [t for t in (obj.get("tags") or []) if t in TAG_VOCAB][:4] or ["其他"]
    try:
        score = float(obj.get("score", 0))
    except Exception:
        score = 0.0
    score = max(0.0, min(10.0, score))
    if LIST_RE.search(p["full_name"] + " " + (p.get("desc") or "")):
        tags = list(dict.fromkeys(tags + ["清单资源"]))[:4]
        score = min(score, 6.5)
    if not p.get("readme"):
        score = min(score, 5.0)
    return clamp_card({
        "one": str(obj.get("one", ""))[:90],
        "problem": str(obj.get("problem", ""))[:80],
        "how": str(obj.get("how", ""))[:120],
        "use": str(obj.get("use", ""))[:100],
        "watch": str(obj.get("watch", ""))[:80],
        "tags": tags,
        "score": round(score, 1),
        "reason": str(obj.get("reason", ""))[:60],
        "ai": True,
    })


def enrich_batch(batch, offset, use_ai):
    if not use_ai:
        return [rule_fallback(p) for p in batch]
    try:
        arr = parse_json_array(call_llm(build_prompt(batch)))
        if not arr:
            raise ValueError("JSON 解析失败")
        by_i = {}
        for obj in arr:
            try:
                by_i[int(obj.get("i"))] = obj
            except Exception:
                continue
        out, missing = [], []
        for k, p in enumerate(batch, 1):
            obj = by_i.get(k)
            if not card_ok(obj):
                out.append(None)
                missing.append(k - 1)
                continue
            out.append(normalize_card(obj, p))
        if missing:
            print(f"    ~ offset {offset} 有 {len(missing)} 个未解析，单独补提炼")
            for idx in missing:
                out[idx] = enrich_batch([batch[idx]], offset + idx, use_ai)[0]
        return out
    except Exception as e:
        if len(batch) > 1:                      # 输出被截断时二分重试，而非整批丢弃
            mid = len(batch) // 2
            print(f"    ! offset {offset} {type(e).__name__}，拆为 {mid}+{len(batch)-mid} 重试")
            return (enrich_batch(batch[:mid], offset, use_ai) +
                    enrich_batch(batch[mid:], offset + mid, use_ai))
        print(f"    ! offset {offset} 单条失败（{type(e).__name__}），降级规则提炼")
        return [rule_fallback(p) for p in batch]


def enrich_all(papers, use_ai):
    batches = [papers[i:i + PER_CALL] for i in range(0, len(papers), PER_CALL)]
    results = [None] * len(papers)
    if use_ai:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            futs = {pool.submit(enrich_batch, b, i * PER_CALL, use_ai): i for i, b in enumerate(batches)}
            done = 0
            for fut in as_completed(futs):
                off = futs[fut] * PER_CALL
                for j, r in enumerate(fut.result()):
                    if off + j < len(results):
                        results[off + j] = r
                done += 1
                print(f"  批次 {done}/{len(batches)} 完成")
    else:
        for i, b in enumerate(batches):
            for j, r in enumerate(enrich_batch(b, i * PER_CALL, False)):
                results[i * PER_CALL + j] = r
    ai_ok = 0
    for p, r in zip(papers, results):
        p.update(r or rule_fallback(p))
        if p.get("ai"):
            ai_ok += 1
    return ai_ok


# ---------------------------------------------------------------- 精读方式
def resolve_reader(arg, stage, has_key, no_ai=False):
    """api=调接口；model=由当前对话模型精读（两阶段）；none=规则兜底。"""
    if no_ai:
        return "none"
    if arg:
        reader = arg
    elif stage != "all":
        reader = "model"
    else:
        if not sys.stdin.isatty():
            reader = "api" if has_key else "model"
        else:
            print("\n  选择精读方式：")
            print("    1) api    —— 调用大模型接口（需已配置 GD_API_KEY / DIGEST_API_KEY）")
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


def build_digest(date, papers, meta, fetched_total, repeats, model_name):
    return {
        "date": date,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "model": model_name,
        "page_title": "GitHub 每日热门",
        "source_note": "数据来源：GitHub 官方 Search API ｜ 星数增量对比本地历史库",
        "interests": INTERESTS,
        "boards": [{"id": b["id"], "name": b["name"], "desc": b["desc"]} for b in BOARDS],
        "board_meta": meta,
        "papers": papers,
        "fetched_total": fetched_total,
        "repeat_skipped": len(repeats),
        "repeats": [{"full_name": p["full_name"], "first_seen": p.get("first_seen", ""),
                     "stars": p["stars"], "url": p.get("url", ""),
                     "last_seen": p.get("last_seen", "")} for p in repeats],
    }


def apply_flag_caps(papers):
    """被标记的仓库照常进榜，但关注度设上限，避免营销/受限内容挤掉真项目。
    同时把标记写进 watch 尾注，让读者自己判断。"""
    n = 0
    for p in papers:
        kind = p.get("flag") or detect_flag(
            p.get("full_name", "") + " " + (p.get("desc") or ""))[0]
        if not kind:
            continue
        p["flag"] = kind
        cap = FLAG_SCORE_CAP.get(kind, 5.0)
        try:
            cur = float(p.get("score") or 0)
        except (TypeError, ValueError):
            cur = 0.0
        if cur > cap:
            p["score"] = cap
        note = f"【{FLAG_LABEL.get(kind, '可疑')}】"
        w = str(p.get("watch") or "").strip()
        if note not in w:
            room = CARD_LIMITS["watch"] - len(note)
            p["watch"] = (note + (w[:room - 1] + "…" if len(w) >= room else w)).strip()
        n += 1
    return n


def write_digest(digest, outdir, date):
    flagged = apply_flag_caps(digest.get("papers") or [])
    if flagged:
        print(f"  榜单标记：{flagged} 个命中受限/营销特征，已限制关注度上限并加注")
    d = os.path.join(outdir, "data", date)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "digest.json"), "w", encoding="utf-8") as f:
        json.dump(digest, f, ensure_ascii=False, indent=1)
    return os.path.join(d, "digest.json")


def main():
    global DATA_DIR, HISTORY_PATH, README_CHARS
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    ap.add_argument("--limit", type=int, default=0,
                    help="本期最多推送多少个仓库；0=全部（默认），想要精选就填数字")
    ap.add_argument("--per-page", type=int, default=30, help="每个榜单取多少条候选")
    ap.add_argument("--no-ai", action="store_true", help="跳过大模型，走规则提炼")
    ap.add_argument("--no-readme", action="store_true", help="不抓 README 正文（更快，摘要更浅）")
    ap.add_argument("--include-seen", action="store_true", help="不做过往期去重，全部重推")
    ap.add_argument("--outdir", default="", help="网页与 digest 输出目录，默认当前目录")
    ap.add_argument("--data-dir", default="", help="历史库目录，默认 ~/.github-digest")
    ap.add_argument("--reader", choices=["api", "model"], default="")
    ap.add_argument("--stage", choices=["all", "export", "merge"], default="all")
    ap.add_argument("--batch-size", type=int, default=8, help="model 模式每片仓库数")
    ap.add_argument("--readme-chars", type=int, default=README_CHARS,
                    help=f"每个仓库取多少字 README 正文，默认 {README_CHARS}；条目多时调小省 token")
    args = ap.parse_args()

    if args.readme_chars and args.readme_chars != README_CHARS:
        README_CHARS = args.readme_chars
    if args.data_dir:
        DATA_DIR = os.path.abspath(os.path.expanduser(args.data_dir))
        HISTORY_PATH = os.path.join(DATA_DIR, "history.json")
    outdir = (os.path.abspath(os.path.expanduser(args.outdir))
              if args.outdir else paths.default_outdir())
    os.makedirs(outdir, exist_ok=True)
    print(f"  配置来源：{paths.find_dotenv() or '（未找到 .env，使用环境变量或默认值）'}")

    reader = resolve_reader(args.reader, args.stage, bool(LLM_API_KEY), args.no_ai)
    print(f"  精读方式：{reader}" if reader != "none" else "  精读方式：规则提炼（--no-ai）")

    # ---- merge 阶段：读回当前模型写好的卡片，渲染网页 ----
    if reader == "model" and args.stage == "merge":
        import model_reader
        from render_html import render_html
        digest, hit, missing = model_reader.merge(outdir, args.date)
        if missing:
            print(f"[merge] ✗ 缺少 {len(missing)} 个结果文件：{missing}")
            print("  请先完成这些分片，再执行 merge。")
            print(f"STAT|repos=0|ai=0|repeats=0|date={args.date}|stage=merge_failed")
            sys.exit(3)
        digest["model"] = "当前模型精读"
        dp = write_digest(digest, outdir, args.date)
        added = remember(digest["papers"], args.date)
        print(f"[merge] 精读结果 {hit}/{len(digest['papers'])} 个，历史库新增 {added} 条")
        html_path = render_html(digest, os.path.join(outdir, f"GitHub热门速览_{args.date}.html"))
        print(f"OK  digest={dp}")
        print(f"OK  html={html_path}")
        print(f"STAT|repos={len(digest['papers'])}|ai={hit}|repeats={digest.get('repeat_skipped', 0)}"
              f"|date={args.date}|stage=merge")
        return

    print(f"[1/6] 抓取榜单（每榜 {args.per_page} 条候选）...")
    papers, meta = fetch_all(args.per_page)
    fetched_total = len(papers)
    print(f"  合并去重后 {fetched_total} 个，失败榜单 {[k for k, v in meta.items() if v['failed']] or '无'}")
    if not papers:
        print("  本次未抓到任何仓库（网络或限速问题），不生成网页。")
        print(f"STAT|repos=0|ai=0|repeats=0|date={args.date}|stage=fetch_failed")
        sys.exit(2)

    print("[2/6] 对比历史库，过滤往期已推送...")
    papers, repeats = split_repeats(papers, args.date, args.include_seen)
    print(f"  本期新增 {len(papers)} 个，略过往期 {len(repeats)} 个")

    print("[3/6] 按榜单配额挑选本期条目...")
    papers = pick(papers, args.limit)
    print(f"  入选 {len(papers)} 个" + ("（全部，未设上限）" if args.limit <= 0 else ""))
    if not papers:
        print("  本期没有新增仓库，不生成网页。")
        print(f"STAT|repos=0|ai=0|repeats={len(repeats)}|date={args.date}|stage=no_new")
        sys.exit(0)

    if not args.no_readme:
        print("[4/6] 抓取 README 正文...")
        enrich_readme(papers)
    else:
        print("[4/6] 已跳过 README 抓取（--no-readme）")

    digest_stub = {
        "date": args.date,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "interests": INTERESTS,
        "boards": [{"id": b["id"], "name": b["name"], "desc": b["desc"]} for b in BOARDS],
        "board_meta": meta,
        "fetched_total": fetched_total,
        "repeat_skipped": len(repeats),
        "repeats": [{"full_name": p["full_name"], "first_seen": p.get("first_seen", ""),
                     "stars": p["stars"], "url": p.get("url", ""),
                     "last_seen": p.get("last_seen", "")} for p in repeats],
    }

    if reader == "model":
        import model_reader
        wdir, tasks = model_reader.export(outdir, args.date, papers, digest_stub,
                                          batch_size=args.batch_size,
                                          tag_vocab=TAG_VOCAB, interests=INTERESTS)
        print(f"[5/6] 导出精读任务包 → {wdir}")
        print(f"  {len(papers)} 个仓库切成 {len(tasks)} 片，另有同目录 INSTRUCTIONS.md 说明")
        print("  ▸ 请让当前对话模型按 INSTRUCTIONS.md 逐片精读，结果写成同目录的 out_XX.json")
        print(f"  ▸ 全部写完后执行：--reader model --stage merge --date {args.date}")
        print(f"STAT|repos={len(papers)}|ai=0|repeats={len(repeats)}|date={args.date}|stage=export")
        return

    print(f"[5/6] AI 精读提炼（{LLM_MODEL if reader == 'api' else '规则提炼'}）...")
    ai_ok = enrich_all(papers, reader == "api")
    print(f"  精读成功 {ai_ok}/{len(papers)} 个")

    digest = build_digest(args.date, papers, meta, fetched_total, repeats,
                          LLM_MODEL if reader == "api" else "rule-based")
    dp = write_digest(digest, outdir, args.date)
    added = remember(papers, args.date)
    print(f"  历史库更新：{added} 条")

    print("[6/6] 生成交互式网页 ...")
    from render_html import render_html
    html_path = render_html(digest, os.path.join(outdir, f"GitHub热门速览_{args.date}.html"))
    print(f"OK  digest={dp}")
    print(f"OK  html={html_path}")
    print(f"STAT|repos={len(papers)}|ai={ai_ok}|repeats={len(repeats)}|date={args.date}")


if __name__ == "__main__":
    main()
