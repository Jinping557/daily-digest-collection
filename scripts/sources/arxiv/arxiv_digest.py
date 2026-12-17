# -*- coding: utf-8 -*-
"""arXiv 每日速览主流程：抓取 → 去重 → AI 提炼 → 摘要翻译 → 生成网页。

用法：
  python arxiv_digest.py                          # 默认 cs.AI/cs.CL/cs.LG/cs.CV 等 8 个分类
  python arxiv_digest.py --cats cs.AI --per-cat 5 # 只看一个分类，快速验证
  python arxiv_digest.py --date 2026-11-20 --days 4
  python arxiv_digest.py --no-ai                  # 不调用大模型，离线兜底
  python arxiv_digest.py --reader model --stage export   # 导出任务包，交给当前对话模型精读
  python arxiv_digest.py --reader model --stage merge    # 读回精读结果，合并渲染
"""
import argparse
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import paths  # noqa: E402

paths.load_dotenv()

import arxiv_source as src                                     # noqa: E402
from llm import (                                              # noqa: E402
    call_llm, parse_json_array, TAG_VOCAB, INTERESTS,
    SURVEY_WORDS, result_ok,
)

DATA_DIR = paths.default_data_dir()
SEEN_PATH = os.path.join(DATA_DIR, "seen.json")

PROMPT_HEAD = """你是计算机领域的资深审稿人。下面是刚上线的 arXiv 预印本论文，摘要为英文。请输出**中文**速读卡片，读者只看几行就能判断是否值得读原文。只输出 JSON 数组，不要解释、不要代码块。

铁律（违反即无效）：
1. one 禁止复述标题、禁止"提出X提升Y"句式，须写出该文独特做法与实际收益，用中文。
2. result 必须写清「指标名 + 数据集/场景 + 升降 + 数值 + 单位」，数字须取自摘要；无数字写"未给量化结果"。
3. method 至少含一个具体技术名词（模型名/算法名/框架/关键结构），禁"提出方法""优化框架"空壳。
4. reason 说清为何值得读或为何降权，禁"方法创新""效果显著""有一定价值"等套话。
5. tags 从词表选 2-4 个，须能由摘要内容判定。
6. score 校准：预印本未经同行评审，仅凭摘要判断，评分应更保守。6.0=常规增量；7.0=有新点且验证充分；8.0=新问题/新范式、实验扎实；9.0+极少给。综述上限 7.0，工程调优上限 6.5，仅凭标题不足判断的不超过 5.0。同批拉开区分度，平均分落在 6.3-7.0。
7. 与关注方向的贴合度体现在分数里：{interests}。

字段：i、title_zh（标题的中文译名，≤40字，术语准确、不加书名号、末尾不加句号）、one（≤45字）、problem（≤35字）、method（≤60字）、result（≤60字，须含中文指标说明）、tags（2-4个）、score、reason（≤25字）。
标签词表：{tags}

输出示例：
[{{"i":1,"title_zh":"...","one":"...","problem":"...","method":"...","result":"...","tags":["大模型","安全"],"score":7.5,"reason":"..."}}]
"""


def build_prompt(batch):
    parts = [PROMPT_HEAD.format(interests="、".join(INTERESTS), tags="、".join(TAG_VOCAB))]
    for k, p in enumerate(batch, 1):
        parts.append(
            f"\n【第{k}篇】\n分类：{p['journal']}（arXiv 预印本）\n"
            f"标题：{p['title']}\n摘要：{p['abstract'][:1800]}")
    parts.append(f"\n共 {len(batch)} 篇，输出长度为 {len(batch)} 的 JSON 数组，i 从 1 到 {len(batch)}。")
    return "\n".join(parts)


def enrich_batch(batch):
    try:
        arr = parse_json_array(call_llm(build_prompt(batch)))
        if not arr:
            raise ValueError("JSON 解析失败")
        by_i = {}
        for o in arr:
            try:
                by_i[int(o.get("i"))] = o
            except Exception:
                continue
        out, missing = [], []
        for k, p in enumerate(batch, 1):
            o = by_i.get(k)
            if not o or not o.get("one"):
                out.append(None)
                missing.append(k - 1)
                continue
            tags = [t for t in (o.get("tags") or []) if t in TAG_VOCAB][:4] or ["其他"]
            try:
                score = float(o.get("score", 0))
            except Exception:
                score = 0.0
            score = max(0.0, min(10.0, score))
            if any(w in p["title"] for w in SURVEY_WORDS) or re.search(r"\b(survey|review)\b", p["title"], re.I):
                score = min(score, 7.0)
            res = str(o.get("result", ""))[:120]
            if len(batch) > 1 and not result_ok(res):
                out.append(None)
                missing.append(k - 1)
                continue
            out.append({
                "title_zh": str(o.get("title_zh", ""))[:80],
                "one": str(o.get("one", ""))[:90],
                "problem": str(o.get("problem", ""))[:80],
                "method": str(o.get("method", ""))[:120],
                "result": res,
                "tags": tags,
                "score": round(score, 1),
                "reason": str(o.get("reason", ""))[:60],
                "ai": True,
            })
        if missing:
            for idx in missing:
                out[idx] = enrich_batch([batch[idx]])[0]
        return out
    except Exception as e:
        # 推理模型可能因输出预算被推理占用而截断，二分重试而非整批丢弃
        if len(batch) > 1:
            mid = len(batch) // 2
            return enrich_batch(batch[:mid]) + enrich_batch(batch[mid:])
        _note_fail(e)
        p = batch[0]
        return [{
            "title_zh": "",
            "one": p["title"][:80], "problem": "", "method": "", "result": "",
            "tags": ["其他"], "score": 0, "reason": "AI 提炼失败", "ai": False,
        }]


