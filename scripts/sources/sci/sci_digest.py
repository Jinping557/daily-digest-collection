# -*- coding: utf-8 -*-
"""SCI 计算机期刊周报主流程。

用法：
  python sci_digest.py                          # 默认 1-2 区、近 7 天、每刊 10 篇
  python sci_digest.py --zones 1                # 只看 1 区
  python sci_digest.py --zones 1,2,3,4          # 全部 490 本
  python sci_digest.py --journals-limit 6       # 调试：只跑前 6 本
  python sci_digest.py --include-seen           # 忽略往期去重
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import paths  # noqa: E402

paths.load_dotenv()

import sci_source as src                                    # noqa: E402
from journal_digest import (                                # noqa: E402
    call_llm, parse_json_array, TAG_VOCAB, INTERESTS,
    SURVEY_WORDS, result_ok,
)

# 去重索引放在用户主目录（默认 ~/.sci-digest），换工作目录也不会重发旧文
DATA_DIR = paths.default_data_dir()
SEEN_PATH = os.path.join(DATA_DIR, "sci_seen.json")
PER_CALL = 4
WORKERS = 4

PROMPT_HEAD = """你是计算机领域的资深审稿人。下面是刚上线的 SCI 期刊论文，摘要多为英文。请输出**中文**速读卡片，读者只看几行就能判断是否值得读原文。只输出 JSON 数组，不要解释、不要代码块。

铁律（违反即无效）：
1. one 禁止复述标题、禁止"提出X提升Y"句式，须写出该文独特做法与实际收益，用中文。
2. result 必须写清「指标名 + 数据集/场景 + 升降 + 数值 + 单位」，数字须取自摘要；无数字写"未给量化结果"。
3. method 至少含一个具体技术名词（模型名/算法名/框架/关键结构），禁"提出方法""优化框架"空壳。
4. reason 说清为何值得读或为何降权，禁"方法创新""效果显著""有一定价值"等套话。
5. tags 从词表选 2-4 个，须能由摘要内容判定。
6. score 校准：6.0=常规增量；7.0=有新点且验证充分；8.0=新问题/新范式、实验扎实；9.0+极少给。综述上限 7.0，工程调优上限 6.5，仅凭标题不足判断的不超过 5.0。同批拉开区分度，平均分落在 6.5-7.2。期刊分区与影响因子可作参考但不直接等于分数。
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
            f"\n【第{k}篇】\n期刊：{p['journal']}（中科院{p['zone']}区"
            f"{'，Top' if p.get('top') else ''}，IF {p.get('impact','-')}）\n"
            f"标题：{p['title']}\n摘要：{p['abstract'][:1500]}")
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
        if len(batch) > 1:
            mid = len(batch) // 2
            return enrich_batch(batch[:mid]) + enrich_batch(batch[mid:])
        _note_fail(e)
        p = batch[0]
        return [{
            "one": p["title"][:80], "problem": "", "method": "", "result": "",
            "tags": ["其他"], "score": 0, "reason": "AI 提炼失败", "ai": False,
        }]


# AI 阶段失败原因统计：异常若被静默吞掉，用户只会看到"提炼失败"，
# 却分不清是余额不足、限流，还是真在 JSON 格式上翻了车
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
    """开跑前先用一次极小请求探活，避免跑完几百本刊才发现 Key 不能用了。"""
    try:
        call_llm('只回复这两个字：可用', retries=1)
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
        rec = seen.get(p["doi"])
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
        rec = seen.get(p["doi"])
        if rec is None:
            seen[p["doi"]] = {"first": run_date, "last": run_date,
                              "title": p["title"], "journal": p["journal"]}
            n += 1
        elif rec.get("last") != run_date:
            rec["last"] = run_date
            n += 1
    if n:
        save_seen(seen)
    return n


