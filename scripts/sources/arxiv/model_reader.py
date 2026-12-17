# -*- coding: utf-8 -*-
"""由「当前模型自身」完成精读的两阶段交接工具（arXiv 版）。

背景：脚本能调用 OpenAI 兼容接口，但没法调用「正在跟你对话的这个模型」。
要支持后者，只能把工作拆成两段，中间由 Agent 接手：

  阶段一 export：抓取 → 去重 → 把待精读的论文切成 JSON 分片，
                  每片配一份 INSTRUCTIONS.md 说明，让 Agent 照着做。
  阶段二 merge ：Agent 把精读结果写成 out_XX.json，本模块读回来合并进
                  digest.json，再渲染网页。

两个阶段的文件都放在 .work/enrich_arxiv 下，重复执行安全（可重跑、可续跑）。
"""
import json
import os

WORK_DIRNAME = "enrich_arxiv"
PENDING_SUFFIX = ".pending.json"

# 速读卡片字段（与 arxiv_digest.py 内置提示词的铁律一致）
CARD_FIELDS = ["title_zh", "one", "problem", "method", "result", "tags", "score", "reason"]


def work_dir(outdir, root=None):
    """任务包目录：默认 <outdir>/.work/enrich_arxiv/"""
    base = root or os.path.join(outdir, ".work")
    return os.path.join(base, WORK_DIRNAME)


def pending_path(outdir, date):
    return os.path.join(outdir, "data", f"arxiv-{date}", "digest" + PENDING_SUFFIX)


