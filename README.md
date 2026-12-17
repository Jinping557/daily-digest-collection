# daily-digest-collection（每日速览合集）

WorkBuddy / CodeBuddy 技能：把 **arXiv 预印本、SCI 期刊、中文核心期刊、GitHub 热门** 四条速览流水线串起来，每天合成一个可离线打开的单文件网页 `速览合集_<日期>.html`，内含六个标签页：**汇总 / AI 早报资讯 / GitHub 热门 / arXiv / SCI / 中文核心**。

**自包含**：四条流水线的抓取与渲染脚本（含 SCI 期刊目录 xlsx）已全部内置在 `scripts/sources/`，单独安装本仓库即可完整运行，无需再安装其它 skill。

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
    ├── build_combined.py         # 六标签合集页合成（--date --outdir [--gh-root]）
    ├── prune_sci.py              # SCI 非论文条目剔除 + 全量重编号
    ├── verify_out.py             # 精读结果自检（profile: sci/arxiv/cn/gh）
    └── sources/                  # 内置四源流水线（自包含，路径基于 __file__ 解析）
        ├── arxiv/                # arxiv_digest.py 等 8 个脚本
        ├── sci/                  # sci_digest.py 等 11 个脚本
        ├── cn/                   # journal_digest.py 等 9 个脚本
        ├── gh/                   # github_digest.py 等 5 个脚本
        └── assets/SCI期刊目录_计算机科学_中科院2025_JCR2025.xlsx
```

## 依赖

- Python 3.8+，仅标准库，无需 `pip install`
- 无大模型 API Key 时精读走 `--reader model`（由当前对话模型完成）；有 Key 可在各源目录配 `.env` 按 API 模式调用
- 网络需能访问 arXiv API、Crossref/OpenAlex/Semantic Scholar、万方 RSS、GitHub API、daily.juya.uk RSS

## 安装

把本仓库放到 WorkBuddy / CodeBuddy 的技能目录即可，**装这一个就够了**：

```bash
git clone https://github.com/Jinping557/daily-digest-collection ~/.workbuddy/skills/daily-digest-collection
```

或直接复制目录：

```bash
cp -r daily-digest-collection ~/.workbuddy/skills/
```

之后在对话里说「生成今天的每日速览合集」「跑一下每日速览」「把四个来源合成一页」等即可触发。

## 直接运行脚本

```bash
SKILL=~/.workbuddy/skills/daily-digest-collection
OUT=/home/ysgz/Documents/期刊速览
GH_OUT=/home/ysgz/WorkBuddy/2026-12-05-04-36-14

# 四条流水线（export → 写 out_XX.json → merge）
python $SKILL/scripts/sources/arxiv/arxiv_digest.py --date $(date +%F) --reader model --stage export --outdir $OUT
python $SKILL/scripts/sources/sci/sci_digest.py --date $(date +%F) --reader model --stage export --outdir $OUT
python $SKILL/scripts/sources/cn/journal_digest.py --date $(date +%F) --reader model --stage export --outdir $OUT
python $SKILL/scripts/sources/gh/github_digest.py --date "$(date +%F)" --outdir $GH_OUT --reader model --stage export --batch-size 15 --readme-chars 1600
# ……精读写 out_XX.json 后，把 --stage export 换成 --stage merge 重跑四条

# 合成六标签合集页（GitHub 源在独立目录，默认已指向 GH_OUT，可用 --gh-root 覆盖）
python $SKILL/scripts/build_combined.py --date $(date +%F) --outdir $OUT

# SCI 剔除非论文条目（先 --dry-run 确认）
python $SKILL/scripts/prune_sci.py --outdir $OUT --date $(date +%F) --idx 135 --dry-run
python $SKILL/scripts/prune_sci.py --outdir $OUT --date $(date +%F) --idx 135

# 精读自检
python $SKILL/scripts/verify_out.py --dir $OUT/.work/enrich_sci --profile sci
```

## 说明

- 默认输出目录 `/home/ysgz/Documents/期刊速览`、GitHub 独立目录 `/home/ysgz/WorkBuddy/2026-12-05-04-36-14`，可用 `--outdir` / `--gh-root` 或环境变量 `DIGEST_HOME` / `DIGEST_GH_ROOT` 覆盖。
- 去重索引（`~/.arxiv-digest/seen.json`、`~/.sci-digest/sci_seen.json`、`~/.journal-digest/seen.json`、`~/.github-digest/history.json`）由脚本自动维护，`export` 不写、`merge` 才写，不要手工删除。
- `scripts/sources/` 是四个单源 skill 的打包快照；单源 skill 更新后可重新复制对应 `scripts/*.py` 与 `assets/` 覆盖。
- 资讯来源为 [橘鸦 AI 早报](https://daily.juya.uk/rss.xml)，仅做聚合展示，版权归原作者所有。
