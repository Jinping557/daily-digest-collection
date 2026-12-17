#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每日速览合集：用户级配置读写（保存路径等），跨项目/跨设备通用。

配置文件：~/.daily-digest/config.json（可用环境变量 DIGEST_CONFIG 指定其它位置）
字段：
  out_dir  合集页与 arXiv/SCI/中文核心 三源产物目录
  gh_dir   GitHub 热门速览的独立产物目录
  reader   精读方式：model（当前对话模型，默认）| api（走各源 .env 里配置的大模型 API）

用法：
  python scripts/config.py check                 # 已配置退出 0，未配置退出 1
  python scripts/config.py show                  # 打印当前生效配置（JSON）
  python scripts/config.py get out_dir           # 打印单个字段值（便于 shell 取值）
  python scripts/config.py set --out-dir PATH --gh-dir PATH [--reader model|api]
  python scripts/config.py reset                 # 删除配置文件

环境变量 DIGEST_HOME / DIGEST_GH_ROOT / DIGEST_READER 优先级高于配置文件。
"""
import argparse
import json
import os
import sys

DEFAULT_OUT_DIR = os.path.expanduser("~/Documents/期刊速览")
DEFAULT_GH_DIR = os.path.expanduser("~/WorkBuddy/github-trending-digest")
DEFAULTS = {"out_dir": DEFAULT_OUT_DIR, "gh_dir": DEFAULT_GH_DIR, "reader": "model"}


def cfg_path():
    return os.path.abspath(os.path.expanduser(os.environ.get("DIGEST_CONFIG") or "~/.daily-digest/config.json"))


def load_raw():
    p = cfg_path()
    if not os.path.exists(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def resolved():
    raw = load_raw() or {}
    cfg = dict(DEFAULTS)
    for k in cfg:
        if raw.get(k):
            cfg[k] = raw[k]
    cfg["out_dir"] = os.environ.get("DIGEST_HOME") or cfg["out_dir"]
    cfg["gh_dir"] = os.environ.get("DIGEST_GH_ROOT") or cfg["gh_dir"]
    cfg["reader"] = os.environ.get("DIGEST_READER") or cfg["reader"]
    for k in ("out_dir", "gh_dir"):
        cfg[k] = os.path.abspath(os.path.expanduser(cfg[k]))
    return cfg


def main():
    ap = argparse.ArgumentParser(description="每日速览合集配置")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("check", help="已配置退出 0，未配置退出 1")
    sub.add_parser("show", help="打印当前生效配置 JSON")
    g = sub.add_parser("get", help="打印单个字段")
    g.add_argument("key", choices=list(DEFAULTS))
    s = sub.add_parser("set", help="写入/更新配置")
    s.add_argument("--out-dir", dest="out_dir", default=None)
    s.add_argument("--gh-dir", dest="gh_dir", default=None)
    s.add_argument("--reader", dest="reader", choices=["model", "api"], default=None)
    sub.add_parser("reset", help="删除配置文件")

    a = ap.parse_args()
    if a.cmd is None:
        a.cmd = "show"

    if a.cmd == "check":
        d = load_raw()
        if d and d.get("out_dir") and d.get("gh_dir"):
            print(json.dumps({"configured": True, "config": cfg_path(), **resolved()}, ensure_ascii=False))
            sys.exit(0)
        print(json.dumps({"configured": False, "config": cfg_path(),
                          "defaults": {"out_dir": DEFAULT_OUT_DIR, "gh_dir": DEFAULT_GH_DIR,
                                       "reader": "model"}}, ensure_ascii=False))
        sys.exit(1)

    if a.cmd == "show":
        print(json.dumps({"config": cfg_path(), "exists": load_raw() is not None, **resolved()},
                         ensure_ascii=False, indent=2))
        return

    if a.cmd == "get":
        print(resolved()[a.key])
        return

    if a.cmd == "reset":
        p = cfg_path()
        if os.path.exists(p):
            os.remove(p)
            print(f"已删除配置 {p}")
        else:
            print(f"配置文件不存在：{p}")
        return

    if a.cmd == "set":
        cur = load_raw() or {}
        for k, v in (("out_dir", a.out_dir), ("gh_dir", a.gh_dir), ("reader", a.reader)):
            if v:
                cur[k] = os.path.abspath(os.path.expanduser(v)) if k.endswith("_dir") else v
        if not cur.get("out_dir") or not cur.get("gh_dir"):
            sys.exit("set 需要同时给出 --out-dir 与 --gh-dir（首次配置）")
        p = cfg_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(cur, f, ensure_ascii=False, indent=2)
        for k in ("out_dir", "gh_dir"):
            try:
                os.makedirs(resolved()[k], exist_ok=True)
            except Exception as e:
                print(f"[WARN] 无法创建目录 {cur.get(k)}：{e}", file=sys.stderr)
        print("已保存配置：")
        print(json.dumps({"config": p, **resolved()}, ensure_ascii=False, indent=2))
        return


if __name__ == "__main__":
    main()