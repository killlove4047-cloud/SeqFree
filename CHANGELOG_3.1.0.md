# SeqFree 3.1.0

Release date: 2026-12-21

## Highlights
1. **精简免配一体化架构（Windows 瘦身 ~80%）**:
   - 移除体积庞大的静态 Ubuntu rootfs 缓存（改由首次部署时自动从南京大学国内高速镜像断点续传下载，官方源自动兜底）；
   - 通过 ELF 最小动态库闭包提取并 strip，将内置离线生信工具包 `seqfree-bioenv-linux-x86_64.tar.gz` 从 `204.8 MB` 极致精简至 `~21 MB`（含 `fastp`、`minibwa`、`bwa-mem2`、`bwa`、`minimap2`、`samtools`、`bcftools`、`tabix`、`bgzip`），2–5 秒离线解压即用；
   - 保留内置微软官方 WSL2 内核更新包 `wsl_update_x64.msi`（`16.3 MB`），彻底消除首次开启 WSL2 报「需要更新其内核组件」的手工排查门槛；
   - 新增首次启动自动检测并修复 WSLg `rdclientax.dll` 损坏机制（发现损坏时立即写入 `guiApplications=false` 禁用 WSLg 弹窗，并自动调用 `wsl --update` / `sfc /scanfile` 修复官方组件）。
2. **16 GB 内存电脑 WSL2 9P 稳定性修复**:
   - 低内存 WSL2 自动禁用 `dd` FIFO 预读并收紧排序缓存上限（`256 MB`），高内存预读块由 `4M` 降至 `256K`，修复读取未压缩 `.fq` 时触发 `Cannot allocate memory` / `SIGPIPE (141)` 的问题；
   - 每完成一个分析任务自动回收 WSL2 Linux 页缓存（`drop_caches`）与主进程已落盘日志缓冲，降低 16 GB 机器连续排队运行内存压力。
3. **转基因检测与品种注释增强**:
   - 内置转基因 DNA 元件库扩充至 **46 种**（含 TKC2 自杀/报告模块与 GFP/YFP/mCherry/LUC/GUS/FLAG/HA/Myc/His6/GST 标签）；
   - 新增宿主内源防误报两层屏蔽机制与水稻品种基因组 → `NIP_MSU7` 离线同源自动映射注释桥；
   - 优化「新建分析」首页下方信息卡片与记录区的双栏像素级对齐。
4. **多作物离线基因注释、靶点杂合救回、全量分页搜索与全链路稳定性加固**:
   - 离线蛋白结构域与跨物种同源库扩容至 **16 种常用作物（76.2 万基因）** 与 **10 套水稻主栽品种（30.9 万同源映射）**；
   - 基因编辑靶点检测支持杂合 / `0/0→1/2` 双等位复合杂合 / 低频嵌合独立救回，并修复 `ALLOW_MULTIALLELIC` 并行导出与双等位 VCF 归并写出；
   - 结果主页变异/基因清单取消 Top 25 截断，全面支持全量分页、表型聚焦、离线描述/同源搜索及与筛选同步的 CSV/SCI 投稿包导出；
   - 修复外置硬盘断开 WSL2 进程树回收、转基因批量 FASTQ 标准命名配对（`_R1_001` / `_1.clean` / `_val_1`）、重跑靶点回填及 macOS 首启断网自愈。
