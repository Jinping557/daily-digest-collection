# -*- coding: utf-8 -*-
"""对 digest.json 中标记为「其他」的论文做定向重打标签（保留已有摘要与评分）。"""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402

paths.load_dotenv()
from journal_digest import TAG_VOCAB, call_llm, parse_json_array  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = paths.default_outdir()  # 默认当前工作目录，可用 CN_OUTDIR 覆盖
PER_CALL = 4   # 推理模型：批量过大会导致输出被推理 token 挤占而截断

PROMPT = """请为下面每篇论文重新判定主题标签（2-4 个）。只输出 JSON 数组，不要解释、不要代码块。

规则：
1. 只能从词表中选择：{tags}
2. 必须依据摘要内容判定，禁止凭标题联想。
3. 优先归入最贴近的既有标签，不要轻易用"其他"：
   - 点云/图像分割/超分辨率/目标检测/图像分类/图像重建 → 计算机视觉
   - 粒子群/差分进化/多目标规划/进化算法 → 多目标优化
   - 设备或工业状态监测/异常检测/预测性维护 → 故障诊断
   - 心电/脑电/影像辅助诊断/病灶分割 → 医学影像
   - 基因/蛋白质/药物/分子 → 生物信息
   - 时间序列预测/趋势预测 → 时序预测
   - 图卷积/图注意力/子图 → 图神经网络
4. 只有当内容确实不属于任何标签时才用"其他"。

输出格式：[{{"i":1,"tags":["计算机视觉"]}}]
"""


def build(batch):
    parts = [PROMPT.format(tags="、".join(TAG_VOCAB))]
    for k, p in enumerate(batch, 1):
        parts.append(f"\n【第{k}篇】\n标题：{p['title']}\n摘要：{(p['abstract'] or '（无摘要）')[:900]}")
    parts.append(f"\n共 {len(batch)} 篇，输出长度为 {len(batch)} 的 JSON 数组。")
    return "\n".join(parts)


def retag(batch):
    try:
        arr = parse_json_array(call_llm(build(batch)))
        if not arr:
            return [None] * len(batch)
        by_i = {int(o.get("i", 0)): o for o in arr if isinstance(o, dict)}
        out = []
        for k in range(1, len(batch) + 1):
            o = by_i.get(k)
            if not o:
                out.append(None)
                continue
            tags = [t for t in (o.get("tags") or []) if t in TAG_VOCAB and t != "其他"][:4]
            out.append(tags or None)
        return out
    except Exception as e:
        print("  ! 批次失败", type(e).__name__, str(e)[:70])
        return [None] * len(batch)


def main():
    date = sys.argv[1] if len(sys.argv) > 1 else "2026-11-16"
    path = os.path.join(BASE, "data", date, "digest.json")
    d = json.load(open(path, encoding="utf-8"))
    papers = d["papers"]

    idx = [i for i, p in enumerate(papers) if "其他" in (p.get("tags") or [])]
    print(f"待重打标签：{len(idx)} 篇")
    batches = [idx[i:i + PER_CALL] for i in range(0, len(idx), PER_CALL)]

    fixed = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = {pool.submit(retag, [papers[j] for j in b]): b for b in batches}
        for f in as_completed(futs):
            b = futs[f]
            for j, tags in zip(b, f.result()):
                if tags:
                    papers[j]["tags"] = tags
                    fixed += 1
    still = sum(1 for p in papers if p.get("tags") == ["其他"] or "其他" in (p.get("tags") or []))
    print(f"已重打：{fixed} 篇；仍含「其他」：{still} 篇（{still/len(papers):.0%}）")

    json.dump(d, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    from render_html import render_html
    render_html(d, os.path.join(BASE, f"期刊速览_{date}.html"))
    print("已重新生成 html")


if __name__ == "__main__":
    main()
