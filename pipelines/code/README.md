# LANA-DataEngine code 管线方案（草稿 v0.1，2026-12-02，代码数据会话 f92a5d38）

按统筹会话 623cf627 的顶层方案 v0.2（`../claude_dataengine_20261202/top_level_plan.md`）：`pipelines/code/` 子树、`docs/code_data.md`、registry 里 code 的行归本会话。现有数据不搬，先登记路径；新数据按 `lana_data/{raw,std,tok}` 布局放。

## 1. 交付物（按 A7B 类别）

| 类别 | dataset id | 主要来源 | 状态 |
|---|---|---|---|
| code_file | `code.pretrain.github_code_file` | Stack v3 train/full、GitHub 快照（codeload）、ghhist HEAD、超大仓库浅克隆、github-code-2025、The Heap、Gitee | 原始数据大部分已到；缺统一格式和全局去重 |
| code_repo | `code.pretrain.github_code_repo` | 同 code_file，按仓库拼接（只算额外采样，不计入去重总量） | 未做 |
| commit | `code.pretrain.github_commit` | ghhist phase 2（2.55 亿 commit，1.33 TB diff）、Locus、CommitChronicle | 抽取在跑；缺按 SHA 去重 + diff 近重去重 |
| pr | `code.pretrain.github_pr` | ghhist PR diff（6,026 万）、the-stack-v2-pr、GitHub-Agentic-PR、GH Archive PR 讨论串 | 原始已到；讨论串拼接未完成 |
| issue | `code.pretrain.github_issue` | GH Archive + OpenDigger issue 讨论串（约 2 亿线程） | 原始已到；拼接、去机器人未做 |
| markdown_docs | `code.pretrain.github_markdown_docs` | 仓库内 README/docs（从 code_file 来源按扩展名分出） | 未做 |
| web_code | `code.pretrain.web_code` | Common Crawl 代码页（HTML 重抽 + v2 分类器） | 试点完成；方案 A/B 待跑 |

计数口径（项目负责人定）：只算全局近重去重后的 token；E0c 留出集在建 std 时排除；GPL 收。

## 2. 仓库子树

```
pipelines/code/
  acquire/
    github_history/      ghhist 抓取（raw smart-HTTP，fdriver、gapfill、分区、serial 槽）
    github_snapshots/    codeload 快照（chain_ghf）
    swh_graph/           SWH 图镜像（swhdl.py）
    hf_code_sets/        HF / ModelScope / Zenodo 现成集
    gharchive/           GH Archive + OpenDigger 事件表
    github_registry/     仓库总表 + GraphQL 解析器（phase A 列表）
    stackv3_full/        Stack v3 full 索引
    common_crawl_code/   CC 索引筛选 + WARC 取页
  pretrain/
    extract_history/     phase 2：bare/raw tar → commit / PR 行（ghh_process、重试作业）
    build_threads/       PR / issue 讨论串拼接（每个 (repo, number) 取最新状态）
    standardize_files/   各来源文件 → lana-doc-v1（code_file / markdown_docs 分流）
    classify_webcode/    web_code 分类器 v2
    dedup_code/          源内去重 → 跨来源全局去重（精确键 → MinHash 5-gram J≥0.7）；历史类先按 SHA
    scrub_secrets/       密钥和重复配置文件清洗（SII 801 报告的教训）
    quality_filter/      广告/垃圾分类器 + 规则和 LLM 判官质量过滤
    decontam_code/       E0c 留出集排除 + 13-gram（用 eval/ 的公共索引）
    count_tokens/        训练分词器实测 token，写 dataset_info.json
docs/code_data.md        清单 + 运行手册（来源、量、路径、状态、怎么跑）
```

每条管线一份 README.md（目的、负责人、输入输出、怎么跑、状态）和 LOG.md。代码从 `rl_distill_notes/claude_*` 复制进来，不改集群上在跑的副本；凭据只从 `~/.config/claude_gh/token` 读，不进仓库。

## 3. 阶段计划

| 里程碑 | 内容 | 目标日期 |
|---|---|---|
| M1 | acquire/ 各管线进仓（代码 + README + LOG），`docs/code_data.md` 第一版（现有原始数据的量、路径、状态），registry 登记现有路径 | 12-04 |
| M2 | `extract_history`、`build_threads` 产出 std 版 commit / pr / issue（lana-doc-v1，带 source_ref） | 12-08 |
| M3 | `standardize_files`：快照 + ghhist HEAD + 其他文件来源 → code_file / markdown_docs | 12-10 |
| M4 | `dedup_code` + `decontam_code` + `count_tokens`：第一版去重后各类别 token 数 | 12-15 |
| M5 | web_code 方案 A（全量 CC 按主机名索引筛选）→ 方案 B | 12 月下旬 |

## 4. 要项目负责人定的事

1. **存储**：std/ 去重后约 30–40 TB 文本（zstd 后约 10–12 TB），WORK 放不下，scratch 有 40 天清理。选项：申请 WORK 配额 / 推 HF 私有仓库。
2. **B 队列（Stack v3 小仓库历史）**：raw pack 全量约 4.5 PB；现只在 phase A 等列表时补位。是否全量跑、phase 2 后是否删 B 的 raw tar。
3. 训练清单仍由预训练数据会话写（本会话交 std 数据集 + 统计），沿用 11-18 的分工。
</content>
</invoke>
