---
name: daily-digest-collection
description: 生成「每日速览合集」——按顺序跑 arXiv 预印本、SCI 期刊、中文核心期刊、GitHub 热门 四条速览流水线（export → 当前模型精读 → merge），再用 build_combined.py 合成一个含「汇总 / AIHOT 动态 / GitHub 热门 / arXiv / SCI / 中文核心」六个标签页的单文件网页。当用户提到每日速览合集、速览合集、每日速览、四源流水线、把 arXiv/SCI/中文核心/GitHub 合成一页、更新今天的合集页、跑今天的速览，或只重跑其中某一源后重新合成时使用。本 skill 已内置四个来源的抓取与单源渲染脚本（scripts/sources/），单独安装即可完整运行；首次在新设备调用时会先询问保存路径并写入 ~/.daily-digest/config.json。
compatibility: Python 3.8+（仅标准库，无需 pip install）；四源脚本与 SCI 期刊目录（xlsx）已内置在 scripts/sources/，无需另装其它 skill；无大模型 API Key 时精读一律走 --reader model（当前对话模型自身）；保存路径等配置存于 ~/.daily-digest/config.json；网络需能访问 arXiv API、Crossref/OpenAlex/Semantic Scholar、万方 RSS、GitHub API 与 AIHOT 公开接口（https://aihot.news/api/v1/items，需 gzip）。
---

# 每日速览合集

把四个来源当天的新内容，压成一份能五分钟扫完的中文单文件网页。页面一个文件六个标签页：**汇总**（AIHOT 过去 24 小时全部动态 + 四源归一化后按得分降序混排，带关键词/来源/最低分筛选）、**AIHOT 动态**（直接调公开 JSON 接口抓过去 24 小时全部公开动态并原生渲染）、以及 **GitHub 热门 / arXiv / SCI / 中文核心** 四个源（iframe 隔离，各自搜索、徽标、筛选行原样保留）。

## 目录约定与配置

保存路径等变量存在用户级配置文件 `~/.daily-digest/config.json`（由 `scripts/config.py` 维护，跨项目通用）：

| 配置键 | 含义 | 首次询问时的建议默认值 |
|---|---|---|
| `out_dir` | 合集页与 arXiv / SCI / 中文核心 三源产物目录（记为 `OUT`） | `~/Documents/期刊速览` |
| `gh_dir` | GitHub 热门速览的独立产物目录（记为 `GH_OUT`） | `~/WorkBuddy/github-trending-digest` |
| `reader` | 精读方式：`model`（当前对话模型，默认）或 `api` | `model` |

下文命令中的 `$OUT` / `$GH_OUT` 用 `config.py get out_dir|gh_dir` 取值（每段命令开头先取变量）。环境变量 `DIGEST_HOME` / `DIGEST_GH_ROOT` / `DIGEST_READER` 可临时覆盖配置。

`scripts/` 指本 skill 目录下的脚本；`scripts/sources/{arxiv,sci,cn,gh}/` 是内置的四条流水线脚本（从各单源 skill 打包而来，自包含、路径自解析）。若想跟随单源 skill 更新，把对应 `scripts/*.py` 与 `assets/` 重新复制到 `scripts/sources/<源>/` 与 `scripts/sources/assets/` 即可。

## 第零步：配置检查（首次在新设备调用必须询问保存路径）

```bash
python3 ~/.workbuddy/skills/daily-digest-collection/scripts/config.py check
```

- **退出码 0**：已配置。用 `config.py show` 查看 `out_dir`、`gh_dir`、`reader`，继续后面的步骤。
- **退出码 1**：首次在新设备使用，**必须先问用户再开工，禁止静默使用默认路径**。用提问工具（AskUserQuestion，两个问题）或直接文字提问，请用户确认：
  1. 合集与三源产物目录 `out_dir`（建议默认 `~/Documents/期刊速览`）；
  2. GitHub 热门速览的独立产物目录 `gh_dir`（建议默认 `~/WorkBuddy/github-trending-digest`）；
  3. 精读方式 `reader`（本机没有大模型 API Key 就选 `model`，有 Key 选 `api`）。
  用户答复后写入配置并建目录：

  ```bash
  python3 ~/.workbuddy/skills/daily-digest-collection/scripts/config.py set --out-dir "<用户确认的 out_dir>" --gh-dir "<用户确认的 gh_dir>" --reader model
  ```