# ---------------------------------------------------------------- 主流程
def resolve_reader(arg, stage, has_key):
    """确定精读方式：api=调用大模型接口，model=由当前对话模型精读（两阶段）。

    优先级：命令行 --reader > 交互询问 > 有无 Key 自动判断。
    stage 显式指定 export/merge 时只能是 model。
    """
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
    ap = argparse.ArgumentParser(
        description="SCI 计算机期刊每日速览：抓取 → 补摘要 → 去重 → AI 提炼 → 生成网页")
    ap.add_argument("--days", type=int, default=2,
                    help="Crossref 抓取窗口天数，日更用 2（含补登记延迟）")
    ap.add_argument("--per-journal", type=int, default=10)
    ap.add_argument("--zones", default="1,2,3,4")
    ap.add_argument("--journals-limit", type=int, default=0, help="调参用：只跑前 N 本刊")
    ap.add_argument("--include-seen", action="store_true", help="忽略去重，重发已推过的")
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    ap.add_argument("--xlsx", default="", help="期刊目录 xlsx，默认用 skill 内置那份")
    ap.add_argument("--outdir", default="", help="网页输出目录，默认当前工作目录")
    ap.add_argument("--data-dir", default="", help="去重索引目录，默认 ~/.sci-digest")
    ap.add_argument("--skip-preflight", action="store_true",
                    help="跳过 AI 接口探活（默认会先试一次小请求）")
    ap.add_argument("--reader", choices=["api", "model"], default="",
                    help="精读方式：api=调用大模型接口；model=由当前对话模型精读（两阶段）")
    ap.add_argument("--stage", choices=["all", "export", "merge"], default="all",
                    help="model 模式的阶段：all=自动判断；export=只导任务包；merge=只合并结果")
    ap.add_argument("--batch-size", type=int, default=12, help="model 模式每片论文数")
    args = ap.parse_args()

    global SEEN_PATH, DATA_DIR
    if args.data_dir:
        DATA_DIR = os.path.abspath(os.path.expanduser(args.data_dir))
    SEEN_PATH = os.path.join(DATA_DIR, "sci_seen.json")

    outdir = os.path.abspath(os.path.expanduser(args.outdir or os.getcwd()))

    # ---- 精读方式：命令行指定 > 交互询问 > 依据 Key 是否存在自动判断 ----
    reader = resolve_reader(args.reader, args.stage,
                            bool(os.environ.get("DIGEST_API_KEY", "")))
    print(f"  精读方式：{reader}")

    # ---- model 模式的 merge 阶段：读回 Agent 写好的卡片并渲染，不重新抓取 ----
    if reader == "model" and args.stage == "merge":
        import model_reader
        from render_html import render_html
        digest, hit, missing = model_reader.merge(outdir, args.date,
                                                   extra_fields=["abstract_zh"])
        if missing:
            print(f"[merge] ✗ 缺少 {len(missing)} 个结果文件：{missing}")
            print("  请先完成这些分片，再执行 merge。")
            print("STAT|papers=0|ai=0|repeats=0|date=%s|stage=merge_failed" % args.date)
            sys.exit(3)
        papers = digest["papers"]
        order = digest.get("journals", [])
        failed = digest.get("failed_journals") or {}
        meta = {}
        for name in order:
            js = [p for p in papers if p["journal"] == name]
            dates = sorted({p["date"] for p in js if p.get("date")})
            err = failed.get(name, "")
            if err:
                iv = f"抓取失败（{err}）"
            else:
                iv = f"{dates[0]} ~ {dates[-1]}" if dates else "本期无新文章"
            meta[name] = {"count": len(js), "issues": [], "online": [],
                          "issue_text": iv, "failed": err, "no_abstract": False}
        digest["journal_meta"] = meta
        digest["model"] = "当前模型精读"
        data_dir = os.path.join(outdir, "data", f"sci-{args.date}")
        os.makedirs(data_dir, exist_ok=True)
        with open(os.path.join(data_dir, "digest.json"), "w", encoding="utf-8") as f:
            json.dump(digest, f, ensure_ascii=False, indent=1)
        added = remember(papers, args.date)
        print(f"[merge] 精读结果 {hit}/{len(papers)} 篇，去重索引新增 {added} 条")
        out = render_html(digest, os.path.join(outdir, f"SCI期刊速览_{args.date}.html"))
        print(f"OK  html={out}")
        print(f"STAT|papers={len(papers)}|ai={hit}|repeats={digest.get('repeat_skipped', 0)}"
              f"|date={args.date}|stage=merge")
        return

    xlsx = args.xlsx or paths.default_xlsx()

    zones = tuple(int(x) for x in args.zones.split(",") if x.strip())
    journals = src.load_journals(zones=zones, xlsx=xlsx)
    if args.journals_limit:
        journals = journals[:args.journals_limit]
    print(f"[1/5] 期刊目录：{len(journals)} 本（分区 {zones}）｜{os.path.basename(xlsx)}")

    print(f"[2/5] Crossref 抓取（近 {args.days} 天窗口，配合去重即日更）...")
    papers, empty, failed = src.collect(journals, days=args.days, per_journal=args.per_journal)
    fetched_total = len(papers)
    if failed:
        print(f"  ⚠ {len(failed)} 本刊抓取失败（不计入「本期无新文章」，稍后单独上报）")
        for name, err in list(failed.items())[:10]:
            print(f"     {name}: {err}")

    print("[3/5] 补全摘要...")
    papers = src.fill_abstracts(papers)
    print(f"  有摘要 {len(papers)}/{fetched_total} 篇")

    papers, repeats = split_repeats(papers, args.date, args.include_seen)
    print(f"  本期新增 {len(papers)} 篇，略过往期 {len(repeats)} 篇")

    # ---- model 模式：导出任务包后交给当前对话模型精读 ----
    if reader == "model":
        import model_reader
        import tag_vocab
        # 词表按本期摘要自动拓展（控制理论/通信/信息论与编码等基础词表覆盖不到的
        # 方向），拓展项随任务包交付，merge 阶段据此校验标签
        print("[4/5] 标签词表...")
        vocab = tag_vocab.extend(papers, args.date, data_dir=DATA_DIR)
        order = [j["name"] for j in journals]
        # 预置 journal_meta：merge 阶段会按最终论文重算 count/issue_text，
        # 但「抓取失败」的刊必须带上失败原因，否则会与「本期无新文章」混淆
        jmeta0 = {}
        for name in order:
            js = [p for p in papers if p["journal"] == name]
            dates = sorted({p["date"] for p in js if p.get("date")})
            iv = f"{dates[0]} ~ {dates[-1]}" if dates else "本期无新文章"
            jmeta0[name] = {"count": len(js), "issues": [], "online": [],
                            "issue_text": iv, "failed": failed.get(name, ""),
                            "no_abstract": False}
        wdir, tasks = model_reader.export(outdir, args.date, papers, {
            "date": args.date,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "model": "当前模型精读",
            "page_title": "SCI 计算机期刊速览",
            "journal_unit": " SCI 期刊（全目录 1-4 区）",
            "source_note": "数据来源：Crossref + Semantic Scholar ｜ 期刊目录：中科院 2025 分区",
            "link_label": "查看原文（DOI）",
            "interests": INTERESTS,
            "journals": order,
            "journal_meta": jmeta0,
            "failed_journals": failed,
            "fetched_total": fetched_total,
            "repeat_skipped": len(repeats),
            "repeats": [{"title": p["title"], "journal": p["journal"],
                         "first_seen": p.get("first_seen", ""), "link": p["link"]}
                        for p in repeats],
        }, batch_size=args.batch_size, extra_fields=["abstract_zh"], vocab=vocab)

        print(f"[5/5] 导出精读任务包 → {wdir}")
        print(f"  {len(papers)} 篇已切成 {len(tasks)} 片，另有 INSTRUCTIONS.md 说明")
        print("  ▸ 请让当前对话模型按 INSTRUCTIONS.md 逐片精读，结果写成同目录的 out_XX.json")
        print(f"  ▸ 全部写完后执行：--reader model --stage merge --date {args.date}")
        print("STAT|papers=%d|ai=0|repeats=%d|date=%s|stage=export" %
              (len(papers), len(repeats), args.date))
        return

    print("[4/5] AI 提炼...")
    if papers and not args.skip_preflight:
        ok, msg = preflight()
        if not ok:
            print(f"  ✗ {msg}")
            print("  已中止：Crossref 抓取与摘要补全都成功了，但 AI 环节不可用。")
            print("  配置修好后重跑同一条命令即可，抓取结果不会浪费。")
            sys.exit(2)
    batches = [papers[i:i + PER_CALL] for i in range(0, len(papers), PER_CALL)]
    results = [None] * len(papers)
    if batches:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            futs = {pool.submit(enrich_batch, b): idx * PER_CALL
                    for idx, b in enumerate(batches)}
            for f in as_completed(futs):
                off = futs[f]
                for j, r in enumerate(f.result()):
                    if off + j < len(results):
                        results[off + j] = r
    ai_ok = 0
    for p, r in zip(papers, results):
        p.update(r or {})
        if p.get("ai"):
            ai_ok += 1
        # 分区/影响因子作为可筛选标签
        badges = [f"{p['zone']}区"]
        if p.get("top"):
            badges.append("Top")
        p["tags"] = badges + [t for t in (p.get("tags") or []) if t not in badges]
    print(f"  AI 成功 {ai_ok}/{len(papers)} 篇")
    if FAIL_STATS:
        detail = "、".join(f"{k}×{v}" for k, v in
                           sorted(FAIL_STATS.items(), key=lambda x: -x[1]))
        print(f"  AI 失败原因：{detail}")
        if any("402" in k or "401" in k for k in FAIL_STATS):
            print("  ⚠ 鉴权/余额类错误占主导，剩余篇目的提炼结果不可信，"
                  "建议修复后重跑并加 --include-seen")

    print("  摘要翻译为中文...")
    from sci_translate import translate_abstracts
    translate_abstracts(papers)

    # 组装 digest（复用中文刊渲染器的数据结构）
    order = [j["name"] for j in journals]
    papers.sort(key=lambda p: (order.index(p["journal"]) if p["journal"] in order else 999,
                               -(p.get("score") or 0)))
    meta = {}
    for j in journals:
        js = [p for p in papers if p["journal"] == j["name"]]
        dates = sorted({p["date"] for p in js if p["date"]})
        err = failed.get(j["name"], "")
        if err:
            iv = f"抓取失败（{err}）"
        else:
            iv = f"{dates[0]} ~ {dates[-1]}" if dates else "本期无新文章"
        meta[j["name"]] = {"count": len(js), "issues": [], "online": [],
                           "issue_text": iv, "failed": err, "no_abstract": False}

    digest = {
        "date": args.date,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "model": os.environ.get("DIGEST_MODEL", "deepseek-flash"),
        "page_title": "SCI 计算机期刊速览",
        "journal_unit": " SCI 期刊（全目录 1-4 区）",
        "source_note": "数据来源：Crossref + Semantic Scholar ｜ 期刊目录：中科院 2025 分区",
        "link_label": "查看原文（DOI）",
        "interests": INTERESTS,
        "journals": order,
        "journal_meta": meta,
        "papers": papers,
        "fetched_total": fetched_total,
        "repeat_skipped": len(repeats),
        "repeats": [{"title": p["title"], "journal": p["journal"],
                     "first_seen": p.get("first_seen", ""), "link": p["link"]}
                    for p in repeats],
    }
    data_dir = os.path.join(outdir, "data", f"sci-{args.date}")
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, "digest.json"), "w", encoding="utf-8") as f:
        json.dump(digest, f, ensure_ascii=False, indent=1)
    added = remember(papers, args.date)
    print(f"  去重索引更新：新增 {added} 条（{SEEN_PATH}）")

    print("[5/5] 生成网页...")
    from render_html import render_html
    out = render_html(digest, os.path.join(outdir, f"SCI期刊速览_{args.date}.html"))
    print(f"OK  html={out}")
    print(f"STAT|papers={len(papers)}|ai={ai_ok}|repeats={len(repeats)}|date={args.date}")


if __name__ == "__main__":
    main()
