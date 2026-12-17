#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""精读结果自检：核对 .work/enrich_*/out_XX.json 与 task_XX.json 是否一一对齐。

用法：
    python scripts/verify_out.py --dir <输出目录>/.work/enrich_sci --profile sci
    python scripts/verify_out.py --dir <输出目录>/.work/enrich_arxiv --profile arxiv
    python scripts/verify_out.py --dir <输出目录>/.work/enrich_cn --profile cn
    python scripts/verify_out.py --dir <GitHub目录>/.work/enrich_gh --profile gh

profile 决定字段集合与长度上限：
  - sci / arxiv：idx,title_zh,one,problem,method,result,tags,score,reason,abstract_zh
  - cn：idx,one,problem,method,result,tags,score,reason
  - gh：idx,one,problem,how,use,watch,tags,score,reason

退出码：硬错误 > 0 时为 1，否则 0（软提示不影响退出码）。
"""
import argparse
import glob
import json
import os
import re
import sys

PROFILES = {
    "sci": {
        "req": ["idx", "title_zh", "one", "problem", "method", "result", "tags", "score", "reason", "abstract_zh"],
        "lim": {"title_zh": 40, "one": 45, "problem": 35, "method": 60, "result": 60, "reason": 25},
        "abstract": True,
    },
    "arxiv": {
        "req": ["idx", "title_zh", "one", "problem", "method", "result", "tags", "score", "reason", "abstract_zh"],
        "lim": {"title_zh": 40, "one": 45, "problem": 35, "method": 60, "result": 60, "reason": 25},
        "abstract": True,
    },
    "cn": {
        "req": ["idx", "one", "problem", "method", "result", "tags", "score", "reason"],
        "lim": {"one": 45, "problem": 35, "method": 60, "result": 60, "reason": 25},
        "abstract": False,
    },
    "gh": {
        "req": ["idx", "one", "problem", "how", "use", "watch", "tags", "score", "reason"],
        "lim": {"one": 45, "problem": 40, "how": 60, "use": 50, "watch": 40, "reason": 25},
        "abstract": False,
    },
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="task_XX.json / out_XX.json 所在目录")
    ap.add_argument("--profile", default="sci", choices=sorted(PROFILES))
    a = ap.parse_args()
    base = os.path.abspath(a.dir)
    cfg = PROFILES[a.profile]
    req, lim, need_abs = cfg["req"], cfg["lim"], cfg["abstract"]

    man_path = os.path.join(base, "manifest.json")
    vocab = None
    if os.path.exists(man_path):
        try:
            man = json.load(open(man_path, encoding="utf-8"))
            if man.get("tag_vocab"):
                vocab = set(man["tag_vocab"])
        except Exception as e:
            print(f"[WARN] manifest.json 解析失败：{e}")
    if vocab is None:
        print("[INFO] manifest 无 tag_vocab，跳过标签词表校验（只校验 1-4 个、不重复）")

    problems, warns = [], []
    allidx, scores, tagcount = [], [], {}
    total = 0

    for tp in sorted(glob.glob(os.path.join(base, "task_*.json"))):
        xx = re.search(r"task_(\d+)\.json", tp).group(1)
        op = os.path.join(base, f"out_{xx}.json")
        task = json.load(open(tp, encoding="utf-8"))
        total += len(task)
        if not os.path.exists(op):
            problems.append(f"[MISSING] out_{xx}.json 不存在（应有 {len(task)} 项）")
            continue
        raw = open(op, encoding="utf-8").read()
        if raw.strip().startswith("```"):
            problems.append(f"[FENCE] out_{xx}.json 带 markdown 代码块围栏")
        try:
            out = json.loads(raw)
        except Exception as e:
            problems.append(f"[BADJSON] out_{xx}.json 解析失败: {e}")
            continue
        if not isinstance(out, list):
            problems.append(f"[BADJSON] out_{xx}.json 顶层不是数组")
            continue
        if len(out) != len(task):
            problems.append(f"[LEN] out_{xx}: {len(out)} != {len(task)}")
        for it_a, b in zip(task, out):
            i = it_a["idx"]
            allidx.append(i)
            miss = [k for k in req if k not in b]
            if miss:
                problems.append(f"[FIELD] idx {i} 缺字段 {miss}")
                continue
            if b["idx"] != i:
                problems.append(f"[IDX] out_{xx} 期望 idx {i} 得到 {b['idx']}")
            for f, l in lim.items():
                v = str(b.get(f, "")).replace(" ", "")
                if len(v) > l:
                    problems.append(f"[LEN-{f}] idx {i}: {len(v)}>{l} 「{v}」")
            if need_abs:
                az = str(b.get("abstract_zh", ""))
                if not az.strip():
                    problems.append(f"[ABST] idx {i} abstract_zh 为空")
                elif len(az.replace(" ", "")) < 120:
                    problems.append(f"[ABST-SHORT] idx {i} 仅 {len(az)} 字")
                m = re.search(r"(?:[A-Za-z]{3,}\s+){3,}[A-Za-z]{3,}", az)
                if m:
                    problems.append(f"[EN-RESIDUE] idx {i} abstract_zh 英文片段「{m.group(0)[:45]}」")
                tz = str(b.get("title_zh", ""))
                if not re.search(r"[\u4e00-\u9fff]", tz) and re.search(r"[A-Za-z]{3,}", tz):
                    problems.append(f"[EN-TITLE] idx {i} title_zh 整段英文未译「{tz[:30]}」")
            tg = b.get("tags") or []
            if not isinstance(tg, list) or not (1 <= len(tg) <= 4):
                problems.append(f"[TAGS-N] idx {i} tags 数量 {len(tg) if isinstance(tg, list) else tg}")
            if isinstance(tg, list):
                if len(set(tg)) != len(tg):
                    problems.append(f"[TAGS-DUP] idx {i} {tg}")
                for t in tg:
                    if vocab is not None and t not in vocab:
                        problems.append(f"[TAGS-OOV] idx {i} 标签「{t}」不在词表")
                    tagcount[t] = tagcount.get(t, 0) + 1
            try:
                s = float(b["score"])
                scores.append(s)
                if not (0 < s <= 10):
                    problems.append(f"[SCORE-RANGE] idx {i} {s}")
            except Exception:
                problems.append(f"[SCORE] idx {i} 非数值 {b.get('score')}")
            for f in ("one", "problem", "method", "how"):
                if f in b and re.search(r"[A-Za-z]{2,}", str(b.get(f, ""))):
                    warns.append(f"[W-EN] idx {i} {f} 含英文名（技术专名可忽略）: {b.get(f)}")

    exp = list(range(total))
    if sorted(allidx) != exp:
        missing = sorted(set(exp) - set(allidx))
        dup = sorted({x for x in allidx if allidx.count(x) > 1})
        problems.append(f"[COVER] 缺失={missing[:20]} 重复={dup[:20]} 实得={len(allidx)} 期望={total}")

    print(f"profile={a.profile}｜总项数 {total}｜已收 {len(allidx)}")
    if scores:
        print(f"平均分 {sum(scores)/len(scores):.2f}｜范围 {min(scores):.1f}-{max(scores):.1f}")
    top = sorted(tagcount.items(), key=lambda x: -x[1])[:15]
    if top:
        print("标签 Top%d:" % len(top), "、".join(f"{k}{v}" for k, v in top))
    print("硬错误 %d｜软提示 %d" % (len(problems), len(warns)))
    for p in problems[:80]:
        print("  E", p)
    for p in warns[:20]:
        print("  W", p)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()