- 之后用户说「改保存路径 / 换个输出目录」时，只需重跑上面的 `config.py set`（可只改其中一项），不要手改脚本或本文件里的路径。
- 查看当前配置：`config.py show`；单项取值：`config.py get out_dir`；重置：`config.py reset`。

## 开工前确认

1. `date +%F` 取当天日期。
2. 内置四源脚本存在：`scripts/sources/arxiv/arxiv_digest.py`、`scripts/sources/sci/sci_digest.py`、`scripts/sources/cn/journal_digest.py`、`scripts/sources/gh/github_digest.py`。
3. 精读方式按配置 `reader`：默认 `model` → 命令用 `--reader model`（当前模型自己写卡片），不要调外部 LLM；若配置为 `api` → 改 `--reader api` 并确保各源目录已配 `.env`。
4. 四条流水线**按顺序串行**：一条跑完再跑下一条，不要并行抓取。

## 总原则

- `export` 只抓取 + 切任务包，不写去重索引；`merge` 才读回 `out_XX.json`、写去重索引并渲染 HTML。
- `merge` 报缺片（exit 3）就补齐缺失的 `out_XX.json` 后重跑 `merge`，**不要用 `--include-seen` 绕过**。
- 不编造条目、标题、数值或结论；信息只能来自抓取到的摘要/README/官方简介。摘要覆盖率天然偏低（arXiv/SCI 常见 25%-35%），被丢弃的论文数量如实报。
- 精读硬规则见 `references/reading-rules.md`（字段上限、评分校准、翻译要求、子 Agent 提示骨架、汇报模板）。当场生成的 `.work/enrich_*/INSTRUCTIONS.md` 优先级最高，**动笔前必读**。

## 步骤一：arXiv 预印本速览（8 个 AI 分类，近 4 天窗口）

```bash
OUT=$(python3 ~/.workbuddy/skills/daily-digest-collection/scripts/config.py get out_dir)
# 1) export
python ~/.workbuddy/skills/daily-digest-collection/scripts/sources/arxiv/arxiv_digest.py --date $(date +%F) --reader model --stage export --outdir "$OUT"
# 2) 读 "$OUT"/.work/enrich_arxiv/INSTRUCTIONS.md 与 task_XX.json，逐片写同目录 out_XX.json
# 3) merge
python ~/.workbuddy/skills/daily-digest-collection/scripts/sources/arxiv/arxiv_digest.py --date $(date +%F) --reader model --stage merge --outdir "$OUT"
```

- 字段：`idx`、`title_zh`、`one`、`problem`、`method`、`result`、`abstract_zh`、`tags`、`score`、`reason`。
- `tags` 只取 INSTRUCTIONS 词表；`abstract_zh` 必须是摘要完整中文翻译、不能为空（去空格 ≥120 字）。
- 看 `manifest.json` 的 `batches`：`>= 5` 片派并行子 Agent（每片一个，提示写明本片 idx 区间与文件路径），`<= 4` 片主上下文直接写；0 片（当期无新论文）跳过精读直接 merge。
- 写完后用 `scripts/verify_out.py --dir OUT/.work/enrich_arxiv --profile arxiv` 或逐项数长度自检，超长立刻改短。
- 产物：`arXiv速览_<DATE>.html`、`data/arxiv-<DATE>/digest.json`；merge 打印 `STAT|papers=..|ai=..|repeats=..`。

## 步骤二：SCI 期刊速览（中科院 1-4 区约 490 本刊）

