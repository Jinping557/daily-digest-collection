# 精读卡片规则与汇报模板

四个源的 `export` 都会在 `.work/enrich_*/` 下生成 `INSTRUCTIONS.md`、`manifest.json`、`task_XX.json`。
**以当场生成的 `INSTRUCTIONS.md` 为准**（词表会按往期拓展）；本文件是跨日通用的硬约束、常见坑与模板。

## 一、分片与子 Agent

- 看 `manifest.json` 的 `batches` 数量：`>= 5` 片时每片派一个并行 `general-purpose` 子 Agent；`<= 4` 片直接在主上下文写；0 片跳过精读直接 merge。
- 子 Agent 提示至少写清：任务目录、本片 `task_XX.json` / `out_XX.json` 绝对路径、本片 idx 区间与条数、字段清单与长度上限、`INSTRUCTIONS.md` 路径（要求先读它）、标签只能取词表、`abstract_zh` 必须完整翻译不空、评分校准、输出必须是纯 JSON 数组无围栏、写完自检（`python -c` 读取 + 数长度）。
- 每个子 Agent 只写自己那片，互不覆盖；全部完成后由主 Agent 统一自检、再 merge。

## 二、卡片字段上限

| 源 | 字段 | 上限（去空格字符数） |
|---|---|---|
| arXiv / SCI | `title_zh` | ≤ 40（中文译名，术语准确、不加书名号、末尾无句号） |
| arXiv / SCI / 中文核心 | `one` | ≤ 45 |
| arXiv / SCI / 中文核心 | `problem` | ≤ 35 |
| arXiv / SCI / 中文核心 | `method` | ≤ 60 |
| arXiv / SCI / 中文核心 | `result` | ≤ 60 |
| arXiv / SCI / 中文核心 / GitHub | `reason` | ≤ 25 |
| GitHub | `one` | ≤ 45 |
| GitHub | `problem` | ≤ 40 |
| GitHub | `how` | ≤ 60 |
| GitHub | `use` | ≤ 50 |
| GitHub | `watch` | ≤ 40 |
| 全部 | `tags` | 2-4 个，只能取词表，不重复；确实只够 1 个标签就写 1 个，不要硬凑 |
| 全部 | `score` | 0-10 一位小数 |

字段集合：
- arXiv：`idx,title_zh,one,problem,method,result,abstract_zh,tags,score,reason`
- SCI：`idx,title_zh,one,problem,method,result,tags,score,reason,abstract_zh`
- 中文核心：`idx,one,problem,method,result,tags,score,reason`
- GitHub：`idx,one,problem,how,use,watch,tags,score,reason`

## 三、铁律

1. `one` 禁止复述标题/官方简介，禁止「提出X，提升Y」空壳；要写出独特做法（具体机制/技术选择）和换来什么，或点明谁该用。
2. `result` 不看原文也能看懂：哪个指标 + 什么数据集/场景 + 升或降 + 数值 + 单位（如「准确率提升 3.5 个百分点」）；只有缩写堆叠视为无效；无数字写「未给量化结果」。
3. `method` / `how` 至少一个具体技术名词（模型名/算法名/框架名/关键结构/协议），禁止「构建框架」「优化策略」「采用先进技术」。
4. `reason` 禁止「方法创新」「效果显著」「值得关注」「功能强大」等套话；`watch` 无风险写「暂无明显风险」。
5. `tags` 必须能从摘要/README 直接判定，禁止凭标题联想。
6. `abstract_zh`（arXiv/SCI）是摘要**完整中文翻译**：保留数字、单位、数据集名、模型名；不得为空；去空格后 < 120 字会被自检判硬错误；不得残留连续 4 个英文单词（技术专名拆开/中文化，如「AMD 赛灵思 UltraScale+ VU9P FPGA」）。原文摘要本身残缺时如实注明「原文摘要到此截断」，不要编造结论与数值。
7. 评分校准：6.0=常规增量；7.0=有新点且验证充分；8.0=新问题/新范式、实验扎实；9.0+ 极少。综述类≤7.0，工程调优类≤6.5，摘要/README 信息不足≤5.0。arXiv 更保守（均分 6.3-7.0），SCI/中文核心/GitHub 均分约 6.5-7.2。同一批要拉开区分度。
8. GitHub：`flag` 非空（`nsfw`/`spam`）的仓库**不排除**，照常出卡；`watch` 首句点明性质（如「营销号冲榜，星数不可信」），不复述敏感细节，`score` ≤ 5.5。星数高≠分高。信息只能来自所给 `readme`/`desc`，不得编造仓库、星数或事实。