FAIL_STATS = {}


def _note_fail(exc):
    key = type(exc).__name__
    code = getattr(exc, "code", None) or getattr(exc, "status", None)
    if code:
        key += f" HTTP{code}"
    msg = str(exc)[:60]
    if msg and code is None:
        key += f"({msg})"
    FAIL_STATS[key] = FAIL_STATS.get(key, 0) + 1


def preflight():
    """开跑前先用一次极小请求探活，避免跑完抓取才发现 Key 不能用。"""
    try:
        call_llm("只回复这两个字：可用", retries=1)
        return True, ""
    except Exception as e:
        code = getattr(e, "code", None)
        if code == 402:
            return False, "大模型接口返回 402 Payment Required —— 账户余额不足，需充值后再跑"
        if code == 401:
            return False, "大模型接口返回 401 —— API Key 无效，请检查 DIGEST_API_KEY"
        if code == 429:
            return False, "大模型接口返回 429 —— 请求过于频繁，可稍后重试或调低 DIGEST_WORKERS"
        return False, f"大模型接口不可用（{type(e).__name__}: {str(e)[:120]}）"


def rule_fallback(p):
    """AI 不可用时的规则兜底：保留标题与原始摘要，不做虚构。"""
    return {
        "title_zh": "",
        "one": p["title"][:80],
        "problem": "", "method": "", "result": "",
        "tags": ["其他"], "score": 0, "reason": "未启用 AI 提炼",
        "ai": False,
    }


# ---------------------------------------------------------------- 往期去重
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
                   "count": len(seen), "papers": seen}, f, ensure_ascii=False, indent=0)


def split_repeats(papers, run_date, include_seen=False):
    if include_seen:
        return papers, []
    seen = load_seen()
    new, rep = [], []
    for p in papers:
        rec = seen.get(p["arxiv_id"])
        if rec and rec.get("last") and rec["last"] < run_date:
            p["first_seen"] = rec.get("first", rec["last"])
            rep.append(p)
        else:
            new.append(p)
    return new, rep


def remember(papers, run_date):
    seen = load_seen()
    n = 0
    for p in papers:
        rec = seen.get(p["arxiv_id"])
        if rec is None:
            seen[p["arxiv_id"]] = {"first": run_date, "last": run_date,
                                   "title": p["title"], "journal": p["journal"]}
            n += 1
        elif rec.get("last") != run_date:
            rec["last"] = run_date
            n += 1
    if n:
        save_seen(seen)
    return n


# ---------------------------------------------------------------- 主流程
def resolve_reader(arg, stage, has_key, no_ai=False):
    """确定精读方式：api=调用大模型接口，model=由当前对话模型精读（两阶段）。

    优先级：--no-ai > 命令行 --reader > 交互询问 > 有无 Key 自动判断。
    stage 显式指定 export/merge 时只能是 model。
    """
    if no_ai:
        return "none"          # 规则兜底，不涉及任何模型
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


def build_meta(papers, cats, labels, failed):
    """按分类组生成 journal_meta，export 与完整流程共用。"""
    meta = {}
    for c, lab in zip(cats, labels):
        js = [p for p in papers if p["journal"] == lab]
        dates = sorted({p["date"] for p in js if p["date"]})
        if dates:
            issue_text = f"{dates[0]} ~ {dates[-1]}"
        else:
            issue_text = "抓取失败" if c in failed else "本期无新文章"
        meta[lab] = {"count": len(js), "issues": [], "online": [],
                     "issue_text": issue_text, "failed": failed.get(c, ""),
                     "no_abstract": False}
    return meta


