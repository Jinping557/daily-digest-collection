# -*- coding: utf-8 -*-
"""大模型调用与中文提炼的通用工具（arXiv 速览）。

配置沿用 DIGEST_* 约定，读 .env 的规则见 paths.py。所有配置每次调用时现读，
便于运行中补配置或换服务商后立刻生效。
"""
import json
import os
import re
import sys
import time
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import paths  # noqa: E402

paths.load_dotenv()

# 关注方向（用于评分权重与网页高亮）
INTERESTS = [
    "大语言模型与智能体",
    "多模态与生成模型",
    "计算机视觉",
    "数据安全与隐私",
    "系统、网络与体系结构",
]

TAG_VOCAB = [
    "大模型", "智能体", "多模态", "计算机视觉", "自然语言处理", "知识图谱",
    "推荐系统", "图神经网络", "强化学习", "联邦学习", "隐私保护", "安全",
    "区块链", "水印", "边缘计算", "体系结构", "存储", "网络", "性能优化",
    "软件工程", "程序分析", "数据库", "物联网", "机器人", "自动驾驶",
    "语音", "信息检索", "时序预测", "多目标优化", "医学影像", "故障诊断",
    "生物信息", "图计算", "生成模型", "扩散模型", "对齐", "推理",
    "代码生成", "量子计算", "其他",
]

SURVEY_WORDS = ("综述", "研究进展", "进展与", "回顾", "述评", "现状与趋势")
CN_CHAR = re.compile(r"[\u4e00-\u9fff]")
NO_NUMBER = ("未给量化结果", "未提供量化", "摘要未给出", "无量化结果")


def _env(name, default=""):
    return os.environ.get(name, default).strip()


def call_llm(prompt, retries=3):
    """调用 OpenAI 兼容接口（DeepSeek / 智谱 / 其他），由 .env 配置。"""
    key = _env("DIGEST_API_KEY")
    if not key:
        raise RuntimeError("DIGEST_API_KEY 未设置（请在 .env 中配置，或加 --no-ai）")
    base = _env("DIGEST_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
    model = _env("DIGEST_MODEL", "deepseek-flash")
    max_tokens = int(_env("DIGEST_MAX_TOKENS", "8000") or 8000)
    thinking = _env("DIGEST_THINKING").lower()
    reasoning = _env("DIGEST_REASONING_EFFORT").lower()

    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.25,
        "max_tokens": max_tokens,
        "stream": False,
    }
    # 思考模式开关：本任务是抽取式改写，思考 token 会占掉绝大部分输出预算
    if thinking in ("enabled", "disabled"):
        body["thinking"] = {"type": thinking}
    if reasoning in ("low", "high", "max"):
        body["reasoning_effort"] = reasoning
    payload = json.dumps(body).encode("utf-8")
    url = base + "/chat/completions"
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=payload, headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + key,
            })
            with urllib.request.urlopen(req, timeout=240) as resp:
                data = json.loads(resp.read())
            msg = data["choices"][0]["message"]
            content = msg.get("content") or ""
            # 部分推理模型会把正文放在 reasoning_content，content 为空时兜底
            if not content.strip() and msg.get("reasoning_content"):
                content = msg["reasoning_content"]
            return content
        except Exception as e:
            last = e
            time.sleep(2.0 * (attempt + 1))
    raise last


def parse_json_array(text):
    if not text:
        return None
    t = text.strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    start, end = t.find("["), t.rfind("]")
    if start == -1 or end == -1:
        return None
    frag = t[start:end + 1]
    try:
        return json.loads(frag)
    except Exception:
        frag = re.sub(r",\s*([\]}])", r"\1", frag)
        try:
            return json.loads(frag)
        except Exception:
            return None


def result_ok(text):
    """结果须能被独立读懂：含中文指标说明，而不是只有缩写和数字。"""
    t = (text or "").strip()
    if not t:
        return False
    if any(p in t for p in NO_NUMBER):
        return True
    return len(CN_CHAR.findall(t)) >= 6
