# -*- coding: utf-8 -*-
"""首次配置向导 / 环境自检（arXiv 速览）。

做三件事：
  1. 检查 Python 与 arXiv API 连通性
  2. 把 API 配置写到 ~/.arxiv-digest/.env（跨项目通用）
  3. 确认去重索引目录可写

用法：
  python setup_env.py                 # 交互式配置
  python setup_env.py --check         # 只自检，不改配置
  python setup_env.py --api-key sk-xxx --non-interactive
"""
import argparse
import json
import os
import sys
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402

DEFAULTS = {
    "DIGEST_BASE_URL": "https://api.deepseek.com/v1",
    "DIGEST_MODEL": "deepseek-flash",
    "DIGEST_THINKING": "disabled",
    "DIGEST_MAX_TOKENS": "8000",
    "DIGEST_BATCH": "4",
    "DIGEST_WORKERS": "4",
}


def env_path():
    return os.path.join(paths.default_data_dir(), ".env")


def read_env_file(p):
    out = {}
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def write_env_file(p, cfg):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    lines = [
        "# arXiv 每日速览配置（含密钥，勿提交到版本库）",
        "# 任意 OpenAI 兼容服务均可，切换服务商只需改前两行",
        f"DIGEST_BASE_URL={cfg.get('DIGEST_BASE_URL', '')}",
        f"DIGEST_MODEL={cfg.get('DIGEST_MODEL', '')}",
        f"DIGEST_API_KEY={cfg.get('DIGEST_API_KEY', '')}",
        "",
        "# 提炼任务属抽取式改写，思考 token 会挤占输出预算，默认关闭",
        f"DIGEST_THINKING={cfg.get('DIGEST_THINKING', 'disabled')}",
        f"DIGEST_MAX_TOKENS={cfg.get('DIGEST_MAX_TOKENS', '8000')}",
        f"DIGEST_BATCH={cfg.get('DIGEST_BATCH', '4')}",
        f"DIGEST_WORKERS={cfg.get('DIGEST_WORKERS', '4')}",
        "",
    ]
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    try:
        os.chmod(p, 0o600)
    except Exception:
        pass
    return p


def _check_arxiv(timeout=20):
    try:
        url = ("https://export.arxiv.org/api/query?search_query=cat:cs.AI"
               "&max_results=1&sortBy=submittedDate&sortOrder=descending")
        req = urllib.request.Request(url, headers={"User-Agent": "arxiv-digest/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(2000).decode("utf-8", "ignore")
        return ("<feed" in body), ""
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:100]}"


def check():
    ok = True
    print("== 运行环境 ==")
    print(f"  Python {sys.version.split()[0]}  OK")

    print("== arXiv API ==")
    reachable, err = _check_arxiv()
    if reachable:
        print("  export.arxiv.org 可访问  OK")
    else:
        print(f"  连接失败：{err}  ⚠（可检查网络或代理；抓取会失败）")

    print("== 分类 ==")
    try:
        import arxiv_source
        print(f"  预设 {len(arxiv_source.CATEGORY_NAMES)} 个分类，默认抓取 "
              f"{', '.join(arxiv_source.DEFAULT_CATS)}")
    except Exception as e:
        ok = False
        print(f"  ✗ 读取分类失败：{e}")

    print("== 配置 ==")
    p = env_path()
    active = paths.find_dotenv()
    print(f"  配置存放：{p}")
    print(f"  实际生效：{active or '（未找到 .env）'}")
    cfg = read_env_file(active) if active else {}
    has_key = bool(cfg.get("DIGEST_API_KEY") or os.environ.get("DIGEST_API_KEY"))
    print(f"  DIGEST_API_KEY：{'已配置' if has_key else '未配置（不配 Key 也行：--reader model 由当前对话模型精读，或 --no-ai 规则兜底）'}")
    print(f"  DIGEST_MODEL：{cfg.get('DIGEST_MODEL') or os.environ.get('DIGEST_MODEL') or 'deepseek-flash（默认）'}")

    print("== 去重索引 ==")
    data_dir = paths.default_data_dir()
    try:
        os.makedirs(data_dir, exist_ok=True)
        probe = os.path.join(data_dir, ".write_probe")
        with open(probe, "w") as f:
            f.write("ok")
        os.remove(probe)
        print(f"  {data_dir} 可写  OK")
    except Exception as e:
        ok = False
        print(f"  {data_dir} 不可写 ✗：{e}（可用 ARXIV_DATA_DIR 改位置）")
    seen = os.path.join(data_dir, "seen.json")
    if os.path.exists(seen):
        try:
            n = json.load(open(seen, encoding="utf-8")).get("count", 0)
            print(f"  {seen}（已记录 {n} 篇）")
        except Exception:
            print(f"  {seen}（读取异常，可删除后重建）")
    else:
        print(f"  {seen}（尚无记录，首跑会新建）")

    print("\n" + ("自检通过，可以运行。" if ok else "自检未通过，请先处理上面标 ✗ 的项。"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="arXiv 每日速览：配置向导 / 环境自检")
    ap.add_argument("--check", action="store_true", help="只自检，不写配置")
    ap.add_argument("--base-url", default="")
    ap.add_argument("--model", default="")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--non-interactive", action="store_true")
    args = ap.parse_args()

    if args.check:
        return check()

    p = env_path()
    cfg = read_env_file(p)
    for k, v in DEFAULTS.items():
        cfg.setdefault(k, v)

    print(f"配置文件将写入：{p}\n")

    def ask(label, cur, secret=False):
        if args.non_interactive:
            return cur
        show = "（已配置，回车保留）" if secret and cur else ""
        prompt = f"{label}{show}："
        try:
            v = input(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return cur
        return v or cur

    cfg["DIGEST_BASE_URL"] = args.base_url or ask("API Base URL", cfg["DIGEST_BASE_URL"])
    cfg["DIGEST_MODEL"] = args.model or ask("模型名", cfg["DIGEST_MODEL"])
    cfg["DIGEST_API_KEY"] = args.api_key or ask(
        "API Key", cfg.get("DIGEST_API_KEY", ""), secret=True)

    write_env_file(p, cfg)
    print(f"\n已写入 {p}")
    print("（若不想让配置落在主目录，可设环境变量 ARXIV_DATA_DIR 改位置）\n")
    return check()


if __name__ == "__main__":
    sys.exit(main())
