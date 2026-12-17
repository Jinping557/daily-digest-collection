# -*- coding: utf-8 -*-
"""标签词表：中文刊版。基础词表 + 按摘要关键词自动拓展 + 跨期留存。

与 SCI 版的 `sci-journal-digest/scripts/tag_vocab.py` 同一套机制，但词表、关键词
和留存目录都是中文刊自己的——中文摘要的关键词是中文，不能照搬英文种子。

为什么需要：中文刊的固定词表只有 45 个，且混着「大语言模型与智能体」这类关注方向
（其实是栏目名）。真实论文常落到词表外，只能归「其他」（或越界标签，旧版 merge 不校验，
历史数据里出现过「多媒体」这种不在词表内的标签）。自动拓展把这一步变成可复核的统计，
而不是让 Agent 各写各的。

机制：
1. BASE 人工维护，是第一来源；
2. DOMAIN_SEEDS 给候选方向配高辨识度中文/英文关键词，export 时扫本期摘要，命中
   ≥ max(2, 2% 篇数) 篇即并入；孤例但单篇命中 ≥3 个关键词的也并入；
3. 拓展结果存 ~/.journal-digest/tag_vocab_learned.json，下期可用，90 天未命中淘汰；
4. 词表随 manifest.json 交付，merge 据此校验，越界标签归「其他」并上报。
"""
import json
import math
import os

# ---- 基础词表（人工维护；保留中文刊原有命名，不改成 SCI 那套叫法）----
BASE = [
    # 原有 45 个（去掉「其他」，末尾统一补）
    "大语言模型与智能体", "智慧文旅", "知识图谱", "推荐系统", "数据安全与隐私",
    "系统体系结构与网络", "点云", "图像分割", "目标检测", "图像分类", "超分辨率",
    "自然语言处理", "信息检索", "语音识别", "多目标优化", "进化计算", "故障诊断",
    "时序预测", "联邦学习", "隐私保护", "安全", "区块链", "水印", "边缘计算",
    "云计算", "物联网", "机器人", "自动驾驶", "强化学习", "多模态", "大模型",
    "图神经网络", "深度学习", "机器学习", "数据挖掘", "软件工程", "程序分析",
    "数据库", "存储", "性能优化", "仿真", "多媒体", "生物信息", "医学影像", "可视化",
    # 补齐中文刊常见方向（原来缺这些，等于逼着 Agent 写「其他」或越界）
    "计算机视觉", "生成模型", "扩散模型", "图像生成", "预训练", "提示学习", "微调",
    "对齐", "检索增强生成", "向量检索", "模型压缩", "量化", "蒸馏", "推理加速",
    "具身智能", "机器人学习", "世界模型", "多智能体", "表征学习", "自监督学习",
    "跨模态", "迁移学习", "领域自适应", "持续学习", "元学习", "数据增强",
    "可解释性", "不确定性", "对抗攻击", "恶意代码", "漏洞", "隐私计算", "异常检测",
    "时间序列", "检测", "自然语言生成", "文本挖掘", "搜索", "知识发现", "数据集",
    "评测", "分布式", "编译", "嵌入式", "传感器", "交通", "智能优化", "调度",
    "路由", "时空数据", "图生成", "多任务", "模式识别", "人机交互", "其他",
]

