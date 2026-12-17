# -*- coding: utf-8 -*-
"""标签词表：基础词表 + 按摘要关键词自动拓展 + 跨期留存。

为什么需要它：490 本刊的目录里混着大量非 CS 核心方向（控制理论、通信物理层、
信息论与编码、电力电子、半导体器件），基础词表覆盖不到，这些论文只能落到「其他」。
2026-12-05 那期「其他」占了 28%（36/130），热点统计就失真了。

做法（不猜、不臆造）：
1. BASE 是人工维护的基础词表，永远是可用标签的第一来源。
2. DOMAIN_SEEDS 为每个候选标签配一组高辨识度的英文/中文关键词；只有当一个候选
   标签在本期论文摘要里命中足够多的**不同论文**（默认 max(2, 2% 篇数)），才把它
   加进本期词表。命中数、命中的关键词都会打印出来，可复核。
3. 拓展结果写入 ~/.sci-digest/tag_vocab_learned.json 累积留存，下期直接可用；
   90 天没再命中就自动淘汰，避免词表无限膨胀。
4. 词表以 manifest.json 随任务包一起交付，merge 阶段据此校验卡片标签：
   不在词表内的标签统一归到「其他」并计数上报，不会静默放过。

阈值刻意定得保守——宁可漏拓一个标签，也不要把「observer」这种泛词变成标签。
"""
import json
import math
import os
import re

# ---- 基础词表：人工维护，顺序即展示顺序 ----
BASE = [
    "大模型", "视觉", "多模态", "语音", "NLP", "图神经网络", "强化学习", "推荐系统",
    "知识图谱", "具身智能", "智能体", "机器人", "自动驾驶", "边缘计算", "云计算",
    "数据挖掘", "机器学习", "深度学习", "联邦学习", "隐私保护", "安全", "对齐",
    "检测", "图像分割", "目标检测", "图像分类", "超分辨率", "点云", "自然语言生成",
    "搜索", "多目标优化", "故障诊断", "调度", "路由", "传感器", "嵌入式", "物联网",
    "时空数据", "知识发现", "数据集", "评测", "系统架构", "存储", "数据库", "分布式",
    "编译", "程序分析", "软件工程", "区块链", "人机交互", "可视化", "信息检索",
    "文本挖掘", "进化计算", "模式识别", "医学影像", "生物信息", "交通", "表征学习",
    "预训练", "提示学习", "微调", "检索增强生成", "向量检索", "模型压缩", "推理加速",
    "量化", "蒸馏", "对抗攻击", "恶意代码", "漏洞", "隐私计算", "跨模态", "持续学习",
    "元学习", "迁移学习", "领域自适应", "数据增强", "异常检测", "时间序列", "预测",
    "多任务", "智能优化", "可解释性", "不确定性", "生成模型", "扩散模型", "图生成",
    "机器人学习", "世界模型", "多智能体", "其他",
]

# ---- 候选标签的关键词。只放高辨识度词，避免泛词误命中 ----
DOMAIN_SEEDS = {
    "控制理论": [
        "lyapunov", "sliding mode", "model predictive control", "h-infinity", "h∞",
        "stabilization", "stabilisation", "adaptive control", "backstepping",
        "finite-time", "attitude control", "controller design", "control law",
        "closed-loop system", "robust control", "event-triggered control",
        "control theory", "积分滑模", "李雅普诺夫",
    ],
    "通信": [
        "beamforming", "mimo", "reconfigurable intelligent surface",
        "intelligent reflecting surface", "wireless", "physical layer", "ofdm",
        "spectral efficiency", "signal-to-interference", "channel state information",
        "downlink", "uplink", "millimeter wave", "terahertz", "free-space optical",
        "visible light communication", "波束", "信道",
    ],
    "信息论与编码": [
        "coding theory", "error-correcting", "error correcting", "ldpc", "polar code",
        "codeword", "mutual information", "channel capacity", "shannon",
        "mds code", "cyclic code", "hamming", "decoding algorithm", "码字", "编码理论",
    ],
    "运筹优化": [
        "operations research", "branch-and-bound", "column generation",
        "facility location", "mixed-integer", "integer programming",
        "linear programming", "combinatorial optimization", "整数规划", "运筹",
    ],
    "电力与能源": [
        "power system", "microgrid", "smart grid", "inverter", "converter",
        "energy storage", "renewable energy", "load frequency", "电网", "储能",
    ],
    "半导体器件": [
        "transistor", "thin-film", "semiconductor device", "device physics",
        "schottky", "mosfet", "semiconductor manufacturing", "器件物理", "薄膜晶体管",
    ],
    "航空航天": [
        "spacecraft", "satellite constellation", "orbit determination",
        "aerodynamic", "aeroelastic", "flight dynamics", "航天器", "气动",
    ],
    "医学临床": [
        "clinical trial", "patient cohort", "electronic health record",
        "randomized controlled", "radiologist", "临床试验", "电子病历",
    ],
}

THRESHOLD_RATIO = 0.02   # 至少 2% 的论文命中
THRESHOLD_MIN = 2        # 且不少于 2 篇
KEEP_DAYS = 90           # 学到的标签 90 天不再命中就淘汰


def learned_path(data_dir=None):
    """学到的标签存这里，跟随去重索引放同一个数据目录；
    传 data_dir（即 --data-dir）时与其同处，便于测试隔离与多机轮换。"""
    d = data_dir or os.path.join(os.path.expanduser("~"), ".sci-digest")
    return os.path.join(d, "tag_vocab_learned.json")