## 四、写 out_XX.json 的格式

- 同目录 `task_XX.json` 是数组；`out_XX.json` 必须是**顺序与长度完全一致**的 JSON 数组，每项 `idx` 与输入一致（全局从 0 起）。
- 只写合法 JSON 数组：不要 markdown 代码块围栏、不要任何解释文字。
- 批量修改后要复查每个字段的长度（去掉空格后计数）与 `idx` 覆盖，防止改短时误删其它字段。

## 五、自检

```bash
python <skill目录>/scripts/verify_out.py --dir <输出目录>/.work/enrich_sci --profile sci
```

- `--profile` 可选 `sci` / `arxiv` / `cn` / `gh`；`sci` 与 `arxiv` 会额外检查 `abstract_zh` 长度、英文残留与 `title_zh`。
- 要求 **硬错误 0**；软提示 `W-EN` 多为技术专名误报，可忽略；退出码非 0 必须修完再来。
- 硬错误常见修法：`LEN-*` 改短（用更紧的中文表达，保留关键数值）；`ABST-SHORT` 忠实扩写译文（原文确无摘要则说明记录中未给出摘要）；`EN-RESIDUE` 把英文短语改为中文或加括号缩写；`TAGS-OOV` 换成词表内标签；`COVER/IDX` 检查是否漏片或 idx 错位。

## 六、子 Agent 提示骨架

```
你在为「<源名> 速览」精读第 <XX> 片任务。
1. 先读 <任务目录>/INSTRUCTIONS.md（字段、铁律、评分、标签词表全在里面）。
2. 读 <任务目录>/task_<XX>.json（共 <N> 条，idx <a>..<b>）。
3. 每条写一张卡片，字段：<字段清单>；长度上限：<上限清单>；tags 只能取 INSTRUCTIONS.md 词表里的 2-4 个；abstract_zh 必须完整中文翻译且去空格 ≥120 字。
4. 把 JSON 数组写入 <任务目录>/out_<XX>.json：顺序/长度/idx 与 task 完全一致，不要代码块围栏，不要解释文字。
5. 写完后自己用 python3 读回，逐项数长度与标签词表，有超长就改短再保存。只回报「out_<XX>.json 已写入 N 条，硬错误 0」。
```

## 七、汇报口径（任务完成后）

逐项给出：
1. 四个源各自：抓取数 / 新增数 / 有摘要篇数 / AI 提炼成功数（取各流水线 merge 输出的 `STAT|...` 与 export 日志，弃掉的非论文/重复/无摘要数量如实报）。
2. 评分最高 3-5 篇：来源 + 中文标题 + 一句结论。
3. 四源各自热点标签 Top 或 GitHub 榜单前 3 仓库。
4. 资讯（AIHOT）：过去 24 小时总条数、其中精选条数与分类分布、3-5 条最值得看的标题（优先精选，不复述全文）、是否用了本地缓存。
5. 失败项：哪本刊（如 HTTP 429）、哪个 arXiv 分类、哪个 GitHub 榜单、AIHOT 是否抓取失败；没有就写「无」。
6. 无新内容的源明确写「本期无新内容」，不拿 repeats 里的旧内容充数；arXiv 预印本不说成已发表成果；GitHub 今日榜 0 入选若因候选均往期已推送，如实说明而非报成失败。
7. 最后 `present_files` 交付合集 HTML。