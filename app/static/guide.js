/* SeqFree · 8-Step Scenario-Aware Bilingual Interactive Tour. */
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const t = (zh, en) => window.PhenoI18n?.isEn?.() ? en : zh;
  const count = 8;
  const clamp = (x, min, max) => Math.max(min, Math.min(x, max));
  const icon = path => `<svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="2"><path d="${path}"/></svg>`;
  const arrow = icon("M3 12h17m-6-6 6 6-6 6");
  const close = icon("M5 5l14 14M19 5 5 19");

  window.createStartGuide = ({state, preview, apply, canEdit, demo, markSeen}) => {
    const dialog = $("first-guide");
    const trigger = $("btn-guide");
    const doc = document.documentElement;
    let shown = false, savedKey = "", step = 0, plan, editable, changed;
    let activeNodes = [], focusBefore, startX, startY, frame = 0, observer;
    const blocked = [];
    const targets = [
      "#express-intent-group",
      "#express-submode-seg",
      ".mail-dual-slots",
      "#express-fq-genomes-wrap",
      "#btn-express-send,.express-checklist-card",
      ".header-actions",
      ".nav-seg [data-view=monitor]",
      ".nav-seg [data-view=results]",
    ];

    function resolveSelector(s = step) {
      const isTg = plan?.intent === "transgene";
      const genomeMode = Boolean(plan?.intent === "compare" && plan?.genomeCompare);
      if (s === 1) {
        if (isTg) return "#express-transgene-box";
        if (genomeMode) return "#express-genome-pair-box";
        return "#express-submode-seg";
      }
      if (s === 2) {
        if (isTg) return "#tg-ref-section";
        if (genomeMode) return "#express-genome-pair-box";
        if (!editable && plan?.guidedType === "vcf" && $("express-sample-bar")?.getClientRects().length) {
          return "#express-sample-bar";
        }
        if (plan?.singleBulk && plan?.guidedType !== "vcf") return "#express-mut-slot";
        return ".mail-dual-slots";
      }
      if (s === 3) {
        if (isTg) return "#step-card-transgene-vector";
        if (genomeMode) return "#express-genome-params-bar";
        if (plan?.guidedType === "vcf") return ".mail-common-strip";
        return "#express-fq-genomes-wrap";
      }
      return targets[s];
    }

    function message() {
      const isTg = plan.intent === "transgene";
      const compare = plan.intent === "compare";
      const genomeMode = Boolean(compare && plan.genomeCompare);
      const single = plan.singleBulk;
      const type = plan.guidedType;
      const who = compare ? t("待测材料", "target line") : t("F₂ 突变混池", "F₂ mutant bulk");
      const control = compare
        ? t("对照材料", "control line")
        : plan.isPlus ? t("野生型混池", "wild-type bulk") : t("野生型亲本", "wild-type parent");

      switch (step) {
        case 0:
          return [
            t("选择四大常规重测序场景", "Choose a Routine Resequencing Workflow"),
            t("SeqFree 覆盖实验室最常用的四类任务，各司其职：", "SeqFree unifies four focused routine plant resequencing workflows:") +
              (editable ? "" : t("（当前已附入文件，本向导仅作演示，不改动您的配置）", " (Files attached; tour keeps your settings)")),
            [
              t("<b>基因定位克隆 (MutMap / BSA)</b>：从混池 FASTQ/VCF 锁定因果基因与候选区间。", "<b>Gene Cloning (MutMap / BSA)</b>: map causal mutations and intervals from bulk FASTQ/VCF."),
              t("<b>转基因成分与插入位点检测</b>：筛查外源转基因/骨架残留，并定位植物基因组插入位点。", "<b>Transgene & Insertion Audit</b>: screen exogenous transgene/backbone fragments and map host insertion loci."),
              t("<b>基因编辑与材料变异检测</b>：支持 CRISPR 靶点/PAM 编辑验证，以及诱变/品种相对 WT 的变异与功能基因分析。", "<b>Gene Editing & Line Variant Diff</b>: verify CRISPR targets/PAMs and profile mutant or cultivar variants vs. WT."),
              t("<b>双基因组组装差异比对</b>：品种 A 与品种 B 组装 FASTA 共线性比对，输出 SNP/InDel 与大片段 SV。", "<b>Two-Genome Assembly Comparison</b>: direct FASTA-vs-FASTA synteny alignment for SNPs, InDels, and large SVs."),
            ],
          ];
        case 1:
          if (isTg) {
            return [
              t("放入待检株系与可选 WT 阴性对照", "Attach Plant Lines & Optional WT Control"),
              t("与 MutMap 布局一致：在 Step 2 右侧多选待检株系的双端 FASTQ / BAM / SAM；可选在左侧放入野生型阴性对照屏蔽植物内源同源假阳性。", "Same layout as MutMap: multi-select paired FASTQ or BAM/SAM on the right in Step 2; optionally attach a WT negative control on the left to mask endogenous homology."),
              [],
            ];
          }
          if (genomeMode) {
            return [
              t("放入两个已组装品种基因组", "Select Two Assembled Genomes"),
              t("左侧选择基准品种 A，右侧选择对比品种 B；支持本机浏览、拖拽上传，或直接点选下方基因组库已下载品种。", "Pick Reference A on the left and Query B on the right via local picker, upload, or Genome Hub chips."),
              [],
            ];
          }
          if (compare) {
            return [
              t("选择材料差异对比方式", "Choose Comparison Mode"),
              t("根据手头是否有野生型对照数据选择子模式：", "Choose based on your available wild-type control:"),
              [
                t("<b>双样本对比</b>：同时有野生型对照与待测材料测序数据（或含两列的多样本 VCF）。", "<b>Two-Sample</b>: both WT control and target reads (or joint VCF)."),
                t("<b>直比参考基因组</b>：仅测了待测材料时，直接以所选参考基因组作野生型对照。", "<b>Direct vs. Reference</b>: target line only compared against reference."),
              ],
            ];
          }
          return [
            t("按实验群体选择 MutMap 子模式", "Choose MutMap Experimental Design"),
            t("对应不同遗传群体配置最严谨的统计模型：", "Match the statistical model to your mapping population:"),
            [
              t("<b>标准 MutMap</b>：野生型亲本单株 vs. F₂ 突变混池。", "<b>Standard MutMap</b>: WT parent vs. F₂ mutant bulk."),
              t("<b>双混池 MutMap+</b>：野生型混池 vs. 突变混池，自动计算双向 ΔSNP-index。", "<b>MutMap+</b>: WT F₂ bulk vs. mutant F₂ bulk (two-sided ΔSNP-index)."),
              t("<b>无亲本单混池</b>：纯系参考背景（如日本晴/Col-0）下仅测突变混池，支持 EMS 降噪。", "<b>Single Bulk vs. Ref</b>: isogenic reference background with optional EMS filter."),
            ],
          ];
        case 2:
          if (isTg) {
            return [
              t("选择宿主参考基因组、GFF3 与数据类型", "Select Host Reference, GFF3 & Data Type"),
              t("在 Step 3 选择或从基因组库点选宿主参考基因组（可选 GFF3 标注插入位点附近基因），并选择 Clean / Raw FASTQ 质控模式。", "In Step 3 pick a host reference genome (plus optional GFF3 to annotate host genes at insertion loci) and choose Clean/Raw FASTQ mode."),
              [],
            ];
          }
          if (genomeMode) {
            return [
              t("双基因组核对与一键对调", "Verify Genome Pair & Quick Swap"),
              t("确认基准品种 A 与对比品种 B 不是同一份文件；点中间「⇄ 对调」可互换基准与对比方向。", "Ensure Genome A and Genome B are distinct assemblies; use Swap to flip reference direction."),
              [],
            ];
          }
          if (!editable && type === "vcf" && $("express-sample-bar")?.getClientRects().length) {
            return [
              t("核对 VCF 样本列配对", "Verify VCF Sample Columns"),
              t("确认左侧野生型对照与右侧待测材料列对应无误；点中间「⇄ 对调」可快速修正顺序。", "Verify WT control and target columns match your design; click Swap if reversed."),
              [],
            ];
          }
          return [
            t(editable ? "选择数据类型并放入测序文件" : "核对样本分组文件", editable ? "Select Data Type & Attach Files" : "Check Sample Files"),
            type === "vcf"
              ? t("已有合并 VCF 时无需在此选择 FASTQ，下一步直接导入 VCF 即可（约 1 分钟出图）。", "With an existing VCF, skip the FASTQ slots and import your VCF in the next step.")
              : (single
                ? t(`参考基因组作对照，只需在右侧橙色槽放入 ${who} 的双端 R1 + R2。`, `Reference acts as control; attach R1 + R2 for ${who} in the right slot only.`)
                : t(`① 放 ${control}，② 放 ${who}。每组同时选择双端 R1 和 R2。`, `Slot 1: ${control}; Slot 2: ${who}. Select paired R1 and R2 for each.`)),
            [
              t("<b>原位挂载</b>：GB 级大 FASTQ 请点主按钮直接读取，不复制文件、不占 C 盘。", "<b>Zero-copy</b>: native picker reads large FASTQ files in place."),
              t("<b>WT BAM 复用</b>：同一亲本多个突变体时，点「复用历史 WT BAM」提速约一倍。", "<b>WT BAM Reuse</b>: reuse an aligned WT BAM across mutants (~2x faster)."),
            ],
          ];
        case 3:
          if (isTg) {
            return [
              t("配置转基因载体序列与自定义元件", "Configure Transgene Vectors & Custom Elements"),
              t("在 Step 4 上传完整载体文件（.fa/.gb/.gbk），点击「+ 添加自定义序列」手动录入任意靶标/元件片段，或直接启用内置 46 种通用元件库。", "In Step 4 attach a vector file (.fa/.gb/.gbk), click '+ Add Custom Sequence' to paste custom target sequences, or use the built-in 46-element panel."),
              [],
            ];
          }
          if (genomeMode) {
            return [
              t("挂载 GFF3 注释与分歧度预设", "Set GFF3 Annotation & Divergence Preset"),
              t("可选挂载基准品种 A 的 GFF3 注释开启蛋白变异与表型关联；品种内比较建议用 asm5，远缘/亚种间可选 asm10 或 asm20。", "Optionally attach Genome A's GFF3 for gene/phenotype linking; choose asm5 (intra-species) or asm10/asm20."),
              [],
            ];
          }
          if (type === "vcf") {
            return [
              t("导入 VCF 并匹配同版参考基因组", "Import VCF & Match Reference Assembly"),
              t("点击「选择 VCF / FASTA / GFF3」导入合并 VCF；如需精确基因注释与引物设计，请匹配同一组装版本的 FASTA 和 GFF3。", "Import your VCF here; attach matching FASTA + GFF3 from the same assembly for gene annotation & primer design."),
              [],
            ];
          }
          return [
            t("选择参考基因组与配套 GFF3 注释", "Select Reference Genome & GFF3 Annotation"),
            t("可直接点选「基因组库」已下载的作物参考（选择本地 FASTA 时也会自动匹配同目录同名 GFF3）；材料对比模式下还可在下方 Step 4 可选添加多个基因编辑靶点 / PAM 自动验证编辑是否成功。", "Click a ready Genome Hub assembly (or attach local FASTA/GFF3); in Comparison mode you can also add editing targets / PAMs in optional Step 4."),
            [],
          ];
        case 4:
          return [
            t("核对右侧就绪清单，一键启动", "Check Readiness Checklist & Launch"),
            t("右侧「分析就绪清单」全部打勾后，下方蓝色主按钮即刻亮起。点击清单中的任意待办项可直接定位到对应控件。", "Once all items in the right Readiness Checklist are green, click the primary button below to launch. Click any pending item to jump to its control."),
            [],
          ];
        case 5:
          return [
            t("顶部工具栏：基因组库、历史续跑与硬件体检", "Toolbar: Genome Hub, History & Hardware"),
            t("随时通过顶部快捷按钮管理常用资源与本机算力：", "Manage shared assemblies, saved jobs, and system resources anytime:"),
            [
              t("<b>基因组库</b>：内置 23 套常见作物官方参考基因组与注释（水稻/玉米/小麦/大豆/番茄/拟南芥等）一键下载。", "<b>Genomes</b>: 1-click download across 23 crop reference assemblies & GFF3s."),
              t("<b>历史记录</b>：查看过往任务、检索对比，或对中断任务点击「从断点继续」。", "<b>History</b>: inspect past runs or resume interrupted tasks from checkpoints."),
              t("<b>硬件体检 & EN/ZH</b>：查看本机内存/固态盘推荐配置；右上角随时无缝切换中英文界面。", "<b>Hardware & EN/ZH</b>: check RAM/SSD headroom and switch language anytime."),
            ],
          ];
        case 6:
          return [
            t("运行进度实时追踪与热重启保护", "Live Progress & Safe Hot-Restart"),
            t("启动后自动跳转「运行进度」，实时显示当前阶段、CPU/内存占用与日志流：", "Monitor active stage, resource usage, and live logs after launch:"),
            [
              t("大体积 FASTQ 比对阶段几分钟无新日志属正常全速计算；若长时间卡住可点「热重启」，已完成的参考索引、BAM 与分块会自动校验复用。", "Multi-minute quiet periods during large FASTQ alignment are normal; Hot-Restart safely reuses verified indexes and BAMs."),
            ],
          ];
        case 7:
          return [
            t("结果中心、湿实验引物与 SCI 投稿图包", "Results Center, Primers & SCI Export Bundle"),
            t("分析完成后在「结果中心」查看完整可视化结论与交付文件：", "Explore interactive conclusions and publication-ready deliverables in Results:"),
            [
              t("<b>三算法共识与克隆库</b>：SNP-index / G' / ED⁴ 交叉验证 + 5 物种 4.1 万克隆基因与 Pfam 结构域注释。", "<b>Consensus & Cloned-Gene KB</b>: 3-algorithm mapping + 41k cloned genes & Pfam domain impact."),
              t("<b>湿实验闭环与 SCI 导出</b>：一键设计 Sanger / 32 酶 CAPS / dCAPS / KASP 引物，并支持导出 300 DPI + PDF/SVG SCI 投稿图包与「00_核心结果直达」。", "<b>Dry-to-Wet & SCI Bundle</b>: 1-click Sanger/CAPS/dCAPS/KASP primers + 300 DPI/vector SCI bundle + flat deliverable folder."),
            ],
          ];
      }
    }

    function readiness() {
      const el = $("gd-ready");
      if (!el || step !== 4) return;
      if (plan.intent === "transgene") {
        el.classList.remove("caution");
        el.textContent = t(
          "支持双端 FASTQ（经 WSL2/本机比对）与已比对 .bam/.sam，内置 4 株水稻示例无需 WSL2 即可体验。",
          "Supports paired FASTQ and .bam/.sam; the built-in 4-line rice demo runs without WSL2."
        );
        return;
      }
      if (plan.intent === "compare" && plan.genomeCompare) {
        el.classList.remove("caution");
        el.textContent = t("双基因组序列比对支持纯 Windows 原生引擎，无需 WSL2 即可运行。", "Two-genome comparison runs natively on Windows without WSL2.");
        return;
      }
      const env = state.upstreamEnv, type = plan.guidedType;
      const low = ["vcf_recommended", "warning"].includes(state.hardware?.overall_grade);
      const fastq = type === "raw" || type === "clean";
      const ready = env?.can_run_wsl && (type !== "raw" || env.tools?.fastp);
      el.classList.toggle("caution", fastq && ((!ready && !!env) || low));
      el.textContent = type === "vcf"
        ? t("VCF 分析可在 Windows 直接运行，无需 WSL2。", "VCF analysis runs on Windows without WSL2.")
        : !fastq ? t("本机运行 FASTQ 需要 WSL2，VCF 无需 WSL2。", "Local FASTQ analysis needs WSL2. VCF analysis does not.")
        : !env ? t("正在检查本机 FASTQ 环境…", "Checking local FASTQ tools…")
        : !ready ? t("请先在工作台配置 WSL2 和所需工具，或导出 Linux 脚本。", "Set up WSL2 and required tools in the workbench or export a Linux script.")
        : low ? t("请在「硬件体检」中核对可用内存和工作盘空间。", "Check memory and free work drive space in the hardware report.")
        : t("本机 FASTQ 环境已就绪。请确认工作盘有足够空间。", "Local FASTQ tools are ready. Check free space on your work drive.");
    }

    function unblock() {
      for (const el of blocked) el.inert = false;
      blocked.length = 0;
    }
    function isolate() {
      unblock();
      activeNodes = editable ? Array.from(document.querySelectorAll(resolveSelector())) : [];
    }

    function render(focusId = "guide-heading") {
      if (!dialog.open) return;
      if (editable && !canEdit()) { editable = false; changed = false; plan = currentPlan(); preview(); }
      if (editable) preview(plan);
      isolate();
      const [title, details, tips = []] = message();
      const zhNums = ["一", "二", "三", "四", "五", "六", "七", "八"];
      const heading = t(`第${zhNums[step] || step + 1}步：${title}`, title);
      const isTg = plan.intent === "transgene";
      const genomeMode = Boolean(plan.intent === "compare" && plan.genomeCompare);
      const end = step === count - 1;
      const progress = t(`使用向导 · 第 ${step + 1} / ${count} 步`, `Quick guide · Step ${step + 1} of ${count}`);
      const chips = [["clean", "Clean Data"], ["raw", "Raw Data"], ["vcf", "VCF"]];
      const demoName = isTg ? t("4 株转基因检测", "4-Line Transgene") : plan.intent === "compare" ? t("水稻", "Rice") : plan.isPlus ? "MutMap+" : "MutMap";
      const buttons = end && editable && !genomeMode
        ? `<div class="gd-extras">
            ${plan.guidedType && !isTg ? `<button type="button" id="gd-setup">${t("打开专业调参", "Open advanced workbench")}</button>` : ""}
            ${!plan.singleBulk || isTg ? `<button type="button" id="gd-demo">${t(`▶ 一键试跑 ${demoName} 示例`, `▶ Run ${demoName} demo`)}</button>` : ""}
          </div>`
        : "";
      const tipsHtml = tips.length
        ? `<ul class="gd-tips">${tips.map(item => `<li>${item}</li>`).join("")}</ul>`
        : "";
      $("gd-content").innerHTML = `
        <div class="gd-head">
          <span class="gd-badge" id="gd-progress">${progress}</span>
          <button type="button" id="gd-lang" aria-label="${t("切换到英文", "Switch to Simplified Chinese")}">${t("English", "ZH")}</button>
          <button type="button" id="gd-close" aria-label="${t("关闭向导", "Close guide")}">${close}</button>
        </div>
        <h2 tabindex="-1" id="guide-heading" aria-describedby="gd-progress guide-desc">${heading}</h2>
        <p id="guide-desc">${details}</p>
        ${tipsHtml}
        ${step === 2 && editable && !genomeMode && !isTg ? `<div class="gd-types" role="group" aria-label="${t("数据类型", "File type")}">
          ${chips.map(([id, name]) => `<button type="button" data-choice="${id}" aria-pressed="${plan.guidedType === id}">${name}</button>`).join("")}</div>` : ""}
        ${step === 4 ? '<div id="gd-ready" role="status"></div>' : ""}
        ${buttons}
        <div class="gd-footer">
          <div class="gd-dots" role="navigation" aria-label="${t("步骤跳转", "Jump to step")}">${Array.from({length: count}, (_, i) => `<button type="button" data-jump-step="${i}" class="${step === i ? "current" : ""}" title="${t(`跳至第 ${i + 1} 步`, `Step ${i + 1}`)}" aria-label="${t(`第 ${i + 1} 步`, `Step ${i + 1}`)}"></button>`).join("")}</div>
          ${!end ? `<button type="button" id="gd-skip">${t("跳过向导", "Skip")}</button>` : ""}
          ${step ? `<button type="button" id="gd-back">${t("上一步", "Back")}</button>` : ""}
          <button type="button" id="gd-next">${end ? t("完成向导", "Finish tour") : t("下一步", "Next")} ${end ? icon("m5 12 4 4 10-10") : arrow}</button>
        </div>`;
      dialog.dataset.step = step + 1;
      readiness();
      $("gd-content").scrollTop = 0;
      place();
      const toFocus = $(focusId) || dialog.querySelector(`[data-choice="${focusId}"]`) || $("guide-heading");
      toFocus.focus({preventScroll: true});
    }

    function bounds(nodes) {
      const rects = nodes.map(el => el.getBoundingClientRect()).filter(r => r.width && r.height);
      if (!rects.length) return null;
      return {
        left: Math.min(...rects.map(r => r.left)), top: Math.min(...rects.map(r => r.top)),
        right: Math.max(...rects.map(r => r.right)), bottom: Math.max(...rects.map(r => r.bottom)),
      };
    }
    function place() {
      if (!dialog.open) return;
      const card = $("gd-card"), ring = $("gd-spot"), content = $("gd-content");
      const width = dialog.clientWidth, height = dialog.clientHeight;
      const edge = width <= 440 || height < 480 ? 8 : 14, gap = 13;
      const pinned = step >= 5;
      const header = document.querySelector(".global-header");
      const sticky = getComputedStyle(header).position === "sticky";
      const safeTop = pinned ? 3 : sticky ? Math.max(edge, Math.ceil(header.getBoundingClientRect().bottom) + 8) : edge;
      const padding = pinned ? 6 : 10;
      const selector = resolveSelector(step);
      let nodes = Array.from(document.querySelectorAll(selector));
      let r = bounds(nodes);
      if (!r && step === 3) {
        nodes = Array.from(document.querySelectorAll(isTg ? "#step-card-transgene-vector,#step-card-params" : "#step-card-params,#express-composer"));
        r = bounds(nodes);
      }
      if (!r) {
        nodes = Array.from(document.querySelectorAll("#express-composer,.global-header"));
        r = bounds(nodes);
      }
      if (!r) { dismiss(); return; }
      if (step === 2 && selector !== "#express-sample-bar" &&
          r.bottom - r.top + 2 * padding + content.scrollHeight + gap > height - safeTop - edge) {
        const alt = Array.from(document.querySelectorAll(plan.singleBulk ? "#btn-express-pick-mut" : "#btn-express-pick-wt,#btn-express-pick-mut"));
        r = bounds(alt) || r;
      }
      const available = height - safeTop - edge - gap;
      const desiredH = r.bottom - r.top + 2 * padding;
      const targetH = Math.min(desiredH, Math.max(48, available - Math.min(180, height * 0.42)));
      content.style.maxHeight = Math.min(height - 2 * edge, Math.max(210, available - targetH)) + "px";
      const cardW = card.offsetWidth, cardH = card.offsetHeight;
      let top = r.top - padding;
      const minBelow = safeTop, maxBelow = height - edge - gap - cardH - targetH;
      const minAbove = safeTop + cardH + gap, maxAbove = height - edge - targetH;
      const belowY = clamp(top, minBelow, maxBelow);
      const aboveY = clamp(top, minAbove, maxAbove);
      const below = pinned || step < 2 || top + window.scrollY < minAbove - 1 || Math.abs(belowY - top) <= Math.abs(aboveY - top);
      const reserve = step < 2 && maxBelow < (top + window.scrollY) + 45 ? Math.min(104, Math.max(0, height * 0.16 - edge)) : 0;
      const wanted = below ? Math.min(belowY, Math.max(safeTop, maxBelow - reserve)) : aboveY;
      if (!pinned && Math.abs(top - wanted) > 0.8) {
        window.scrollBy({top: Math.round(top - wanted), behavior: "instant"});
        r = bounds(nodes) || r;
        top = r.top - padding;
      }
      const left = Math.max(3, r.left - padding), right = Math.min(width - 3, r.right + padding);
      top = Math.max(pinned ? 3 : safeTop, Math.round(top));
      const bottom = Math.min(height - 3, top + targetH, Math.ceil(r.bottom + padding));
      const center = (left + right) / 2;
      const x = Math.max(edge, Math.min(Math.round(center - cardW / 2), Math.max(edge, width - edge - cardW)));
      const y = below ? bottom + gap : top - cardH - gap;
      Object.assign(ring.style, {left: left + "px", top: top + "px", width: (right - left) + "px", height: (bottom - top) + "px"});
      card.dataset.side = below ? "below" : "above";
      card.style.setProperty("--tip", clamp(center - x, 25, cardW - 25) + "px");
      Object.assign(card.style, {left: x + "px", top: Math.max(edge, Math.min(Math.round(y), Math.max(edge, height - edge - cardH))) + "px"});
    }
    function queuePlace() {
      if (dialog.open && !frame) frame = requestAnimationFrame(() => { frame = 0; place(); });
    }
    function onMode(ev) {
      if (!dialog.open || dialog.contains(ev.target)) return;
      const target = ev.target;
      const button = target.closest?.("button");
      const inside = activeNodes.some(el => el === target || el.contains(target));

      if (!inside) {
        dismiss("cancel");
        return;
      }

      if (canEdit() && step === 0 && button?.dataset.expressIntent) {
        const chosen = button.dataset.expressIntent;
        if (chosen === "two_genomes") {
          plan.intent = "compare";
          plan.genomeCompare = true;
          plan.isPlus = false;
          plan.singleBulk = false;
        } else {
          plan.intent = chosen;
          plan.isPlus = plan.singleBulk = plan.genomeCompare = false;
        }
        changed = true;
        preview(plan);
        render();
      } else if (canEdit() && step === 1 && button?.dataset.expressSubmode) {
        plan.genomeCompare = button.dataset.expressSubmode === "genomes" && plan.intent === "compare";
        plan.singleBulk = button.dataset.expressSubmode === "single";
        plan.isPlus = button.dataset.expressSubmode === "plus" && plan.intent === "mutmap";
        if (plan.genomeCompare) plan.guidedType = null;
        changed = true;
        preview(plan);
        queuePlace();
      }

      if ((step === 4 && button?.id === "btn-express-send") ||
          (step >= 6 && button?.closest(".nav-seg"))) {
        setTimeout(() => { if (dialog.open) dismiss("finish"); }, 0);
      }
    }
    function keydown(ev) {
      if (!dialog.open || ev.ctrlKey || ev.metaKey || ev.altKey || ev.isComposing) return;
      if (!["Escape", "ArrowLeft", "ArrowRight"].includes(ev.key)) return;
      const tgt = ev.target;
      if (ev.key !== "Escape" && tgt && (tgt.tagName === "INPUT" || tgt.tagName === "TEXTAREA" || tgt.tagName === "SELECT" || tgt.isContentEditable)) return;
      ev.preventDefault();
      ev.stopImmediatePropagation();
      if (ev.key === "Escape") return dismiss();
      const n = step + (ev.key === "ArrowLeft" ? -1 : 1);
      if (n >= 0 && n < count) { step = n; render(); }
    }
    function langChanged() { if (dialog.open) render("gd-lang"); }
    function currentPlan() {
      const e = state.express;
      const guidedType = e.guidedType || (e.analysis?.input_kind === "fastq" ? (e.skipFastp ? "clean" : "raw") :
        e.analysis?.input_kind === "vcf" ? "vcf" : null);
      return {intent: e.intent, isPlus: e.isPlus, singleBulk: e.singleBulk, genomeCompare: Boolean(e.genomeCompare), selectedGenomeId: e.selectedGenomeId, guidedType};
    }
    function open() {
      if (dialog.open || !$("view-home").classList.contains("active")) return;
      shown = true;
      startX = window.scrollX; startY = window.scrollY;
      focusBefore = document.activeElement;
      step = 0; plan = currentPlan(); editable = canEdit(); changed = false;
      dialog.innerHTML = '<div aria-hidden="true" id="gd-spot"></div><div id="gd-card"><div id="gd-content"></div></div>';
      doc.classList.add("gd-active");
      dialog.show();
      document.addEventListener("click", onMode, true);
      document.addEventListener("keydown", keydown, true);
      window.addEventListener("resize", queuePlace);
      window.addEventListener("scroll", queuePlace, {passive: true});
      window.addEventListener("phenobsa:langchange", langChanged);
      if (window.ResizeObserver) {
        observer = new ResizeObserver(queuePlace);
        document.querySelectorAll([
          ...targets, "#gd-card", ".global-header", ".express-hero-head", "#express-sample-bar",
          "#express-composer", "#express-dropzone", "#step-card-params", "#express-genome-pair-box",
          "#express-genome-params-bar", "#express-edit-preview-box", ".express-checklist-card",
        ].join(",")).forEach(el => observer.observe(el));
      }
      render();
    }
    function dismiss(action = "cancel") {
      if (!dialog.open) return;
      const commit = editable && canEdit();
      observer?.disconnect();
      cancelAnimationFrame(frame); frame = 0;
      document.removeEventListener("click", onMode, true);
      document.removeEventListener("keydown", keydown, true);
      window.removeEventListener("resize", queuePlace);
      window.removeEventListener("scroll", queuePlace);
      window.removeEventListener("phenobsa:langchange", langChanged);
      unblock();
      dialog.close();
      dialog.replaceChildren();
      doc.classList.remove("gd-active");
      if (editable) preview();
      window.scrollTo({left: startX, top: startY, behavior: "instant"});
      (focusBefore && focusBefore !== document.body ? focusBefore : trigger).focus({preventScroll: true});
      try { if (savedKey) localStorage.setItem(savedKey, "1"); } catch {}
      markSeen().catch(() => {});
      if (!commit) return;
      if (action === "demo") {
        const dKind = plan.intent === "transgene" ? "transgene" : plan.intent === "compare" ? "rice_cloned_pheno" : plan.isPlus ? "mutmap_plus" : "mutmap";
        demo(dKind);
      }
      if (action === "setup" || (action === "finish" && changed)) apply(plan, action);
    }

    dialog.addEventListener("click", ev => {
      const b = ev.target.closest("button");
      if (!b || b.disabled) return;
      if (b.dataset.jumpStep !== undefined) {
        const j = Number(b.dataset.jumpStep);
        if (Number.isInteger(j) && j >= 0 && j < count) { step = j; render(); }
      } else if (b.dataset.choice && editable) {
        plan.guidedType = plan.guidedType === b.dataset.choice ? null : b.dataset.choice;
        changed = true;
        render(b.dataset.choice);
      } else if (b.id === "gd-skip" || b.id === "gd-close") dismiss();
      else if (b.id === "gd-lang") window.PhenoI18n?.toggleLang?.();
      else if (b.id === "gd-demo") dismiss("demo");
      else if (b.id === "gd-setup") dismiss("setup");
      else if (b.id === "gd-back" && step > 0) { step--; render(); }
      else if (b.id === "gd-next" && step < count - 1) { step++; render(); }
      else if (b.id === "gd-next") dismiss("finish");
    });
    trigger.addEventListener("click", open);
    return {
      start(health) {
        savedKey = "seqfree_guide_v2:" + health.project_root;
        if (shown || !health.guide_pending) return;
        try { if (localStorage.getItem(savedKey) === "1") return; } catch {}
        open();
      },
      wasShown: () => shown,
      refresh() { if (dialog.open) { readiness(); queuePlace(); } },
    };
  };
})();