```bash
OUT=$(python3 ~/.workbuddy/skills/daily-digest-collection/scripts/config.py get out_dir)
# 1) export（约 490 本刊并发抓 Crossref/S2/OpenAlex，常见 20-40 分钟；放后台或长超时，不要中途打断）
python ~/.workbuddy/skills/daily-digest-collection/scripts/sources/sci/sci_digest.py --date $(date +%F) --reader model --stage export --outdir "$OUT"
# 2) 【必做】检查并剔除非论文条目（见下）
# 3) 读 "$OUT"/.work/enrich_sci/INSTRUCTIONS.md 与 task_XX.json，逐片写 out_XX.json
# 4) 自检
python ~/.workbuddy/skills/daily-digest-collection/scripts/verify_out.py --dir "$OUT"/.work/enrich_sci --profile sci
# 5) merge
python ~/.workbuddy/skills/daily-digest-collection/scripts/sources/sci/sci_digest.py --date $(date +%F) --reader model --stage merge --outdir "$OUT"
```

**非论文条目清理（必须整链处理，不能只删卡片）**

Crossref 会把 `Issue Information`、`Editorial Board`、`Erratum`、`Corrigendum`、`Retraction`、`Call for Papers` 等非论文条目当论文返回（摘要常是 `No abstract is available for this article.` 或 `Aims and Scope…`）。

1. export 后先扫一遍 `"$OUT"/.work/enrich_sci/task_*.json` 的 `title`（和疑似条目的 `abstract`），命中即记录其 `idx`。
2. 用脚本一次完成「从 `data/<DATE>/digest.sci.pending.json` 的 `papers` 删除 → 全量重编号并重建 `task_XX.json`（旧 `out_XX.json` 一并清除）→ 重写 `manifest.json` 的 `total`/`batches` 的 `count` 与 `range`、`index.json`、`INSTRUCTIONS.md` 总数」：

   ```bash
   OUT=$(python3 ~/.workbuddy/skills/daily-digest-collection/scripts/config.py get out_dir)
   python ~/.workbuddy/skills/daily-digest-collection/scripts/prune_sci.py --outdir "$OUT" --date $(date +%F) --idx 135 [--idx ...]
   # 先看 --dry-run 列出的标题确认确是非论文，再真正执行
   ```
3. 执行后确认 `manifest.json` 的 `total` 与分片条数一致，**从 `task_00.json` 重新精读**，不要沿用旧 `out`。
4. 精读规则同 arXiv（多 `title_zh` 中文标题与 `abstract_zh` 译文）；`tags` 用 INSTRUCTIONS 词表（export 可能自动拓展通信/控制理论/运筹优化等，以 `manifest.tag_vocab` 为准）。
5. 自检要求**硬错误 0**：`LEN-*` 超长改短、`ABST-SHORT`/`EN-RESIDUE` 改写译文、`TAGS-OOV` 换词表内标签；软提示 `W-EN` 多技术专名误报可忽略；单标签是如实结果，不要硬凑第二标签。
6. 分区徽标与分区筛选行由 `render_html.py` 自动渲染，无需额外处理。

产物：`SCI期刊速览_<DATE>.html`、`data/sci-<DATE>/digest.json`；`STAT|papers=..|ai=..|repeats=..`；抓取失败刊名在 export 输出的 `failed_journals` 中（如 HTTP 429），汇报时点名。

## 步骤三：中文核心期刊速览（11 本北大核心计算机刊）

```bash
OUT=$(python3 ~/.workbuddy/skills/daily-digest-collection/scripts/config.py get out_dir)
# 1) export
python ~/.workbuddy/skills/daily-digest-collection/scripts/sources/cn/journal_digest.py --date $(date +%F) --reader model --stage export --outdir "$OUT"
# 2) 读 "$OUT"/.work/enrich_cn/INSTRUCTIONS.md 与 task_XX.json，逐片写 out_XX.json
# 3) merge
python ~/.workbuddy/skills/daily-digest-collection/scripts/sources/cn/journal_digest.py --date $(date +%F) --reader model --stage merge --outdir "$OUT"
```

