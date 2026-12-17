# -*- coding: utf-8 -*-
"""统一路径与配置解析。

这个模块让整条流水线可以装到任意目录、任意机器上运行：所有路径都从
__file__ 推导，配置从若干约定位置查找，不再写死绝对路径。

配置查找顺序（第一个找到的生效）：
  1. 环境变量 SCI_ENV_FILE 指向的文件
  2. ~/.sci-digest/.env          ← setup 脚本默认写这里，跨项目通用
  3. 当前工作目录 .env          ← 项目级临时覆盖
  4. skill 根目录 .env
"""
import os
import sys

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(SCRIPTS_DIR)
# 兼容旧代码里的 BASE（原本用于 sys.path.insert）
BASE = SCRIPTS_DIR

XLSX_NAME = "SCI期刊目录_计算机科学_中科院2025_JCR2025.xlsx"


def _candidates():
    out = []
    env_file = os.environ.get("SCI_ENV_FILE")
    if env_file:
        out.append(env_file)
    out.append(os.path.join(os.path.expanduser("~"), ".sci-digest", ".env"))
    out.append(os.path.join(os.getcwd(), ".env"))
    out.append(os.path.join(SKILL_ROOT, ".env"))
    return out


def find_dotenv():
    for p in _candidates():
        if p and os.path.exists(p):
            return p
    return ""


def load_dotenv(path=None):
    """读 .env 到 os.environ（不覆盖已存在的环境变量）。返回实际读取的路径。"""
    path = path or find_dotenv()
    if not path or not os.path.exists(path):
        return ""
    try:
        with open(path, encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    except Exception as e:
        print(f"[warn] 读取 {path} 失败：{e}", file=sys.stderr)
    return path


def default_xlsx():
    """期刊目录：环境变量 SCI_XLSX > skill 内置 assets。"""
    p = os.environ.get("SCI_XLSX", "").strip()
    if p and os.path.exists(p):
        return p
    return os.path.join(SKILL_ROOT, "assets", XLSX_NAME)


def default_data_dir():
    """去重索引与历史 digest 的存放处，默认放在用户主目录，跨项目共享。"""
    p = os.environ.get("SCI_DATA_DIR", "").strip()
    if p:
        return os.path.expanduser(p)
    return os.path.join(os.path.expanduser("~"), ".sci-digest")


def ensure_dir(p):
    os.makedirs(p, exist_ok=True)
    return p
