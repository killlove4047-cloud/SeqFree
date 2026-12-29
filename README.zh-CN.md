# SeqFree v3.1.1

<p align="center">
  <a href="README.md">English</a> | <strong>简体中文</strong>
</p>

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Platform: Windows 10/11 & macOS](https://img.shields.io/badge/Platform-Windows%2010%2F11%20%26%20macOS-0078D6.svg)](#快速上手)
[![UI: English / 中文](https://img.shields.io/badge/UI-English%20%2F%20%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-0F6D7A.svg)](#中英文切换)
[![Python 3.10–3.12](https://img.shields.io/badge/Python-3.10%E2%80%933.12-3776AB.svg)](pyproject.toml)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25012994.svg)](https://doi.org/10.5281/zenodo.25012994)

> **SeqFree：面向个人电脑的零代码植物常规重测序桌面工作台（免编程、免超算、省外包）** *（由 PhenoBSA v1.x 全面演进升级）*

**SeqFree** 是一款开源、跨平台（**Windows 10/11 便携版** & **macOS Apple Silicon / Intel**）的植物常规全基因组重测序一体化桌面软件，让科研人员无需编写命令行、无需依赖超算集群、也无需高额分析外包，即可在普通办公电脑上完成从原始测序数据到候选基因与分子标记设计的全流程分析。

完整更新说明见 [CHANGELOG_3.1.1.md](CHANGELOG_3.1.1.md)，双端安装包请在 [GitHub Releases](https://github.com/killlove4047-cloud/SeqFree/releases/latest) 直接下载。

---

## 四大核心分析模块

1. **基因定位克隆（MutMap / MutMap+ / 无亲本单池 BSA）**
   - 在同一套过滤变异上同步运行 **MutMap v3.0.0** 精确解析 PMF `SNP-index`、**Magwene $G'$-统计量**（左尾 MAD 对数正态零分布 $\hat{\sigma} = \max(1.4826 \times \mathrm{MAD}_{\text{left}}, 0.12)$ + BH-FDR；仅当全基因组零窗口满足 $\mathrm{BH\text{-}FDR} \le 0.05$ 时绘图参考线回退至理论 Bonferroni 上界）与 **Hill $\mathrm{ED}^4$**（$\mathrm{median}(\mathrm{ED}^4) + 3 \times 1.4826 \times \mathrm{MAD}(\mathrm{ED}^4)$）三算法交叉验证，显著抑制单算法假阳性。
   - 内置零 Java 纯 Python GFF3 注释引擎、5 物种离线克隆/功能基因表型库、16 作物蛋白结构域注释及一键 SantaLucia 热力学引物设计（**Sanger**、**天然 CAPS 酶切** [32 种酶]、**单碱基错配 dCAPS**、**FAM/HEX KASP**）。
2. **转基因成分与插入位点检测（Transgene & T-DNA Screening）**
   - 将双端 FASTQ 或 BAM/SAM 比对至「宿主基因组 + 内置 **46 种 NCBI 核验植物转基因与载体骨架元件库**（或自定义 FASTA/GenBank `.gb/.gbk` 载体）」。
   - 支持 **21-mer 宿主内源同源自动屏蔽**、可选 **自有野生型（own-WT）阴性对照扣减** 及基于不协调配对/分裂读段的植物基因组插入位点精确定位与 GFF3 基因注释。
3. **基因编辑与材料变异对比（Cultivar / Material Comparison）**
   - 统一支持双样本材料对比（配对自有 WT 过滤亚系背景）、单材料直比参考基因组及 CRISPR 靶点/PAM 核验；支持杂合、`0/0→1/2` 双等位复合杂合与浅层编辑突变独立救回，提供基于 SQLite 的全量变异/基因分页检索与流式 CSV 导出（无 Top-N 截断）。
4. **双基因组组装差异比对（Two-Genome Assembly Diff）**
   - 支持通过 WSL2/本机 `minimap2`（`asm5`/`asm10`/`asm20`）或内置零依赖纯 NumPy 共线性引擎，一键比对两套品种参考基因组，直出共线性区间、SNP/InDel/SV 差异与受累基因表型注释。

---

## 核心特性

- **零门槛本地原位分析**：采用系统原生文件选择器，大体积 FASTQ/BAM/VCF 原位读取不拷贝至 C 盘；支持中英文一键无损切换。
- **个人电脑级上游全流程（`FASTQ → VCF`）**：Windows Full 完整版（`120.6 MB`）内置 `20.6 MB` 精简离线生信工具包（`fastp`、`minibwa`、`bwa-mem2`、`bwa`、`minimap2`、`samtools`、`bcftools`）与 `16.3 MB` 微软官方 `wsl_update_x64.msi`（`53.3 MB` Lite 轻量版首次配置 WSL2 时按需联网下载）；macOS 端采用本机原生工具链；自适应线程与排序内存预算、16 GB 低内存防爆机制、外置 USB 盘 I/O 保护、2–10 Mb BED 动态分块并行检出、历史 WT BAM 自动复用、任务结束自动回收 WSL2 页缓存与中间 Clean Data，支持热重启与断点续跑。
- **内置多作物离线知识库**：
  - **41,791 个已克隆/功能注释基因**（覆盖水稻 4,554 个 FunRiceGenes 克隆基因 + Oryzabase + 33,663 对 RAP–MSU 映射 + **10 套水稻品种 309,072 条同源注释桥**、拟南芥 TAIR/Araport11、玉米 MaizeGDB B73 v5、番茄 SGN、大豆 SoyBase，并支持任意物种自定义 CSV/TSV 导入）；
  - **762,257 个基因**的 **Pfam / InterPro / UniProt** 蛋白结构域离线注释（覆盖 **16 种常用植物**；Full/macOS 版内置，Lite 版可按需选装 `ProteinDomains-Addon`）；
  - 内置 **23 套官方配对参考基因组与 GFF3 注释库**（16 种作物），支持工作台一键断点续传下载与自动关联注释。
- **出版级交付与便携恢复**：每个已完成任务自动生成单层 `00_核心结果直达/` 文件夹、零 CDN 离线 HTML 总结报告、交互式染色体缩放图谱及一键 **SCI 投稿图包（`.zip`）**（300 DPI PNG、PDF/SVG 矢量图、防公式注入 CSV 表格及预填英文 `Methods_and_Legends_Template.md`）；拷贝或迁移回 `runs/` 目录的历史结果文件夹会自动扫描并恢复至结果中心。

---

## 快速上手

### 方式一 · Windows 便携版（Windows 10/11 x64，内置 Python 3.12）

1. 从 [最新 Release](https://github.com/killlove4047-cloud/SeqFree/releases/latest) 下载 **`SeqFree-Windows-Portable-3.1.1-Lite.zip`**（`53.3 MB`，推荐轻量下载）或 **`SeqFree-Windows-Portable-3.1.1.zip`**（`120.6 MB`，完整离线版内置 16 物种蛋白结构域库、`20.6 MB` 离线 WSL2 生信包与 `16.3 MB` `wsl_update_x64.msi`），解压至剩余空间充足的非系统盘可写目录（如 `D:\SeqFree-3.1.1`）。
2. 若托盘中有旧版本在运行请先退出，双击 **`SeqFree.exe`**（或英文界面 **`Start_in_English.cmd`**）即可打开工作台。
3. 离线 VCF/BAM/SAM 分析与全部 5 分钟内置示例无需 WSL2 即可立即运行；如需本机处理 FASTQ 原始数据，按工作台引导一键完成 WSL2 环境部署即可（Full 版自带离线安装包，Lite 版首次按需联网下载）。
4. *（Lite 版可选扩展）* 如需离线 16 物种蛋白结构域注释，下载 **`SeqFree-ProteinDomains-Addon-3.1.1.zip`**（`26.3 MB`）解压至 `app/data/` 即可。

### 方式二 · macOS 版（Apple Silicon M1–M4 & Intel）

1. 从 [最新 Release](https://github.com/killlove4047-cloud/SeqFree/releases/latest) 下载 **`SeqFree-macOS-3.1.1.zip`**（`36.2 MB`，推荐完整版）或 **`SeqFree-macOS-3.1.1-Lite.zip`**（`9.7 MB`）并解压至可写目录。
2. 双击 **`启动_SeqFree.command`**（英文界面可双击 **`Start_SeqFree_EN.command`**）。首次运行将自动检测 Python 3.10–3.13 并在 `~/.seqfree/venv-3.1` 构建跨版本共享虚拟环境（仅首次约 1–3 分钟，后续重启或升级版本均秒开）。
3. 离线 VCF 分析、材料对比、转基因 BAM/SAM 检测与纯 NumPy 双基因组比对开箱即用；如需本机处理 FASTQ 与 `minimap2` 双基因组比对，运行目录内的 **`安装上游生信工具_macOS.command`** 即可。首次遇到 macOS 安全拦截请参阅压缩包内 `【首次打不开点这里】macOS放行说明.txt`（或仓库内 [MACOS_GATEKEEPER.txt](docs/zh-CN/MACOS_GATEKEEPER.txt)）。

### 方式三 · 从源码运行与测试

```bash
git clone https://github.com/killlove4047-cloud/SeqFree.git
cd SeqFree
pip install -e . -e vendor/MutMap-master
python -m unittest discover -s tests -v
python -m app.main    # 浏览器访问 http://127.0.0.1:18765
```

---

## 中英文切换

首次启动可从引导向导或右上角 **EN / ZH** 按钮随时切换界面语言（Windows/macOS 亦提供独立的英文启动脚本）。语言偏好保存在本地，切换语言不会重置当前表单参数、不会重新提交分析，也不会改写任何原始结果文件。

---

## 跨平台实测验证基准（24 组已完成运行，0 OOM）

在两台普通个人电脑——**Windows 10 台式机**（Intel Core i5-12400，12 线程，31.8 GB 内存，24 GB WSL2）与 **无风扇 MacBook Air M4**（10 核，16.0 GB 统一内存）——上，基于 4 组公开发表的高质量数据集（基因组跨度 `120 Mb–2.18 Gb`，18 倍跨度）完成全流程验证：

| 工作流 | 公开验证数据集与参考基因组 | Windows i5-12400 | MacBook Air M4 (16 GB) | 核心实测结果与跨系统一致性 |
| :--- | :--- | :---: | :---: | :--- |
| **W1 · 水稻基因定位** | *OsLHY*/*lem1*（`PRJCA084682`，~18 Gb Clean，NIP_MSU7；Sun *et al.*, 2021, *PBJ*） | 21.3 分钟（SSD）<br>36.9 分钟（USB） | 15.5 分钟 | **双端 100% 完全一致** · 583 变异锁定 Chr8:0.00–8.60 Mb 首选峰（压制 12 个 `ED⁴` 单算法假峰），**因果基因 *OsLHY*/*OsCCA1*（`LOC_Os08g06110`, `p.Arg15Lys`, `SI=1.00`, `DP=16×`）稳居 S 级第 1 位** |
| **W1 · 拟南芥基因定位** | *dii365.3*/*CYP83A1*（`PRJNA646686`，11.6 Gb Clean，TAIR10；Casanova-Sáez *et al.*, 2025） | 15.9 分钟 | 12.8 分钟 | **双端 100% 完全一致** · 1,084 变异锁定 **全基因组唯一 3/3 共识峰** Chr4:0.50–14.95 Mb（`G'=76.51`, `FDR=2.02×10⁻⁴`），距峰顶 60 kb 内双双检出原文 *CYP83A1* EMS 错义突变（`p.Thr178Met` 与 `p.Arg401Cys`） |
| **W1 · 2.18 Gb 玉米无亲本定位** | *gt1*;*ra3-rzl4*（`PRJNA656888` / `SRR12442711`，30.0 Gb，B73 v5；Klein *et al.*, 2022, *PNAS*） | 7.54 小时<br>（225 分块 7.9 分，0 OOM） | 6.41 小时<br>（225 分块 6.2 分，0 OOM） | **99.998% 变异一致**（`913,373` vs `913,356`） · 双端零内存溢出，精确一致锁定 Chr1（`gt1`/A619）与 Chr7:167.00–183.50 Mb（***RA3***, `G'=27.18`, `FDR=7.56×10⁻¹¹`）两个真 3/3 峰，自动剔除 Chr3/Chr9 假峰 |
| **W2 · 三株系转基因审计** | 水稻 TKC2（`PRJNA1254482`，下采样至 3.0 Gb/株系 ± 4.0 Gb 自有 WT `SRR34298246`；Zhu *et al.*, 2025, *PBJ*） | 12.7 分钟（无WT，3 株系）<br>19.8 分钟（+WT，3 株系） | 3.4–3.5 分钟（无WT，单株）<br>8.7 分钟（+WT，单株） | **±WT 均达 100% 灵敏度与特异性** · 精准判别 RUBY+ 阳性 Cat1（FAIL：16/46 元件含 *HvLTP2*，2 HIGH 断点）、**肉眼难辨的沉默绿苗阳性逃逸株 Cat2**（FAIL：15/46 元件，内源 *OsNFYB1* 自动屏蔽，3 HIGH 断点）与无转基因阴性绿苗 Cat3（PASS：0/46，0.0%）；21-mer 自动屏蔽 6 段水稻同源区间 |
| **W3 · 自有 WT 降噪与编辑核验** | 水稻 *SE5* 三株系 ±自有 WT 完整消融（`PRJNA1254482`，ZH11；Zhu *et al.*, 2025, *PBJ*） | 5.8–6.2 分钟（无WT）<br>11.9–14.0 分钟（+WT） | 8.8 分钟（Cat1 +WT） | **Cat1 双端 100% 字节一致** · 配对自有 WT 使三株系 ZH11 亚系背景噪音骤降 **91.9%（Cat1: 8,934→726）**、**91.4%（Cat2: 8,905→770）** 与 **91.0%（Cat3: 8,108→731）**；成功救回 Cat1 杂合 *SE5* SalI 移码编辑（`Chr6:24,520,686 GA>GAA`, `GT=0/1`, `AF=0.43`, `DP=7×`） |
| **W4 · 双基因组组装差异比对** | NIP_MSU7 (ref) → ZH11 (query)，~375 Mb（Kawahara *et al.*, 2013；Qin *et al.*, 2021） | 9.3 分钟（`minimap2`）<br>2.4 分钟（`pure-NumPy`，免 WSL2） | 4.5 分钟（`minimap2`）<br>1.4 分钟（`pure-NumPy`） | **两套引擎双端均 100% 完全一致** · `minimap2` v2.31（`342,202` 小变异、`1,124` SVs、`28,849` 突变基因）；零依赖纯 NumPy 引擎提速 3.2–3.9×（`335,248` 变异、`2,415` SVs），突变基因一致率 `99.0%P / 95.5%R`、编码基因 `97.7%P / 88.2%R`、精确 SNP `73.6%P / 67.3%R` |

---

## 开源许可、引用与反馈

- **开源协议**：GNU General Public License v3.0 or later（[LICENSE](LICENSE)）。
- **永久存档 DOI（Zenodo Concept DOI）**：[10.5281/zenodo.25012994](https://doi.org/10.5281/zenodo.25012994)
- **引用规范**：完整软件与第三方生信工具/数据库引用信息及商业使用边界详见 [CITATION.cff](CITATION.cff) 与 [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)。
- **开发单位**：四川农业大学水稻研究所（Rice Research Institute, Sichuan Agricultural University）
- **联系人**：孙昌辉（Changhui Sun） · [sunhui0307@163.com](mailto:sunhui0307@163.com) — 使用中如遇任何 Bug 或建议，欢迎随时邮件反馈或提交 GitHub Issue。