- 字段：`idx`、`one`、`problem`、`method`、`result`、`tags`、`score`、`reason`（无 `title_zh`/`abstract_zh`）。
- 分片规则同上（`>=5` 派并行子 Agent，`<=4` 主上下文直写）。
- 本期新增为 0 很常见（如 226 篇全部往期已推），此时 `0 片`，直接 merge 得到空内容页；汇报写「本期无新内容」，不要拿重复条目充数。

产物：`期刊速览_<DATE>.html`、`data/<DATE>/digest.json`（与中文核心共用目录，注意不要和 SCI 的 `data/sci-<DATE>/` 混淆）。

## 步骤四：GitHub 热门仓库速览（新晋飙升 / 今日热榜 / 稳定走热）

产物目录固定为 `GH_OUT`（取自配置 `gh_dir`），**所有命令都带 `--outdir "$GH_OUT"`**。`~/.github-digest/history.json` 是跨日去重依据，**不要删除或重置**。

```bash
GH_OUT=$(python3 ~/.workbuddy/skills/daily-digest-collection/scripts/config.py get gh_dir)
# 1) export
python3 ~/.workbuddy/skills/daily-digest-collection/scripts/sources/gh/github_digest.py --date "$(date +%F)" --outdir "$GH_OUT" --reader model --stage export --batch-size 15 --readme-chars 1600
# 2) 读 "$GH_OUT"/.work/enrich_gh/INSTRUCTIONS.md 与 task_XX.json，逐片写 out_XX.json
# 3) merge（默认 --limit 0，不做上限截断）
python3 ~/.workbuddy/skills/daily-digest-collection/scripts/sources/gh/github_digest.py --date "$(date +%F)" --outdir "$GH_OUT" --reader model --stage merge
```

- 字段：`idx`、`one`、`problem`、`how`、`use`、`watch`、`tags`、`score`、`reason`。
- 长度上限（去空格）：`one`≤45、`problem`≤40、`how`≤60、`use`≤50、`watch`≤40、`reason`≤25。
- 固定标签词表（只能取这些，2-4 个）：AI Agent、LLM、多模态、RAG、推理加速、模型训练、语音、计算机视觉、前端框架、UI 组件、后端框架、数据库、存储、DevOps、容器编排、CLI 工具、编辑器、终端、编程语言、编译器、构建工具、网络、安全、逆向、虚拟化、移动端、桌面端、3D 图形、音视频、数据可视化、爬虫、自动化、区块链、嵌入式硬件、教育教程、清单资源、其他。
- 敏感/营销类仓库**不排除，只标注**：`flag`=`nsfw`/`spam` 时照常出卡，`watch` 首句写明性质，`score`≤5.5。
- 不得编造仓库、星数或事实；信息只能来自提供的 README 摘录与官方简介；README 缺失时按 INSTRUCTIONS 降级写法处理（score≤5.0）。
- 分片规则同上（`>=5` 派并行子 Agent）。
- merge 输出 `STAT|repos=..|ai=..|repeats=..`；若脚本报「本期没有新增仓库」或某榜入选 0（候选均往期已推送）如实汇报，不要臆造。

产物：`"$GH_OUT"/GitHub热门速览_<DATE>.html`、`"$GH_OUT"/data/<DATE>/digest.json`。

## 步骤五：合成合集页

```bash
OUT=$(python3 ~/.workbuddy/skills/daily-digest-collection/scripts/config.py get out_dir)
python ~/.workbuddy/skills/daily-digest-collection/scripts/build_combined.py --date $(date +%F) --outdir "$OUT"
```

