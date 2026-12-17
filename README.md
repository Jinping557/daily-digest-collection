# daily-digest-collection（每日速览合集）

WorkBuddy / CodeBuddy 技能：把 **arXiv 预印本、SCI 期刊、中文核心期刊、GitHub 热门** 四条速览流水线串起来，每天合成一个可离线打开的单文件网页 `速览合集_<日期>.html`，内含六个标签页：**汇总 / AI 早报资讯 / GitHub 热门 / arXiv / SCI / 中文核心**。

## 它做什么

1. 按顺序跑四条单源流水线（`export` → 当前对话模型精读写 `out_XX.json` → `merge`），不并行抓取：
   - arXiv：8 个 AI 分类，近 4 天窗口
   - SCI：中科院 1–4 区约 490 本计算机刊，自动剔除非论文条目并重编号
   - 中文核心：11 本北大核心计算机刊
   - GitHub 热门：新晋飙升 / 今日热榜 / 稳定走热 三个榜单，跨日去重
2. 用 `scripts/build_combined.py` 把四份单源 HTML + 橘鸦 AI 早报 RSS 合成一个多标签单文件页面（iframe 隔离，零外部请求；RSS 失败自动退本地缓存并标注）。
3. 给出统一口径的汇报：各源抓取/新增/有摘要/提炼成功数、最高分论文、热点标签、资讯要点、失败项。

## 目录结构

```
daily-digest-collection/
├── SKILL.md                      # 技能主文件（触发描述 + 五步编排 + 异常处理）
├── references/
│   └── reading-rules.md          # 精读卡片硬规则、评分校准、子 Agent 提示骨架、汇报模板
└── scripts/
    ├── build_combined.py         # 六标签合集页合成（`--date --outdir [--gh-root]`）
    ├── prune_sci.py              # SCI 非论文条目剔除 + 全量重编号
    └── verify_out.py             # 精读结果自检（profile: sci/arxiv/cn/gh）
```

## 依赖

- Python 3.8+，仅标准库，无需 `pip install`
- 四个兄弟技能需已安装在 `~/.workbuddy/skills/`：
  - `arxiv-digest`
  - `sci-journal-digest`
  - `journal-digest-cn`
  - `github-trending-digest`
- 无大模型 API Key 时精读走 `--reader model`（由当前对话模型完成）；有 Key 可去掉该参数按各技能配置调用

## 安装

把本目录复制到 WorkBuddy / CodeBuddy 的技能目录即可：

```bash
cp -r daily-digest-collection ~/.workbuddy/skills/
```

之后在对话里说「生成今天的每日速览合集」「跑一下每日速览」「把四个来源合成一页」等即可触发。

## 直接运行脚本

```bash
# 合成已有四源产物（默认路径见 SKILL.md 的目录约定）
python scripts/build_combined.py --date $(date +%F) --outdir /home/ysgz/Documents/期刊速览

# 若 GitHub 速览落在别的目录
python scripts/build_combined.py --date $(date +%F) \
  --outdir /home/ysgz/Documents/期刊速览 \
  --gh-root /path/to/github-digest-outdir

# SCI 剔除非论文条目（先 --dry-run 确认）
python scripts/prune_sci.py --outdir /home/ysgz/Documents/期刊速览 --date $(date +%F) --idx 135 --dry-run
python scripts/prune_sci.py --outdir /home/ysgz/Documents/期刊速览 --date $(date +%F) --idx 135

# 精读自检
python scripts/verify_out.py --dir /home/ysgz/Documents/期刊速览/.work/enrich_sci --profile sci
```

## 说明

- 默认输出目录 `/home/ysgz/Documents/期刊速览`、GitHub 独立目录 `/home/ysgz/WorkBuddy/2026-12-05-04-36-14`，可用 `--outdir` / `--gh-root` 或环境变量 `DIGEST_HOME` / `DIGEST_GH_ROOT` 覆盖。
- 去重索引（`~/.arxiv-digest/seen.json`、`~/.sci-digest/sci_seen.json`、`~/.journal-digest/seen.json`、`~/.github-digest/history.json`）由各单源技能维护，`export` 不写、`merge` 才写，不要手工删除。
- 资讯来源为 [橘鸦 AI 早报](https://daily.juya.uk/rss.xml)，仅做聚合展示，版权归原作者所有。
