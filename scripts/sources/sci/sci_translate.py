# -*- coding: utf-8 -*-
"""SCI 论文摘要的中文翻译（批量）。

与主提炼分开跑：主提炼只输出结构化卡片，摘要译文单独批处理，
便于控制输出规模，也方便对历史数据补译。
"""
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import os
BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
from journal_digest import call_llm, parse_json_array  # noqa: E402

BATCH = 3
WORKERS = 6

PROMPT = """把下列计算机领域论文摘要译成中文。要求：
- 忠实原文，不增删、不总结、不加评论；
- 保留数字、单位、数据集名、模型名（如 ResNet、ImageNet 不译）；
- 学术书面语，术语统一。

只输出 JSON 数组，形如 [{{"i":1,"zh":"中文译文"}}]，不要解释。

{items}
"""


def _ask(items):
    body = "\n".join(f"【{i}】{t}" for i, t in enumerate(items, 1))
    try:
        arr = parse_json_array(call_llm(PROMPT.format(items=body)))
    except Exception:
        return {}
    out = {}
    for o in arr or []:
        try:
            idx = int(o["i"]) - 1
            txt = (o.get("zh") or "").strip()
            if txt:
                out[idx] = txt
        except Exception:
            continue
    return out


def translate_abstracts(papers, batch=BATCH, workers=WORKERS, verbose=True):
    todo = [p for p in papers if (p.get("abstract") or "").strip()
            and not (p.get("abstract_zh") or "").strip()]
    if not todo:
        return 0
    chunks = [todo[i:i + batch] for i in range(0, len(todo), batch)]
    ok = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(_ask, [p["abstract"][:2200] for p in c]): c for c in chunks}
        for f in as_completed(futs):
            chunk = futs[f]
            try:
                res = f.result()
            except Exception:
                continue
            for idx, zh in res.items():
                if 0 <= idx < len(chunk):
                    chunk[idx]["abstract_zh"] = re.sub(r"\s+", " ", zh).strip()
                    ok += 1
    if verbose:
        print(f"  摘要翻译 {ok}/{len(todo)} 篇")
    return ok
