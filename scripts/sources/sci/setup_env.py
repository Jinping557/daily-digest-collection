# -*- coding: utf-8 -*-
"""首次配置向导 / 环境自检。

做三件事：
  1. 检查依赖（openpyxl）
  2. 把 API 配置写到 ~/.sci-digest/.env（跨项目通用）
  3. 读一遍期刊目录，确认 490 本刊能正常解析

用法：
  python setup_env.py                 # 交互式配置
  python setup_env.py --check         # 只自检，不改配置
  python setup_env.py --api-key sk-xxx --openalex-key abc --non-interactive
"""
import argparse
import os
import sys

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
        "# SCI 期刊速览配置（含密钥，勿提交到版本库）",
        "# 切换服务商只需改前两行；OpenAlex 用于摘要兜底，可不填",
        f"DIGEST_BASE_URL={cfg.get('DIGEST_BASE_URL', '')}",
        f"DIGEST_MODEL={cfg.get('DIGEST_MODEL', '')}",
        f"DIGEST_API_KEY={cfg.get('DIGEST_API_KEY', '')}",
        "",
        "# deepseek-flash 是推理模型，思考 token 会挤占输出预算；",
        "# 提炼 4 篇一批，关闭思考后约 450 token，开启约 5000",
        f"DIGEST_THINKING={cfg.get('DIGEST_THINKING', 'disabled')}",
        f"DIGEST_MAX_TOKENS={cfg.get('DIGEST_MAX_TOKENS', '8000')}",
        f"DIGEST_BATCH={cfg.get('DIGEST_BATCH', '4')}",
        f"DIGEST_WORKERS={cfg.get('DIGEST_WORKERS', '4')}",
        "",
        f"OPENALEX_KEY={cfg.get('OPENALEX_KEY', '')}",
        "",
    ]
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    try:
        os.chmod(p, 0o600)
    except Exception:
        pass
    return p


def check():
    ok = True
    print("== 依赖检查 ==")
    try:
        import openpyxl
        print(f"  openpyxl {openpyxl.__version__}  OK")
    except ImportError:
        ok = False
        print("  openpyxl 未安装 ✗  请执行：pip install openpyxl")

    print("== 期刊目录 ==")
    xlsx = paths.default_xlsx()
    print(f"  路径：{xlsx}")
    if not os.path.exists(xlsx):
        ok = False
        print("  ✗ 文件不存在（可用 --xlsx 或环境变量 SCI_XLSX 指定其他目录）")
    elif ok:
        try:
            import sci_source
            js = sci_source.load_journals(zones=(1, 2, 3, 4), xlsx=xlsx)
            from collections import Counter
            c = Counter(j["zone"] for j in js)
            dist = "、".join(f"{z}区 {c[z]} 本" for z in sorted(c))
            print(f"  解析到 {len(js)} 本刊（{dist}）")
            if len(js) < 400:
                print("  ⚠ 数量少于预期，请确认该 xlsx 是否完整目录")
        except Exception as e:
            ok = False
            print(f"  ✗ 读取失败：{e}")

    print("== 配置 ==")
    p = env_path()
    active = paths.find_dotenv()
    print(f"  配置存放：{p}")
    print(f"  实际生效：{active or '（未找到 .env）'}")
    cfg = read_env_file(active) if active else {}
    has_key = bool(cfg.get("DIGEST_API_KEY") or os.environ.get("DIGEST_API_KEY"))
    print(f"  DIGEST_API_KEY：{'已配置' if has_key else '未配置 ✗（AI 提炼会失败）'}")
    print(f"  OPENALEX_KEY：{'已配置' if (cfg.get('OPENALEX_KEY') or os.environ.get('OPENALEX_KEY')) else '未配置（兜底能力受限，仍可运行）'}")
    if not has_key:
        ok = False

    print("== 去重索引 ==")
    seen = os.path.join(paths.default_data_dir(), "sci_seen.json")
    if os.path.exists(seen):
        import json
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
    ap = argparse.ArgumentParser(description="SCI 期刊速览：配置向导 / 环境自检")
    ap.add_argument("--check", action="store_true", help="只自检，不写配置")
    ap.add_argument("--base-url", default="")
    ap.add_argument("--model", default="")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--openalex-key", default="")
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

    if args.base_url:
        cfg["DIGEST_BASE_URL"] = args.base_url
    else:
        cfg["DIGEST_BASE_URL"] = ask("API Base URL", cfg["DIGEST_BASE_URL"])
    if args.model:
        cfg["DIGEST_MODEL"] = args.model
    else:
        cfg["DIGEST_MODEL"] = ask("模型名", cfg["DIGEST_MODEL"])
    if args.api_key:
        cfg["DIGEST_API_KEY"] = args.api_key
    else:
        cfg["DIGEST_API_KEY"] = ask("API Key", cfg.get("DIGEST_API_KEY", ""), secret=True)
    if args.openalex_key:
        cfg["OPENALEX_KEY"] = args.openalex_key
    else:
        cfg["OPENALEX_KEY"] = ask("OpenAlex Key（可留空）",
                                  cfg.get("OPENALEX_KEY", ""), secret=True)

    write_env_file(p, cfg)
    print(f"\n已写入 {p}")
    print("（若不想让配置落在主目录，可设环境变量 SCI_DATA_DIR 改位置）\n")
    return check()


if __name__ == "__main__":
    sys.exit(main())