- 产物：`"$OUT"/速览合集_<DATE>.html`（单文件，零外部请求）。可选参数：`--gh-root`（GitHub 源目录，默认已指向 `GH_OUT`）、`--news-api`（默认 `https://aihot.news/api/v1/items`）、`--news-window`（默认 `24h`）、`--news-cache-raw`、`--news-cache-json`。
- **只用该脚本合成**：不要另写汇总逻辑，不要手工拼接四份 HTML。
- 汇总标签：四源归一化后按得分降序混排，卡片含来源、中英文标题、期刊/期次/分区(含 TOP) 或星数/增速/语言/协议、作者单位、一句结论、默认展开的「问题/方法/结果/入选理由」（GitHub 为 问题/做法/上手/坑/入选理由）、可折叠的中英文摘要、原文链接；带关键词搜索（含摘要与作者）、来源筛选、最低分筛选。
- 资讯标签：脚本合成时调用 AIHOT 公开 JSON 接口 `https://aihot.news/api/v1/items?mode=all&window=24h&limit=100&by=timeline`（UA `aihot-api/2.0.0`，必须带 `Accept-Encoding: gzip`；按 `page.nextCursor` 翻页到 `hasMore=false`，每次运行只发 3-5 页请求，远低于 150 次/小时的限流），抓取过去 24 小时**全部公开动态**（含精选与未精选，不筛选、不截断），归一化后原生渲染：分类中文标签（模型 / 产品 / 行业 / 论文 / 教程 / 观点）、来源媒体、发现时间、精选徽标、摘要、AIHOT 站内阅读链接与第三方原文链接，按发现时间倒序；页面支持按分类、仅精选、关键词筛选，并标注抓取时间与来源 AIHOT（aihot.news）。不写 digest.json、不需 AI 精读，全部资讯并入汇总的「今日资讯」分组（不参与评分排序）。**不需要安装 AIHOT skill**；接口说明见 <https://aihot.news/aihot-skill/README.md>（也可直接看 <https://aihot.news/api/v1/agent>）。数据适用 AIHOT 公开使用规则：个人非商业、公益非商业与组织内部使用免费，对外商业产品、公开镜像、批量公开再分发需授权；保留 attribution 与来源标注。
- 某源当天无新内容：汇总只含其余源，该源标签照常显示空页；某源未生成页面：标签显示「未生成」；四源都未生成：脚本退出 1，不合成。
- 资讯抓取失败：自动退回 `"$OUT"/.work/aihot_items.json` 原始响应缓存（没有则退 `"$OUT"/data/news-aihot.json` 归一化缓存），页面顶部提示、打印 `WARN 资讯用本地缓存：<原因>` 且 `STAT` 里 `news_stale=1`；缓存也没有则不出现资讯标签、照常合成其余部分。两种情况都如实汇报。
- 读 `STAT|arxiv=..|sci=..|cn=..|github=..|news=..|news_window=24h|news_selected=..|news_pages=..|news_fetched=..|news_stale=..|date=..` 核对各源数量与资讯条数（`news` 为过去 24 小时全部动态条数，`news_selected` 为其中精选条数）。

## 异常处理速查

| 现象 | 处理 |
|---|---|
| `merge` exit 3 报缺片 | 补齐缺失的 `out_XX.json`（顺序/长度/idx 对齐）后重跑 merge，不用 `--include-seen` |
| export 报某刊/某分类/某榜失败 | 照常继续其余部分，汇报中点名失败项与原因 |
| arXiv / SCI / 中文核心 新增 0 | 如实写「本期无新内容」，不拿 repeats 充数 |
| SCI 命中 Issue Information 等 | `prune_sci.py` 整链重编号后再精读 |
| 精读字段超长 / 自检硬错误 | 改短或改写后重跑自检到硬错误 0，再 merge |
| 资讯（AIHOT 接口）失败 / 429 | 脚本自带 gzip 与 `Retry-After` 重试；仍失败则退缓存（页面提示 + `news_stale=1`）；无缓存则无资讯标签，汇报说明 |
| `build_combined.py` 找不到某源 | 检查产物名与目录是否匹配（GitHub 在 `GH_OUT`，可用 `--gh-root` 指定；默认自动读配置） |

## 汇报与交付

按 `references/reading-rules.md` 第七节的七项口径向用户汇报（四源抓取/新增/有摘要/提炼成功数；最高分 3-5 篇；四源热点标签或榜单前 3；资讯（AIHOT 过去 24h）总条数、其中精选条数与分类分布、3-5 条最值得看的标题（优先精选）与是否用缓存；失败项；无新内容如实说明）。最后用 `present_files` 交付 `"$OUT"/速览合集_<DATE>.html`。