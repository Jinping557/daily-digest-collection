# -*- coding: utf-8 -*-
"""配置向导 + 环境自检（GitHub 每日热门速览）。

  python setup_env.py --check                 # 自检：Python / 网络 / API 限速 / 配置
  python setup_env.py                         # 交互式配置大模型（写 ~/.github-digest/.env）
  python setup_env.py --base-url ... --model ... --api-key ... --non-interactive
"""
import argparse
import json
import os
import sys
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import paths  # noqa: E402

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) github-trending-digest/1.0"


def check():
    print("== 环境自检 ==")
    ok = True

    print(f"Python           : {sys.version.split()[0]}")
    if sys.version_info < (3, 8):
        print("  ✗ 需要 Python 3.8+")
        ok = False

    env_path = os.path.join(paths.default_data_dir(), ".env")
    found = paths.find_dotenv()
    print(f"配置文件         : {found or '（未找到）'}")
    print(f"默认配置位置     : {env_path}")

    paths.load_dotenv()
    key = paths.env("GD_API_KEY", "", "DIGEST_API_KEY")
    print(f"大模型 Key       : {'已配置' if key else '未配置（可用 --reader model 由当前对话模型精读）'}")
    if key:
        print(f"接口地址         : {paths.env('GD_BASE_URL', 'https://api.deepseek.com/v1', 'DIGEST_BASE_URL')}")
        print(f"模型             : {paths.env('GD_MODEL', 'deepseek-flash', 'DIGEST_MODEL')}")

    print(f"历史库目录       : {paths.default_data_dir()}")
    hist = os.path.join(paths.default_data_dir(), "history.json")
    if os.path.exists(hist):
        try:
            with open(hist, encoding="utf-8") as f:
                n = len(json.load(f).get("repos") or {})
            print(f"  已记录仓库     : {n} 个（星数增长基线）")
        except Exception:
            print("  历史库读取失败，建议删掉重建")
    else:
        print("  历史库为空（首跑会把首个观察到的星数记为基线）")

    print()
    print("== 网络连通 ==")
    for name, url in (("api.github.com", "https://api.github.com/rate_limit"),
                      ("raw.githubusercontent.com", "https://raw.githubusercontent.com/octocat/Hello-World/master/README")):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=15) as r:
                body = r.read(4000)
            print(f"{name:26s}: 可达")
            if "rate_limit" in url:
                try:
                    d = json.loads(body)
                    s = d["resources"]["search"]
                    print(f"  搜索接口剩余   : {s['remaining']}/{s['limit']} 次（每小时）")
                except Exception:
                    pass
        except Exception as e:
            print(f"{name:26s}: ✗ 不可达 {type(e).__name__}")
            ok = False

    print()
    print("结论：" + ("可以跑" if ok else "先解决上面标 ✗ 的项"))
    return 0 if ok else 1


def write_env(path, values):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    lines = ["# GitHub 每日热门速览 · 大模型配置（GD_* 优先，也可只写 DIGEST_* 共用其他速览技能）"]
    for k, v in values.items():
        lines.append(f"{k}={v}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"已写入 {path}")


def wizard():
    print("== 大模型配置向导 ==")
    print("说明：只有走 --reader api（脚本自己调接口）时才需要；")
    print("      若用 --reader model 由当前对话模型精读，可以跳过。\n")
    try:
        base = input("接口地址 [https://api.deepseek.com/v1]: ").strip() or "https://api.deepseek.com/v1"
        model = input("模型名 [deepseek-flash]: ").strip() or "deepseek-flash"
        key = input("API Key: ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\n已取消")
        return 1
    if not key:
        print("未填 Key，放弃写入。")
        return 1
    path = os.path.join(paths.default_data_dir(), ".env")
    write_env(path, {"GD_BASE_URL": base, "GD_MODEL": model, "GD_API_KEY": key,
                     "GD_MAX_TOKENS": "4000", "GD_BATCH": "6", "GD_THINKING": "disabled"})
    print("提示：THINKING=disabled 对这类抽取式改写更省 token；若大量 JSON 解析失败，先把 GD_MAX_TOKENS 提到 6000。")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--base-url", default="")
    ap.add_argument("--model", default="")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--non-interactive", action="store_true")
    args = ap.parse_args()

    if args.check:
        return check()
    if args.non_interactive or args.api_key:
        if not args.api_key:
            print("--non-interactive 需要同时给 --api-key")
            return 1
        path = os.path.join(paths.default_data_dir(), ".env")
        write_env(path, {"GD_BASE_URL": args.base_url or "https://api.deepseek.com/v1",
                         "GD_MODEL": args.model or "deepseek-flash",
                         "GD_API_KEY": args.api_key,
                         "GD_MAX_TOKENS": "4000", "GD_BATCH": "6", "GD_THINKING": "disabled"})
        return 0
    return wizard()


if __name__ == "__main__":
    sys.exit(main())
