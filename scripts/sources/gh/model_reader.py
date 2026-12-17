# -*- coding: utf-8 -*-
"""由「当前对话模型」完成精读的两阶段交接工具。

脚本能调 OpenAI 兼容接口，但调不了正在跟你对话的那个模型。要支持后者只能拆两段：

  阶段一 export：抓榜单 → 过滤 → 补 README → 切成 JSON 分片 + INSTRUCTIONS.md
  阶段二 merge ：读回 Agent 写的 out_XX.json，合并进 digest.json 并渲染网页

任务包放 <outdir>/.work/enrich_gh/，可重跑、可续跑。
"""
import json
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

WORK_DIRNAME = "enrich_gh"
PENDING_SUFFIX = ".pending.json"
CARD_FIELDS = ["one", "problem", "how", "use", "watch", "tags", "score", "reason"]


def work_dir(outdir, root=None):
    return os.path.join(root or os.path.join(outdir, ".work"), WORK_DIRNAME)


def pending_path(outdir, date):
    return os.path.join(outdir, "data", date, "digest" + PENDING_SUFFIX)


def _write_instructions(path, batch_size, total, n_batches, tag_vocab, interests):
    lines = [
        "# GitHub 仓库速览卡精读任务",
        "",
        "你是资深开源项目观察者。请为每个仓库写一张「速览卡」，目标是读者只看这几行",
        "就能判断要不要点开、要不要用。",
        "",
        "## 输入",
        "任务文件 `task_XX.json` 是 JSON 数组，每项含 `idx`（全局序号，从 0 起）、",
        "`full_name`、`desc`（官方简介）、`stars`、`lang`、`lic`、`created_at`、`topics`、`readme`（已清洗的 README 摘录）、",
        "`flag`（命中则非空：`nsfw` 受限内容 / `spam` 营销引流；空串表示正常）。",
        "",
        "## 输出",
        "写入同目录的 `out_XX.json`：JSON 数组，**顺序与长度必须与输入完全一致**，每项形如",
        "",
        "```json",
        '{"idx": 0, "one": "...", "problem": "...", "how": "...", "use": "...",',
        ' "watch": "...", "tags": ["CLI 工具","AI Agent"], "score": 7.6, "reason": "..."}',
        "```",
        "",
        "只写合法 JSON 数组，不要 markdown 代码块、不要解释文字。",
        "",
        "## 铁律（违反即视为无效）",
        "",
        "1. `one` 禁止复述官方 description，禁止「一个XX的工具」这种空壳。必须写出它和同类",
        "   项目不一样的地方（具体机制/形态/取舍），并点明谁该用。≤45字。",
        "2. `problem` 说清它替代或补齐了什么，要具体痛点，禁止「提升效率」。≤40字。",
        "3. `how` 必须出现至少一个具体技术名词（语言/框架/算法/关键结构/协议），",
        "   禁止「采用先进技术」「优化架构」。≤60字。",
        "4. `use` 写落地信息：安装方式、依赖、硬件/显存要求、能否直接用于生产。",
        "   禁止「简单易用」。≤50字。",
        "5. `watch` 写风险：许可证限制、维护活跃度、Star 增长异常、实验性/未完成。",
        "   没有明显风险写「暂无明显风险」。≤40字。",
        "6. `reason` 说清今天为什么值得看，禁止「值得关注」「功能强大」等套话。≤25字。",
        "7. `tags` 只能从下方词表选 2-4 个，必须能从 README 内容判定，禁止凭仓库名联想。",
        "8. `score` 校准：6.0=合格工具/教程；7.0=有明确新点且能跑；8.0=解决真实痛点且工程",
        "   成熟/新范式；9.0 及以上极少给。纯清单/教程类上限 6.5；README 缺失或信息不足",
        "   不超过 5.0。同批要拉开区分度，平均分落在 6.5-7.2。",
        "9. 星数高不等于分高：Star 暴涨的新仓若 README 只有宣传语、无代码结构说明，一律降权。",
        "10. 与关注方向的贴合度体现在分数里：" + "、".join(interests) + "。",
        "11. `flag` 字段非空时（`nsfw`=受限内容 / `spam`=营销引流），照常输出这张卡，不许跳过。",
        "    `watch` 首句如实点明性质（如「营销号冲榜，星数不可信」），不复述敏感细节，",
        "    `score` 不超过 5.5。这类仓库留在榜里是为了让人看见榜单被怎么污染。",
        "",
        "## 标签词表（只能用这些）",
        "",
        "、".join(tag_vocab),
        "",
        "## README 缺失时",
        "",
        "`one` 用官方简介的改写，`problem`/`how`/`use` 写「README 缺失」，`watch` 写",
        "「README 缺失，无法判断可用性」，score 不超过 5.0。",
        "",
        "---",
        "",
        f"本批共 {total} 个仓库，已切成 {n_batches} 片，每片最多 {batch_size} 个。",
        "把每片结果写成同名 `out_XX.json`（把 task_XX.json 的 XX 换成 out_ 前缀）。",
        "全部写完后执行合并步骤。",
    ]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def export(outdir, date, papers, digest, batch_size=8, root=None,
           tag_vocab=None, interests=None):
    wdir = work_dir(outdir, root)
    os.makedirs(wdir, exist_ok=True)

    for fn in os.listdir(wdir):        # 清掉上一轮分片与结果，避免新旧混读
        if fn.startswith("task_") or fn.startswith("out_"):
            try:
                os.remove(os.path.join(wdir, fn))
            except OSError:
                pass

    tasks = []
    for i in range(0, len(papers), batch_size):
        chunk = papers[i:i + batch_size]
        items = [{
            "idx": i + k,
            "full_name": p.get("full_name", ""),
            "desc": p.get("desc", ""),
            "stars": p.get("stars", 0),
            "lang": p.get("lang", ""),
            "lic": p.get("lic", ""),
            "created_at": p.get("created_at", ""),
            "topics": p.get("topics", []),
            "readme": p.get("readme", ""),
            "flag": p.get("flag", ""),
            "flag_word": p.get("flag_word", ""),
        } for k, p in enumerate(chunk)]
        fn = f"task_{len(tasks):02d}.json"
        with open(os.path.join(wdir, fn), "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
        tasks.append({"file": fn, "out": f"out_{len(tasks):02d}.json",
                      "count": len(chunk), "range": [i + 1, i + len(chunk)]})

    _write_instructions(os.path.join(wdir, "INSTRUCTIONS.md"), batch_size,
                        len(papers), len(tasks), tag_vocab or [], interests or [])

    with open(os.path.join(wdir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"date": date, "total": len(papers), "batch_size": batch_size,
                   "batches": tasks}, f, ensure_ascii=False, indent=1)

    pend = dict(digest)
    pend["papers"] = papers
    pp = pending_path(outdir, date)
    os.makedirs(os.path.dirname(pp), exist_ok=True)
    with open(pp, "w", encoding="utf-8") as f:
        json.dump(pend, f, ensure_ascii=False, indent=1)
    return wdir, tasks


def merge(outdir, date, root=None, strict=True):
    wdir = work_dir(outdir, root)
    man_path = os.path.join(wdir, "manifest.json")
    if not os.path.exists(man_path):
        raise FileNotFoundError(f"找不到任务包清单：{man_path}（是否还没跑 export 阶段？）")
    with open(man_path, encoding="utf-8") as f:
        man = json.load(f)

    pp = pending_path(outdir, date)
    if not os.path.exists(pp):
        raise FileNotFoundError(f"找不到 pending 数据：{pp}")
    with open(pp, encoding="utf-8") as f:
        digest = json.load(f)
    papers = digest["papers"]

    cards, missing = {}, []
    for b in man.get("batches", []):
        op = os.path.join(wdir, b["out"])
        if not os.path.exists(op):
            missing.append(b["out"])
            continue
        with open(op, encoding="utf-8") as f:
            try:
                arr = json.load(f)
            except json.JSONDecodeError as e:
                missing.append(f"{b['out']}(JSON 解析失败: {e})")
                continue
        for c in arr or []:
            try:
                cards[int(c.get("idx"))] = c
            except (TypeError, ValueError):
                continue

    if missing and strict:
        return digest, len(cards), missing

    hit = 0
    from github_digest import clamp_card      # 与 api 模式共用同一套字数上限
    for i, p in enumerate(papers):
        c = cards.get(i)
        if not c:
            continue
        upd = {k: c.get(k) for k in CARD_FIELDS if k in c}
        if upd.get("tags") is not None:
            upd["tags"] = [str(t) for t in (upd["tags"] or [])][:4] or ["其他"]
        try:
            upd["score"] = round(float(upd.get("score") or 0), 1)
        except (TypeError, ValueError):
            upd["score"] = 0.0
        p.update(clamp_card(upd))
        p["ai"] = True
        hit += 1

    digest["papers"] = papers
    digest.setdefault("page_title", "GitHub 每日热门")
    digest.setdefault("source_note", "数据来源：GitHub 官方 Search API ｜ 星数增量对比本地历史库")
    return digest, hit, missing