def load_learned(data_dir=None):
    p = learned_path(data_dir)
    if not os.path.exists(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_learned(learned, data_dir=None):
    p = learned_path(data_dir)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(learned, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, p)


def _hits(papers):
    """统计每个候选标签命中了多少篇**不同**论文、命中的关键词计数，
    以及单篇里最多同时命中几个关键词（用来给「孤例但证据极强」的方向开一扇门）。"""
    out = {}
    for tag, keys in DOMAIN_SEEDS.items():
        n, kc, m_max = 0, {}, 0
        for p in papers:
            text = ((p.get("abstract") or "") + " " + (p.get("title") or "")).lower()
            if not text.strip():
                continue
            matched = [k for k in keys if k.lower() in text]
            if matched:
                n += 1
                m_max = max(m_max, len(matched))
                for k in matched:
                    kc[k] = kc.get(k, 0) + 1
        if n:
            out[tag] = (n, kc, m_max)
    return out


def _prune(learned, today):
    """淘汰长期未命中的标签。日期为 YYYY-MM-DD 字符串，直接比大小即可。"""
    def too_old(d):
        if not d or len(str(d)) < 10:
            return False
        try:
            from datetime import datetime
            return (datetime.strptime(today, "%Y-%m-%d")
                    - datetime.strptime(str(d)[:10], "%Y-%m-%d")).days > KEEP_DAYS
        except ValueError:
            return False
    return {k: v for k, v in learned.items() if not too_old(v.get("last"))}


def extend(papers, date, verbose=True, data_dir=None):
    """按本期论文摘要拓展词表，返回 (vocab, added_detail)。

    vocab：本期可用标签列表（基础 + 学到的 + 本期新增，末尾固定「其他」）
    added_detail：{tag: {"hits": n, "keywords": [...]}}，只含本期新增的
    """
    n_papers = max(len(papers), 1)
    thresh = max(THRESHOLD_MIN, math.ceil(n_papers * THRESHOLD_RATIO))
    learned = _prune(load_learned(data_dir), date)
    hits = _hits(papers)

    added = {}
    for tag, (n, kc, m_max) in hits.items():
        if tag in BASE:
            continue
        # 门槛看篇数；但若单篇就同时命中 ≥3 个该方向关键词（如 transistor +
        # thin-film + schottky），属于证据极强的孤例，也放进来——这类方向天天
        # 只有一两篇，硬卡篇数会让它们永远归不进词表
        strong_single = m_max >= 3
        if n >= thresh or strong_single:
            top_keys = sorted(kc.items(), key=lambda x: -x[1])[:4]
            added[tag] = {"hits": n, "keywords": [k for k, _ in top_keys],
                          "strong_single": strong_single and n < thresh}
            prev = learned.get(tag, {})
            same_day = prev.get("last") == date
            learned[tag] = {
                # 同一天重跑（export 可安全重跑）不能用累加，否则命中数会翻倍
                "hits": n if same_day else int(prev.get("hits", 0)) + n,
                "first": prev.get("first") or date,
                "last": date,
                "threshold": thresh,
            }
    save_learned(learned, data_dir)

    # 长期留存的标签也进本期词表（哪怕本期没命中），保证跨期一致
    persisted = [t for t in learned if t not in BASE and t not in added]

    vocab = list(BASE)
    vocab[-1:-1] = sorted(persisted)   # 插在「其他」之前
    vocab[-1:-1] = sorted(added)
    # 去重保序
    seen, uniq = set(), []
    for t in vocab:
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    vocab = uniq

    if verbose:
        if added:
            detail = "、".join(f"{t}×{v['hits']}" for t, v in sorted(
                added.items(), key=lambda x: -x[1]["hits"]))
            print(f"  标签词表自动拓展 {len(added)} 个（门槛 ≥{thresh} 篇，或单篇≥3关键词）：{detail}")
            for t, v in sorted(added.items(), key=lambda x: -x[1]["hits"]):
                why = "（单篇多关键词强证据）" if v.get("strong_single") else ""
                print(f"     {t}{why}: 命中关键词 {', '.join(v['keywords'])}")
        else:
            print(f"  标签词表无新增（门槛 ≥{thresh} 篇）")
        if persisted:
            print(f"  沿用往期学到且仍在有效期内的标签：{'、'.join(sorted(persisted))}")
        print(f"  本期可用标签 {len(vocab)} 个")
    return vocab, added


def wrap_vocab(vocab, width=34):
    """把词表按「、」连接并折行，供 INSTRUCTIONS.md 排版用。"""
    lines, cur = [], ""
    for t in vocab:
        piece = t if not cur else "、" + t
        if len(cur) + len(piece) > width:
            lines.append(cur + "、")
            cur = t
        else:
            cur += piece
    if cur:
        lines.append(cur)
    return lines


def validate_tags(tags, vocab):
    """把越界标签归到「其他」，返回 (clean_tags, dropped)。"""
    allowed = set(vocab)
    clean, dropped = [], []
    for t in tags or []:
        t = str(t).strip()
        if not t:
            continue
        if t in allowed:
            if t not in clean:
                clean.append(t)
        else:
            dropped.append(t)
    clean = clean[:4]
    # 「其他」只在没有更具体标签时才留：既已归到具体方向，再挂一个「其他」
    # 只会污染热点统计
    if len(clean) > 1 and "其他" in clean:
        clean = [t for t in clean if t != "其他"]
    if not clean:
        clean = ["其他"]
    return clean, dropped
