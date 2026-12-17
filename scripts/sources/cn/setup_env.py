# -*- coding: utf-8 -*-
"""首次配置向导 / 环境自检（中文核心期刊速览）。

做三件事：
  1. 检查 Python 环境与内置期刊清单
  2. 把 API 配置写到 ~/.journal-digest/.env（跨项目通用）
  3. 报告去重索引状态，便于迁移时确认历史是否带过来

用法：
  python setup_env.py                       # 交互式配置
  python setup_env.py --check               # 只自检，不改配置
  python setup_env.py --api-key sk-xxx --non-interactive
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
    "DIGEST_MAX_TOKENS": "4000",
    "DIGEST_BATCH": "6",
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
        "# 中文核心期刊速览配置（含密钥，勿提交到版本库）",
        "# 切换服务商只需改前三行；其余参数控制批量提炼的速度与成本",
        f"DIGEST_BASE_URL={cfg.get('DIGEST_BASE_URL', '')}",
        f"DIGEST_MODEL={cfg.get('DIGEST_MODEL', '')}",
        f"DIGEST_API_KEY={cfg.get('DIGEST_API_KEY', '')}",
        "",
        "# 抽取式任务建议关闭思考：6 篇一批约 450 token，开启后会涨到数千",
        f"DIGEST_THINKING={cfg.get('DIGEST_THINKING', 'disabled')}",
        f"DIGEST_MAX_TOKENS={cfg.get('DIGEST_MAX_TOKENS', '4000')}",
        f"DIGEST_BATCH={cfg.get('DIGEST_BATCH', '6')}",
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


def check():
    ok = True
    print("== Python 环境 ==")
    print(f"  {sys.version.split()[0]}（需 3.8+，仅用标准库，无需 pip install）")

    print("== 内置期刊清单 ==")
    try:
        import journal_digest
        print(f"  {len(journal_digest.JOURNALS)} 本中文核心期刊："
              + "、".join(n for n, _, _ in journal_digest.JOURNALS[:4]) + " 等")
    except Exception as e:
        ok = False
        print(f"  ✗ 读取失败：{e}")

    print("== 配置 ==")
    p = env_path()
    active = paths.find_dotenv()
    print(f"  配置存放：{p}")
    print(f"  实际生效：{active or '（未找到 .env，使用环境变量或默认值）'}")
    cfg = read_env_file(active) if active else {}
    has_key = bool(cfg.get("DIGEST_API_KEY") or os.environ.get("DIGEST_API_KEY"))
    print(f"  DIGEST_API_KEY：{'已配置' if has_key else '未配置 ✗（AI 提炼会失败，可用 --no-ai 离线兜底）'}")
    if not has_key:
        ok = False

    print("== 去重索引 ==")
    seen = os.path.join(paths.default_data_dir(), "seen.json")
    if os.path.exists(seen):
        import json
        try:
            n = json.load(open(seen, encoding="utf-8")).get("count", 0)
            print(f"  {seen}（已记录 {n} 篇）")
        except Exception:
            print(f"  {seen}（读取异常，可删除后重建）")
    else:
        print(f"  {seen}（尚无记录，首跑会新建；迁移时记得带走）")

    print("\n" + ("自检通过，可以运行。" if ok else "自检未通过：没有 API Key 时也能用 --no-ai 跑规则提炼。"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="中文核心期刊速览：配置向导 / 环境自检")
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
        try:
            v = input(f"{label}{show}：").strip()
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

    write_env_file(p, cfg)
    print(f"\n已写入 {p}")
    print("（若不想让配置落在主目录，可设环境变量 CN_DATA_DIR 改位置）\n")
    return check()


if __name__ == "__main__":
    sys.exit(main())
