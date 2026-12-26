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
   - 在同一套过滤变异上同步运行 **MutMap v3.0.0** 精确解析 PMF `SNP-index`、**Magwene $G'$-统计量**（左尾 MAD 对数正态零分布 + BH-FDR）与 **Hill $\mathrm{ED}^4$**（`median + 3×MAD`）三算法交叉验证，显著抑制单算法假阳性。
   - 内置零 Java 纯 Python GFF3 注释引擎、5 物种离线克隆基因表型库、16 作物蛋白结构域注释及一键热力学引物设计（**Sanger**、**天然 CAPS 酶切**、**单碱基错配 dCAPS**、**FAM/HEX KASP**）。
2. **转基因成分与插入位点检测（Transgene & T-DNA Screening）**
   - 将双端 FASTQ 或 BAM/SAM 比对至「宿主基因组 + 内置 **46 种植物转基因与载体骨架元件库**（或自定义 FASTA/GenBank `.gb/.gbk` 载体）」。
   - 支持 **21-mer 宿主内源同源自动屏蔽**、可选 **野生型（WT）阴性对照扣减** 及基于不协调配对/分裂读段的植物基因组插入位点精确定位与 GFF3 基因注释。
3. **基因编辑与材料变异对比（Cultivar / Material Comparison）**
   - 统一支持双样本材料对比、单材料直比参考基因组及 CRISPR 靶点/PAM 核验；支持杂合、`0/0→1/2` 双等位复合杂合与低频嵌合突变独立救回，提供基于 SQLite 的全量变异/基因分页检索与流式 CSV 导出。
4. **双基因组组装差异比对（Two-Genome Assembly Diff）**
   - 支持通过 WSL2/本机 `minimap2` 或内置纯 NumPy 共线性引擎，一键比对两套品种参考基因组，直出共线性区间、SNP/InDel/SV 差异与受累基因表型注释。

---

## 核心特性

- **零门槛本地原位分析**：采用系统原生文件选择器，大体积 FASTQ/BAM/VCF 原位读取不拷贝至 C 盘；支持中英文一键无损切换。
- **个人电脑级上游全流程（`FASTQ → VCF`）**：Windows 端内置约 21 MB 精简离线生信工具包（`fastp`、`minibwa`、`bwa-mem2`、`bwa`、`minimap2`、`samtools`、`bcftools`）与微软官方 `wsl_update_x64.msi`；自适应线程与排序内存预算、2–10 Mb BED 动态分块并行检出、历史 WT BAM 自动复用、任务结束自动回收 WSL2 页缓存与中间 Clean Data，支持热重启与断点续跑。
- **内置多作物离线知识库**：
  - **41,791 个已克隆/功能基因**（覆盖水稻 FunRiceGenes + Oryzabase + 33,663 对 RAP–MSU 映射 + **10 套水稻品种 309,072 条同源注释桥**、拟南芥、玉米 B73 v5、番茄、大豆，并支持任意物种自定义 CSV/TSV 导入）；
  - **762,257 个基因**的 **Pfam / InterPro / UniProt** 蛋白结构域离线注释（覆盖 **16 种常用植物**）；
  - 内置 **23 套官方配对参考基因组与 GFF3 注释库**（16 种作物），支持工作台一键断点续传下载与自动关联注释。
- **出版级交付与便携恢复**：每个已完成任务自动生成单层 `00_核心结果直达/` 文件夹、零 CDN 离线 HTML 总结报告、交互式染色体缩放图谱及一键 **SCI 投稿图包（`.zip`）**（300 DPI PNG、PDF/SVG 矢量图、防公式注入 CSV 表格及预填英文 `Methods_and_Legends_Template.md`）；拷贝或迁移回 `runs/` 目录的历史结果文件夹会自动扫描并恢复至结果中心。

---

## 快速上手

### 方式一 · Windows 便携版（Windows 10/11 x64，内置 Python 3.12）

1. 从 [最新 Release](https://github.com/killlove4047-cloud/SeqFree/releases/latest) 下载 **`SeqFree-Windows-Portable-3.1.1.zip`**，解压至剩余空间充足的非系统盘可写目录（如 `D:\SeqFree-3.1.1`）。
2. 若托盘中有旧版本在运行请先退出，双击 **`SeqFree.exe`**（或英文界面 **`Start_in_English.cmd`**）即可打开工作台。
3. 离线 VCF/BAM/SAM 分析与内置示例无需 WSL2 即可立即运行；如需本机处理 FASTQ 原始数据，按工作台引导一键完成 WSL2 环境部署即可。

### 方式二 · macOS 版（Apple Silicon M1–M4 & Intel）

1. 从 [最新 Release](https://github.com/killlove4047-cloud/SeqFree/releases/latest) 下载 **`SeqFree-macOS-3.1.1.zip`** 并解压至可写目录。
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

## 典型实测基准

1. **水稻 *Hd16* / *EL1* 基因克隆（45.0 GB 双端 Clean Data）**：普通 Windows 办公电脑（12 线程，31.8 GB 内存）从原始 FASTQ 到分子标记端到端耗时 **66.2 分钟**（复用 WT BAM 仅 **~32.0 分钟**），零 OOM、零 C 盘爆满，唯一锁定 `Chr3: 27.50–36.30 Mb` 三算法共识峰，精准将因果基因 **`Hd16` / `EL1`（`LOC_Os03g57940`, `p.Ala331Val`）** 排在 S 级第 1 位，并自动输出 Sanger、*NheI* 天然 CAPS 与 KASP 引物。
2. **拟南芥 *son1* / *BIG* 跨物种验证（`SRP119118`，12.05 GB Raw Data）**：Windows/WSL2 端到端比对 TAIR10，精准定位已发表的剪接受体因果突变（`AT3G02260`, `Chr3:433,767 C>T`, `SNP-index = 1.00`）。
3. **水稻 TKC2 *SE5* 转基因清除与 CRISPR 核验（`PRJNA1254482`）**：自动区分转基因阳性株系与无外源 DNA 残留株系、定位宿主 T-DNA 插入断点，并完整检出 *SE5*（`LOC_Os06g40080`）靶点杂合/嵌合移码编辑。

---

## 开源许可、引用与反馈

- **开源协议**：GNU General Public License v3.0 or later（[LICENSE](LICENSE)）。
- **永久存档 DOI（Zenodo Concept DOI）**：[10.5281/zenodo.25012994](https://doi.org/10.5281/zenodo.25012994)
- **引用规范**：完整软件与第三方生信工具/数据库引用信息及商业使用边界详见 [CITATION.cff](CITATION.cff) 与 [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)。
- **开发单位**：四川农业大学水稻研究所（Rice Research Institute, Sichuan Agricultural University）
- **联系人**：孙昌辉（Changhui Sun） · [sunhui0307@163.com](mailto:sunhui0307@163.com) — 使用中如遇任何 Bug 或建议，欢迎随时邮件反馈或提交 GitHub Issue。
