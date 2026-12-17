# -*- coding: utf-8 -*-
"""由「当前模型自身」完成精读的两阶段交接工具。

背景：脚本能调用 OpenAI 兼容接口，但没法调用「正在跟你对话的这个模型」。
要支持后者，只能把工作拆成两段，中间由 Agent 接手：

  阶段一 export：抓取 → 去重 → 补作者 → 把待精读的论文切成 JSON 分片，
                  每片配一份 INSTRUCTIONS.md 说明，让 Agent 照着做。
  阶段二 merge ：Agent 把精读结果写成 out_XX.json，本模块读回来合并进
                  digest.json，再渲染网页。

两个阶段的文件都放在 .work/enrich_* 下，重复执行安全（可重跑、可续跑）。
"""
import json
import os

import tag_vocab

WORK_DIRNAME = "enrich_sci"
# 与中文核心流水线共用 outdir/data/<date>/，pending 必须按来源区分，
# 否则先跑的源会被后跑的源覆盖（两条流水线都叫 digest.pending.json）。
PENDING_SUFFIX = ".sci.pending.json"

# 速读卡片字段（与 skill 内置提示词的铁律一致）
CARD_FIELDS = ["title_zh", "one", "problem", "method", "result", "tags", "score", "reason"]


def work_dir(outdir, root=None):
    """任务包目录：默认 <outdir>/.work/enrich_cn/"""
    base = root or os.path.join(outdir, ".work")
    return os.path.join(base, WORK_DIRNAME)


def pending_path(outdir, date):
    return os.path.join(outdir, "data", date, "digest" + PENDING_SUFFIX)


def _write_instructions(path, batch_size, total, n_batches, vocab=None, added=None):
    """写出给 Agent 看的精读说明。措辞与 skill 内置 SCI 提示词保持一致。

    vocab 为空时用基础词表；added 是本轮按摘要自动拓展出来的标签，会单独列一节，
    并说明它们与基础词表同等可用（否则 Agent 只会认死基础词表，拓展就白做了）。
    """
    vocab = list(vocab or tag_vocab.BASE)
    added = added or {}
    lines = [
        "# SCI 论文速读卡片精读任务",
        "",
        "你是计算机领域的资深审稿人（熟悉 CV/NLP/系统/安全等子方向）。",
        "请为每篇英文论文写一张「中文速读卡片」，目标是读者只看这几行就能判断是否值得读原文。",
        "",
        "## 输入",
        "任务文件：`task_XX.json`，是一个 JSON 数组，每项含 `idx`（全局序号，从 0 起）、",
        "`journal`、`title`、`abstract`（英文原文摘要）。",
        "",
        "## 输出",
        "写入同目录的 `out_XX.json`：JSON 数组，**顺序与长度必须与输入完全一致**，每项：",
        "",
        "```json",
        '{"idx": 0, "title_zh": "中文标题", "one": "...", "problem": "...", "method": "...",',
        ' "result": "...", "tags": ["大模型","安全"], "score": 7.5, "reason": "...",',
        ' "abstract_zh": "中文摘要译文"}',
        "```",
        "",
        "必须只写合法 JSON 数组，不要 markdown 代码块、不要任何解释文字。",
        "",
        "## 铁律（违反即视为无效）",
        "",
        "1. `title_zh` 把英文标题译成准确的中文标题，不要意译过头，术语要准。",
        "2. `one` 禁止复述标题，禁止「提出X，提升Y」句式。必须写出该文独特做法",
        "   （具体机制名/关键技术选择）以及它实际换来什么。≤45字。",
        "3. `result` 必须写成**不看原文也能看懂**的句子：说清「哪个指标 + 在什么数据集/场景",
        "   + 升还是降 + 数值 + 单位」。",
        "   - 反面（禁止）：+3.5/2.2pp；5.8M/11.7G —— 只有缩写和数字堆叠。",
        "   - 正面：在 COCO 与 ADE20K 上，mAP 分别提升 3.5 和 2.2 个百分点，",
        "     模型仅 5.8M 参数、推理 11.7G FLOPs。",
        "   - 多组结果只详写最关键的两组，其余用「等」概括；没有数字时写「未给量化结果」。",
        "   - `result` 里必须出现中文说明词（如「准确率」「时延」「参数量」「百分点」「F1」）。≤60字。",
        "4. `method` 至少包含一个具体技术名词（模型名/算法名/框架名/关键结构），",
        "   禁止「构建框架」「优化策略」「提出方法」这类空壳。≤60字。",
        "5. `reason` 说清为什么值得读、或为什么降权，禁止「方法创新」「效果显著」",
        "   「系统性强」「有一定价值」等套话。≤25字。",
        "6. `tags` 必须能从摘要内容直接判定，禁止凭标题联想。只能从下方词表中选 2-4 个。",
        "7. `score` 校准：6.0=常规增量改进；7.0=有明确新点且验证充分；8.0=新问题或新范式、",
        "   实验扎实；9.0 及以上极少给。综述类上限 7.0，纯工程调优/应用类上限 6.5，",
        "   摘要信息不足的不超过 5.0。同批内要拉开区分度，平均分落在 6.5-7.2。",
        "8. `problem` ≤35字，说清该文要解决的具体痛点。",
        "9. `abstract_zh` 把英文摘要完整译成中文（学术表述自然，可 200-350 字）。",
        "   若输入 abstract 为空字符串，则填 \"\"。",
        "",
        "## 标签词表（只能用这些）",
        "",
    ]
    lines += tag_vocab.wrap_vocab([t for t in vocab if t not in added])
    if added:
        lines += [
            "",
            "## 本期按摘要关键词自动拓展的标签（与上方词表同等可用）",
            "",
        ]
        lines += tag_vocab.wrap_vocab(list(added))
        lines += [
            "",
            "拓展项是因为本期有足够多的论文涉及这些方向（控制理论、通信、信息论与编码等），",
            "基础词表覆盖不到才补进来的。摘要确实属于这些方向的，就直接用它们，不要退回「其他」。",
        ]
    lines += [
        "",
        "## 关注方向（贴合度体现在分数里）",
        "",
        "大模型与智能体、检索增强生成、AI for Science、具身智能、端侧与边缘推理、",
        "知识图谱与本体、多模态、可信AI与安全",
        "",
        "---",
        "",
        f"本批共 {total} 篇，已切成 {n_batches} 片，每片最多 {batch_size} 篇。",
        "把每片的结果写到同名的 `out_XX.json`（把 task_XX.json 里的 XX 换成 out_ 前缀）。",
        "全部写完后回到本目录执行合并步骤。",
    ]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def export(outdir, date, papers, digest, batch_size=16, root=None, extra_fields=None,
           vocab=None):
    """阶段一：把待精读论文切成 JSON 分片，写出任务包与 pending 数据。

    extra_fields：额外要写进任务分片的字段名列表（如 SCI 版的 title_zh/abstract_zh）。
    vocab：(vocab, added) 二元组，由 tag_vocab.extend() 给出；不传则现场算。
    返回任务包目录路径。
    """
    wdir = work_dir(outdir, root)
    os.makedirs(wdir, exist_ok=True)
    if vocab is None:
        vocab = tag_vocab.extend(papers, date)
    vocab_list, vocab_added = vocab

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
                        batch_size, len(papers), len(tasks),
                        vocab=vocab_list, added=vocab_added)

    with open(os.path.join(wdir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"date": date, "total": len(papers), "batch_size": batch_size,
                   "batches": tasks,
                   "tag_vocab": vocab_list,
                   "tag_vocab_added": {k: v["hits"] for k, v in vocab_added.items()}},
                  f, ensure_ascii=False, indent=1)

    # pending：merge 阶段据此还原完整的 digest 结构
    pend = dict(digest)
    pend["papers"] = papers
    pp = pending_path(outdir, date)
    os.makedirs(os.path.dirname(pp), exist_ok=True)
    with open(pp, "w", encoding="utf-8") as f:
        json.dump(pend, f, ensure_ascii=False, indent=1)

    return wdir, tasks


