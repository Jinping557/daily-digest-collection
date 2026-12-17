#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SCI 流水线：剔除 Crossref 误当论文返回的非论文条目，并全量重编号。

Crossref 会把 Issue Information、Editorial Board、Erratum、Call for Papers 等
非论文条目返回成论文。仅删卡片会导致后续卡片错位，因此必须：
  1) 从 data/<date>/digest.sci.pending.json 的 papers 里删掉对应项；
  2) 删掉旧 task_XX.json / out_XX.json，按剩余 papers 重新切分片（idx 从 0 重排）；
  3) 重写 manifest.json 的 total 与 batches（count/range）、index.json、INSTRUCTIONS.md。

用法：
    python scripts/prune_sci.py --outdir <输出目录> --date <YYYY-MM-DD> --idx 135 [--idx 88]
    python scripts/prune_sci.py --outdir <输出目录> --date <YYYY-MM-DD> --idx 135 --dry-run

注意：必须在 SCI export 之后、精读写 out_XX.json 之前执行。
"""
import argparse
import glob
import json
import os
import re
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--date", required=True)
    ap.add_argument("--idx", action="append", required=True,
                    help="要剔除的条目 idx（0 基，对应 task 里的 idx），可重复或逗号分隔")
    ap.add_argument("--dir", default=None, help="默认 <outdir>/.work/enrich_sci")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    outdir = os.path.abspath(a.outdir)
    base = os.path.abspath(a.dir or os.path.join(outdir, ".work", "enrich_sci"))
    pending = os.path.join(outdir, "data", a.date, "digest.sci.pending.json")
    if not os.path.exists(pending):
        sys.exit(f"找不到 {pending}")

    bad_idx = sorted({int(x) for part in a.idx for x in part.split(",") if x.strip()})
    dig = json.load(open(pending, encoding="utf-8"))
    papers = dig.get("papers") or []
    n0 = len(papers)
    for i in bad_idx:
        if not (0 <= i < n0):
            sys.exit(f"idx {i} 越界（当前共 {n0} 篇，idx 0..{n0-1}）")
    print(f"待剔除 {len(bad_idx)} 条：{[(i, papers[i].get('title','')[:60]) for i in bad_idx]}")
    if a.dry_run:
        print("dry-run，未改动任何文件")
        return

    # 1) pending digest
    dig["papers"] = [p for k, p in enumerate(papers) if k not in set(bad_idx)]
    with open(pending, "w", encoding="utf-8") as f:
        json.dump(dig, f, ensure_ascii=False, indent=1)

    # 2) 重建分片
    man_path = os.path.join(base, "manifest.json")
    man = json.load(open(man_path, encoding="utf-8"))
    bs = int(man.get("batch_size") or 12)
    for f in glob.glob(os.path.join(base, "task_*.json")) + glob.glob(os.path.join(base, "out_*.json")):
        os.remove(f)
    remain = dig["papers"]
    total = len(remain)
    nbatches = max(1, (total + bs - 1) // bs) if total else 0
    width = max(2, len(str(max(0, nbatches - 1))))
    batches, idx_entries = [], []
    for b in range(nbatches):
        chunk = remain[b * bs:(b + 1) * bs]
        tasks = [{"idx": b * bs + j, "journal": p.get("journal", ""), "title": p.get("title", ""),
                  "abstract": p.get("abstract", ""), "abstract_zh": ""} for j, p in enumerate(chunk)]
        name = f"task_{b:0{width}d}.json"
        with open(os.path.join(base, name), "w", encoding="utf-8") as f:
            json.dump(tasks, f, ensure_ascii=False, indent=1)
        batches.append({"file": name, "out": f"out_{b:0{width}d}.json",
                        "count": len(tasks), "range": [b * bs + 1, b * bs + len(tasks)]})
        relbase = os.path.relpath(base, outdir).replace(os.sep, "/")
        idx_entries.append({"file": f"{relbase}/{name}", "n": len(tasks)})

    # 3) manifest / index.json / INSTRUCTIONS.md
    man["total"] = total
    man["batches"] = batches
    with open(man_path, "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False, indent=1)
    with open(os.path.join(base, "index.json"), "w", encoding="utf-8") as f:
        json.dump(idx_entries, f, ensure_ascii=False, indent=1)
    ins = os.path.join(base, "INSTRUCTIONS.md")
    if os.path.exists(ins):
        s = open(ins, encoding="utf-8").read()
        s = re.sub(r"本批共 \d+ 篇，已切成 \d+ 片，每片最多 \d+ 篇。",
                   f"本批共 {total} 篇，已切成 {nbatches} 片，每片最多 {bs} 篇。", s)
        with open(ins, "w", encoding="utf-8") as f:
            f.write(s)

    print(f"OK 已剔除 {n0 - total} 条：{n0} -> {total} 篇，{nbatches} 片（每片≤{bs}）")
    print("请从 task_00.json 开始精读并写 out_XX.json（旧 out 已全部清除）")


if __name__ == "__main__":
    main()