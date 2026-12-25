/* SeqFree 常用作物参考基因组库（Genome Hub）弹窗与本地配对模块（ES Module） */
import { $, escapeHtml, formatBytes } from "./dom.js";

export function createGenomeHubUiModule({
  state,
  i18n,
  t,
  apiFetch,
  toast,
  analyzeExpressAttachmentsUI,
  autoMountGenomeAAnnotation,
  autoMountSiblingAnnotation,
  clearAutoMatchedAnnotation,
  hasAnyExpressFiles,
  openExplorer,
  pickNativeFile,
  renderExpressAnalysisUI,
  renderExpressChecklist,
  renderExpressGenomePairUI,
  renderExpressRefAsWtPills,
  renderExpressStaticGenomePills,
  renderTgRefHubPills,
  setExpressHubGenome,
  syncAnnotationHint,
  syncExpressSendButton,
  syncExpressSingleBulkSlotUI,
  syncTransgeneGffAuto,
  updateCompareReadiness,
  updateReadinessChecklist,
  updateUpstreamReadiness,
}) {
  /* ==================== 常用作物参考基因组库（Genome Hub）模块 ==================== */
  function bindGenomeHubEvents() {
    $("btn-toggle-genomes").addEventListener("click", () => openGenomeModal("auto"));
    $("btn-home-open-genomes").addEventListener("click", () => openGenomeModal("auto"));
    $("btn-close-genomes").addEventListener("click", closeGenomeModal);
    $("genome-backdrop").addEventListener("click", closeGenomeModal);

    $("btn-genome-refresh").addEventListener("click", () => refreshGenomeHub(true));
    $("btn-genome-open-dir").addEventListener("click", () => {
      if (state.genomeHub?.storage_dir) {
        openExplorer(state.genomeHub.storage_dir);
      }
    });
    if ($("btn-genome-bind-custom")) {
      $("btn-genome-bind-custom").addEventListener("click", async () => {
        const fastaPath = await pickNativeFile("fasta", state.genomeHub?.storage_dir || "");
        if (!fastaPath) return;
        try {
          const res = await apiFetch("/api/genomes/custom/bind-local", {
            method: "POST",
            body: JSON.stringify({ fasta_path: fastaPath }),
          });
          if (res?.hub) state.genomeHub = res.hub;
          renderGenomeHubUI();
          if (res?.entry) {
            applyGenomeToTarget(res.entry);
          } else {
            toast("已关联本机参考基因组！", "ok");
          }
        } catch (err) {
          toast(err.message, "error");
        }
      });
    }
    $("btn-genome-change-dir").addEventListener("click", async () => {
      const picked = await pickNativeFile("folder", state.genomeHub?.storage_dir || "");
      if (!picked) return;
      try {
        const res = await apiFetch("/api/genomes/storage", {
          method: "POST",
          body: JSON.stringify({ storage_dir: picked }),
        });
        state.genomeHub = res;
        renderGenomeHubUI();
        toast(`已切换参考基因组保存目录至：${res.storage_dir}`, "ok");
      } catch (err) {
        toast(err.message, "error");
      }
    });

    const searchInput = $("genome-search-input");
    if (searchInput) {
      searchInput.addEventListener("input", (e) => {
        state.genomeSearch = (e.target.value || "").trim().toLowerCase();
        renderGenomeModalCards();
      });
    }
  }

  function resolveActiveGenomeTarget() {
    if (state.genomeTargetContext && state.genomeTargetContext !== "auto") {
      return state.genomeTargetContext;
    }
    if ($("view-home")?.classList.contains("active")) {
      if (state.express.intent === "transgene") {
        return "express_transgene";
      }
      if (state.express.intent === "compare" && state.express.genomeCompare) {
        return !state.express.genomeA ? "express_genome_a" : (!state.express.genomeB ? "express_genome_b" : "express_genome_a");
      }
      return "express";
    }
    if ($("view-results").classList.contains("active") && $("subtab-primers").classList.contains("active")) {
      return "primer";
    }
    if ($("view-setup").classList.contains("active")) {
      if (state.setupMode === "compare") return "compare";
      if (state.setupMode === "transgene") return "setup_transgene";
      return state.setupMode === "vcf" ? "vcf" : "upstream";
    }
    return "both";
  }

  function openGenomeModal(targetCtx = "auto") {
    state.genomeTargetContext = targetCtx || "auto";
    state.genomeSearch = "";
    if ($("genome-search-input")) $("genome-search-input").value = "";
    const resolved = resolveActiveGenomeTarget();
    const targetNames = {
      express: "首页极速分析页（参考基因组 FASTA + GFF3）",
      express_wt: "首页参考基因组对照（无亲本单混池 / 直比参考基因组）",
      express_transgene: "转基因与 T-DNA 检测（宿主参考基因组 FASTA + GFF3）",
      express_genome_a: "双基因组对比 · 基准品种基因组 A",
      express_genome_b: "双基因组对比 · 对比品种基因组 B",
      vcf: "MutMap VCF 分析页（基因注释 FASTA + GFF3）",
      compare: "材料对比突变分析页（参考基因组 FASTA + GFF3）",
      setup_transgene: "转基因残留检测专业调参页（宿主参考基因组 FASTA + GFF3）",
      upstream: "Raw / Clean Data 上游页（FASTA + GFF3）",
      primer: "引物与标记设计页（参考基因组 FASTA）",
      both: "工作台全部页面（同步填入 MutMap、材料对比与上游页）",
    };
    $("genome-target-hint").textContent = `点击「一键选用」将填入：${targetNames[resolved] || targetNames.both}`;
    $("genome-backdrop").classList.remove("hidden");
    $("genome-modal").classList.remove("hidden");
    const hasFreshHub = state.genomeHub && state._lastGenomeHubAt && (Date.now() - state._lastGenomeHubAt < 15000);
    const hasBusyDl = (state.genomeHub?.genomes || []).some((g) => g.status === "downloading" || g.status === "extracting");
    if (!state.genomeHub) {
      const grid = $("genome-cards-grid");
      if (grid) {
        grid.innerHTML = `<div class="empty-hint" style="grid-column:1/-1;padding:28px 16px;">${escapeHtml(
          t("⏳ 正在加载 23 套常用作物参考基因组与注释库…", "⏳ Loading 23 reference genome & annotation bundles…")
        )}</div>`;
      }
    }
    if (!hasFreshHub || hasBusyDl) {
      void refreshGenomeHub(false);
    } else {
      renderGenomeHubUI();
    }
  }

  function closeGenomeModal() {
    $("genome-backdrop").classList.add("hidden");
    $("genome-modal").classList.add("hidden");
  }

  function renderGenomeHubError(errMsg) {
    const grid = $("genome-cards-grid");
    if (!grid) return;
    grid.innerHTML = `<div class="empty-hint" style="grid-column:1/-1;padding:24px 16px;display:flex;flex-direction:column;align-items:center;gap:10px;">
      <span>⚠️ ${escapeHtml(t(`加载参考基因组库失败：${errMsg || "服务暂未响应"}`, `Failed to load Genome Hub: ${errMsg || "server did not respond"}`))}</span>
      <button type="button" id="btn-genome-retry-inline" class="btn btn-primary btn-sm">${escapeHtml(t("🔄 重新加载基因组库", "🔄 Retry Loading Genomes"))}</button>
    </div>`;
    $("btn-genome-retry-inline")?.addEventListener("click", () => {
      void refreshGenomeHub(true);
    });
  }

  async function refreshGenomeHub(showToast = false) {
    // 复用飞行中的请求，避免首页初始化与弹窗打开重复并发占满连接池
    if (state._genomeHubPromise && !showToast) {
      return state._genomeHubPromise;
    }
    const task = (async () => {
      try {
        const data = await apiFetch("/api/genomes", { timeoutMs: 25000 });
        state.genomeHub = data;
        state._lastGenomeHubAt = Date.now();
        renderGenomeHubUI();

        // 若有正在后台下载或解压的任务，弹窗/基因组页可见时 1.2 秒刷新，隐藏时降频至 6 秒
        const hasActive = (data.genomes || []).some((g) => g.status === "downloading" || g.status === "extracting");
        clearTimeout(state.genomePollTimer);
        if (hasActive) {
          const hubVisible = Boolean($("genome-modal") && !$("genome-modal").classList.contains("hidden"));
          state.genomePollTimer = setTimeout(() => refreshGenomeHub(false), hubVisible ? 1200 : 6000);
        }
        if (showToast) {
          toast(
            t(
              `扫描完成：本机已就绪 ${data.ready_count} / ${data.total_count} 套常用作物参考基因组`,
              `Scan complete: ${data.ready_count} / ${data.total_count} reference genomes ready locally`
            ),
            "ok"
          );
        }
      } catch (err) {
        const msg = err?.message || String(err || "unknown error");
        if (!state.genomeHub) {
          renderGenomeHubError(msg);
        }
        if (showToast) {
          toast(t(`刷新参考基因组库失败：${msg}`, `Failed to refresh Genome Hub: ${msg}`), "error");
        }
      } finally {
        if (state._genomeHubPromise === task) state._genomeHubPromise = null;
      }
    })();
    state._genomeHubPromise = task;
    return task;
  }

  function renderGenomeHubUI() {
    const hub = state.genomeHub;
    if (!hub) return;

    if ($("genome-ready-pill")) $("genome-ready-pill").textContent = String(hub.ready_count ?? 0);
    if ($("home-stat-genomes")) {
      $("home-stat-genomes").textContent = `${hub.ready_count ?? 0} / ${hub.total_count ?? 0}`;
    }
    if ($("genome-storage-path")) $("genome-storage-path").textContent = hub.storage_dir || "—";

    renderGenomeCategoryPills();
    renderGenomeQuickStrips();
    renderGenomeModalCards();
    renderGenomePortals();
    // 外围首页辅助联动用独立容错包裹，确保永不阻断弹窗主体渲染
    try {
      if (typeof renderExpressRefAsWtPills === "function") renderExpressRefAsWtPills();
      if (typeof renderExpressGenomePairUI === "function") renderExpressGenomePairUI();
      if (typeof renderTgRefHubPills === "function") renderTgRefHubPills();
      if (typeof hasAnyExpressFiles === "function") {
        if (hasAnyExpressFiles()) {
          if (typeof renderExpressAnalysisUI === "function") renderExpressAnalysisUI();
        } else if (typeof renderExpressStaticGenomePills === "function") {
          renderExpressStaticGenomePills();
        }
        if (typeof renderExpressChecklist === "function") renderExpressChecklist();
      }
    } catch {
      // 忽略首页外围非核心刷新异常
    }
  }

  function renderGenomeCategoryPills() {
    const container = $("genome-filter-pills");
    if (!container) return;
    const hub = state.genomeHub || {};
    const genomes = hub.genomes || [];
    const categories = hub.categories && hub.categories.length
      ? hub.categories
      : [
          { id: "ALL", label: "全部作物" },
          { id: "ready", label: "本机已就绪" },
        ];

    const countFor = (cid) => {
      if (cid === "ALL") return genomes.length;
      if (cid === "ready") return genomes.filter((g) => g.is_ready).length;
      return genomes.filter((g) => g.crop === cid || g.subspecies === cid).length;
    };

    const validIds = new Set(categories.map((c) => c.id));
    if (!validIds.has(state.genomeFilter)) {
      state.genomeFilter = "ALL";
    }

    container.innerHTML = categories
      .map((cat) => {
        const cnt = countFor(cat.id);
        const active = state.genomeFilter === cat.id ? " active" : "";
        return `<button type="button" class="filter-pill${active}" data-gfilter="${escapeHtml(cat.id)}">${escapeHtml(cat.label)} (${cnt})</button>`;
      })
      .join("");

    container.querySelectorAll(".filter-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.genomeFilter = btn.dataset.gfilter || "ALL";
        container.querySelectorAll(".filter-pill").forEach((b) => {
          b.classList.toggle("active", b === btn);
        });
        renderGenomeModalCards();
      });
    });
  }

  function renderGenomeQuickStrips() {
    const genomes = state.genomeHub?.genomes || [];
    // 优先展示全部已就绪作物参考库（覆盖水稻/玉米/小麦/拟南芥等）；若尚未下载，展示跨物种代表基因组
    const readyList = genomes.filter((g) => g.is_ready);
    let featured = readyList;
    if (!featured.length) {
      const repIds = ["nip_msu7", "maize_b73", "wheat_iwgsc", "arabidopsis_tair10", "soybean_w82", "tomato_sl3"];
      const byId = new Map(genomes.map((g) => [g.id, g]));
      const picked = repIds.map((id) => byId.get(id)).filter(Boolean);
      featured = picked.length ? picked : genomes.slice(0, 6);
    }

    document.querySelectorAll(".genome-quick-strip").forEach((strip) => {
      const target = strip.dataset.genomeTarget || "vcf";
      const chips = featured
        .map((g) => {
          const icon = g.is_ready ? "✓" : "↓";
          const cls = g.is_ready ? "ready" : "";
          const tip = g.is_ready
            ? `本机已就绪 (${g.chrom_style})，点击一键填入`
            : `尚未下载 (${g.size_hint})，点击前往下载`;
          return `<button type="button" class="genome-quick-chip ${cls}" data-gid="${escapeHtml(g.id)}" title="${escapeHtml(tip)}">${icon} ${escapeHtml(g.short_name)}</button>`;
        })
        .join("");
      strip.innerHTML = `
        <span class="genome-quick-label">参考基因组快选：</span>
        ${chips}
        <button type="button" class="genome-quick-chip more" data-open-hub="1">+ 全部 ${genomes.length} 套常用作物 / 下载管理</button>
      `;

      strip.querySelectorAll("[data-gid]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const g = genomes.find((x) => x.id === btn.dataset.gid);
          if (!g) return;
          if (g.is_ready) {
            applyGenomeToTarget(g, target);
          } else {
            openGenomeModal(target);
          }
        });
      });
      const moreBtn = strip.querySelector("[data-open-hub]");
      if (moreBtn) {
        moreBtn.addEventListener("click", () => openGenomeModal(target));
      }
    });
  }

  function applyGenomeToTarget(g, targetOverride = null) {
    if (!g || !g.is_ready || !g.fasta_path) {
      toast(g?.local_missing_path ? (g.message || "原关联参考基因组不可访问，请检查硬盘") : "该参考基因组尚未下载，请先点击「一键下载并解压」", "info");
      return;
    }
    const target = targetOverride || resolveActiveGenomeTarget();
    const syncVcf = target === "vcf" || target === "both" || target === "express" || target === "express_wt";
    const syncCompare = target === "compare" || target === "both" || target === "express" || target === "express_wt";
    const syncUpstream = target === "upstream" || target === "both" || target === "express" || target === "express_wt";

    if (syncVcf && $("input-ref")) {
      const prevRef = ($("input-ref").value || "").trim();
      $("input-ref").value = g.fasta_path;
      if ($("input-gff")) {
        if (g.gff_path) {
          $("input-gff").value = g.gff_path;
          $("input-gff").dataset.autoMatched = "true";
        } else if (prevRef !== g.fasta_path) {
          $("input-gff").value = "";
          $("input-gff").dataset.autoMatched = "false";
        } else {
          clearAutoMatchedAnnotation("input-gff");
        }
        if (!g.gff_path) autoMountSiblingAnnotation(g.fasta_path, "input-gff", syncAnnotationHint);
      }
      if (target === "vcf" && $("annotation-details")) $("annotation-details").open = true;
      if (typeof syncAnnotationHint === "function") syncAnnotationHint();
      if (typeof updateReadinessChecklist === "function") updateReadinessChecklist();
    }
    if (syncCompare && $("cmp-input-ref")) {
      const prevCmpRef = ($("cmp-input-ref").value || "").trim();
      $("cmp-input-ref").value = g.fasta_path;
      if ($("cmp-input-gff")) {
        if (g.gff_path) {
          $("cmp-input-gff").value = g.gff_path;
          $("cmp-input-gff").dataset.autoMatched = "true";
        } else if (prevCmpRef !== g.fasta_path) {
          $("cmp-input-gff").value = "";
          $("cmp-input-gff").dataset.autoMatched = "false";
        } else {
          clearAutoMatchedAnnotation("cmp-input-gff");
        }
        if (!g.gff_path) autoMountSiblingAnnotation(g.fasta_path, "cmp-input-gff", updateCompareReadiness);
      }
      if (typeof updateCompareReadiness === "function") updateCompareReadiness();
    }
    if (syncUpstream && $("up-ref-path")) {
      const prevUpRef = ($("up-ref-path").value || "").trim();
      $("up-ref-path").value = g.fasta_path;
      if ($("up-gff-path")) {
        if (g.gff_path) {
          $("up-gff-path").value = g.gff_path;
          $("up-gff-path").dataset.autoMatched = "true";
        } else if (prevUpRef !== g.fasta_path) {
          $("up-gff-path").value = "";
          $("up-gff-path").dataset.autoMatched = "false";
        } else {
          clearAutoMatchedAnnotation("up-gff-path");
        }
        if (!g.gff_path) autoMountSiblingAnnotation(g.fasta_path, "up-gff-path", updateUpstreamReadiness);
      }
      if (typeof updateUpstreamReadiness === "function") updateUpstreamReadiness();
    }
    if (target === "primer" && $("primer-fasta-input")) {
      $("primer-fasta-input").value = g.fasta_path;
    }
    if (target === "setup_transgene" && $("stg-ref-path")) {
      const prevStgRef = ($("stg-ref-path").value || "").trim();
      $("stg-ref-path").value = g.fasta_path;
      if ($("stg-gff-path")) {
        if (g.gff_path) {
          $("stg-gff-path").value = g.gff_path;
          $("stg-gff-path").dataset.autoMatched = "true";
        } else if (prevStgRef !== g.fasta_path) {
          $("stg-gff-path").value = "";
          $("stg-gff-path").dataset.autoMatched = "false";
        } else {
          clearAutoMatchedAnnotation("stg-gff-path");
        }
        if (!g.gff_path) autoMountSiblingAnnotation(g.fasta_path, "stg-gff-path", () => {});
      }
      closeGenomeModal();
      toast(`已为转基因专业调参填入参考基因组：${g.short_name || g.name}${g.gff_path ? "（已自动导入 GFF3）" : ""}`, "ok");
      return;
    }
    if (target === "express_genome_a" || target === "express_genome_b") {
      const slotKey = target === "express_genome_a" ? "genomeA" : "genomeB";
      state.express.intent = "compare";
      state.express.genomeCompare = true;
      state.express.singleBulk = false;
      state.express.isPlus = false;
      state.express[slotKey] = {
        source: "hub",
        id: g.id,
        name: g.short_name || g.name,
        fasta_path: g.fasta_path,
        gff_path: g.gff_path || null,
        size_bytes: g.fasta_size_bytes || 0,
      };
      if (target === "express_genome_a") {
        state.express.genomeAGff = g.gff_path || null;
        state.express.genomeAGffAuto = Boolean(g.gff_path);
        if (!g.gff_path) autoMountGenomeAAnnotation(g.fasta_path);
      }
      syncExpressSingleBulkSlotUI();
      renderExpressGenomePairUI();
      renderExpressChecklist();
    }
    if (target === "express_transgene") {
      state.express.intent = "transgene";
      state.express.genomeCompare = false;
      state.express.singleBulk = false;
      state.express.isPlus = false;
      const prevTgRef = String(state.transgene.refPath || "").trim();
      state.transgene.refPath = g.fasta_path || "";
      if ($("tg-ref-path")) $("tg-ref-path").value = state.transgene.refPath;
      if (g.gff_path) {
        state.transgene.gffPath = g.gff_path;
        if ($("tg-gff-path")) {
          $("tg-gff-path").value = g.gff_path;
          $("tg-gff-path").dataset.autoMatched = "true";
        }
      } else if (prevTgRef !== state.transgene.refPath) {
        state.transgene.gffPath = "";
        if ($("tg-gff-path")) {
          $("tg-gff-path").value = "";
          $("tg-gff-path").dataset.autoMatched = "false";
        }
        syncTransgeneGffAuto(state.transgene.refPath);
      } else {
        syncTransgeneGffAuto(state.transgene.refPath);
      }
      syncExpressSingleBulkSlotUI();
      renderTgRefHubPills();
      syncExpressSendButton();
    }
    if (target !== "primer" && target !== "express_genome_a" && target !== "express_genome_b" && target !== "express_transgene") {
      setExpressHubGenome(g.id);
      if (target === "express_wt") {
        state.express.isPlus = false;
        state.express.singleBulk = true;
        state.express.wtPaths = [];
      }
      syncExpressSingleBulkSlotUI();
      renderExpressRefAsWtPills();
      renderExpressAnalysisUI();
      renderExpressChecklist();
      if (hasAnyExpressFiles() && (target === "express" || target === "express_wt" || target === "auto")) {
        analyzeExpressAttachmentsUI();
      }
    }

    closeGenomeModal();
    const isLargeRef = (g.fasta_size_bytes || 0) >= 1000 * 1024 * 1024 || ["maize_b73", "wheat_iwgsc", "barley_morex3", "cotton_tm1", "peanut_tifrunner", "soybean_w82", "rapeseed_bnapus", "pepper_v2"].includes(g.id);
    if (isLargeRef && $("up-aligner") && $("up-aligner").value === "minibwa") {
      $("up-aligner").value = "bwa";
      toast(`已一键填入大型参考基因组 ${g.short_name}，并自动将上游比对器切换为内存恒定的 bwa mem 防 OOM。`, "info");
      return;
    }
    toast(`已一键填入 ${g.short_name}（染色体命名：${g.chrom_style}）`, "ok");
  }

  function renderGenomeModalCards() {
    const grid = $("genome-cards-grid");
    const genomes = state.genomeHub?.genomes || [];
    const f = state.genomeFilter || "ALL";
    const kw = (state.genomeSearch || "").trim().toLowerCase();
    const list = genomes.filter((g) => {
      if (f === "ready" && !g.is_ready) return false;
      if (f !== "ALL" && f !== "ready" && g.crop !== f && g.subspecies !== f) return false;
      if (kw) {
        const hay = [
          g.name,
          g.short_name,
          g.crop_label,
          g.species,
          g.subspecies_label,
          g.recommended_tag,
          g.chrom_style,
          g.gene_id_style,
          g.source,
          g.summary,
        ]
          .filter(Boolean)
          .flatMap(s=>[s, i18n.translateStringToEn(s)])
          .join(" ")
          .toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });

    if (!list.length) {
      const emptyMsg = kw
        ? `未找到匹配「${escapeHtml(kw)}」的参考基因组，可清空搜索词或前往底部官方数据库门户。`
        : "当前分类下暂无已就绪参考基因组，可切换至「全部作物」一键下载。";
      grid.innerHTML = `<div class="empty-hint" style="grid-column:1/-1;">${emptyMsg}</div>`;
      return;
    }

    grid.innerHTML = list
      .map((g) => {
        const isBusy = g.status === "downloading" || g.status === "extracting";
        const isErr = g.status === "error";
        const statusBadge = g.is_ready
          ? `<span class="badge ok">✓ 本机已就绪</span>`
          : isBusy
            ? `<span class="badge teal">${g.status === "extracting" ? "解压中" : "下载中"} ${g.progress}%</span>`
            : isErr
              ? `<span class="badge high">下载中断</span>`
              : `<span class="badge modifier">未下载</span>`;

        const progressHtml = isBusy
          ? `
            <div class="genome-dl-progress">
              <div class="genome-dl-bar"><div class="genome-dl-fill" style="width:${Math.max(4, g.progress)}%"></div></div>
              <span class="muted" style="font-size:11.5px;">${escapeHtml(g.message || "正在处理…")}</span>
            </div>`
          : isErr
            ? `<div style="font-size:11.5px;color:var(--red-text);">${escapeHtml(g.error || g.message || (g.local_missing_path ? "原关联硬盘已断开" : "下载失败"))}</div>`
            : g.is_ready
              ? `<div class="muted" style="font-size:11.5px;font-family:var(--mono);word-break:break-all;">FASTA ${formatBytes(g.fasta_size_bytes)} · ${g.gff_path ? `GFF3 ${formatBytes(g.gff_size_bytes)}` : "未关联 GFF3（可仅做比对或点击补选）"}</div>`
              : "";

        const isLocalBound = g.source_type === "local_link" || g.source_type === "custom_local" || Boolean(g.local_missing_path);
        const isTwoGenomeMode = state.express.intent === "compare" && state.express.genomeCompare;
        const actionLeft = g.is_ready
          ? `<div style="display:flex;gap:6px;flex-wrap:wrap;">
               ${isTwoGenomeMode
                 ? `<button type="button" class="btn btn-primary btn-pill btn-sm g-use-slot-btn" data-gid="${escapeHtml(g.id)}" data-slot-target="express_genome_a">设为基准 A</button>
                    <button type="button" class="btn btn-tinted btn-pill btn-sm g-use-slot-btn" data-gid="${escapeHtml(g.id)}" data-slot-target="express_genome_b">设为对比 B</button>`
                 : `<button type="button" class="btn btn-primary btn-pill btn-sm g-use-btn" data-gid="${escapeHtml(g.id)}">一键选用填入</button>`}
               <button type="button" class="btn btn-secondary btn-sm g-bind-local-btn" data-gid="${escapeHtml(g.id)}">📂 更换本机文件</button>
               ${!g.gff_path ? `<button type="button" class="btn btn-tinted btn-sm g-add-gff-btn" data-gid="${escapeHtml(g.id)}">📂 补选 GFF3</button>` : ""}
               <button type="button" class="btn btn-secondary btn-sm g-open-btn" data-gid="${escapeHtml(g.id)}">打开位置</button>
               ${isLocalBound ? `<button type="button" class="btn btn-ghost btn-sm g-unbind-local-btn" data-gid="${escapeHtml(g.id)}">取消关联</button>` : ""}
             </div>`
          : `<div style="display:flex;gap:6px;flex-wrap:wrap;">
               <button type="button" class="btn btn-tinted btn-sm g-dl-btn" data-gid="${escapeHtml(g.id)}" ${isBusy ? "disabled" : ""}>${isBusy ? "后台下载中…" : isErr ? "断点续传重试" : "一键下载并解压"}</button>
               <button type="button" class="btn btn-secondary btn-sm g-bind-local-btn" data-gid="${escapeHtml(g.id)}">${isLocalBound ? "📂 更换本机文件" : "📂 选本机文件"}</button>
               ${isLocalBound ? `<button type="button" class="btn btn-ghost btn-sm g-unbind-local-btn" data-gid="${escapeHtml(g.id)}">取消关联</button>` : ""}
             </div>`;

        const speciesLine = g.species
          ? `<div class="genome-card-species"><em>${escapeHtml(g.species)}</em> · ${escapeHtml(g.source || "")}</div>`
          : "";

        const directLinksHtml = g.fasta_url
          ? `<div class="genome-direct-links">
                <a href="${escapeHtml(g.fasta_url)}" target="_blank" rel="noopener">FASTA直链↗</a>
                ${g.gff_url ? `<a href="${escapeHtml(g.gff_url)}" target="_blank" rel="noopener">GFF3直链↗</a>` : ""}
              </div>`
          : "";

        return `
          <div class="genome-card ${g.is_ready ? "ready" : ""}">
            <div class="genome-card-top">
              <div>
                <div class="genome-card-title">${escapeHtml(g.name)}</div>
                ${speciesLine}
                <div class="genome-meta-row" style="margin-top:6px;">
                  <span class="mini-tag crop-tag">${escapeHtml(g.crop_label || g.subspecies_label)}</span>
                  <span class="mini-tag">${escapeHtml(g.recommended_tag)}</span>
                  <span class="mini-tag">染色体 ${escapeHtml(g.chrom_style)}</span>
                  <span class="mini-tag">${escapeHtml(g.gene_id_style)}</span>
                  <span class="mini-tag">${escapeHtml(g.size_hint)}</span>
                </div>
              </div>
              ${statusBadge}
            </div>
            <p class="genome-card-desc">${escapeHtml(g.summary)}</p>
            ${progressHtml}
            <div class="genome-card-actions">
              ${actionLeft}
              ${directLinksHtml}
            </div>
          </div>`;
      })
      .join("");

    grid.querySelectorAll(".g-use-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const g = genomes.find((x) => x.id === btn.dataset.gid);
        if (g) applyGenomeToTarget(g);
      });
    });
    grid.querySelectorAll(".g-use-slot-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const g = genomes.find((x) => x.id === btn.dataset.gid);
        if (g) applyGenomeToTarget(g, btn.dataset.slotTarget);
      });
    });
    grid.querySelectorAll(".g-open-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const g = genomes.find((x) => x.id === btn.dataset.gid);
        if (g && g.fasta_path) {
          const dir = g.fasta_path.substring(0, Math.max(g.fasta_path.lastIndexOf("\\"), g.fasta_path.lastIndexOf("/")));
          openExplorer(dir);
        }
      });
    });
    grid.querySelectorAll(".g-dl-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const gid = btn.dataset.gid;
        try {
          await apiFetch(`/api/genomes/${encodeURIComponent(gid)}/download`, { method: "POST" });
          toast("已启动后台断点续传下载，完成后自动解压并可直接选用！", "ok");
          refreshGenomeHub(false);
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
    grid.querySelectorAll(".g-bind-local-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const gid = btn.dataset.gid;
        const g = genomes.find((x) => x.id === gid);
        const fastaPath = await pickNativeFile("fasta", g?.fasta_path || state.genomeHub?.storage_dir || "");
        if (!fastaPath) return;
        try {
          const res = await apiFetch(`/api/genomes/${encodeURIComponent(gid)}/bind-local`, {
            method: "POST",
            body: JSON.stringify({ fasta_path: fastaPath, gff_path: g?.gff_path || null }),
          });
          if (res?.hub) state.genomeHub = res.hub;
          renderGenomeHubUI();
          toast(`已将本机文件关联至 ${g?.short_name || gid}（零复制）`, "ok");
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
    grid.querySelectorAll(".g-add-gff-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const gid = btn.dataset.gid;
        const g = genomes.find((x) => x.id === gid);
        if (!g?.fasta_path) return;
        const gffPath = await pickNativeFile("gff", g.fasta_path);
        if (!gffPath) return;
        try {
          const res = await apiFetch(`/api/genomes/${encodeURIComponent(gid)}/bind-local`, {
            method: "POST",
            body: JSON.stringify({ fasta_path: g.fasta_path, gff_path: gffPath }),
          });
          if (res?.hub) state.genomeHub = res.hub;
          renderGenomeHubUI();
          toast("已成功补选本地 GFF3 注释文件！", "ok");
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
    grid.querySelectorAll(".g-unbind-local-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const gid = btn.dataset.gid;
        try {
          const hub = await apiFetch(`/api/genomes/${encodeURIComponent(gid)}/bind-local`, { method: "DELETE" });
          state.genomeHub = hub;
          renderGenomeHubUI();
          toast("已取消本地关联（原磁盘文件未被删除）", "info");
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  function renderGenomePortals() {
    const portals = state.genomeHub?.portals || [];
    $("genome-portals-list").innerHTML = portals
      .map(
        (p) => `
        <a class="genome-portal-link" href="${escapeHtml(p.url)}" target="_blank" rel="noopener">
          <strong>${escapeHtml(p.name)} ↗</strong>
          <span>${escapeHtml(p.desc)}</span>
        </a>`
      )
      .join("");
  }


  return {
    bindGenomeHubEvents,
    openGenomeModal,
    closeGenomeModal,
    refreshGenomeHub,
  };
}
