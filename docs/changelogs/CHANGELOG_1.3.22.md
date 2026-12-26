# PhenoBSA Windows Portable 1.3.22

2026-12-18 · 基于 1.3.21-20261218 合入三项增强补丁 · MutMap 3.0.0

## 本次更新内容

1. **SCI 投稿级图包与附表一键导出（`app/pub_export.py`）**
   - 结果中心「导出与分享 ▾」新增 **「📦 一键导出 SCI 投稿图包 (.zip)」**（`GET /api/jobs/{job_id}/sci-bundle`）。
   - 自动将 6 类出版图（全基因组 SNP-index、分染色体 SNP-index、多算法交叉验证、基因型-表型总览、品种对比分布与替换谱）导出为 `300 DPI PNG` + `PDF/SVG` 矢量格式，并附带 7 类 UTF-8 BOM 防公式注入 CSV 附表与自动回填参数的 `Methods_and_Legends_Template.md`，支持磁盘缓存复用。

2. **单层平铺结果直达与自定义默认 `runs` 目录（`app/result_organizer.py`）**
   - 任务完成收尾时，在保留原有 `out/` 子目录结构零破坏的前提下，自动在任务目录生成 `00_核心结果直达/` 单层带编号交付视图及 `_system_manifest.json`（优先硬链接零空间占用）。
   - 首页右侧统计卡新增 **「📂 更改默认结果目录」** 与 **「恢复默认」**，支持跨盘持久化配置默认 `runs` 总目录（拔盘不可用时自动安全回退并提示）。

3. **上游未压缩 FASTQ 4 MB FIFO 异步预读与 BAM 索引时间戳保护（`app/upstream_fast.sh`）**
   - 对 Windows `/mnt/*` 盘上的大型未压缩 `.fq`（`≥ 50 MB`）自动启用 `4 MB` 命名管道（`mkfifo + dd`）异步预读，缓解 WSL2 9P 读盘瓶颈；`.fq.gz` 与流式模式保持原直连路径不变。
   - 产出 BAM 后同步索引 `mtime` 并在复用 WT BAM 检查中容忍 `≤ 15 s` 竞态偏差，避免误触发数分钟重索引；修复 `minibwa index --help` 管道 `SIGPIPE` 隐患。
