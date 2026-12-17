# -*- coding: utf-8 -*-
"""统一路径与配置解析（arXiv 每日速览）。

让整条流水线可以装到任意目录、任意机器上运行：脚本路径从 __file__ 推导，
输出目录默认当前工作目录，配置从若干约定位置查找，不再写死绝对路径。

配置查找顺序（第一个找到的生效）：
  1. 环境变量 ARXIV_ENV_FILE 指向的文件
  2. ~/.arxiv-digest/.env       ← setup 脚本默认写这里，跨项目通用
  3. 当前工作目录 .env          ← 项目级临时覆盖
  4. skill 根目录 .env
"""
import os
import sys

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(SCRIPTS_DIR)
# 兼容旧代码里的 BASE（原本用于 sys.path.insert）
BASE = SCRIPTS_DIR

DEFAULT_DATA_DIR_NAME = ".arxiv-digest"


def _candidates():
    out = []
    env_file = os.environ.get("ARXIV_ENV_FILE")
    if env_file:
        out.append(os.path.expanduser(env_file))
    out.append(os.path.join(os.path.expanduser("~"), DEFAULT_DATA_DIR_NAME, ".env"))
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


def default_data_dir():
    """去重索引与 .env 的存放处，默认用户主目录，跨项目共享。"""
    p = os.environ.get("ARXIV_DATA_DIR", "").strip()
    if p:
        return os.path.abspath(os.path.expanduser(p))
    return os.path.join(os.path.expanduser("~"), DEFAULT_DATA_DIR_NAME)


def default_outdir():
    """网页与 digest.json 的输出根目录，默认当前工作目录。"""
    p = os.environ.get("ARXIV_OUTDIR", "").strip()
    return os.path.abspath(os.path.expanduser(p)) if p else os.getcwd()


def ensure_dir(p):
    os.makedirs(p, exist_ok=True)
    return p