def finalize_and_render(digest, papers, outdir, run_date):
    """收尾：分类标签、排序、写 digest.json、更新去重索引、渲染网页。"""
    for p in papers:
        p["tags"] = [p["cat"]] + [t for t in (p.get("tags") or []) if t != p["cat"]]

    labels = digest["journals"]
    order = {lab: i for i, lab in enumerate(labels)}
    papers.sort(key=lambda p: (order.get(p["journal"], 999), -(p.get("score") or 0)))
    digest["papers"] = papers

    data_dir = os.path.join(outdir, "data", f"arxiv-{run_date}")
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, "digest.json"), "w", encoding="utf-8") as f:
        json.dump(digest, f, ensure_ascii=False, indent=1)
    added = remember(papers, run_date)
    print(f"  去重索引更新：新增 {added} 条（{SEEN_PATH}）")

    from render_html import render_html
    out = render_html(digest, os.path.join(outdir, f"arXiv速览_{run_date}.html"))
    print(f"OK  html={out}")
    return data_dir


def main():
    ap = argparse.ArgumentParser(
        description="arXiv 每日速览：抓取 → 去重 → AI 提炼 → 生成网页")
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"),
                    help="日期标签，决定抓取窗口、文件名与去重基准")
    ap.add_argument("--days", type=int, default=4,
                    help="抓取窗口天数（默认 4，覆盖周末与公告延迟）")
    ap.add_argument("--cats", default="",
                    help="分类，逗号分隔，如 cs.AI,cs.CL；默认 8 个常用 AI 分类；all=全部")
    ap.add_argument("--per-cat", type=int, default=8, help="每个分类最多取多少篇")
    ap.add_argument("--max-total", type=int, default=100, help="总篇数上限，0=不限制")
    ap.add_argument("--include-seen", action="store_true", help="忽略去重，重发已推过的")
    ap.add_argument("--no-ai", action="store_true", help="不调用大模型，走规则兜底")
    ap.add_argument("--outdir", default="", help="网页输出目录，默认当前工作目录")
    ap.add_argument("--data-dir", default="", help="去重索引目录，默认 ~/.arxiv-digest")
    ap.add_argument("--delay", type=float, default=3.0, help="分类之间的请求间隔秒数（arXiv 建议 ≥3）")
    ap.add_argument("--skip-preflight", action="store_true", help="跳过 AI 接口探活")
    ap.add_argument("--reader", choices=["api", "model"], default="",
                    help="精读方式：api=调用大模型接口；model=由当前对话模型精读（两阶段）")
    ap.add_argument("--stage", choices=["all", "export", "merge"], default="all",
                    help="model 模式的阶段：all=自动判断；export=只导任务包；merge=只合并结果")
    ap.add_argument("--batch-size", type=int, default=16, help="model 模式每片论文数")
    args = ap.parse_args()

    global DATA_DIR, SEEN_PATH
    if args.data_dir:
        DATA_DIR = os.path.abspath(os.path.expanduser(args.data_dir))
    SEEN_PATH = os.path.join(DATA_DIR, "seen.json")
    outdir = os.path.abspath(os.path.expanduser(args.outdir or paths.default_outdir()))
    use_ai = not args.no_ai

    # ---- 精读方式：--no-ai > 命令行指定 > 交互询问 > 依据 Key 自动判断 ----
    reader = resolve_reader(args.reader, args.stage,
                            bool(os.environ.get("DIGEST_API_KEY", "").strip()),
                            args.no_ai)
    print(f"  精读方式：{reader}" if reader != "none" else "  精读方式：规则兜底（--no-ai）")

    # ---- model 模式的 merge 阶段：读回当前对话模型写好的卡片并渲染，不重新抓取 ----
    if reader == "model" and args.stage == "merge":
        import model_reader
        digest, hit, missing = model_reader.merge(
            outdir, args.date, tag_vocab=TAG_VOCAB, extra_fields=["abstract_zh"])
        if missing:
            print(f"[merge] ✗ 缺少 {len(missing)} 个结果文件：{missing}")
            print("  请先让当前对话模型完成这些分片，再执行 merge。")
            print(f"STAT|papers=0|ai=0|repeats=0|date={args.date}|stage=merge_failed")
            sys.exit(3)
        papers = digest["papers"]
        digest["model"] = "当前模型精读"
        print(f"[merge] 精读结果 {hit}/{len(papers)} 篇")
        finalize_and_render(digest, papers, outdir, args.date)
        print(f"STAT|papers={len(papers)}|ai={hit}|repeats={digest.get('repeat_skipped', 0)}"
              f"|date={args.date}|stage=merge")
        return

    cats = src.resolve_cats(args.cats)
    cats = [c for c in cats if c]

    print(f"[1/5] 分类：{len(cats)} 个（{', '.join(cats)}）")
    print(f"[2/5] 抓取 arXiv（窗口 {args.days} 天，每类上限 {args.per_cat} 篇）...")
    papers, failed, empty = src.collect(
        cats, args.date, days=args.days, per_cat=args.per_cat, delay=args.delay)
    fetched_total = len(papers)
    papers = src.trim_total(papers, cats, args.max_total)
    if len(papers) < fetched_total:
        print(f"  按 --max-total 截断至 {len(papers)} 篇")

    print("[3/5] 往期去重...")
    papers, repeats = split_repeats(papers, args.date, args.include_seen)
    print(f"  本期新增 {len(papers)} 篇，略过往期 {len(repeats)} 篇")

    labels = [src.group_label(c) for c in cats]
    meta = build_meta(papers, cats, labels, failed)

    # ---- model 模式：导出任务包后交给当前对话模型精读（export 不写去重索引，可安全重跑） ----
    if reader == "model":
        import model_reader
        wdir, tasks = model_reader.export(outdir, args.date, papers, {
            "date": args.date,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "model": "当前模型精读",
            "page_title": "arXiv 每日速览",
            "journal_unit": " 个 arXiv 分类",
            "source_note": "数据来源：arXiv 官方 API（export.arxiv.org）",
            "link_label": "查看原文（arXiv）",
            "interests": INTERESTS,
            "journals": labels,
            "journal_meta": meta,
            "fetched_total": fetched_total,
            "repeat_skipped": len(repeats),
            "repeats": [{"title": p["title"], "journal": p["journal"],
                         "first_seen": p.get("first_seen", ""), "link": p["link"]}
                        for p in repeats],
        }, batch_size=args.batch_size, extra_fields=["abstract_zh"])

        print(f"[4/5] 导出精读任务包 → {wdir}")
        print(f"  {len(papers)} 篇已切成 {len(tasks)} 片，"
              f"另有 {os.path.basename(wdir)}/INSTRUCTIONS.md 说明")
        print("  ▸ 请让当前对话模型按 INSTRUCTIONS.md 逐片精读，结果写成同目录的 out_XX.json")
        print(f"  ▸ 全部写完后执行：--reader model --stage merge --date {args.date}")
        print(f"STAT|papers={len(papers)}|ai=0|repeats={len(repeats)}"
              f"|date={args.date}|stage=export")
        return

    print("[4/5] AI 提炼...")
    ai_ok = 0
    if papers and use_ai and reader == "api":
        if not args.skip_preflight:
            ok, msg = preflight()
            if not ok:
                print(f"  ✗ {msg}")
                print("  已中止：arXiv 抓取成功，但 AI 环节不可用。")
                print("  配置修好后重跑同一命令即可；或加 --no-ai 先出规则版网页；")
                print("  或改用 --reader model 把精读交给当前对话模型。")
                sys.exit(2)
        per_call = int(os.environ.get("DIGEST_BATCH", "4") or 4)
        workers = int(os.environ.get("DIGEST_WORKERS", "4") or 4)
        batches = [papers[i:i + per_call] for i in range(0, len(papers), per_call)]
        results = [None] * len(papers)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {pool.submit(enrich_batch, b): idx * per_call
                    for idx, b in enumerate(batches)}
            for f in as_completed(futs):
                off = futs[f]
                for j, r in enumerate(f.result()):
                    if off + j < len(results):
                        results[off + j] = r
        for p, r in zip(papers, results):
            p.update(r or rule_fallback(p))
            if p.get("ai"):
                ai_ok += 1
        print(f"  AI 成功 {ai_ok}/{len(papers)} 篇")
        if FAIL_STATS:
            detail = "、".join(f"{k}×{v}" for k, v in
                               sorted(FAIL_STATS.items(), key=lambda x: -x[1]))
            print(f"  AI 失败原因：{detail}")
        print("  摘要翻译为中文...")
        from translate import translate_abstracts
        translate_abstracts(papers)
    else:
        for p in papers:
            p.update(rule_fallback(p))
        if papers and not use_ai:
            print(f"  已按 --no-ai 走规则兜底：{len(papers)} 篇")

    digest = {
        "date": args.date,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "model": "rule-based" if not use_ai else os.environ.get("DIGEST_MODEL", "deepseek-flash"),
        "page_title": "arXiv 每日速览",
        "journal_unit": " 个 arXiv 分类",
        "source_note": "数据来源：arXiv 官方 API（export.arxiv.org）",
        "link_label": "查看原文（arXiv）",
        "interests": INTERESTS,
        "journals": labels,
        "journal_meta": meta,
        "papers": papers,
        "fetched_total": fetched_total,
        "repeat_skipped": len(repeats),
        "repeats": [{"title": p["title"], "journal": p["journal"],
                     "first_seen": p.get("first_seen", ""), "link": p["link"]}
                    for p in repeats],
    }

    print("[5/5] 生成网页...")
    finalize_and_render(digest, papers, outdir, args.date)
    print(f"STAT|papers={len(papers)}|ai={ai_ok}|repeats={len(repeats)}|date={args.date}")


if __name__ == "__main__":
    main()