# ---- 候选方向关键词（中文为主，兼顾英文；只放高辨识度词）----
DOMAIN_SEEDS = {
    "控制理论": [
        "李雅普诺夫", "滑模", "自适应控制", "有限时间", "镇定", "鲁棒控制",
        "事件触发控制", "模型预测控制", "状态约束", "观测器", "控制律",
        "lyapunov", "sliding mode", "stabilization", "adaptive control",
    ],
    "通信": [
        "波束成形", "波束赋形", "信道状态", "频谱效率", "信噪比", "多输入多输出",
        "毫米波", "太赫兹", "可见光通信", "干扰对齐", "中继", "下行链路", "上行链路",
        "beamforming", "mimo", "wireless", "spectrum efficiency",
    ],
    "信息论与编码": [
        "纠错码", "信道容量", "信息论", "码字", "极化码", "低密度奇偶校验",
        "信道编码", "译码算法", "ldpc", "polar code", "coding theory",
    ],
    "运筹优化": [
        "整数规划", "线性规划", "组合优化", "分支定界", "设施选址", "车辆路径",
        "排程", "列生成", "operations research", "integer programming",
    ],
    "电力与能源": [
        "微电网", "储能", "变流器", "电力系统", "逆变器", "负荷预测", "配电网",
        "新能源", "power system", "microgrid",
    ],
    "半导体器件": [
        "晶体管", "器件物理", "薄膜晶体管", "肖特基", "集成电路工艺",
        "transistor", "semiconductor device",
    ],
    "航空航天": [
        "航天器", "气动", "轨道确定", "卫星编队", "再入", "spacecraft", "aerodynamic",
    ],
    "医学临床": [
        "临床试验", "电子病历", "患者队列", "影像组学", "临床验证", "随访",
        "clinical trial", "electronic health record",
    ],
    "图形学": [
        "三维重建", "渲染", "网格简化", "几何处理", "纹理映射", "点云配准",
        "光线追踪", "神经辐射场", "rendering", "mesh",
    ],
    "量子计算": [
        "量子计算", "量子线路", "量子比特", "量子退火", "量子门",
        "quantum circuit", "quantum algorithm",
    ],
}

THRESHOLD_RATIO = 0.02
THRESHOLD_MIN = 2
KEEP_DAYS = 90


def learned_path(data_dir=None):
    """学到的标签存这里。默认跟着去重索引放中文刊数据目录；
    传 data_dir（即 --data-dir）时与其同处，便于测试隔离与多机轮换。"""
    d = data_dir or os.environ.get("CN_DATA_DIR") \
        or os.path.join(os.path.expanduser("~"), ".journal-digest")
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
    """每候选标签命中的不同论文数、关键词计数、单篇最多命中几个关键词。"""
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
    """按本期摘要拓展词表，返回 (vocab, added_detail)。

    data_dir：学到的标签存放目录，应与去重索引一致（脚本里传 DATA_DIR），
    这样换机器或测试时不会串味。
    """
    n_papers = max(len(papers), 1)
    thresh = max(THRESHOLD_MIN, math.ceil(n_papers * THRESHOLD_RATIO))
    learned = _prune(load_learned(data_dir), date)
    hits = _hits(papers)

    added = {}
    for tag, (n, kc, m_max) in hits.items():
        if tag in BASE:
            continue
        strong_single = m_max >= 3
        if n >= thresh or strong_single:
            top_keys = sorted(kc.items(), key=lambda x: -x[1])[:4]
            added[tag] = {"hits": n, "keywords": [k for k, _ in top_keys],
                          "strong_single": strong_single and n < thresh}
            prev = learned.get(tag, {})
            same_day = prev.get("last") == date
            learned[tag] = {
                "hits": n if same_day else int(prev.get("hits", 0)) + n,
                "first": prev.get("first") or date,
                "last": date,
                "threshold": thresh,
            }
    save_learned(learned, data_dir)

    persisted = [t for t in learned if t not in BASE and t not in added]
    vocab = list(BASE)
    vocab[-1:-1] = sorted(persisted)
    vocab[-1:-1] = sorted(added)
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


def wrap_vocab(vocab, width=30):
    """按「、」连接并折行，供 INSTRUCTIONS.md 排版。"""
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
    """越界标签归「其他」，返回 (clean_tags, dropped)。"""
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
    if len(clean) > 1 and "其他" in clean:
        clean = [t for t in clean if t != "其他"]
    if not clean:
        clean = ["其他"]
    return clean, dropped