def _write_instructions(path, batch_size, total, n_batches):
    """写出给 Agent 看的精读说明。措辞与 arxiv_digest.py 内置提示词保持一致。"""
    lines = [
        "# arXiv 论文速读卡片精读任务",
        "",
        "你是计算机领域的资深审稿人。下面是刚上线的 arXiv 预印本论文，摘要为英文。",
        "请为每篇论文写一张中文「速读卡片」，目标是读者只看这几行就能判断是否值得读原文。",
        "",
        "## 输入",
        "任务文件：`task_XX.json`，是一个 JSON 数组，每项含 `idx`（全局序号，从 0 起）、",
        "`journal`（分类组名）、`title`（英文标题）、`abstract`（英文摘要）。",
        "",
        "## 输出",
        "写入同目录的 `out_XX.json`：JSON 数组，**顺序与长度必须与输入完全一致**，每项形如",
        "",
        '```json',
        '{"idx": 0, "title_zh": "...", "one": "...", "problem": "...", "method": "...",',
        ' "result": "...", "abstract_zh": "...", "tags": ["大模型","安全"], "score": 7.5, "reason": "..."}',
        '```',
        "",
        "必须只写合法 JSON 数组，不要 markdown 代码块、不要任何解释文字。",
        "",
        "## 字段说明",
        "",
        "- `title_zh`：标题的中文译名，≤40字，术语准确、不加书名号、末尾不加句号。",
        "- `one`：一句话结论，≤45字。",
        "- `problem`：要解决的具体痛点，≤35字。",
        "- `method`：方法要点，≤60字。",
        "- `result`：结果，≤60字，须含中文指标说明。",
        "- `abstract_zh`：摘要的完整中文翻译，忠实原文、不增删、不总结；保留数字、单位、",
        "  数据集名、模型名（如 ResNet、ImageNet 不译）；学术书面语、术语统一。",
        "  空间不够可略去，但不要写半句。",
        "- `tags`：2-4 个标签，只能从下方词表中选。",
        "- `score`：0-10 评分，一位小数。",
        "- `reason`：≤25字，说清为何值得读或为何降权。",
        "",
        "## 铁律（违反即视为无效）",
        "",
        "1. `one` 禁止复述标题，禁止「提出X，提升Y」句式。必须写出该文独特做法",
        "   （具体机制名/关键技术选择）以及它实际换来什么。",
        "2. `result` 必须写成**不看原文也能看懂**的句子：说清「哪个指标 + 在什么数据集/场景",
        "   + 升还是降 + 数值 + 单位」，数字须取自摘要；没有数字时写「未给量化结果」。",
        "   - 反面（禁止）：DUO+3.5/2.2pp —— 只有缩写和数字堆叠。",
        "   - 正面：在两个数据集上检测精度分别提升 3.5 和 2.2 个百分点。",
        "3. `method` 至少包含一个具体技术名词（模型名/算法名/框架名/关键结构），",
        "   禁止「构建框架」「优化策略」「提出方法」这类空壳。",
        "4. `reason` 禁止「方法创新」「效果显著」「有一定价值」等套话。",
        "5. `tags` 必须能从摘要内容直接判定，禁止凭标题联想。",
        "6. `score` 校准：**预印本未经同行评审，仅凭摘要判断，评分应更保守。**",
        "   6.0=常规增量；7.0=有新点且验证充分；8.0=新问题/新范式、实验扎实；",
        "   9.0 及以上极少给。综述类上限 7.0，工程调优上限 6.5，仅凭标题不足判断的不超过 5.0。",
        "   同批内要拉开区分度，平均分落在 6.3-7.0。",
        "",
        "## 标签词表（只能用这些）",
        "",
        "大模型、智能体、多模态、计算机视觉、自然语言处理、知识图谱、推荐系统、",
        "图神经网络、强化学习、联邦学习、隐私保护、安全、区块链、水印、边缘计算、",
        "体系结构、存储、网络、性能优化、软件工程、程序分析、数据库、物联网、",
        "机器人、自动驾驶、语音、信息检索、时序预测、多目标优化、医学影像、",
        "故障诊断、生物信息、图计算、生成模型、扩散模型、对齐、推理、代码生成、",
        "量子计算、其他",
        "",
        "## 关注方向（贴合度体现在分数里）",
        "",
        "大语言模型与智能体、多模态与生成模型、计算机视觉、数据安全与隐私、",
        "系统、网络与体系结构",
        "",
        "## 摘要为空时",
        "",
        "`title_zh` 照常翻译，`one` 写标题的简要改写，`problem`/`method`/`result` 写",
        "「摘要缺失」，`abstract_zh` 留空字符串，tags 用 [\"其他\"]，score 不超过 5.0。",
        "",
        "---",
        "",
        f"本批共 {total} 篇，已切成 {n_batches} 片，每片最多 {batch_size} 篇。",
        "把每片的结果写到同名的 `out_XX.json`（把 task_XX.json 里的 XX 换成 out_ 前缀）。",
        "全部写完后回到本目录执行合并步骤。",
    ]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def export(outdir, date, papers, digest, batch_size=16, root=None, extra_fields=None):
    """阶段一：把待精读论文切成 JSON 分片，写出任务包与 pending 数据。

    extra_fields：额外要写进任务分片的字段名列表。
    返回 (任务包目录, 分片清单)。
    """
    wdir = work_dir(outdir, root)
    os.makedirs(wdir, exist_ok=True)

    # 清掉上一轮的分片与结果，避免新旧混读
    for fn in os.listdir(wdir):
        if fn.startswith("task_") or fn.startswith("out_"):
            try:
                os.remove(os.path.join(wdir, fn))
            except OSError:
                pass

    tasks = []
    for i in range(0, len(papers), batch_size):
        chunk = papers[i:i + batch_size]
        items = []
        for k, p in enumerate(chunk):
            item = {
                "idx": i + k,
                "journal": p.get("journal", ""),
                "title": p.get("title", ""),
                "abstract": (p.get("abstract") or "")[:1800],
            }
            for f in (extra_fields or []):
                item[f] = p.get(f, "")
            items.append(item)
        fn = f"task_{len(tasks):02d}.json"
        with open(os.path.join(wdir, fn), "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
        tasks.append({"file": fn, "out": f"out_{len(tasks):02d}.json",
                      "count": len(chunk), "range": [i + 1, i + len(chunk)]})

    _write_instructions(os.path.join(wdir, "INSTRUCTIONS.md"),
                        batch_size, len(papers), len(tasks))

    with open(os.path.join(wdir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"date": date, "total": len(papers), "batch_size": batch_size,
                   "batches": tasks}, f, ensure_ascii=False, indent=1)

    # pending：merge 阶段据此还原完整的 digest 结构（export 不写去重索引，可安全重跑）
    pend = dict(digest)
    pend["papers"] = papers
    pp = pending_path(outdir, date)
    os.makedirs(os.path.dirname(pp), exist_ok=True)
    with open(pp, "w", encoding="utf-8") as f:
        json.dump(pend, f, ensure_ascii=False, indent=1)

    return wdir, tasks


def merge(outdir, date, root=None, strict=True, tag_vocab=None, extra_fields=None):
    """阶段二：读回各 out_XX.json，合并进 pending 数据，返回 (digest, 命中数, 缺片列表)。

    strict=True 时缺片即报错（返回缺片清单）；strict=False 则用已有内容兜底。
    tag_vocab：标签词表，用于过滤非法标签（arxiv_digest.py 传 llm.TAG_VOCAB）。
    extra_fields：除卡片字段外，额外要回填的字段名列表（如 abstract_zh）。
    """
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

    cards = {}
    missing = []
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
                idx = int(c.get("idx"))
            except (TypeError, ValueError):
                continue
            cards[idx] = c

    if missing and strict:
        return digest, len(cards), missing

    fields = list(CARD_FIELDS) + list(extra_fields or [])
    vocab = set(tag_vocab or [])
    hit = 0
    for i, p in enumerate(papers):
        c = cards.get(i)
        if not c:
            continue
        upd = {k: c.get(k) for k in fields if k in c}
        if upd.get("tags") is not None:
            ts = [str(t) for t in (upd["tags"] or [])]
            if vocab:
                ts = [t for t in ts if t in vocab]
            upd["tags"] = ts[:4] or ["其他"]
        try:
            upd["score"] = round(float(upd.get("score") or 0), 1)
        except (TypeError, ValueError):
            upd["score"] = 0.0
        upd["score"] = max(0.0, min(10.0, upd["score"]))
        for k in ("title_zh", "one", "problem", "method", "result", "reason", "abstract_zh"):
            if k in upd:
                upd[k] = str(upd[k] or "")
        p.update(upd)
        p["ai"] = True
        hit += 1

    digest["papers"] = papers
    digest["model"] = digest.get("model") or "当前模型精读"
    return digest, hit, missing