def merge(outdir, date, root=None, strict=True, extra_fields=None):
    """阶段二：读回各 out_XX.json，合并进 pending 数据，返回 (digest, 命中数, 缺片列表)。

    strict=True 时缺片即报错（返回缺片清单）；strict=False 则用已有内容兜底。
    extra_fields：除标准卡片字段外，额外要回填的字段名列表（如 SCI 版的 title_zh）。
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
    # 词表以 export 时随任务包交付的那份为准（含本期自动拓展项）；
    # 老任务包没有该字段时退化为「基础 + 已学到」的词表。
    vocab = man.get("tag_vocab")
    if not vocab:
        vocab = tag_vocab.BASE[:-1] + sorted(tag_vocab.load_learned()) + ["其他"]
    bad_tags = {}
    hit = 0
    for i, p in enumerate(papers):
        c = cards.get(i)
        if not c:
            continue
        upd = {k: c.get(k) for k in fields if k in c}
        if upd.get("tags") is not None:
            clean, dropped = tag_vocab.validate_tags(upd["tags"], vocab)
            for t in dropped:
                bad_tags[t] = bad_tags.get(t, 0) + 1
            upd["tags"] = clean
        try:
            upd["score"] = round(float(upd.get("score") or 0), 1)
        except (TypeError, ValueError):
            upd["score"] = 0.0
        p.update(upd)
        p["ai"] = True
        hit += 1

    if bad_tags:
        detail = "、".join(f"{k}×{v}" for k, v in
                           sorted(bad_tags.items(), key=lambda x: -x[1])[:6])
        print(f"  ⚠ {sum(bad_tags.values())} 个标签越出词表，已归到「其他」：{detail}")

    digest["papers"] = papers
    digest["model"] = digest.get("model") or "当前模型精读"
    return digest, hit, missing
