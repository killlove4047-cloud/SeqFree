/* SeqFree 前端交互主编排入口（原生 ES Module · 零构建依赖 · 中英双语版） */

import {
  $,
  bindDownloadAnchor,
  escapeHtml,
  formatBytes,
  formatLogLines,
  renderColoredBases,
} from "./modules/dom.js";
import { getModeBadgeText, validateCustomDnaSequence } from "./modules/modes.js";
import { createApiClient } from "./modules/api.js";
import { createInitialState } from "./modules/state.js";
import { createPrimerUiModule } from "./modules/primer_ui.js";
import { createChromWindowTablesModule } from "./modules/chrom_window_tables.js";
import { createGenomeHubUiModule } from "./modules/genome_hub_ui.js";
import { createHardwareEnvModule } from "./modules/hardware_env.js";

  const i18n = window.PhenoI18n || {
    getLang: () => "zh",
    isEn: () => false,
    setLang: () => {},
    toggleLang: () => {},
    t: (zh, _en) => zh,
    speciesLabel: (sp, zh) => zh || sp || "通用作物",
    traitLabel: (id, zh) => zh || id || "",
    translateStringToEn: (s) => s,
    message: (s) => s,
    applyDom: () => {},
  };
  const t = (zh, en) => i18n.t(zh, en);
  const isEn = () => i18n.isEn();
  const localizedConfirm = message => window.confirm(i18n.message(message));
  // Translate only preset names, never a name typed into a field.
  function presetName(id, name) {
    const input=$(id);
    input.value=i18n.message(name);
    input.dataset.presetName=name;
    input.oninput=()=>{ delete input.dataset.presetName; };
  }
  const spLabel = (sp, zh) => i18n.speciesLabel(sp, zh);
  const trLabel = (id, zh) => i18n.traitLabel(id, zh);

  // 安全数值解析（显式保留合法 0 值，杜绝 val || default 吞掉 0）
  function parseIntSafe(raw, fallback) {
    if (raw === null || raw === undefined) return fallback;
    const s = String(raw).trim();
    if (!s) return fallback;
    const n = parseInt(s, 10);
    return Number.isFinite(n) ? n : fallback;
  }
  function parseFloatSafe(raw, fallback) {
    if (raw === null || raw === undefined) return fallback;
    const s = String(raw).trim();
    if (!s) return fallback;
    const n = parseFloat(s);
    return Number.isFinite(n) ? n : fallback;
  }

  const state = createInitialState();
  const { apiFetch, apiFetchRaw } = createApiClient({ t, isEn });

  function copyValueButton(value) {
    if (value == null || value === "" || value === "—") return "";
    return `<button type="button" class="copy-value-btn" data-copy-value="${escapeHtml(value)}" title="${escapeHtml(t("复制", "Copy"))}" aria-label="${escapeHtml(t("复制", "Copy"))}">⧉</button>`;
  }

  function toast(msg, kind = "info", opts = null) {
    const container = $("toast-container");
    while (container.children.length >= 4) {
      container.firstElementChild?.remove();
    }
    const el = document.createElement("div");
    const hasAction = Boolean(opts && opts.actionText && typeof opts.onAction === "function");
    el.className = `toast ${kind}${hasAction ? " has-action" : ""}`;
    const span = document.createElement("span");
    span.textContent = msg;
    el.appendChild(span);
    if (hasAction) {
      const actionBtn = document.createElement("button");
      actionBtn.type = "button";
      actionBtn.className = "toast-action";
      actionBtn.textContent = opts.actionText;
      actionBtn.addEventListener("click", () => {
        el.remove();
        opts.onAction();
      });
      el.appendChild(actionBtn);
    }
    if (kind === "error" || (opts && opts.closable)) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "toast-close";
      btn.setAttribute("aria-label", t("关闭", "Close"));
      btn.textContent = "×";
      btn.addEventListener("click", () => el.remove());
      el.appendChild(btn);
      if (kind === "error" && !hasAction) {
        container.appendChild(el);
        return;
      }
    }
    container.appendChild(el);
    const durationMs = (opts && Number(opts.durationMs) > 0)
      ? Number(opts.durationMs)
      : hasAction
        ? 8500
        : kind === "warn"
          ? 5000
          : 3000;
    setTimeout(() => {
      if (!el.isConnected) return;
      el.style.opacity = "0";
      el.style.transition = "opacity 0.25s";
      setTimeout(() => el.remove(), 260);
    }, durationMs);
  }

  function notifyJobCompleted(job) {
    if (!job || !job.id) return;
    const label = job.name || job.id;
    toast(
      t(`「${label}」分析已完成`, `"${label}" analysis finished`),
      "ok",
      {
        actionText: t("查看结果 →", "View Results →"),
        onAction: () => {
          void selectJob(job.id, false);
        },
        durationMs: 8500,
        closable: true,
      }
    );
  }

  // 装配独立 ES Modules（全部仅依赖 hoisted function 声明与共享 state，无循环依赖）
  const {
    renderPrimerTabSetup,
    populatePrimerInputsFromVariant,
    openPrimerDesignerForVariant,
    runPrimerDesign,
    runBatchPrimerExport,
    exportPrimerOrderCsv,
    openLightbox,
    closeLightbox,
  } = createPrimerUiModule({
    state,
    apiFetch,
    copyValueButton,
    switchSubtab,
    t,
    toast,
  });

  const {
    bindChromStatsEvents,
    renderChromStatsTab,
    loadChromSitesPage,
    bindSlidingWindowsEvents,
    loadSlidingWindowsTab,
    bindKpiCardDrilldownEvents,
  } = createChromWindowTablesModule({
    state,
    apiFetch,
    copyValueButton,
    t,
    toast,
    clearRegionFilter,
    fetchCompareGenes,
    fetchCompareVariants,
    openPrimerDesignerForVariant,
    scrollElementIntoView,
    setActiveKpiCard,
    switchSubtab,
  });

  const {
    bindGenomeHubEvents,
    openGenomeModal,
    closeGenomeModal,
    refreshGenomeHub,
  } = createGenomeHubUiModule({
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
  });

  const {
    bindHardwareModalEvents,
    closeHardwareModal,
    refreshHardwareReport,
    renderPagefileBanner,
    openEnvHealthDialog,
    checkWindowsMemoryHealthAndPrompt,
    renderHardwareUI,
  } = createHardwareEnvModule({
    state,
    apiFetch,
    t,
    isEn,
    toast,
    isWindowsHost,
    renderExpressChecklist,
    renderHomeEnvStatus,
    getGuide: () => guide,
  });

  /* ==================== 视图与历史抽屉切换 ==================== */
  const NAV_STATE_KEY = "seqfree_nav_state_v1";
  const VALID_VIEWS = new Set(["home", "setup", "monitor", "results"]);

  function persistNavState(viewName, jobId = state.activeJobId) {
    if (!VALID_VIEWS.has(viewName)) return;
    const keepJob = (viewName === "monitor" || viewName === "results") && jobId ? String(jobId) : "";
    try {
      sessionStorage.setItem(NAV_STATE_KEY, JSON.stringify({ view: viewName, jobId: keepJob }));
    } catch {}
    try {
      const targetUrl =
        viewName === "home"
          ? `${window.location.pathname}${window.location.search}`
          : keepJob
            ? `#${viewName}?job=${encodeURIComponent(keepJob)}`
            : `#${viewName}`;
      window.history.replaceState(null, "", targetUrl);
    } catch {}
  }

  function readInitialNavState() {
    try {
      const m = String(window.location.hash || "").match(/^#(home|setup|monitor|results)(?:\?(.*))?$/i);
      if (m) {
        const qs = new URLSearchParams(m[2] || "");
        return { view: m[1].toLowerCase(), jobId: (qs.get("job") || "").trim() };
      }
    } catch {}
    try {
      const raw = sessionStorage.getItem(NAV_STATE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && VALID_VIEWS.has(parsed.view)) {
          return { view: parsed.view, jobId: String(parsed.jobId || "").trim() };
        }
      }
    } catch {}
    return { view: "home", jobId: "" };
  }

  function restoreInitialJobForView(initialNav) {
    try {
      if (!initialNav || (initialNav.view !== "monitor" && initialNav.view !== "results")) return;
      if (!$(`view-${initialNav.view}`)?.classList.contains("active")) return;
      if (initialNav.view === "results") {
        if (state.activeJobResults || state._loadingResults) return;
        const target =
          (initialNav.jobId && state.jobs.find((j) => j.id === initialNav.jobId && j.status === "completed")) ||
          state.jobs.find((j) => j.status === "completed");
        if (target) void selectJob(target.id, false);
        return;
      }
      if (initialNav.view === "monitor") {
        if (state.activeJobId) return;
        const { running, queued } = getActiveQueueOrdered();
        const target =
          (initialNav.jobId && state.jobs.find((j) => j.id === initialNav.jobId)) ||
          running[0] ||
          queued[0] ||
          state.jobs[0] ||
          null;
        if (target) void selectJob(target.id, true);
      }
    } finally {
      document.documentElement.removeAttribute("data-boot-job");
    }
  }

  function switchView(viewName, opts = {}) {
    document.querySelectorAll("details.demo-dropdown[open], details.res-export-dropdown[open], details.subtab-more-dropdown[open]").forEach((d) => {
      d.open = false;
    });
    document.querySelectorAll(".view-tab").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });
    document.querySelectorAll(".view-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `view-${viewName}`);
    });
    document.documentElement.removeAttribute("data-boot-view");
    window.scrollTo(0, 0);
    if (!opts.skipPersist) {
      document.documentElement.removeAttribute("data-boot-job");
      persistNavState(viewName, state.activeJobId);
    }
    syncMonitorQueuePolling();
    if (viewName === "monitor") {
      renderMonitorQueue();
      if (!opts.keepSelection) {
        const curJob = state.activeJobId ? state.jobs.find((j) => j.id === state.activeJobId) : null;
        const { running, queued } = getActiveQueueOrdered();
        const activeOne = running[0] || queued[0];
        if (activeOne) {
          if (!curJob || !["running", "queued"].includes(curJob.status)) {
            if (activeOne.id !== state.activeJobId) {
              void selectJob(activeOne.id, true);
            }
          }
        } else if (!curJob || curJob.status === "completed") {
          const attentionOne =
            state.jobs.find((j) => j.status === "failed") ||
            state.jobs.find((j) => j.status === "cancelled");
          if (attentionOne && attentionOne.id !== state.activeJobId) {
            void selectJob(attentionOne.id, true);
          }
        }
      }
      const now = Date.now();
      if (!state._lastJobsRefreshAt || now - state._lastJobsRefreshAt > 3000) {
        state._lastJobsRefreshAt = now;
        void refreshJobList();
      }
    } else if (viewName === "results") {
      renderResultsHistorySidebar();
      if (!opts.skipAutoOpen && !state.activeJobResults && !state._loadingResults) {
        void autoOpenLatestCompletedResult();
      } else {
        const now = Date.now();
        if (!state._lastJobsRefreshAt || now - state._lastJobsRefreshAt > 3000) {
          state._lastJobsRefreshAt = now;
          void refreshJobList();
        }
      }
    }
  }

  async function autoOpenLatestCompletedResult() {
    if (state._autoOpeningResults) return;
    state._autoOpeningResults = true;
    try {
      const now = Date.now();
      if (!Array.isArray(state.jobs) || state.jobs.length === 0 || !state._lastJobsRefreshAt || now - state._lastJobsRefreshAt > 3000) {
        state._lastJobsRefreshAt = now;
        await refreshJobList();
      }
      if (!$("view-results")?.classList.contains("active") || state.activeJobResults || state._loadingResults) {
        return;
      }
      const target =
        (state.activeJobId && state.jobs.find((j) => j.id === state.activeJobId && j.status === "completed")) ||
        state.jobs.find((j) => j.status === "completed");
      if (target) {
        void selectJob(target.id, false);
      }
    } finally {
      state._autoOpeningResults = false;
    }
  }

  function resetBriefInteractiveFrame() {
    const iframe = $("report-iframe");
    if (iframe) {
      iframe.src = "about:blank";
      delete iframe.dataset.pendingSrc;
      iframe.classList.add("is-genome-overview");
    }
    const wrap = $("brief-interactive-wrap");
    if (wrap) wrap.classList.add("hidden");
  }

  function setBriefPlotMode(mode) {
    const isCmp = state.activeJobResults?.job?.mode === "compare";
    const hasInteractive = !isCmp && Boolean(state.briefReportUrl);
    const hasStatic = Boolean(state.briefHeroPlot);
    let m = isCmp ? "static" : (mode === "static" ? "static" : "interactive");
    if (m === "interactive" && !hasInteractive) m = "static";
    else if (m === "static" && !hasStatic && hasInteractive) m = "interactive";
    state.briefPlotMode = m;
    const bi = $("btn-brief-mode-interactive"), bs = $("btn-brief-mode-static");
    if (bi) { bi.classList.toggle("active", m === "interactive"); bi.setAttribute("aria-pressed", String(m === "interactive")); }
    if (bs) { bs.classList.toggle("active", m === "static"); bs.setAttribute("aria-pressed", String(m === "static")); }
    const wrap = $("brief-interactive-wrap"), stage = $("brief-plot-stage");
    const fs = $("btn-brief-fullscreen-viewer"), dl = $("btn-brief-download-plot"), desc = $("brief-plot-desc");
    const modeTabs = $("brief-plot-mode-tabs"), expDrop = $("brief-plot-export-dropdown");
    if (isCmp) {
      if (modeTabs) modeTabs.classList.add("hidden");
      if (expDrop) { expDrop.classList.add("hidden"); expDrop.open = false; }
      if (fs) fs.classList.add("hidden");
    }
    if (m === "interactive") {
      if (wrap) wrap.classList.remove("hidden");
      if (stage) stage.classList.add("hidden");
      const iframe = $("report-iframe");
      if (iframe && iframe.dataset.pendingSrc) {
        iframe.src = iframe.dataset.pendingSrc;
        delete iframe.dataset.pendingSrc;
      }
      if (fs) { fs.href = state.briefReportUrl || "#"; fs.classList.toggle("hidden", !hasInteractive); }
      if (dl) dl.classList.add("hidden");
      if (desc) desc.textContent = t(
        "默认全基因组；点击染色体进入局部图，使用滚轮、拖选或 + / − 缩放；下拉选择 All chromosomes 返回总览。",
        "Genome overview first. Click a chromosome to inspect it; zoom by wheel, drag or + / −. Select All chromosomes to return."
      );
    } else {
      if (wrap) wrap.classList.add("hidden");
      if (stage) stage.classList.remove("hidden");
      if (fs) fs.classList.add("hidden");
      const hasExportMenu = !isCmp && expDrop && !expDrop.classList.contains("hidden");
      if (dl) dl.classList.toggle("hidden", !hasStatic || Boolean(hasExportMenu));
      if (desc && state.briefHeroPlot) {
        const hf = String(state.briefHeroPlot.filename || state.briefHeroPlot.name || "");
        desc.textContent = t(
          `高清出版图（${hf}）— 点击图片即可全屏放大检查，右上角一键下载原图`,
          `${hf} · Select to enlarge or download the original figure`
        );
      }
    }
  }

  function switchSubtab(subName) {
    if (!subName) return;
    if (subName === "viewer") {
      setBriefPlotMode("interactive");
      subName = "brief";
    }
    document.querySelectorAll(".subtab[data-subtab]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.subtab === subName);
    });
    const moreDrop = $("subtab-more-dropdown");
    const moreSum = $("subtab-more-summary");
    const secondarySubs = new Set(["candidates", "chromstats", "windows", "cmpvariants", "cmpoverview", "plots", "qc"]);
    if (moreSum) {
      const inMore = secondarySubs.has(subName);
      moreSum.classList.toggle("has-active", inMore);
      if (inMore) {
        const activeBtn = document.querySelector(`.subtab-more-menu .subtab[data-subtab="${subName}"]`);
        moreSum.textContent = `📋 ${activeBtn ? activeBtn.textContent.trim() : t("明细表与质控", "Tables & QC")} ▾`;
      } else {
        moreSum.textContent = t("📋 明细表与质控 ▾", "📋 Tables & QC ▾");
      }
    }
    if (moreDrop) moreDrop.open = false;

    document.querySelectorAll(".subtab-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `subtab-${subName}`);
    });
    if (subName === "chromstats" && state.pendingSites) loadChromSitesPage();
    if (subName === "candidates" && state.pendingVariants) renderCandidateVariantsTable();
    if (subName === "multimethod" && state.activeJobResults?.multi_method) {
      requestAnimationFrame(() => drawMultiMethodCanvas());
    }
    if (subName === "cmpvariants" && state.activeJobId && state.cmpvLoadedJobId !== state.activeJobId) {
      state.cmpvLoadedJobId = state.activeJobId;
      fetchCompareVariants(1);
    }
    if (
      subName === "windows" &&
      state.activeJobId &&
      state.activeJobResults?.job?.mode !== "compare" &&
      state.swLoadedJobId !== state.activeJobId
    ) {
      loadSlidingWindowsTab(true);
    }
    if (
      subName === "phenotype" &&
      state.activeJobId &&
      state.activeJobResults?.phenotype &&
      (state.activeJobResults.phenotype.kpi?.n_correlated_variants || 0) > 0 &&
      state.phLoadedJobId !== state.activeJobId
    ) {
      state.phLoadedJobId = state.activeJobId;
      fetchPhenotypeCorrelations(1);
    }
  }

  function setActiveKpiCard(cardIdx) {
    document.querySelectorAll(".kpi-card-clickable[data-kpi-card]").forEach((card) => {
      const match = cardIdx != null && String(card.dataset.kpiCard) === String(cardIdx);
      card.classList.toggle("kpi-active", match);
    });
  }

  function scrollElementIntoView(el) {
    if (!el) return;
    requestAnimationFrame(() => {
      el.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  }

  function jobDisplayDir(job) {
    return (job && (job.flat_dir || job.display_dir || job.out_dir)) || "";
  }

  function openHistoryDrawer() {
    $("history-backdrop").classList.remove("hidden");
    $("history-drawer").classList.remove("hidden");
    const now = Date.now();
    if (!state._jobsLoadedOnce || state._jobsLoadError || !state._lastJobsRefreshAt || now - state._lastJobsRefreshAt > 3000) {
      state._lastJobsRefreshAt = now;
      void refreshJobList({ rescan: true });
    }
    void refreshWorkDriveCache(false);
  }

  async function refreshWorkDriveCache(force = false) {
    const el = $("drawer-cache-text");
    const btn = $("btn-clean-work-cache");
    if (!el) return;
    if (!force && state._lastWorkCacheAt && (Date.now() - state._lastWorkCacheAt < 15000) && state._lastWorkCacheInfo) {
      return;
    }
    if (state._workCachePromise && !force) {
      return state._workCachePromise;
    }
    el.textContent = t("⏳ 工作盘缓存检测中…", "⏳ Checking work-drive cache…");
    const task = (async () => {
      try {
        const info = await apiFetch("/api/upstream/cache", { timeoutMs: 25000 });
        state._lastWorkCacheInfo = info;
        state._lastWorkCacheAt = Date.now();
        const tot = Number(info.total_gb || 0).toFixed(2);
        const orph = Number(info.orphan_gb || 0).toFixed(2);
        el.textContent = info.items?.length
          ? t(`工作盘共 ${tot} GB · 已删除任务缓存 ${orph} GB`, `Cache ${tot} GB · Detached ${orph} GB`)
          : t("工作盘暂无 BAM 缓存", "No work-drive BAM cache");
        const scope = $("cache-include-completed");
        const sync = () => { if (btn) btn.disabled = !(scope.checked ? info.cleanable : info.detached); };
        scope.onchange = sync;
        sync();
      } catch (err) {
        if (btn) btn.disabled = true;
        el.innerHTML = `${escapeHtml(t("工作盘缓存检测不可用", "Cache check unavailable"))} <button type="button" id="btn-cache-retry-inline" class="btn btn-ghost btn-xs" style="padding:1px 6px;font-size:11px;">${escapeHtml(t("重试", "Retry"))}</button>`;
        $("btn-cache-retry-inline")?.addEventListener("click", () => {
          void refreshWorkDriveCache(true);
        });
      } finally {
        if (state._workCachePromise === task) state._workCachePromise = null;
      }
    })();
    state._workCachePromise = task;
    return task;
  }

  async function cleanWorkDriveCache() {
    const includeAll = $("cache-include-completed").checked;
    const scope = includeAll
      ? t("将清理本版本中已删除和已完成任务的工作盘缓存，含可复用的 BAM。", "Remove work-drive caches including reusable BAMs for deleted and completed jobs in this installation.")
      : t("仅清理本版本中已删除任务的工作盘缓存。", "Remove only work-drive caches left by jobs deleted from this installation.");
    if (!localizedConfirm(scope + t("此操作无法撤销，继续吗？", " This cannot be undone. Continue?"))) return;
    $("btn-clean-work-cache").disabled = true;
    try {
      const res = await apiFetch(`/api/upstream/cache/clean?include_completed=${includeAll ? "true" : "false"}`, { method: "POST" });
      toast(
        t(`已清理 ${res.removed} 个缓存目录，释放约 ${res.freed_gb} GB`, `Cleaned ${res.removed} cache dirs (~${res.freed_gb} GB freed)`),
        "ok"
      );
      if (res.failed) toast(t("部分缓存被占用或未能删除。", "Some cache folders could not be removed."), "error");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      $("cache-include-completed").checked = false;
      void refreshWorkDriveCache(true);
    }
  }

  function closeHistoryDrawer() {
    $("cache-include-completed").checked = false;
    $("cache-include-completed").onchange?.();
    $("history-backdrop").classList.add("hidden");
    $("history-drawer").classList.add("hidden");
  }

  function syncHealthChrome() {
    const h = state.health;
    if (h) {
      $("env-badge").textContent = `v${h.studio_version}`;
      $("health-status").textContent = t("引擎就绪", "Ready");
    }
  }

  function expressAligner() {
    const tools = state.upstreamEnv?.tools || {};
    if (tools.bwa || tools.minibwa || tools["bwa-mem2"]) return "auto";
    return "minibwa";
  }

  function renderGuidePlan() {
    const e = state.express;
    const isNoFastqIntent = e.intent === "transgene" || (e.intent === "compare" && e.genomeCompare);
    const type = isNoFastqIntent ? null : e.guidedType;
    $("express-guide-plan").classList.toggle("hidden", !type);
    $("express-keep-clean-wrap").classList.toggle("hidden", isNoFastqIntent || e.analysis?.input_kind !== "fastq" || e.skipFastp);
    if (!type) return;
    const title = type === "raw" ? t("Raw Data · 开启 fastp 质控", "Raw Data · fastp on")
      : type === "clean" ? t("Clean Data · 直接比对", "Clean Data · direct alignment") : "VCF";
    $("express-guide-label").textContent = title + "  ·  " + (type === "vcf"
      ? t("选择 VCF 后核对样本列", "Select a VCF and check its sample columns")
      : t("每个样本选择一对 R1 和 R2", "Pick R1 and R2 for each sample"));
    $("express-guide-reset").textContent = t("恢复自动识别", "Use automatic detection");
  }

  // The tour previews mode labels on the actual controls, without touching the job.
  function previewGuideChoice(plan = state.express) {
    syncExpressSingleBulkSlotUI(plan);
  }

  function applyGuideChoice(plan, destination) {
    if (hasAnyExpressFiles() || state.express.uploading) return;
    const {intent, isPlus, singleBulk, genomeCompare, guidedType: type} = plan;
    const isGenomeCmp = Boolean(genomeCompare && intent === "compare");
    const mode = intent === "compare" ? "compare" : isPlus ? "mutmap_plus" : "mutmap";
    if (destination === "setup" && type && !isGenomeCmp) {
      if (type === "vcf") {
        setSetupMode(mode === "compare" ? "compare" : "vcf");
        if (mode === "compare") setCompareInputMode(singleBulk ? "single_vcf_vs_ref" : "joint_vcf");
        else setSelectedMode(singleBulk ? "mutmap_single" : mode);
      } else {
        setSetupMode(type);
        document.querySelector('input[name="up-mode"][value="' + mode + '"]').checked = true;
        $("up-run-fastp").checked = type === "raw";
        setUpstreamS1Source(singleBulk ? "single_bulk" : "fastq");
        syncUpstreamDataTypeUI();
        updateUpstreamReadiness();
      }
      switchView("setup");
      document.querySelector(".setup-mode-btn.active")?.focus({preventScroll:true});
      return;
    }
    const e = state.express;
    if (intent === "transgene") {
      Object.assign(e, {intent: "transgene", isPlus: false, singleBulk: false, genomeCompare: false, guidedType: null, manualMode: true});
      previewGuideChoice();
      syncExpressSingleBulkSlotUI();
      syncExpressSendButton();
      const pick = $("btn-tg-pick-multi-samples") || $("btn-tg-pick-ref");
      if (pick) {
        pick.focus({preventScroll:true});
        const rect = pick.getBoundingClientRect();
        if (rect.top < 100 || rect.bottom > window.innerHeight - 20) pick.scrollIntoView({block:"center"});
      }
      return;
    }
    Object.assign(e, {intent, isPlus, singleBulk, genomeCompare: isGenomeCmp, guidedType: isGenomeCmp ? null : type, manualMode:true});
    e.fastpOverride = type === "raw" ? true : type === "clean" ? false : null;
    if (e.fastpOverride !== null) e.skipFastp = !e.fastpOverride;
    $("express-skip-fastp").checked = e.skipFastp;
    previewGuideChoice();
    if (isGenomeCmp) {
      renderExpressGenomePairUI();
      syncExpressSendButton();
    } else {
      renderExpressAnalysisUI();
    }
    const pick = $(isGenomeCmp ? "btn-express-ga-pick" : type === "vcf" ? "btn-express-add-native" :
      singleBulk ? "btn-express-pick-mut" : "btn-express-pick-wt");
    if (pick) {
      pick.focus({preventScroll:true});
      const rect = pick.getBoundingClientRect();
      if (rect.top < 100 || rect.bottom > window.innerHeight - 20) pick.scrollIntoView({block:"center"});
    }
  }

  const guide = window.createStartGuide({
    state, preview:previewGuideChoice, apply:applyGuideChoice,
    canEdit:() => !hasAnyExpressFiles() && !state.express.uploading,
    demo:kind => (kind === "transgene" ? runTransgeneDemo() : runExpressDemo(kind)),
    markSeen:() => apiFetch("/api/guide/seen", {method:"POST", keepalive:true}),
  });

  /* ==================== 初始化 ==================== */

  /* ==================== 结果表格可视面积增强（全四大工作流通用） ==================== */
  const _expandableTableControllers = [];
  let _activeFullscreenTableCtl = null;
  let _tblFsBackdrop = null;

  function _ensureTblFsBackdrop() {
    if (_tblFsBackdrop && document.body.contains(_tblFsBackdrop)) return _tblFsBackdrop;
    const bd = document.createElement("div");
    bd.className = "tbl-fs-backdrop hidden";
    bd.addEventListener("click", () => {
      if (_activeFullscreenTableCtl) _activeFullscreenTableCtl.setFullscreen(false);
    });
    document.body.appendChild(bd);
    _tblFsBackdrop = bd;
    return bd;
  }

  function syncExpandableTableLabels() {
    for (const ctl of _expandableTableControllers) {
      if (typeof ctl.refreshLabels === "function") ctl.refreshLabels();
    }
  }

  function initExpandableResultTables() {
    const view = $("view-results");
    if (!view) return;
    const wraps = view.querySelectorAll(".table-scroll");
    if (!wraps.length) return;
    const backdrop = _ensureTblFsBackdrop();

    wraps.forEach((wrap) => {
      if (wrap.dataset.tblExpandInit === "1") return;
      wrap.dataset.tblExpandInit = "1";

      const defaultH = wrap.classList.contains("tall") ? 540 : 360;
      const tallH = Math.max(defaultH + 220, 720);
      let mode = "default"; // default | tall | all | custom
      let compact = false;
      let isFs = false;

      const shell = document.createElement("div");
      shell.className = "tbl-expand-shell";
      wrap.parentNode.insertBefore(shell, wrap);

      const bar = document.createElement("div");
      bar.className = "tbl-expand-bar";
      bar.setAttribute("data-i18n-skip", "1");

      const readout = document.createElement("span");
      readout.className = "tbl-expand-readout";

      const seg = document.createElement("div");
      seg.className = "tbl-height-seg";
      seg.setAttribute("role", "group");

      const btnDef = document.createElement("button");
      btnDef.type = "button";
      btnDef.className = "tbl-height-btn active";
      btnDef.dataset.tblMode = "default";

      const btnTall = document.createElement("button");
      btnTall.type = "button";
      btnTall.className = "tbl-height-btn";
      btnTall.dataset.tblMode = "tall";

      const btnAll = document.createElement("button");
      btnAll.type = "button";
      btnAll.className = "tbl-height-btn";
      btnAll.dataset.tblMode = "all";

      seg.append(btnDef, btnTall, btnAll);

      const btnDensity = document.createElement("button");
      btnDensity.type = "button";
      btnDensity.className = "tbl-ctrl-btn";

      const btnFs = document.createElement("button");
      btnFs.type = "button";
      btnFs.className = "tbl-ctrl-btn tbl-fs-btn";

      bar.append(readout, seg, btnDensity, btnFs);

      const handle = document.createElement("div");
      handle.className = "tbl-resize-handle";

      shell.append(bar, wrap, handle);

      const SAFE_EXPAND_ROW_LIMIT = 150;
      let smartCappedRows = 0;

      const updateReadout = () => {
        if (isFs) {
          readout.textContent = t("全屏模式 · 按 Esc 退出", "Fullscreen · Press Esc to exit");
        } else if (mode === "all") {
          readout.textContent = smartCappedRows > SAFE_EXPAND_ROW_LIMIT
            ? t(`智能保护：共 ${smartCappedRows} 行，已按最大视口 (82vh) 展示并保留固定表头`, `Smart cap: ${smartCappedRows} rows at max viewport (82vh) with sticky header`)
            : t("当前高度：全部展开", "Height: Expanded");
        } else {
          const curPx = parseInt(wrap.style.maxHeight || String(defaultH), 10) || defaultH;
          readout.textContent = t(`可视高度：${curPx} px（可拖动下方横条）`, `Height: ${curPx} px (drag bar below)`);
        }
      };

      const refreshLabels = () => {
        btnDef.textContent = t("标准", "Normal");
        btnTall.textContent = t("加高", "Tall");
        btnAll.textContent = t("全部展开", "Expand All");
        btnDensity.textContent = compact ? t("☰ 舒适行距", "☰ Comfortable") : t("☰ 紧凑行距", "☰ Compact");
        btnFs.textContent = isFs ? t("✕ 退出全屏", "✕ Exit Fullscreen") : t("⛶ 全屏放大", "⛶ Fullscreen");
        handle.title = t("按住上下拖动调整表格高度", "Drag vertically to resize table height");
        updateReadout();
      };

      const setMode = (nextMode) => {
        mode = nextMode;
        smartCappedRows = 0;
        if (nextMode === "all") {
          const rowCount = wrap.querySelectorAll("tbody tr").length;
          if (rowCount > SAFE_EXPAND_ROW_LIMIT) {
            smartCappedRows = rowCount;
            wrap.style.maxHeight = "82vh";
            toast(
              t(
                `当前表格共 ${rowCount} 行，已自动启用最大视口（82vh）保护以防页面过长卡顿并保留固定表头；也可点「全屏放大」查看。`,
                `Table has ${rowCount} rows; capped at 82vh to keep scrolling smooth and headers sticky (or click Fullscreen).`
              ),
              "info"
            );
          } else {
            wrap.style.maxHeight = "none";
          }
        } else if (nextMode === "tall") {
          wrap.style.maxHeight = `${tallH}px`;
        } else {
          wrap.style.maxHeight = `${defaultH}px`;
        }
        [btnDef, btnTall, btnAll].forEach((b) => {
          b.classList.toggle("active", b.dataset.tblMode === nextMode);
        });
        updateReadout();
      };

      const setFullscreen = (force) => {
        const next = typeof force === "boolean" ? force : !isFs;
        if (next && _activeFullscreenTableCtl && _activeFullscreenTableCtl !== ctl) {
          _activeFullscreenTableCtl.setFullscreen(false);
        }
        isFs = next;
        shell.classList.toggle("tbl-fullscreen", isFs);
        backdrop.classList.toggle("hidden", !isFs);
        _activeFullscreenTableCtl = isFs ? ctl : (_activeFullscreenTableCtl === ctl ? null : _activeFullscreenTableCtl);
        refreshLabels();
      };

      [btnDef, btnTall, btnAll].forEach((b) => {
        b.addEventListener("click", () => {
          if (isFs) setFullscreen(false);
          setMode(b.dataset.tblMode);
        });
      });

      btnDensity.addEventListener("click", () => {
        compact = !compact;
        shell.classList.toggle("tbl-compact", compact);
        btnDensity.classList.toggle("active", compact);
        refreshLabels();
      });

      btnFs.addEventListener("click", () => setFullscreen());

      // 底部拖拽调整高度
      let dragging = false;
      let startY = 0;
      let startH = defaultH;

      const onMove = (ev) => {
        if (!dragging) return;
        const clientY = ev.touches ? ev.touches[0].clientY : ev.clientY;
        const nextH = Math.max(200, Math.min(1400, Math.round(startH + (clientY - startY))));
        mode = "custom";
        wrap.style.maxHeight = `${nextH}px`;
        [btnDef, btnTall, btnAll].forEach((b) => b.classList.remove("active"));
        updateReadout();
      };
      const onUp = () => {
        if (!dragging) return;
        dragging = false;
        handle.classList.remove("dragging");
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        window.removeEventListener("touchmove", onMove);
        window.removeEventListener("touchend", onUp);
      };
      const onDown = (ev) => {
        if (isFs) return;
        dragging = true;
        startY = ev.touches ? ev.touches[0].clientY : ev.clientY;
        startH = wrap.getBoundingClientRect().height || defaultH;
        handle.classList.add("dragging");
        window.addEventListener("mousemove", onMove);
        window.addEventListener("mouseup", onUp);
        window.addEventListener("touchmove", onMove, { passive: true });
        window.addEventListener("touchend", onUp);
        if (ev.cancelable) ev.preventDefault();
      };
      handle.addEventListener("mousedown", onDown);
      handle.addEventListener("touchstart", onDown, { passive: true });

      const ctl = { setFullscreen, refreshLabels };
      _expandableTableControllers.push(ctl);
      refreshLabels();
    });

    if (!window._tblExpandEscBound) {
      window._tblExpandEscBound = true;
      window.addEventListener("keydown", (ev) => {
        if (ev.key === "Escape" && _activeFullscreenTableCtl) {
          _activeFullscreenTableCtl.setFullscreen(false);
        }
      });
    }
  }

  async function init() {
    bindEvents();
    initExpandableResultTables();
    const initialNav = readInitialNavState();
    if (initialNav.view && initialNav.view !== "home") {
      switchView(initialNav.view, { skipAutoOpen: true, keepSelection: true, skipPersist: true });
    }
    presetName("kb-custom-dbname", "实验室自定义克隆库");
    syncExpressSingleBulkSlotUI();
    updateReadinessChecklist();

    // Paint and activate the home controls immediately. History, hardware and WSL
    // probes are independent background tasks and must never hold the analysis UI.
    renderExpressAnalysisUI();
    renderHomeDashboard();

    // 第一梯队（仅 4 条轻量元数据请求，安全控制在浏览器 HTTP/1.1 6-连接池以内）：
    // 健康状态、任务列表、23 套基因组库、可用工作盘优先返回，绝不被重型探针阻塞。
    const jobsPromise = refreshJobList();
    const genomesPromise = refreshGenomeHub(false);
    const drivesPromise = refreshWorkDrives();
    if (initialNav.view === "monitor" || initialNav.view === "results") {
      void jobsPromise
        .then(() => restoreInitialJobForView(initialNav))
        .catch(() => document.documentElement.removeAttribute("data-boot-job"));
    }

    window.addEventListener("phenobsa:langchange", () => {
      syncHealthChrome();
      syncExpandableTableLabels();
      renderHomeEnvStatus();
      syncExpressSingleBulkSlotUI();
      syncExpressSendButton();
      if (state.liveJob) updateMonitorUI(state.liveJob);
      if (state.liveMode) showConnection(state.liveMode);
      renderGuidePlan();
      renderWorkDriveSelectors();
      renderExpressChecklist();
      renderHomeDashboard();
      renderJobList();
      if (!hasAnyExpressFiles() || !state.express.analysis) renderExpressStaticGenomePills();
      renderExpressChecklist();
      if (state.hardware) renderHardwareUI(state.hardware);
      if ($("tg-panel-drawer") && !$("tg-panel-drawer").classList.contains("hidden") && state.transgene.builtinElements) {
        renderTgPanelDrawer();
      }
      if ($("stg-panel-drawer") && !$("stg-panel-drawer").classList.contains("hidden") && state.transgene.builtinElements) {
        renderStgPanelDrawer();
      }
      renderDataTypeAutoNotice("tg-dtype-auto-notice", state.transgene.dataTypeDetection, state.transgene.dataType, state.transgene.dataTypeOverride !== null);
      renderDataTypeAutoNotice("stg-dtype-auto-notice", getSetupTransgeneState().dataTypeDetection, $("stg-data-type")?.value || "clean", Boolean(getSetupTransgeneState().dataTypeOverride));
      renderDataTypeAutoNotice("up-dtype-auto-notice", state.upDataTypeDetection, getUpstreamDataType(), Boolean(state.upDataTypeManualOverride), $("up-run-fastp")?.checked);
      for (const input of document.querySelectorAll("input[data-preset-name]")) {
        const name=input.dataset.presetName;
        if (name && [name,i18n.translateStringToEn(name)].includes(input.value)) input.value=i18n.message(name);
      }
      // Preserve selected files, filters, results, iframe, pagination and SSE connections.
      // Redraw only sections that compose different prose for each language.
      updateReadinessChecklist();
      updateUpstreamReadiness();
      if (state.activeJobResults) {
        const r = state.activeJobResults;
        const job = r.job || {};
        const isTransgene = job.mode === "transgene";
        const isCompare = job.mode === "compare";
        const isTwoGenomes = isCompare && job.config?.compare_input_mode === "two_genomes";
        const isSingleBulk = job.mode === "mutmap_single" || Boolean(job.config?.single_bulk_vs_ref);
        if ($("res-mode-badge")) $("res-mode-badge").textContent = getModeBadgeText(job, t);
        const durTxt = job.duration_sec != null ? fmtDur(job.duration_sec) : "—";
        if ($("res-time-badge")) {
          $("res-time-badge").textContent = t(
            `${job.finished_at || job.created_at} · 耗时 ${durTxt}`,
            `${job.finished_at || job.created_at} · Runtime ${durTxt}`
          );
        }
        if ($("res-output-dir-extra")) {
          const arch = r.upstream_vcf?.archive_path;
          $("res-output-dir-extra").textContent = arch ? t(`VCF 归档：${arch}`, `Archived VCF: ${arch}`) : "";
        }
        syncResultModeLabels(r);
        if (r.job?.mode === "transgene") renderTransgeneResults(r);
        else renderBriefTab(r, { preserveState: true });
        syncSummaryReportLinks(r);
      }
    });
    try {
      const health = await apiFetch("/api/health", { timeoutMs: 20000 });
      state.health = health;
      state.stages = health.stages || [];
      state.compareStages = health.compare_stages || [];
      state.transgeneStages = health.transgene_stages || [];
      syncHealthChrome();
      guide.start(health);
      if ($("home-stat-version")) {
        $("home-stat-version").textContent = `v${health.studio_version}`;
      }
    } catch (err) {
      $("health-status").textContent = t("连接异常", "Disconnected");
      if ($("hw-pill-dot")) $("hw-pill-dot").className = "hw-dot danger";
      if ($("hw-pill-label")) $("hw-pill-label").textContent = t("连接异常", "Offline");
      toast(err.message, "error");
    }

    // 第二梯队：待第一梯队核心元数据完成（或最多让路 700ms 兜底），再分批启动较重后台探测，
    // 彻底避免硬件 WMI、全盘 BAM/VCF 扫描、知识库预热锁和 WSL 探测抢占首屏连接池。
    await Promise.race([
      Promise.allSettled([jobsPromise, genomesPromise, drivesPromise]),
      new Promise((resolve) => setTimeout(resolve, 700)),
    ]);
    void refreshRunsDirSetting();
    void refreshHardwareReport(true);
    void checkUpstreamDemoAvailable();
    void refreshVcfArchiveInfo();
    setTimeout(() => {
      void refreshReusableBams();
      void refreshPhenoDbStatus(false);
      void initializeStartupEnvironment().catch((err) => {
        state.upstreamEnvError = err?.message || t("环境初始化失败，可重新检测。", "Environment initialization failed; retry is available.");
        renderHomeEnvStatus();
        syncExpressSendButton();
      });
    }, 150);
  }

  async function refreshReusableBams() {
    try {
      const data = await apiFetch("/api/upstream/reusable-bams");
      state.reusableBams = data.bams || [];
      renderReusableBamPills();
    } catch {
      state.reusableBams = [];
    }
  }

  async function refreshVcfArchiveInfo() {
    try {
      const info = await apiFetch("/api/upstream/vcf-archive");
      state.vcfArchiveDir = info.archive_dir || "";
      if ($("up-vcf-archive-path")) $("up-vcf-archive-path").textContent = info.archive_dir || "—";
      if ($("up-vcf-archive-count")) $("up-vcf-archive-count").textContent = String(info.count ?? 0);
    } catch {}
  }

  async function openVcfArchiveFolder() {
    if (!state.vcfArchiveDir) await refreshVcfArchiveInfo();
    if (state.vcfArchiveDir) openExplorer(state.vcfArchiveDir);
  }

  async function changeVcfArchiveFolder() {
    const picked = await pickNativeFile("folder", state.vcfArchiveDir || "");
    if (!picked) return;
    try {
      const res = await apiFetch("/api/upstream/vcf-archive/dir", {
        method: "POST",
        body: JSON.stringify({ archive_dir: picked }),
      });
      state.vcfArchiveDir = res.archive_dir || picked;
      if ($("up-vcf-archive-path")) $("up-vcf-archive-path").textContent = state.vcfArchiveDir;
      if ($("up-vcf-archive-count")) $("up-vcf-archive-count").textContent = String(res.count ?? 0);
      toast(t(`已切换 VCF 集中保存目录至：${state.vcfArchiveDir}`, `VCF archive folder updated to: ${state.vcfArchiveDir}`), "ok");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function refreshRunsDirSetting() {
    try {
      const info = await apiFetch("/api/settings/runs-dir", { timeoutMs: 20000 });
      const lbl = $("home-runs-dir-label");
      const rst = $("btn-reset-runs-dir");
      if (lbl) lbl.textContent = info.active_runs_dir || info.effective_dir || "";
      if (rst) rst.classList.toggle("hidden", !info.is_custom);
      if (info.fallback_warning) toast(info.fallback_warning, "warn");
    } catch (_) {}
  }

  async function refreshWorkDrives() {
    if (state._workDrivesPromise) return state._workDrivesPromise;
    const task = (async () => {
      try {
        const data = await apiFetch("/api/upstream/drives", { timeoutMs: 20000 });
        state.workDrives = data.drives || [];
        state.autoDefaultDrive = data.auto_default_drive || "";
        state.autoDefaultFreeGb = data.auto_default_free_gb || 0;
        // 若上次记住的盘符如今已不存在（例如拔掉了移动硬盘），安全回退到 auto
        const validSet = new Set(["auto", ...state.workDrives.map((d) => d.drive)]);
        if (!validSet.has(state.selectedWorkDrive)) {
          state.selectedWorkDrive = "auto";
        }
        renderWorkDriveSelectors();
        renderExpressChecklist();
      } catch {
        state.workDrives = [];
        if (state.selectedWorkDrive && state.selectedWorkDrive !== "auto") {
          state.selectedWorkDrive = "auto";
        }
        renderWorkDriveSelectors();
      } finally {
        if (state._workDrivesPromise === task) state._workDrivesPromise = null;
      }
    })();
    state._workDrivesPromise = task;
    return task;
  }

  function setSelectedWorkDrive(driveVal) {
    const val = (driveVal || "auto").trim() || "auto";
    state.selectedWorkDrive = val;
    try {
      localStorage.setItem("phenobsa_work_drive", val);
    } catch {}
    if ($("express-work-drive")) $("express-work-drive").value = val;
    if ($("up-work-drive")) $("up-work-drive").value = val;
    if ($("tg-work-drive")) $("tg-work-drive").value = val;
    if ($("stg-work-drive")) $("stg-work-drive").value = val;
    updateWorkDriveHint();
    renderExpressChecklist();
  }

  function updateWorkDriveHint() {
    const hint = $("up-work-drive-hint");
    if (!hint) return;
    const val = state.selectedWorkDrive || "auto";
    if (val === "auto") {
      hint.classList.remove("warn-text");
      const defD = state.autoDefaultDrive || "D:";
      const defFree = Number(state.autoDefaultFreeGb || 0).toFixed(1);
      hint.textContent = t(
        `当前自动模式默认选用 ${defD} 盘（剩余 ${defFree} GB），自动避开系统 C 盘以防空间不足；也可手动切换其他可用硬盘`,
        `Auto mode defaults to Drive ${defD} (${defFree} GB free) to protect system C:; or pick any available drive manually`
      );
      return;
    }
    const picked = (state.workDrives || []).find((d) => d.drive === val);
    if (!picked) {
      hint.classList.remove("warn-text");
      return;
    }
    if (picked.is_system || picked.free_gb < 40) {
      hint.classList.add("warn-text");
      hint.textContent = t(
        `⚠ 已手动指定 ${picked.drive} 盘（仅剩 ${picked.free_gb} GB${picked.is_system ? " · 系统盘" : ""}）：跑几十 GB FASTQ 可能空间紧张，大文件建议优先选择剩余 ≥ 80 GB 的数据盘`,
        `⚠ Drive ${picked.drive} selected (${picked.free_gb} GB free${picked.is_system ? " · System" : ""}): large FASTQ runs may need ≥ 80 GB scratch space`
      );
    } else {
      hint.classList.remove("warn-text");
      hint.textContent = t(
        `已手动固定工作盘为 ${picked.drive} 盘（剩余 ${picked.free_gb} GB / 共 ${picked.total_gb} GB），上游 BAM 与排序缓存将写入 ${picked.drive}\\MutMapStudio_Work\\`,
        `Locked scratch drive to ${picked.drive} (${picked.free_gb} GB free / ${picked.total_gb} GB total) — BAMs & temp files will write to ${picked.drive}\\MutMapStudio_Work\\`
      );
    }
  }

  function renderWorkDriveSelectors() {
    const drives = state.workDrives || [];
    const defD = state.autoDefaultDrive || (drives[0]?.drive || "C:");
    const defFree = Number(state.autoDefaultFreeGb || 0).toFixed(1);
    const autoLabel = t(
      `自动选择（默认 ${defD} · 剩 ${defFree} GB）`,
      `Auto (Default ${defD} · ${defFree} GB free)`
    );
    const opts = [
      `<option value="auto">${escapeHtml(autoLabel)}</option>`,
      ...drives.map((d) => {
        const tags = [];
        if (d.recommended) tags.push(t("推荐", "Recommended"));
        if (d.storage_tag) tags.push(t(d.storage_tag, d.storage_tag_en || d.storage_tag));
        if (d.is_system) tags.push(t("系统盘", "System"));
        if (d.is_removable && !d.is_external) tags.push(t("外置盘", "External"));
        const tagStr = tags.length ? ` · ${tags.join("/")}` : "";
        const lbl = t(
          `${d.drive} 盘（剩 ${d.free_gb} GB / ${d.total_gb} GB${tagStr}）`,
          `Drive ${d.drive} (${d.free_gb} / ${d.total_gb} GB free${tagStr})`
        );
        return `<option value="${escapeHtml(d.drive)}">${escapeHtml(lbl)}</option>`;
      }),
    ].join("");

    [$("express-work-drive"), $("up-work-drive"), $("tg-work-drive"), $("stg-work-drive")].forEach((sel) => {
      if (!sel) return;
      sel.innerHTML = opts;
      sel.value = state.selectedWorkDrive || "auto";
    });
    const wslDrvSel = $("up-wsl-install-drive");
    if (wslDrvSel) {
      const prevWsl = wslDrvSel.value || "auto";
      const wslAutoLbl = t(`WSL2 安装盘：自动（默认 ${defD}）`, `WSL2 drive: Auto (${defD})`);
      wslDrvSel.innerHTML = [
        `<option value="auto">${escapeHtml(wslAutoLbl)}</option>`,
        ...drives.map((d) => {
          const lbl = t(`${d.drive} 盘（剩 ${d.free_gb} GB）`, `Drive ${d.drive} (${d.free_gb} GB free)`);
          return `<option value="${escapeHtml(d.drive)}">${escapeHtml(lbl)}</option>`;
        }),
      ].join("");
      wslDrvSel.value = [...wslDrvSel.options].some((o) => o.value === prevWsl) ? prevWsl : "auto";
    }
    if ($("express-work-drive-wrap")) {
      $("express-work-drive-wrap").title = t(
        "默认自动避开系统 C 盘并选空间最充裕的数据盘，也可手动指定任意本机可用硬盘符存放 BAM 与排序缓存",
        "Auto-avoids system C: and uses the roomiest drive by default; or choose any available drive for BAMs & sort scratch"
      );
    }
    updateWorkDriveHint();
    renderExpressChecklist();
  }

  function setExpressWtTab(tab) {
    const next = tab === "reuse" ? "reuse" : "file";
    state.express.wtTab = next;
    const isSingle = Boolean(state.express.singleBulk);
    if ($("tab-wt-file")) $("tab-wt-file").classList.toggle("active", next === "file");
    if ($("tab-wt-reuse")) $("tab-wt-reuse").classList.toggle("active", next === "reuse");
    if ($("btn-express-pick-wt")) {
      $("btn-express-pick-wt").classList.toggle("hidden", isSingle || next !== "file");
    }
    if ($("express-reusable-bams")) {
      $("express-reusable-bams").classList.toggle("hidden", isSingle || next !== "reuse");
    }
  }

  function renderReusableBamPills() {
    const bams = state.reusableBams || [];
    const expWrap = $("express-reusable-bams");
    const upWrap = $("up-reusable-bams");
    const stgWrap = $("stg-reusable-bams");
    const countPill = $("wt-reuse-count");
    if (countPill) {
      countPill.textContent = String(bams.length);
      countPill.classList.toggle("hidden", bams.length === 0);
    }
    if (!bams.length) {
      if (expWrap) {
        expWrap.innerHTML = `<div class="muted" style="font-size:12px;padding:8px 2px;">${escapeHtml(t("暂无历史可复用 WT BAM（完成一次 FASTQ 分析后会自动出现在此）", "No reusable WT BAMs yet (appears automatically after a FASTQ run)"))}</div>`;
        expWrap.classList.toggle("hidden", state.express.singleBulk || state.express.wtTab !== "reuse");
      }
      if (upWrap) upWrap.classList.add("hidden");
      if (stgWrap) stgWrap.classList.add("hidden");
      return;
    }

    const activeWtNorm = (state.express.wtPaths || []).map((p) => p.toLowerCase());
    const buildChips = (mode) => {
      const prefix = t("选择已比对的 WT BAM（跳过亲本比对）：", "Select aligned WT BAM (skips WT alignment):");
      const items = bams.slice(0, 6).map((b, idx) => {
        const isActive =
          mode === "express"
            ? activeWtNorm.includes(b.path.toLowerCase())
            : mode === "stg"
              ? ($("stg-wt-align")?.value || "").trim().toLowerCase() === b.path.toLowerCase()
              : ($("up-wt-bam")?.value || "").trim().toLowerCase() === b.path.toLowerCase();
        const nameTag = b.wt_sample || b.filename;
        const refTag = b.ref_name ? ` · ${b.ref_name.replace(/\.(fa|fasta|fna)$/i, "")}` : "";
        const timeTag = b.needs_disambig && b.mtime_label ? ` · ${b.mtime_label}` : "";
        const szTag = b.size_gb >= 0.01 ? `${b.size_gb} GB` : formatBytes(b.size_bytes);
        const titleParts = [nameTag, b.filename];
        if (b.ref_name) titleParts.push(b.ref_name);
        if (b.mtime_label) titleParts.push(b.mtime_label);
        return `<button type="button" class="reusable-bam-chip ${isActive ? "active" : ""}" data-rb-mode="${mode}" data-rb-idx="${idx}" title="${escapeHtml(`${titleParts.join(" | ")}\n${b.path}`)}">${isActive ? "✓ " : "⚡ "}${escapeHtml(nameTag)} (${szTag}${escapeHtml(refTag)}${escapeHtml(timeTag)})</button>`;
      });
      return `<div class="reusable-bam-label">${prefix}</div><div class="reusable-bam-list">${items.join("")}</div>`;
    };

    if (expWrap) {
      expWrap.classList.toggle("hidden", state.express.singleBulk || state.express.wtTab !== "reuse");
      expWrap.innerHTML = buildChips("express");
      expWrap.querySelectorAll(".reusable-bam-chip").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const b = bams[parseInt(btn.dataset.rbIdx, 10)];
          if (!b) return;
          state.express.singleBulk = false;
          if ($("express-single-bulk")) $("express-single-bulk").checked = false;
          syncExpressSingleBulkSlotUI();
          // 替换卡槽 ① 中已有 WT BAM/FASTQ，一键挂载该 WT BAM
          state.express.wtPaths = [b.path];
          const label = b.wt_sample && b.wt_sample !== b.filename ? `${b.wt_sample} (${b.filename})` : b.filename;
          toast(
            t(
              `已秒挂载野生型 BAM：${label}（将跳过 WT 比对）`,
              `Mounted reusable WT BAM: ${label} (skips WT alignment)`
            ),
            "ok"
          );
          await analyzeExpressAttachmentsUI();
          renderReusableBamPills();
        });
      });
    }

    if (upWrap) {
      upWrap.classList.remove("hidden");
      upWrap.innerHTML = buildChips("upstream");
      upWrap.querySelectorAll(".reusable-bam-chip").forEach((btn) => {
        btn.addEventListener("click", () => {
          const b = bams[parseInt(btn.dataset.rbIdx, 10)];
          if (!b) return;
          $("up-wt-bam").value = b.path;
          if (b.ref_path && !$("up-ref-path").value.trim()) {
            $("up-ref-path").value = b.ref_path;
          }
          updateUpstreamReadiness();
          renderReusableBamPills();
          const label = b.wt_sample && b.wt_sample !== b.filename ? `${b.wt_sample} (${b.filename})` : b.filename;
          toast(t(`已填入复用 WT BAM：${label}`, `Selected reusable WT BAM: ${label}`), "ok");
        });
      });
    }

    if (stgWrap) {
      stgWrap.classList.remove("hidden");
      stgWrap.innerHTML = buildChips("stg");
      stgWrap.querySelectorAll(".reusable-bam-chip").forEach((btn) => {
        btn.addEventListener("click", () => {
          const b = bams[parseInt(btn.dataset.rbIdx, 10)];
          if (!b) return;
          if ($("stg-wt-align")) $("stg-wt-align").value = b.path;
          if ($("stg-wt-r1")) $("stg-wt-r1").value = "";
          if ($("stg-wt-r2")) $("stg-wt-r2").value = "";
          if (b.ref_path && $("stg-ref-path") && !$("stg-ref-path").value.trim()) {
            $("stg-ref-path").value = b.ref_path;
            autoMountSiblingAnnotation(b.ref_path, "stg-gff-path", () => {});
          }
          renderReusableBamPills();
          const label = b.wt_sample && b.wt_sample !== b.filename ? `${b.wt_sample} (${b.filename})` : b.filename;
          toast(t(`已复用历史 WT BAM：${label}`, `Mounted reusable WT BAM: ${label}`), "ok");
        });
      });
    }
  }

  function bindEvents() {
    // 顶部主导航与品牌链接
    $("brand-home-link").addEventListener("click", (e) => {
      e.preventDefault();
      switchView("home");
    });
    document.querySelectorAll(".view-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tab = btn.dataset.view;
        if (tab === "monitor" && !state.activeJobId) {
          const active = state.jobs.find(j => j.status === "running") || state.jobs.find(j => j.status === "queued");
          if (active) return selectJob(active.id, true);
        }
        if (tab === "results" && !state.activeJobResults) {
          const job = state.jobs.find(j => j.id === state.activeJobId && j.status === "completed");
          if (job) return openJobResults(job.id);
          if (!state.activeJobId) {
            const latest = state.jobs.find(j => j.status === "completed");
            if (latest) return selectJob(latest.id);
          }
        }
        switchView(tab);
      });
    });
    document.querySelectorAll(".subtab[data-subtab]").forEach((btn) => {
      btn.addEventListener("click", () => switchSubtab(btn.dataset.subtab));
    });

    // 历史记录抽屉
    $("btn-toggle-history").addEventListener("click", openHistoryDrawer);
    if ($("rh-search")) {
      $("rh-search").addEventListener("input", () => renderResultsHistorySidebar());
    }
    if ($("btn-rh-refresh")) {
      $("btn-rh-refresh").addEventListener("click", () => refreshJobList({ rescan: true }));
    }
    if ($("btn-rh-collapse")) {
      $("btn-rh-collapse").addEventListener("click", () => setResultsRailCollapsed(true));
    }
    if ($("btn-rh-expand")) {
      $("btn-rh-expand").addEventListener("click", () => setResultsRailCollapsed(false));
    }
    if ($("btn-rh-manage-all")) {
      $("btn-rh-manage-all").addEventListener("click", openHistoryDrawer);
    }
    $("btn-home-open-history").addEventListener("click", openHistoryDrawer);
    $("btn-close-history").addEventListener("click", closeHistoryDrawer);
    $("history-backdrop").addEventListener("click", closeHistoryDrawer);
    document.addEventListener("click", async event => {
      const button = event.target.closest?.("button[data-copy-value]");
      if (!button) return;
      event.preventDefault(); event.stopPropagation();
      try {
        await navigator.clipboard.writeText(button.dataset.copyValue);
        toast(t("已复制", "Copied"), "ok");
      } catch (_) { toast(t("无法访问剪贴板，请手动选择文本复制。", "Clipboard unavailable; select and copy the text manually."), "error"); }
    });
    $("history-search").addEventListener("input", () => { state.historyPage = 1; renderJobList(); });
    $("history-status").addEventListener("change", () => { state.historyPage = 1; renderJobList(); });
    $("history-prev").addEventListener("click", () => { state.historyPage--; renderJobList(); });
    $("history-next").addEventListener("click", () => { state.historyPage++; renderJobList(); });
    $("btn-job-diagnostics").addEventListener("click", () => {
      if (!state.activeJobId) return;
      if (!localizedConfirm(t("诊断文件含本地文件路径、分析参数与错误信息，请在对外分享前检查。是否下载（包含最近100行日志）？", "The diagnostic file includes local paths, parameters, errors and the last 100 log lines. Review it before sharing. Download?"))) return;
      const link = document.createElement("a");
      link.href = `/api/jobs/${encodeURIComponent(state.activeJobId)}/diagnostics?include_logs=true`;
      link.download = "seqfree_diagnostics.json";
      document.body.appendChild(link); link.click(); link.remove();
    });

    $("btn-new-job").addEventListener("click", () => {
      closeHistoryDrawer();
      switchView("home");
    });

    // 首页 Apple Mail 风格「拖附件 · 点发送」极简一键分析卡与结果速览事件
    bindExpressEvents();
    bindBriefEvents();
    bindHardwareModalEvents();
    bindLegalModalEvents();

    $("card-entry-mutmap").addEventListener("click", () => {
      setSelectedMode("mutmap");
      setSetupMode("vcf");
      switchView("setup");
    });
    if ($("card-entry-compare")) {
      $("card-entry-compare").addEventListener("click", () => {
        setSetupMode("compare");
        switchView("setup");
      });
    }
    if ($("card-entry-transgene")) {
      $("card-entry-transgene").addEventListener("click", () => {
        setSetupMode("transgene");
        switchView("setup");
      });
    }
    if ($("card-entry-twogenomes")) {
      $("card-entry-twogenomes").addEventListener("click", () => {
        switchView("home");
        const pill = document.querySelector('[data-express-intent="two_genomes"]');
        if (pill) pill.click();
        const adv = $("express-genome-more-opts");
        if (adv) adv.open = true;
        const target = adv || $("express-workspace-grid") || document.body;
        target.scrollIntoView({ behavior: "smooth", block: "center" });
      });
    }
    $("card-entry-rawdata").addEventListener("click", () => {
      setSetupMode("raw");
      switchView("setup");
    });
    $("card-entry-cleandata").addEventListener("click", () => {
      setSetupMode("clean");
      switchView("setup");
    });
    $("card-entry-latest").addEventListener("click", () => {
      const doneJob = state.jobs.find((j) => j.status === "completed");
      if (doneJob) {
        selectJob(doneJob.id, false);
      } else {
        toast("尚无已完成结果，点击示例即可 2 秒体验完整图谱", "info");
        switchView("setup");
      }
    });

    // 工作台输入模式分段切换（MutMap VCF / 材料对比 VCF / Raw Data / Clean Data / 转基因残留）
    document.querySelectorAll(".setup-mode-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const m = btn.dataset.setupMode;
        if ((m === "raw" || m === "clean") && state.upDataTypeDetection?.detected) {
          state.upDataTypeManualOverride = true;
        }
        setSetupMode(m);
        if (m === "raw" || m === "clean") {
          renderDataTypeAutoNotice("up-dtype-auto-notice", state.upDataTypeDetection, getUpstreamDataType(), Boolean(state.upDataTypeManualOverride), $("up-run-fastp")?.checked);
        }
      });
    });
    bindCompareEvents();
    bindSetupTransgeneEvents();
    bindPhenotypeEvents();
    bindUpstreamEvents();
    bindChromStatsEvents();
    bindSlidingWindowsEvents();
    bindKpiCardDrilldownEvents();
    document.querySelectorAll("#subtab-multimethod [data-mm-kpi]").forEach((card) => {
      const trigger = () => {
        const mm = state.activeJobResults?.multi_method;
        if (!mm || !mm.enabled) return;
        const k = card.dataset.mmKpi || "cons3";
        document.querySelectorAll("#subtab-multimethod [data-mm-kpi]").forEach((c) => {
          c.classList.toggle("mini-active", c === card);
        });
        const cons = mm.consensus_regions || [];
        let matchChr = null;
        if (k === "cons3") {
          const hit = cons.find((r) => Number(r.N_METHODS || 0) >= 3) || cons[0];
          matchChr = hit?.CHROM || null;
        } else if (k === "snp") {
          const hit = cons.find((r) => String(r.METHODS || "").includes("SNP")) || cons[0];
          matchChr = hit?.CHROM || null;
        } else if (k === "gp") {
          const hit = cons.find((r) => String(r.METHODS || "").includes("G")) || cons[0];
          matchChr = hit?.CHROM || null;
        } else if (k === "ed") {
          const hit = cons.find((r) => String(r.METHODS || "").includes("ED")) || cons[0];
          matchChr = hit?.CHROM || null;
        }
        if (matchChr && matchChr !== state.mmSelectedChrom) {
          const pill = Array.from(document.querySelectorAll("#mm-chr-pills .mm-chr-pill")).find((p) => p.dataset.mmChr === matchChr);
          if (pill) pill.click();
        }
        scrollElementIntoView(k === "cons3" ? ($("mm-consensus-table") || $("mm-content")) : ($("mm-chr-pills") || $("mm-content")));
      };
      card.addEventListener("click", trigger);
      card.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          trigger();
        }
      });
    });
    bindGenomeHubEvents();

    // 工作台示例按钮
    $("btn-demo-std").addEventListener("click", () => loadDemo("mutmap"));
    $("btn-demo-plus").addEventListener("click", () => loadDemo("mutmap_plus"));

    // 打开结果总目录与自定义默认目录
    const openRunsDir = () => {
      if (state.health && state.health.runs_dir) openExplorer(state.health.runs_dir);
    };
    $("btn-open-runs-dir").addEventListener("click", openRunsDir);
    $("btn-drawer-open-dir").addEventListener("click", openRunsDir);

    const btnChangeRuns = $("btn-change-runs-dir");
    if (btnChangeRuns) {
      btnChangeRuns.addEventListener("click", async () => {
        const cur = state.health?.runs_dir || "";
        const picked = await pickNativeFile("folder", cur);
        if (!picked) return;
        try {
          const res = await apiFetch("/api/settings/runs-dir", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ runs_dir: picked }),
          });
          if (state.health && res.active_runs_dir) state.health.runs_dir = res.active_runs_dir;
          await refreshRunsDirSetting();
          await refreshJobList({ rescan: true });
          toast(res.message || "已保存默认结果保存目录。", "ok");
        } catch (err) {
          toast(`更改结果目录失败：${err.message}`, "error");
        }
      });
    }
    const btnResetRuns = $("btn-reset-runs-dir");
    if (btnResetRuns) {
      btnResetRuns.addEventListener("click", async () => {
        try {
          const res = await apiFetch("/api/settings/runs-dir", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ runs_dir: "" }),
          });
          if (state.health && res.active_runs_dir) state.health.runs_dir = res.active_runs_dir;
          await refreshRunsDirSetting();
          await refreshJobList({ rescan: true });
          toast(res.message || "已恢复默认结果目录。", "ok");
        } catch (err) {
          toast(`恢复默认目录失败：${err.message}`, "error");
        }
      });
    }

    // 工作台文件选择与体检
    $("btn-pick-vcf").addEventListener("click", async () => {
      const p = await pickNativeFile("vcf", $("input-vcf").value);
      if (p) {
        $("input-vcf").value = p;
        await runVcfInspect(p);
      }
    });
    $("btn-inspect-vcf").addEventListener("click", () => {
      const p = $("input-vcf").value.trim();
      if (!p) {
        toast("请先输入或选择 VCF 文件路径", "error");
        return;
      }
      runVcfInspect(p);
    });
    $("input-vcf").addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        const p = $("input-vcf").value.trim();
        if (p) runVcfInspect(p);
      }
    });
    $("input-vcf").addEventListener("input", () => {
      state.pageRequests.vcf = null;
      state.currentInspect = null;
      $("vcf-inspect-box").classList.add("hidden");
      updateReadinessChecklist();
    });

    $("btn-pick-gff").addEventListener("click", async () => {
      const p = await pickNativeFile("gff", $("input-gff").value || $("input-vcf").value);
      if (p) {
        $("input-gff").value = p;
        markAnnotationManual("input-gff");
        syncAnnotationHint();
      }
    });
    $("btn-clear-gff").addEventListener("click", () => {
      $("input-gff").value = "";
      markAnnotationManual("input-gff");
      syncAnnotationHint();
    });

    $("btn-pick-ref").addEventListener("click", async () => {
      const p = await pickNativeFile("fasta", $("input-ref").value || $("input-gff").value);
      if (p) {
        $("input-ref").value = p;
        await autoMountSiblingAnnotation(p, "input-gff", syncAnnotationHint);
        syncAnnotationHint();
      }
    });
    $("btn-clear-ref").addEventListener("click", () => {
      $("input-ref").value = "";
      clearAutoMatchedAnnotation("input-gff");
      syncAnnotationHint();
    });
    $("input-gff").addEventListener("input", () => {
      markAnnotationManual("input-gff");
      syncAnnotationHint();
    });
    $("input-ref").addEventListener("input", syncAnnotationHint);
    $("input-ref").addEventListener("change", () => {
      const value = $("input-ref").value.trim();
      if (value) autoMountSiblingAnnotation(value, "input-gff", syncAnnotationHint);
      else clearAutoMatchedAnnotation("input-gff");
    });

    // 样本选择与互换
    $("select-sample1").addEventListener("change", updateReadinessChecklist);
    $("select-sample2").addEventListener("change", updateReadinessChecklist);
    $("btn-swap-samples").addEventListener("click", () => {
      const s1 = $("select-sample1");
      const s2 = $("select-sample2");
      const tmp = s1.value;
      s1.value = s2.value;
      s2.value = tmp;
      updateReadinessChecklist();
      toast("已互换样本 1 与样本 2 映射顺序", "ok");
    });

    // 分析模式切换
    document.querySelectorAll('input[name="analysis-mode"]').forEach((radio) => {
      radio.addEventListener("change", () => syncModeUI());
    });

    // 快捷场景预设
    document.querySelectorAll(".preset-chip").forEach((chip) => {
      chip.addEventListener("click", () => applyPreset(chip.dataset.preset));
    });

    // 自动参数开关
    $("chk-auto-params").addEventListener("change", (e) => {
      const isAuto = e.target.checked;
      if (isAuto) {
        $("input-min-depth").value = "auto";
        $("input-max-depth").value = "auto";
        $("input-window").value = "auto";
        $("input-step").value = "auto";
        $("input-min-contig-len").value = "auto";
      } else {
        if ($("input-min-depth").value === "auto") $("input-min-depth").value = "8";
        if ($("input-max-depth").value === "auto") $("input-max-depth").value = "250";
        if ($("input-window").value === "auto") $("input-window").value = "2000";
        if ($("input-step").value === "auto") $("input-step").value = "100";
        if ($("input-min-contig-len").value === "auto") $("input-min-contig-len").value = "0";
        $("advanced-details").open = true;
      }
    });

    // 重置与启动
    $("btn-reset-form").addEventListener("click", resetForm);
    $("btn-start-job").addEventListener("click", startJob);

    // 监控视图按钮
    if ($("btn-resume-job")) {
      $("btn-resume-job").addEventListener("click", () => {
        if (!state.activeJobId) return;
        const job = currentJob(state.activeJobId);
        if (job) resumeJob(job.id, job.status === "running");
      });
    }
    $("btn-mon-refresh").addEventListener("click", () => {
      void refreshJobList({ rescan: true });
      if (state.sse) state.sse.refresh();
      else if (state.activeJobId) selectJob(state.activeJobId, true);
    });
    if ($("btn-mq-refresh")) {
      $("btn-mq-refresh").addEventListener("click", () => {
        void refreshJobList({ rescan: true });
        if (state.sse) state.sse.refresh();
      });
    }
    if ($("btn-mq-new")) {
      $("btn-mq-new").addEventListener("click", () => switchView("home"));
    }
    if ($("btn-mq-open-history")) {
      $("btn-mq-open-history").addEventListener("click", openHistoryDrawer);
    }
    $("btn-cancel-job").addEventListener("click", async () => {
      const id = state.activeJobId;
      const active = currentJob(id);
      if (!id || !active || finishing(active) || !["running","queued"].includes(active.status) || state.pendingActions.has(id)) return;
      const run = Number(active.run_no ?? active.resume_count ?? 0);
      if (!localizedConfirm(t("确定停止这次分析？已完成的文件会保留，当前步骤可能需要重算。", "Stop this analysis? Completed files are kept. The current step may need to run again."))) return;
      state.pendingActions.add(id);
      redrawActions(id);
      try {
        await apiFetch(`/api/jobs/${encodeURIComponent(id)}/cancel?expected_run=${run}`, { method: "POST" });
        if (state.activeJobId === id) state.sse?.refresh();
        toast(t("任务已停止", "Job stopped"), "ok");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        state.pendingActions.delete(id);
        redrawActions(id);
      }
    });
    $("btn-goto-results").addEventListener("click", () => {
      if (state.activeJobId) openJobResults(state.activeJobId);
    });
    $("btn-mon-open-dir").addEventListener("click", () => {
      const job = state.jobs.find((j) => j.id === state.activeJobId);
      const dir = jobDisplayDir(job);
      if (dir) openExplorer(dir);
    });
    const logBox = $("mon-log-viewer");
    logBox.addEventListener("scroll", () => {
      if (!logBox.clientHeight) return;
      state.following = logBox.scrollHeight - logBox.scrollTop - logBox.clientHeight < 32;
      $("btn-follow-logs").setAttribute("aria-pressed", String(state.following));
    });
    $("btn-follow-logs").addEventListener("click", () => {
      state.following = !state.following;
      if (state.following) logBox.scrollTop = logBox.scrollHeight;
      $("btn-follow-logs").setAttribute("aria-pressed", String(state.following));
    });
    $("btn-copy-logs").addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(logBox.textContent || "");
        toast(t("已复制当前显示的日志", "Visible log copied"), "ok");
      } catch {
        toast(t("复制失败，请选中日志后按 Ctrl+C。", "Select the log and press Ctrl+C to copy."), "error");
      }
    });

    // 结果视图按钮
    $("btn-res-open-dir").addEventListener("click", () => {
      const dir = jobDisplayDir(state.activeJobResults?.job);
      if (dir) openExplorer(dir);
    });
    if ($("btn-res-open-dir-inline")) {
      $("btn-res-open-dir-inline").addEventListener("click", () => {
        const dir = jobDisplayDir(state.activeJobResults?.job);
        if (dir) openExplorer(dir);
      });
    }
    if ($("btn-res-copy-dir")) {
      $("btn-res-copy-dir").addEventListener("click", async () => {
        const dir = jobDisplayDir(state.activeJobResults?.job);
        if (!dir) return;
        try {
          await navigator.clipboard.writeText(dir);
          toast(t("已复制结果文件夹路径", "Copied results folder path"), "ok");
        } catch {
          toast(t("无法访问剪贴板，请手动选中路径复制", "Clipboard unavailable; copy path manually"), "error");
        }
      });
    }
    if ($("btn-mon-open-dir-inline")) {
      $("btn-mon-open-dir-inline").addEventListener("click", () => {
        const job = state.jobs.find((j) => j.id === state.activeJobId);
        const dir = jobDisplayDir(job);
        if (dir) openExplorer(dir);
      });
    }
    if ($("btn-mon-copy-dir")) {
      $("btn-mon-copy-dir").addEventListener("click", async () => {
        const job = state.jobs.find((j) => j.id === state.activeJobId);
        const dir = jobDisplayDir(job);
        if (!dir) return;
        try {
          await navigator.clipboard.writeText(dir);
          toast(t("已复制结果文件夹路径", "Copied results folder path"), "ok");
        } catch {
          toast(t("无法访问剪贴板，请手动选中路径复制", "Clipboard unavailable; copy path manually"), "error");
        }
      });
    }
    $("btn-res-rerun").addEventListener("click", () => {
      if (state.activeJobResults?.job?.config) {
        const job = state.activeJobResults.job;
        const cfg = {...job.config};
        if (cfg.mode === "transgene") {
          const tg = state.transgene;
          tg.refPath = cfg.ref_path || "";
          tg.gffPath = cfg.gff_path || "";
          tg.vectorPath = cfg.vector_fasta_path || "";
          tg.customElements = Array.isArray(cfg.custom_elements)
            ? cfg.custom_elements.map((el, i) => ({
                name: el.name || `CustomSeq_${i + 1}`,
                sequence: el.sequence || "",
              }))
            : [];
          tg.useBuiltinTdnaPanel = cfg.use_builtin_tdna_panel !== false;
          tg.wtPath = cfg.wt_alignment_path || "";
          tg.wtFastqR1 = cfg.wt_fastq_r1 || "";
          tg.wtFastqR2 = cfg.wt_fastq_r2 || "";
          tg.dataType = cfg.data_type || "clean";
          tg.dedupPcr = cfg.dedup_pcr !== false;
          tg.hostMaskPadBp = cfg.host_mask_pad_bp ?? 100;
          tg.hostExcludeRatio = cfg.host_endogenous_exclude_ratio ?? 0.5;
          tg.samples = Array.isArray(cfg.samples) && cfg.samples.length
            ? cfg.samples.map((s) => ({
                name: s.name || "Line_T1_01",
                path: s.alignment_path || "",
                fastq_r1: s.fastq_r1 || "",
                fastq_r2: s.fastq_r2 || "",
              }))
            : [{ name: "Line_T1_01", path: "", fastq_r1: "", fastq_r2: "" }];
          if ($("tg-ref-path")) $("tg-ref-path").value = tg.refPath;
          if ($("tg-gff-path")) $("tg-gff-path").value = tg.gffPath;
          if ($("tg-vector-path")) $("tg-vector-path").value = tg.vectorPath;
          if ($("tg-use-builtin-panel")) $("tg-use-builtin-panel").checked = tg.useBuiltinTdnaPanel;
          if ($("tg-data-type")) $("tg-data-type").value = tg.dataType;
          if ($("tg-dedup-pcr")) $("tg-dedup-pcr").checked = tg.dedupPcr;
          if ($("tg-host-pad-bp")) $("tg-host-pad-bp").value = String(tg.hostMaskPadBp);
          if ($("tg-host-exclude-ratio")) $("tg-host-exclude-ratio").value = String(tg.hostExcludeRatio);
          syncTgDtypeButtons();
          fillSetupTransgeneFromConfig(cfg);
          const hasProTgOpts =
            (Number(cfg.threads || 0) > 0) ||
            (cfg.out_format && cfg.out_format !== "png") ||
            (cfg.dpi != null && Number(cfg.dpi) !== 300);
          if (hasProTgOpts) {
            setSetupMode("transgene");
            switchView("setup");
            toast(t("已带回转基因专业调参配置（含线程/图表格式等高级参数），修改后即可重新运行", "Loaded advanced transgene settings — adjust and rerun"), "ok");
            return;
          }
          state.express.intent = "transgene";
          state.express.genomeCompare = false;
          state.express.singleBulk = false;
          state.express.isPlus = false;
          syncExpressSingleBulkSlotUI();
          renderTgSampleRows();
          renderTgWtSlot();
          renderTgCustomSeqRows();
          syncExpressSendButton();
          switchView("home");
          toast(t("已带回转基因检测参数，修改后即可重新运行", "Loaded transgene screening settings — adjust and rerun"), "ok");
          return;
        }
        if (cfg.mode === "compare" && cfg.compare_input_mode === "two_genomes") {
          const refFa = cfg.ref_genome_path || cfg.ref_path || "";
          const qryFa = cfg.query_genome_path || "";
          state.express.intent = "compare";
          state.express.manualMode = true;
          state.express.genomeCompare = true;
          state.express.singleBulk = false;
          state.express.isPlus = false;
          state.express.genomeA = refFa ? {
            source: "local",
            name: cfg.sample1_name || refFa.split(/[\\/]/).pop() || "Genome A",
            fasta_path: refFa,
            gff_path: cfg.gff_path || null,
            size_bytes: 0,
          } : null;
          state.express.genomeB = qryFa ? {
            source: "local",
            name: cfg.sample2_name || qryFa.split(/[\\/]/).pop() || "Genome B",
            fasta_path: qryFa,
            gff_path: null,
            size_bytes: 0,
          } : null;
          state.express.genomeAGff = cfg.gff_path || null;
          state.express.genomePreset = cfg.genome_align_preset || "asm5";
          state.express.genomeMaxIndel = cfg.genome_max_indel_len || 1000;
          state.express.genomeMinMapq = cfg.genome_min_mapq ?? 20;
          state.express.genomeEngine = cfg.genome_engine || "auto";
          if ($("express-ga-name")) $("express-ga-name").value = cfg.sample1_name || "";
          if ($("express-gb-name")) $("express-gb-name").value = cfg.sample2_name || "";
          if ($("express-genome-max-indel")) $("express-genome-max-indel").value = String(state.express.genomeMaxIndel);
          if ($("express-genome-min-mapq")) $("express-genome-min-mapq").value = String(state.express.genomeMinMapq);
          if ($("express-genome-engine")) $("express-genome-engine").value = state.express.genomeEngine;
          document.querySelectorAll("#express-intent-group .mail-intent-pill").forEach((b) => {
            b.classList.toggle("active", b.dataset.expressIntent === "two_genomes");
          });
          syncExpressSingleBulkSlotUI();
          renderExpressGenomePairUI();
          syncExpressSendButton();
          switchView("home");
          toast(t("已带回双基因组对比参数，修改后即可重新运行", "Loaded two-genome comparison settings — adjust and rerun"), "ok");
          return;
        }
        if (cfg.job_type === "fastq_wsl") {
          cfg.vcf_path = job.upstream_vcf_archive_path || job.upstream_vcf_path || state.activeJobResults.upstream_vcf?.path;
          if (!cfg.vcf_path) { toast(t("未找到比对生成的 VCF，请重新选择输入文件。", "Generated VCF unavailable. Select inputs again."), "error"); return; }
          cfg.sample1_index = 0;
          cfg.sample2_index = cfg.single_bulk_vs_ref ? 0 : 1;
          if (cfg.mode === "compare" && cfg.single_bulk_vs_ref) cfg.compare_input_mode = "single_vcf_vs_ref";
        }
        fillFormFromConfig(cfg);
        switchView("setup");
        toast("已带回该任务参数，修改后即可重新运行", "ok");
      }
    });
    $("btn-copy-repro").addEventListener("click", () => {
      navigator.clipboard.writeText($("repro-cmd-box").textContent || "");
      toast("可复现命令已复制到剪贴板", "ok");
    });

    // 变异表过滤与区间联动清除
    $("impact-filter-group").addEventListener("click", (e) => {
      const btn = e.target.closest(".filter-pill");
      if (!btn) return;
      state.impactFilter = btn.dataset.impact;
      state.variantPageLimit = 100;
      state.variantPage = 1;
      document.querySelectorAll("#impact-filter-group .filter-pill").forEach((b) => {
        b.classList.toggle("active", b === btn);
      });
      renderCandidateVariantsTable();
    });
    let _varSearchTimer = null;
    $("variant-search").addEventListener("input", (e) => {
      const val = e.target.value.trim().toLowerCase();
      if (_varSearchTimer) clearTimeout(_varSearchTimer);
      _varSearchTimer = setTimeout(() => {
        state.variantSearch = val;
        state.variantPageLimit = 100;
        state.variantPage = 1;
        renderCandidateVariantsTable();
      }, 120);
    });
    $("btn-clear-region-filter").addEventListener("click", () => {
      clearRegionFilter();
    });
    $("btn-export-csv").addEventListener("click", exportFilteredVariantsCsv);

    // 引物与分子标记设计事件
    $("primer-var-select").addEventListener("change", () => {
      const idx = parseInt($("primer-var-select").value, 10);
      const vars = state.activeJobResults?.candidate_variants || [];
      if (!isNaN(idx) && vars[idx]) {
        populatePrimerInputsFromVariant(vars[idx]);
      }
    });
    $("btn-primer-pick-fasta").addEventListener("click", async () => {
      const p = await pickNativeFile("fasta", $("primer-fasta-input").value);
      if (p) $("primer-fasta-input").value = p;
    });
    $("btn-run-primer-design").addEventListener("click", runPrimerDesign);
    $("btn-primer-export-fasta").addEventListener("click", () => {
      if (state.lastPrimerResult?.context?.fasta_export) {
        navigator.clipboard.writeText(state.lastPrimerResult.context.fasta_export);
        toast("已复制带 [REF/ALT] 标记的侧翼 FASTA 序列", "ok");
      }
    });
    $("btn-primer-export-csv").addEventListener("click", exportPrimerOrderCsv);
    if ($("btn-primer-batch-export")) {
      $("btn-primer-batch-export").addEventListener("click", runBatchPrimerExport);
    }
    if ($("btn-clean-work-cache")) {
      $("btn-clean-work-cache").addEventListener("click", cleanWorkDriveCache);
    }
    if ($("btn-express-open-vcf-archive")) {
      $("btn-express-open-vcf-archive").addEventListener("click", openVcfArchiveFolder);
    }
    if ($("btn-up-open-vcf-dir")) {
      $("btn-up-open-vcf-dir").addEventListener("click", openVcfArchiveFolder);
    }
    if ($("btn-up-change-vcf-dir")) {
      $("btn-up-change-vcf-dir").addEventListener("click", changeVcfArchiveFolder);
    }
    if ($("express-vcf-name") && $("up-vcf-name")) {
      $("express-vcf-name").addEventListener("input", (e) => { $("up-vcf-name").value = e.target.value; });
      $("up-vcf-name").addEventListener("input", (e) => { $("express-vcf-name").value = e.target.value; });
    }
    let briefSearchTimer = null;
    if ($("brief-trait-chips")) {
      $("brief-trait-chips").addEventListener("click", (e) => {
        const chip = e.target.closest(".trait-chip");
        if (!chip) return;
        $("brief-trait-chips").querySelectorAll(".trait-chip").forEach((b) => b.classList.remove("active"));
        chip.classList.add("active");
        state.briefTraitFilter = chip.dataset.trait || "all";
        state.briefGenePage = 1;
        if (state.briefGeneServerPaged && state.activeJobResults?.job?.id) {
          void loadBriefGenesPage(1);
        } else {
          renderBriefGeneTableRows();
        }
      });
    }
    if ($("brief-trait-search")) {
      $("brief-trait-search").addEventListener("input", () => {
        state.briefGenePage = 1;
        if (state.briefGeneServerPaged && state.activeJobResults?.job?.id) {
          if (briefSearchTimer) clearTimeout(briefSearchTimer);
          briefSearchTimer = setTimeout(() => {
            void loadBriefGenesPage(1);
          }, 250);
        } else {
          renderBriefGeneTableRows();
        }
      });
    }
    if ($("brief-genes-pagesize")) {
      $("brief-genes-pagesize").addEventListener("change", (e) => {
        state.briefGenePageSize = Math.max(10, Math.min(200, parseInt(e.target.value, 10) || 25));
        state.briefGenePage = 1;
        if (state.briefGeneServerPaged && state.activeJobResults?.job?.id) {
          void loadBriefGenesPage(1);
        } else {
          renderBriefGeneTableRows();
        }
      });
    }
    const goBriefGenePage = (targetPage) => {
      const p = Math.max(1, Math.min(state.briefGeneTotalPages || 1, targetPage));
      if (p === state.briefGenePage) return;
      state.briefGenePage = p;
      if (state.briefGeneServerPaged && state.activeJobResults?.job?.id) {
        void loadBriefGenesPage(p);
      } else {
        renderBriefGeneTableRows();
      }
      $("brief-genes-table-wrap")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    };
    if ($("btn-brief-genes-first")) $("btn-brief-genes-first").addEventListener("click", () => goBriefGenePage(1));
    if ($("btn-brief-genes-prev")) $("btn-brief-genes-prev").addEventListener("click", () => goBriefGenePage((state.briefGenePage || 1) - 1));
    if ($("btn-brief-genes-next")) $("btn-brief-genes-next").addEventListener("click", () => goBriefGenePage((state.briefGenePage || 1) + 1));
    if ($("btn-brief-genes-last")) $("btn-brief-genes-last").addEventListener("click", () => goBriefGenePage(state.briefGeneTotalPages || 1));

    // 三轨多算法交互图鼠标悬浮十字准星
    const mmCanvas = $("mm-canvas");
    if (mmCanvas) {
      mmCanvas.addEventListener("mousemove", handleMmCanvasHover);
      mmCanvas.addEventListener("mouseleave", () => {
        $("mm-tooltip").classList.add("hidden");
        drawMultiMethodCanvas();
      });
      window.addEventListener("resize", () => {
        if ($("subtab-multimethod").classList.contains("active")) {
          drawMultiMethodCanvas();
        }
      });
    }

    // 图片灯箱与 ESC 关闭
    $("lightbox-close").addEventListener("click", closeLightbox);
    $("lightbox").addEventListener("click", (e) => {
      if (e.target === $("lightbox")) closeLightbox();
    });
    document.addEventListener("click", (e) => {
      document.querySelectorAll("details.demo-dropdown[open]").forEach((d) => {
        if (!d.contains(e.target)) d.open = false;
      });
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !$("first-guide").open) {
        closeLightbox();
        closeHistoryDrawer();
        closeGenomeModal();
        closePhenoKbModal();
        closeHardwareModal();
        closeLegalModal();
      }
    });
  }

  function getSelectedMode() {
    const checked = document.querySelector('input[name="analysis-mode"]:checked');
    return checked ? checked.value : "mutmap";
  }

  function setSelectedMode(mode) {
    const m = mode === "mutmap_plus" ? "mutmap_plus" : (mode === "mutmap_single" ? "mutmap_single" : "mutmap");
    const radio = document.querySelector(`input[name="analysis-mode"][value="${m}"]`);
    if (radio) radio.checked = true;
    syncModeUI();
  }

  function syncModeUI() {
    const mode = getSelectedMode();
    const isSingle = mode === "mutmap_single";
    document.querySelectorAll(".mode-card[data-mode]").forEach((card) => {
      card.classList.toggle("selected", card.dataset.mode === mode);
    });
    $("row-n-wt-bulk").classList.toggle("hidden", mode !== "mutmap_plus");
    if ($("row-vcf-ems-only")) $("row-vcf-ems-only").classList.toggle("hidden", !isSingle);
    if ($("vcf-sample1-col")) $("vcf-sample1-col").classList.toggle("hidden", isSingle);
    if ($("vcf-swap-col")) $("vcf-swap-col").classList.toggle("hidden", isSingle);
    if (mode === "mutmap_plus") {
      $("label-sample1").textContent = t("野生型混池（WT Bulk）", "Wild-Type Bulk (WT Bulk)");
      $("label-sample2").textContent = t("突变体混池（Mutant Bulk）", "Mutant Bulk");
    } else if (isSingle) {
      $("label-sample2").textContent = t("突变体混池（对比参考基因组虚拟 0/0 亲本）", "Mutant Bulk (vs. Virtual 0/0 Ref Parent)");
    } else {
      $("label-sample1").textContent = t("野生型亲本（Cultivar）", "Wild-Type Parent (Cultivar)");
      $("label-sample2").textContent = t("突变体混池（Mutant Bulk）", "Mutant Bulk");
    }
    updateReadinessChecklist();
  }

  function applyPreset(presetKey) {
    document.querySelectorAll(".preset-chip").forEach((c) => {
      c.classList.toggle("active", c.dataset.preset === presetKey);
    });
    if (presetKey === "auto") {
      $("chk-auto-params").checked = true;
      $("chk-include-indel").checked = false;
      $("input-min-depth").value = "auto";
      $("input-max-depth").value = "auto";
      $("input-window").value = "auto";
      $("input-step").value = "auto";
      $("input-min-contig-len").value = "auto";
      $("select-null-method").value = "exact";
      toast("已切换为智能自动调参预设", "ok");
    } else if (presetKey === "indel") {
      $("chk-auto-params").checked = true;
      $("chk-include-indel").checked = true;
      $("input-min-depth").value = "auto";
      $("input-max-depth").value = "auto";
      $("input-window").value = "auto";
      $("input-step").value = "auto";
      $("select-null-method").value = "exact";
      toast("已开启 SNP + INDEL 联合定位预设", "ok");
    } else if (presetKey === "classic") {
      $("chk-auto-params").checked = false;
      $("chk-include-indel").checked = false;
      $("input-min-depth").value = "8";
      $("input-max-depth").value = "250";
      $("input-window").value = "2000";
      $("input-step").value = "100";
      $("input-min-contig-len").value = "0";
      $("advanced-details").open = true;
      toast("已切换为经典水稻固定滑窗参数（2Mb / 100kb）", "ok");
    }
    updateReadinessChecklist();
  }

  function resetForm(silent = false) {
    state.currentInspect = null;
    $("input-vcf").value = "";
    $("input-ref").value = "";
    $("input-gff").value = "";
    if ($("input-gff")) $("input-gff").dataset.autoMatched = "false";
    $("input-job-name").value = "";
    $("input-n-bulk").value = "20";
    $("input-n-wt-bulk").value = "20";
    $("input-chroms").value = "";
    if ($("chk-vcf-ems-only")) $("chk-vcf-ems-only").checked = false;
    if ($("chk-include-indel")) $("chk-include-indel").checked = false;
    if ($("chk-igv")) $("chk-igv").checked = false;
    if ($("chk-html-report")) $("chk-html-report").checked = true;
    $("vcf-inspect-box").classList.add("hidden");
    $("vcf-inspect-box").innerHTML = "";
    $("sample-mapper").classList.add("hidden");
    if ($("select-sample1")) $("select-sample1").innerHTML = "";
    if ($("select-sample2")) $("select-sample2").innerHTML = "";
    $("annotation-details").open = false;
    $("advanced-details").open = false;
    setSelectedMode("mutmap");
    applyPreset("auto");
    syncAnnotationHint();
    updateReadinessChecklist();
    if (silent !== true) toast("已重置全部输入与参数", "info");
  }

  function syncAnnotationHint() {
    const gff = $("input-gff").value.trim();
    const ref = $("input-ref").value.trim();
    const hint = $("ann-summary-hint");
    if (hint) {
      const base = (p) => p.split(/[\\/]/).pop();
      if (gff && ref) {
        hint.textContent = `已配置 · ${base(gff)} + ${base(ref)}`;
        hint.style.color = "#166534";
      } else if (gff && !ref) {
        hint.textContent = `已选 ${base(gff)} · 还需指定参考基因组 FASTA`;
        hint.style.color = "#b45309";
      } else if (ref) {
        hint.textContent = `已选参考基因组 ${base(ref)} · 未选 GFF3`;
        hint.style.color = "";
      } else {
        hint.textContent = "未配置 · 请同时指定参考基因组 FASTA 与 GFF3 注释";
        hint.style.color = "";
      }
    }
    updateReadinessChecklist();
  }

  function clearAutoMatchedAnnotation(gffInputId) {
    const el = $(gffInputId);
    if (el && el.dataset.autoMatched === "true") {
      el.value = "";
      el.dataset.autoMatched = "false";
    }
  }

  function markAnnotationManual(gffInputId) {
    const el = $(gffInputId);
    if (el) el.dataset.autoMatched = "false";
  }

  async function autoMountGenomeAAnnotation(fp) {
    if (!fp) return;
    try {
      const g = await apiFetch("/api/reference/guess-annotation", {
        method: "POST",
        body: JSON.stringify({ fasta_path: fp }),
      });
      if (!state.express.genomeA || state.express.genomeA.fasta_path !== fp) return;
      if (g?.matched && g.gff_path) {
        state.express.genomeAGff = g.gff_path;
        state.express.genomeAGffAuto = true;
        state.express.genomeA.gff_path = g.gff_path;
        const gffName = g.gff_name || g.gff_path.split(/[\\/]/).pop();
        toast(t(`已随基准基因组 A 自动导入注释：${gffName}`, `Auto-imported Genome A annotation: ${gffName}`), "ok");
      } else {
        state.express.genomeAGffAuto = false;
      }
      renderExpressGenomePairUI();
      renderExpressChecklist();
      syncExpressSendButton();
    } catch {}
  }

  async function autoMountSiblingAnnotation(fastaPath, gffInputId, refreshCallback) {
    const fasta = String(fastaPath || "").trim();
    const gffEl = $(gffInputId);
    if (!fasta || !gffEl) return null;

    // 不覆盖用户手动指定的注释；仅允许替换上一次自动关联的注释。
    if (gffEl.value.trim() && gffEl.dataset.autoMatched !== "true") {
      return { matched: false, preserved_manual: true };
    }
    if (gffEl.dataset.autoMatched === "true") gffEl.value = "";
    gffEl.dataset.autoMatched = "false";

    try {
      const result = await apiFetch("/api/reference/guess-annotation", {
        method: "POST",
        body: JSON.stringify({ fasta_path: fasta }),
      });
      if (result?.matched && result.gff_path) {
        gffEl.value = result.gff_path;
        gffEl.dataset.autoMatched = "true";
        if (typeof refreshCallback === "function") refreshCallback();
        const name = result.gff_name || result.gff_path.split(/[\\/]/).pop();
        toast(t(`已自动关联同目录 GFF3/GTF 注释：${name}`, `Automatically matched sibling annotation: ${name}`), "ok");
      } else if (result?.suggested_path || result?.ambiguous) {
        const reason = result.reason || "发现可能的注释文件，请核对组装版本。";
        toast(t(reason, "Possible annotation files found; please verify the assembly before selecting."), "info");
      } else if (typeof refreshCallback === "function") {
        refreshCallback();
      }
      return result;
    } catch (err) {
      console.warn("Sibling annotation detection failed:", err);
      return null;
    }
  }

  function updateReadinessChecklist() {
    const setItem = (id, cls, icon, text) => {
      const el = $(id);
      if (!el) return;
      el.className = cls;
      el.innerHTML = `<span>${icon}</span> ${escapeHtml(text)}`;
    };

    const mode = getSelectedMode();
    const isSingle = mode === "mutmap_single";
    const vcf = $("input-vcf").value.trim();
    const inspectOk = state.currentInspect && (isSingle ? state.currentInspect.can_run_single_bulk : state.currentInspect.can_run);
    if (!vcf) {
      setItem("chk-ready-vcf", "pending", "○", t("选择本地 VCF 文件", "Select local VCF file"));
    } else if (inspectOk) {
      setItem("chk-ready-vcf", "ok", "✓", t(`VCF 体检通过 (${state.currentInspect.samples.length} 样本)`, `VCF valid (${state.currentInspect.samples.length} samples)`));
    } else if (state.currentInspect && !inspectOk) {
      setItem("chk-ready-vcf", "error", "✕", t("VCF 格式体检未通过", "VCF inspection failed"));
    } else {
      setItem("chk-ready-vcf", "warn", "!", t("已填路径，建议点击体检", "Path filled — click Inspect"));
    }

    const s1 = $("select-sample1").value;
    const s2 = $("select-sample2").value;
    if (isSingle && state.currentInspect && state.currentInspect.samples.length >= 1) {
      setItem("chk-ready-samples", "ok", "✓", t("单混池 vs 参考基因组虚拟亲本已就绪", "Single-bulk vs. virtual ref parent ready"));
    } else if (state.currentInspect && state.currentInspect.samples.length >= 2) {
      if (s1 !== s2) {
        setItem("chk-ready-samples", "ok", "✓", t("两列样本映射已就绪", "Two sample columns mapped"));
      } else {
        setItem("chk-ready-samples", "error", "✕", t("两列样本不能相同", "Sample columns must differ"));
      }
    } else {
      setItem("chk-ready-samples", "pending", "○", t("等待确认样本映射", "Awaiting sample mapping"));
    }

    const gff = $("input-gff").value.trim();
    const ref = $("input-ref").value.trim();
    if (gff && ref) {
      setItem("chk-ready-ann", "ok", "✓", t("参考基因组 FASTA 与 GFF3 注释已配齐", "Reference FASTA & GFF3 ready"));
    } else if (gff && !ref) {
      setItem("chk-ready-ann", "error", "✕", t("缺少参考基因组 FASTA（必填）", "Missing Reference FASTA (required)"));
    } else if (ref && !gff) {
      setItem("chk-ready-ann", "error", "✕", t("缺少基因注释 GFF3/GTF（必填）", "Missing GFF3/GTF annotation (required)"));
    } else {
      setItem("chk-ready-ann", "pending", "○", t("需同时指定参考基因组 FASTA 与 GFF3 注释", "Select both Reference FASTA and GFF3"));
    }
  }

  async function pickNativeFile(kind, hintPath = "") {
    let initialDir = null;
    if (hintPath && hintPath.includes("\\")) {
      initialDir = hintPath.substring(0, hintPath.lastIndexOf("\\"));
    }
    document.body.classList.add("dialog-busy");
    try {
      const res = await apiFetch("/api/dialog/open", {
        method: "POST",
        body: JSON.stringify({ kind, initial_dir: initialDir, language: i18n.getLang() }),
      });
      return res.path || null;
    } catch (err) {
      toast(`调用系统文件弹窗失败：${err.message}`, "error");
      return null;
    } finally {
      document.body.classList.remove("dialog-busy");
    }
  }

  async function pickNativeMultiFiles(title) {
    document.body.classList.add("dialog-busy");
    try {
      const res = await apiFetch("/api/dialog/open-multi", {
        method: "POST",
        body: JSON.stringify({
          initial_dir: null,
          language: i18n.getLang(),
          title,
        }),
      });
      return res.paths || [];
    } catch (err) {
      toast(`打开文件选择框失败：${err.message}`, "error");
      return [];
    } finally {
      document.body.classList.remove("dialog-busy");
    }
  }

  async function openExplorer(path) {
    try {
      await apiFetch("/api/explorer/open", {
        method: "POST",
        body: JSON.stringify({ path }),
      });
    } catch (err) {
      toast(err.message, "error");
    }
  }

  /* ==================== 官方示例一键填充 ==================== */
  async function loadDemo(modeKey) {
    try {
      const data = await apiFetch("/api/demo");
      const demo = data.demos?.[modeKey];
      if (!demo) throw new Error("未找到示例数据配置");
      switchView("setup");
      await fillFormFromConfig({
        name: demo.name,
        mode: demo.mode,
        vcf_path: demo.vcf_path,
        ref_path: demo.ref_path,
        gff_path: demo.gff_path,
        n_bulk: demo.n_bulk,
        n_wt_bulk: demo.n_wt_bulk || 20,
        sample1_index: demo.sample1_index,
        sample2_index: demo.sample2_index,
        include_indel: demo.include_indel,
        auto_params: true,
        window: "auto",
        step: "auto",
        min_depth: "auto",
        max_depth: "auto",
        min_contig_len: "auto",
        html_report: true,
      });
      toast("已填充官方示例数据并通过体检，点击“开始运行分析”即可体验", "ok");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function fillFormFromConfig(cfg) {
    if (cfg.mode === "compare") {
      await fillCompareFormFromConfig(cfg);
      return;
    }
    setSetupMode("vcf");
    setSelectedMode(cfg.single_bulk_vs_ref ? "mutmap_single" : cfg.mode);
    $("chk-vcf-ems-only").checked = Boolean(cfg.ems_only);

    $("input-vcf").value = cfg.vcf_path || "";
    $("input-ref").value = cfg.ref_path || "";
    $("input-gff").value = cfg.gff_path || "";
    presetName("input-job-name", cfg.name || "");
    $("input-n-bulk").value = cfg.n_bulk ?? 20;
    $("input-n-wt-bulk").value = cfg.n_wt_bulk ?? 20;
    $("chk-include-indel").checked = Boolean(cfg.include_indel);
    $("chk-auto-params").checked = cfg.auto_params !== false;
    $("input-min-depth").value = cfg.min_depth ?? "auto";
    $("input-max-depth").value = cfg.max_depth ?? "auto";
    $("input-window").value = cfg.window ?? "auto";
    $("input-step").value = cfg.step ?? "auto";
    $("input-min-contig-len").value = cfg.min_contig_len ?? "auto";
    $("input-min-snpindex").value = cfg.min_snpindex ?? 0.3;
    $("input-strand-bias").value = cfg.strand_bias ?? 7;
    $("select-null-method").value = cfg.null_method || "exact";
    $("input-n-rep").value = cfg.n_rep ?? 5000;
    $("input-seed").value = cfg.seed ?? 42;
    $("select-format").value = cfg.out_format || "png";
    $("input-dpi").value = cfg.dpi ?? 300;
    $("input-max-contigs").value = cfg.max_contigs ?? 50;
    $("input-chroms").value = cfg.chroms || "";
    $("input-line-colors").value = cfg.line_colors || "#007AFF,#FF9500,#FF3B30";
    $("input-dot-color").value = cfg.dot_color || "#8E9AAF";
    $("chk-html-report").checked = cfg.html_report !== false;
    $("chk-igv").checked = Boolean(cfg.igv);
    if ($("chk-multi-method")) {
      $("chk-multi-method").checked = cfg.multi_method !== false;
    }

    syncAnnotationHint();
    if (cfg.gff_path || cfg.ref_path) {
      $("annotation-details").open = true;
    }

    if (cfg.vcf_path) {
      await runVcfInspect(cfg.vcf_path, cfg.sample1_index, cfg.sample2_index);
    }
    updateReadinessChecklist();
  }

  /* ==================== VCF 智能体检 ==================== */
  async function runVcfInspect(vcfPath, presetS1 = null, presetS2 = null) {
    const token = state.pageRequests.vcf = {};
    state.currentInspect = null;
    const box = $("vcf-inspect-box");
    box.classList.remove("hidden");
    $("vcf-meta-bar").innerHTML = `<span class="meta-pill">正在体检解析 VCF 表头与样本列…</span>`;
    $("vcf-checks-list").innerHTML = "";
    $("sample-mapper").classList.add("hidden");

    try {
      const info = await apiFetch("/api/vcf/inspect", {
        method: "POST",
        body: JSON.stringify({ path: vcfPath }),
      });
      if (state.pageRequests.vcf !== token || $("input-vcf").value.trim() !== vcfPath) return;
      state.currentInspect = info;

      $("vcf-meta-bar").innerHTML = `
        <span class="meta-pill">大小：<strong>${escapeHtml(formatBytes(info.file_size_bytes))}</strong></span>
        <span class="meta-pill">样本列：<strong>${info.samples.length}</strong></span>
        <span class="meta-pill">Contig：<strong>${info.n_contigs}</strong></span>
        <span class="meta-pill">GT/AD：<strong>${info.has_gt && info.has_ad ? "完整" : "缺失"}</strong></span>
        <span class="meta-pill">链偏好：<strong>${info.has_adf_adr ? "支持" : "无"}</strong></span>
      `;

      const icons = { ok: "✓", warn: "!", error: "✕" };
      $("vcf-checks-list").innerHTML = (info.checks || [])
        .map(
          (c) => `
          <div class="check-row ${escapeHtml(c.level)}">
            <span class="check-icon">${icons[c.level] || "•"}</span>
            <div><strong>${escapeHtml(c.title)}</strong> — ${escapeHtml(c.detail)}</div>
          </div>`
        )
        .join("");

      if (info.samples && info.samples.length >= 1) {
        const s1El = $("select-sample1");
        const s2El = $("select-sample2");
        const optsHtml = info.samples
          .map((s) => {
            const dpTxt = s.preview_median_depth != null ? ` (抽检中位深度 ~${s.preview_median_depth}×)` : "";
            return `<option value="${s.index}">[${s.index + 1}] ${escapeHtml(s.name)}${dpTxt}</option>`;
          })
          .join("");
        s1El.innerHTML = optsHtml;
        s2El.innerHTML = optsHtml;
        if (info.samples.length === 1) {
          s1El.value = "0";
          s2El.value = "0";
          setSelectedMode("mutmap_single");
        } else {
          s1El.value = String(presetS1 != null ? presetS1 : info.default_sample1_index);
          s2El.value = String(presetS2 != null ? presetS2 : info.default_sample2_index);
        }
        $("sample-mapper").classList.remove("hidden");
        syncModeUI();
      }
    } catch (err) {
      if (state.pageRequests.vcf !== token || $("input-vcf").value.trim() !== vcfPath) return;
      state.currentInspect = null;
      $("vcf-meta-bar").innerHTML = "";
      $("vcf-checks-list").innerHTML = `
        <div class="check-row error">
          <span class="check-icon">✕</span>
          <div><strong>VCF 体检失败</strong> — ${escapeHtml(err.message)}</div>
        </div>`;
    }
    updateReadinessChecklist();
  }

  /* ==================== 创建与提交任务 ==================== */
  function validBulkSizes(prefix, mode) {
    if (mode === "compare") return true;
    for (const name of mode === "mutmap_plus" ? ["n-bulk","n-wt-bulk"] : ["n-bulk"]) {
      const input = $(prefix + "-" + name);
      if (!input.value || !input.checkValidity()) {
        input.closest("details")?.setAttribute("open", "");
        input.focus();
        toast(t("混池株数请输入 1 至 5000 的整数", "Enter an integer between 1 and 5000 for each bulk"), "error");
        return false;
      }
    }
    return true;
  }

  async function startJob() {
    const vcfPath = $("input-vcf").value.trim();
    if (!vcfPath) {
      toast("请先选择输入 VCF 文件", "error");
      return;
    }

    const gffPath = $("input-gff").value.trim();
    const refPath = $("input-ref").value.trim();
    if (!refPath || !gffPath) {
      toast(
        !refPath && !gffPath
          ? t("请先同时选择参考基因组 FASTA 和基因注释 GFF3/GTF 文件（缺一不可）", "Select both Reference FASTA and GFF3/GTF annotation first")
          : !refPath
            ? t("缺少参考基因组 FASTA 文件，补齐后才能启动分析", "Reference FASTA is required before starting")
            : t("缺少基因注释 GFF3/GTF 文件，补齐后才能启动分析", "GFF3/GTF annotation is required before starting"),
        "error"
      );
      if ($("annotation-details")) $("annotation-details").open = true;
      return;
    }

    if (!state.currentInspect) {
      await runVcfInspect(vcfPath);
      if (state.currentInspect) toast(t("已读取文件，请核对样本列后再启动。", "Check sample assignments before starting."), "info");
      return;
    }
    const rawMode = getSelectedMode();
    const isSingleBulk = rawMode === "mutmap_single";
    const mode = isSingleBulk ? "mutmap" : rawMode;
    if (!(isSingleBulk ? state.currentInspect.can_run_single_bulk : state.currentInspect.can_run)) {
      toast(t("请先处理 VCF 体检中的错误。", "Resolve the VCF errors first."),"error");
      return;
    }
    if (!validBulkSizes("input", mode)) return;
    const s1Idx = parseIntSafe($("select-sample1").value, 0);
    const s2Idx = parseIntSafe($("select-sample2").value, isSingleBulk ? 0 : 1);
    if (!isSingleBulk && s1Idx === s2Idx) {
      toast(t("亲本/野生型池与突变体池不能选择同一个样本列", "WT and Mutant Bulk cannot select the same column"), "error");
      return;
    }

    const samples = state.currentInspect?.samples || [];
    const payload = {
      name: $("input-job-name").value.trim(),
      vcf_path: vcfPath,
      mode,
      single_bulk_vs_ref: isSingleBulk,
      ems_only: isSingleBulk ? Boolean($("chk-vcf-ems-only")?.checked) : false,
      sample1_index: isSingleBulk ? s2Idx : s1Idx,
      sample2_index: s2Idx,
      sample1_name: isSingleBulk ? "REF_PARENT" : (samples[s1Idx]?.name || null),
      sample2_name: samples[s2Idx]?.name || null,
      ref_path: refPath || null,
      gff_path: gffPath || null,
      n_bulk: parseIntSafe($("input-n-bulk").value, 20),
      n_wt_bulk: mode === "mutmap_plus" ? parseIntSafe($("input-n-wt-bulk").value, 20) : null,
      auto_params: $("chk-auto-params").checked,
      window: $("input-window").value.trim() || "auto",
      step: $("input-step").value.trim() || "auto",
      min_depth: $("input-min-depth").value.trim() || "auto",
      max_depth: $("input-max-depth").value.trim() || "auto",
      min_contig_len: $("input-min-contig-len").value.trim() || "auto",
      min_snpindex: parseFloatSafe($("input-min-snpindex").value, 0.3),
      strand_bias: parseIntSafe($("input-strand-bias").value, 7),
      null_method: $("select-null-method").value,
      n_rep: parseIntSafe($("input-n-rep").value, 5000),
      seed: parseIntSafe($("input-seed").value, 42),
      include_indel: $("chk-include-indel").checked,
      chroms: $("input-chroms").value.trim() || null,
      max_contigs: parseIntSafe($("input-max-contigs").value, 50),
      out_format: $("select-format").value,
      dpi: parseIntSafe($("input-dpi").value, 300),
      line_colors: $("input-line-colors").value.trim() || "#007AFF,#FF9500,#FF3B30",
      dot_color: $("input-dot-color").value.trim() || "#8E9AAF",
      igv: $("chk-igv").checked,
      html_report: $("chk-html-report").checked,
      multi_method: $("chk-multi-method") ? $("chk-multi-method").checked : true,
    };

    const btn = $("btn-start-job");
    btn.disabled = true;
    try {
      const res = await apiFetch("/api/jobs", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      resetForm(true);
      await refreshJobList();
      toastJobSubmitted(res.job, "任务已启动，正在实时监控进度…");
      selectJob(res.job.id, true);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  }

  /* ==================== 历史记录与首页实时统计 ==================== */
  async function refreshJobList(opts = {}) {
    try {
      const seq = ++state.listSeq;
      const url = opts && opts.rescan ? "/api/jobs?rescan=true" : "/api/jobs";
      const data = await apiFetch(url, { timeoutMs: 25000 });
      if (seq !== state.listSeq) return;
      state._jobsLoadedOnce = true;
      state._jobsLoadError = "";
      const recoveredCnt = Number(data.recovered_count || 0);
      const prevStatusMap = state.prevJobStatusById || Object.create(null);
      const nextJobs = data.jobs || [];
      const newlyCompleted = [];
      for (const j of nextJobs) {
        const prevSt = prevStatusMap[j.id];
        if (j.status === "completed" && (prevSt === "running" || prevSt === "queued")) {
          newlyCompleted.push(j);
        }
      }
      state.jobs = nextJobs;
      const nextStatusMap = Object.create(null);
      for (const j of nextJobs) nextStatusMap[j.id] = j.status;
      state.prevJobStatusById = nextStatusMap;
      if (data.stages && data.stages.length) state.stages = data.stages;
      renderJobList();
      renderHomeDashboard();
      if (recoveredCnt > 0) {
        toast(
          t(
            `已自动发现并恢复 ${recoveredCnt} 条历史分析结果`,
            `Auto-discovered and restored ${recoveredCnt} historical result(s)`
          ),
          "ok"
        );
      }
      const inMonitor = Boolean($("view-monitor")?.classList.contains("active"));
      if (newlyCompleted.length) {
        if (inMonitor) {
          const finished = newlyCompleted[0];
          const compKey = `${finished.id}:${finished.finished_at || finished.resume_count || 0}`;
          if (!state.autoOpenedCompletedKeys.has(compKey)) {
            state.autoOpenedCompletedKeys.add(compKey);
            if (finished.id === state.activeJobId) {
              void openJobResults(finished.id, true);
            } else {
              void selectJob(finished.id, false);
            }
            return;
          }
        } else {
          for (const finished of newlyCompleted) {
            const compKey = `${finished.id}:${finished.finished_at || finished.resume_count || 0}`;
            if (state.autoOpenedCompletedKeys.has(compKey)) continue;
            state.autoOpenedCompletedKeys.add(compKey);
            notifyJobCompleted(finished);
          }
        }
      }
      const activeJob = state.activeJobId ? state.jobs.find((j) => j.id === state.activeJobId) : null;
      if (activeJob && inMonitor) {
        const prev = state.liveJob;
        const wasTerminal = prev && !["queued", "running"].includes(prev.status);
        const nowActive = ["queued", "running"].includes(activeJob.status);
        const restarted = Number(activeJob.resume_count || 0) > Number(prev?.resume_count || 0);
        if ((wasTerminal && nowActive) || restarted) {
          void selectJob(activeJob.id, true);
        } else if (!prev || prev.status !== activeJob.status) {
          updateMonitorUI(activeJob);
        }
      }
    } catch (err) {
      console.error(err);
      state._jobsLoadError = err?.message || t("后台服务暂未响应", "Backend did not respond");
      if (!state.jobs.length) {
        renderJobList();
        renderHomeDashboard();
      }
    }
  }

  function renderHomeDashboard() {
    const completed = state.jobs.filter((j) => j.status === "completed");
    const totalRegions = completed.reduce((acc, j) => acc + (j.n_candidate_regions || 0), 0);
    const totalHigh = completed.reduce((acc, j) => acc + (j.n_high_impact || 0), 0);

    $("home-stat-jobs").textContent = String(state.jobs.length);
    $("home-stat-regions").textContent = String(totalRegions);
    $("home-stat-high").textContent = String(totalHigh);

    if (completed.length > 0) {
      $("card-latest-desc").textContent = t(
        `最近已完成：${completed[0].name}`,
        `Latest completed run · ${completed[0].name}`
      );
    } else {
      $("card-latest-desc").textContent = t(
        "直达最近一次完成的交互式 SNPindexViewer 图谱与候选基因表",
        "Open the latest interactive SNPindexViewer plot and candidate gene table"
      );
    }

    const recentEl = $("home-recent-jobs");
    if (!state.jobs.length) {
      if (state._jobsLoadError) {
        recentEl.innerHTML = `<div class="empty-hint" style="display:flex;align-items:center;justify-content:center;gap:8px;flex-wrap:wrap;"><span>⚠️ ${escapeHtml(
          t(`加载历史记录失败：${state._jobsLoadError}`, `Failed to load runs: ${state._jobsLoadError}`)
        )}</span><button type="button" id="btn-home-jobs-retry" class="btn btn-secondary btn-xs">${escapeHtml(t("重试", "Retry"))}</button></div>`;
        $("btn-home-jobs-retry")?.addEventListener("click", () => { void refreshJobList(); });
      } else {
        recentEl.innerHTML = `<div class="empty-hint">${escapeHtml(
          t("暂无历史任务，可点击右上角「试用内置示例」快速体验。", "No runs yet. Click 'Try Demo' in the top right to start.")
        )}</div>`;
      }
      return;
    }

    recentEl.innerHTML = state.jobs
      .slice(0, 4)
      .map((j) => {
        const modeTxt =
          j.mode === "transgene"
            ? t("转基因检测", "Transgene Audit")
            : j.mode === "compare"
              ? t("材料对比", "Sample comparison")
              : j.mode === "mutmap_plus"
                ? "MutMap+"
                : "MutMap";
        const tags = [];
        if (j.n_variants_kept != null) {
          tags.push(
            `<span class="mini-tag">${
              j.mode === "compare" ? t("差异位点", "Diff Sites") : t("变异", "Variants")
            } ${j.n_variants_kept.toLocaleString()}</span>`
          );
        }
        if (j.mode === "compare" && j.n_mutated_genes != null) {
          tags.push(`<span class="mini-tag">${t("突变基因", "Genes with variants")} ${j.n_mutated_genes.toLocaleString()}</span>`);
        } else if (j.n_candidate_regions != null) {
          tags.push(`<span class="mini-tag">${t("候选区", "Regions")} ${j.n_candidate_regions}</span>`);
        }
        if (j.n_high_impact) tags.push(`<span class="mini-tag high">HIGH ${j.n_high_impact}</span>`);
        return `
          <div class="recent-job-row" data-job-id="${escapeHtml(j.id)}">
            <div style="min-width:0;flex:1;">
              <div style="display:flex;align-items:center;gap:8px;">
                <span class="status-dot ${escapeHtml(j.status)}"></span>
                <strong style="font-size:13.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(j.name)}</strong>
              </div>
              <div style="margin-top:4px;display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:12px;" class="muted">
                <span>${modeTxt}</span>
                <span>·</span>
                <span>${escapeHtml(j.created_at || "")}</span>
                ${tags.join("")}
              </div>
            </div>
            <span class="btn btn-tinted btn-sm">${t("查看 →", "Open →")}</span>
          </div>`;
      })
      .join("");

    recentEl.querySelectorAll(".recent-job-row").forEach((row) => {
      row.addEventListener("click", () => selectJob(row.dataset.jobId, false));
    });
  }

  function getActiveQueueOrdered() {
    const running = state.jobs
      .filter(j => j.status === "running")
      .sort((a, b) => String(a.started_at || a.created_at || "").localeCompare(String(b.started_at || b.created_at || "")));
    const queued = state.jobs
      .filter(j => j.status === "queued")
      .sort((a, b) => String(a.created_at || "").localeCompare(String(b.created_at || "")));
    const recent = state.jobs
      .filter(j => !["running", "queued"].includes(j.status))
      .slice(0, 6);
    return { running, queued, active: [...running, ...queued], recent };
  }

  function fmtShortDuration(sec) {
    if (sec == null) return "";
    const s = Math.max(0, Math.round(Number(sec || 0)));
    if (s < 60) return t(`${s}秒`, `${s}s`);
    if (s < 3600) return t(`${Math.floor(s / 60)}分`, `${Math.floor(s / 60)}m`);
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    return t(`${h}小时${m}分`, `${h}h ${m}m`);
  }

  function syncMonitorQueuePolling() {
    const inMonitor = Boolean($("view-monitor")?.classList.contains("active"));
    const hasActive = state.jobs.some(j => j.status === "running" || j.status === "queued");
    const desiredMs = hasActive ? (inMonitor ? 6000 : 10000) : 0;
    if (desiredMs > 0) {
      if (state.monitorQueueTimer && state.monitorQueueIntervalMs === desiredMs) return;
      if (state.monitorQueueTimer) {
        clearInterval(state.monitorQueueTimer);
        state.monitorQueueTimer = null;
      }
      state.monitorQueueIntervalMs = desiredMs;
      state.monitorQueueTimer = setInterval(() => {
        if (!document.hidden) void refreshJobList();
      }, desiredMs);
    } else if (state.monitorQueueTimer) {
      clearInterval(state.monitorQueueTimer);
      state.monitorQueueTimer = null;
      state.monitorQueueIntervalMs = 0;
    }
  }

  function toastJobSubmitted(job, fallbackRunningMsg) {
    if (job && job.status === "queued") {
      const { running, queued } = getActiveQueueOrdered();
      const idx = queued.findIndex(item => item.id === job.id);
      const pos = idx >= 0 ? idx + 1 : Math.max(1, queued.length);
      if (running.length) {
        toast(
          t(
            `已加入分析队列（排队第 ${pos} 位）：「${running[0].name}」仍在正常运行，完成后将自动开始！`,
            `Added to analysis queue (#${pos}): "${running[0].name}" is still running and will start this job automatically once finished.`
          ),
          "ok"
        );
      } else {
        toast(
          t(`已加入分析队列（排队第 ${pos} 位），即将自动开始…`, `Added to analysis queue (#${pos}), starting soon…`),
          "ok"
        );
      }
      return;
    }
    toast(fallbackRunningMsg, "ok");
  }

  function renderMonitorQueue(force = false) {
    const { running, queued, active } = getActiveQueueOrdered();
    const failedJobs = (state.jobs || []).filter(j => j.status === "failed");
    const cancelledJobs = (state.jobs || []).filter(j => j.status === "cancelled");
    const attention = [...failedJobs, ...cancelledJobs];
    const navPill = $("monitor-active-pill");
    if (navPill) {
      if (active.length > 0) {
        navPill.textContent = String(active.length);
        navPill.classList.remove("hidden", "is-failed");
        navPill.title = failedJobs.length
          ? t(`进行中/排队 ${active.length}，另有 ${failedJobs.length} 个失败待查看`, `${active.length} active/queued, ${failedJobs.length} failed`)
          : t(`进行中或排队 ${active.length} 个任务`, `${active.length} active or queued job(s)`);
      } else if (failedJobs.length > 0) {
        navPill.textContent = String(failedJobs.length);
        navPill.classList.remove("hidden");
        navPill.classList.add("is-failed");
        navPill.title = t(`${failedJobs.length} 个失败任务待查看（可看日志、断点续跑或删除）`, `${failedJobs.length} failed run(s) need attention`);
      } else {
        navPill.textContent = "0";
        navPill.classList.add("hidden");
        navPill.classList.remove("is-failed");
        navPill.title = "";
      }
    }
    const panel = $("monitor-queue-panel");
    if (!panel) return;

    const key = JSON.stringify([
      isEn(),
      state.activeJobId,
      active.map(j => [j.id, j.status, j.progress, j.stage_label, j.elapsed_sec, j.eta_sec, j.started_at, j.created_at, j.warning_count]),
      attention.map(j => [j.id, j.status, j.failed_stage_label, j.stage_label, j.started_at, j.created_at, j.duration_sec]),
    ]);
    if (!force && state.monitorQueueKey === key) {
      syncMonitorQueuePolling();
      return;
    }
    state.monitorQueueKey = key;

    if ($("mq-title")) $("mq-title").textContent = t("分析队列", "Analysis Queue");
    if ($("btn-mq-refresh")) {
      $("btn-mq-refresh").textContent = t("刷新", "Refresh");
      $("btn-mq-refresh").title = t("刷新队列状态", "Refresh queue status");
    }
    if ($("btn-mq-new")) $("btn-mq-new").textContent = t("+ 新建", "+ New");
    if ($("btn-mq-open-history")) $("btn-mq-open-history").textContent = t("查看全部历史记录 →", "All history →");

    const badge = $("mq-summary-badge");
    if (badge) {
      if (running.length && queued.length) {
        badge.textContent = t(`运行 ${running.length} · 排队 ${queued.length}`, `${running.length} running · ${queued.length} queued`);
        badge.className = "badge running";
      } else if (running.length) {
        badge.textContent = t(`运行中 ${running.length}`, `${running.length} running`);
        badge.className = "badge running";
      } else if (queued.length) {
        badge.textContent = t(`排队中 ${queued.length}`, `${queued.length} queued`);
        badge.className = "badge warning";
      } else if (failedJobs.length) {
        badge.textContent = t(`失败 ${failedJobs.length}`, `${failedJobs.length} failed`);
        badge.className = "badge failed";
      } else if (cancelledJobs.length) {
        badge.textContent = t(`已终止 ${cancelledJobs.length}`, `${cancelledJobs.length} stopped`);
        badge.className = "badge";
      } else {
        badge.textContent = t("空闲", "Idle");
        badge.className = "badge";
      }
    }

    const modeName = (j) => {
      const m = j?.mode;
      if (m === "transgene") return t("转基因检测", "Transgene");
      if (m === "compare") {
        if (j?.config?.compare_input_mode === "two_genomes") return t("双基因组", "2-Genomes");
        if (j?.config?.single_bulk_vs_ref || j?.config?.compare_input_mode === "single_vcf_vs_ref") return t("直比参考", "vs. Ref");
        return t("材料对比", "Compare");
      }
      if (m === "mutmap_plus") return "MutMap+";
      if (m === "mutmap_single" || j?.config?.single_bulk_vs_ref) return t("无亲本单池", "Single Bulk");
      return "MutMap";
    };

    const buildCard = (j, queuePos = null) => {
      const selected = j.id === state.activeJobId;
      const isRun = j.status === "running";
      const isQ = j.status === "queued";
      const pct = Math.max(0, Math.min(100, Number(j.progress || 0)));
      let badgeCls = "";
      let badgeTxt = "";
      if (isRun) {
        badgeCls = "running";
        badgeTxt = t("运行中", "Running");
      } else if (isQ) {
        badgeCls = "warning";
        badgeTxt = t(`排队 #${queuePos}`, `Queue #${queuePos}`);
      } else if (j.status === "completed") {
        badgeCls = Number(j.warning_count || 0) > 0 ? "warning" : "ok";
        badgeTxt = t("已完成", "Done");
      } else if (j.status === "failed") {
        badgeCls = "failed";
        badgeTxt = t("失败", "Failed");
      } else {
        badgeCls = "";
        badgeTxt = t("已终止", "Stopped");
      }

      const stageTxt = i18n.message((j.status === "failed" && j.failed_stage_label) || j.stage_label || "");
      const hasStarted = !isQ && Boolean(j.started_at || isRun || j.status === "completed");
      const rawStart = (hasStarted ? (j.started_at || j.created_at) : j.created_at) || "";
      const shortStart = rawStart.length >= 16 ? rawStart.slice(5, 16) : rawStart;
      let timeLineTxt = "";
      if (shortStart) {
        timeLineTxt = hasStarted
          ? t(`开始 ${shortStart}`, `Started ${shortStart}`)
          : t(`提交 ${shortStart}`, `Queued ${shortStart}`);
        if (j.status === "completed" && j.duration_sec != null) {
          timeLineTxt += t(` · 耗时 ${fmtShortDuration(j.duration_sec)}`, ` · ${fmtShortDuration(j.duration_sec)}`);
        }
      }
      const timeTitle = rawStart
        ? (hasStarted ? t(`开始分析时间：${rawStart}`, `Started at: ${rawStart}`) : t(`提交排队时间：${rawStart}`, `Queued at: ${rawStart}`))
        : "";

      const isFailed = j.status === "failed";
      const isCancelled = j.status === "cancelled";
      let metaRight = "";
      if (isRun && j.elapsed_sec != null) {
        metaRight = t(`已用 ${fmtShortDuration(j.elapsed_sec)}`, `Elapsed ${fmtShortDuration(j.elapsed_sec)}`) +
          (j.eta_sec > 0 ? t(` · 剩~${fmtShortDuration(j.eta_sec)}`, ` · ETA~${fmtShortDuration(j.eta_sec)}`) : "");
      } else if (isQ) {
        metaRight = t("等待执行", "Waiting");
      } else if (j.status === "completed") {
        metaRight = `<span class="mq-open-results" data-open-results="${escapeHtml(j.id)}">${escapeHtml(t("结果 →", "Results →"))}</span>`;
      } else if (isFailed || isCancelled) {
        metaRight = `<span class="mq-open-logs">${escapeHtml(t("查看日志 / 续跑", "Logs / Resume"))}</span>`;
      }

      const progressHtml = (isRun || isQ)
        ? `<div class="mq-progress-row">
            <div class="mq-progress-bg"><div class="mq-progress-fill" style="width:${pct}%"></div></div>
            <span class="mq-progress-pct">${pct.toFixed(pct % 1 === 0 ? 0 : 1)}%</span>
          </div>`
        : "";

      const delTitle = isRun
        ? t("终止并删除该运行中任务（需确认）", "Stop and delete this running job (confirmation required)")
        : isQ
          ? t("移出排队并删除该任务（需确认）", "Remove from queue and delete job (confirmation required)")
          : t("删除任务及本地结果（需确认）", "Delete run and local outputs (confirmation required)");
      return `
        <div class="mq-card ${isRun ? "is-running" : ""} ${isQ ? "is-queued" : ""} ${isFailed ? "is-failed" : ""} ${isCancelled ? "is-cancelled" : ""} ${selected ? "is-selected" : ""}" data-mq-job-id="${escapeHtml(j.id)}" role="button" tabindex="0">
          <div class="mq-card-top">
            <div class="mq-card-name-wrap">
              <span class="status-dot ${escapeHtml(j.status)}"></span>
              <span class="mq-card-name" title="${escapeHtml(j.name)}">${escapeHtml(j.name)}</span>
            </div>
            <div class="mq-card-top-right">
              <span class="badge ${badgeCls}">${escapeHtml(badgeTxt)}</span>
              <button type="button" class="mq-card-del" data-mq-del-id="${escapeHtml(j.id)}" title="${escapeHtml(delTitle)}" aria-label="${escapeHtml(delTitle)}">✕</button>
            </div>
          </div>
          ${stageTxt ? `<div class="mq-card-stage" title="${escapeHtml(stageTxt)}">${escapeHtml(stageTxt)}</div>` : ""}
          ${progressHtml}
          <div class="mq-card-meta">
            <span class="mq-card-meta-left">
              <span>${escapeHtml(modeName(j))}</span>
              ${selected ? `<span class="mq-viewing-tag">${escapeHtml(t("正在查看", "Viewing"))}</span>` : ""}
            </span>
            ${metaRight ? `<span>${metaRight}</span>` : ""}
          </div>
          ${timeLineTxt ? `<div class="mq-card-time" title="${escapeHtml(timeTitle)}">${escapeHtml(timeLineTxt)}</div>` : ""}
        </div>`;
    };

    const parts = [];
    if (active.length) {
      parts.push(`<div class="mq-section-title"><span>${escapeHtml(t(`进行中与排队 (${active.length})`, `Active & Queued (${active.length})`))}</span></div>`);
      let qIdx = 0;
      for (const j of active) {
        parts.push(buildCard(j, j.status === "queued" ? ++qIdx : null));
      }
    }
    if (attention.length) {
      parts.push(`<div class="mq-section-title is-attention${active.length ? " has-gap" : ""}"><span>${escapeHtml(t(`失败 / 已终止 (${attention.length})`, `Failed / Stopped (${attention.length})`))}</span></div>`);
      for (const j of attention) {
        parts.push(buildCard(j, null));
      }
    }
    if (!active.length && !attention.length) {
      parts.push(`<div class="mq-empty">${escapeHtml(t("当前无运行中或排队的分析任务", "No running or queued jobs right now"))}</div>`);
    }

    const listEl = $("mq-list");
    listEl.innerHTML = parts.join("");
    listEl.querySelectorAll(".mq-card").forEach((card) => {
      const openCard = () => {
        const jid = card.dataset.mqJobId;
        const j = state.jobs.find((item) => item.id === jid);
        const isCompleted = j?.status === "completed";
        selectJob(jid, !isCompleted);
      };
      card.addEventListener("click", (e) => {
        if (e.target.closest(".mq-card-del") || e.target.closest(".mq-open-results")) return;
        openCard();
      });
      card.addEventListener("keydown", (e) => {
        if (e.target.closest(".mq-card-del") || e.target.closest(".mq-open-results")) return;
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openCard();
        }
      });
    });
    listEl.querySelectorAll(".mq-card-del").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        deleteJob(btn.dataset.mqDelId);
      });
    });
    listEl.querySelectorAll(".mq-open-results").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        selectJob(btn.dataset.openResults, false);
      });
    });

    syncMonitorQueuePolling();
  }

  function setResultsRailCollapsed(collapsed) {
    state.resultsRailCollapsed = Boolean(collapsed);
    const layout = $("results-layout");
    const bar = $("rh-collapsed-bar");
    const colBtn = $("btn-rh-collapse");
    if (layout) layout.classList.toggle("is-rail-collapsed", state.resultsRailCollapsed);
    if (bar) bar.classList.toggle("hidden", !state.resultsRailCollapsed);
    if (colBtn) colBtn.setAttribute("aria-expanded", String(!state.resultsRailCollapsed));
    if (state.activeJobResults?.multi_method && $("subtab-multimethod")?.classList.contains("active")) {
      requestAnimationFrame(() => drawMultiMethodCanvas());
    }
  }

  const _JOB_SPECIES_SEARCH_ALIASES = [
    ["maize", "玉米 苞米 zea mays b73"],
    ["rice", "水稻 粳稻 籼稻 oryza sativa nip zh11 r498 mh63 zs97 9311"],
    ["arabidopsis", "拟南芥 tair10 araport"],
    ["wheat", "小麦 triticum iwgsc"],
    ["soybean", "大豆 glycine max wm82"],
    ["tomato", "番茄 西红柿 solanum lycopersicum"],
    ["rapeseed", "油菜 brassica napus"],
    ["cotton", "棉花 陆地棉 gossypium"],
    ["sorghum", "高粱 btx623"],
    ["barley", "大麦 hordeum morex"],
    ["foxtail", "谷子 小米 setaria"],
    ["peanut", "花生 arachis"],
    ["cucumber", "黄瓜 cucumis"],
    ["cabbage", "大白菜 brassica rapa"],
    ["potato", "马铃薯 土豆 solanum tuberosum"],
    ["pepper", "辣椒 capsicum"],
    ["watermelon", "西瓜 citrullus"],
    ["tobacco", "烟草 nicotiana"],
  ];

  function matchesJobSearchQuery(j, rawQuery) {
    const q = String(rawQuery || "").trim().toLowerCase();
    if (!q) return true;
    const cfg = j?.config || {};
    const baseName = (p) => String(p || "").split(/[\\/]/).pop() || "";
    const modeAliases = j?.mode === "transgene"
      ? "转基因检测 transgene t-dna tdna"
      : j?.mode === "compare"
        ? (cfg.compare_input_mode === "two_genomes"
          ? "双基因组 two-genomes genomecompare 材料对比 compare"
          : (cfg.single_bulk_vs_ref || cfg.compare_input_mode === "single_vcf_vs_ref"
            ? "直比参考 vs. ref 材料对比 compare sample comparison"
            : "材料对比 compare sample comparison"))
        : (j?.mode === "mutmap_plus"
          ? "mutmap+ mutmap 定位克隆"
          : (cfg.single_bulk_vs_ref ? "无亲本单池 single bulk mutmap 定位克隆" : "mutmap 定位克隆"));
    const baseHay = [
      j?.id,
      j?.name,
      j?.mode,
      j?.vcf_name,
      j?.started_at,
      j?.created_at,
      j?.software_version,
      cfg.species,
      cfg.sample1_name,
      cfg.sample2_name,
      baseName(cfg.ref_path),
      baseName(cfg.gff_path),
      baseName(cfg.ref_genome_path),
      baseName(cfg.query_genome_path),
      modeAliases,
    ].filter(Boolean).join(" ").toLowerCase();
    let hay = baseHay;
    for (const [enKey, extra] of _JOB_SPECIES_SEARCH_ALIASES) {
      if (baseHay.includes(enKey)) {
        hay += " " + extra;
      }
    }
    const tokens = q.split(/\s+/).filter(Boolean);
    return tokens.every((tok) => hay.includes(tok));
  }

  function renderResultsHistorySidebar() {
    const listEl = $("rh-list");
    if (!listEl) return;
    const allJobs = (state.jobs || []).filter((j) => !["running", "queued"].includes(j.status));
    if ($("rh-count-badge")) $("rh-count-badge").textContent = String(allJobs.length);
    if ($("rh-expand-count")) $("rh-expand-count").textContent = String(allJobs.length);

    const searchInput = $("rh-search");
    if (searchInput) {
      searchInput.placeholder = t("搜索任务、材料或类型…", "Search runs, samples or modes…");
    }
    const q = (searchInput?.value || "").trim().toLowerCase();
    const filtered = allJobs.filter((j) => matchesJobSearchQuery(j, q));

    if (!filtered.length) {
      listEl.innerHTML = `<div class="mq-empty">${escapeHtml(allJobs.length ? t("没有匹配的历史记录", "No matching history") : t("暂无已完成的历史记录", "No finished runs yet"))}</div>`;
      return;
    }

    const completed = filtered.filter((j) => j.status === "completed");
    const other = filtered.filter((j) => j.status !== "completed");

    const modeBadge = (j) => {
      const m = j?.mode;
      if (m === "transgene") return t("转基因检测", "Transgene");
      if (m === "compare") {
        if (j?.config?.compare_input_mode === "two_genomes") return t("双基因组", "2-Genomes");
        if (j?.config?.single_bulk_vs_ref || j?.config?.compare_input_mode === "single_vcf_vs_ref") return t("直比参考", "vs. Ref");
        return t("材料对比", "Compare");
      }
      if (m === "mutmap_plus") return "MutMap+";
      if (m === "mutmap_single" || j?.config?.single_bulk_vs_ref) return t("无亲本单池", "Single Bulk");
      return "MutMap";
    };

    const buildCard = (j) => {
      const isSelected = j.id === state.activeJobId;
      const isRun = j.status === "running" || j.status === "queued";
      const stats = [];
      if (j.n_variants_kept != null) {
        stats.push(`<span class="mini-tag">${j.mode === "compare" ? t("差异", "Diff") : t("变异", "Var")} ${j.n_variants_kept.toLocaleString()}</span>`);
      }
      if (j.mode === "compare" && j.n_mutated_genes != null) {
        stats.push(`<span class="mini-tag">${t("基因", "Genes")} ${j.n_mutated_genes.toLocaleString()}</span>`);
      } else if (j.n_candidate_regions != null) {
        stats.push(`<span class="mini-tag">${t("区间", "Reg")} ${j.n_candidate_regions}</span>`);
      }
      if (j.n_high_impact != null && j.n_high_impact > 0) {
        stats.push(`<span class="mini-tag high">HIGH ${j.n_high_impact}</span>`);
      }
      const isQueuedRh = j.status === "queued";
      const rhRawStart = (!isQueuedRh ? (j.started_at || j.created_at) : j.created_at) || "";
      const rhShortStart = rhRawStart.length >= 16 ? rhRawStart.slice(5, 16) : rhRawStart;
      const rhTimeTitle = rhRawStart
        ? (isQueuedRh ? t(`提交时间：${rhRawStart}`, `Queued at: ${rhRawStart}`) : t(`开始分析时间：${rhRawStart}`, `Started at: ${rhRawStart}`))
        : "";
      const rightMeta = j.status === "running"
        ? `${Math.round(Number(j.progress || 0))}%${rhShortStart ? ` · ${escapeHtml(rhShortStart)}` : ""}`
        : isQueuedRh
          ? escapeHtml(rhShortStart ? t(`排队 · ${rhShortStart}`, `Queued · ${rhShortStart}`) : t("排队中", "Queued"))
          : escapeHtml(rhShortStart ? t(`开始 ${rhShortStart}`, `Started ${rhShortStart}`) : "");
      const delTitle = t("删除任务及本地结果（需确认）", "Delete run and local outputs (confirmation required)");
      return `
        <div class="rh-card ${isRun ? "is-running" : ""} ${isSelected ? "is-selected" : ""}" data-rh-job-id="${escapeHtml(j.id)}" data-rh-status="${escapeHtml(j.status)}" role="button" tabindex="0">
          <div class="rh-card-top">
            <div class="rh-card-name-wrap">
              <span class="status-dot ${escapeHtml(j.status)}"></span>
              <span class="rh-card-name" data-i18n-skip="1" title="${escapeHtml(j.name)}">${escapeHtml(j.name)}</span>
            </div>
            <div class="rh-card-top-right">
              ${isSelected ? `<span class="mq-viewing-tag">${escapeHtml(t("当前", "Active"))}</span>` : ""}
              <button type="button" class="rh-card-del" data-rh-del-id="${escapeHtml(j.id)}" title="${escapeHtml(delTitle)}" aria-label="${escapeHtml(delTitle)}">✕</button>
            </div>
          </div>
          <div class="rh-card-meta">
            <span>${escapeHtml(modeBadge(j))}</span>
            <span class="tabular" title="${escapeHtml(rhTimeTitle)}">${rightMeta}</span>
          </div>
          ${stats.length ? `<div class="rh-card-stats">${stats.join("")}</div>` : ""}
        </div>`;
    };

    const parts = [];
    if (completed.length) {
      parts.push(`<div class="mq-section-title"><span>${escapeHtml(t(`已完成结果 (${completed.length})`, `Completed (${completed.length})`))}</span></div>`);
      for (const j of completed) parts.push(buildCard(j));
    }
    if (other.length) {
      parts.push(`<div class="mq-section-title"><span>${escapeHtml(t(`失败 / 已终止 (${other.length})`, `Failed / Stopped (${other.length})`))}</span></div>`);
      for (const j of other) parts.push(buildCard(j));
    }
    listEl.innerHTML = parts.join("");
    listEl.querySelectorAll(".rh-card").forEach((card) => {
      const openCard = () => {
        const jid = card.dataset.rhJobId;
        const st = card.dataset.rhStatus;
        selectJob(jid, st !== "completed");
      };
      card.addEventListener("click", (e) => {
        if (e.target.closest(".rh-card-del")) return;
        openCard();
      });
      card.addEventListener("keydown", (e) => {
        if (e.target.closest(".rh-card-del")) return;
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openCard();
        }
      });
    });
    listEl.querySelectorAll(".rh-card-del").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        deleteJob(btn.dataset.rhDelId);
      });
    });
  }

  function renderJobList() {
    const active = state.jobs.filter(j => ["running", "queued"].includes(j.status));
    $("resume-active").classList.toggle("hidden", !active.length);
    if (active.length) {
      const j = active[0];
      $("resume-active-btn").textContent = t(`${active.length} 个任务进行中　${j.name}　·　查看进度 →`,
        `${active.length} active　${j.name}　·　View progress →`);
      $("resume-active-btn").onclick = () => selectJob(j.id, true);
    }
    const historyJobs = state.jobs.filter(j => !["running", "queued"].includes(j.status));
    $("job-count-pill").textContent = String(historyJobs.length);
    const completedCount = state.jobs.filter(j => j.status === "completed").length;
    const resultsDonePill = $("results-done-pill");
    if (resultsDonePill) {
      resultsDonePill.textContent = String(completedCount);
      resultsDonePill.classList.toggle("hidden", completedCount === 0);
      resultsDonePill.title = t(`已完成 ${completedCount} 个分析结果`, `${completedCount} completed results`);
    }
    const activeBanner = $("history-active-banner");
    if (activeBanner) {
      activeBanner.classList.toggle("hidden", !active.length);
      if (active.length) {
        const runningCnt = active.filter(j => j.status === "running").length;
        const queuedCnt = active.length - runningCnt;
        const detailTxt = runningCnt && queuedCnt
          ? t(`运行 ${runningCnt} · 排队 ${queuedCnt}`, `${runningCnt} running · ${queuedCnt} queued`)
          : runningCnt
            ? t(`${runningCnt} 个运行中`, `${runningCnt} running`)
            : t(`${queuedCnt} 个排队中`, `${queuedCnt} queued`);
        activeBanner.textContent = t(`⏳ 当前另有 ${active.length} 个任务在分析队列（${detailTxt}）· 查看进度 →`, `⏳ ${active.length} active in queue (${detailTxt}) · View Progress →`);
        activeBanner.onclick = () => {
          closeHistoryDrawer();
          switchView("monitor");
        };
      }
    }
    const listEl = $("job-list");
    const searchBox = $("history-search"), statusBox = $("history-status");
    searchBox.placeholder = t("搜索任务、材料或类型", "Search runs, samples or modes");
    searchBox.setAttribute("aria-label", searchBox.placeholder);
    statusBox.setAttribute("aria-label", t("任务状态筛选", "Filter run status"));
    const labels = [t("全部", "All"), t("已完成", "Completed"), t("失败或终止", "Failed / Cancelled")];
    Array.from(statusBox.options).forEach((opt,i) => { if (labels[i]) opt.textContent = labels[i]; });
    const q = searchBox.value.trim().toLowerCase(), status = statusBox.value;
    const visible = historyJobs.filter(j => {
      const statusOk = status === "all" || (status === "failed" ? ["failed","cancelled"].includes(j.status) : j.status === status);
      return statusOk && matchesJobSearchQuery(j, q);
    });
    const perPage = 30, pages = Math.max(1, Math.ceil(visible.length / perPage));
    state.historyPage = Math.max(1, Math.min(pages, state.historyPage));
    $("history-page-info").textContent = t(`第 ${state.historyPage}/${pages} 页 · ${visible.length} 项`, `Page ${state.historyPage}/${pages} · ${visible.length} runs`);
    $("history-prev").disabled = state.historyPage <= 1;
    $("history-next").disabled = state.historyPage >= pages;
    if (!visible.length) {
      if (!state.jobs.length && state._jobsLoadError) {
        listEl.innerHTML = `<div class="empty-hint" style="display:flex;flex-direction:column;align-items:center;gap:8px;"><span>⚠️ ${escapeHtml(
          t(`历史任务加载失败：${state._jobsLoadError}`, `Failed to load runs: ${state._jobsLoadError}`)
        )}</span><button type="button" id="btn-jobs-retry-inline" class="btn btn-primary btn-xs">${escapeHtml(t("🔄 重新加载", "🔄 Retry"))}</button></div>`;
        $("btn-jobs-retry-inline")?.addEventListener("click", () => { void refreshJobList(); });
      } else if (!historyJobs.length && active.length) {
        listEl.innerHTML = `<div class="empty-hint">${escapeHtml(t(`暂无已结束的历史记录（另有 ${active.length} 个任务在「运行进度」中）`, `No finished history yet (${active.length} active in Progress)`))}</div>`;
      } else {
        listEl.innerHTML = `<div class="empty-hint">${escapeHtml(historyJobs.length ? t("没有匹配的历史任务", "No matching runs") : t("尚无历史分析记录", "No finished runs yet"))}</div>`;
      }
      renderMonitorQueue();
      renderResultsHistorySidebar();
      return;
    }

    listEl.innerHTML = visible.slice((state.historyPage-1)*perPage, state.historyPage*perPage)
      .map((j) => {
        const activeCls = j.id === state.activeJobId ? "active" : "";
        const modeTxt = j.mode === "transgene" ? t("转基因检测", "Transgene Audit") : j.mode === "compare" ? t("材料对比", "Sample comparison") : (j.mode === "mutmap_plus" ? "MutMap+" : "MutMap");
        const stats = [];
        if (j.n_variants_kept != null) {
          stats.push(`<span class="mini-tag">${j.mode === "compare" ? t("差异位点", "Diff sites") : t("变异", "Variants")} ${j.n_variants_kept.toLocaleString()}</span>`);
        }
        if (j.mode === "compare" && j.n_mutated_genes != null) {
          stats.push(`<span class="mini-tag">${t("突变基因", "Genes with variants")} ${j.n_mutated_genes.toLocaleString()}</span>`);
        } else if (j.n_candidate_regions != null) {
          stats.push(`<span class="mini-tag">${t("候选区", "Regions")} ${j.n_candidate_regions}</span>`);
        }
        if (j.n_high_impact != null && j.n_high_impact > 0) {
          stats.push(`<span class="mini-tag high">HIGH ${j.n_high_impact}</span>`);
        }
        if (Number(j.warning_count || 0) > 0) {
          stats.push(`<span class="mini-tag moderate">⚠ ${j.warning_count}</span>`);
        }
        const canResume = j.status === "failed" || j.status === "cancelled";
        const retryLaunch = j.status === "failed" && j.failed_stage === "upstream" && Number(j.progress) <= 4;
        const resumeBtn = canResume
          ? `<button class="btn btn-tinted btn-xs job-item-resume" data-resume-id="${escapeHtml(j.id)}" title="${retryLaunch ? t("用原参数重试", "Retry with same settings") : t("从断点续跑", "Resume from checkpoint")}" style="padding:2px 7px;font-size:11px;">⚡ ${retryLaunch ? t("重试", "Retry") : t("续跑", "Resume")}</button>`
          : "";
        return `
          <div class="job-item ${activeCls}" data-job-id="${escapeHtml(j.id)}">
            <div class="job-item-top">
              <div style="display:flex;align-items:center;gap:7px;min-width:0;">
                <span class="status-dot ${escapeHtml(j.status)}"></span>
                <span class="job-item-title" data-i18n-skip="1" title="${escapeHtml(j.name)}">${escapeHtml(j.name)}</span>
              </div>
              <div style="display:flex;align-items:center;gap:4px;flex-shrink:0;">
                ${resumeBtn}
                <button class="job-item-del" data-del-id="${escapeHtml(j.id)}" title="${t("删除任务及本地结果", "Delete run and local results")}" aria-label="${escapeHtml(t("删除任务及本地结果", "Delete run and local results"))}">✕</button>
              </div>
            </div>
            <div class="job-item-meta">
              <span>${modeTxt} · ${escapeHtml(i18n.message(j.stage_label || j.status))}${j.software_version ? ` · v${escapeHtml(j.software_version)}` : ""}</span>
              <span>${escapeHtml((j.created_at || "").slice(5, 16))}</span>
            </div>
            ${stats.length ? `<div class="job-item-stats">${stats.join("")}</div>` : ""}
          </div>
        `;
      })
      .join("");

    listEl.querySelectorAll(".job-item").forEach((item) => {
      item.addEventListener("click", (e) => {
        const resBtn = e.target.closest(".job-item-resume");
        if (resBtn) {
          e.stopPropagation();
          resumeJob(resBtn.dataset.resumeId, false);
          return;
        }
        const delBtn = e.target.closest(".job-item-del");
        if (delBtn) {
          e.stopPropagation();
          deleteJob(delBtn.dataset.delId);
          return;
        }
        closeHistoryDrawer();
        selectJob(item.dataset.jobId, false);
      });
    });
    renderMonitorQueue();
    renderResultsHistorySidebar();
  }

  function currentJob(id) {
    return state.liveJob?.id === id ? state.liveJob : state.jobs.find(j => j.id === id);
  }

  function redrawActions(id) {
    if (state.activeJobId === id && state.liveJob?.id === id) updateMonitorUI(state.liveJob);
  }

  function finishing(job) {
    return job.finalizing || (job.status === "running" && ["finalize", "done"].includes(job.stage));
  }

  function confirmRestart(job) {
    const dialog = $("restart-dialog");
    const title = t("热重启当前任务？", "Restart this job?");
    const name = (job.name || job.id) + (job.stage_label ? " · " + i18n.message(job.stage_label) : "");
    const plan = t("只停止这个任务，随后用原参数和工作目录自动续跑。已完成并通过校验的步骤会跳过。",
      "Only this job will stop. It will resume with the same settings and work folder, skipping verified steps.");
    let tip = job.stage === "upstream" || (job.config?.job_type === "fastq_wsl" && Number(job.progress) < 76)
      ? t("可复用已校验的参考索引、完整样本比对结果和已完成的变异分块。还没比对完的样本要从头比对。大文件可能长时间没有新日志，建议先看 CPU 和磁盘活动。",
          "Verified indexes, complete sample alignments and finished variant blocks can be reused. Unfinished samples restart alignment. Large files can be quiet for a long time. Check CPU and disk activity first.")
      : t("未完成的步骤需要重算。百分比是阶段估计，续跑时可能暂时回退。",
          "Incomplete steps will run again. The estimated percentage may drop while checkpoints are checked.");
    if (job.stage === "upstream" && job.aligned_samples > 0) {
      tip = t("本次已完成比对的样本数为 " + job.aligned_samples + "。", "Completed sample alignments on this run: " + job.aligned_samples + ". ") + tip;
    }
    if (!dialog?.showModal) return localizedConfirm([title,name,plan,tip].join("\n\n"));
    if (dialog.open) return false;
    $("restart-title").textContent = title;
    $("restart-job").textContent = name;
    $("restart-plan").textContent = plan;
    $("restart-tip").textContent = tip;
    $("restart-cancel").textContent = t("继续当前运行", "Keep running");
    $("restart-accept").textContent = t("确认热重启", "Restart and resume");
    dialog.returnValue = "";
    dialog.showModal();
    return new Promise(resolve => dialog.addEventListener("close", () => resolve(dialog.returnValue === "restart"), {once:true}));
  }

  function updateRestartNote(job) {
    const note = $("mon-restart-note");
    if (!note) return;
    const n = Number(job.run_no || job.resume_count || 0);
    const reuse = job.reused_steps || {};
    const parts = [];
    if (reuse.ref) parts.push(t("参考索引", "reference index"));
    if (reuse.clean) parts.push(t(reuse.clean+" 个样本的清洗结果", "cleaned samples × "+reuse.clean));
    if (reuse.bam) parts.push(t(reuse.bam+" 个样本的比对结果", "sample alignments × "+reuse.bam));
    if (reuse.chunks) parts.push(t(reuse.chunks+" 个变异分块", "variant blocks × "+reuse.chunks));
    if (reuse.vcf) parts.push("VCF");
    if (reuse.core) parts.push(t("MutMap 核心结果", "MutMap results"));
    if (reuse.results) parts.push(t("完整结果", "completed results"));
    const busy = state.pendingRestarts.has(job.id);
    note.classList.toggle("hidden", !busy && !n);
    note.textContent = busy ? t("正在核对任务状态并准备续跑，请稍候…", "Checking the job before restarting…")
      : !n ? "" : t("第 " + n + " 次续跑", "Resume #" + n) + " · " +
        (parts.length ? t("已复用"+parts.join("、"), "Reused "+parts.join(", "))
          : t("通过校验的步骤会自动跳过，详情见运行日志。", "Verified steps are skipped. See the log for details."));
  }

  async function resumeJob(jobId, isRunning = false) {
    const before = currentJob(jobId);
    if (!jobId || !before || state.pendingActions.has(jobId) || finishing(before)) return;
    if (isRunning ? before.status !== "running" : !["failed","cancelled"].includes(before.status)) return;
    const previousSelection = state.selection;
    const run = Number(before.run_no ?? before.resume_count ?? 0);
    const status = before.status;
    if (isRunning && !await confirmRestart(before)) return;
    if (state.pendingActions.has(jobId) || state.selection !== previousSelection) return;
    state.pendingActions.add(jobId);
    state.pendingRestarts.add(jobId);
    redrawActions(jobId);
    try {
      const base = "/api/jobs/" + encodeURIComponent(jobId);
      // An existing 1.3.20 service also supports this preflight and ignores the new query parameters.
      const {job} = await apiFetch(base, {timeoutMs:8000, cache:"no-store"});
      if (!job || job.id !== jobId || job.status !== status || finishing(job) ||
          Number(job.run_no ?? job.resume_count ?? 0) !== run) {
        if (state.activeJobId === jobId) state.sse?.refresh();
        await refreshJobList();
        toast(t("任务状态已变化，已取消本次操作。请查看最新进度。", "Job changed. No restart was requested. Check its current status."), "info");
        return;
      }
      const res = await apiFetch(base + "/resume?expected_run=" + run + "&expected_status=" + status, {method:"POST"});
      if (res.job?.status === "failed") {
        toast(res.job.error || t("续跑未启动，请查看日志。", "Could not resume. Check the log."), "error");
      } else {
        toast(i18n.isEn() ? (res.recovered_instantly ? "Saved results recovered" : "Resume requested")
          : res.resume_hint || "已开始续跑", "ok");
      }
      await refreshJobList();
      if (state.selection === previousSelection) {
        closeHistoryDrawer();
        await selectJob(jobId, !res.recovered_instantly);
      }
    } catch (err) {
      if (state.activeJobId === jobId) state.sse?.refresh();
      toast(err.message, "error");
    } finally {
      state.pendingActions.delete(jobId);
      state.pendingRestarts.delete(jobId);
      redrawActions(jobId);
    }
  }

  async function deleteJob(jobId) {
    const job = (state.jobs || []).find((j) => j.id === jobId);
    const dialog = $("confirm-delete-job");
    if (dialog.open || !job) return;
    const isRunningJob = job.status === "running";
    const isQueuedJob = job.status === "queued";
    $("delete-job-description").textContent = isRunningJob
      ? t(`⚠️ 该任务正在运行中！确认删除将立即强制终止计算，并永久删除「${job.name}」及其本地输出目录，此操作不可撤销。`, `⚠️ This job is currently running! Deleting it will immediately stop computation and permanently remove "${job.name}" and its local outputs. This cannot be undone.`)
      : isQueuedJob
        ? t(`该任务正在排队等待执行。确认删除将把它移出队列，并永久删除「${job.name}」及其本地目录，此操作不可撤销。`, `This job is queued. Deleting it will remove it from the queue and permanently delete "${job.name}" and its local folder. This cannot be undone.`)
        : t(`确定删除「${job.name}」及其本地输出目录吗？此操作不可撤销。`, `Delete "${job.name}" and its local outputs? This cannot be undone.`);
    const external = Boolean(job.upstream_work_dir && /[\\/]MutMapStudio_Work[\\/]/i.test(job.upstream_work_dir));
    $("delete-cache-option").classList.toggle("hidden", !external);
    $("delete-cache").checked = false;
    dialog.returnValue = "cancel";
    const choice = new Promise(resolve => dialog.addEventListener("close", () => resolve(dialog.returnValue), {once:true}));
    dialog.showModal();
    if (await choice !== "remove") return;
    const cleanWork = external && $("delete-cache").checked;
    const wasSelected = state.activeJobId === jobId;
    try {
      await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}?clean_work_dir=${cleanWork ? "true" : "false"}`, { method: "DELETE" });
      if (wasSelected) {
        closeSSE();
        state.selection++;
        state.liveJob = null;
        state.activeJobId = null;
        state.activeJobResults = null;
        $("monitor-content").classList.add("hidden");
        $("monitor-empty").classList.remove("hidden");
        $("results-content").classList.add("hidden");
        $("results-empty").classList.remove("hidden");
      }
      await refreshJobList();
      if (wasSelected && $("view-monitor")?.classList.contains("active")) {
        const { running, queued } = getActiveQueueOrdered();
        const nextJob = running[0] || queued[0] || null;
        if (nextJob) void selectJob(nextJob.id, true);
      } else if (wasSelected && $("view-results")?.classList.contains("active")) {
        const nextCompleted = (state.jobs || []).find((j) => j.status === "completed") || null;
        if (nextCompleted) void selectJob(nextCompleted.id, false);
      }
      refreshWorkDriveCache();
      toast(t("任务已删除", "Job deleted"), "ok");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function closeSSE() {
    state.sse?.close();
    state.sse = null;
  }

  function showConnection(mode) {
    state.liveMode = mode;
    const el = $("mon-connection");
    el.dataset.mode = mode;
    if (mode === "finished" && state.liveJob?.status === "failed") {
      el.dataset.mode = "failed";
      el.textContent = t("任务已停止", "Job stopped");
      return;
    }
    el.textContent = ({
      live: t("实时连接", "Live"),
      connecting: t("正在连接…", "Connecting…"),
      poll: t("定时刷新中", "Polling"),
      offline: t("连接中断，正在重试。请勿重复提交。", "Reconnecting. Do not submit again."),
      finished: t("监控已结束", "Monitoring ended")
    })[mode];
  }

  function alertText(job) {
    return (job.warnings || []).map(w => `[${w.module || "!"}] ${w.message || w}`).join("\n");
  }

  async function selectJob(jobId, preferMonitor = false) {
    state.pageRequests = Object.create(null);
    const seq = ++state.selection;
    const selected = () => seq === state.selection && jobId === state.activeJobId;
    const known = state.jobs.find(j => j.id === jobId);
    const opening = !preferMonitor && known?.status === "completed";
    closeSSE();
    if (state.activeJobId !== jobId || preferMonitor) {
      state.activeJobResults = null;
      state.resultSeq++;
      state.variantReqSeq++;
      $("results-content").classList.add("hidden");
      if (!opening) $("results-empty").classList.remove("hidden");
      resetBriefInteractiveFrame();
    }
    state.activeJobId = jobId;
    persistNavState(opening ? "results" : "monitor", jobId);
    state.liveJob = null;
    state.resourceLast = 0; state.resourcePending = null; state.resourceData = null;
    $("mon-resources").textContent = "";
    renderJobList();
    if (!opening) switchView("monitor", { keepSelection: true });
    $("monitor-empty").classList.add("hidden");
    $("monitor-content").classList.remove("hidden");
    const logEl = $("mon-log-viewer");
    logEl.textContent = "";
    delete logEl.dataset.hasRealLogs;
    logEl.classList.remove("is-queued-placeholder");
    state.following = true;
    $("btn-follow-logs").setAttribute("aria-pressed", "true");
    if (known) updateMonitorUI(known);
    const logBatches = [];
    let displayed = 0, characters = 0, first = true;
    state.sse = window.watchPhenoJob({
      url: "/api/jobs/" + encodeURIComponent(jobId),
      request: apiFetch,
      onStatus: showConnection,
      onState(job, lines, reset) {
        if (!selected()) return;
        const idx = state.jobs.findIndex(j => j.id === jobId);
        const old = state.jobs[idx];
        if (idx >= 0) state.jobs[idx] = job;
        else state.jobs.unshift(job);
        if (!old || old.status !== job.status || old.stage_label !== job.stage_label) renderJobList();
        updateMonitorUI(job);
        if (reset) {
          logEl.replaceChildren();
          displayed = characters = logBatches.length = 0;
        }
        if (lines.length) {
          if (logEl.dataset.hasRealLogs !== "1") {
            logEl.replaceChildren();
            logEl.classList.remove("is-queued-placeholder");
            logEl.dataset.hasRealLogs = "1";
          }
          // Bound both row count and text size. Remove whole text nodes so a
          // busy job never has to split and rebuild the entire terminal.
          const following = state.following;
          const prevTop = following ? 0 : logEl.scrollTop;
          const fragment = document.createDocumentFragment();
          for (let i = 0; i < lines.length; i += 64) {
            const batch = lines.slice(i, i + 64);
            const text = formatLogLines(batch) + "\n";
            const node = document.createTextNode(text);
            logBatches.push({node, count: batch.length, size: text.length});
            displayed += batch.length;
            characters += text.length;
            fragment.appendChild(node);
          }
          const trim = displayed > 3000 || characters > 524288;
          logEl.appendChild(fragment);
          const heightBeforeTrim = trim && !following ? logEl.scrollHeight : 0;
          while (logBatches.length > 1 && (displayed > 3000 || characters > 524288)) {
            const old = logBatches.shift();
            old.node.remove();
            characters -= old.size;
            displayed -= old.count;
          }
          if (following) logEl.scrollTop = logEl.scrollHeight;
          else if (trim) logEl.scrollTop = Math.max(0, prevTop + logEl.scrollHeight - heightBeforeTrim);
        }
        if (job.status === "running" || job.status === "queued") first = false;
      },
      onMissing() {
        if (!selected()) return;
        closeSSE();
        state.activeJobId = null;
        state.liveJob = null;
        $("monitor-content").classList.add("hidden");
        $("monitor-empty").classList.remove("hidden");
        toast(t("任务已被移除", "Job removed"), "info");
        refreshJobList();
      },
      onEnd(job) {
        if (!selected()) return;
        state.sse = null;
        renderHomeDashboard();
        refreshJobList();
        if (job.status === "completed") {
          const compKey = `${job.id}:${job.finished_at || job.resume_count || 0}`;
          const alreadyAutoOpened = state.autoOpenedCompletedKeys.has(compKey);
          if (opening) {
            state.autoOpenedCompletedKeys.add(compKey);
            openJobResults(jobId, false);
          } else if ((!first || preferMonitor) && $("view-monitor").classList.contains("active") && !alreadyAutoOpened) {
            state.autoOpenedCompletedKeys.add(compKey);
            openJobResults(jobId, true);
          } else if (!first && !alreadyAutoOpened) {
            state.autoOpenedCompletedKeys.add(compKey);
            notifyJobCompleted(job);
          }
        } else if (job.status === "failed" && !first) {
          toast(t("分析失败，请查看运行进度中的错误说明。", "Analysis failed. See Progress for details."), "error");
        }
      }
    });
  }

  function renderResourceStatus() {
    const el = $("mon-resources"), data = state.resourceData;
    if (!data) { el.textContent = ""; return; }
    const gb = n => n == null ? "—" : (n / 1073741824).toFixed(1) + " GiB";
    const parts = [t("可用系统内存", "Available system RAM") + ": " + gb(data.memory_available),
      t("结果盘剩余", "Results disk free") + ": " + gb(data.result_disk_free)];
    if (data.work_disk_free != null) parts.push(t("工作盘剩余", "Work disk free") + ": " + gb(data.work_disk_free));
    const low = (data.memory_available != null && data.memory_available < 1024**3) ||
      [data.result_disk_free, data.work_disk_free].some(n => n != null && n < 2*1024**3);
    if (low) parts.push(t("资源紧张，请检查；任务不会自动停止。", "Low resources; check usage. The job is not stopped automatically."));
    el.textContent = parts.join(" · ");
    el.classList.toggle("resource-low", low);
  }

  function refreshJobResources(job) {
    if (!["running", "queued"].includes(job.status)) {
      state.resourceData = null; renderResourceStatus(); return;
    }
    if (!$("view-monitor").classList.contains("active") || state.resourcePending || Date.now() - state.resourceLast < 5000) return;
    state.resourceLast = Date.now();
    const id = job.id, ticket = {};
    state.resourcePending = ticket;
    apiFetch(`/api/jobs/${encodeURIComponent(id)}/resources`, {timeoutMs: 8000}).then(data => {
      if (state.activeJobId !== id || state.resourcePending !== ticket || !["running","queued"].includes(state.liveJob?.status)) return;
      state.resourceData = data; renderResourceStatus();
    }).catch(() => {}).finally(() => { if (state.resourcePending === ticket) state.resourcePending = null; });
  }

  function fmtDur(sec) {
    if (Number(sec) > 0 && Number(sec) < 1) return t("不到 1 秒", "<1 s");
    const s = Math.max(0, Math.round(Number(sec || 0)));
    if (s >= 3600) {
      const h = Math.floor(s / 3600), mins = Math.floor((s % 3600) / 60);
      return t(h + " 小时 " + mins + " 分", h + "h " + mins + "m");
    }
    if (s < 60) return t(`${s} 秒`, `${s}s`);
    const m = Math.floor(s / 60);
    const r = s % 60;
    return t(`${m} 分 ${r} 秒`, `${m}m ${r}s`);
  }

  function updateMonitorUI(job) {
    state.liveJob = job;
    $("btn-job-diagnostics").textContent = t("下载诊断及参数", "Diagnostics & parameters");
    refreshJobResources(job);
    renderResourceStatus();
    const i = state.jobs.findIndex(item => item.id === job.id);
    if (i >= 0) state.jobs[i] = job;
    renderMonitorQueue();
    for (const id of ["btn-cancel-job","btn-resume-job"]) $(id).disabled = state.pendingActions.has(job.id);
    $("mon-job-name").textContent = job.name;
    const isMonTransgene = job.mode === "transgene";
    const isMonTwoGenomes = job.mode === "compare" && job.config?.compare_input_mode === "two_genomes";
    const isMonCompareVsRef = job.mode === "compare" && (Boolean(job.config?.single_bulk_vs_ref) || job.config?.compare_input_mode === "single_vcf_vs_ref");
    const isMonSingleBulk = job.mode !== "compare" && (job.mode === "mutmap_single" || Boolean(job.config?.single_bulk_vs_ref));
    $("mon-mode-badge").textContent =
      isMonTransgene
        ? t("转基因与 T-DNA 检测", "Transgene & T-DNA Screening")
        : isMonTwoGenomes
        ? t("双基因组序列对比", "Two-Genome Comparison")
        : isMonCompareVsRef
        ? t("材料直比参考基因组", "Target vs. Reference")
        : job.mode === "compare"
          ? t("材料 vs 野生型比较", "Sample vs. wild type")
          : job.mode === "mutmap_plus"
            ? "MutMap+ (ΔSNP-index)"
            : isMonSingleBulk
              ? t("无亲本单混池 (MutMap)", "WT-Free Single Bulk (MutMap)")
              : t("标准 MutMap", "Standard MutMap");
    $("mon-mode-badge").className = job.mode === "compare" ? "badge purple" : "badge teal";
    if ($("mon-output-dir-bar") && $("mon-output-dir-path")) {
      const outDir = jobDisplayDir(job);
      $("mon-output-dir-bar").classList.toggle("hidden", !outDir);
      $("mon-output-dir-bar").classList.toggle("is-completed", job.status === "completed");
      $("mon-output-dir-path").textContent = outDir || "—";
      $("mon-output-dir-path").title = outDir;
    }

    const stMap = {
      queued: ["等待中", "running"],
      running: ["运行中", "running"],
      completed: ["已完成", "ok"],
      failed: ["运行失败", "failed"],
      cancelled: ["已终止", ""],
    };
    let [stText, stCls] = stMap[job.status] || [job.status, ""];
    const wcnt = Number(job.warning_count || 0);
    if (job.status === "completed" && wcnt > 0) {
      stText = t(`已完成（${wcnt} 项警告）`, `Completed (${wcnt} warnings)`);
      stCls = "warning";
    }
    $("mon-status-badge").textContent = stText;
    $("mon-status-badge").className = `badge ${stCls}`;
    const monStart = job.started_at || job.created_at || "";
    const monStartPrefix = monStart ? t(`开始于：${monStart} · `, `Started: ${monStart} · `) : "";
    if (job.duration_sec != null) {
      $("mon-duration").textContent = `${monStartPrefix}${t(`耗时：${fmtDur(job.duration_sec)}`, `Duration: ${fmtDur(job.duration_sec)}`)}`;
    } else if (job.status === "running" && job.elapsed_sec != null) {
      const elapsed = fmtDur(job.elapsed_sec);
      $("mon-duration").textContent = monStartPrefix + t(`已用时 ${elapsed}`, `Elapsed ${elapsed}`) +
        (job.stage === "upstream" && Number(job.progress) <= 14
          ? t(" · 暂无法估算剩余时间", " · Estimating remaining time")
          : job.eta_sec > 0 ? t(` · 预计剩余约 ${fmtDur(job.eta_sec)}`, ` · ETA ~${fmtDur(job.eta_sec)}`) : "");
    } else if (job.status === "running" && job.eta_sec != null && job.eta_sec > 0) {
      $("mon-duration").textContent = t(
        `启动于 ${job.started_at || job.created_at} · 预计剩余约 ${fmtDur(job.eta_sec)}`,
        `Started ${job.started_at || job.created_at} · ETA ~${fmtDur(job.eta_sec)}`
      );
    } else {
      $("mon-duration").textContent = `创建于：${job.created_at}`;
    }

    updateRestartNote(job);
    if ($("mon-friendly-tip")) {
      const tipEl = $("mon-friendly-tip");
      if (job.status === "running" && job.stage === "upstream") {
        tipEl.textContent = t(
          "提示：大文件序列比对期间 3–5 分钟没有新日志属正常现象，后台正在全速计算；若确认长期无响应，可点右上角「热重启」从已完成断点继续。",
          "Tip: 3–5 minutes without new logs during large FASTQ alignment is normal. If it truly stalls, use Restart above to resume from verified checkpoints."
        );
        tipEl.classList.remove("hidden");
      } else if (job.status === "queued") {
        const { running, queued } = getActiveQueueOrdered();
        const qIdx = queued.findIndex(item => item.id === job.id);
        const pos = qIdx >= 0 ? qIdx + 1 : 1;
        if (running.length) {
          const cur = running[0];
          const curPct = Math.max(0, Math.min(100, Number(cur.progress || 0))).toFixed(Number(cur.progress || 0) % 1 === 0 ? 0 : 1);
          tipEl.innerHTML = `<div class="mon-queue-tip-row"><span>${escapeHtml(
            t(
              `排队第 ${pos} 位：当前正在运行「${cur.name}」（进度 ${curPct}%），完成后将自动接力启动本任务。`,
              `Queue #${pos}: "${cur.name}" is currently running (${curPct}%). This job will start automatically next.`
            )
          )}</span><button type="button" class="btn btn-tinted btn-xs" id="btn-tip-jump-running">${escapeHtml(t("查看正在运行的任务 →", "View running job →"))}</button></div>`;
          const jumpBtn = $("btn-tip-jump-running");
          if (jumpBtn) jumpBtn.addEventListener("click", () => selectJob(cur.id, true));
        } else {
          tipEl.textContent = t(
            `排队第 ${pos} 位：正在准备调度资源，即将自动启动…`,
            `Queue #${pos}: Preparing execution resources, starting shortly…`
          );
        }
        tipEl.classList.remove("hidden");
      } else if (job.status === "completed") {
        tipEl.textContent = t(
          "全部分析已完成！点击右上角「查看结果中心 →」即可直接查看定位区间、候选基因与蛋白结构域注释。",
          "Analysis complete! Click View Results → above to inspect mapping intervals, candidate genes, and protein domain annotations."
        );
        tipEl.classList.remove("hidden");
      } else {
        tipEl.classList.add("hidden");
      }
    }
    const logEl = $("mon-log-viewer");
    if (logEl && logEl.dataset.hasRealLogs !== "1") {
      if (job.status === "queued") {
        const { running, queued } = getActiveQueueOrdered();
        const qIdx = queued.findIndex(item => item.id === job.id);
        const pos = qIdx >= 0 ? qIdx + 1 : 1;
        const ahead = running.length
          ? t(
              `当前正在运行：「${running[0].name}」（${Number(running[0].progress || 0).toFixed(1)}%）\n阶段：${i18n.message(running[0].stage_label || "")}`,
              `Currently running: "${running[0].name}" (${Number(running[0].progress || 0).toFixed(1)}%)\nStage: ${i18n.message(running[0].stage_label || "")}`
            )
          : t("当前无其他运行中任务，正在等待调度器拉起…", "Waiting for scheduler dispatch…");
        logEl.textContent = t(
          `[队列等待中 · 第 ${pos} 位]\n${ahead}\n\n• 原任务仍在后台正常执行，未受影响。\n• 左侧「分析队列」可随时点击切换查看正在运行任务的实时日志，本任务启动后此处将自动输出日志。`,
          `[Queued · Position #${pos}]\n${ahead}\n\n• The active job continues running normally in the background.\n• Click any job in the Analysis Queue on the left to inspect its live logs.`
        );
        logEl.classList.add("is-queued-placeholder");
      } else if (logEl.classList.contains("is-queued-placeholder")) {
        logEl.textContent = "";
        logEl.classList.remove("is-queued-placeholder");
      }
    }
    $("btn-goto-results").classList.toggle("hidden", job.status !== "completed");
    const resumeBtn = $("btn-resume-job");
    const idle = Number(job.idle_sec || 0);
    const running = job.status === "running";
    const awaitingWSL = job.stage === "upstream" && job.stage_label === "启动 WSL2";
    const hot = running && !finishing(job);
    const quiet = hot && idle >= (awaitingWSL ? 90 : 600);
    resumeBtn.classList.toggle("hidden", !(hot || ["failed","cancelled"].includes(job.status)));
    resumeBtn.classList.toggle("hot", hot);
    const earlyFailure = job.status === "failed" && job.failed_stage === "upstream" && Number(job.progress) <= 4;
    resumeBtn.textContent = state.pendingRestarts.has(job.id) ? t("正在续跑…", "Resuming…")
      : running ? t("热重启", "Restart")
      : earlyFailure ? t("用原参数重试", "Retry with same settings") : t("从断点继续", "Resume");
    resumeBtn.title = running ? t("仅重启这个任务，沿用原参数和已校验的断点。未完成的步骤需要重算。", "Restart this job using verified checkpoints. Unfinished steps run again.")
      : earlyFailure
      ? t("重新检查环境和文件后启动，沿用本次输入和参数。", "Recheck the environment and files, then run with the same settings.")
      : t("检查并复用已完成的步骤。", "Check and reuse completed steps.");
    resumeBtn.classList.toggle("btn-primary", earlyFailure);
    resumeBtn.classList.toggle("btn-tinted", !earlyFailure);
    $("btn-cancel-job").classList.toggle("hidden", finishing(job) || !["queued","running"].includes(job.status));
    $("mon-activity").textContent = running
      ? (finishing(job) ? t("正在写入报告，请保留后台服务。", "Writing report. Keep the local service running.")
         : (job.worker_alive ? t("进程在线", "Worker alive") : t("正在切换步骤", "Transitioning")) +
           t(` · 上次日志 ${fmtDur(idle)}前 · 百分比按阶段估算`, ` · Last log ${fmtDur(idle)} ago · Stage estimate`))
      : job.status === "queued" ? t("正在排队，无需重新提交。", "Queued. Do not resubmit.")
      : earlyFailure ? t("本次尚未开始比对。完整记录见任务目录中的 job.log。", "Alignment did not start on this attempt. See job.log for details.")
      : job.status === "failed" ? t("详细日志见下方。需要协助时可下载诊断及参数。", "See the log below. Download diagnostics for support.")
      : t("显示最近的日志。完整记录在任务目录的 job.log。", "Recent output shown. See job.log for the full log.");
    if (hot && job.stage === "upstream" && job.aligned_samples > 0) {
      $("mon-activity").textContent += t(" · 已完成 " + job.aligned_samples + " 个样本的比对",
        " · Completed alignments: " + job.aligned_samples);
    }
    $("btn-mon-refresh").classList.toggle("hidden", !running && job.status !== "queued");
    $("mon-stall-banner").classList.toggle("hidden", !quiet);
    if (quiet && awaitingWSL) $("mon-stall-banner").textContent = t(
      "已等待 90 秒，仍未收到 WSL 启动回执。可先刷新状态。若持续没有响应，请检查 WSL 环境后重试。",
      "No WSL acknowledgement for 90 seconds. Refresh status. If it remains silent, check WSL before retrying.");
    else if (quiet) $("mon-stall-banner").textContent = t(
      "超过 10 分钟没有新日志。大文件计算可能暂时没有输出。请先刷新状态，查看 CPU 和磁盘活动后再决定是否重启。",
      "No new logs for 10 minutes. A large file may take time. Refresh and check CPU and disk activity before restarting.");
    const warning = alertText(job);
    $("mon-warnings").textContent = warning;
    $("mon-warnings").classList.toggle("hidden", !warning);
    $("mon-meter").setAttribute("aria-valuenow", String(job.progress || 0));
    $("mon-progress-fill").style.width = `${job.progress || 0}%`;
    $("mon-progress-fill").classList.toggle("failed", job.status === "failed");
    $("mon-stage-text").textContent = i18n.message((job.status === "failed" && job.failed_stage_label) || job.stage_label || "");
    $("mon-progress-pct").textContent = `${job.progress || 0}%`;

    const states = job.stage_states || {};
    const iconMap = { done: "✓", running: "●", pending: "○", skipped: "—", failed: "✕", cancelled: "■" };
    const stageList = job.stages && job.stages.length
      ? job.stages
      : (job.mode === "transgene" && state.transgeneStages.length
          ? state.transgeneStages
          : job.mode === "compare" && state.compareStages.length
            ? state.compareStages
            : state.stages);
    const stageKey = JSON.stringify([states, stageList, isEn()]);
    if (state.stageKey !== stageKey) {
      state.stageKey = stageKey;
      $("stage-stepper").innerHTML = stageList
      .map((s) => {
        const st = states[s.id] || "pending";
        return `
          <div class="stage-node ${st}">
            <div class="st-icon">${iconMap[st] || "○"}</div>
            <div>${escapeHtml(s.label)}</div>
          </div>`;
      })
      .join("");
    }

    if (job.status === "queued" || job.status === "running") {
      const connEl = $("mon-connection");
      if (connEl && connEl.dataset.mode === "failed") {
        showConnection(state.liveMode === "finished" ? "connecting" : (state.liveMode || "connecting"));
      }
    }
    if (job.error && !["queued", "running"].includes(job.status)) {
      const detail = job.legacy_wsl_launch ? i18n.message(String(job.error)) : String(job.error);
      let tip = "";
      if (job.failed_stage === "upstream" && !job.legacy_wsl_launch) {
        const isWinEnv = state.upstreamEnv?.is_windows !== false;
        if (/缺少 .*环境/.test(detail)) {
          tip = isWinEnv
            ? t("请在首页检查 WSL 环境，补齐工具后再重试。", "Check WSL on the home page and install missing tools before retrying.")
            : t("请在首页检查本机生信工具环境，补齐工具后再重试。", "Check the local bioinformatics environment on the home page and install missing tools before retrying.");
        } else if (/No space left|disk full|空间不足/i.test(detail)) {
          tip = isWinEnv
            ? t("请检查工作盘与 WSL 所在盘的剩余空间。", "Check free space on the work drive and the WSL host drive.")
            : t("请检查工作目录所在磁盘的剩余空间。", "Check free disk space on the working drive.");
        } else if (/Permission denied|Read-only file system/i.test(detail)) {
          tip = t("请检查输入文件的读取权限和工作目录的写入权限。", "Check input and work folder permissions.");
        } else if (/No such file|cannot open/i.test(detail)) {
          tip = isWinEnv
            ? t("请确认 WSL 可以访问日志中列出的路径。", "Make sure the path shown in the log is accessible from WSL.")
            : t("请确认日志中列出的本地路径仍然存在且可读。", "Make sure the local path shown in the log exists and is readable.");
        }
      }
      $("mon-error-box").textContent = detail + (tip ? "\n" + tip : "");
      $("mon-error-box").classList.remove("hidden");
    } else {
      $("mon-error-box").classList.add("hidden");
    }
  }

  /* ==================== 宽幅结果可视化中心 ==================== */
  async function openJobResults(jobId, fromMonitor = false) {
    const seq = ++state.resultSeq;
    state._loadingResults = true;
    const isAlreadyOnResults = $("view-results").classList.contains("active");
    if (!fromMonitor || $("view-monitor").classList.contains("active") || isAlreadyOnResults) {
      switchView("results", { skipAutoOpen: true });
    }
    let loader = $("results-loading-banner");
    const contentEl = $("results-content");
    const emptyEl = $("results-empty");
    if (emptyEl) emptyEl.classList.add("hidden");
    if (contentEl) {
      if (!loader) {
        loader = document.createElement("div");
        loader.id = "results-loading-banner";
        loader.className = "results-loading-banner hidden";
        contentEl.parentNode.insertBefore(loader, contentEl);
      }
      loader.textContent = t("⏳ 正在加载分析结果与图表…", "⏳ Loading analysis results and figures…");
      loader.classList.remove("hidden");
    }
    try {
      const res = await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/results`);
      if (seq !== state.resultSeq || state.activeJobId !== jobId) return;
      if (loader) loader.classList.add("hidden");
      state.activeJobResults = res;
      state.regionFilter = null;
      renderResults(res);
      if ($("view-results")?.classList.contains("active")) persistNavState("results", jobId);
      if (!fromMonitor || $("view-monitor").classList.contains("active")) switchView("results", { skipAutoOpen: true });
    } catch (err) {
      if (seq !== state.resultSeq || jobId !== state.activeJobId) return;
      if (loader) {
        loader.innerHTML = `<span>⚠️ ${escapeHtml(
          t(`加载分析结果失败：${err.message}`, `Failed to load results: ${err.message}`)
        )}</span> <button type="button" id="btn-results-retry-inline" class="btn btn-primary btn-xs" style="margin-left:8px;">${escapeHtml(t("🔄 重新加载", "🔄 Retry"))}</button>`;
        loader.classList.remove("hidden");
        $("btn-results-retry-inline")?.addEventListener("click", () => {
          void openJobResults(jobId, fromMonitor);
        });
      }
      toast(t(`加载分析结果失败：${err.message}`, `Failed to load results: ${err.message}`), "error");
    } finally {
      if (seq === state.resultSeq) state._loadingResults = false;
    }
  }

  function renderResults(res) {
    $("results-empty").classList.add("hidden");
    $("results-content").classList.remove("hidden");
    renderResultsHistorySidebar();

    const job = res.job;
    const isCompare = job.mode === "compare";
    const isTransgene = job.mode === "transgene";
    const upVcfBtn = $("btn-download-upstream-vcf");
    if (upVcfBtn) {
      if (res.upstream_vcf?.url) {
        bindDownloadAnchor("btn-download-upstream-vcf", res.upstream_vcf.url);
        upVcfBtn.download = res.upstream_vcf.filename || "upstream.vcf.gz";
        const strongEl = upVcfBtn.querySelector("strong");
        const vcfTxt = t(`🧬 下载上游 VCF (${res.upstream_vcf.filename})`, `🧬 Upstream VCF (${res.upstream_vcf.filename})`);
        if (strongEl) strongEl.textContent = vcfTxt;
        else upVcfBtn.textContent = vcfTxt;
        upVcfBtn.title = res.upstream_vcf.archive_path
          ? t(`已同步集中归档至：${res.upstream_vcf.archive_path}`, `Archived at: ${res.upstream_vcf.archive_path}`)
          : res.upstream_vcf.filename;
      } else {
        bindDownloadAnchor("btn-download-upstream-vcf", null);
        upVcfBtn.removeAttribute("download");
      }
    }
    const summary = res.summary || {};
    const fs = summary.filter_summary || {};
    const variants = res.candidate_variants || [];
    const regions = res.candidate_regions || [];

    // 按任务类型切换展示对应的子标签页（BSA 定位 / 材料对比突变 / 转基因检测）
    document.querySelectorAll(".subtabs-seg .subtab").forEach((tab) => {
      const grp = tab.dataset.modeGroup || "all";
      const show = isTransgene
        ? (grp === "transgene" || tab.dataset.subtab === "plots" || tab.dataset.subtab === "qc")
        : (grp === "all" || (isCompare ? grp === "compare" : grp === "bsa"));
      tab.classList.toggle("hidden", !show);
    });
    syncResultModeLabels(res);

    const notes = [alertText(job)];
    if (job.software_version) notes.push(t(`分析创建版本：${job.software_version}${job.resume_software_version ? "；最近续跑："+job.resume_software_version : ""}`, `Created with v${job.software_version}${job.resume_software_version ? "; last resumed with v"+job.resume_software_version : ""}`));
    const referenceCheck = res.reference_qc;
    if (referenceCheck?.status === "sampled_compatible") notes.push(t(`参考核验：${referenceCheck.checked_ref} 个抽样 REF 位点匹配（不是全基因组身份认证）。`, `Reference check: ${referenceCheck.checked_ref} sampled REF sites matched (not proof of whole-assembly identity).`));
    const wqc = (res.qc || summary.qc || {}).window || {};
    if (!isTransgene && Number.isFinite(wqc.median_variants_per_window)) notes.push(t(`滑窗内有效变异数中位数：${wqc.median_variants_per_window}；空窗口比例：${wqc.pct_empty_windows ?? "—"}%（已有质控统计）。`, `Median retained variants per window: ${wqc.median_variants_per_window}; empty windows: ${wqc.pct_empty_windows ?? "—"}% (existing QC statistics).`));
    if (job.result_integrity?.status === "present") notes.push(t("核心输出文件检查通过；候选基因仍需遗传学验证。", "Core output file check passed; candidate genes still require genetic validation."));
    if (job.mode === "mutmap_plus") notes.push(t("MutMap+ 候选区和变异表使用双侧 |ΔSNP-index| 阈值，并保留正负方向；请结合样本顺序解读。旧任务须重新运行。",
      "New MutMap+ runs use two-sided |ΔSNP-index| thresholds and preserve direction. Check sample order. Re-run older jobs."));
    if (!isCompare && !isTransgene && (summary.n_variants_kept === 0 || summary.n_windows === 0))
      notes.push(t("没有可用的定位窗口。请检查样本顺序、深度范围和过滤条件。", "No usable windows. Check sample order, depths and filters."));
    if (!isCompare && !isTransgene && res.candidate_variants_total > (res.candidate_variants?.length || 0)) {
      notes.push(t(`候选位点共 ${res.candidate_variants_total.toLocaleString()} 个。概览仅预览前 2,000 个，影响等级按全表统计。请在“候选区间与变异”中检索全部记录。`,
        `${res.candidate_variants_total.toLocaleString()} candidates. Overview previews 2,000. Impact totals and the candidate search cover the full table.`));
    }
    const alertsEl = $("result-alerts");
    const alertsWrap = $("result-alerts-wrap");
    alertsEl.textContent = notes.filter(Boolean).join("\n");
    if (alertsWrap) {
      const hasWarn = Boolean(alertText(job)) ||
        (!isCompare && !isTransgene && (summary.n_variants_kept === 0 || summary.n_windows === 0)) ||
        Boolean(job.result_integrity?.status && job.result_integrity.status !== "present") ||
        Boolean(referenceCheck?.status && referenceCheck.status !== "sampled_compatible");
      alertsWrap.classList.toggle("hidden", !alertsEl.textContent);
      alertsWrap.classList.toggle("is-warn", hasWarn);
      alertsWrap.open = hasWarn;
      const sum = $("result-alerts-summary");
      if (sum) sum.textContent = hasWarn
        ? t("⚠ 存在质控或分析提醒（点击收起/展开）", "⚠ QC or analysis notes (click to collapse/expand)")
        : t("✓ 质控与文件检查通过 · 点击查看自检详情", "✓ QC and file checks passed · click for details");
    }
    $("res-job-name").textContent = job.name;
    const isTwoGenomes = isCompare && job.config?.compare_input_mode === "two_genomes";
    const isCompareVsRef = isCompare && (Boolean(job.config?.single_bulk_vs_ref) || job.config?.compare_input_mode === "single_vcf_vs_ref");
    const isSingleBulk = !isCompare && (job.mode === "mutmap_single" || Boolean(job.config?.single_bulk_vs_ref));
    $("res-mode-badge").textContent = getModeBadgeText(job, t);
    $("res-mode-badge").className = isCompare ? "badge purple" : "badge teal";
    const durTxt = job.duration_sec != null ? fmtDur(job.duration_sec) : "—";
    $("res-time-badge").textContent = t(
      `${job.finished_at || job.created_at} · 耗时 ${durTxt}`,
      `${job.finished_at || job.created_at} · Runtime ${durTxt}`
    );
    if ($("res-output-dir-bar") && $("res-output-dir-path")) {
      const outDir = jobDisplayDir(job);
      $("res-output-dir-bar").classList.toggle("hidden", !outDir);
      $("res-output-dir-path").textContent = outDir || "—";
      $("res-output-dir-path").title = outDir;
      const extraEl = $("res-output-dir-extra");
      if (extraEl) {
        const arch = res.upstream_vcf?.archive_path;
        if (arch) {
          extraEl.textContent = t(`VCF 归档：${arch}`, `Archived VCF: ${arch}`);
          extraEl.classList.remove("hidden");
        } else {
          extraEl.textContent = "";
          extraEl.classList.add("hidden");
        }
      }
    }

    if ($("cmp-editing-panel")) {
      $("cmp-editing-panel").classList.add("hidden");
      $("cmp-editing-panel").innerHTML = "";
    }
    if (isTransgene) {
      const tg = res.transgene || {};
      const nLines = tg.n_samples ?? summary.n_samples ?? 0;
      const nPass = tg.n_transgene_free ?? summary.n_transgene_free ?? 0;
      const nWarn = tg.n_warning ?? 0;
      const nFail = tg.n_transgene_present ?? summary.n_transgene_present ?? 0;
      const nIns = tg.n_insertion_loci ?? (tg.insertion_loci || []).length ?? 0;
      const nElems = tg.n_detected_elements ?? (tg.detected_elements || []).length ?? 0;

      $("kpi-label-1").textContent = t("待检株系", "Lines Screened");
      $("kpi-variants").textContent = nLines.toLocaleString();
      $("kpi-variants-sub").textContent = t(
        `通过 ${nPass} · 疑似 ${nWarn} · 阳性 ${nFail}`,
        `PASS ${nPass} · WARN ${nWarn} · FAIL ${nFail}`
      );

      $("kpi-label-2").textContent = t("无转基因株系 (PASS)", "Transgene-Free (PASS)");
      $("kpi-regions").textContent = nPass.toLocaleString();
      $("kpi-regions-sub").textContent = t("未检出外源转基因或骨架残留", "No exogenous transgene or backbone detected");

      $("kpi-label-3").textContent = t("植物基因组插入位点", "Genome Insertion Loci");
      $("kpi-high").textContent = nIns.toLocaleString();
      $("kpi-high-sub").textContent = t("跨界嵌合/分裂读段定位断点", "Breakpoint loci via discordant/split reads");

      $("kpi-label-4").textContent = t("检出残留元件", "Detected Elements");
      $("kpi-windows").textContent = nElems.toLocaleString();
      $("kpi-windows-sub").textContent = t("阳性/疑似株系检出的外源元件条数", "Exogenous elements hit across lines");

      state.briefReportUrl = "";
      resetBriefInteractiveFrame();
      syncSummaryReportLinks(res);
      renderFilterFunnel(res.filter_summary || []);
      renderPlotsGallery(res.plots || []);
      renderQcAndFiles(res);
      renderTransgeneResults(res);
      state.swLoadedJobId = null;
      setActiveKpiCard(null);

      switchSubtab("transgene");
      return;
    }

    if (isCompare) {
      const cmp = res.compare || {};
      const kpi = cmp.kpi || {};
      $("kpi-label-1").textContent = t("差异突变总位点", "Differential Variants");
      $("kpi-variants").textContent = (kpi.n_variants ?? 0).toLocaleString();
      $("kpi-variants-sub").textContent = `SNP ${(kpi.n_snps ?? 0).toLocaleString()} · INDEL ${(kpi.n_indels ?? 0).toLocaleString()}`;

      $("kpi-label-2").textContent = t("存在突变的基因", "Genes with variants");
      $("kpi-regions").textContent = (kpi.n_mutated_genes ?? 0).toLocaleString();
      $("kpi-regions-sub").textContent = t(
        `其中 HIGH/MODERATE 编码基因 ${(kpi.n_coding_genes ?? 0).toLocaleString()} 个`,
        `${(kpi.n_coding_genes ?? 0).toLocaleString()} coding genes with HIGH/MODERATE`
      );

      $("kpi-label-3").textContent = t("高影响破坏性突变 (HIGH)", "High-Impact Variants (HIGH)");
      $("kpi-high").textContent = (kpi.n_high_variants ?? 0).toLocaleString();
      $("kpi-high-sub").textContent = t(
        `涉及 ${(kpi.n_high_genes ?? 0).toLocaleString()} 个基因（移码/无义/剪接）`,
        `${(kpi.n_high_genes ?? 0).toLocaleString()} genes (frameshift/nonsense/splice)`
      );

      $("kpi-label-4").textContent = t("中等影响错义突变 (MODERATE)", "Moderate Missense (MODERATE)");
      $("kpi-windows").textContent = (kpi.n_moderate_variants ?? 0).toLocaleString();
      $("kpi-windows-sub").textContent = t(
        `纯合 ${(kpi.n_hom ?? 0).toLocaleString()} · 杂合 ${(kpi.n_het ?? 0).toLocaleString()}`,
        `Hom ${(kpi.n_hom ?? 0).toLocaleString()} · Het ${(kpi.n_het ?? 0).toLocaleString()}`
      );

      state.briefReportUrl = "";
      resetBriefInteractiveFrame();
      syncSummaryReportLinks(res);
      const regTb = $("regions-table")?.querySelector("tbody");
      if (regTb) regTb.innerHTML = "";
      const varTb = $("variants-table")?.querySelector("tbody");
      if (varTb) varTb.innerHTML = "";
      if ($("brief-regions-grid")) $("brief-regions-grid").innerHTML = "";
      const bsTb = $("brief-sites-table")?.querySelector("tbody");
      if (bsTb) bsTb.innerHTML = "";

      renderFilterFunnel(res.filter_summary || []);
      renderPlotsGallery(res.plots || []);
      renderCompareResults(res);
      renderPhenotypeTab(res);
      renderPrimerTabSetup(res);
      renderQcAndFiles(res);
      renderBriefTab(res);
      state.swLoadedJobId = null;
      setActiveKpiCard(null);

      switchSubtab("brief");
      return;
    }

    $("kpi-label-1").textContent = t("保留有效变异", "Retained variants");
    $("kpi-label-2").textContent = t("显著候选区间", "Candidate intervals");
    $("kpi-label-3").textContent = t("高影响候选变异 (HIGH)", "High-Impact Variants (HIGH)");
    $("kpi-label-4").textContent = t("滑动窗口数", "Sliding Windows");

    const kept = summary.n_variants_kept ?? fs.kept_variants ?? 0;
    const snps = fs.kept_snps ?? 0;
    const indels = fs.kept_indels ?? 0;
    $("kpi-variants").textContent = kept.toLocaleString();
    $("kpi-variants-sub").textContent = `SNP ${snps.toLocaleString()} · INDEL ${indels.toLocaleString()}`;

    $("kpi-regions").textContent = String(regions.length);
    const p99Count = regions.filter((r) => String(r.SIGNIFICANCE || r.significance || "").toLowerCase().includes("99")).length;
    $("kpi-regions-sub").textContent =
      p99Count > 0
        ? t(`其中 ${p99Count} 个达 p99 极显著`, `${p99Count} above the 99th percentile`)
        : t("合并超过 p95 / p99 区间", "Merged intervals exceeding p95 / p99");

    const highCnt = res.candidate_counts?.high ?? variants.filter((v) => (v.IMPACT || v.impact || "").toUpperCase() === "HIGH").length;
    const modCnt = res.candidate_counts?.moderate ?? variants.filter((v) => (v.IMPACT || v.impact || "").toUpperCase() === "MODERATE").length;
    $("kpi-high").textContent = String(highCnt);
    $("kpi-high-sub").textContent = t(`MODERATE 中等影响 ${modCnt} 个`, `${modCnt} MODERATE missense variants`);

    $("kpi-windows").textContent = (summary.n_windows ?? 0).toLocaleString();
    $("kpi-windows-sub").textContent = t(
      `输入总记录 ${(fs.total_vcf_records ?? 0).toLocaleString()} 条`,
      `${(fs.total_vcf_records ?? 0).toLocaleString()} raw VCF records`
    );

    state.briefReportUrl = res.report_url || "";
    resetBriefInteractiveFrame();
    if (res.report_url) {
      const iframe = $("report-iframe");
      if (iframe) iframe.dataset.pendingSrc = `${res.report_url}?t=${Date.now()}`;
    }
    syncSummaryReportLinks(res);

    renderFilterFunnel(res.filter_summary || []);
    renderPlotsGallery(res.plots || []);
    renderChromStatsTab(res);
    renderMultiMethodTab(res);
    renderCandidateRegionsTable(regions);
    renderPhenotypeTab(res);
    renderPrimerTabSetup(res);

    state.impactFilter = "ALL";
    state.variantSearch = "";
    state.variantPage = 1;
    state.variantPageLimit = 100;
    state.regionFilter = null;
    $("variant-search").value = "";
    $("region-filter-chip").classList.add("hidden");
    document.querySelectorAll("#impact-filter-group .filter-pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.impact === "ALL");
    });
    state.pendingVariants = true;
    renderQcAndFiles(res);
    renderBriefTab(res);
    state.swLoadedJobId = null;
    setActiveKpiCard(null);

    switchSubtab("brief");
  }

  function syncSummaryReportLinks(res = state.activeJobResults) {
    const dlBtn = $("btn-download-report");
    const pvBtn = $("btn-preview-report");
    if (!dlBtn && !pvBtn) return;
    if (!res) {
      if (dlBtn) dlBtn.classList.add("hidden");
      if (pvBtn) pvBtn.classList.add("hidden");
      return;
    }
    const langParam = isEn() ? "en" : "zh";
    const dlUrl = res.summary_report_download_url
      ? `${res.summary_report_download_url}&lang=${langParam}`
      : res.report_url || "";
    if (dlBtn) {
      if (dlUrl) {
        dlBtn.href = dlUrl;
        dlBtn.classList.remove("hidden");
      } else {
        dlBtn.classList.add("hidden");
      }
    }
    const pvUrl = res.summary_report_url
      ? `${res.summary_report_url}?lang=${langParam}`
      : res.report_url || "";
    if (pvBtn) {
      if (pvUrl) {
        pvBtn.href = pvUrl;
        pvBtn.classList.remove("hidden");
      } else {
        pvBtn.classList.add("hidden");
      }
    }
  }

  function renderFilterFunnel(rows) {
    const labelMap = {
      total_vcf_records: ["输入 VCF 变异总数", "total"],
      kept_variants: ["通过全部过滤（保留差异/有效位点）", "kept"],
      kept_snps: ["  └ 保留 SNP", "sub"],
      kept_indels: ["  └ 保留 INDEL", "sub"],
      discard_low_qual: ["丢弃：低于最小变异质量 (QUAL)", "discard"],
      discard_missing_gt: ["丢弃：基因型缺失 (./.)", "discard"],
      discard_low_depth: ["丢弃：低于最小测序深度 (DP)", "discard"],
      discard_same_genotype: ["剔除：待测材料与野生型基因型相同（共有背景）", "discard"],
      discard_wt_only_scope: ["剔除：野生型独有位点（材料与参考一致）", "discard"],
      discard_zygosity: ["过滤：不满足纯合/杂合限定条件", "discard"],
      discard_indel: ["过滤：未启用 INDEL 纳入", "discard"],
      discard_low_af: ["过滤：ALT 等位基因支持率未达阈值", "discard"],
      discard_non_ems: ["过滤：非经典 EMS 转换（非 G>A / C>T）", "discard"],
      discard_non_biallelic: ["丢弃：非双等位 / 多等位", "discard"],
      discard_missing_ad: ["丢弃：缺少 AD 深度字段", "discard"],
      discard_not_homozygous: ["丢弃：亲本非纯合 (非 0/0 或 1/1)", "discard"],
      discard_monomorphic: ["丢弃：单态位点（突变池无变异）", "discard"],
      discard_fixed_alt: ["丢弃：双池固定 ALT（背景差异）", "discard"],
      discard_depth: ["丢弃：测序深度越界 (-d/-D)", "discard"],
      discard_min_snpindex: ["丢弃：低于最小 SNP-index (-m)", "discard"],
      discard_strand_bias: ["丢弃：链偏好性过滤 (-S)", "discard"],
    };

    if (!rows.length) {
      $("funnel-chart").innerHTML = `<div class="muted">无过滤统计记录</div>`;
      return;
    }

    const totalRow = rows.find((r) => r.stage === "total_vcf_records");
    const total = totalRow ? Math.max(1, parseInt(totalRow.count, 10)) : 1;
    $("funnel-total-text").textContent = `总计读取 ${total.toLocaleString()} 条 VCF 记录`;

    $("funnel-chart").innerHTML = rows
      .filter((r) => parseInt(r.count || "0", 10) > 0 || r.stage === "kept_variants" || r.stage === "total_vcf_records")
      .map((r) => {
        const cnt = parseInt(r.count || "0", 10);
        const pct = parseFloat(r.percent || "0");
        const [label, cls] = labelMap[r.stage] || [r.stage, "discard"];
        const width = Math.min(100, Math.max(0.5, (cnt / total) * 100));
        return `
          <div class="funnel-row">
            <div class="funnel-label">${escapeHtml(label)}</div>
            <div class="funnel-bar-bg">
              <div class="funnel-bar-fill ${cls}" style="width:${width.toFixed(2)}%"></div>
            </div>
            <div class="funnel-num">${cnt.toLocaleString()} (${pct.toFixed(1)}%)</div>
          </div>`;
      })
      .join("");
  }

  function renderPlotsGallery(plots) {
    const el = $("plots-gallery");
    if (!plots.length) {
      el.innerHTML = `<div class="muted">本次任务未生成静态图表。</div>`;
      return;
    }
    el.innerHTML = plots
      .map((p) => {
        const body = p.is_image
          ? `<img src="${escapeHtml(p.url)}" alt="${escapeHtml(p.title)}" loading="lazy" decoding="async" data-zoom-url="${escapeHtml(p.url)}" data-zoom-title="${escapeHtml(p.title)} (${escapeHtml(p.filename)})" />`
          : `<div style="padding:28px;">矢量文档 <code>${escapeHtml(p.filename)}</code>（${formatBytes(p.size_bytes)}）<br/><br/><a class="btn btn-primary btn-sm" href="${escapeHtml(p.url)}" target="_blank">打开 / 下载文档</a></div>`;
        return `
          <div class="plot-card">
            <div class="plot-card-head">
              <span>${escapeHtml(p.title)} <span class="muted">(${escapeHtml(p.filename)})</span></span>
              <a class="btn btn-secondary btn-sm" href="${escapeHtml(p.url)}" download="${escapeHtml(p.filename)}">下载原图</a>
              ${/^(delta_)?snp_index(_manhattan)?\./.test(p.filename) ? `<a class="btn btn-tinted btn-sm" href="/api/jobs/${encodeURIComponent(state.activeJobId || "")}/plots/export?kind=${/manhattan/.test(p.filename) ? "manhattan" : "chromosomes"}&fmt=pdf&dpi=300" download>PDF 矢量</a><a class="btn btn-tinted btn-sm" href="/api/jobs/${encodeURIComponent(state.activeJobId || "")}/plots/export?kind=${/manhattan/.test(p.filename) ? "manhattan" : "chromosomes"}&fmt=svg&dpi=300" download>SVG 矢量</a>` : ""}
            </div>
            <div class="plot-card-body">${body}</div>
          </div>`;
      })
      .join("");

    el.querySelectorAll("img[data-zoom-url]").forEach((img) => {
      img.addEventListener("click", () => {
        openLightbox(img.dataset.zoomUrl, img.dataset.zoomTitle);
      });
    });
  }

  function clearRegionFilter() {
    state.regionFilter = null;
    $("region-filter-chip").classList.add("hidden");
    $("regions-table").querySelectorAll("tbody tr").forEach((tr) => tr.classList.remove("selected-row"));
    renderCandidateVariantsTable();
  }

  function renderCandidateRegionsTable(regions) {
    const tbl = $("regions-table");
    $("regions-count-text").textContent = `共 ${regions.length} 个显著区间`;
    if (!regions.length) {
      tbl.querySelector("thead").innerHTML = "";
      tbl.querySelector("tbody").innerHTML = `<tr><td class="muted" style="padding:16px;">未检出超过 p95 阈值的候选区间。</td></tr>`;
      return;
    }
    const cols = Object.keys(regions[0]);
    tbl.querySelector("thead").innerHTML = `<tr>${cols.map((c) => `<th>${escapeHtml(c)}</th>`).join("")}</tr>`;
    tbl.querySelector("tbody").innerHTML = regions
      .map(
        (row, idx) =>
          `<tr data-region-idx="${idx}">${cols
            .map((c) => {
              const v = row[c] ?? "";
              if (c.toUpperCase() === "SIGNIFICANCE") {
                const cls = String(v).toLowerCase().includes("99") ? "high" : "moderate";
                return `<td><span class="badge ${cls}">${escapeHtml(v)}</span></td>`;
              }
              return `<td>${escapeHtml(v)}</td>`;
            })
            .join("")}</tr>`
      )
      .join("");

    // 点击候选区间行联动筛选下方变异表
    tbl.querySelectorAll("tbody tr[data-region-idx]").forEach((tr) => {
      tr.addEventListener("click", () => {
        const idx = parseInt(tr.dataset.regionIdx, 10);
        const reg = regions[idx];
        if (!reg) return;
        const chrom = String(reg.CHROM || reg.chrom || "");
        const start = parseInt(reg.START || reg.start || "0", 10);
        const end = parseInt(reg.END || reg.end || "0", 10);

        if (state.regionFilter && state.regionFilter.chrom === chrom && state.regionFilter.start === start && state.regionFilter.end === end) {
          clearRegionFilter();
          return;
        }
        state.regionFilter = { chrom, start, end };
        tbl.querySelectorAll("tbody tr").forEach((r) => r.classList.toggle("selected-row", r === tr));
        $("region-filter-text").textContent = `已锁定区间：${chrom}:${start.toLocaleString()}–${end.toLocaleString()}`;
        $("region-filter-chip").classList.remove("hidden");
        renderCandidateVariantsTable();
      });
    });
  }

  async function renderCandidateVariantsTable() {
    state.pendingVariants = false;
    const jobId = state.activeJobId;
    const impact = state.impactFilter || "ALL";
    const kw = state.variantSearch || "";
    const rf = state.regionFilter;
    const tbl = $("variants-table");

    if (jobId && state.activeJobResults?.job?.mode !== "compare") {
      const reqId = ++state.variantReqSeq;
      const params = new URLSearchParams({
        impact,
        search: kw,
        page: String(state.variantPage || 1),
        page_size: "100",
      });
      if (rf) {
        params.set("chrom", rf.chrom);
        params.set("start", String(rf.start));
        params.set("end", String(rf.end));
      }
      try {
        const res = await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/candidate-variants?${params.toString()}`);
        if (reqId !== state.variantReqSeq || jobId !== state.activeJobId) return;
        const items = res.items || [];
        const total = Number(res.total || 0);
        const totalAll = Number(res.total_unfiltered || total);
        const pg = Number(res.page || 1);
        const totalPages = Math.max(1, Number(res.total_pages || 1));
        state.variantPage = pg;
        state.variantTotalPages = totalPages;
        state.filteredVariants = items;

        const startIdx = total > 0 ? (pg - 1) * 100 + 1 : 0;
        const endIdx = total > 0 ? Math.min(total, startIdx + items.length - 1) : 0;
        $("variants-count-bar").textContent = t(
          `显示 ${startIdx}–${endIdx} / 共 ${total.toLocaleString()} 条匹配（总计 ${totalAll.toLocaleString()} 条）`,
          `Showing ${startIdx}–${endIdx} of ${total.toLocaleString()} matched (${totalAll.toLocaleString()} total)`
        );

        if (!items.length) {
          tbl.querySelector("thead").innerHTML = "";
          tbl.querySelector("tbody").innerHTML = `<tr><td class="muted" style="padding:16px;">${escapeHtml(t("当前筛选条件下无匹配变异。", "No matching variants."))}</td></tr>`;
          return;
        }
        const cols = (res.columns && res.columns.length) ? res.columns : Object.keys(items[0]);
        tbl.querySelector("thead").innerHTML = `<tr>${cols.map((c) => `<th>${escapeHtml(c)}</th>`).join("")}<th>验证标记</th></tr>`;
        const pagerHtml = totalPages > 1
          ? `<tr class="variants-more-row"><td colspan="${cols.length + 1}" style="text-align:center;padding:12px;">
               <button type="button" class="btn btn-secondary btn-sm" id="btn-variants-prev" ${pg <= 1 ? "disabled" : ""}>${t("上一页", "Prev")}</button>
               <span class="muted" style="margin:0 12px;">${t(`第 ${pg} / ${totalPages} 页`, `Page ${pg} / ${totalPages}`)}</span>
               <button type="button" class="btn btn-secondary btn-sm" id="btn-variants-next" ${pg >= totalPages ? "disabled" : ""}>${t("下一页", "Next")}</button>
             </td></tr>`
          : "";
        tbl.querySelector("tbody").innerHTML =
          items
            .map(
              (row, rIdx) =>
                `<tr>${cols
                  .map((c) => {
                    const up = c.toUpperCase();
                    const v = row[c] ?? "";
                    if (up === "IMPACT") {
                      const low = String(v).toLowerCase();
                      return `<td><span class="badge ${escapeHtml(low)}">${escapeHtml(v)}</span></td>`;
                    }
                    if (up === "REF" || up === "ALT") {
                      return `<td>${renderColoredBases(v)}</td>`;
                    }
                    if (up === "SIGNIFICANCE") {
                      const cls = String(v).toLowerCase().includes("99") ? "high" : String(v).toLowerCase().includes("95") ? "moderate" : "";
                      return cls ? `<td><span class="badge ${cls}">${escapeHtml(v)}</span></td>` : `<td>${escapeHtml(v)}</td>`;
                    }
                    const copy = ["GENE", "GENE_ID"].includes(up) ? copyValueButton(v) : ["POS", "POSI"].includes(up) && (row.CHROM || row.chrom) ? copyValueButton(`${row.CHROM || row.chrom}:${v}`) : "";
                    const phSym = ["GENE", "GENE_ID"].includes(up) ? String(row.PHENO_SYMBOL || "").trim() : "";
                    const phSymTag = phSym && !String(v || "").toLowerCase().includes(phSym.toLowerCase())
                      ? ` <span class="mini-tag crop-tag">${escapeHtml(phSym)}</span>`
                      : "";
                    return `<td>${escapeHtml(v)}${phSymTag} ${copy}</td>`;
                  })
                  .join("")}<td><button type="button" class="btn-table-action" data-primer-row="${rIdx}">设计引物 →</button></td></tr>`
            )
            .join("") + pagerHtml;

        if ($("btn-variants-prev")) {
          $("btn-variants-prev").addEventListener("click", () => {
            if (state.variantPage > 1) {
              state.variantPage -= 1;
              renderCandidateVariantsTable();
            }
          });
        }
        if ($("btn-variants-next")) {
          $("btn-variants-next").addEventListener("click", () => {
            if (state.variantPage < state.variantTotalPages) {
              state.variantPage += 1;
              renderCandidateVariantsTable();
            }
          });
        }
        tbl.querySelectorAll("button[data-primer-row]").forEach((btn) => {
          btn.addEventListener("click", (e) => {
            e.stopPropagation();
            const rIdx = parseInt(btn.dataset.primerRow, 10);
            if (items[rIdx]) openPrimerDesignerForVariant(items[rIdx]);
          });
        });
        return;
      } catch (err) {
        if (reqId !== state.variantReqSeq || jobId !== state.activeJobId) return;
        toast(t(`分页接口请求失败（${err?.message || "未知错误"}），当前仅显示前 2000 条预览。`, `Table query failed (${err?.message || "error"}); showing 2,000-row preview only.`), "warn");
      }
    }

    const all = state.activeJobResults?.candidate_variants || [];

    const filtered = all.filter((row) => {
      const imp = (row.IMPACT || row.impact || "").toUpperCase();
      if (impact !== "ALL" && imp !== impact) return false;
      if (rf) {
        const rc = String(row.CHROM || row.chrom || "");
        const pos = parseInt(row.POSI || row.POS || "0", 10);
        if (rc !== rf.chrom || pos < rf.start || pos > rf.end) return false;
      }
      if (kw) {
        const joined = Object.values(row).join(" ").toLowerCase();
        if (!joined.includes(kw)) return false;
      }
      return true;
    });

    state.filteredVariants = filtered;
    $("variants-count-bar").textContent = t(
      `接口回退预览：显示 ${filtered.length.toLocaleString()} / ${all.length.toLocaleString()} 条（仅限前 ${all.length.toLocaleString()} 条预览）`,
      `Preview fallback: ${filtered.length.toLocaleString()} / ${all.length.toLocaleString()} (first ${all.length.toLocaleString()} only)`
    );

    if (!filtered.length) {
      tbl.querySelector("thead").innerHTML = "";
      tbl.querySelector("tbody").innerHTML = `<tr><td class="muted" style="padding:16px;">${escapeHtml(t("当前筛选条件下无匹配变异。", "No matching variants."))}</td></tr>`;
      return;
    }

    const cols = Object.keys(filtered[0]);
    tbl.querySelector("thead").innerHTML = `<tr>${cols.map((c) => `<th>${escapeHtml(c)}</th>`).join("")}<th>验证标记</th></tr>`;
    const limit = Math.max(100, Number(state.variantPageLimit || 100));
    const displayRows = filtered.slice(0, limit);
    const footerHtml =
      filtered.length > displayRows.length
        ? `<tr class="variants-more-row"><td colspan="${cols.length + 1}" style="text-align:center;padding:12px;">
             <span class="muted" style="margin-right:10px;">${t(`已渲染前 ${displayRows.length} / ${filtered.length} 条`, `Showing ${displayRows.length} of ${filtered.length}`)}</span>
             <button type="button" class="btn btn-secondary btn-sm" id="btn-variants-more">${t("显示更多 (+100)", "Show +100 more")}</button>
             ${limit < 500 && filtered.length > 100 ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-variants-500" style="margin-left:6px;">${t("展开至前 500 条", "Expand to 500")}</button>` : ""}
           </td></tr>`
        : "";
    tbl.querySelector("tbody").innerHTML =
      displayRows
        .map(
          (row, rIdx) =>
            `<tr>${cols
              .map((c) => {
                const up = c.toUpperCase();
                const v = row[c] ?? "";
                if (up === "IMPACT") {
                  const low = String(v).toLowerCase();
                  return `<td><span class="badge ${escapeHtml(low)}">${escapeHtml(v)}</span></td>`;
                }
                if (up === "REF" || up === "ALT") {
                  return `<td>${renderColoredBases(v)}</td>`;
                }
                if (up === "SIGNIFICANCE") {
                  const cls = String(v).toLowerCase().includes("99") ? "high" : String(v).toLowerCase().includes("95") ? "moderate" : "";
                  return cls ? `<td><span class="badge ${cls}">${escapeHtml(v)}</span></td>` : `<td>${escapeHtml(v)}</td>`;
                }
                return `<td>${escapeHtml(v)}</td>`;
              })
              .join("")}<td><button type="button" class="btn-table-action" data-primer-row="${rIdx}">设计引物 →</button></td></tr>`
        )
        .join("") + footerHtml;

    if ($("btn-variants-more")) {
      $("btn-variants-more").addEventListener("click", () => {
        state.variantPageLimit = limit + 100;
        renderCandidateVariantsTable();
      });
    }
    if ($("btn-variants-500")) {
      $("btn-variants-500").addEventListener("click", () => {
        state.variantPageLimit = Math.max(limit, 500);
        renderCandidateVariantsTable();
      });
    }

    tbl.querySelectorAll("button[data-primer-row]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const rIdx = parseInt(btn.dataset.primerRow, 10);
        if (displayRows[rIdx]) openPrimerDesignerForVariant(displayRows[rIdx]);
      });
    });
  }

  function exportFilteredVariantsCsv() {
    const jobId = state.activeJobId;
    if (jobId && state.activeJobResults?.job?.mode !== "compare") {
      const params = new URLSearchParams({
        impact: state.impactFilter || "ALL",
        search: state.variantSearch || "",
      });
      if (state.regionFilter) {
        params.set("chrom", state.regionFilter.chrom);
        params.set("start", String(state.regionFilter.start));
        params.set("end", String(state.regionFilter.end));
      }
      window.location.href = `/api/jobs/${encodeURIComponent(jobId)}/candidate-variants/export?${params.toString()}`;
      return;
    }
    const rows = state.filteredVariants || [];
    if (!rows.length) {
      toast("当前没有可导出的筛选记录", "error");
      return;
    }
    const cols = Object.keys(rows[0]);
    const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const lines = [cols.map(esc).join(",")];
    rows.forEach((r) => lines.push(cols.map((c) => esc(r[c])).join(",")));
    const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `mutmap_candidate_variants_${state.impactFilter}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function renderQcAndFiles(res) {
    const summary = res.summary || {};
    const qc = res.qc || {};

    const diagObj = qc.diagnostics || {};
    const diags = Array.isArray(diagObj) ? diagObj : (diagObj.warnings || []);
    const diagEl = $("qc-diagnostics-list");
    const recRange = !Array.isArray(diagObj) && Array.isArray(diagObj.recommended_depth_range)
      ? `<div class="check-row ok"><span class="check-icon">i</span><div><strong>建议测序深度范围</strong>：${diagObj.recommended_depth_range[0]}× – ${diagObj.recommended_depth_range[1]}×</div></div>`
      : "";
    if (!diags.length) {
      diagEl.innerHTML = `<div class="check-row ok"><span class="check-icon">✓</span><div>全部 QC 指标正常，未发现异常告警。</div></div>${recRange}`;
    } else {
      diagEl.innerHTML =
        diags
          .map((d) => {
            if (typeof d === "string") {
              return `<div class="check-row warn"><span class="check-icon">!</span><div>${escapeHtml(d)}</div></div>`;
            }
            const sev = String(d.severity || d.level || "warn").toLowerCase();
            const cls = sev.includes("err") || sev.includes("crit") ? "error" : sev.includes("warn") ? "warn" : "ok";
            const icon = cls === "error" ? "✕" : cls === "warn" ? "!" : "✓";
            const msg = (isEn() && d.message_en) || d.message || d.detail || d.suggestion || JSON.stringify(d);
            const tip = d.suggestion && d.message ? `<div class="muted" style="margin-top:2px;">建议：${escapeHtml(d.suggestion)}</div>` : "";
            return `
              <div class="check-row ${cls}">
                <span class="check-icon">${icon}</span>
                <div><strong>${escapeHtml(d.code || d.parameter || d.category || "诊断")}</strong>：${escapeHtml(msg)}${tip}</div>
              </div>`;
          })
          .join("") + recRange;
    }

    if (res.reference_qc) {
      const q = res.reference_qc;
      const row = document.createElement("div");
      row.className = "check-row ok";
      row.textContent = t("参考核验：抽样 REF 与坐标兼容（不等于完整组装身份认证）", "Reference QC: sampled REF and coordinates compatible (not proof of assembly identity)") + ` · ${q.checked_ref} REF · ${q.observed_contigs} contigs`;
      diagEl.prepend(row);
    }
    if (res.exome_qc && Array.isArray(res.exome_qc.samples)) {
      const eq = res.exome_qc;
      const lowHit = eq.samples.some((s) => Number(s.on_target_pct || 0) < 30);
      const eqRow = document.createElement("div");
      eqRow.className = `check-row ${lowHit ? "warn" : "ok"}`;
      const summaryTxt = eq.samples
        .map((s) => `${s.label}: On-target ${s.on_target_pct}% · ${s.mean_depth}× · ≥10× ${s.pct_ge_10x}%`)
        .join(" | ");
      eqRow.textContent = (lowHit ? t("外显子捕获警告（靶区命中率偏低 <30%）：", "Exome QC warning (<30% on-target): ") : t("外显子捕获 QC：", "Exome Capture QC: ")) + summaryTxt;
      diagEl.prepend(eqRow);
    }
    const depths = (qc.variant && qc.variant.depths) || {};
    const winQc = qc.window || {};
    const ann = summary.annotation_stats || {};
    const kvItems = [];
    Object.entries(depths).forEach(([sampleKey, st]) => {
      if (st && st.median != null) {
        kvItems.push({
          k: `${sampleKey} 测序深度（中位 / 均值）`,
          v: `${st.median}× / ${st.mean}× (P5–P95: ${st.p5}–${st.p95})`,
        });
      }
    });
    if (winQc.window_kb != null) {
      kvItems.push({
        k: "滑窗密度（每窗中位变异数 / 空窗率）",
        v: `${winQc.median_variants_per_window ?? "—"} 个/窗 · 空窗 ${winQc.pct_empty_windows ?? 0}%`,
      });
    }
    if (qc.contig_n50_bp) kvItems.push({ k: "基因组 Contig N50", v: `${Number(qc.contig_n50_bp).toLocaleString()} bp` });
    if (qc.n_contigs) kvItems.push({ k: "Contig 总数", v: String(qc.n_contigs) });
    if (ann.loaded_transcripts != null) {
      kvItems.push({ k: "加载转录本（编码）", v: `${ann.loaded_transcripts} (${ann.loaded_coding_transcripts ?? 0})` });
      if (ann.ref_checked != null) {
        kvItems.push({ k: "FASTA 参考碱基校验", v: `抽检 ${ann.ref_checked} 处，失配 ${ann.ref_mismatches ?? 0} 处` });
      }
      if (ann.gff_file) {
        kvItems.push({ k: "基因注释文件", v: ann.gff_file });
      }
    }
    if (res.exome_qc && Array.isArray(res.exome_qc.samples)) {
      const eq = res.exome_qc;
      const targetMb = (Number(eq.target_bp || 0) / 1e6).toFixed(2);
      kvItems.push({
        k: t("外显子靶区规模与上限", "Exome Target Size & Max Depth"),
        v: `${targetMb} Mb (${eq.target_genome_pct ?? 0}% of genome) · -d ${eq.mpileup_max_depth || 2000}${eq.skip_markdup ? " · 扩增子(免去重)" : ""}`,
      });
      eq.samples.forEach((s) => {
        kvItems.push({
          k: `${s.label} ${t("外显子捕获统计", "Exome Capture Stats")}`,
          v: `On-target ${s.on_target_pct}% · ${t("均深", "Mean")} ${s.mean_depth}× · ≥10× ${s.pct_ge_10x}% · ≥20× ${s.pct_ge_20x}%`,
        });
      });
    }
    if (res.job?.mode === "compare" && res.compare) {
      const cmp = res.compare;
      const ck = cmp.kpi || {};
      kvItems.push({ k: "对照样本映射", v: `${cmp.wt_sample_name} vs ${cmp.target_sample_name}` });
      kvItems.push({ k: "碱基替换特征", v: `Ti/Tv = ${ck.ti_tv ?? "N/A"} · G>A/C>T ${ck.ems_pct ?? 0}%` });
    }
    $("qc-metrics-summary").innerHTML = kvItems.length
      ? kvItems.map((it) => `<div class="kv-item"><div class="kv-k">${escapeHtml(it.k)}</div><div class="kv-v">${escapeHtml(it.v)}</div></div>`).join("")
      : `<div class="muted">暂无额外深度/注释统计</div>`;

    if (res.job?.mode === "compare" && res.compare) {
      const flt = res.compare.filters || {};
      const cmpParamRows = [
        ["对比输入方式", res.compare.input_mode || "joint_vcf", "按实验数据形态匹配野生型与待测材料"],
        ["最小测序深度 (DP)", `${flt.min_depth ?? 5}×`, "过滤低覆盖位点，降低测序假阳性"],
        ["最小变异质量 (QUAL)", String(flt.min_qual ?? 20), "剔除低质量检出位点（QUAL 缺失时自动放行）"],
        ["待测材料最小 ALT 比例", String(flt.min_alt_af ?? 0.2), "含 AD 字段时过滤低频测序噪声"],
        ["基因型纯杂合筛选", String(flt.zygosity_filter || "all"), "all=全部 / hom_only=仅纯合 / het_only=仅杂合"],
        ["差异比较方向", String(flt.diff_scope || "target_mutations"), "target_mutations=待测材料新增突变 / all_diff=含 WT 独有"],
        ["包含 INDEL / 仅限 EMS", `INDEL=${flt.include_indel ? "开" : "关"} · EMS=${flt.ems_only ? "仅 G>A/C>T" : "全类型"}`, "控制移码缺失纳入与 EMS 转换筛查"],
      ];
      $("autoparams-table").querySelector("tbody").innerHTML = cmpParamRows
        .map(
          ([label, val, desc]) => `
          <tr>
            <td><strong>${escapeHtml(label)}</strong></td>
            <td><code>${escapeHtml(val)}</code></td>
            <td><code>${escapeHtml(val)}</code></td>
            <td>${escapeHtml(desc)}</td>
          </tr>`
        )
        .join("");
      $("repro-cmd-box").textContent =
        `# SeqFree 材料对比模式（纯 Python 原生）\n` +
        `# 输入模式: ${res.compare.input_mode} | 对照: ${res.compare.wt_sample_name} vs ${res.compare.target_sample_name}\n` +
        `# 过滤参数: min_depth=${flt.min_depth ?? 5}, min_qual=${flt.min_qual ?? 20}, min_alt_af=${flt.min_alt_af ?? 0.2}, zygosity=${flt.zygosity_filter || "all"}, include_indel=${Boolean(flt.include_indel)}, ems_only=${Boolean(flt.ems_only)}`;
    } else {
      const reqP = summary.parameters_requested || {};
      const resP = summary.parameters_resolved || {};
      const reasons = summary.auto_parameter_reasons || {};
      const keys = ["min_depth", "max_depth", "window", "step", "min_contig_len", "null_method", "seed"];
      const nameZh = {
        min_depth: "最小深度 (-d)",
        max_depth: "最大深度 (-D)",
        window: "滑窗大小 kb (-w)",
        step: "滑窗步长 kb (-s)",
        min_contig_len: "最短 Contig 长度 (--min-contig-len)",
        null_method: "显著性阈值算法 (--null-method)",
        seed: "随机种子 (--seed)",
      };
      $("autoparams-table").querySelector("tbody").innerHTML = keys
        .map(
          (k) => `
          <tr>
            <td><strong>${escapeHtml(nameZh[k] || k)}</strong></td>
            <td><code>${escapeHtml(reqP[k] ?? "—")}</code></td>
            <td><code>${escapeHtml(resP[k] ?? "—")}</code></td>
            <td>${escapeHtml(reasons[k] || "—")}</td>
          </tr>`
        )
        .join("");

      $("repro-cmd-box").textContent = summary.reproducible_command || "（无记录）";
    }

    if ($("qc-output-dir-path")) {
      $("qc-output-dir-path").textContent = jobDisplayDir(res.job);
    }
    const files = res.files || [];
    $("export-files-list").innerHTML = files
      .map(
        (f) => `
        <a class="file-item" href="${escapeHtml(f.url)}" download="${escapeHtml(f.filename)}" title="点击下载 ${escapeHtml(f.rel_path)}">
          <span class="file-rel">${escapeHtml(f.rel_path)}</span>
          <span class="muted">${formatBytes(f.size_bytes)}</span>
        </a>`
      )
      .join("");
  }

  /* ==================== 多算法 BSA 交叉验证交互图谱与共识表 ==================== */
  function traceSmoothPoints(ctx, pts) {
    const n = pts.length;
    if (n === 0) return;
    ctx.moveTo(pts[0][0], pts[0][1]);
    if (n === 1) return;
    if (n === 2) {
      ctx.lineTo(pts[1][0], pts[1][1]);
      return;
    }
    const dx = new Array(n - 1);
    const dy = new Array(n - 1);
    const m = new Array(n - 1);
    for (let i = 0; i < n - 1; i++) {
      dx[i] = pts[i + 1][0] - pts[i][0];
      dy[i] = pts[i + 1][1] - pts[i][1];
      m[i] = Math.abs(dx[i]) > 1e-6 ? dy[i] / dx[i] : 0;
    }
    const t = new Array(n);
    t[0] = m[0];
    t[n - 1] = m[n - 2];
    for (let i = 1; i < n - 1; i++) {
      if (m[i - 1] * m[i] <= 0) t[i] = 0;
      else {
        const w1 = 2 * dx[i] + dx[i - 1];
        const w2 = dx[i] + 2 * dx[i - 1];
        t[i] = (w1 + w2) / (w1 / m[i - 1] + w2 / m[i]);
      }
    }
    for (let i = 0; i < n - 1; i++) {
      const step = dx[i];
      if (Math.abs(step) <= 1e-6) {
        ctx.lineTo(pts[i + 1][0], pts[i + 1][1]);
      } else {
        ctx.bezierCurveTo(
          pts[i][0] + step / 3,
          pts[i][1] + (t[i] * step) / 3,
          pts[i + 1][0] - step / 3,
          pts[i + 1][1] - (t[i + 1] * step) / 3,
          pts[i + 1][0],
          pts[i + 1][1]
        );
      }
    }
  }

  function renderMultiMethodTab(res) {
    const mm = res.multi_method;
    if (!mm || !mm.enabled) {
      $("mm-empty-msg").classList.remove("hidden");
      $("mm-content").classList.add("hidden");
      return;
    }
    $("mm-empty-msg").classList.add("hidden");
    $("mm-content").classList.remove("hidden");

    const mc = mm.method_counts || {};
    $("mm-cnt-snp").textContent = String(mc.snp_index_regions ?? 0);
    $("mm-cnt-gp").textContent = String(mc.g_prime_regions ?? 0);
    $("mm-cnt-ed").textContent = String(mc.ed4_regions ?? 0);
    $("mm-cnt-cons3").textContent = String(mc.consensus_3_of_3 ?? 0);

    const th = mm.thresholds || {};
    $("mm-thresh-summary").textContent =
      `G' FDR 0.05 阈值 ≈ ${th.g_prime_fdr05 ?? "—"} · FDR 0.01 ≈ ${th.g_prime_fdr01 ?? "—"} · ED⁴ 阈值 = ${th.ed4_cutoff ?? "—"}`;

    const dlBtn = $("btn-mm-download-plot");
    const mmPlot = (res.plots || []).find((p) => p.filename.includes("multi_method"));
    if (mmPlot && dlBtn) {
      bindDownloadAnchor("btn-mm-download-plot", mmPlot.url);
      dlBtn.download = mmPlot.filename;
    } else if (dlBtn) {
      bindDownloadAnchor("btn-mm-download-plot", null);
      dlBtn.removeAttribute("download");
    }

    // 染色体切换胶囊（优先选中含最高置信共识区的染色体）
    const chroms = mm.chroms || [];
    const cons = mm.consensus_regions || [];
    state.mmSelectedChrom = cons.length ? cons[0].CHROM : (chroms[0] || null);
    const pillsEl = $("mm-chr-pills");
    pillsEl.innerHTML = chroms
      .map((c) => `<button type="button" class="mm-chr-pill${c === state.mmSelectedChrom ? " active" : ""}" data-mm-chr="${escapeHtml(c)}">${escapeHtml(c)}</button>`)
      .join("");
    pillsEl.querySelectorAll(".mm-chr-pill").forEach((b) => {
      b.addEventListener("click", () => {
        state.mmSelectedChrom = b.dataset.mmChr;
        pillsEl.querySelectorAll(".mm-chr-pill").forEach((x) => x.classList.toggle("active", x === b));
        drawMultiMethodCanvas();
      });
    });

    // 共识区间表
    const tbl = $("mm-consensus-table");
    if (!cons.length) {
      tbl.querySelector("thead").innerHTML = "";
      tbl.querySelector("tbody").innerHTML = `<tr><td class="muted" style="padding:16px;">三种算法均未检出显著候选区间。</td></tr>`;
    } else {
      const headers = [
        ["CONFIDENCE", t("最高窗口一致性", "Maximum window concordance")],
        ["CHROM", "染色体"],
        ["START", "起始 (bp)"],
        ["END", "终止 (bp)"],
        ["CORE_SEGMENTS", t("核心窗口范围及支持", "Core window footprints / support")],
        ["SPAN_KB", "跨度 (kb)"],
        ["METHODS", "支持算法"],
        ["PEAK_SNPINDEX", "峰值 SNP-index"],
        ["PEAK_G_PRIME", "峰值 G'"],
        ["MIN_G_FDR", "最小 G' FDR"],
        ["PEAK_ED4", "峰值 ED⁴"],
        ["N_HIGH", "HIGH 变异"],
        ["CANDIDATE_GENES", "候选基因"],
      ];
      tbl.querySelector("thead").innerHTML = `<tr>${headers.map(([, zh]) => `<th>${escapeHtml(zh)}</th>`).join("")}</tr>`;
      tbl.querySelector("tbody").innerHTML = cons
        .map((r) => {
          const cls = r.N_METHODS === 3 ? "ok" : (r.N_METHODS === 2 ? "moderate" : "modifier");
          return `<tr>
            <td><span class="badge ${cls}">${escapeHtml(r.CONFIDENCE)}</span></td>
            <td><strong>${escapeHtml(r.CHROM)}</strong></td>
            <td>${Number(r.START).toLocaleString()}</td>
            <td>${Number(r.END).toLocaleString()}</td>
            <td>${escapeHtml((r.CORE_SEGMENTS || []).map(s => `${s.start.toLocaleString()}–${s.end.toLocaleString()} (${s.methods.join(" + ")})`).join("; ") || t("旧版未记录", "Not recorded"))}</td>
            <td>${escapeHtml(r.SPAN_KB)}</td>
            <td>${escapeHtml(r.METHODS)}</td>
            <td>${escapeHtml(r.PEAK_SNPINDEX)}</td>
            <td>${escapeHtml(r.PEAK_G_PRIME)}</td>
            <td><code>${escapeHtml(r.MIN_G_FDR)}</code></td>
            <td>${escapeHtml(r.PEAK_ED4)}</td>
            <td>${r.N_HIGH > 0 ? `<span class="badge high">${r.N_HIGH}</span>` : "0"}</td>
            <td>${escapeHtml(r.CANDIDATE_GENES || "—")}</td>
          </tr>`;
        })
        .join("");
    }
  }

  function drawMultiMethodCanvas(hoverIndex = -1) {
    const mm = state.activeJobResults?.multi_method;
    const canvas = $("mm-canvas");
    if (!mm || !canvas || !state.mmSelectedChrom) return;
    const ser = mm.series_by_chr?.[state.mmSelectedChrom];
    if (!ser || !ser.pos || !ser.pos.length) return;

    const dpr = Math.max(window.devicePixelRatio || 1, 2);
    const rect = canvas.getBoundingClientRect();
    const w = Math.max(480, Math.round(rect.width || 960));
    const h = 460;
    canvas.style.height = `${h}px`;
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const font = '-apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI Variable", "Segoe UI", "Microsoft YaHei UI", sans-serif';
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, w, h);

    const pad = { l: 64, r: 22, t: 22, b: 34 };
    const plotW = w - pad.l - pad.r;
    const gap = 28;
    const bandH = (h - pad.t - pad.b - gap * 2) / 3;

    const maxPos = Math.max(ser.length || 1, ser.pos[ser.pos.length - 1] || 1);
    const xMap = (bp) => pad.l + (bp / maxPos) * plotW;

    const th = mm.thresholds || {};
    const isPlus = Boolean(mm.mutmap_plus);
    const gMax = Math.max(...ser.g_prime, th.g_prime_fdr01 || 0, th.g_prime_fdr05 || 0, 1) * 1.12;
    const edMax = Math.max(...ser.ed4, th.ed4_cutoff || 0, 0.05) * 1.15;

    const tracks = [
      {
        title: isPlus ? "Method 1 · MutMap+ / QTL-seq (ΔSNP-index)" : "Method 1 · MutMap (SNP-index)",
        vals: ser.snp_index,
        yMin: isPlus ? -1.05 : 0,
        yMax: 1.05,
        ticks: isPlus ? [-1.0, 0.0, 1.0] : [0.0, 0.5, 1.0],
        color: "#007AFF",
        fill: "rgba(0, 122, 255, 0.10)",
        base: isPlus ? 0 : 0.5,
        p95Series: ser.p95,
        p99Series: ser.p99,
        twoSided: isPlus,
      },
      {
        title: "Method 2 · Magwene G'-value (Tricube Smoothed · BH-FDR)",
        vals: ser.g_prime,
        yMin: 0,
        yMax: gMax,
        ticks: [0, gMax * 0.5, gMax * 0.9],
        color: "#0F6D7A",
        fill: "rgba(15, 109, 122, 0.11)",
        base: 0,
        hLineOrange: th.g_prime_fdr05 || 0,
        hLineRed: th.g_prime_fdr01 || 0,
      },
      {
        title: "Method 3 · Euclidean Distance (ED⁴ · Hill et al.)",
        vals: ser.ed4,
        yMin: 0,
        yMax: edMax,
        ticks: [0, edMax * 0.5, edMax * 0.9],
        color: "#D97706",
        fill: "rgba(217, 119, 6, 0.11)",
        base: 0,
        hLineRed: th.ed4_cutoff || 0,
      },
    ];

    const chrCons = (mm.consensus_regions || []).filter((r) => r.CHROM === state.mmSelectedChrom && r.N_METHODS >= 2);

    tracks.forEach((tr, idx) => {
      const top = pad.t + idx * (bandH + gap);
      const yMap = (v) => top + ((tr.yMax - v) / (tr.yMax - tr.yMin)) * bandH;

      // 共识区纵向淡琥珀阴影带
      for (const reg of chrCons) {
        for (const seg of (reg.CORE_SEGMENTS || [{start:reg.START,end:reg.END}])) {
          const sx = xMap(seg.start), ex = xMap(seg.end);
          ctx.fillStyle = reg.N_METHODS === 3 ? "rgba(245, 158, 11, 0.13)" : "rgba(0, 122, 255, 0.08)";
          ctx.fillRect(sx, top, Math.max(2, ex - sx), bandH);
        }
      }

      // 水平极简网格与 Y 轴刻度
      ctx.font = `500 10.5px ${font}`;
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      for (const tk of tr.ticks) {
        const y = yMap(tk);
        ctx.strokeStyle = "rgba(60, 60, 67, 0.08)";
        ctx.lineWidth = 0.9;
        ctx.beginPath();
        ctx.moveTo(pad.l, y);
        ctx.lineTo(pad.l + plotW, y);
        ctx.stroke();
        ctx.fillStyle = "#6e6e73";
        ctx.fillText(tk >= 10 ? tk.toFixed(0) : tk.toFixed(tk === 0 ? 1 : 2), pad.l - 8, y);
      }

      // 轨道标题
      ctx.font = `600 11.5px ${font}`;
      ctx.textAlign = "left";
      ctx.textBaseline = "bottom";
      ctx.fillStyle = "#1d1d1f";
      ctx.fillText(tr.title, pad.l, top - 5);

      ctx.save();
      ctx.beginPath();
      ctx.rect(pad.l, top, plotW, bandH);
      ctx.clip();

      // 阈值参考线
      if (tr.p95Series) {
        const drawTh = (arr, col, dash, sign = 1) => {
          const pts = ser.pos.map((p, i) => [xMap(p), yMap(sign * Math.abs(arr[i]))]);
          ctx.save();
          ctx.strokeStyle = col;
          ctx.lineWidth = 1.2;
          ctx.globalAlpha = 0.8;
          if (dash) ctx.setLineDash(dash);
          ctx.beginPath();
          traceSmoothPoints(ctx, pts);
          ctx.stroke();
          ctx.restore();
        };
        drawTh(tr.p95Series, "#FF9500", [4, 3], 1);
        drawTh(tr.p99Series, "#FF3B30", null, 1);
        if (tr.twoSided) {
          drawTh(tr.p95Series, "#FF9500", [4, 3], -1);
          drawTh(tr.p99Series, "#FF3B30", null, -1);
        }
      }
      if (tr.hLineOrange > 0) {
        const y = yMap(tr.hLineOrange);
        ctx.save();
        ctx.strokeStyle = "#FF9500";
        ctx.lineWidth = 1.2;
        ctx.setLineDash([4, 3]);
        ctx.beginPath();
        ctx.moveTo(pad.l, y);
        ctx.lineTo(pad.l + plotW, y);
        ctx.stroke();
        ctx.restore();
      }
      if (tr.hLineRed > 0) {
        const y = yMap(tr.hLineRed);
        ctx.save();
        ctx.strokeStyle = "#FF3B30";
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.moveTo(pad.l, y);
        ctx.lineTo(pad.l + plotW, y);
        ctx.stroke();
        ctx.restore();
      }

      // 平滑主曲线 + 空气感面积填充
      const pts = ser.pos.map((p, i) => [xMap(p), yMap(tr.vals[i])]);
      if (pts.length >= 2) {
        ctx.fillStyle = tr.fill;
        ctx.beginPath();
        traceSmoothPoints(ctx, pts);
        const by = yMap(tr.base);
        ctx.lineTo(pts[pts.length - 1][0], by);
        ctx.lineTo(pts[0][0], by);
        ctx.closePath();
        ctx.fill();

        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 4.0;
        ctx.lineCap = "round";
        ctx.beginPath();
        traceSmoothPoints(ctx, pts);
        ctx.stroke();

        ctx.strokeStyle = tr.color;
        ctx.lineWidth = 2.3;
        ctx.lineCap = "round";
        ctx.beginPath();
        traceSmoothPoints(ctx, pts);
        ctx.stroke();
      }

      // 悬浮高亮点
      if (hoverIndex >= 0 && hoverIndex < pts.length) {
        const [hx, hy] = pts[hoverIndex];
        ctx.beginPath();
        ctx.arc(hx, hy, 4.5, 0, Math.PI * 2);
        ctx.fillStyle = tr.color;
        ctx.fill();
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 1.8;
        ctx.stroke();
      }
      ctx.restore();

      // 极简底轴线
      ctx.strokeStyle = "rgba(60, 60, 67, 0.22)";
      ctx.lineWidth = 0.9;
      ctx.beginPath();
      ctx.moveTo(pad.l, top + bandH);
      ctx.lineTo(pad.l + plotW, top + bandH);
      ctx.stroke();
    });

    // 同步垂直十字准星
    if (hoverIndex >= 0 && hoverIndex < ser.pos.length) {
      const hx = xMap(ser.pos[hoverIndex]);
      ctx.save();
      ctx.strokeStyle = "rgba(15, 23, 42, 0.26)";
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(hx, pad.t);
      ctx.lineTo(hx, h - pad.b);
      ctx.stroke();
      ctx.restore();
    }

    // 共享底部 X 轴坐标刻度
    const bottomY = h - pad.b;
    ctx.fillStyle = "#6e6e73";
    ctx.font = `500 11px ${font}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    for (let i = 0; i <= 6; i++) {
      const bp = (maxPos * i) / 6;
      const px = pad.l + (plotW * i) / 6;
      const lbl = maxPos >= 1_000_000 ? `${(bp / 1e6).toFixed(2)} Mb` : `${Math.round(bp / 1000)} kb`;
      ctx.fillText(lbl, px, bottomY + 8);
    }

    state.mmHoverState = { padL: pad.l, plotW, maxPos, ser };
  }

  function handleMmCanvasHover(ev) {
    const hs = state.mmHoverState;
    const canvas = $("mm-canvas");
    const tip = $("mm-tooltip");
    if (!hs || !canvas || !tip) return;
    const rect = canvas.getBoundingClientRect();
    const mx = ev.clientX - rect.left;
    const my = ev.clientY - rect.top;
    if (mx < hs.padL || mx > hs.padL + hs.plotW) {
      tip.classList.add("hidden");
      drawMultiMethodCanvas(-1);
      return;
    }
    const targetBp = ((mx - hs.padL) / hs.plotW) * hs.maxPos;
    const posArr = hs.ser.pos;
    let bestIdx = 0;
    let bestDist = Infinity;
    for (let i = 0; i < posArr.length; i++) {
      const d = Math.abs(posArr[i] - targetBp);
      if (d < bestDist) {
        bestDist = d;
        bestIdx = i;
      }
    }

    drawMultiMethodCanvas(bestIdx);
    const vVote = hs.ser.votes[bestIdx];
    const voteBadge = vVote === 3 ? `<span class="badge ok">3/3 共识</span>` : (vVote === 2 ? `<span class="badge moderate">2/3 共识</span>` : `<span class="badge modifier">${vVote}/3</span>`);
    tip.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:4px;">
        <strong>${escapeHtml(state.mmSelectedChrom)} : ${posArr[bestIdx].toLocaleString()} bp</strong>
        ${voteBadge}
      </div>
      <div><span style="color:#007AFF;font-weight:700;">●</span> SNP-index：<strong>${hs.ser.snp_index[bestIdx]}</strong> (p95: ${hs.ser.p95[bestIdx]})</div>
      <div><span style="color:#0F6D7A;font-weight:700;">●</span> G'-value：<strong>${hs.ser.g_prime[bestIdx]}</strong> (FDR: ${hs.ser.g_fdr[bestIdx]})</div>
      <div><span style="color:#D97706;font-weight:700;">●</span> ED⁴：<strong>${hs.ser.ed4[bestIdx]}</strong></div>
    `;
    tip.classList.remove("hidden");
    const left = mx + 18 + 230 > rect.width ? mx - 235 : mx + 18;
    const top = Math.max(12, Math.min(rect.height - 125, my - 30));
    tip.style.left = `${left}px`;
    tip.style.top = `${top}px`;
  }

  // 引物与分子标记设计及灯箱模块已抽离至 ./modules/primer_ui.js
  /* ==================== Raw / Clean Data (FASTQ -> VCF) 上游模块 ==================== */
  function renderDataTypeAutoNotice(elId, det, currentType, isManualOverride, currentRunFastp = null) {
    const el = $(elId);
    if (!el) return;
    if (!det || !det.detected) {
      el.classList.add("hidden");
      el.textContent = "";
      return;
    }
    const effectiveType = currentRunFastp === null
      ? (currentType === "raw" ? "raw" : "clean")
      : (currentRunFastp ? "raw" : "clean");
    const mismatch = Boolean(isManualOverride) && effectiveType !== det.data_type;
    const baseText = isEn() ? (det.reason_en || det.reason_zh || "") : (det.reason_zh || det.reason_en || "");
    const warnTail = (det.warnings || []).length ? ` · ${det.warnings.join(" ")}` : "";
    let level = det.data_type === "clean" ? "ok" : "info";
    let msg = `✨ ${baseText}${warnTail}`;
    if (mismatch) {
      level = "warn";
      msg = effectiveType === "clean"
        ? t(
            `⚠ 当前手动选择了 Clean Data（跳过 fastp），但抽检建议开启 fastp 清洗（${baseText}）。请核实数据类型。`,
            `⚠ Clean Data (skip fastp) is manually selected, but sampling suggests trimming (${baseText}).`
          )
        : t(
            `ℹ 已手动选择 Raw Data（将先执行 fastp 质控再比对）；抽检显示数据质量达标（${baseText}）。`,
            `ℹ Raw Data (with fastp) is manually selected; sampling indicates Clean Data (${baseText}).`
          );
    } else if (!det.paired_id_ok || det.mixed_hint) {
      level = "warn";
      msg = `⚠ ${baseText}${warnTail}`;
    }
    el.className = `mail-notice-item ${level}`;
    el.textContent = msg;
    el.classList.remove("hidden");
  }

  function scheduleUpstreamAutoDetectDataType() {
    clearTimeout(state._upDetectTimer);
    state._upDetectTimer = setTimeout(() => {
      void autoDetectUpstreamDataType();
    }, 220);
  }

  async function autoDetectUpstreamDataType() {
    const pairs = [];
    if ((state.upS1Source || "fastq") === "fastq") {
      const s1r1 = ($("up-s1-r1")?.value || "").trim();
      const s1r2 = ($("up-s1-r2")?.value || "").trim();
      if (s1r1 && s1r2) pairs.push([s1r1, s1r2]);
    }
    const s2r1 = ($("up-s2-r1")?.value || "").trim();
    const s2r2 = ($("up-s2-r2")?.value || "").trim();
    if (s2r1 && s2r2) pairs.push([s2r1, s2r2]);
    if (!pairs.length) {
      state.upDataTypeDetection = null;
      renderDataTypeAutoNotice("up-dtype-auto-notice", null, getUpstreamDataType(), false);
      return;
    }
    const seq = (state._upDetectSeq = (state._upDetectSeq || 0) + 1);
    try {
      const det = await apiFetch("/api/upstream/detect-data-type", {
        method: "POST",
        timeoutMs: 15000,
        body: JSON.stringify({ pairs }),
      });
      if (seq !== state._upDetectSeq) return;
      state.upDataTypeDetection = det;
      if (det?.detected && !state.upDataTypeManualOverride) {
        const curType = getUpstreamDataType();
        if (det.data_type !== curType) {
          setSetupMode(det.data_type);
          toast(
            det.data_type === "clean"
              ? t("✨ 已自动识别为 Clean Data，切换为 Clean Data 直连模式（跳过 fastp）", "✨ Auto-detected Clean Data — switched to Clean Data direct mode")
              : t("✨ 已自动识别为 Raw Data，切换为 Raw Data 模式（开启 fastp 质控去接头）", "✨ Auto-detected Raw Data — switched to Raw Data mode with fastp"),
            "info"
          );
        } else if ($("up-run-fastp") && $("up-run-fastp").checked !== Boolean(det.run_fastp)) {
          $("up-run-fastp").checked = Boolean(det.run_fastp);
          syncUpstreamDataTypeUI();
          updateUpstreamReadiness();
        }
      }
      renderDataTypeAutoNotice("up-dtype-auto-notice", det, getUpstreamDataType(), Boolean(state.upDataTypeManualOverride), $("up-run-fastp")?.checked);
    } catch {
      // 忽略服务重启前老版本 404 或瞬时读取异常，不影响手动设置
    }
  }

  function getUpstreamDataType() {
    return state.setupMode === "clean" ? "clean" : "raw";
  }

  function setSetupMode(mode) {
    const m =
      mode === "clean"
        ? "clean"
        : mode === "raw" || mode === "fastq"
          ? "raw"
          : mode === "compare"
            ? "compare"
            : mode === "transgene"
              ? "transgene"
              : "vcf";
    const prevMode = state.setupMode;
    state.setupMode = m;
    const isFastq = m === "raw" || m === "clean";

    document.querySelectorAll(".setup-mode-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.setupMode === m);
    });
    $("setup-mode-vcf").classList.toggle("hidden", m !== "vcf");
    if ($("setup-mode-compare")) $("setup-mode-compare").classList.toggle("hidden", m !== "compare");
    $("setup-mode-fastq").classList.toggle("hidden", !isFastq);
    if ($("setup-mode-transgene")) $("setup-mode-transgene").classList.toggle("hidden", m !== "transgene");
    $("vcf-demo-links").classList.toggle("hidden", m !== "vcf");
    if ($("cmp-demo-links")) $("cmp-demo-links").classList.toggle("hidden", m !== "compare");
    $("raw-demo-links").classList.toggle("hidden", !isFastq || !state.upstreamDemo?.available);
    if ($("tg-demo-links")) $("tg-demo-links").classList.toggle("hidden", m !== "transgene");

    const hint = $("setup-mode-hint");
    if (hint) {
      if (m === "compare") {
        hint.textContent = "任意品种/突变体/编辑株系 vs 野生型（或参考基因组），检出全部差异突变位点并支持 CRISPR 靶点 / PAM 验证。";
      } else if (m === "transgene") {
        hint.textContent = "内置 46 种常用转基因/T-DNA/标签元件库，支持自定义载体序列及宿主防误报阈值精调。";
      } else if (m === "clean") {
        hint.textContent = "已拿到测序公司去接头后的 Clean Data？先核验质量再跳过 fastp 直连比对。";
      } else if (m === "raw") {
        hint.textContent = "刚拿到测序原始 Raw Data？先在 Windows 原生体检，再一键生成 fastp → 比对 → bcftools 全流程。";
      } else {
        hint.textContent = "已有 .vcf / .vcf.gz？可直接在本地运行多算法定位与引物设计。";
      }
    }

    if (m === "compare") {
      syncCompareInputModeUI();
      updateCompareReadiness();
      if (typeof renderExpressEditingTargets === "function") renderExpressEditingTargets();
    } else if (m === "transgene") {
      renderSetupTransgeneSamples();
      renderSetupTransgeneCustomSeqs();
      renderReusableBamPills();
    } else if (isFastq) {
      // 切换 Raw <-> Clean 时自动同步 fastp 默认状态（Raw 默认开，Clean 默认关）
      if (prevMode !== m) {
        $("up-run-fastp").checked = m === "raw";
      }
      syncUpstreamDataTypeUI();
      syncUpstreamModeUI();
      updateUpstreamReadiness();
      if (typeof renderExpressEditingTargets === "function") renderExpressEditingTargets();
    }
  }

  function syncUpstreamDataTypeUI() {
    const dtype = getUpstreamDataType();
    const isClean = dtype === "clean";
    const useFastp = $("up-run-fastp").checked;

    $("up-keep-row").classList.toggle("hidden", !useFastp);
    $("up-clean-banner").classList.toggle("hidden", !isClean);

    // 同步 5 步流程图 Step 01 状态（Clean 且跳过 fastp 时显示虚线跳过态）
    const step1 = $("up-flow-step1");
    if (step1) {
      const skipped = !useFastp;
      step1.classList.toggle("skipped", skipped);
      $("up-flow-step1-num").textContent = skipped ? "跳过" : "01";
      if (skipped) {
        $("up-flow-step1-title").textContent = "跳过 fastp 清洗";
        $("up-flow-step1-sub").textContent = "Clean Data 核验直连";
      } else if (isClean) {
        $("up-flow-step1-title").textContent = "fastp 复检清洗";
        $("up-flow-step1-sub").textContent = "二次复核接头与低质量末端";
      } else {
        $("up-flow-step1-title").textContent = "fastp 质控去接头";
        $("up-flow-step1-sub").textContent = "自动去接头 · Q20 滑窗裁切";
      }
    }

    // 卡片 1 标题与说明
    $("up-card1-title").textContent = isClean
      ? "1. 输入参考基因组与双端 Clean Data (FASTQ)"
      : "1. 输入参考基因组与双端 Raw Data (FASTQ)";
    $("up-card1-desc").innerHTML = isClean
      ? "本机体检将自动核验 Clean Data 是否已去净接头且 Q30 ≥ 85%；达标即可跳过 <code>fastp</code> 直接比对。"
      : "支持直接对本机双端 <code>.fq.gz / .fastq.gz</code> 进行纯 Python 极速体检（抽检前 2,000 对 reads 的 Q20/Q30、GC%、接头残留及配对一致性）。";

    // 样本区块标题与占位符
    syncUpstreamModeUI();
    const phSuffix = isClean ? "Clean Data (.clean.fq.gz / .fq.gz)" : "Raw Data (.raw.fq.gz / .fq.gz)";
    $("up-s1-r1").placeholder = `选择样本 1 的 R1 ${phSuffix}`;
    $("up-s1-r2").placeholder = `选择样本 1 的 R2 ${phSuffix}`;
    $("up-s2-r1").placeholder = `选择样本 2 的 R1 ${phSuffix}`;
    $("up-s2-r2").placeholder = `选择样本 2 的 R2 ${phSuffix}`;

    // fastp 开关文案
    $("up-fastp-label").textContent = isClean
      ? "可选：对 Clean Data 开启 fastp 二次复检清洗（默认关闭以直连提速）"
      : "启用 fastp 自动去接头与低质量裁切（Raw Data 推荐开启）";
    $("up-fastp-desc").innerHTML = isClean
      ? "若上方体检提示 Clean Data 仍有接头残留或 Q30 &lt; 85%，可打开此开关进行保险复洗；否则保持关闭直连比对即可。"
      : "参数：<code>-q 20 -l 50 --cut_front --cut_tail --detect_adapter_for_pe</code>，若输入已是 Clean Data 可切换上方 Clean 模式跳过";

    // 示例按钮与底部生成按钮
    if ($("btn-up-demo")) {
      $("btn-up-demo").textContent = isClean
        ? "e.g., 载入官方 Clean Data 直连示例 (PE100)"
        : "e.g., 载入官方双端 Raw Data 示例 (PE100)";
    }
    $("up-job-name").placeholder = isClean
      ? "Clean Data 任务名称（可选，如 rice_ems_cleandata）"
      : "Raw Data 任务名称（可选，如 rice_ems_rawdata）";
    $("btn-up-generate").textContent = isClean
      ? "生成 Clean Data 直连脚本包 (.sh + yml)"
      : "生成 Raw Data 上游脚本包 (.sh + yml)";
  }

  function bindUpstreamEvents() {
    $("btn-up-recheck-env").addEventListener("click", () => loadUpstreamEnv(true, true));
    $("btn-home-enable-pagefile")?.addEventListener("click", async () => {
      const btn = $("btn-home-enable-pagefile");
      btn.disabled = true;
      try {
        const res = await apiFetch("/api/system/pagefile/enable", {
          method: "POST",
          headers: { "X-PhenoBSA-Confirm": "enable-pagefile" },
        });
        state.pagefileEnabledPendingReboot = true;
        renderPagefileBanner(state.hardware?.pagefile_status, state.hardware?.wsl_memory_status);
        toast(res?.message || t("已开启 Windows 页面文件，重启电脑后生效。", "Windows pagefile enabled. Restart to apply."), "ok");
      } catch (err) {
        toast(err.message || t("开启页面文件失败", "Failed to enable pagefile"), "error");
      } finally {
        btn.disabled = false;
      }
    });
    $("btn-home-apply-wsl-mem")?.addEventListener("click", async () => {
      if (!localizedConfirm(t(
        "将按本机内存与页面文件状况更新 .wslconfig 并重启 WSL2（不会影响 Windows 文档）。如当前有运行中的比对任务，请先等其完成后再点确定。确认现在调整吗？",
        "Update .wslconfig to the recommended safe memory/swap profile and restart WSL2? Wait for any running alignment job to finish first."
      ))) return;
      const btn = $("btn-home-apply-wsl-mem");
      btn.disabled = true;
      try {
        const res = await apiFetch("/api/system/wsl-memory/apply", {
          method: "POST",
          headers: { "X-PhenoBSA-Confirm": "apply-wsl-memory" },
        });
        toast(res?.message || t("已更新 WSL2 内存配置。", "WSL2 memory configuration updated."), "ok");
        await refreshHardwareReport(false);
        renderHomeEnvStatus();
      } catch (err) {
        toast(err.message || t("调整 WSL2 内存配置失败", "Failed to update WSL2 memory configuration"), "error");
      } finally {
        btn.disabled = false;
      }
    });
    $("btn-home-reboot-windows")?.addEventListener("click", async () => {
      if (!localizedConfirm(t("请先保存所有打开的文档。确认在 10 秒后重启 Windows 以应用虚拟内存与 WSL2 配置吗？", "Save all open documents first. Restart Windows in 10 seconds to apply pagefile and WSL2 settings?"))) return;
      try {
        const res = await apiFetch("/api/system/reboot-windows", {
          method: "POST",
          headers: { "X-PhenoBSA-Confirm": "windows-restart" },
        });
        toast(res?.message || t("系统将在 10 秒后重启。", "System will restart in 10 seconds."), "info");
      } catch (err) {
        toast(err.message || t("重启请求失败", "Restart failed"), "error");
      }
    });
    $("btn-home-env-recheck")?.addEventListener("click", () => loadUpstreamEnv(true, true));
    $("btn-home-env-config")?.addEventListener("click", () => {
      setSetupMode("clean");
      switchView("setup");
      $("up-env-banner")?.scrollIntoView({block:"start"});
      void checkWindowsMemoryHealthAndPrompt({ showToastIfRepaired: true });
    });
    $("btn-env-health-close")?.addEventListener("click", () => {
      const dlg = $("env-health-dialog");
      if (dlg?.open) dlg.close();
    });
    $("btn-env-health-enable-pf")?.addEventListener("click", async () => {
      const btn = $("btn-env-health-enable-pf");
      btn.disabled = true;
      try {
        const res = await apiFetch("/api/system/pagefile/enable", {
          method: "POST",
          headers: { "X-PhenoBSA-Confirm": "enable-pagefile" },
        });
        state.pagefileEnabledPendingReboot = true;
        renderPagefileBanner(state.hardware?.pagefile_status);
        openEnvHealthDialog(state.lastMemoryHealth || { is_windows: true, pagefile: state.hardware?.pagefile_status, wslconfig: {} });
        toast(res?.message || t("已开启 Windows 页面文件，重启电脑后生效。", "Windows pagefile enabled. Restart to apply."), "ok");
      } catch (err) {
        toast(err.message || t("开启页面文件失败", "Failed to enable pagefile"), "error");
      } finally {
        btn.disabled = false;
      }
    });
    $("btn-env-health-reboot")?.addEventListener("click", async () => {
      if (!localizedConfirm(t("请先保存所有打开的文档。确认在 10 秒后重启 Windows 以应用虚拟内存与 WSL2 配置吗？", "Save all open documents first. Restart Windows in 10 seconds to apply pagefile and WSL2 settings?"))) return;
      try {
        const res = await apiFetch("/api/system/reboot-windows", {
          method: "POST",
          headers: { "X-PhenoBSA-Confirm": "windows-restart" },
        });
        toast(res?.message || t("系统将在 10 秒后重启。", "System will restart in 10 seconds."), "info");
      } catch (err) {
        toast(err.message || t("重启请求失败", "Restart failed"), "error");
      }
    });
    $("btn-up-auto-setup").addEventListener("click", () => startWslAutoSetup());
    $("btn-home-env-cancel")?.addEventListener("click", cancelWslAutoSetup);
    if ($("btn-up-reboot-bios")) {
      $("btn-up-reboot-bios").addEventListener("click", async () => {
        const ok = window.confirm(
          t(
            "请先保存电脑上所有打开的文档。点击「确定」后将弹出 Windows 管理员授权，确认后电脑将在 5 秒内重启并直接进入主板 UEFI / BIOS 设置界面（无需手动狂按 F2 / Del）。是否继续？",
            "Please save all open documents first. After confirming Windows UAC elevation, your PC will reboot in 5 seconds directly into UEFI / BIOS firmware settings. Continue?"
          )
        );
        if (!ok) return;
        const rbBtn = $("btn-up-reboot-bios");
        rbBtn.disabled = true;
        try {
          const res = await apiFetch("/api/upstream/setup/reboot-bios", {
            method: "POST", headers: { "X-PhenoBSA-Confirm": "uefi-restart" }
          });
          toast(res.message || "电脑即将在 5 秒后重启并进入 UEFI / BIOS 设置界面…", "ok");
        } catch (err) {
          toast(err.message || "无法一键进入 UEFI/BIOS，请手动重启并按 F2 / Del 进入主板设置。", "error");
        } finally {
          rbBtn.disabled = false;
        }
      });
    }
    if ($("btn-up-bios-retry")) {
      $("btn-up-bios-retry").addEventListener("click", () => startWslAutoSetup());
    }
    $("btn-up-setup-cancel").addEventListener("click", cancelWslAutoSetup);
    $("btn-up-demo").addEventListener("click", loadUpstreamDemo);

    document.querySelectorAll('input[name="up-mode"]').forEach((r) => {
      r.addEventListener("change", syncUpstreamModeUI);
    });
    document.querySelectorAll('input[name="up-target"]').forEach((r) => {
      r.addEventListener("change", syncUpstreamTargetUI);
    });

    // 原生文件弹窗
    const bindPicker = (btnId, inputId, kind) => {
      $(btnId).addEventListener("click", async () => {
        const p = await pickNativeFile(kind, $(inputId).value);
        if (p) {
          $(inputId).value = p;
          if (kind === "fasta") {
            await autoMountSiblingAnnotation(p, "up-gff-path", updateUpstreamReadiness);
          } else if (kind === "gff") {
            markAnnotationManual("up-gff-path");
          } else if (kind === "fastq") {
            scheduleUpstreamAutoDetectDataType();
          }
          updateUpstreamReadiness();
        }
      });
    };
    bindPicker("btn-up-pick-ref", "up-ref-path", "fasta");
    bindPicker("btn-up-pick-gff", "up-gff-path", "gff");
    bindPicker("btn-up-pick-s1r1", "up-s1-r1", "fastq");
    bindPicker("btn-up-pick-s1r2", "up-s1-r2", "fastq");
    bindPicker("btn-up-pick-wt-bam", "up-wt-bam", "bam");
    bindPicker("btn-up-pick-s2r1", "up-s2-r1", "fastq");
    bindPicker("btn-up-pick-s2r2", "up-s2-r2", "fastq");
    bindPicker("btn-up-pick-bed", "up-target-bed", "bed");
    if ($("up-capture-mode")) {
      $("up-capture-mode").addEventListener("change", () => {
        const isExome = $("up-capture-mode").value === "exome";
        if ($("up-exome-panel")) $("up-exome-panel").classList.toggle("hidden", !isExome);
      });
    }

    ["up-ref-path", "up-s1-r1", "up-s1-r2", "up-wt-bam", "up-s2-r1", "up-s2-r2"].forEach((id) => {
      const el = $(id);
      if (el) el.addEventListener("input", updateUpstreamReadiness);
      if (el) el.addEventListener("change", () => {
        updateUpstreamReadiness();
        if (id === "up-s1-r1" || id === "up-s1-r2" || id === "up-s2-r1" || id === "up-s2-r2") {
          scheduleUpstreamAutoDetectDataType();
        }
      });
    });
    if ($("up-ref-path")) $("up-ref-path").addEventListener("change", () => {
      const value = $("up-ref-path").value.trim();
      if (value) autoMountSiblingAnnotation(value, "up-gff-path", updateUpstreamReadiness);
      else clearAutoMatchedAnnotation("up-gff-path");
    });
    if ($("up-gff-path")) $("up-gff-path").addEventListener("input", () => markAnnotationManual("up-gff-path"));
    const s1SrcGrp = $("up-s1-source-group");
    if (s1SrcGrp) {
      s1SrcGrp.addEventListener("click", (e) => {
        const b = e.target.closest("[data-up-s1-src]");
        if (!b) return;
        setUpstreamS1Source(b.dataset.upS1Src || "fastq");
      });
    }
    $("up-aligner").addEventListener("change", updateUpstreamReadiness);
    $("up-run-fastp").addEventListener("change", () => {
      if (state.upDataTypeDetection?.detected) {
        state.upDataTypeManualOverride = true;
      }
      syncUpstreamDataTypeUI();
      updateUpstreamReadiness();
      renderDataTypeAutoNotice("up-dtype-auto-notice", state.upDataTypeDetection, getUpstreamDataType(), Boolean(state.upDataTypeManualOverride), $("up-run-fastp")?.checked);
    });

    $("btn-up-inspect-s1").addEventListener("click", () => runFastqInspect(1));
    $("btn-up-inspect-s2").addEventListener("click", () => runFastqInspect(2));
    $("btn-up-generate").addEventListener("click", generateUpstreamScripts);
    $("btn-up-run-wsl").addEventListener("click", runUpstreamWslJob);

    $("btn-up-copy-script").addEventListener("click", copyActiveUpstreamScript);
    $("btn-up-open-dir").addEventListener("click", () => {
      if (state.lastUpstreamBundle?.script_dir) {
        openExplorer(state.lastUpstreamBundle.script_dir);
      }
    });
    $("btn-up-goto-vcf").addEventListener("click", () => {
      const mode = getUpstreamMode();
      const refVal = $("up-ref-path").value.trim();
      const gffVal = $("up-gff-path").value.trim();
      if (mode === "compare") {
        setSetupMode("compare");
        if (refVal) $("cmp-input-ref").value = refVal;
        if (gffVal) $("cmp-input-gff").value = gffVal;
        updateCompareReadiness();
        toast("已切换到材料对比分析页；上游完成后直接选择 vcf/mutmap_input.vcf.gz 即可！", "ok");
        return;
      }
      setSelectedMode(mode);
      setSetupMode("vcf");
      if (refVal) $("input-ref").value = refVal;
      if (gffVal) {
        $("input-gff").value = gffVal;
        $("annotation-details").open = true;
      }
      syncAnnotationHint();
      updateReadinessChecklist();
      toast("已切换到 VCF 分析页；上游完成后直接浏览选择 vcf/mutmap_input.vcf.gz 即可！", "ok");
    });

    document.querySelectorAll(".up-script-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        state.activeUpstreamScriptTab = tab.dataset.upScript || "run";
        renderUpstreamScriptPreview();
      });
    });

    syncUpstreamModeUI();
    syncUpstreamTargetUI();
    syncUpstreamDataTypeUI();
    updateUpstreamReadiness();
  }

  function getUpstreamMode() {
    const c = document.querySelector('input[name="up-mode"]:checked');
    return c ? c.value : "mutmap";
  }

  function getUpstreamTarget() {
    const c = document.querySelector('input[name="up-target"]:checked');
    return c ? c.value : "linux_server";
  }

  function syncUpstreamModeUI() {
    const mode = getUpstreamMode();
    const tag = getUpstreamDataType() === "clean" ? "Clean Data" : "Raw Data";
    document.querySelectorAll(".mode-card[data-up-mode]").forEach((card) => {
      card.classList.toggle("selected", card.dataset.upMode === mode);
    });
    if (mode === "compare") {
      $("up-s1-title").textContent = `野生型对照 (Wild-Type) 双端 ${tag}`;
      $("up-s2-title").textContent = `待测材料 / 品种 / 突变体 双端 ${tag}`;
    } else if (mode === "mutmap_plus") {
      $("up-s1-title").textContent = `野生型混池 (WT Bulk) 双端 ${tag}`;
      $("up-s2-title").textContent = `突变体混池 (Mutant Bulk) 双端 ${tag}`;
    } else {
      $("up-s1-title").textContent = `野生型亲本 (Cultivar) 双端 ${tag}`;
      $("up-s2-title").textContent = `突变体混池 (Mutant Bulk) 双端 ${tag}`;
    }
    if ($("up-compare-targets-card")) {
      $("up-compare-targets-card").classList.toggle("hidden", mode !== "compare");
    }
    if ($("up-include-indel-row")) {
      $("up-include-indel-row").classList.toggle("hidden", mode === "compare");
    }
    if ($("up-s1-single-title")) {
      $("up-s1-single-title").textContent = mode === "compare"
        ? t("🧬 材料直比参考基因组 (vs Reference) 模式", "🧬 Direct Material vs. Reference Genome Mode")
        : t("🧪 无亲本单混池 MutMap (vs Reference) 实验模式", "🧪 WT-Free Single-Bulk MutMap (vs. Reference) Mode");
    }
    if ($("up-s1-single-desc")) {
      $("up-s1-single-desc").textContent = mode === "compare"
        ? t("无需野生型 FASTQ，仅比对下方待测材料并直接相对参考基因组检出差异突变与受累基因。", "Skip WT FASTQ; align only the target material and call differential variants directly against the reference genome.")
        : t("仅比对下方 F2 突变池，并以参考基因组作为虚拟 0/0 亲本。适用于与参考基因组同源的纯系背景（如纯正日本晴/Col-0）；若检测到非同源背景导致全图 1.0 比例过高将自动预警。", "Align only the F2 mutant bulk using the reference genome as a virtual 0/0 parent. Best for isogenic backgrounds (e.g., pure NIP/Col-0).");
    }
    if ($("up-ems-only-wrap")) {
      $("up-ems-only-wrap").classList.toggle("hidden", mode !== "mutmap");
    }
  }

  function syncUpstreamTargetUI() {
    const target = getUpstreamTarget();
    document.querySelectorAll(".mode-card[data-up-target]").forEach((card) => {
      card.classList.toggle("selected", card.dataset.upTarget === target);
    });
    $("up-remote-box").classList.toggle("hidden", target !== "linux_server");
    $("up-wsl-downstream-box").classList.toggle("hidden", target !== "wsl");
  }

  function setUpstreamS1Source(src) {
    state.upS1Source = src === "reuse_bam" || src === "single_bulk" ? src : "fastq";
    document.querySelectorAll("#up-s1-source-group [data-up-s1-src]").forEach((b) => {
      b.classList.toggle("active", b.dataset.upS1Src === state.upS1Source);
    });
    if ($("up-s1-fastq-grid")) $("up-s1-fastq-grid").classList.toggle("hidden", state.upS1Source !== "fastq");
    if ($("up-s1-bam-box")) $("up-s1-bam-box").classList.toggle("hidden", state.upS1Source !== "reuse_bam");
    if ($("up-s1-single-box")) $("up-s1-single-box").classList.toggle("hidden", state.upS1Source !== "single_bulk");
    if ($("btn-up-inspect-s1")) $("btn-up-inspect-s1").classList.toggle("hidden", state.upS1Source !== "fastq");
    if (state.upS1Source === "reuse_bam") renderReusableBamPills();
    updateUpstreamReadiness();
  }

  function isWindowsHost() {
    const env = state.upstreamEnv;
    const browserIsWindows = /Win/i.test(`${navigator.platform || ""} ${navigator.userAgent || ""}`);
    return env ? env.is_windows !== false : browserIsWindows;
  }

  function syncWslRunButton() {
    const btn = $("btn-up-run-wsl");
    const env = state.upstreamEnv;
    const isWin = isWindowsHost();
    if (!env?.can_run_wsl || state.upstreamEnvLoading || state.upstreamEnvError || state.upstreamSetupStarting || state.upstreamSetupStatus?.state === "running") {
      btn.disabled = true;
      return;
    }
    const aligner = $("up-aligner").value;
    const needQc = $("up-run-fastp").checked && !env.tools?.fastp;
    const hasAnyAligner = Boolean(env.tools?.bwa || env.tools?.minibwa || env.tools?.["bwa-mem2"]);
    const missing = needQc ? "fastp" : (aligner === "auto" ? (!hasAnyAligner ? "bwa/minibwa" : "") : (!env.tools?.[aligner] ? aligner : ""));
    btn.disabled = !!missing || btn.dataset.submitting === "1";
    btn.title = missing ? t("缺少 " + missing + "，请补齐工具或核对选项。",
        "Missing " + missing + ". Check the toolchain or settings.")
      : (isWin ? t("在本机 WSL2 运行分析", "Run locally with WSL2") : t("在本机直接运行分析", "Run locally"));
    if (btn.dataset.submitting !== "1") {
      btn.textContent = missing ? t("本机缺少 ", "Missing ") + missing :
        (isWin ? t("本机 WSL2 一键端到端运行", "Run locally with WSL2") : t("本机一键端到端运行", "Run locally"));
    }
  }

  function updateUpstreamReadiness() {
    syncWslRunButton();
    const setItem = (id, cls, icon, text) => {
      const el = $(id);
      if (!el) return;
      el.className = cls;
      el.innerHTML = `<span>${icon}</span> ${escapeHtml(text)}`;
    };

    const hasRef = Boolean($("up-ref-path").value.trim());
    const hasGff = Boolean(($("up-gff-path")?.value || "").trim());
    const hasS1Fq = Boolean($("up-s1-r1").value.trim() && $("up-s1-r2").value.trim());
    const hasWtBam = Boolean(($("up-wt-bam")?.value || "").trim());
    const hasS2 = Boolean($("up-s2-r1").value.trim() && $("up-s2-r2").value.trim());
    const useFastp = $("up-run-fastp").checked;
    const isClean = getUpstreamDataType() === "clean";

    setItem(
      "up-chk-ref",
      hasRef && hasGff ? "ok" : (hasRef || hasGff ? "error" : "pending"),
      hasRef && hasGff ? "✓" : (hasRef || hasGff ? "!" : "○"),
      hasRef && hasGff
        ? t("参考基因组 FASTA 与 GFF3 注释已配齐", "Reference FASTA & GFF3 ready")
        : hasRef
          ? t("缺少基因注释 GFF3/GTF（必填）", "Missing GFF3/GTF annotation (required)")
          : hasGff
            ? t("缺少参考基因组 FASTA（必填）", "Missing Reference FASTA (required)")
            : t("指定参考基因组 FASTA 与 GFF3 注释", "Select Reference FASTA & GFF3")
    );
    if (state.upS1Source === "single_bulk") {
      setItem("up-chk-s1", "ok", "✓", t("无亲本单混池模式（跳过样本 1）", "WT-free single-bulk mode (Sample 1 skipped)"));
    } else if (state.upS1Source === "reuse_bam") {
      setItem("up-chk-s1", hasWtBam ? "ok" : "pending", hasWtBam ? "✓" : "○", hasWtBam ? t("⚡ 复用野生型 BAM 已就绪", "⚡ Reusable WT BAM ready") : t("选择可复用的野生型 BAM", "Select reusable WT BAM"));
    } else {
      setItem("up-chk-s1", hasS1Fq ? "ok" : "pending", hasS1Fq ? "✓" : "○", hasS1Fq ? t("样本 1 双端 FASTQ 已就绪", "Sample 1 FASTQ ready") : t("样本 1 双端 R1 / R2", "Sample 1 R1 / R2 FASTQ"));
    }
    setItem("up-chk-s2", hasS2 ? "ok" : "pending", hasS2 ? "✓" : "○", hasS2 ? t("样本 2 双端 FASTQ 已就绪", "Sample 2 FASTQ ready") : t("样本 2 双端 R1 / R2", "Sample 2 R1 / R2 FASTQ"));
    let qcLabel = t("已开启 fastp Raw 质控去接头", "fastp Raw QC trimming enabled");
    if (isClean && !useFastp) qcLabel = t("Clean Data 模式：跳过 fastp 直连比对", "Clean Data mode: fastp bypassed");
    else if (isClean && useFastp) qcLabel = t("Clean Data 模式：已开启 fastp 复检", "Clean Data mode: fastp re-check ON");
    else if (!isClean && !useFastp) qcLabel = t("Raw 模式：已手动关闭 fastp", "Raw mode: fastp disabled");
    setItem("up-chk-qc", "ok", "✓", qcLabel);
  }

  async function initializeStartupEnvironment() {
    const env = await loadUpstreamEnv(false, true);
    const browserIsWindows = /Win/i.test(`${navigator.platform || ""} ${navigator.userAgent || ""}`);
    const isWindows = env?.is_windows === true || (!env && browserIsWindows);
    const isMac = env?.platform === "darwin" || (!env && /Mac/i.test(`${navigator.platform || ""} ${navigator.userAgent || ""}`));
    if (!isWindows && !isMac) return;
    if (env?.can_run_wsl && env.tools?.fastp && (!isMac || env.has_minimap2)) return;

    // A transient WSL probe failure must not silently suppress first-run setup.
    // The backend performs its own Windows/registration checks before changing anything.
    const existing = await apiFetch("/api/upstream/setup/status", {timeoutMs: 15000}).catch(() => null);
    if (existing?.state === "running") {
      renderWslAutoSetupPanel(existing);
      scheduleWslAutoSetupPoll();
      return;
    }
    if (["bios_required", "reboot_required"].includes(existing?.state)) {
      renderWslAutoSetupPanel(existing);
      return;
    }
    await startWslAutoSetup(true);
  }

  function formatSetupSpeed(bps) {
    const val = Math.max(0, Number(bps || 0));
    if (val >= 1024 * 1024) return `${(val / (1024 * 1024)).toFixed(2)} MB/s`;
    if (val >= 1024) return `${Math.round(val / 1024)} KB/s`;
    return `${Math.round(val)} B/s`;
  }

  function formatSetupEta(seconds) {
    const val = Number(seconds);
    if (!Number.isFinite(val) || val <= 0) return t("计算中…", "Calculating…");
    const sec = Math.max(1, Math.round(val));
    if (sec < 60) return t(`约 ${sec} 秒`, `~${sec}s`);
    const mins = Math.floor(sec / 60);
    const rem = sec % 60;
    if (mins < 60) return rem ? t(`约 ${mins} 分 ${rem} 秒`, `~${mins}m ${rem}s`) : t(`约 ${mins} 分钟`, `~${mins}m`);
    const hrs = Math.floor(mins / 60);
    const remM = mins % 60;
    return t(`约 ${hrs} 小时 ${remM} 分`, `~${hrs}h ${remM}m`);
  }

  function renderSetupDownloadChips(dl) {
    if (!dl || !dl.active) return "";
    const parts = [];
    if (dl.percent != null && Number.isFinite(Number(dl.percent))) {
      parts.push(`<span class="up-setup-dl-chip is-pct">${escapeHtml(t("下载", "DL"))} ${Number(dl.percent).toFixed(1)}%</span>`);
    }
    const curStr = formatBytes(dl.downloaded_bytes || 0);
    const totStr = dl.total_bytes ? formatBytes(dl.total_bytes) : "";
    parts.push(`<span class="up-setup-dl-chip">${escapeHtml(totStr ? `${curStr} / ${totStr}` : curStr)}</span>`);
    if (Number(dl.speed_bps || 0) > 0) {
      parts.push(`<span class="up-setup-dl-chip">${escapeHtml(formatSetupSpeed(dl.speed_bps))}</span>`);
    }
    if (dl.total_bytes && dl.eta_seconds != null) {
      parts.push(`<span class="up-setup-dl-chip">${escapeHtml(t("预计剩余", "ETA"))} ${escapeHtml(formatSetupEta(dl.eta_seconds))}</span>`);
    }
    if (dl.source) {
      const idxLabel = dl.source_index && dl.source_total ? ` (${dl.source_index}/${dl.source_total})` : "";
      parts.push(`<span class="up-setup-dl-chip">${escapeHtml(`${dl.source}${idxLabel}`)}</span>`);
    }
    return parts.join("");
  }

  function renderHomeEnvStatus() {
    const title = $("home-env-status");
    if (!title) return;
    const env = state.upstreamEnv;
    const note = $("home-env-detail");
    const btn = $("btn-home-env-recheck");
    const config = $("btn-home-env-config");
    const checking = state.upstreamEnvLoading;
    const setup = state.upstreamSetupStatus;
    const installing = state.upstreamSetupStarting || setup?.state === "running";
    const ready = Boolean(env?.can_run_wsl && env.tools?.fastp);
    const browserIsWindows = /Win/i.test(`${navigator.platform || ""} ${navigator.userAgent || ""}`);
    const isWindows = env ? env.is_windows !== false : browserIsWindows;
    const isMac = env?.platform === "darwin" || (!env && /Mac/i.test(`${navigator.platform || ""} ${navigator.userAgent || ""}`));
    const canAutoSetup = isWindows || isMac;
    btn.disabled = checking || installing;
    btn.textContent = checking ? t("检测中…", "Checking…") : t("重新检测", "Recheck");
    config.classList.toggle("hidden", !canAutoSetup || checking || (ready && !state.upstreamEnvError && !installing));
    const cancel = $("btn-home-env-cancel");
    if (cancel) cancel.classList.toggle("hidden", setup?.state !== "running");
    title.textContent = checking ? (isWindows ? t("正在自动检测本机 WSL / 生信环境…", "Checking local WSL and bioinformatics tools…") : t("正在检测本机生信工具环境…", "Checking local bioinformatics tools…")) :
      state.upstreamEnvError ? t("环境检测未完成，可重新检测", "Environment check incomplete — retry available") :
      ready ? t("FASTQ 分析环境已就绪", "FASTQ environment ready") :
      env?.can_run_wsl ? t("Clean Data 已就绪，Raw Data 需补装 fastp", "Clean Data ready; Raw Data requires fastp") :
      !isWindows ? t("本机生信工具链未完整安装", "Local bioinformatics toolchain incomplete") :
      state.upstreamBios?.enabled === false ? t("检测到 BIOS 虚拟化未开启", "BIOS virtualization is disabled") :
      env?.wsl_ready ? t("已检测到 WSL，工具链未确认就绪", "WSL detected; tools not confirmed ready") :
      t("尚未确认本机 WSL 环境就绪", "Local WSL environment not confirmed ready");
    const winMemNote = (() => {
      if (!isWindows || !state.hardware) return "";
      const ws = state.hardware.wsl_memory_status;
      const ps = state.hardware.pagefile_status;
      if (!ws?.is_windows && !ps?.is_windows) return "";
      const mTxt = ws?.configured_memory_gb != null
        ? t(`WSL2 内存 ${ws.configured_memory_gb} GB / Swap ${ws.configured_swap_gb != null ? ws.configured_swap_gb + " GB" : "默认"}`, `WSL2 ${ws.configured_memory_gb} GB / Swap ${ws.configured_swap_gb != null ? ws.configured_swap_gb + " GB" : "default"}`)
        : t("WSL2 内存未单独限制", "WSL2 memory unset");
      const pVal = ps?.pagefile_gb != null ? `${Number(ps.pagefile_gb).toFixed(1)} GB` : "--";
      const pTxt = ps?.needs_enable
        ? t(`页面文件 ${pVal}（偏低）`, `Pagefile ${pVal} (low)`)
        : t(`页面文件 ${pVal}`, `Pagefile ${pVal}`);
      return `${mTxt} · ${pTxt}`;
    })();
    note.textContent = checking ? t("后台检测，不影响 VCF 分析；首次唤醒可能较慢。", "Background check; VCF analysis remains available. Cold startup may take longer.") :
      state.upstreamEnvError ? state.upstreamEnvError :
      [env?.default_distro, ready ? t("比对器 / fastp / samtools / bcftools / tabix 已检测", "Aligner / fastp / samtools / bcftools / tabix detected") : (isMac ? t("可点击「环境配置」一键自动安装，或双击「安装上游生信工具_macOS.command」。", "Click Environment Setup for 1-click install, or run 安装上游生信工具_macOS.command.") : !isWindows ? t("请运行 setup_bioenv.sh 安装生信工具后点击重新检测。", "Run setup_bioenv.sh and click Recheck.") : t("可查看环境配置或继续使用 VCF 分析。", "Open environment setup or continue with VCF analysis.")), winMemNote].filter(Boolean).join(" · ");
    if (installing) {
      const dl = setup?.download && setup.download.active ? setup.download : null;
      const dlPctText = dl && dl.percent != null && Number.isFinite(Number(dl.percent))
        ? `（${t("镜像下载", "Download")} ${Number(dl.percent).toFixed(1)}%）`
        : "";
      title.textContent = (isWindows ? t("正在自动配置本机 WSL / 生信环境", "Automatically configuring local WSL and tools") : t("正在自动配置本机 macOS 生信环境", "Automatically configuring local macOS tools"))
        + (setup?.progress != null ? ` · ${dl ? t("总进度 ", "Total ") : ""}${setup.progress}%` : "…")
        + dlPctText;
      note.textContent = setup?.message || (isWindows ? t("首次使用自动配置；如有 Windows 授权弹窗，请确认。VCF 分析仍可使用。", "First-run setup; approve Windows authorization if prompted. VCF analysis remains available.") : t("正在后台安装 Miniforge3 与生信工具链；VCF 分析仍可使用。", "Installing Miniforge3 and bioinformatics tools in background. VCF analysis remains available."));
    } else if (!checking && !ready && setup && ["error", "cancelled", "bios_required", "reboot_required"].includes(setup.state)) {
      title.textContent = setup.state === "reboot_required" ? t("需重启电脑后继续自动配置", "Restart Windows to continue setup") : setup.state === "bios_required" ? t("请先开启 BIOS 虚拟化", "Enable BIOS virtualization first") : t("自动配置已暂停，可手动续装", "Setup paused; resume manually");
      note.textContent = setup.message || note.textContent;
    } else if (!checking && !ready && setup?.auto_skipped) {
      title.textContent = t("自动配置未继续，请查看配置详情", "Automatic setup not continued; open setup details");
      note.textContent = setup.auto_skipped === "previous_attempt" ? t("此工作台此前已尝试安装，为避免重复下载，请按需手动续装。", "Setup was previously attempted. Resume manually to avoid repeated downloads.") : t("无法保存首次配置状态，请检查软件目录写入权限后手动配置。", "Cannot save first-run state. Check write permissions and set up manually.");
    }
    const homeProgWrap = $("home-env-progress-wrap");
    const homeBarFill = $("home-env-bar-fill");
    const homeDlMetrics = $("home-env-dl-metrics");
    if (homeProgWrap) {
      homeProgWrap.classList.toggle("hidden", !installing);
      if (installing) {
        const dl = setup?.download && setup.download.active ? setup.download : null;
        if (homeBarFill) {
          const barPct = dl && dl.percent != null ? Number(dl.percent) : Number(setup?.progress ?? 0);
          homeBarFill.style.width = `${Math.max(0, Math.min(100, barPct))}%`;
        }
        if (homeDlMetrics) {
          homeDlMetrics.classList.toggle("hidden", !dl);
          homeDlMetrics.innerHTML = dl ? renderSetupDownloadChips(dl) : "";
        }
      }
    }
    $("home-env-dot").className = "up-env-dot " + (!checking && !installing && ready && !state.upstreamEnvError ? "ok" : "warn");
  }

  async function loadUpstreamEnv(showToast = false, force = false) {
    // A single in-flight probe avoids competing WSL cold starts.
    if (state.upstreamEnvPromise) return state.upstreamEnvPromise;
    const condaEnv = ($("up-conda-env")?.value || "mutmap").trim() || "mutmap";
    state.upstreamEnvLoading = true;
    state.upstreamEnvError = "";
    state.upstreamBios = null;
    const seq = ++state.upstreamEnvSeq;
    renderHomeEnvStatus();
    $("btn-up-recheck-env").disabled = true;
    $("up-env-title").textContent = t("正在检测本机 FASTQ 分析引擎…", "Checking local FASTQ tools…");
    syncExpressSendButton();
    syncWslRunButton();
    const url = `/api/upstream/env?conda_env=${encodeURIComponent(condaEnv)}${force ? "&force=true" : ""}`;
    const task = (async () => {
      try {
        // Three distro/tool probes and two cold-start wakeups can exceed 120 s.
        const env = await apiFetch(url, {timeoutMs: 300000});
        if (!force && !env.can_run_wsl && state.upstreamEnv?.can_run_wsl) {
          renderUpstreamEnvBanner(state.upstreamEnv);
          return state.upstreamEnv;
        }
        state.upstreamEnv = env;
        renderUpstreamEnvBanner(env);
        guide.refresh();
        const browserIsWindows = /Win/i.test(`${navigator.platform || ""} ${navigator.userAgent || ""}`);
        const isWin = env ? env.is_windows !== false : browserIsWindows;
        if (isWin && !env.wsl_ready && !env.can_run_wsl) {
          // Read-only firmware check; automatic setup is handled separately.
          apiFetch("/api/upstream/setup/bios-check", {timeoutMs: 20000}).then(bios => {
            if (seq === state.upstreamEnvSeq) { state.upstreamBios = bios; renderHomeEnvStatus(); }
          }).catch(() => {});
        }
        if (showToast) toast(env.can_run_wsl ? t("本机环境检测完成", "Local environment check complete") : t("环境检测完成，可查看配置详情", "Environment check complete; see setup details"), env.can_run_wsl ? "ok" : "info");
        return env;
      } catch (err) {
        state.upstreamEnvError = err.message || t("环境检测失败", "Environment check failed");
        $("up-env-title").textContent = t("环境检测未完成，请重新检测", "Environment check incomplete; retry");
        $("up-env-note").textContent = state.upstreamEnvError;
        $("up-env-dot").className = "up-env-dot warn";
        if (showToast) toast(state.upstreamEnvError, "error");
        return state.upstreamEnv;
      } finally {
        state.upstreamEnvLoading = false;
        state.upstreamEnvPromise = null;
        $("btn-up-recheck-env").disabled = false;
        renderHomeEnvStatus();
        syncWslRunButton();
        syncExpressSendButton();
      }
    })();
    state.upstreamEnvPromise = task;
    return task;
  }

  function renderUpstreamEnvBanner(env) {
    const dot = $("up-env-dot");
    const title = $("up-env-title");
    const note = $("up-env-note");
    const strip = $("up-tools-strip");
    const runWslBtn = $("btn-up-run-wsl");
    const autoBtn = $("btn-up-auto-setup");
    const browserIsWindows = /Win/i.test(`${navigator.platform || ""} ${navigator.userAgent || ""}`);
    const isWindows = env ? env.is_windows !== false : browserIsWindows;
    const isMac = env?.platform === "darwin" || (!env && /Mac/i.test(`${navigator.platform || ""} ${navigator.userAgent || ""}`));

    if (env.can_run_wsl) {
      title.textContent = env.tools?.fastp
        ? t("本机 Clean Data 和 Raw Data 分析环境已就绪", "Local Clean Data and Raw Data tools are ready")
        : t("本机可直接比对 Clean Data，Raw Data 还需 fastp", "Clean Data is ready. Raw Data requires fastp.");
      dot.className = env.tools?.fastp ? "up-env-dot ok" : "up-env-dot warn";
      syncWslRunButton();
      autoBtn.classList.add("hidden");
      const wslRadio = document.querySelector('input[name="up-target"][value="wsl"]');
      if (wslRadio && !state.lastUpstreamBundle) {
        wslRadio.checked = true;
        syncUpstreamTargetUI();
      }
      note.textContent = env.tools?.fastp
        ? t("比对和变异检测工具已就绪，请从下方选择已安装的比对器。", "Select an installed aligner below.")
        : t("本机可直接比对 Clean Data。启用质控前请补装 fastp。", "Direct alignment is available. Install fastp before using QC.");
      if (!env.tools?.fastp && (isWindows || isMac)) {
        autoBtn.classList.remove("hidden");
        autoBtn.textContent = t("补齐 fastp 质控工具", "Install missing fastp");
      }
    } else if (!isWindows) {
      dot.className = "up-env-dot warn";
      title.textContent = isMac
        ? t("macOS 本机生信工具链尚未就绪，点右侧按钮即可一键自动配置", "macOS local tools not ready — click the button on the right to auto-setup")
        : t("本机生信工具链尚未就绪（Linux）", "Local bioinformatics toolchain not ready (Linux)");
      runWslBtn.disabled = true;
      runWslBtn.title = t("请先安装本机生信工具并点击重新检测", "Install local bioinformatics tools and click Recheck");
      if (isMac) {
        autoBtn.classList.remove("hidden");
        autoBtn.textContent = t("✨ 一键自动配置本机 macOS 生信工具", "✨ One-Click Setup Local macOS Tools");
      } else {
        autoBtn.classList.add("hidden");
      }
      note.textContent = env.install_guide?.note || (isMac
        ? t("点击右侧蓝色按钮即可自动安装 Miniforge3 与 fastp / bwa / minimap2 / samtools / bcftools（无需输入密码）。", "Click the blue button to auto-install Miniforge3 and bioinformatics tools without sudo.")
        : t("请运行 setup_bioenv.sh 安装 fastp / bwa / minimap2 / samtools / bcftools 后点击「重新检测」。", "Run setup_bioenv.sh and click Recheck."));
    } else if (env.wsl_ready) {
      dot.className = "up-env-dot warn";
      title.textContent = `已检测到本机 WSL2 (${env.default_distro})，点右侧按钮即可全自动补齐生信工具`;
      runWslBtn.disabled = true;
      runWslBtn.title = "点击上方「一键自动配置本机环境」即可自动补齐工具";
      autoBtn.classList.remove("hidden");
      autoBtn.textContent = "✨ 一键自动补齐本机生信工具（免敲命令）";
      note.textContent = "无需打开命令行！点一下右侧蓝色按钮，系统将自动安装轻量 Conda 与 fastp / minibwa / samtools / bcftools 并点亮全部绿灯。";
    } else {
      dot.className = "up-env-dot warn";
      title.textContent = "首次在本机运行 FASTQ 需要自动配置环境（只需点 1 下，自动保护 C 盘）";
      runWslBtn.disabled = true;
      runWslBtn.title = "点击上方「一键自动配置本机环境」即可自动安装";
      autoBtn.classList.remove("hidden");
      autoBtn.textContent = "✨ 一键自动配置本机环境（免敲命令）";
      note.textContent = "无需任何编程或命令行！点一下右侧按钮即可自动配置本机 WSL2 与全套生信引擎（自动安装到充裕非 C 盘）；或直接点底部按钮生成服务器脚本包。";
    }

    const wslDrvSel = $("up-wsl-install-drive");
    if (wslDrvSel) {
      wslDrvSel.classList.toggle("hidden", !isWindows || Boolean(env.wsl_ready || env.can_run_wsl));
    }
    const upDriveRow = $("up-work-drive-row");
    if (upDriveRow) {
      upDriveRow.classList.toggle("hidden", !isWindows);
    }
    const stgDriveRow = $("stg-work-drive-row");
    if (stgDriveRow) {
      stgDriveRow.classList.toggle("hidden", !isWindows);
    }
    const localTargetCard = document.querySelector('label[data-up-target="wsl"]');
    if (localTargetCard && !isWindows) {
      const ttl = localTargetCard.querySelector(".mode-card-title");
      const tag = localTargetCard.querySelector(".mode-tag");
      const desc = localTargetCard.querySelector(".mode-card-desc");
      if (ttl) ttl.textContent = t("本机 macOS / Linux", "Local macOS / Linux");
      if (tag) tag.textContent = t("原生路径", "Native POSIX");
      if (desc) desc.textContent = t("直接使用本机路径原生运行比对与变异检测", "Run alignment and variant calling directly with native local paths");
    }

    const toolList = isMac
      ? ["fastp", "bwa", "minimap2", "samtools", "bcftools", "tabix"]
      : ["fastp", "minibwa", "bwa-mem2", "bwa", "minimap2", "samtools", "bcftools", "tabix"];
    const tools = env.tools || {};
    strip.innerHTML = toolList
      .map((t) => {
        const ok = Boolean(tools[t]);
        return `<span class="up-tool-chip ${ok ? "ok" : "miss"}">${ok ? "✓" : "○"} ${escapeHtml(t)}</span>`;
      })
      .join("");
    if (isWindows || isMac) {
      pollWslAutoSetupOnce();
    }
  }

  async function startWslAutoSetup(automatic = false) {
    if (state.upstreamSetupStarting || state.upstreamSetupStatus?.state === "running") return;
    state.upstreamSetupStarting = true;
    state.upstreamSetupIsAuto = Boolean(automatic === true);
    renderHomeEnvStatus();
    const condaEnv = ($("up-conda-env")?.value || "mutmap").trim() || "mutmap";
    const installDrive = ($("up-wsl-install-drive")?.value || "auto").trim();
    const btn = $("btn-up-auto-setup");
    btn.disabled = true;
    try {
      const qs = new URLSearchParams({ conda_env: condaEnv });
      if (installDrive && installDrive !== "auto") qs.set("install_drive", installDrive);
      const st = automatic === true
        ? await apiFetch(`/api/upstream/setup/auto-start?${qs.toString()}`, {method:"POST", headers:{"X-PhenoBSA-Startup":"first-run-setup"}})
        : await apiFetch(`/api/upstream/setup/start?${qs.toString()}`, {method:"POST"});
      renderWslAutoSetupPanel(st);
      if (st.state === "running") {
        state.upstreamSetupPollErrors = 0;
        toast(t("已启动自动环境配置，可查看进度", "Automatic environment setup started"), "info");
        scheduleWslAutoSetupPoll();
      } else if (st.state === "done") {
        await loadUpstreamEnv(false, true);
        if (!automatic) {
          if (st.memory_health?.needs_modal) openEnvHealthDialog(st.memory_health);
          else await checkWindowsMemoryHealthAndPrompt({ showToastIfRepaired: true });
        }
      } else if (st.auto_skipped) {
        btn.disabled = false;
      }
    } catch (err) {
      toast(`启动自动配置失败：${err.message}`, automatic === true ? "warn" : "error");
      btn.disabled = false;
      // A lost response may still have started the worker; inspect status, do not repost.
      await pollWslAutoSetupOnce();
    } finally {
      state.upstreamSetupStarting = false;
      renderHomeEnvStatus();
      syncExpressSendButton();
      syncWslRunButton();
    }
  }

  async function cancelWslAutoSetup() {
    try {
      const st = await apiFetch("/api/upstream/setup/cancel", { method: "POST" });
      renderWslAutoSetupPanel(st);
      toast("已安全中止自动配置（已下载缓存已保留）", "info");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function pollWslAutoSetupOnce() {
    try {
      const st = await apiFetch("/api/upstream/setup/status");
      if (st && st.state && st.state !== "idle") {
        if (state.upstreamEnv?.can_run_wsl && state.upstreamEnv.tools?.fastp && st.state !== "running") {
          renderWslAutoSetupPanel({state:"idle"});
          return;
        }
        renderWslAutoSetupPanel(st);
        if (st.state === "running") {
          scheduleWslAutoSetupPoll();
        }
      }
    } catch {}
  }

  function scheduleWslAutoSetupPoll() {
    clearTimeout(state.upstreamSetupTimer);
    const delayMs = state.upstreamSetupStatus?.download?.active ? 1000 : 1500;
    state.upstreamSetupTimer = setTimeout(async () => {
      try {
        const st = await apiFetch("/api/upstream/setup/status");
        renderWslAutoSetupPanel(st);
        if (st.state === "running") {
          scheduleWslAutoSetupPoll();
        } else if (st.state === "done") {
          toast("🎉 本机 FASTQ 分析环境已全自动配置完毕，所有工具已亮绿灯！", "ok");
          await loadUpstreamEnv(false, true);
          if (st.memory_health?.needs_modal) {
            openEnvHealthDialog(st.memory_health);
          } else if (state.upstreamSetupIsAuto === false) {
            void checkWindowsMemoryHealthAndPrompt({ showToastIfRepaired: true });
          }
        } else if (st.state === "reboot_required") {
          toast("基础功能已开启！只需重启一次电脑，登录后将自动装完并打开工作台", "ok");
        } else if (st.state === "bios_required") {
          toast("检测到主板 BIOS 尚未开启 CPU 虚拟化，请按下方指引一键进入 BIOS 开启后再继续。", "warn");
        } else if (st.state === "error") {
          const isProtectivePause = Boolean(state.upstreamSetupIsAuto || st.auto_skipped) || String(st.message || "").includes("为保护已有环境");
          if (isProtectivePause) {
            toast(st.message || "已检测到本机 WSL 发行版但暂未响应，已暂停自动配置（不影响 VCF 与双基因组分析）", "warn");
          } else {
            toast(st.message || "自动配置遇到问题，请查看日志或点击重试", "error");
          }
        }
      } catch (err) {
        console.error(err);
        // Bounded reconnect attempts, never automatically restart installation.
        if (state.upstreamSetupStatus?.state === "running" && ++state.upstreamSetupPollErrors <= 5) scheduleWslAutoSetupPoll();
      }
    }, delayMs);
  }

  function renderWslAutoSetupPanel(st) {
    const panel = $("up-auto-setup-panel");
    const btn = $("btn-up-auto-setup");
    const cancelBtn = $("btn-up-setup-cancel");
    state.upstreamSetupStatus = st || null;
    syncWslRunButton();
    if (st?.state === "running") state.upstreamSetupPollErrors = 0;
    renderHomeEnvStatus();
    syncExpressSendButton();
    if (!st || st.state === "idle") {
      panel.classList.add("hidden");
      btn.disabled = false;
      return;
    }
    panel.classList.remove("hidden");
    panel.classList.toggle("is-reboot", st.state === "reboot_required" || st.state === "bios_required");
    panel.classList.toggle("is-done", st.state === "done");
    panel.classList.toggle("is-error", st.state === "error");

    $("up-setup-stage-title").textContent =
      st.state === "done"
        ? "🎉 本机 FASTQ 分析环境已全部就绪"
        : st.state === "reboot_required"
          ? "🔄 已开启系统功能 · 重启一次电脑后将自动装完"
          : st.state === "bios_required"
            ? "⚙ 需先在主板 BIOS / UEFI 中开启 CPU 虚拟化"
            : st.state === "error"
              ? "⚠ 自动配置暂停，可随时点击按钮断点续装"
              : st.state === "cancelled" ? t("已暂停自动配置，可手动续装", "Setup paused; resume manually")
              : `正在全自动配置：${st.stage_label || "处理中"}…`;
    $("up-setup-target-dir").textContent = st.target_dir ? `安装位置：${st.target_dir}` : "";
    $("up-setup-pct").textContent = `${st.progress ?? 0}%`;
    $("up-setup-bar-fill").style.width = `${st.progress ?? 0}%`;

    const stages = st.stages || [];
    const sMap = st.stage_states || {};
    const icon = { done: "✓", running: "●", failed: "✕", pending: "○" };
    $("up-setup-stages").innerHTML = stages
      .map((s) => {
        const cls = sMap[s.id] || "pending";
        return `<span class="up-setup-step ${cls}"><span>${icon[cls] || "○"}</span> ${escapeHtml(s.label)}</span>`;
      })
      .join("");

    $("up-setup-msg").textContent = st.message || "";
    const dlCard = $("up-setup-dl-card");
    if (dlCard) {
      const dl = st.download && st.download.active ? st.download : null;
      dlCard.classList.toggle("hidden", !dl);
      if (dl) {
        const pctNum = dl.percent != null && Number.isFinite(Number(dl.percent)) ? Math.max(0, Math.min(100, Number(dl.percent))) : 0;
        const srcTag = dl.source ? ` · ${dl.source}${dl.source_index && dl.source_total ? ` (${dl.source_index}/${dl.source_total})` : ""}` : "";
        const lblEl = $("up-setup-dl-label");
        const pctEl = $("up-setup-dl-pct");
        const barEl = $("up-setup-dl-bar-fill");
        const statsEl = $("up-setup-dl-stats");
        if (lblEl) lblEl.textContent = `${dl.label || t("下载文件", "Downloading")}${srcTag}`;
        if (pctEl) pctEl.textContent = dl.percent != null ? `${pctNum.toFixed(1)}%` : "…";
        if (barEl) barEl.style.width = `${pctNum}%`;
        if (statsEl) statsEl.innerHTML = renderSetupDownloadChips(dl);
      }
    }
    const biosBox = $("up-bios-guide-box");
    if (biosBox) {
      const showBios = st.state === "bios_required" || Boolean(st.needs_bios_virt);
      biosBox.classList.toggle("hidden", !showBios);
      if (showBios) {
        const hintEl = $("up-bios-option-name");
        if (hintEl && st.bios_virtualization?.bios_option_hint) {
          hintEl.textContent = st.bios_virtualization.bios_option_hint;
        }
        const rbBtn = $("btn-up-reboot-bios");
        if (rbBtn) {
          rbBtn.classList.toggle("hidden", st.bios_virtualization?.is_uefi === false);
        }
      }
    }
    const logEl = $("up-setup-logs");
    logEl.textContent = (st.logs || []).join("\n");
    logEl.scrollTop = logEl.scrollHeight;

    const isRunning = st.state === "running";
    cancelBtn.classList.toggle("hidden", !isRunning);
    if (btn) {
      btn.disabled = isRunning;
      if (st.state === "error" || st.state === "cancelled" || st.state === "bios_required") {
        btn.textContent = "↻ 继续一键自动配置（断点续传）";
      } else if (isRunning) {
        btn.textContent = "正在自动配置中…";
      }
    }
  }

  async function checkUpstreamDemoAvailable() {
    try {
      const res = await apiFetch("/api/upstream/demo");
      state.upstreamDemo = res;
      $("btn-express-demo-clean").classList.toggle("hidden", !res.available);
      $("btn-express-demo-clean").nextElementSibling?.classList.toggle("hidden", !res.available);
      if (state.setupMode === "raw" || state.setupMode === "clean") {
        $("raw-demo-links").classList.toggle("hidden", !res.available);
      }
    } catch {
      state.upstreamDemo = { available: false };
    }
  }

  function loadUpstreamDemo() {
    const isClean = getUpstreamDataType() === "clean";
    const demo = isClean ? (state.upstreamDemo?.clean_demo || state.upstreamDemo?.demo) : state.upstreamDemo?.demo;
    if (!demo || !state.upstreamDemo?.available) {
      toast(t("未找到完整的 FASTQ 示例，请检查解压目录或选择本地文件。", "FASTQ examples are incomplete. Check the extracted folder or select local files."), "info");
      return;
    }
    const modeRadio = document.querySelector(`input[name="up-mode"][value="${demo.mode || "mutmap"}"]`);
    if (modeRadio) modeRadio.checked = true;
    syncUpstreamModeUI();
    $("up-ref-path").value = demo.ref_path || "";
    $("up-gff-path").value = demo.gff_path || "";
    $("up-s1-r1").value = demo.sample1_r1 || "";
    $("up-s1-r2").value = demo.sample1_r2 || "";
    $("up-s2-r1").value = demo.sample2_r1 || "";
    $("up-s2-r2").value = demo.sample2_r2 || "";
    presetName("up-job-name", demo.name || (isClean ? "官方 Clean Data 直连示例" : "官方 Raw Data 示例"));
    $("up-n-bulk").value = demo.n_bulk || 20;
    $("up-s1-inspect").classList.add("hidden");
    $("up-s2-inspect").classList.add("hidden");
    updateUpstreamReadiness();
    toast(
      isClean
        ? "已载入官方 Clean Data 直连示例，点击「体检 R1/R2」核验后即可生成跳过 fastp 的直连脚本！"
        : "已载入官方双端 Raw Data 示例，点击「体检 R1/R2」或直接生成上游脚本包！",
      "ok"
    );
  }

  async function runFastqInspect(sampleIdx) {
    const r1 = $(sampleIdx === 1 ? "up-s1-r1" : "up-s2-r1").value.trim();
    const r2 = $(sampleIdx === 1 ? "up-s1-r2" : "up-s2-r2").value.trim();
    const box = $(sampleIdx === 1 ? "up-s1-inspect" : "up-s2-inspect");
    const dtype = getUpstreamDataType();
    if (!r1 || !r2) {
      toast(`请先为样本 ${sampleIdx} 同时选择 R1 和 R2 文件`, "error");
      return;
    }
    box.classList.remove("hidden");
    box.innerHTML = `<div class="inspect-meta"><span class="meta-pill">正在纯本地抽检前 2,000 对双端 reads（${dtype === "clean" ? "Clean Data 核验" : "Raw Data 质检"}）…</span></div>`;
    try {
      const data = await apiFetch("/api/upstream/inspect-fastq", {
        method: "POST",
        body: JSON.stringify({ r1_path: r1, r2_path: r2, data_type: dtype }),
      });
      const avgGc = ((data.r1.gc_pct + data.r2.gc_pct) / 2).toFixed(1);
      const minQ30 = Math.min(data.r1.q30_pct, data.r2.q30_pct).toFixed(1);
      const maxAd = Math.max(data.r1.adapter_hit_pct, data.r2.adapter_hit_pct).toFixed(2);
      const metaHtml = [
        `<span class="meta-pill">${dtype === "clean" ? "Clean Data" : "Raw Data"}</span>`,
        `<span class="meta-pill">总大小 ${formatBytes(data.total_size_bytes)}</span>`,
        `<span class="meta-pill">读长 ${data.r1.mean_read_len} / ${data.r2.mean_read_len} bp</span>`,
        `<span class="meta-pill">Q30 ${minQ30}%</span>`,
        `<span class="meta-pill">GC ${avgGc}%</span>`,
        `<span class="meta-pill">接头检出 ${maxAd}%</span>`,
      ].join("");
      const checksHtml = (data.checks || [])
        .map(
          (c) => `
          <div class="check-item ${escapeHtml(c.level)}">
            <div>
              <strong>${escapeHtml(c.title)}</strong>
              <div>${escapeHtml(c.detail)}</div>
            </div>
          </div>`
        )
        .join("");
      const fastpActionHtml =
        dtype === "clean" && data.recommend_trim && !$("up-run-fastp").checked
          ? `<div style="margin-top:8px;"><button type="button" class="btn btn-tinted btn-sm up-enable-fastp-quick">检测到临界质量/接头 · 一键开启 fastp 复检清洗</button></div>`
          : "";
      box.innerHTML = `<div class="inspect-meta">${metaHtml}</div><div class="inspect-checks">${checksHtml}</div>${fastpActionHtml}`;
      const quickBtn = box.querySelector(".up-enable-fastp-quick");
      if (quickBtn) {
        quickBtn.addEventListener("click", () => {
          $("up-run-fastp").checked = true;
          syncUpstreamDataTypeUI();
          updateUpstreamReadiness();
          toast("已开启 fastp 复检清洗，确保彻底去除残留接头与低质量末端", "ok");
        });
      }
      toast(
        dtype === "clean" && data.clean_ready
          ? `样本 ${sampleIdx} Clean Data 核验达标，可直接跳过 fastp 极速比对！`
          : `样本 ${sampleIdx} 双端 FASTQ 体检完成`,
        data.paired_ok ? "ok" : "error"
      );
    } catch (err) {
      box.innerHTML = `<div class="check-item error"><div><strong>FASTQ 体检失败</strong><div>${escapeHtml(err.message)}</div></div></div>`;
      toast(err.message, "error");
    }
  }

  function collectUpstreamPayload() {
    const ref_path = $("up-ref-path").value.trim();
    const s1Src = state.upS1Source || "fastq";
    const sample1_r1 = s1Src === "fastq" ? $("up-s1-r1").value.trim() : "";
    const sample1_r2 = s1Src === "fastq" ? $("up-s1-r2").value.trim() : "";
    const wt_bam_path = s1Src === "reuse_bam" ? ($("up-wt-bam")?.value || "").trim() : null;
    const single_bulk_vs_ref = s1Src === "single_bulk";
    const mode = getUpstreamMode();
    if (single_bulk_vs_ref && mode === "mutmap_plus")
      throw new Error(t("MutMap+ 需要野生型和突变型两个混池。", "MutMap+ requires two bulks."));
    if (!validBulkSizes("up", mode)) throw new Error(t("请检查混池株数", "Check bulk sizes"));
    const ems_only = single_bulk_vs_ref && mode === "mutmap" ? Boolean($("up-ems-only")?.checked) : false;
    const sample2_r1 = $("up-s2-r1").value.trim();
    const sample2_r2 = $("up-s2-r2").value.trim();
    const up_gff_path = ($("up-gff-path")?.value || "").trim();
    if (!ref_path || !up_gff_path || !sample2_r1 || !sample2_r2) {
      if (!ref_path || !up_gff_path) {
        throw new Error(
          !ref_path && !up_gff_path
            ? t("请同时填写参考基因组 FASTA 与基因注释 GFF3/GTF（缺一不可）。", "Both Reference FASTA and GFF3/GTF annotation are required.")
            : !ref_path
              ? t("缺少参考基因组 FASTA，请补充后再启动分析。", "Reference FASTA is required.")
              : t("缺少基因注释 GFF3/GTF，请补充后再启动分析。", "GFF3/GTF annotation is required.")
        );
      }
      throw new Error(t("请完整填写样本 2（突变池）的双端 R1/R2 FASTQ 路径。", "Please select Mutant Bulk R1/R2 FASTQ."));
    }
    if (s1Src === "fastq" && (!sample1_r1 || !sample1_r2)) {
      throw new Error(t("请填写样本 1 的双端 R1/R2 FASTQ，或切换为「⚡ 复用 WT BAM」/「🧪 无亲本跳过」。", "Please select Sample 1 R1/R2 FASTQ, or switch to Reuse WT BAM / WT-Free mode."));
    }
    if (s1Src === "reuse_bam" && !wt_bam_path) {
      throw new Error(t("请选择一个可复用的野生型已比对 BAM 文件。", "Please select a reusable wild-type BAM file."));
    }
    return {
      name: $("up-job-name").value.trim(),
      data_type: getUpstreamDataType(),
      mode,
      ref_path,
      gff_path: $("up-gff-path").value.trim() || null,
      sample1_r1,
      sample1_r2,
      wt_bam_path: wt_bam_path || null,
      single_bulk_vs_ref,
      ems_only,
      sample2_r1,
      sample2_r2,
      run_fastp: $("up-run-fastp").checked,
      keep_clean_fastq: $("up-run-fastp").checked && $("up-keep-clean").checked,
      parallel_samples: $("up-parallel").checked,
      aligner: $("up-aligner").value,
      threads: Math.max(0, parseIntSafe($("up-threads").value, 0)),
      sort_mem: $("up-sort-mem").value.trim() || "auto",
      min_mq: Math.max(0, parseIntSafe($("up-min-mq").value, 40)),
      min_bq: Math.max(0, parseIntSafe($("up-min-bq").value, 18)),
      adjust_mq: 50,
      skip_indels: $("up-skip-indels").checked,
      capture_mode: $("up-capture-mode")?.value === "exome" ? "exome" : "wgs",
      target_bed_path: ($("up-target-bed")?.value || "").trim() || null,
      target_padding: Math.max(0, Math.min(2000, parseIntSafe($("up-target-padding")?.value, 200))),
      skip_markdup: Boolean($("up-skip-markdup")?.checked),
      fastp_strict_order: Boolean($("up-fastp-strict")?.checked),
      target_env: getUpstreamTarget(),
      remote_prefix: $("up-remote-prefix").value.trim(),
      remote_out_dir: $("up-remote-out").value.trim() || "./mutmap_upstream_out",
      conda_env: $("up-conda-env").value.trim() || "mutmap",
      work_drive: ($("up-work-drive")?.value || state.selectedWorkDrive || "auto") === "auto" ? null : ($("up-work-drive")?.value || state.selectedWorkDrive),
      vcf_name: ($("up-vcf-name")?.value || "").trim() || null,
      n_bulk: Math.max(1, parseIntSafe($("up-n-bulk").value, 20)),
      n_wt_bulk: mode === "mutmap_plus" ? Number($("up-n-wt-bulk").value) : null,
      include_indel: mode === "compare" ? !$("up-skip-indels").checked : Boolean($("up-include-indel")?.checked) && !$("up-skip-indels").checked,
      multi_method: true,
      editing_targets: mode === "compare" ? getValidExpressEditingTargets() : [],
    };
  }

  async function generateUpstreamScripts() {
    let payload;
    try {
      payload = collectUpstreamPayload();
    } catch (err) {
      toast(err.message, "error");
      return;
    }
    const btn = $("btn-up-generate");
    btn.disabled = true;
    btn.textContent = "正在生成脚本包…";
    try {
      const bundle = await apiFetch("/api/upstream/generate", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      state.lastUpstreamBundle = bundle;
      state.activeUpstreamScriptTab = "run";

      $("up-output-card").classList.remove("hidden");
      $("up-out-title").textContent =
        bundle.data_type === "clean" && !bundle.run_fastp
          ? "Clean Data 直连比对脚本包已生成（跳过 fastp，纯 LF 换行符）"
          : bundle.data_type === "clean"
            ? "Clean Data 脚本包已生成（含 fastp 复检清洗，纯 LF 换行符）"
            : "Raw Data 上游标准化脚本包已生成（纯 LF 换行符，可直接 Linux / WSL2 运行）";
      $("up-out-dir-label").textContent = `已保存至：${bundle.script_dir}`;
      $("link-up-run-sh").href = bundle.run_script_url;
      $("link-up-setup-sh").href = bundle.setup_script_url;
      $("link-up-env-yml").href = bundle.env_yml_url;
      const runCmd = payload.target_env === "wsl" ? bundle.wsl_run_command : bundle.linux_run_command;
      $("up-run-cmd-pill").innerHTML = `推荐执行命令：<code>${escapeHtml(runCmd)}</code>`;
      renderUpstreamScriptPreview();
      $("up-output-card").scrollIntoView({ behavior: "smooth", block: "nearest" });
      toast(
        bundle.data_type === "clean" && !bundle.run_fastp
          ? "已生成 Clean Data 直连比对脚本包（自动跳过 fastp 提速）！"
          : "已生成标准化上游脚本包（run_upstream_bsa.sh + setup_bioenv.sh + environment_upstream.yml）",
        "ok"
      );
    } catch (err) {
      toast(err.message, "error");
    } finally {
      btn.disabled = false;
      syncUpstreamDataTypeUI();
    }
  }

  function renderUpstreamScriptPreview() {
    const b = state.lastUpstreamBundle;
    if (!b) return;
    const active = state.activeUpstreamScriptTab || "run";
    document.querySelectorAll(".up-script-tab").forEach((t) => {
      t.classList.toggle("active", t.dataset.upScript === active);
    });
    $("up-script-preview").textContent = active === "setup" ? b.setup_content : b.script_content;
  }

  async function copyActiveUpstreamScript() {
    const b = state.lastUpstreamBundle;
    const text = !b ? "" : state.activeUpstreamScriptTab === "setup" ? b.setup_content : b.script_content;
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      toast("已复制当前脚本文本到剪贴板", "ok");
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      toast("已复制当前脚本文本到剪贴板", "ok");
    }
  }

  function resetUpstreamForm() {
    ["up-ref-path", "up-gff-path", "up-s1-r1", "up-s1-r2", "up-wt-bam", "up-s2-r1", "up-s2-r2", "up-job-name", "up-vcf-name", "up-target-bed"].forEach((id) => {
      if ($(id)) $(id).value = "";
    });
    if ($("up-gff-path")) $("up-gff-path").dataset.autoMatched = "false";
    if ($("up-capture-mode")) $("up-capture-mode").value = "wgs";
    if ($("up-target-padding")) $("up-target-padding").value = "200";
    if ($("up-skip-markdup")) $("up-skip-markdup").checked = false;
    if ($("up-include-indel")) $("up-include-indel").checked = false;
    if ($("up-ems-only")) $("up-ems-only").checked = false;
    if ($("up-keep-clean")) $("up-keep-clean").checked = false;
    if ($("up-skip-indels")) $("up-skip-indels").checked = false;
    if ($("up-n-bulk")) $("up-n-bulk").value = "20";
    if ($("up-n-wt-bulk")) $("up-n-wt-bulk").value = "20";
    if ($("up-exome-panel")) $("up-exome-panel").classList.add("hidden");
    ["up-s1-inspect", "up-s2-inspect"].forEach((id) => {
      if ($(id)) {
        $(id).classList.add("hidden");
        $(id).innerHTML = "";
      }
    });
    state.lastUpstreamBundle = null;
    state.upDataTypeManualOverride = false;
    state.upDataTypeDetection = null;
    renderDataTypeAutoNotice("up-dtype-auto-notice", null, getUpstreamDataType(), false);
    if ($("up-output-card")) $("up-output-card").classList.add("hidden");
    if ($("up-script-preview")) $("up-script-preview").textContent = "";
    bindDownloadAnchor("link-up-run-sh", null);
    bindDownloadAnchor("link-up-setup-sh", null);
    bindDownloadAnchor("link-up-env-yml", null);
    state.express.editingTargets = [];
    renderExpressEditingTargets();
    setUpstreamS1Source("fastq");
    renderReusableBamPills();
    updateUpstreamReadiness();
  }

  async function runUpstreamWslJob() {
    let payload;
    try {
      payload = collectUpstreamPayload();
      payload.target_env = "wsl";
    } catch (err) {
      toast(err.message, "error");
      return;
    }
    const btn = $("btn-up-run-wsl");
    if (btn.dataset.submitting === "1") return;
    btn.dataset.submitting = "1";
    btn.disabled = true;
    btn.textContent = "正在启动 WSL2 端到端任务…";
    try {
      const res = await apiFetch("/api/upstream/run-wsl", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      resetUpstreamForm();
      await refreshJobList();
      toastJobSubmitted(res.job, "WSL2 上游 + 下游端到端任务已启动！");
      if (res.job?.id) {
        selectJob(res.job.id, true);
      }
    } catch (err) {
      toast(err.message, "error");
    } finally {
      delete btn.dataset.submitting;
      syncWslRunButton();
    }
  }

  // 染色体位点与滑动窗口明细表模块已抽离至 ./modules/chrom_window_tables.js
  // 常用作物参考基因组库 UI 模块已抽离至 ./modules/genome_hub_ui.js
  /* ==================== 任意材料 / 品种 vs 野生型比较突变与受累基因模块 ==================== */
  function getCompareInputMode() {
    const c = document.querySelector('input[name="cmp-input-mode"]:checked');
    return c ? c.value : "joint_vcf";
  }

  function setCompareInputMode(mode) {
    const target = mode === "two_vcf" || mode === "single_vcf_vs_ref" ? mode : "joint_vcf";
    const r = document.querySelector(`input[name="cmp-input-mode"][value="${target}"]`);
    if (r) r.checked = true;
    syncCompareInputModeUI();
  }

  function syncCompareInputModeUI() {
    const mode = getCompareInputMode();
    document.querySelectorAll(".mode-card[data-cmp-input]").forEach((card) => {
      card.classList.toggle("selected", card.dataset.cmpInput === mode);
    });

    if ($("cmp-wt-vcf-block")) {
      $("cmp-wt-vcf-block").classList.toggle("hidden", mode !== "two_vcf");
    }
    if ($("cmp-vcf-label")) {
      $("cmp-vcf-label").innerHTML =
        mode === "joint_vcf"
          ? '多样本 VCF 文件路径 <span class="req">*</span>'
          : '待测材料 / 品种 / 突变体 VCF 文件路径 <span class="req">*</span>';
    }
    if ($("cmp-col-wt")) $("cmp-col-wt").classList.toggle("hidden", mode !== "joint_vcf");
    if ($("cmp-col-swap")) $("cmp-col-swap").classList.toggle("hidden", mode !== "joint_vcf");
    if ($("cmp-mapper-grid")) {
      $("cmp-mapper-grid").style.gridTemplateColumns = mode === "joint_vcf" ? "" : "minmax(0, 1fr)";
    }
    if ($("cmp-mapper-title-txt")) {
      $("cmp-mapper-title-txt").textContent =
        mode === "joint_vcf" ? "样本对照列映射" : "待测材料样本列选择";
    }
    updateCompareReadiness();
  }

  function updateCompareReadiness() {
    const setItem = (id, cls, icon, text) => {
      const el = $(id);
      if (!el) return;
      el.className = cls;
      el.innerHTML = `<span>${icon}</span> ${escapeHtml(text)}`;
    };

    const mode = getCompareInputMode();
    const vcf = ($("cmp-input-vcf")?.value || "").trim();
    const wtVcf = ($("cmp-wt-vcf")?.value || "").trim();
    const ref = ($("cmp-input-ref")?.value || "").trim();
    const gff = ($("cmp-input-gff")?.value || "").trim();

    if (vcf) setItem("cmp-chk-vcf", "ok", "✓", "已指定待测材料 VCF 文件");
    else setItem("cmp-chk-vcf", "pending", "○", "选择待测材料 VCF 文件");

    if (mode === "single_vcf_vs_ref") {
      setItem("cmp-chk-wt", "ok", "✓", "以参考基因组序列作为野生型对照");
    } else if (mode === "two_vcf") {
      if (wtVcf) setItem("cmp-chk-wt", "ok", "✓", "已指定独立野生型对照 VCF");
      else setItem("cmp-chk-wt", "pending", "○", "选择野生型对照 VCF 文件");
    } else {
      const s1 = $("cmp-select-wt")?.value;
      const s2 = $("cmp-select-mat")?.value;
      if (state.cmpMainInspect && (state.cmpMainInspect.samples || []).length >= 2 && s1 !== s2) {
        setItem("cmp-chk-wt", "ok", "✓", "野生型与待测材料两列映射有效");
      } else if (state.cmpMainInspect && (state.cmpMainInspect.samples || []).length < 2) {
        setItem("cmp-chk-wt", "pending", "!", "该 VCF 仅 1 列样本，可改选单样本对比参考基因组");
      } else {
        setItem("cmp-chk-wt", "pending", "○", "体检 VCF 并映射野生型与待测材料两列");
      }
    }

    const isRiceDemoVcf = vcf.toLowerCase().endsWith("demo_rice_cloned_pheno.vcf.gz");
    if (gff && ref) {
      setItem("cmp-chk-ann", "ok", "✓", t("已配齐参考基因组 FASTA 与 GFF3 注释", "Reference FASTA & GFF3 ready"));
    } else if (isRiceDemoVcf) {
      setItem("cmp-chk-ann", "ok", "✓", t("内置水稻克隆基因表型示范（已预注释）", "Built-in pre-annotated rice demo"));
    } else if (gff && !ref) {
      setItem("cmp-chk-ann", "error", "✕", t("已选 GFF3，请补充参考基因组 FASTA（必填）", "Missing Reference FASTA (required)"));
    } else if (ref && !gff) {
      setItem("cmp-chk-ann", "error", "✕", t("已选 FASTA，请补充基因注释 GFF3/GTF（必填）", "Missing GFF3/GTF annotation (required)"));
    } else {
      setItem("cmp-chk-ann", "pending", "○", t("需同时指定参考基因组 FASTA 与 GFF3 注释", "Select both Reference FASTA and GFF3"));
    }
  }

  function applyComparePreset(preset) {
    document.querySelectorAll(".cmp-preset-chip").forEach((c) => {
      c.classList.toggle("active", c.dataset.cmpPreset === preset);
    });
    if (preset === "all") {
      $("cmp-zygosity").value = "all";
      $("cmp-include-indel").checked = true;
      $("cmp-ems-only").checked = false;
      $("cmp-diff-scope").value = "target_mutations";
      toast("已应用「全面差异扫描」预设：保留 SNP + INDEL（纯合与杂合）", "ok");
    } else if (preset === "hom") {
      $("cmp-zygosity").value = "hom_only";
      $("cmp-include-indel").checked = true;
      $("cmp-ems-only").checked = false;
      $("cmp-diff-scope").value = "target_mutations";
      toast("已应用「仅纯合稳定突变」预设：聚焦待测材料纯合变异位点", "ok");
    } else if (preset === "ems") {
      $("cmp-zygosity").value = "hom_only";
      $("cmp-include-indel").checked = false;
      $("cmp-ems-only").checked = true;
      $("cmp-diff-scope").value = "target_mutations";
      toast("已应用「EMS 经典诱变筛查」预设：仅保留纯合 G→A / C→T 转换", "ok");
    }
  }

  async function runCompareVcfInspect(vcfPath, role = "main", presetS1 = null, presetS2 = null) {
    if (role === "wt") {
      const box = $("cmp-wt-inspect-box");
      box.classList.remove("hidden");
      $("cmp-wt-meta-bar").innerHTML = `<span class="meta-pill">正在解析野生型对照 VCF…</span>`;
      $("cmp-wt-sample-row").classList.add("hidden");
      try {
        const info = await apiFetch("/api/vcf/inspect", {
          method: "POST",
          body: JSON.stringify({ path: vcfPath }),
        });
        state.cmpWtInspect = info;
        $("cmp-wt-meta-bar").innerHTML = `
          <span class="meta-pill">大小：<strong>${escapeHtml(formatBytes(info.file_size_bytes))}</strong></span>
          <span class="meta-pill">样本列：<strong>${info.samples.length}</strong></span>
          <span class="meta-pill">Contig：<strong>${info.n_contigs}</strong></span>
        `;
        if (info.samples && info.samples.length >= 1) {
          const sel = $("cmp-select-wt-file-sample");
          sel.innerHTML = info.samples
            .map((s) => `<option data-i18n-skip="1" value="${s.index}">[${s.index + 1}] ${escapeHtml(s.name)}</option>`)
            .join("");
          sel.value = String(presetS1 != null ? presetS1 : 0);
          $("cmp-wt-sample-row").classList.toggle("hidden", info.samples.length <= 1);
        }
      } catch (err) {
        state.cmpWtInspect = null;
        $("cmp-wt-meta-bar").innerHTML = `<span style="color:var(--red-text);">野生型 VCF 解析失败：${escapeHtml(err.message)}</span>`;
      }
      updateCompareReadiness();
      return;
    }

    const box = $("cmp-vcf-inspect-box");
    box.classList.remove("hidden");
    $("cmp-vcf-meta-bar").innerHTML = `<span class="meta-pill">正在体检解析 VCF 表头与样本列…</span>`;
    $("cmp-vcf-checks-list").innerHTML = "";
    $("cmp-sample-mapper").classList.add("hidden");

    try {
      const info = await apiFetch("/api/vcf/inspect", {
        method: "POST",
        body: JSON.stringify({ path: vcfPath }),
      });
      state.cmpMainInspect = info;
      $("cmp-vcf-meta-bar").innerHTML = `
        <span class="meta-pill">大小：<strong>${escapeHtml(formatBytes(info.file_size_bytes))}</strong></span>
        <span class="meta-pill">样本列：<strong>${info.samples.length}</strong></span>
        <span class="meta-pill">Contig：<strong>${info.n_contigs}</strong></span>
        <span class="meta-pill">GT：<strong>${info.has_gt ? "支持" : "缺失"}</strong></span>
        <span class="meta-pill">AD/深度：<strong>${info.has_ad ? "含 AD" : "仅 GT/DP"}</strong></span>
      `;
      const checksHtml = [];
      if (info.has_gt) {
        checksHtml.push(`<div class="check-row ok"><span class="check-icon">✓</span><div><strong>基因型字段可用</strong> — 检测到 ${info.samples.length} 列样本，支持直接开展材料对比突变与受累基因分析。</div></div>`);
      } else {
        checksHtml.push(`<div class="check-row error"><span class="check-icon">✕</span><div><strong>缺少 GT 基因型字段</strong> — 请确认输入为包含样本基因型列的标准 VCF。</div></div>`);
      }
      if (info.samples.length === 1 && getCompareInputMode() === "joint_vcf") {
        checksHtml.push(`<div class="check-row warn"><span class="check-icon">!</span><div><strong>仅检测到 1 列样本</strong> — 可自动切换左侧「单样本对比参考基因组」或「两个独立 VCF 文件」模式。</div></div>`);
      }
      $("cmp-vcf-checks-list").innerHTML = checksHtml.join("");

      if (info.samples && info.samples.length >= 1) {
        const optsHtml = info.samples
          .map((s) => {
            const dpTxt = s.preview_median_depth != null ? ` (~${s.preview_median_depth}×)` : "";
            return `<option value="${s.index}">[${s.index + 1}] ${escapeHtml(s.name)}${dpTxt}</option>`;
          })
          .join("");
        $("cmp-select-wt").innerHTML = optsHtml;
        $("cmp-select-mat").innerHTML = optsHtml;
        if (info.samples.length >= 2) {
          $("cmp-select-wt").value = String(presetS1 != null ? presetS1 : info.default_sample1_index);
          $("cmp-select-mat").value = String(presetS2 != null ? presetS2 : info.default_sample2_index);
        } else {
          $("cmp-select-wt").value = "0";
          $("cmp-select-mat").value = String(presetS2 != null ? presetS2 : 0);
        }
        $("cmp-sample-mapper").classList.remove("hidden");
      }
    } catch (err) {
      state.cmpMainInspect = null;
      $("cmp-vcf-meta-bar").innerHTML = "";
      $("cmp-vcf-checks-list").innerHTML = `<div class="check-row error"><span class="check-icon">✕</span><div><strong>VCF 解析失败</strong> — ${escapeHtml(err.message)}</div></div>`;
    }
    syncCompareInputModeUI();
  }

  async function loadCompareDemo() {
    try {
      const data = await apiFetch("/api/demo");
      const demo = data.demos?.mutmap;
      if (!demo) throw new Error("未找到内置示例数据");
      switchView("setup");
      await fillCompareFormFromConfig({
        name: "材料对比示例 · 突变体 vs 野生型对照（含 GFF3 注释）",
        mode: "compare",
        compare_input_mode: "joint_vcf",
        vcf_path: demo.vcf_path,
        ref_path: demo.ref_path,
        gff_path: demo.gff_path,
        sample1_index: demo.sample1_index,
        sample2_index: demo.sample2_index,
        compare_min_depth: 5,
        compare_min_qual: 20,
        compare_min_alt_af: 0.2,
        compare_zygosity: "all",
        compare_diff_scope: "target_mutations",
        include_indel: true,
        compare_ems_only: false,
        out_format: "png",
      });
      toast("已载入材料对比示例（含参考基因组与 GFF3），点击「开始材料对比分析」即可查看受累突变基因总表", "ok");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function fillCompareFormFromConfig(cfg) {
    setSetupMode("compare");
    setCompareInputMode(cfg.compare_input_mode || "joint_vcf");
    $("cmp-input-vcf").value = cfg.vcf_path || "";
    $("cmp-wt-vcf").value = cfg.wt_vcf_path || "";
    $("cmp-input-ref").value = cfg.ref_path || "";
    $("cmp-input-gff").value = cfg.gff_path || "";
    presetName("cmp-job-name", cfg.name || "");
    $("cmp-min-depth").value = cfg.compare_min_depth ?? 5;
    $("cmp-min-qual").value = cfg.compare_min_qual ?? 20;
    $("cmp-min-af").value = cfg.compare_min_alt_af ?? 0.2;
    $("cmp-zygosity").value = cfg.compare_zygosity || "all";
    $("cmp-diff-scope").value = cfg.compare_diff_scope || "target_mutations";
    $("cmp-format").value = cfg.out_format || "png";
    $("cmp-include-indel").checked = cfg.include_indel !== false;
    $("cmp-ems-only").checked = Boolean(cfg.compare_ems_only);
    state.express.editingTargets = Array.isArray(cfg.editing_targets)
      ? cfg.editing_targets.map((it, idx) => ({
          name: it.name || `Target_${idx + 1}`,
          sgrna: it.sgrna || "",
          pam: it.pam ?? "NGG",
          pam_side: it.pam_side === "5prime" ? "5prime" : "3prime",
          locus: it.locus || "",
          window_bp: it.window_bp ?? 20,
        }))
      : [];
    renderExpressEditingTargets();
    if (state.express.editingTargets.length) {
      const det = $("setup-cmp-targets-list")?.closest("details");
      if (det) det.open = true;
    }

    if (cfg.compare_input_mode === "two_vcf" && cfg.wt_vcf_path) {
      await runCompareVcfInspect(cfg.wt_vcf_path, "wt", cfg.sample1_index);
    }
    if (cfg.vcf_path) {
      await runCompareVcfInspect(cfg.vcf_path, "main", cfg.sample1_index, cfg.sample2_index);
    }
    updateCompareReadiness();
  }

  function resetCompareForm() {
    setCompareInputMode("joint_vcf");
    ["cmp-input-vcf", "cmp-wt-vcf", "cmp-input-ref", "cmp-input-gff", "cmp-job-name"].forEach((id) => {
      if ($(id)) $(id).value = "";
    });
    if ($("cmp-input-gff")) $("cmp-input-gff").dataset.autoMatched = "false";
    $("cmp-vcf-inspect-box").classList.add("hidden");
    $("cmp-vcf-inspect-box").innerHTML = "";
    $("cmp-wt-inspect-box").classList.add("hidden");
    $("cmp-wt-inspect-box").innerHTML = "";
    if ($("cmp-sample-mapper")) $("cmp-sample-mapper").classList.add("hidden");
    if ($("cmp-wt-sample-row")) $("cmp-wt-sample-row").classList.add("hidden");
    ["cmp-select-wt", "cmp-select-mat", "cmp-select-wt-file-sample"].forEach((id) => {
      if ($(id)) $(id).innerHTML = "";
    });
    state.cmpMainInspect = null;
    state.cmpWtInspect = null;
    $("cmp-min-depth").value = "5";
    $("cmp-min-qual").value = "20";
    $("cmp-min-af").value = "0.2";
    applyComparePreset("all");
    state.express.editingTargets = [];
    renderExpressEditingTargets();
    updateCompareReadiness();
  }

  async function startCompareJob() {
    const inputMode = getCompareInputMode();
    const vcfPath = $("cmp-input-vcf").value.trim();
    const wtVcfPath = $("cmp-wt-vcf").value.trim();
    if (!vcfPath) {
      toast("请先选择待测材料 VCF 文件", "error");
      return;
    }
    if (inputMode === "two_vcf" && !wtVcfPath) {
      toast("双独立 VCF 模式下请同时选择野生型对照 VCF 文件", "error");
      return;
    }

    const gffPath = $("cmp-input-gff").value.trim();
    const refPath = $("cmp-input-ref").value.trim();
    const isRiceDemoVcf = vcfPath.toLowerCase().endsWith("demo_rice_cloned_pheno.vcf.gz");
    if (!isRiceDemoVcf && (!refPath || !gffPath)) {
      toast(
        !refPath && !gffPath
          ? t("请同时选择参考基因组 FASTA 与基因注释 GFF3/GTF 文件（缺一不可）", "Select both Reference FASTA and GFF3/GTF annotation first")
          : !refPath
            ? t("缺少参考基因组 FASTA 文件，补齐后才能启动分析", "Reference FASTA is required before starting")
            : t("缺少基因注释 GFF3/GTF 文件，补齐后才能启动分析", "GFF3/GTF annotation is required before starting"),
        "error"
      );
      return;
    }

    if (!state.cmpMainInspect) {
      await runCompareVcfInspect(vcfPath, "main");
      if (state.cmpMainInspect) {
        toast(t("已体检读取待测材料 VCF，请核对样本列后再点击开始分析。", "VCF inspected — verify sample columns before starting."), "info");
      }
      return;
    }
    if (inputMode === "two_vcf" && !state.cmpWtInspect) {
      await runCompareVcfInspect(wtVcfPath, "wt");
      if (state.cmpWtInspect) {
        toast(t("已体检读取野生型对照 VCF，请核对样本列后再点击开始分析。", "WT VCF inspected — verify sample column before starting."), "info");
      }
      return;
    }

    let s1Idx = 0;
    let s2Idx = 0;
    let s1Name = null;
    let s2Name = null;
    const mainSamples = state.cmpMainInspect?.samples || [];
    if (inputMode === "joint_vcf") {
      s1Idx = parseIntSafe($("cmp-select-wt").value, 0);
      s2Idx = parseIntSafe($("cmp-select-mat").value, 1);
      if (s1Idx === s2Idx) {
        toast("野生型对照与待测材料不能选择同一个样本列", "error");
        return;
      }
      s1Name = mainSamples[s1Idx]?.name || null;
      s2Name = mainSamples[s2Idx]?.name || null;
    } else if (inputMode === "two_vcf") {
      s1Idx = parseIntSafe($("cmp-select-wt-file-sample")?.value, 0);
      s2Idx = parseIntSafe($("cmp-select-mat")?.value, 0);
      s1Name = state.cmpWtInspect?.samples?.[s1Idx]?.name || null;
      s2Name = mainSamples[s2Idx]?.name || null;
    } else {
      s1Idx = 0;
      s2Idx = parseIntSafe($("cmp-select-mat")?.value, 0);
      s1Name = "参考基因组 (REF)";
      s2Name = mainSamples[s2Idx]?.name || null;
    }

    const payload = {
      name: $("cmp-job-name").value.trim(),
      mode: "compare",
      compare_input_mode: inputMode,
      vcf_path: vcfPath,
      wt_vcf_path: inputMode === "two_vcf" ? wtVcfPath : null,
      sample1_index: s1Idx,
      sample2_index: s2Idx,
      sample1_name: s1Name,
      sample2_name: s2Name,
      ref_path: refPath || null,
      gff_path: gffPath || null,
      compare_min_depth: Math.max(0, parseIntSafe($("cmp-min-depth").value, 5)),
      compare_min_qual: Math.max(0, parseFloatSafe($("cmp-min-qual").value, 20)),
      compare_min_alt_af: Math.max(0, Math.min(1, parseFloatSafe($("cmp-min-af").value, 0.2))),
      compare_zygosity: $("cmp-zygosity").value || "all",
      compare_diff_scope: $("cmp-diff-scope").value || "target_mutations",
      include_indel: $("cmp-include-indel").checked,
      compare_ems_only: $("cmp-ems-only").checked,
      out_format: $("cmp-format").value || "png",
      dpi: 300,
      multi_method: false,
      html_report: true,
      editing_targets: getValidExpressEditingTargets(),
    };

    const btn = $("btn-cmp-start");
    btn.disabled = true;
    try {
      const res = await apiFetch("/api/jobs", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      resetCompareForm();
      await refreshJobList();
      toastJobSubmitted(res.job, "材料对比突变分析已启动，正在实时监控进度…");
      selectJob(res.job.id, true);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  }

  function bindCompareEvents() {
    if ($("btn-cmp-demo")) $("btn-cmp-demo").addEventListener("click", loadCompareDemo);
    if ($("btn-cmp-demo-pheno")) $("btn-cmp-demo-pheno").addEventListener("click", () => loadRicePhenoDemo(false));

    document.querySelectorAll('input[name="cmp-input-mode"]').forEach((r) => {
      r.addEventListener("change", syncCompareInputModeUI);
    });
    document.querySelectorAll(".cmp-preset-chip").forEach((chip) => {
      chip.addEventListener("click", () => applyComparePreset(chip.dataset.cmpPreset));
    });

    $("btn-cmp-pick-vcf").addEventListener("click", async () => {
      const p = await pickNativeFile("vcf", $("cmp-input-vcf").value);
      if (p) {
        $("cmp-input-vcf").value = p;
        await runCompareVcfInspect(p, "main");
      }
    });
    $("btn-cmp-inspect-vcf").addEventListener("click", () => {
      const p = $("cmp-input-vcf").value.trim();
      if (!p) {
        toast("请先输入或选择 VCF 文件路径", "error");
        return;
      }
      runCompareVcfInspect(p, "main");
    });

    $("btn-cmp-pick-wt-vcf").addEventListener("click", async () => {
      const p = await pickNativeFile("vcf", $("cmp-wt-vcf").value);
      if (p) {
        $("cmp-wt-vcf").value = p;
        await runCompareVcfInspect(p, "wt");
      }
    });
    $("btn-cmp-inspect-wt-vcf").addEventListener("click", () => {
      const p = $("cmp-wt-vcf").value.trim();
      if (!p) {
        toast("请先选择野生型对照 VCF 文件", "error");
        return;
      }
      runCompareVcfInspect(p, "wt");
    });

    $("btn-cmp-swap").addEventListener("click", () => {
      const s1 = $("cmp-select-wt");
      const s2 = $("cmp-select-mat");
      const tmp = s1.value;
      s1.value = s2.value;
      s2.value = tmp;
      updateCompareReadiness();
      toast("已互换野生型对照与待测材料列", "ok");
    });

    $("btn-cmp-pick-ref").addEventListener("click", async () => {
      const p = await pickNativeFile("fasta", $("cmp-input-ref").value);
      if (p) {
        $("cmp-input-ref").value = p;
        await autoMountSiblingAnnotation(p, "cmp-input-gff", updateCompareReadiness);
        updateCompareReadiness();
      }
    });
    $("btn-cmp-clear-ref").addEventListener("click", () => {
      $("cmp-input-ref").value = "";
      clearAutoMatchedAnnotation("cmp-input-gff");
      updateCompareReadiness();
    });
    $("btn-cmp-pick-gff").addEventListener("click", async () => {
      const p = await pickNativeFile("gff", $("cmp-input-gff").value || $("cmp-input-ref").value);
      if (p) {
        $("cmp-input-gff").value = p;
        markAnnotationManual("cmp-input-gff");
        updateCompareReadiness();
      }
    });
    $("btn-cmp-clear-gff").addEventListener("click", () => {
      $("cmp-input-gff").value = "";
      markAnnotationManual("cmp-input-gff");
      updateCompareReadiness();
    });

    ["cmp-input-vcf", "cmp-wt-vcf", "cmp-input-ref", "cmp-input-gff"].forEach((id) => {
      if ($(id)) $(id).addEventListener("input", () => {
        if (id === "cmp-input-gff") markAnnotationManual(id);
        updateCompareReadiness();
      });
    });
    if ($("cmp-input-ref")) $("cmp-input-ref").addEventListener("change", () => {
      const value = $("cmp-input-ref").value.trim();
      if (value) autoMountSiblingAnnotation(value, "cmp-input-gff", updateCompareReadiness);
      else clearAutoMatchedAnnotation("cmp-input-gff");
    });
    if ($("cmp-select-wt")) $("cmp-select-wt").addEventListener("change", updateCompareReadiness);
    if ($("cmp-select-mat")) $("cmp-select-mat").addEventListener("change", updateCompareReadiness);

    $("btn-cmp-reset").addEventListener("click", resetCompareForm);
    $("btn-cmp-start").addEventListener("click", startCompareJob);

    // 结果中心 —— 存在突变的基因总表 4 张统计卡联动筛选
    const syncCmpgMiniCardActive = (key = null) => {
      const k = key || (state.cmpgHomOnly ? "hom" : state.cmpgImpact === "HIGH" ? "high" : state.cmpgImpact === "CODING" ? "coding" : "all");
      document.querySelectorAll("#subtab-cmpgenes [data-cmpg-kpi]").forEach((c) => {
        c.classList.toggle("mini-active", c.dataset.cmpgKpi === k);
      });
    };
    document.querySelectorAll("#subtab-cmpgenes [data-cmpg-kpi]").forEach((card) => {
      const trigger = () => {
        clearTimeout(state.cmpgSearchTimer);
        const k = card.dataset.cmpgKpi || "all";
        state.cmpgSearch = ($("cmpg-search-input")?.value || "").trim();
        if (k === "coding") {
          state.cmpgImpact = "CODING";
          state.cmpgHomOnly = false;
        } else if (k === "high") {
          state.cmpgImpact = "HIGH";
          state.cmpgHomOnly = false;
        } else if (k === "hom") {
          state.cmpgImpact = "ALL";
          state.cmpgHomOnly = true;
        } else {
          state.cmpgImpact = "ALL";
          state.cmpgHomOnly = false;
        }
        if ($("cmpg-hom-only")) $("cmpg-hom-only").checked = state.cmpgHomOnly;
        document.querySelectorAll("#cmpg-impact-group .filter-pill").forEach((b) => {
          b.classList.toggle("active", (b.dataset.cmpgImpact || "ALL") === state.cmpgImpact);
        });
        syncCmpgMiniCardActive(k);
        fetchCompareGenes(1);
        scrollElementIntoView($("cmpg-impact-group"));
      };
      card.addEventListener("click", trigger);
      card.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          trigger();
        }
      });
    });

    // 结果中心 —— 存在突变的基因总表交互事件
    $("cmpg-impact-group").addEventListener("click", (e) => {
      const btn = e.target.closest(".filter-pill");
      if (!btn) return;
      clearTimeout(state.cmpgSearchTimer);
      state.cmpgSearch = ($("cmpg-search-input")?.value || "").trim();
      state.cmpgImpact = btn.dataset.cmpgImpact || "ALL";
      document.querySelectorAll("#cmpg-impact-group .filter-pill").forEach((b) => {
        b.classList.toggle("active", b === btn);
      });
      syncCmpgMiniCardActive();
      fetchCompareGenes(1);
    });
    $("cmpg-chrom-select").addEventListener("change", (e) => {
      clearTimeout(state.cmpgSearchTimer);
      state.cmpgSearch = ($("cmpg-search-input")?.value || "").trim();
      state.cmpgChrom = e.target.value || "ALL";
      fetchCompareGenes(1);
    });
    $("cmpg-sort-select").addEventListener("change", (e) => {
      clearTimeout(state.cmpgSearchTimer);
      state.cmpgSearch = ($("cmpg-search-input")?.value || "").trim();
      state.cmpgSort = e.target.value || "impact";
      fetchCompareGenes(1);
    });
    $("cmpg-hom-only").addEventListener("change", (e) => {
      clearTimeout(state.cmpgSearchTimer);
      state.cmpgSearch = ($("cmpg-search-input")?.value || "").trim();
      state.cmpgHomOnly = e.target.checked;
      syncCmpgMiniCardActive();
      fetchCompareGenes(1);
    });
    $("cmpg-body-only").addEventListener("change", (e) => {
      clearTimeout(state.cmpgSearchTimer);
      state.cmpgSearch = ($("cmpg-search-input")?.value || "").trim();
      state.cmpgBodyOnly = e.target.checked;
      fetchCompareGenes(1);
    });
    $("cmpg-search-input").addEventListener("input", (e) => {
      clearTimeout(state.cmpgSearchTimer);
      state.cmpgSearch = (e.target.value || "").trim();
      state.cmpgSearchTimer = setTimeout(() => fetchCompareGenes(1), 220);
    });
    $("btn-cmpg-prev").addEventListener("click", () => {
      if (state.cmpgPage > 1) fetchCompareGenes(state.cmpgPage - 1);
    });
    $("btn-cmpg-next").addEventListener("click", () => {
      if (state.cmpgPage < state.cmpgTotalPages) fetchCompareGenes(state.cmpgPage + 1);
    });
    $("btn-cmpg-export-filtered").addEventListener("click", () => {
      const jobId = state.activeJobResults?.job?.id;
      if (!jobId) return;
      const qs = new URLSearchParams({
        impact: state.cmpgImpact,
        chrom: state.cmpgChrom,
        hom_only: String(state.cmpgHomOnly),
        gene_body_only: String(state.cmpgBodyOnly),
        search: state.cmpgSearch,
      });
      window.location.href = `/api/jobs/${encodeURIComponent(jobId)}/compare/genes/export?${qs.toString()}`;
    });

    // 结果中心 —— 差异突变位点明细表交互事件
    $("cmpv-impact-group").addEventListener("click", (e) => {
      const btn = e.target.closest(".filter-pill");
      if (!btn) return;
      clearTimeout(state.cmpvSearchTimer);
      state.cmpvSearch = ($("cmpv-search-input")?.value || "").trim();
      state.cmpvImpact = btn.dataset.cmpvImpact || "ALL";
      document.querySelectorAll("#cmpv-impact-group .filter-pill").forEach((b) => {
        b.classList.toggle("active", b === btn);
      });
      fetchCompareVariants(1);
    });
    $("cmpv-chrom-select").addEventListener("change", (e) => {
      clearTimeout(state.cmpvSearchTimer);
      state.cmpvSearch = ($("cmpv-search-input")?.value || "").trim();
      state.cmpvChrom = e.target.value || "ALL";
      fetchCompareVariants(1);
    });
    $("cmpv-difftype-select").addEventListener("change", (e) => {
      clearTimeout(state.cmpvSearchTimer);
      state.cmpvSearch = ($("cmpv-search-input")?.value || "").trim();
      state.cmpvDiffType = e.target.value || "ALL";
      fetchCompareVariants(1);
    });
    $("cmpv-vartype-select").addEventListener("change", (e) => {
      clearTimeout(state.cmpvSearchTimer);
      state.cmpvSearch = ($("cmpv-search-input")?.value || "").trim();
      state.cmpvVarType = e.target.value || "ALL";
      fetchCompareVariants(1);
    });
    $("cmpv-search-input").addEventListener("input", (e) => {
      clearTimeout(state.cmpvSearchTimer);
      state.cmpvSearch = (e.target.value || "").trim();
      state.cmpvSearchTimer = setTimeout(() => fetchCompareVariants(1), 220);
    });
    $("btn-cmpv-clear-gene").addEventListener("click", () => {
      state.cmpvGene = "";
      $("cmpv-gene-chip").classList.add("hidden");
      fetchCompareVariants(1);
    });
    $("btn-cmpv-prev").addEventListener("click", () => {
      if (state.cmpvPage > 1) fetchCompareVariants(state.cmpvPage - 1);
    });
    $("btn-cmpv-next").addEventListener("click", () => {
      if (state.cmpvPage < state.cmpvTotalPages) fetchCompareVariants(state.cmpvPage + 1);
    });
    $("btn-cmpv-export-filtered").addEventListener("click", () => {
      const jobId = state.activeJobResults?.job?.id;
      if (!jobId) return;
      const qs = new URLSearchParams({
        chrom: state.cmpvChrom,
        impact: state.cmpvImpact,
        diff_type: state.cmpvDiffType,
        var_type: state.cmpvVarType,
        gene: state.cmpvGene,
        search: state.cmpvSearch,
      });
      window.location.href = `/api/jobs/${encodeURIComponent(jobId)}/compare/variants/export?${qs.toString()}`;
    });
  }

  function renderCompareResults(res) {
    const cmp = res.compare;
    if (!cmp) return;
    const kpi = cmp.kpi || {};
    const modeNames = {
      joint_vcf: "多样本 VCF 双列对比",
      two_vcf: "双独立 VCF 对比",
      single_vcf_vs_ref: "单样本对比参考基因组",
      two_genomes: "双基因组序列对比",
    };
    const annNames = {
      gff3_builtin: `内置纯 Python GFF3 注释 (${cmp.annotation_stats?.gff_file || ""})`,
      vcf_ann: "沿用输入 VCF 内置 INFO/ANN 注释",
      none: "未配置 GFF3 基因注释",
    };

    const ga = cmp.genome_alignment;
    const gaMetaHtml = ga
      ? `<div style="margin-top:4px;font-size:12px;color:var(--muted);">
           ${escapeHtml(t(
             `比对引擎：${ga.engine || "auto"} · 预设：${ga.preset || "asm5"} · 覆盖率：${ga.coverage_pct ?? 0}% · 一致性：${ga.identity_pct ?? 0}% · 区块：${(ga.n_blocks ?? 0).toLocaleString()} · 大片段 SV：${(ga.n_svs ?? 0).toLocaleString()}`,
             `Engine: ${ga.engine || "auto"} · Preset: ${ga.preset || "asm5"} · Coverage: ${ga.coverage_pct ?? 0}% · Identity: ${ga.identity_pct ?? 0}% · Blocks: ${(ga.n_blocks ?? 0).toLocaleString()} · Large SVs: ${(ga.n_svs ?? 0).toLocaleString()}`
           ))}
           ${cmp.sv_tsv_url ? ` · <a href="${escapeHtml(cmp.sv_tsv_url)}" download="structural_variants.tsv">${escapeHtml(t("下载 SV 清单 (.tsv)", "Download SVs (.tsv)"))}</a>` : ""}
           ${cmp.raw_diff_vcf_url ? ` · <a href="${escapeHtml(cmp.raw_diff_vcf_url)}" download="genome_diff.vcf.gz">${escapeHtml(t("下载原始差异 VCF", "Download raw diff VCF"))}</a>` : ""}
         </div>`
      : "";

    $("cmp-context-banner").innerHTML = `
      <div>
        <span class="badge purple" style="margin-right:6px;">${escapeHtml(modeNames[cmp.input_mode] || cmp.input_mode)}</span>
        <strong>野生型对照：</strong><code>${escapeHtml(cmp.wt_sample_name || "WT")}</code>
        <span style="margin:0 8px;color:var(--muted);">vs</span>
        <strong>待测材料：</strong><code>${escapeHtml(cmp.target_sample_name || "Material")}</code>
        ${gaMetaHtml}
      </div>
      <div class="muted" style="font-size:12px;">${escapeHtml(annNames[cmp.annotation_source] || "")}</div>
    `;

    // 关键诊断提示（如染色体命名不匹配或未挂 GFF3）
    const diags = (cmp.diagnostics || []).filter((d) => d.severity === "error" || d.severity === "warn");
    $("cmp-diag-alerts").innerHTML = diags
      .map((d) => {
        const cls = d.severity === "error" ? "error" : "warn";
        const icon = d.severity === "error" ? "✕" : "!";
        return `
          <div class="check-row ${cls}" style="margin-bottom:12px;">
            <span class="check-icon">${icon}</span>
            <div><strong>${escapeHtml(d.message)}</strong><div class="muted" style="margin-top:2px;">建议：${escapeHtml(d.suggestion || "")}</div></div>
          </div>`;
      })
      .join("");

    if (cmp.unverified_wt_url) {
      const link = document.createElement("a");
      link.className = "btn";
      link.href = cmp.unverified_wt_url;
      link.download = "unverified_wt_sites.tsv";
      link.textContent = t("下载待验证 WT 位点", "Download unverified WT sites") + ` (${cmp.unverified_wt_count || 0})`;
      $("cmp-diag-alerts").appendChild(link);
    }
    $("cmpg-kpi-total").textContent = (kpi.n_mutated_genes ?? 0).toLocaleString();
    $("cmpg-kpi-coding").textContent = (kpi.n_coding_genes ?? 0).toLocaleString();
    $("cmpg-kpi-high").textContent = (kpi.n_high_genes ?? 0).toLocaleString();
    const homPct = kpi.n_variants > 0 ? ((kpi.n_hom / kpi.n_variants) * 100).toFixed(1) : "0.0";
    $("cmpg-kpi-hom").textContent = `${(kpi.n_hom ?? 0).toLocaleString()} (${homPct}%) · G>A/C>T ${kpi.ems_pct ?? 0}%`;

    bindDownloadAnchor("btn-cmpg-export-all", cmp.genes_csv_url);
    bindDownloadAnchor("btn-cmpv-export-all", cmp.vars_csv_url);
    bindDownloadAnchor("btn-cmp-chrom-csv", cmp.chrom_csv_url);
    bindDownloadAnchor("btn-cmpg-download-vcf", cmp.ann_vcf_url);

    // 填充染色体下拉筛选选项
    const chromOpts = [
      `<option value="ALL">全部染色体 (${(cmp.chroms || []).length})</option>`,
      ...(cmp.chroms || []).map((c) => `<option value="${escapeHtml(c.chrom)}">${escapeHtml(c.chrom)} (${c.n_total})</option>`),
    ].join("");
    $("cmpg-chrom-select").innerHTML = chromOpts;
    $("cmpv-chrom-select").innerHTML = chromOpts;

    // 重置筛选状态
    state.cmpgImpact = "ALL";
    state.cmpgChrom = "ALL";
    state.cmpgHomOnly = false;
    state.cmpgBodyOnly = false;
    state.cmpgSort = "impact";
    state.cmpgSearch = "";
    $("cmpg-hom-only").checked = false;
    $("cmpg-body-only").checked = false;
    $("cmpg-sort-select").value = "impact";
    $("cmpg-search-input").value = "";
    document.querySelectorAll("#cmpg-impact-group .filter-pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.cmpgImpact === "ALL");
    });

    state.cmpvImpact = "ALL";
    state.cmpvChrom = "ALL";
    state.cmpvDiffType = "ALL";
    state.cmpvVarType = "ALL";
    state.cmpvGene = "";
    state.cmpvSearch = "";
    $("cmpv-difftype-select").value = "ALL";
    $("cmpv-vartype-select").value = "ALL";
    $("cmpv-search-input").value = "";
    $("cmpv-gene-chip").classList.add("hidden");
    document.querySelectorAll("#cmpv-impact-group .filter-pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.cmpvImpact === "ALL");
    });

    renderCompareOverviewCharts(cmp);
    renderCompareEditingPanel(cmp);
    state.cmpvLoadedJobId = null;
    const cmpgTb = $("cmpg-table")?.querySelector("tbody");
    if (cmpgTb) cmpgTb.innerHTML = `<tr><td colspan="7" class="muted" style="padding:18px;text-align:center;">${escapeHtml(t("正在加载突变基因列表…", "Loading mutated genes…"))}</td></tr>`;
    if ($("cmpg-count-bar")) $("cmpg-count-bar").textContent = "—";
    const cmpvTb = $("cmpv-table")?.querySelector("tbody");
    if (cmpvTb) cmpvTb.innerHTML = "";
    fetchCompareGenes(1);
  }

  function renderCompareOverviewCharts(cmp) {
    const kpi = cmp.kpi || {};
    const tiStr = kpi.ti_tv != null ? String(kpi.ti_tv) : "N/A";
    $("cmp-titv-badge").textContent = `Ti/Tv = ${tiStr} · EMS (G>A/C>T) ${kpi.ems_pct ?? 0}%`;

    // 1. 碱基替换谱横向条
    const spec = cmp.spectrum || {};
    const specEntries = Object.entries(spec);
    const maxSpec = Math.max(1, ...specEntries.map(([, v]) => v));
    const totalSnp = Math.max(1, kpi.n_snps || 0);
    $("cmp-spectrum-bars").innerHTML = specEntries.length
      ? specEntries
          .map(([k, cnt]) => {
            const pct = ((cnt / totalSnp) * 100).toFixed(1);
            const w = Math.max(1, (cnt / maxSpec) * 100);
            const cls = k.startsWith("C>T") ? "kept" : k.startsWith("T>C") ? "total" : "discard";
            const extra = k.startsWith("C>T") ? " (EMS 主峰)" : "";
            return `
              <div class="funnel-row">
                <div class="funnel-label"><strong>${escapeHtml(k)}</strong>${extra}</div>
                <div class="funnel-bar-bg"><div class="funnel-bar-fill ${cls}" style="width:${w.toFixed(1)}%"></div></div>
                <div class="funnel-num">${cnt.toLocaleString()} (${pct}%)</div>
              </div>`;
          })
          .join("")
      : `<div class="muted">暂无 SNP 替换数据</div>`;

    // 2. 变异效应 Top 分布
    const effs = (cmp.effect_counts || []).slice(0, 8);
    const maxEff = Math.max(1, ...effs.map((e) => e.count));
    const totalVar = Math.max(1, kpi.n_variants || 0);
    $("cmp-effect-bars").innerHTML = effs.length
      ? effs
          .map((e) => {
            const pct = ((e.count / totalVar) * 100).toFixed(1);
            const w = Math.max(1, (e.count / maxEff) * 100);
            const cls =
              e.effect.includes("stop") || e.effect.includes("frameshift") || e.effect.includes("splice_donor") || e.effect.includes("splice_acceptor") || e.effect.includes("start_lost")
                ? "kept"
                : e.effect.includes("missense") || e.effect.includes("inframe")
                  ? "total"
                  : "discard";
            return `
              <div class="funnel-row">
                <div class="funnel-label" title="${escapeHtml(e.effect)}">${escapeHtml(e.effect_zh || e.effect)}</div>
                <div class="funnel-bar-bg"><div class="funnel-bar-fill ${cls}" style="width:${w.toFixed(1)}%"></div></div>
                <div class="funnel-num">${e.count.toLocaleString()} (${pct}%)</div>
              </div>`;
          })
          .join("")
      : `<div class="muted">暂无效应分布数据</div>`;

    // 3. 分染色体统计表
    const tbody = $("cmp-chrom-table").querySelector("tbody");
    const rows = cmp.chroms || [];
    const totalRow = cmp.chrom_total;
    const renderRow = (r, isTot = false) => `
      <tr class="${isTot ? "cs-total-row" : ""}" ${isTot ? "" : `data-cmp-chr="${escapeHtml(r.chrom)}"`}>
        <td><strong>${escapeHtml(r.chrom)}</strong></td>
        <td class="tabular"><strong>${(r.n_total ?? 0).toLocaleString()}</strong></td>
        <td class="tabular">${(r.n_snp ?? 0).toLocaleString()}</td>
        <td class="tabular">${(r.n_indel ?? 0).toLocaleString()}</td>
        <td class="tabular">${(r.n_hom ?? 0).toLocaleString()}</td>
        <td class="tabular">${(r.n_het ?? 0).toLocaleString()}</td>
        <td class="tabular">${r.n_high > 0 ? `<span class="badge high">${r.n_high}</span>` : "0"}</td>
        <td class="tabular">${r.n_moderate > 0 ? `<span class="badge moderate">${r.n_moderate}</span>` : "0"}</td>
        <td class="tabular">${(r.n_low ?? 0).toLocaleString()}</td>
        <td class="tabular">${(r.n_modifier ?? 0).toLocaleString()}</td>
        <td class="tabular"><strong>${(r.n_mutated_genes ?? 0).toLocaleString()}</strong></td>
        <td class="tabular">${r.n_coding_genes > 0 ? `<span class="badge teal">${r.n_coding_genes}</span>` : "0"}</td>
      </tr>`;

    tbody.innerHTML = rows.map((r) => renderRow(r, false)).join("") + (totalRow ? renderRow(totalRow, true) : "");
    tbody.querySelectorAll("tr[data-cmp-chr]").forEach((tr) => {
      tr.addEventListener("click", () => {
        const c = tr.dataset.cmpChr;
        state.cmpgChrom = c;
        $("cmpg-chrom-select").value = c;
        switchSubtab("cmpgenes");
        fetchCompareGenes(1);
        toast(`已筛选染色体 ${c} 上存在突变的基因`, "ok");
      });
    });
  }

  async function fetchCompareGenes(page = 1) {
    const jobId = state.activeJobResults?.job?.id;
    if (!jobId) return;
    state.cmpgPage = page;
    const qs = new URLSearchParams({
      impact: state.cmpgImpact,
      chrom: state.cmpgChrom,
      hom_only: String(state.cmpgHomOnly),
      gene_body_only: String(state.cmpgBodyOnly),
      search: state.cmpgSearch,
      sort_by: state.cmpgSort,
      page: String(page),
      page_size: "50",
    });

    const ticket = state.pageRequests.genes = {job:state.activeJobId};
    const cmpgTbody = $("cmpg-table")?.querySelector("tbody");
    if (cmpgTbody) {
      cmpgTbody.innerHTML = `<tr><td colspan="7" class="muted" style="padding:16px;text-align:center;">${escapeHtml(t("⏳ 正在加载突变基因表…", "⏳ Loading mutated genes…"))}</td></tr>`;
    }
    try {
      const data = await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/compare/genes?${qs.toString()}`);
      if (ticket !== state.pageRequests.genes || ticket.job !== state.activeJobId) return;
      state.cmpgTotalPages = data.total_pages || 1;
      $("cmpg-page-info").textContent = t(`第 ${data.page} / ${data.total_pages} 页（匹配 ${data.total.toLocaleString()} 个基因）`, `Page ${data.page}/${data.total_pages} (${data.total.toLocaleString()} matching genes)`);
      $("btn-cmpg-prev").disabled = data.page <= 1;
      $("btn-cmpg-next").disabled = data.page >= data.total_pages;
      $("cmpg-count-bar").textContent = t(`当前筛选命中 ${data.total.toLocaleString()} / 全部 ${(data.total_all ?? data.total).toLocaleString()} 个受累突变基因`, `${data.total.toLocaleString()} matches / ${(data.total_all ?? data.total).toLocaleString()} total genes with variants`);

      const tbody = $("cmpg-table").querySelector("tbody");
      const items = data.items || [];
      if (!items.length) {
        tbody.innerHTML = `<tr><td colspan="7" class="muted" style="padding:18px;text-align:center;">${escapeHtml(t("当前筛选条件下未找到存在突变的基因（若未配置 GFF3 注释，请先在分析配置页挂载作物参考库）。", "No matching genes. Check whether GFF3 annotation was provided."))}</td></tr>`;
        return;
      }

      tbody.innerHTML = items
        .map((g, idx) => {
          const impLow = String(g.max_impact || "modifier").toLowerCase();
          const phHit = g.pheno_hit || null;
          const phSym = String(phHit?.symbol || "").trim();
          const baseName = String(g.gene_name || g.gene_id || "");
          const showPhSym = phSym && !baseName.toLowerCase().includes(phSym.toLowerCase());
          const phTier = String(phHit?.best_tier || phHit?.correlation_tier || "").trim();
          const phCat = phHit ? trLabel(phHit.primary_category_id || phHit.primary_category, phHit.primary_category_zh) : "";
          const phSummary = String(phHit?.phenotype_summary || "").trim();
          const statBadges = [
            `<span class="mini-tag">总 ${g.n_total}</span>`,
            g.n_high > 0 ? `<span class="mini-tag high">HIGH ${g.n_high}</span>` : "",
            g.n_moderate > 0 ? `<span class="mini-tag" style="background:var(--amber-bg);color:var(--amber);">MOD ${g.n_moderate}</span>` : "",
            g.n_hom > 0 ? `<span class="mini-tag" style="background:#ecfdf5;color:#065f46;">纯合 ${g.n_hom}</span>` : "",
          ].filter(Boolean).join(" ");
          const phMiniHtml = phHit
            ? `<div style="margin-top:3px;display:flex;gap:4px;flex-wrap:wrap;align-items:center;">${phTier ? `<span class="tier-badge tier-${escapeHtml(phTier.toLowerCase())}" style="padding:0 6px;font-size:10px;">${escapeHtml(t(`${phTier} 级`, `Tier ${phTier}`))}</span>` : ""}${phCat ? `<span class="mini-tag crop-tag">${escapeHtml(phCat)}</span>` : ""}</div>`
            : "";
          const descText = String(g.description || "").trim();
          const descHtml = descText && phSummary && !descText.includes(phSummary.slice(0, 12))
            ? `<div>${escapeHtml(descText)}</div><div class="muted" style="font-size:11.5px;margin-top:2px;">${escapeHtml(phSummary)}</div>`
            : escapeHtml(descText || phSummary || "—");

          return `
            <tr>
              <td>
                <div class="cmp-gene-cell">
                  <strong>${escapeHtml(baseName)}${showPhSym ? ` <span class="mini-tag crop-tag">${escapeHtml(phSym)}</span>` : ""}</strong> ${copyValueButton(g.gene_id || g.gene_name)}
                  ${g.gene_name && g.gene_name !== g.gene_id ? `<span>${escapeHtml(g.gene_id)}</span>` : ""}
                  ${phMiniHtml}
                </div>
              </td>
              <td class="tabular" style="white-space:nowrap;">${escapeHtml(g.chrom)}:${Number(g.gene_start || 0).toLocaleString()}–${Number(g.gene_end || 0).toLocaleString()} (${escapeHtml(g.strand || ".")})</td>
              <td><span class="badge ${escapeHtml(impLow)}">${escapeHtml(g.max_impact || "MODIFIER")}</span></td>
              <td><div style="display:flex;gap:4px;flex-wrap:wrap;">${statBadges}</div></td>
              <td><div class="cmp-mut-summary">${escapeHtml(g.top_mutations || g.effects_summary || "—")}</div></td>
              <td><div class="cmp-desc-cell">${descHtml}</div></td>
              <td>
                <div style="display:flex;gap:5px;align-items:center;">
                  <button type="button" class="btn-table-action cmpg-view-vars-btn" data-gid="${escapeHtml(g.gene_id)}" data-gname="${escapeHtml(g.gene_name || g.gene_id)}">查看位点</button>
                  <button type="button" class="btn-table-action cmpg-primer-btn" data-gidx="${idx}">设计引物 →</button>
                </div>
              </td>
            </tr>`;
        })
        .join("");

      tbody.querySelectorAll(".cmpg-view-vars-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.cmpvGene = btn.dataset.gid;
          $("cmpv-gene-chip-text").textContent = `已锁定基因：${btn.dataset.gname}`;
          $("cmpv-gene-chip").classList.remove("hidden");
          switchSubtab("cmpvariants");
          fetchCompareVariants(1);
        });
      });
      tbody.querySelectorAll(".cmpg-primer-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          const g = items[parseInt(btn.dataset.gidx, 10)];
          if (!g) return;
          openPrimerDesignerForVariant({
            CHROM: g.chrom,
            POSI: g.top_pos,
            REF: g.top_ref,
            ALT: g.top_alt,
            GENE: g.gene_name || g.gene_id,
            EFFECT: g.top_effect,
          });
        });
      });
    } catch (err) {
      if (ticket !== state.pageRequests.genes || ticket.job !== state.activeJobId) return;
      if (cmpgTbody) {
        cmpgTbody.innerHTML = `<tr><td colspan="7" class="muted" style="padding:18px;text-align:center;">⚠️ ${escapeHtml(
          t(`加载突变基因表失败：${err.message}`, `Failed to load mutated genes: ${err.message}`)
        )} <button type="button" class="btn btn-secondary btn-xs" id="btn-cmpg-retry-inline" style="margin-left:8px;">${escapeHtml(t("重试", "Retry"))}</button></td></tr>`;
        $("btn-cmpg-retry-inline")?.addEventListener("click", () => fetchCompareGenes(page));
      }
      toast(t(`加载突变基因表失败：${err.message}`, `Failed to load mutated genes: ${err.message}`), "error");
    }
  }

  async function fetchCompareVariants(page = 1) {
    const jobId = state.activeJobResults?.job?.id;
    if (!jobId) return;
    state.cmpvPage = page;
    const qs = new URLSearchParams({
      chrom: state.cmpvChrom,
      impact: state.cmpvImpact,
      diff_type: state.cmpvDiffType,
      var_type: state.cmpvVarType,
      gene: state.cmpvGene,
      search: state.cmpvSearch,
      page: String(page),
      page_size: "80",
    });

    const ticket = state.pageRequests.cmpvar = {job:state.activeJobId};
    const cmpvTbody = $("cmpv-table")?.querySelector("tbody");
    if (cmpvTbody) {
      cmpvTbody.innerHTML = `<tr><td colspan="12" class="muted" style="padding:16px;text-align:center;">${escapeHtml(t("⏳ 正在加载差异位点表…", "⏳ Loading differential variants…"))}</td></tr>`;
    }
    try {
      const data = await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/compare/variants?${qs.toString()}`);
      if (ticket !== state.pageRequests.cmpvar || ticket.job !== state.activeJobId) return;
      state.cmpvTotalPages = data.total_pages || 1;
      $("cmpv-page-info").textContent = t(`第 ${data.page} / ${data.total_pages} 页（匹配 ${data.total.toLocaleString()} 个位点）`, `Page ${data.page}/${data.total_pages} (${data.total.toLocaleString()} matching sites)`);
      $("btn-cmpv-prev").disabled = data.page <= 1;
      $("btn-cmpv-next").disabled = data.page >= data.total_pages;
      $("cmpv-count-bar").textContent = t(`当前筛选命中 ${data.total.toLocaleString()} / 全部 ${(data.total_all ?? data.total).toLocaleString()} 个差异突变位点`, `${data.total.toLocaleString()} matches / ${(data.total_all ?? data.total).toLocaleString()} total differential variants`);

      const tbody = $("cmpv-table").querySelector("tbody");
      const items = data.items || [];
      if (!items.length) {
        tbody.innerHTML = `<tr><td colspan="12" class="muted" style="padding:18px;text-align:center;">${escapeHtml(t("当前筛选条件下无匹配差异突变位点。", "No matching differential variants."))}</td></tr>`;
        return;
      }

      tbody.innerHTML = items
        .map((v, idx) => {
          const impLow = String(v.impact || "modifier").toLowerCase();
          const wtInfo = v.wt_dp !== "" && v.wt_dp != null ? `${v.wt_gt} (${v.wt_dp}×)` : v.wt_gt;
          const afPart = v.mat_af !== "" && v.mat_af != null ? ` · AF ${(Number(v.mat_af) * 100).toFixed(0)}%` : "";
          const matInfo = v.mat_dp !== "" && v.mat_dp != null ? `${v.mat_gt} (${v.mat_dp}×${afPart})` : `${v.mat_gt}${afPart}`;
          const hgvs = v.hgvs_p || v.hgvs_c || "—";
          const _fmtAllele = (seq) => {
            const s = String(seq || "");
            if (s.length <= 16) return renderColoredBases(s);
            return `${renderColoredBases(s.slice(0, 12))}<span class="muted" style="font-size:10.5px;">…(${s.length}bp)</span>`;
          };
          const vGeneDisp = String(v.gene_name || v.gene_id || "—");
          const vPhSym = String(v.pheno_symbol || "").trim();
          const vPhSymTag = vPhSym && !vGeneDisp.toLowerCase().includes(vPhSym.toLowerCase())
            ? ` <span class="mini-tag crop-tag">${escapeHtml(vPhSym)}</span>`
            : "";
          return `
            <tr>
              <td><strong>${escapeHtml(v.chrom)}</strong></td>
              <td class="tabular">${Number(v.pos).toLocaleString()} ${copyValueButton(`${v.chrom}:${v.pos}`)}</td>
              <td style="white-space:nowrap;" title="${escapeHtml(`${v.ref} → ${v.alt}`)}">${_fmtAllele(v.ref)} → ${_fmtAllele(v.alt)}</td>
              <td><span class="mini-tag">${escapeHtml(v.var_type)}</span></td>
              <td class="tabular" style="font-family:var(--mono);font-size:11.5px;">${escapeHtml(wtInfo)}</td>
              <td class="tabular" style="font-family:var(--mono);font-size:11.5px;"><strong>${escapeHtml(matInfo)}</strong></td>
              <td><span class="mini-tag">${escapeHtml(v.diff_label || v.diff_type)}</span></td>
              <td><span class="badge ${escapeHtml(impLow)}">${escapeHtml(v.impact || "MODIFIER")}</span></td>
              <td title="${escapeHtml(v.effect)}">${escapeHtml(v.effect_zh || v.effect)}</td>
              <td><strong>${escapeHtml(vGeneDisp)}</strong>${vPhSymTag}</td>
              <td style="font-family:var(--mono);font-size:11.5px;">${escapeHtml(hgvs)}</td>
              <td><button type="button" class="btn-table-action cmpv-primer-btn" data-vidx="${idx}">设计引物 →</button></td>
            </tr>`;
        })
        .join("");

      tbody.querySelectorAll(".cmpv-primer-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          const v = items[parseInt(btn.dataset.vidx, 10)];
          if (!v) return;
          openPrimerDesignerForVariant({
            CHROM: v.chrom,
            POSI: v.pos,
            REF: v.ref,
            ALT: v.alt,
            GENE: v.gene_name || v.gene_id,
            EFFECT: v.effect,
          });
        });
      });
    } catch (err) {
      if (ticket !== state.pageRequests.cmpvar || ticket.job !== state.activeJobId) return;
      if (cmpvTbody) {
        cmpvTbody.innerHTML = `<tr><td colspan="12" class="muted" style="padding:18px;text-align:center;">⚠️ ${escapeHtml(
          t(`加载差异位点表失败：${err.message}`, `Failed to load differential variants: ${err.message}`)
        )} <button type="button" class="btn btn-secondary btn-xs" id="btn-cmpv-retry-inline" style="margin-left:8px;">${escapeHtml(t("重试", "Retry"))}</button></td></tr>`;
        $("btn-cmpv-retry-inline")?.addEventListener("click", () => fetchCompareVariants(page));
      }
      toast(t(`加载差异位点表失败：${err.message}`, `Failed to load differential variants: ${err.message}`), "error");
    }
  }

  /* ==================== 基因型-表型关联总览与克隆基因知识库模块 ==================== */
  async function loadRicePhenoDemo(autoStart = false) {
    try {
      const data = await apiFetch("/api/demo");
      const demo = data.demos?.rice_cloned_pheno;
      if (!demo) throw new Error("未找到水稻克隆基因型-表型示范数据");
      switchView("setup");
      await fillCompareFormFromConfig({
        name: demo.name,
        mode: "compare",
        compare_input_mode: "joint_vcf",
        vcf_path: demo.vcf_path,
        ref_path: demo.ref_path || "",
        gff_path: demo.gff_path || "",
        sample1_index: demo.sample1_index ?? 0,
        sample2_index: demo.sample2_index ?? 1,
        compare_min_depth: 5,
        compare_min_qual: 20,
        compare_min_alt_af: 0.2,
        compare_zygosity: "all",
        compare_diff_scope: "target_mutations",
        include_indel: true,
        compare_ems_only: false,
        out_format: "png",
      });
      if (autoStart) {
        await startCompareJob();
      } else {
        toast("已载入水稻明星克隆基因示范（含 sd1 / GW2 / GS3 / Wx / DEP1 / NAL1 / Hd1 / Xa21），点击「开始材料对比分析」即可查看基因型-表型全貌！", "ok");
      }
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function bindPhenotypeEvents() {
    $("btn-pheno-refresh").addEventListener("click", async () => {
      const jobId = state.activeJobResults?.job?.id;
      if (!jobId) return;
      const btn = $("btn-pheno-refresh");
      btn.disabled = true;
      btn.textContent = "正在重新匹配…";
      try {
        const res = await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/phenotype/refresh`, { method: "POST" });
        state.activeJobResults.phenotype = res.phenotype;
        renderPhenotypeTab(state.activeJobResults);
        toast("已用最新克隆基因知识库重新完成基因型-表型关联！", "ok");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "↻ 重新匹配最新库";
      }
    });

    $("btn-pheno-open-kb").addEventListener("click", openPhenoKbModal);
    if ($("btn-ph-empty-open-kb")) $("btn-ph-empty-open-kb").addEventListener("click", openPhenoKbModal);
    if ($("btn-ph-empty-run-demo")) $("btn-ph-empty-run-demo").addEventListener("click", () => loadRicePhenoDemo(true));
    $("btn-close-pheno-kb").addEventListener("click", closePhenoKbModal);
    $("pheno-kb-backdrop").addEventListener("click", closePhenoKbModal);

    $("btn-kb-sync-online").addEventListener("click", async () => {
      try {
        const st = await apiFetch("/api/pheno-db/sync", { method: "POST" });
        $("kb-sync-msg").textContent = st.message || "正在后台同步官方最新克隆基因库…";
        $("kb-sync-msg").classList.remove("hidden");
        toast("已启动在线同步（水稻 / 拟南芥 / 玉米 / 番茄 / 大豆官方库）", "ok");
        pollPhenoDbSync();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("btn-kb-pick-csv").addEventListener("click", async () => {
      const p = await pickNativeFile("csv", $("kb-custom-file").value);
      if (p) $("kb-custom-file").value = p;
    });

    $("btn-kb-import-csv").addEventListener("click", async () => {
      const fp = $("kb-custom-file").value.trim();
      const dbName = $("kb-custom-dbname").value.trim() || "自定义克隆库";
      if (!fp) {
        toast("请先选择本地 CSV / TSV 自定义克隆基因表", "error");
        return;
      }
      const btn = $("btn-kb-import-csv");
      btn.disabled = true;
      try {
        const res = await apiFetch("/api/pheno-db/import", {
          method: "POST",
          body: JSON.stringify({ file_path: fp, db_name: dbName, replace: false }),
        });
        state.phenoDbStatus = res.status;
        renderPhenoKbModal();
        toast(`成功导入 ${res.imported_count} 条克隆基因记录（自定义库共 ${res.total_custom_count} 条）！`, "ok");
        if (state.activeJobResults?.job?.id) {
          const rf = await apiFetch(`/api/jobs/${encodeURIComponent(state.activeJobResults.job.id)}/phenotype/refresh`, { method: "POST" });
          state.activeJobResults.phenotype = rf.phenotype;
          renderPhenotypeTab(state.activeJobResults);
        }
      } catch (err) {
        toast(err.message, "error");
      } finally {
        btn.disabled = false;
      }
    });

    $("btn-kb-clear-custom").addEventListener("click", async () => {
      if (!localizedConfirm("确定清空所有已导入的自定义克隆基因条目吗？（内置五大物种官方克隆基因库不受影响）")) return;
      try {
        state.phenoDbStatus = await apiFetch("/api/pheno-db/custom", { method: "DELETE" });
        renderPhenoKbModal();
        toast("已清空自定义克隆基因条目", "ok");
      } catch (err) {
        toast(err.message, "error");
      }
    });

    // 表型基因关联 4 张总览统计卡联动筛选
    document.querySelectorAll("#subtab-phenotype [data-ph-kpi]").forEach((card) => {
      const trigger = () => {
        const ph = state.activeJobResults?.phenotype;
        if (!ph) return;
        const k = card.dataset.phKpi || "genes";
        document.querySelectorAll("#subtab-phenotype [data-ph-kpi]").forEach((c) => {
          c.classList.toggle("mini-active", c === card);
        });
        if (k === "traits") {
          scrollElementIntoView($("ph-trait-grid") || $("ph-overview-section"));
          return;
        }
        clearTimeout(state.phSearchTimer);
        if (k === "top") {
          const topSym = ph.top_candidate?.symbol || "";
          if (!topSym) {
            toast(t("当前任务暂无匹配的克隆基因靶点", "No matched cloned-gene candidate for this job"), "info");
            return;
          }
          state.phTier = "ALL";
          state.phTraitCat = "ALL";
          state.phSearch = topSym;
          if ($("ph-search-input")) $("ph-search-input").value = topSym;
          if ($("ph-trait-select")) $("ph-trait-select").value = "ALL";
          if ($("ph-active-trait-chip")) $("ph-active-trait-chip").classList.add("hidden");
          document.querySelectorAll("#ph-trait-grid .ph-trait-card").forEach((c) => c.classList.remove("active"));
          document.querySelectorAll("#ph-tier-group .filter-pill").forEach((b) => {
            b.classList.toggle("active", b.dataset.phTier === "ALL");
          });
          fetchPhenotypeCorrelations(1);
          scrollElementIntoView($("ph-tier-group"));
          return;
        }
        const saCnt = Number(ph.kpi?.n_sa_genes || 0);
        const targetTier = k === "vars" && saCnt > 0 ? "SA" : "ALL";
        state.phTier = targetTier;
        state.phTraitCat = "ALL";
        state.phSearch = "";
        if ($("ph-search-input")) $("ph-search-input").value = "";
        if ($("ph-trait-select")) $("ph-trait-select").value = "ALL";
        if ($("ph-active-trait-chip")) $("ph-active-trait-chip").classList.add("hidden");
        document.querySelectorAll("#ph-trait-grid .ph-trait-card").forEach((c) => c.classList.remove("active"));
        document.querySelectorAll("#ph-tier-group .filter-pill").forEach((b) => {
          b.classList.toggle("active", b.dataset.phTier === targetTier);
        });
        fetchPhenotypeCorrelations(1);
        scrollElementIntoView($("ph-tier-group"));
      };
      card.addEventListener("click", trigger);
      card.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          trigger();
        }
      });
    });

    // 相关性明细表多维筛选交互
    $("ph-tier-group").addEventListener("click", (e) => {
      const btn = e.target.closest(".filter-pill");
      if (!btn) return;
      state.phTier = btn.dataset.phTier || "ALL";
      document.querySelectorAll("#ph-tier-group .filter-pill").forEach((b) => {
        b.classList.toggle("active", b === btn);
      });
      fetchPhenotypeCorrelations(1);
    });
    $("ph-trait-select").addEventListener("change", (e) => {
      setActivePhenoTraitFilter(e.target.value || "ALL");
    });
    $("btn-ph-clear-trait").addEventListener("click", () => {
      setActivePhenoTraitFilter("ALL");
    });
    $("ph-source-select").addEventListener("change", (e) => {
      state.phSource = e.target.value || "ALL";
      fetchPhenotypeCorrelations(1);
    });
    $("ph-impact-select").addEventListener("change", (e) => {
      state.phImpact = e.target.value || "ALL";
      fetchPhenotypeCorrelations(1);
    });
    $("ph-chrom-select").addEventListener("change", (e) => {
      state.phChrom = e.target.value || "ALL";
      fetchPhenotypeCorrelations(1);
    });
    $("ph-search-input").addEventListener("input", (e) => {
      clearTimeout(state.phSearchTimer);
      state.phSearch = (e.target.value || "").trim();
      state.phSearchTimer = setTimeout(() => fetchPhenotypeCorrelations(1), 220);
    });
    $("btn-ph-prev").addEventListener("click", () => {
      if (state.phPage > 1) fetchPhenotypeCorrelations(state.phPage - 1);
    });
    $("btn-ph-next").addEventListener("click", () => {
      if (state.phPage < state.phTotalPages) fetchPhenotypeCorrelations(state.phPage + 1);
    });
    $("btn-ph-export-filtered").addEventListener("click", () => {
      const jobId = state.activeJobResults?.job?.id;
      if (!jobId) return;
      const qs = new URLSearchParams({
        tier: state.phTier,
        trait_cat: state.phTraitCat,
        source_scope: state.phSource,
        impact: state.phImpact,
        chrom: state.phChrom,
        search: state.phSearch,
      });
      window.location.href = `/api/jobs/${encodeURIComponent(jobId)}/phenotype/correlations/export?${qs.toString()}`;
    });
  }

  function renderPhenoKbError(errMsg) {
    const metaEl = $("kb-modal-meta");
    if (!metaEl) return;
    metaEl.innerHTML = `<span style="color:var(--danger,#c0392b);">⚠️ ${escapeHtml(
      t(`加载克隆基因知识库状态失败：${errMsg || "服务暂未响应"}`, `Failed to load Cloned-Gene KB status: ${errMsg || "server unavailable"}`)
    )}</span> <button type="button" id="btn-kb-retry-inline" class="btn btn-secondary btn-xs" style="margin-left:6px;">${escapeHtml(t("🔄 重新加载", "🔄 Retry"))}</button>`;
    $("btn-kb-retry-inline")?.addEventListener("click", () => {
      void refreshPhenoDbStatus(true);
    });
  }

  async function refreshPhenoDbStatus(showToast = false) {
    if (state._phenoDbPromise && !showToast) {
      return state._phenoDbPromise;
    }
    const task = (async () => {
      try {
        state.phenoDbStatus = await apiFetch("/api/pheno-db/status", { timeoutMs: 25000 });
        renderPhenoKbModal();
        if (showToast) toast(t("已刷新克隆基因知识库状态", "Cloned-gene KB status refreshed"), "ok");
      } catch (err) {
        const msg = err?.message || String(err || "unknown error");
        if (!state.phenoDbStatus) {
          renderPhenoKbError(msg);
        }
        if (showToast) toast(msg, "error");
      } finally {
        if (state._phenoDbPromise === task) state._phenoDbPromise = null;
      }
    })();
    state._phenoDbPromise = task;
    return task;
  }

  function pollPhenoDbSync() {
    clearTimeout(state.phenoSyncTimer);
    state.phenoSyncTimer = setTimeout(async () => {
      try {
        const st = await apiFetch("/api/pheno-db/status", { timeoutMs: 25000 });
        state._phenoSyncPollErrors = 0;
        state.phenoDbStatus = st;
        renderPhenoKbModal();
        const ss = st.sync_status || {};
        if (ss.state === "running") {
          pollPhenoDbSync();
        } else if (ss.state === "done") {
          toast(ss.message || t("官方克隆基因库在线同步完成！", "Official cloned-gene KB sync completed!"), "ok");
        } else if (ss.state === "error") {
          toast(ss.message || t("在线同步失败", "Online sync failed"), "error");
        }
      } catch (err) {
        console.error(err);
        state._phenoSyncPollErrors = (state._phenoSyncPollErrors || 0) + 1;
        if (state._phenoSyncPollErrors <= 5) {
          pollPhenoDbSync();
        } else {
          if ($("btn-kb-sync-online")) {
            $("btn-kb-sync-online").disabled = false;
            $("btn-kb-sync-online").textContent = t("↻ 在线同步最新官方库", "↻ Sync Official KB Online");
          }
          if ($("kb-sync-msg")) {
            $("kb-sync-msg").textContent = t("同步状态查询连续失败，请稍后重试或刷新页面查看。", "Repeated sync status errors; please retry shortly.");
            $("kb-sync-msg").classList.remove("hidden");
          }
        }
      }
    }, 1500);
  }

  function openPhenoKbModal() {
    $("pheno-kb-backdrop").classList.remove("hidden");
    $("pheno-kb-modal").classList.remove("hidden");
    if (!state.phenoDbStatus && $("kb-modal-meta")) {
      $("kb-modal-meta").textContent = t("⏳ 正在读取克隆基因知识库状态…", "⏳ Loading cloned-gene KB status…");
    }
    void refreshPhenoDbStatus(false);
  }

  function closePhenoKbModal() {
    $("pheno-kb-backdrop").classList.add("hidden");
    $("pheno-kb-modal").classList.add("hidden");
  }

  function renderPhenoKbModal() {
    const st = state.phenoDbStatus;
    if (!st) return;
    if ($("kb-modal-meta")) {
      const originLbl = st.origin === "online_synced" ? "在线同步最新版" : "5 物种克隆表型 + 16 作物离线注释库";
      const spTxt = (st.species_breakdown || [])
        .map((s) => `${s.label_zh} ${Number(s.count || 0).toLocaleString()}`)
        .join(" · ");
      $("kb-modal-meta").textContent = `版本：${st.version} (${originLbl}) · 共索引 ${Number(st.total_indexed_genes || 0).toLocaleString()} 个基因${spTxt ? `（${spTxt}）` : ""}`;
    }
    if ($("kb-modal-sources")) {
      $("kb-modal-sources").innerHTML = (st.sources || [])
        .map((s) => `<span class="mini-tag crop-tag">${escapeHtml(s.name)}: ${Number(s.count || 0).toLocaleString()}</span>`)
        .join("");
    }
    if ($("kb-custom-count-info")) {
      $("kb-custom-count-info").textContent = `当前已导入自定义条目：${Number(st.custom_genes_count || 0).toLocaleString()} 条`;
    }
    const ss = st.sync_status || {};
    if ($("kb-sync-msg")) {
      if (ss.message && ss.state !== "idle") {
        $("kb-sync-msg").textContent = ss.message;
        $("kb-sync-msg").classList.remove("hidden");
      } else {
        $("kb-sync-msg").classList.add("hidden");
      }
    }
    if ($("btn-kb-sync-online")) {
      $("btn-kb-sync-online").disabled = ss.state === "running";
      $("btn-kb-sync-online").textContent = ss.state === "running" ? "正在同步中…" : "↻ 在线同步最新官方库";
    }
  }

  function setActivePhenoTraitFilter(catId) {
    state.phTraitCat = catId || "ALL";
    if ($("ph-trait-select")) $("ph-trait-select").value = state.phTraitCat;
    document.querySelectorAll("#ph-trait-grid .ph-trait-card").forEach((card) => {
      card.classList.toggle("active", card.dataset.traitCat === state.phTraitCat);
    });
    const chip = $("ph-active-trait-chip");
    if (state.phTraitCat !== "ALL") {
      const ph = state.activeJobResults?.phenotype;
      const found = (ph?.trait_overview || []).find((t) => t.cat_id === state.phTraitCat);
      $("ph-active-trait-text").textContent = `已锁定农艺表型：${found ? found.label_zh : state.phTraitCat}`;
      chip.classList.remove("hidden");
    } else {
      chip.classList.add("hidden");
    }
    fetchPhenotypeCorrelations(1);
  }

  function renderPhenotypeTab(res) {
    const ph = res.phenotype;
    if (!ph) {
      bindDownloadAnchor("btn-ph-export-genes", "");
      bindDownloadAnchor("btn-ph-export-all", "");
      $("ph-empty-guide").classList.remove("hidden");
      $("ph-overview-section").classList.add("hidden");
      return;
    }
    const kpi = ph.kpi || {};
    const customNote = ph.kb_custom_count > 0 ? ` + 自定义库 ${ph.kb_custom_count} 条` : "";
    const spList = (ph.kb_species_breakdown || []).map((s) => s.label_zh).join("/");
    const spHead = spList ? `${spList}克隆表型库 (+16 作物离线蛋白同源)` : "多作物克隆表型与离线蛋白同源库";
    $("ph-kb-summary").textContent = `${spHead} (${ph.kb_version || ""}) · 共索引 ${Number(ph.kb_total_genes || 0).toLocaleString()} 个克隆/经典基因${customNote}`;

    bindDownloadAnchor("btn-ph-export-genes", ph.gene_csv_url);
    bindDownloadAnchor("btn-ph-export-all", ph.corr_csv_url);

    $("ph-kpi-genes").textContent = Number(kpi.n_linked_genes || 0).toLocaleString();
    $("ph-kpi-genes-sub").textContent = `实证克隆/性状库 ${kpi.n_cloned_genes || 0} 个 · S/A 级高关联 ${kpi.n_sa_genes || 0} 个`;

    $("ph-kpi-vars").textContent = Number(kpi.n_correlated_variants || 0).toLocaleString();
    $("ph-kpi-vars-sub").textContent = `S 级 ${kpi.n_s_tier || 0} · A 级 ${kpi.n_a_tier || 0} · B 级 ${kpi.n_b_tier || 0}`;

    $("ph-kpi-traits").textContent = `${kpi.n_trait_categories_hit || 0} / 9`;
    $("ph-kpi-traits-sub").textContent = `输入已检出变异 ${Number(kpi.n_input_variants || 0).toLocaleString()} 个`;

    const topC = ph.top_candidate;
    if (topC) {
      $("ph-kpi-top").textContent = `${topC.symbol} (${topC.best_tier} 级 ${topC.best_score} 分)`;
      $("ph-kpi-top-sub").textContent = `${topC.primary_category_zh} · ${topC.top_effect} (${topC.top_hgvs})`;
    } else {
      $("ph-kpi-top").textContent = "暂无匹配";
      $("ph-kpi-top-sub").textContent = "可导入自定义克隆库或试跑水稻示范";
    }

    const hasHits = (kpi.n_correlated_variants || 0) > 0;
    $("ph-empty-guide").classList.toggle("hidden", hasHits);
    $("ph-overview-section").classList.toggle("hidden", !hasHits);

    // 1. 农艺表型大类富集卡片网格
    const traits = ph.trait_overview || [];
    $("ph-trait-grid").innerHTML = traits
      .map((t) => {
        const isEmpty = t.n_genes === 0;
        const saPill = t.n_sa_genes > 0 ? `<span class="badge high">S/A 级 ${t.n_sa_genes}</span>` : `<span class="badge modifier">${t.n_genes} 基因</span>`;
        const syms = (t.top_symbols || []).length ? `<div class="ph-trait-syms" title="${escapeHtml(t.top_symbols.join(', '))}">${escapeHtml(t.top_symbols.join(" · "))}</div>` : "";
        return `
          <button type="button" class="ph-trait-card${isEmpty ? " empty-cat" : ""}" data-trait-cat="${escapeHtml(t.cat_id)}" ${isEmpty ? "disabled" : ""}>
            <div class="ph-trait-top">
              <span class="ph-trait-name">${escapeHtml(t.label_zh)}</span>
              ${saPill}
            </div>
            <div class="ph-trait-en">${escapeHtml(t.label_en)}</div>
            <div class="ph-trait-stats">
              <span>命中基因 <strong>${t.n_genes}</strong></span>
              <span>·</span>
              <span>关联位点 <strong>${t.n_variants}</strong></span>
              ${t.n_high_mod > 0 ? `<span>·</span><span>编码区 <strong>${t.n_high_mod}</strong></span>` : ""}
            </div>
            ${syms}
          </button>`;
      })
      .join("");

    $("ph-trait-grid").querySelectorAll(".ph-trait-card:not([disabled])").forEach((card) => {
      card.addEventListener("click", () => {
        const cid = card.dataset.traitCat;
        setActivePhenoTraitFilter(state.phTraitCat === cid ? "ALL" : cid);
      });
    });

    // 2. Top S/A 重点克隆基因亮点卡
    const hls = ph.top_highlights || [];
    $("ph-highlights-grid").innerHTML = hls.length
      ? hls
          .map((g, idx) => {
            const tLow = String(g.best_tier || "c").toLowerCase();
            const idParts = [g.msu_id, g.rap_id].filter(Boolean);
            if (!idParts.length && g.locus_id) idParts.push(g.locus_id);
            else if (!idParts.length && g.gene_id) idParts.push(g.gene_id);
            const spKey = String(g.species || "rice").toLowerCase();
            const spZh = g.species_zh || "水稻";
            const linksHtml = (g.external_links || [])
              .slice(0, 5)
              .map((lk) => `<a class="ph-ext-link" href="${escapeHtml(lk.url)}" target="_blank" rel="noopener">${escapeHtml(lk.name)} ↗</a>`)
              .join("");
            const paperHtml = g.paper_title ? `<div class="ph-hl-paper" title="${escapeHtml(g.paper_title)}">文献：${escapeHtml(g.paper_title)}</div>` : "";
            return `
              <div class="ph-hl-card tier-${escapeHtml(tLow)}">
                <div class="ph-hl-top">
                  <div>
                    <div class="ph-hl-title">${escapeHtml(g.symbol)} <span class="ph-sp-badge sp-${escapeHtml(spKey)}">${escapeHtml(spZh)}</span> <span class="mini-tag crop-tag" style="margin-left:3px;">${escapeHtml(g.primary_category_zh)}</span></div>
                    <div class="ph-hl-ids">${escapeHtml(idParts.join(" / "))}${g.aliases ? ` · 别名: ${escapeHtml(g.aliases)}` : ""}</div>
                  </div>
                  <span class="tier-badge tier-${escapeHtml(tLow)}" title="${escapeHtml(g.evidence_note)}">${escapeHtml(g.best_tier)} 级 · ${g.best_score} 分</span>
                </div>
                <div class="ph-hl-geno">${escapeHtml(g.chrom)}:${Number(g.top_pos).toLocaleString()} ${escapeHtml(g.top_ref)}→${escapeHtml(g.top_alt)} · ${escapeHtml(g.max_impact)} ${escapeHtml(g.top_effect)} (${escapeHtml(g.top_hgvs)}) · ${escapeHtml(g.top_genotype)}</div>
                <div class="ph-hl-pheno">${escapeHtml(g.phenotype_summary)}</div>
                ${paperHtml}
                <div class="ph-hl-foot">
                  <div class="ph-ext-links">${linksHtml}</div>
                  <button type="button" class="btn-table-action ph-hl-primer-btn" data-hl-idx="${idx}">设计引物 →</button>
                </div>
              </div>`;
          })
          .join("")
      : `<div class="muted" style="grid-column:1/-1;">暂无高优先级克隆基因靶点。</div>`;

    $("ph-highlights-grid").querySelectorAll(".ph-hl-primer-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const g = hls[parseInt(btn.dataset.hlIdx, 10)];
        if (!g) return;
        openPrimerDesignerForVariant({
          CHROM: g.chrom,
          POSI: g.top_pos,
          REF: g.top_ref,
          ALT: g.top_alt,
          GENE: g.symbol || g.gene_id,
          EFFECT: g.top_effect,
        });
      });
    });

    // 3. 填充下拉选项并重置筛选
    $("ph-trait-select").innerHTML = [
      `<option value="ALL">全部农艺表型大类</option>`,
      ...traits.filter((t) => t.n_genes > 0).map((t) => `<option value="${escapeHtml(t.cat_id)}">${escapeHtml(t.label_zh)} (${t.n_genes}基因)</option>`),
    ].join("");
    $("ph-chrom-select").innerHTML = [
      `<option value="ALL">全部染色体 (${(ph.chroms || []).length})</option>`,
      ...(ph.chroms || []).map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`),
    ].join("");

    state.phTier = "ALL";
    state.phTraitCat = "ALL";
    state.phSource = "ALL";
    state.phImpact = "ALL";
    state.phChrom = "ALL";
    state.phSearch = "";
    $("ph-trait-select").value = "ALL";
    $("ph-source-select").value = "ALL";
    $("ph-impact-select").value = "ALL";
    $("ph-chrom-select").value = "ALL";
    $("ph-search-input").value = "";
    $("ph-active-trait-chip").classList.add("hidden");
    document.querySelectorAll("#ph-tier-group .filter-pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.phTier === "ALL");
    });
    state.phLoadedJobId = null;
    const phTb = $("ph-corr-table")?.querySelector("tbody");
    const isPhActive = Boolean($("view-results")?.classList.contains("active") && $("subtab-phenotype")?.classList.contains("active"));
    if (phTb) {
      phTb.innerHTML = `<tr><td colspan="7" class="muted" style="padding:18px;text-align:center;">${escapeHtml(
        isPhActive
          ? t("正在加载变异-表型关联记录…", "Loading variant–phenotype associations…")
          : t("切换至「表型基因关联」标签时按需加载明细列表", "Table loads on demand when opening the Phenotype tab")
      )}</td></tr>`;
    }
    if ($("ph-count-bar")) $("ph-count-bar").textContent = "—";
    if ($("ph-page-info")) $("ph-page-info").textContent = "—";

    if (isPhActive) {
      state.phLoadedJobId = state.activeJobId;
      fetchPhenotypeCorrelations(1);
    }
  }

  async function fetchPhenotypeCorrelations(page = 1) {
    const jobId = state.activeJobResults?.job?.id;
    if (!jobId) return;
    state.phPage = page;
    const qs = new URLSearchParams({
      tier: state.phTier,
      trait_cat: state.phTraitCat,
      source_scope: state.phSource,
      impact: state.phImpact,
      chrom: state.phChrom,
      search: state.phSearch,
      page: String(page),
      page_size: "60",
    });

    const ticket = state.pageRequests.pheno = {job:state.activeJobId};
    try {
      const data = await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}/phenotype/correlations?${qs.toString()}`);
      if (ticket !== state.pageRequests.pheno || ticket.job !== state.activeJobId) return;
      state.phTotalPages = data.total_pages || 1;
      $("ph-page-info").textContent = t(`第 ${data.page} / ${data.total_pages} 页（匹配 ${data.total.toLocaleString()} 条关联）`, `Page ${data.page}/${data.total_pages} (${data.total.toLocaleString()} matching correlations)`);
      $("btn-ph-prev").disabled = data.page <= 1;
      $("btn-ph-next").disabled = data.page >= data.total_pages;
      $("ph-count-bar").textContent = t(`当前筛选命中 ${data.total.toLocaleString()} / 全部 ${(data.total_all ?? data.total).toLocaleString()} 条变异-表型-基因相关性记录`, `${data.total.toLocaleString()} matches / ${(data.total_all ?? data.total).toLocaleString()} total variant–phenotype–gene records`);

      const tbody = $("ph-corr-table").querySelector("tbody");
      const items = data.items || [];
      if (!items.length) {
        tbody.innerHTML = `<tr><td colspan="7" class="muted" style="padding:18px;text-align:center;">${escapeHtml(t("当前筛选条件下暂无匹配的变异-表型-基因关联记录。", "No matching variant–phenotype–gene associations."))}</td></tr>`;
        return;
      }

      tbody.innerHTML = items
        .map((r, idx) => {
          const tLow = String(r.correlation_tier || "c").toLowerCase();
          const impLow = String(r.impact || "modifier").toLowerCase();
          const ids = [r.msu_id, r.rap_id].filter(Boolean);
          if (!ids.length && r.locus_id) ids.push(r.locus_id);
          else if (!ids.length && r.gene_id) ids.push(r.gene_id);
          const spKey = String(r.species || "rice").toLowerCase();
          const spZh = r.species_zh || "水稻";
          const srcTags = (r.sources || []).map((s) => `<span class="mini-tag">${escapeHtml(s)}</span>`).join(" ");
          const linksHtml = (r.external_links || [])
            .slice(0, 4)
            .map((lk) => `<a class="ph-ext-link" href="${escapeHtml(lk.url)}" target="_blank" rel="noopener">${escapeHtml(lk.name)}↗</a>`)
            .join("");
          const paperMini = r.paper_title ? `<div class="ph-paper-mini">${escapeHtml(r.paper_title)}</div>` : "";
          const hgvs = r.hgvs_p || r.hgvs_c || "—";
          return `
            <tr>
              <td>
                <span class="tier-badge tier-${escapeHtml(tLow)}" title="${escapeHtml(r.evidence_note)}">${escapeHtml(r.correlation_tier)} 级 · ${r.correlation_score}分</span>
                <div class="muted" style="font-size:11px;margin-top:4px;max-width:165px;white-space:normal;">${escapeHtml(r.evidence_note)}</div>
              </td>
              <td>
                <div class="cmp-gene-cell">
                  <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;">
                    <strong>${escapeHtml(r.symbol)}</strong>
                    <span class="ph-sp-badge sp-${escapeHtml(spKey)}">${escapeHtml(spZh)}</span>
                  </div>
                  <span>${escapeHtml(ids.join(" / "))}</span>
                </div>
                <div style="margin-top:4px;display:flex;gap:4px;flex-wrap:wrap;">${srcTags}</div>
              </td>
              <td>
                <span class="mini-tag crop-tag">${escapeHtml(r.primary_category_zh)}</span>
              </td>
              <td>
                <div class="ph-pheno-cell">
                  ${escapeHtml(r.phenotype_summary)}
                  ${paperMini}
                </div>
              </td>
              <td style="white-space:nowrap;">
                <div><strong>${escapeHtml(r.chrom)}:${Number(r.pos).toLocaleString()}</strong> ${renderColoredBases(r.ref)}→${renderColoredBases(r.alt)}</div>
                <div class="muted" style="font-size:11px;font-family:var(--mono);margin-top:3px;">${escapeHtml(r.genotype_summary)}</div>
              </td>
              <td>
                <span class="badge ${escapeHtml(impLow)}">${escapeHtml(r.impact)}</span>
                <div style="font-size:11.5px;margin-top:3px;">${escapeHtml(r.effect_zh || r.effect)}</div>
                <div style="font-family:var(--mono);font-size:11px;color:var(--muted);">${escapeHtml(hgvs)}</div>
              </td>
              <td>
                <div class="ph-ext-links" style="margin-bottom:5px;max-width:210px;">${linksHtml}</div>
                <button type="button" class="btn-table-action ph-row-primer-btn" data-ph-idx="${idx}">设计引物 →</button>
              </td>
            </tr>`;
        })
        .join("");

      tbody.querySelectorAll(".ph-row-primer-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          const r = items[parseInt(btn.dataset.phIdx, 10)];
          if (!r) return;
          openPrimerDesignerForVariant({
            CHROM: r.chrom,
            POSI: r.pos,
            REF: r.ref,
            ALT: r.alt,
            GENE: r.symbol || r.gene_id,
            EFFECT: r.effect,
          });
        });
      });
    } catch (err) {
      if (ticket !== state.pageRequests.pheno || ticket.job !== state.activeJobId) return;
      state.phLoadedJobId = null;
      const isTimeout = /超时|timed out/i.test(String(err?.message || ""));
      const tbody = $("ph-corr-table")?.querySelector("tbody");
      if (tbody) {
        const msg = isTimeout
          ? t("超大表型索引首次构建耗时较长，后台完成后点击「重试」即可秒开。", "Large phenotype index is building in the background; click Retry shortly.")
          : t(`加载变异-表型相关性列表失败：${err.message}`, `Failed to load phenotype correlations: ${err.message}`);
        tbody.innerHTML = `<tr><td colspan="7" class="muted" style="padding:18px;text-align:center;">${escapeHtml(msg)} <button type="button" class="btn btn-secondary btn-xs" id="btn-ph-retry" style="margin-left:8px;">${escapeHtml(t("重试", "Retry"))}</button></td></tr>`;
        const retryBtn = $("btn-ph-retry");
        if (retryBtn) retryBtn.addEventListener("click", () => fetchPhenotypeCorrelations(page));
      }
      if ($("view-results")?.classList.contains("active") && $("subtab-phenotype")?.classList.contains("active")) {
        if (isTimeout) {
          toast(t("超大表型索引首次构建耗时较长，后台完成后点击表格内「重试」即可秒开。", "Large phenotype index is building in the background; click Retry in the table shortly."), "warn");
        } else {
          toast(`加载变异-表型相关性列表失败：${err.message}`, "error");
        }
      }
    }
  }

  /* ==================== 首页 Apple Mail 风格「拖附件 · 点发送」极简一键分析 ==================== */
  const EXPRESS_FASTA_RE = /\.(fa|fasta|fna)(\.gz)?$/i;
  const EXPRESS_GFF_RE = /\.(gff3?|gtf)(\.(gz|bgz))?$/i;
  const EXPRESS_VCF_RE = /\.vcf(\.(gz|bgz))?$/i;
  const EXPRESS_BAM_RE = /\.bam$/i;

  function stripExpressReferenceFiles({ removeFasta = true, removeGff = true } = {}) {
    const shouldDrop = (p) => {
      const s = String(p || "");
      return (removeFasta && EXPRESS_FASTA_RE.test(s)) || (removeGff && EXPRESS_GFF_RE.test(s));
    };
    state.express.paths = (state.express.paths || []).filter((p) => !shouldDrop(p));
    state.express.wtPaths = (state.express.wtPaths || []).filter((p) => !shouldDrop(p));
    state.express.mutPaths = (state.express.mutPaths || []).filter((p) => !shouldDrop(p));
  }

  function setExpressLocalFasta(fastaPath) {
    const fp = String(fastaPath || "").trim();
    if (!fp) return;
    stripExpressReferenceFiles({ removeFasta: true, removeGff: true });
    state.express.paths.push(fp);
    state.express.selectedGenomeId = null;
    state.express.manualGenome = true;
    state.express.useAutoGenome = false;
  }

  function setExpressLocalGff(gffPath) {
    const gp = String(gffPath || "").trim();
    if (!gp) return;
    stripExpressReferenceFiles({ removeFasta: false, removeGff: true });
    state.express.paths.push(gp);
    state.express.manualGenome = true;
  }

  function setExpressHubGenome(genomeId) {
    stripExpressReferenceFiles({ removeFasta: true, removeGff: true });
    state.express.selectedGenomeId = genomeId || null;
    state.express.manualGenome = true;
    state.express.useAutoGenome = true;
  }

  function resetExpressDraft({ silent = false, keepMode = false } = {}) {
    const e = state.express;
    if (!silent && (e.uploading || e.sending)) return;
    e.inspectSeq++;
    e.checking = false;
    e.manualMode = false;
    e.emsOnly = false;
    if (!keepMode) {
      e.isPlus = false;
      e.singleBulk = false;
      e.genomeCompare = false;
    }
    e.genomeA = null;
    e.genomeB = null;
    e.genomeAGff = null;
    e.genomeAGffAuto = false;
    e.genomePreset = "asm5";
    e.genomeMaxIndel = 1000;
    e.genomeMinMapq = 20;
    e.genomeEngine = "auto";
    e.editingTargets = [];
    e.paths = [];
    e.wtPaths = [];
    e.mutPaths = [];
    e.analysis = null;
    e.useAutoGenome = true;
    e.selectedGenomeId = null;
    e.manualGenome = false;
    e.fastpOverride = null;
    e.guidedType = null;
    e.captureMode = "wgs";
    e.targetBedPath = "";
    e.skipMarkdup = false;
    e.sample1Index = 0;
    e.sample2Index = 1;
    e.wtTab = "file";
    if ($("express-problem")) $("express-problem").classList.add("hidden");
    if ($("express-n-bulk")) $("express-n-bulk").value = "20";
    if ($("express-n-wt-bulk")) $("express-n-wt-bulk").value = "20";
    if ($("express-vcf-name")) $("express-vcf-name").value = "";
    if ($("up-vcf-name")) $("up-vcf-name").value = "";
    if ($("express-ems-only")) $("express-ems-only").checked = false;
    if ($("express-include-indel")) $("express-include-indel").checked = false;
    if ($("express-keep-clean")) $("express-keep-clean").checked = false;
    if ($("express-skip-markdup")) $("express-skip-markdup").checked = false;
    if ($("express-ga-name")) $("express-ga-name").value = "";
    if ($("express-gb-name")) $("express-gb-name").value = "";
    if ($("express-genome-max-indel")) $("express-genome-max-indel").value = "1000";
    if ($("express-genome-min-mapq")) $("express-genome-min-mapq").value = "20";
    if ($("express-genome-engine")) $("express-genome-engine").value = "auto";
    if ($("express-genome-more-opts")) $("express-genome-more-opts").open = false;
    if ($("cmp-targets-bulk-box")) $("cmp-targets-bulk-box").classList.add("hidden");
    if ($("cmp-targets-bulk-input")) $("cmp-targets-bulk-input").value = "";
    syncExpressSingleBulkSlotUI();
    syncCaptureSegUI();
    renderExpressGenomePairUI();
    renderExpressEditingTargets();
    renderExpressAnalysisUI();
    renderReusableBamPills();
    if (!silent) toast(t("已清空全部附件", "Cleared all attachments"), "info");
  }

  function getReadyGenomesForExpress() {
    const out = [];
    const seen = new Set();
    const pushItem = (g) => {
      if (!g || !g.id || seen.has(g.id)) return;
      seen.add(g.id);
      out.push(g);
    };
    const hubGenomes = (state.genomeHub?.genomes || []).filter(
      (g) => Boolean(g.is_ready || g.status === "ready") && g.fasta_path
    );
    hubGenomes.forEach((g) => {
      pushItem({
        id: g.id,
        name: g.short_name || g.name,
        species: g.species || "",
        ref_path: g.fasta_path,
        gff_path: g.gff_path || null,
      });
    });
    (state.express.analysis?.ready_genomes || []).forEach(pushItem);
    return out;
  }

  function renderExpressRefAsWtPills(plan = state.express) {
    const wrap = $("express-ref-as-wt");
    if (!wrap) return;
    // 仅在「无亲本单混池 / 直比参考基因组」模式下展示参考基因组对照确认区，避免双样本模式下左槽过长
    if (!plan.singleBulk) {
      wrap.classList.add("hidden");
      return;
    }
    const ready = getReadyGenomesForExpress();
    wrap.classList.remove("hidden");
    const isRefMode = Boolean(plan.singleBulk);
    const manualFastaPath = (state.express.paths || []).find((p) => /\.(fa|fasta|fna)(\.gz)?$/i.test(p)) || "";
    const manualFastaName = manualFastaPath ? manualFastaPath.split(/[\\/]/).pop() : "";
    const activeId = manualFastaPath ? "" : (plan.selectedGenomeId || "");
    const hasRefSelected = Boolean(manualFastaPath || activeId);
    const labelTxt = isRefMode
      ? (hasRefSelected
        ? t("✓ 已选定以下参考基因组作为野生型对照（点击可切换）：", "✓ Using Reference Genome as WT Control (click to switch):")
        : t("请选择以下参考基因组作为野生型对照（必选）：", "Select a Reference Genome as WT Control (required):"))
      : t("或直接以本机参考基因组作对照（免传野生型）：", "Or Use Built-in Reference Genome as WT (No WT Upload):");
    const resetHtml = isRefMode
      ? `<button type="button" class="ref-as-wt-reset" id="btn-express-ref-wt-reset">${t("改传野生型文件", "Upload WT Instead")}</button>`
      : "";
    const manualChipHtml = manualFastaPath
      ? `<button type="button" class="ref-as-wt-chip active" id="btn-express-ref-manual-active" title="${escapeHtml(manualFastaPath)}">✓ ${escapeHtml(t(`本机参考：${manualFastaName}`, `Local FASTA: ${manualFastaName}`))}</button>`
      : "";
    const chipsHtml = ready
      .map((g) => {
        const isAct = isRefMode && g.id === activeId;
        return `<button type="button" class="ref-as-wt-chip ${isAct ? "active" : ""}" data-ref-wt-id="${escapeHtml(g.id)}" title="${escapeHtml(t(`直接以 ${g.name} 作为野生型对照，仅需在右侧选待测材料/突变体`, `Use ${i18n.translateStringToEn(g.name)} as WT control. Select test sample files on the right.`))}">${isAct ? "✓ " : "🧬 "}${escapeHtml(g.name)}</button>`;
      })
      .join("");
    const manualGffPath = (state.express.paths || []).find((p) => /\.(gff3?|gtf)(\.gz)?$/i.test(p)) || "";
    const manualGffName = manualGffPath ? manualGffPath.split(/[\\/]/).pop() : "";
    const manualGffChipHtml = manualGffPath
      ? `<button type="button" class="ref-as-wt-chip active" id="btn-express-ref-gff-active" title="${escapeHtml(manualGffPath)}">✓ ${escapeHtml(t(`注释：${manualGffName}`, `GFF3: ${manualGffName}`))}</button>`
      : "";
    const moreHubHtml = `<button type="button" class="ref-as-wt-chip more" id="btn-express-ref-open-hub">＋ ${escapeHtml(t("选择/下载其他作物（玉米/小麦/拟南芥…）", "More Crops (Maize, Wheat, Arabidopsis…)"))}</button>`;
    const pickLocalHtml = `<button type="button" class="ref-as-wt-chip more" id="btn-express-ref-pick-local">📂 ${escapeHtml(t("选本机 FASTA", "Local FASTA"))}</button>`;
    const pickLocalGffHtml = `<button type="button" class="ref-as-wt-chip more" id="btn-express-ref-pick-gff">📂 ${escapeHtml(t("选本机 GFF3", "Local GFF3"))}</button>`;
    wrap.innerHTML = `
      <div class="ref-as-wt-head">
        <span class="ref-as-wt-label">${labelTxt}</span>
        ${resetHtml}
      </div>
      <div class="ref-as-wt-pills">${manualChipHtml}${manualGffChipHtml}${chipsHtml}${moreHubHtml}${pickLocalHtml}${pickLocalGffHtml}</div>
    `;
    wrap.querySelectorAll("[data-ref-wt-id]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const gid = btn.dataset.refWtId || "";
        setExpressHubGenome(gid);
        state.express.isPlus = false;
        state.express.singleBulk = true;
        // 切到参考基因组对照时清掉左侧误挂的 WT 文件，避免干扰右侧单样本分析
        state.express.wtPaths = [];
        syncExpressSingleBulkSlotUI();
        const picked = ready.find((x) => x.id === gid);
        toast(
          t(
            `已选定「${picked?.name || gid}」作为野生型对照！现在只需在右侧选择待测材料 / 突变体序列即可一键运行。`,
            `Selected "${picked?.name || gid}" as WT control! Just pick your target/mutant files on the right and launch.`
          ),
          "ok"
        );
        if (hasAnyExpressFiles()) await analyzeExpressAttachmentsUI();
        else renderExpressAnalysisUI();
      });
    });
    const openHubBtn = $("btn-express-ref-open-hub");
    if (openHubBtn) {
      openHubBtn.addEventListener("click", () => openGenomeModal("express_wt"));
    }
    const localGffBtn = $("btn-express-ref-pick-gff");
    if (localGffBtn) {
      localGffBtn.addEventListener("click", async () => {
        const gp = await pickNativeFile("gff");
        if (!gp) return;
        setExpressLocalGff(gp);
        renderExpressRefAsWtPills();
        if (hasAnyExpressFiles()) await analyzeExpressAttachmentsUI();
        else renderExpressAnalysisUI();
      });
    }
    const pickLocalBtn = $("btn-express-ref-pick-local");
    if (pickLocalBtn) {
      pickLocalBtn.addEventListener("click", async () => {
        const fp = await pickNativeFile("fasta");
        if (!fp) return;
        setExpressLocalFasta(fp);
        state.express.isPlus = false;
        state.express.singleBulk = true;
        state.express.wtPaths = [];
        syncExpressSingleBulkSlotUI();
        renderExpressRefAsWtPills();
        toast(
          t(
            `已挂载本机参考基因组：${fp.split(/[\\/]/).pop()}；正在自动扫描同目录匹配的 GFF3/GTF 注释`,
            `Mounted local FASTA: ${fp.split(/[\\/]/).pop()}; scanning its folder for a matching GFF3/GTF annotation`
          ),
          "ok"
        );
        if (hasAnyExpressFiles()) await analyzeExpressAttachmentsUI();
        else renderExpressAnalysisUI();
      });
    }
    const resetBtn = $("btn-express-ref-wt-reset");
    if (resetBtn) {
      resetBtn.addEventListener("click", async () => {
        state.express.singleBulk = false;
        syncExpressSingleBulkSlotUI();
        if (hasAnyExpressFiles()) await analyzeExpressAttachmentsUI();
        else renderExpressAnalysisUI();
      });
    }
  }

  function renderExpressGenomePairUI() {
    const e = state.express;
    const ready = getReadyGenomesForExpress();

    const renderSlotSelected = (slotKey, boxId) => {
      const box = $(boxId);
      if (!box) return;
      const g = e[slotKey];
      if (!g) {
        box.innerHTML = `<div class="slot-empty-drop">${escapeHtml(t("尚未选择基因组 FASTA；可点击上方按钮选本机/网页上传，或点击下方基因组库已就绪品种", "No genome FASTA selected yet. Choose local file, upload, or pick from Genome Hub below."))}</div>`;
        return;
      }
      const sz = g.size_bytes ? ` · ${formatBytes(g.size_bytes)}` : "";
      const gffFile = slotKey === "genomeA" && e.genomeAGff ? e.genomeAGff.split(/[\\/]/).pop() : "";
      const gffTag = gffFile
        ? (e.genomeAGffAuto ? ` · ✓ 已自动导入注释: ${gffFile}` : ` · ✓ 注释: ${gffFile}`)
        : "";
      box.innerHTML = `
        <div class="genome-selected-card">
          <div class="genome-selected-meta">
            <strong data-i18n-skip="1">✓ ${escapeHtml(g.name || "Genome")}</strong>
            <span data-i18n-skip="1" title="${escapeHtml(g.fasta_path)}">${escapeHtml(g.fasta_path)}${escapeHtml(sz)}${escapeHtml(gffTag)}</span>
          </div>
          <button type="button" class="mail-att-del" data-clear-genome="${slotKey}" title="${escapeHtml(t("清除", "Clear"))}">×</button>
        </div>`;
      const clr = box.querySelector(`[data-clear-genome="${slotKey}"]`);
      if (clr) {
        clr.addEventListener("click", () => {
          e[slotKey] = null;
          if (slotKey === "genomeA") {
            e.genomeAGff = null;
            e.genomeAGffAuto = false;
          }
          renderExpressGenomePairUI();
          syncExpressSendButton();
        });
      }
    };

    renderSlotSelected("genomeA", "express-ga-selected");
    renderSlotSelected("genomeB", "express-gb-selected");

    const renderHubPills = (slotKey, pillsId) => {
      const el = $(pillsId);
      if (!el) return;
      if (!ready.length) {
        el.innerHTML = `<span class="muted" style="font-size:11.5px;">${escapeHtml(t("暂无已下载基因组，可点上方「基因组库选用/下载」一键获取", "No local hub genomes ready yet — click Genome Hub above to download."))}</span>`;
        return;
      }
      const curPath = e[slotKey]?.fasta_path || "";
      el.innerHTML = ready.map((g) => {
        const active = curPath && g.ref_path && curPath.toLowerCase() === g.ref_path.toLowerCase();
        return `<button type="button" class="genome-quick-chip ${active ? "ready active-fqg" : ""}" data-ghub-slot="${slotKey}" data-ghub-id="${escapeHtml(g.id)}" title="${escapeHtml(g.ref_path)}">${active ? "✓ " : ""}${escapeHtml(g.name)}</button>`;
      }).join("");
      el.querySelectorAll("[data-ghub-id]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const picked = ready.find((x) => x.id === btn.dataset.ghubId);
          if (!picked) return;
          e[slotKey] = {
            source: "hub",
            id: picked.id,
            name: picked.name,
            fasta_path: picked.ref_path,
            gff_path: picked.gff_path || null,
            size_bytes: 0,
          };
          if (slotKey === "genomeA") {
            e.genomeAGff = picked.gff_path || null;
            e.genomeAGffAuto = Boolean(picked.gff_path);
            if (!picked.gff_path && picked.ref_path) {
              autoMountGenomeAAnnotation(picked.ref_path);
            }
          }
          renderExpressGenomePairUI();
          syncExpressSendButton();
        });
      });
    };

    renderHubPills("genomeA", "express-ga-hub-pills");
    renderHubPills("genomeB", "express-gb-hub-pills");

    if ($("express-ga-gff-status")) {
      const statusEl = $("express-ga-gff-status");
      if (e.genomeAGff) {
        const gffName = e.genomeAGff.split(/[\\/]/).pop();
        statusEl.textContent = e.genomeAGffAuto
          ? t(`✓ 已随基准基因组 A 自动导入：${gffName}（无需重复选择）`, `✓ Auto-imported from Genome A: ${gffName}`)
          : t(`✓ 已手动选择：${gffName}`, `✓ Manually selected: ${gffName}`);
        statusEl.style.color = "#047857";
        statusEl.style.fontWeight = "500";
      } else {
        statusEl.textContent = t(
          "未发现配套 GFF3（可选 · 如需编码区与蛋白效应注释可手动补充）",
          "No matching GFF3 found (optional · attach manually for coding/protein annotation)"
        );
        statusEl.style.color = "";
        statusEl.style.fontWeight = "";
      }
    }
    if ($("btn-express-ga-pick-gff")) {
      $("btn-express-ga-pick-gff").textContent = e.genomeAGff
        ? t("更换 GFF3", "Replace GFF3")
        : t("📂 选择 GFF3/GTF", "📂 Select GFF3/GTF");
    }
    if ($("btn-express-ga-clear-gff")) {
      $("btn-express-ga-clear-gff").classList.toggle("hidden", !e.genomeAGff);
    }
    if ($("express-ga-name")) {
      $("express-ga-name").placeholder = e.genomeA?.name || t("基准品种 A 名称", "Reference Variety A");
    }
    if ($("express-gb-name")) {
      $("express-gb-name").placeholder = e.genomeB?.name || t("对比品种 B 名称", "Query Variety B");
    }
    document.querySelectorAll("#express-genome-preset-seg [data-genome-preset]").forEach((b) => {
      b.classList.toggle("active", b.dataset.genomePreset === (e.genomePreset || "asm5"));
    });
  }

  function syncExpressIntentPills(plan = state.express) {
    const activeIntent = (plan.intent === "compare" && plan.genomeCompare) ? "two_genomes" : (plan.intent || "mutmap");
    document.querySelectorAll("#express-intent-group .mail-intent-pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.expressIntent === activeIntent);
    });
  }

  function syncExpressSingleBulkSlotUI(plan = state.express) {
    const wtSlot = $("express-wt-slot");
    const isTg = plan.intent === "transgene";
    const isCompare = plan.intent === "compare";
    const isGenomeCmp = Boolean(isCompare && plan.genomeCompare);
    syncExpressIntentPills(plan);
    renderGuidePlan();
    if (wtSlot) wtSlot.classList.toggle("slot-dimmed", plan.singleBulk);
    if ($("express-submode-bar")) {
      $("express-submode-bar").classList.toggle("hidden", isGenomeCmp || isTg);
    }
    if ($("express-plus-wrap")) {
      $("express-plus-wrap").classList.toggle("hidden", isCompare || isTg);
    }
    if ($("express-two-genomes-wrap")) {
      $("express-two-genomes-wrap").classList.add("hidden");
    }
    if ($("btn-submode-standard")) {
      $("btn-submode-standard").textContent = isCompare
        ? t("双样本对比 (WT vs 待测材料)", "Two-Sample (WT vs. Target)")
        : t("标准 MutMap (SNP-index)", "Standard MutMap (SNP-index)");
    }
    if ($("express-single-bulk-wrap")) {
      $("express-single-bulk-wrap").textContent = isCompare
        ? t("直比参考基因组 (支持多种作物 · 仅选右侧)", "Direct vs. Reference Genome (Any Crop · Target Only)")
        : t("无亲本单混池 (vs 参考基因组)", "Single bulk vs. reference");
    }
    const activeSub = isGenomeCmp ? "genomes" : plan.singleBulk ? "single" : plan.isPlus && !isCompare ? "plus" : "standard";
    document.querySelectorAll("#express-submode-seg .submode-pill").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.expressSubmode === activeSub);
    });
    if ($("express-is-plus")) $("express-is-plus").checked = Boolean(plan.isPlus && !isCompare);
    if ($("express-single-bulk")) $("express-single-bulk").checked = Boolean(plan.singleBulk);

    const dualSlots = document.querySelector("#express-dropzone .mail-dual-slots-vs");
    const commonStrip = document.querySelector("#express-dropzone > .mail-common-strip");
    if (dualSlots) dualSlots.classList.toggle("hidden", isGenomeCmp || isTg);
    if (commonStrip) commonStrip.classList.toggle("hidden", isGenomeCmp || isTg);
    if ($("express-transgene-box")) $("express-transgene-box").classList.toggle("hidden", !isTg);
    if ($("express-genome-pair-box")) $("express-genome-pair-box").classList.toggle("hidden", !isGenomeCmp || isTg);
    if ($("express-fastq-bar")) $("express-fastq-bar").classList.toggle("hidden", isGenomeCmp || isTg);
    if ($("express-fq-genomes-wrap")) $("express-fq-genomes-wrap").classList.toggle("hidden", Boolean(plan.singleBulk) || isGenomeCmp || isTg);
    if ($("express-notices") && (isGenomeCmp || isTg)) $("express-notices").classList.add("hidden");
    if ($("express-genome-params-bar")) $("express-genome-params-bar").classList.toggle("hidden", !isGenomeCmp || isTg);
    if ($("express-transgene-params-bar")) $("express-transgene-params-bar").classList.toggle("hidden", !isTg);
    if ($("step-card-params")) $("step-card-params").classList.remove("hidden");
    const isMaterialCompare = isCompare && !isGenomeCmp;
    if ($("step-card-transgene-vector")) $("step-card-transgene-vector").classList.toggle("hidden", !isTg);
    if ($("step-card-compare-targets")) $("step-card-compare-targets").classList.toggle("hidden", !isMaterialCompare);
    if ($("express-hero-desc")) {
      $("express-hero-desc").textContent = isTg
        ? t("按 Step 1 → Step 2 → Step 3 → Step 4 完成配置，右侧清单全部就绪即可启动。", "Configure Step 1 → Step 2 → Step 3 → Step 4, then click launch on the right.")
        : isMaterialCompare
          ? t("按 Step 1 → Step 2 → Step 3（可选 Step 4 靶点验证）完成配置，右侧清单全部就绪即可启动。", "Configure Step 1 → Step 2 → Step 3 (optional Step 4 editing-target check), then launch.")
          : t("按 Step 1 → Step 2 → Step 3 完成配置，右侧清单全部就绪即可启动。", "Configure Step 1 → Step 2 → Step 3, then click launch on the right.");
    }
    const s2Title = document.querySelector('[data-step-title="samples"]');
    const s2Sub = $("step-samples-sub");
    const s3Title = document.querySelector('[data-step-title="params"]');
    const s3Sub = $("step-params-sub");
    if (isTg) {
      if (s2Title) s2Title.textContent = t("放入待检株系与对照数据", "Add Transgenic Lines & Control Data");
      if (s2Sub) s2Sub.textContent = t("支持多选双端 FASTQ 自动配对或直接挂载 BAM/SAM，大文件原位挂载（不复制文件）", "Select paired-end FASTQs or BAM/SAM files directly without copying");
      if (s3Title) s3Title.textContent = t("宿主参考基因组与基础参数", "Host Reference Genome & Parameters");
      if (s3Sub) s3Sub.textContent = t("必选宿主参考基因组 FASTA 与 GFF3 注释，并选择质控模式", "Select required host reference FASTA & GFF3 annotation and QC mode");
    } else if (isGenomeCmp) {
      if (s2Title) s2Title.textContent = t("选择两个待比对的组装基因组", "Select Two Assembled Genomes");
      if (s2Sub) s2Sub.textContent = t("分别选择基准品种 A 与对比品种 B 的 FASTA，或直接点选基因组库已下载品种", "Pick local FASTA files or select downloaded genomes from the Genome Hub");
      if (s3Title) s3Title.textContent = t("基因注释与比对参数", "Annotation & Alignment Parameters");
      if (s3Sub) s3Sub.textContent = t("基因注释将随基准基因组 A 自动导入，无需重复选择；此处可调整分歧度预设与品种名称", "Annotation auto-imports with Genome A; adjust divergence preset and variety names here");
    } else {
      if (s2Title) s2Title.textContent = t("放入测序数据（或直接导入 VCF）", "Add Sequencing Data (or Import VCF)");
      if (s2Sub) s2Sub.textContent = t("大体积 FASTQ 请直接点击按钮原位挂载（不复制文件）", "Mount large local FASTQ files directly without copying");
      if (plan.singleBulk) {
        if (s3Title) s3Title.textContent = t("基础参数", "Basic Parameters");
        if (s3Sub) s3Sub.textContent = t("参考基因组已在 Step 2 选定，此处仅需确认测序数据类型与工作盘", "Reference genome is selected in Step 2; confirm data type and scratch drive here");
      } else {
        if (s3Title) s3Title.textContent = t("参考基因组与基础参数", "Reference Genome & Basic Parameters");
        if (s3Sub) s3Sub.textContent = t("默认只保留核心参数，工作盘已自动优选高速固态盘", "Only core parameters shown; fast NVMe scratch drive is auto-selected");
      }
    }
    if (isGenomeCmp) {
      renderExpressGenomePairUI();
    }
    if (isMaterialCompare) {
      renderExpressEditingTargets();
    }
    if (isTg) {
      renderTgRefHubPills();
      renderTgSampleRows();
      renderTgWtSlot();
      renderTgCustomSeqRows();
      syncTgDtypeButtons();
    }

    if ($("express-wt-tabs")) {
      $("express-wt-tabs").classList.toggle("hidden", Boolean(plan.singleBulk));
    }
    if (plan.singleBulk) {
      if ($("btn-express-pick-wt")) $("btn-express-pick-wt").classList.add("hidden");
      if ($("express-reusable-bams")) $("express-reusable-bams").classList.add("hidden");
      if ($("express-wt-files")) $("express-wt-files").classList.add("hidden");
    } else {
      if ($("express-wt-files")) $("express-wt-files").classList.remove("hidden");
      setExpressWtTab(state.express.wtTab || "file");
    }
    if ($("express-plus-wrap")) {
      $("express-plus-wrap").title = t(
        "若野生型对照也是 F2 混池（而非亲本单株），选择此项自动计算 ΔSNP-index",
        "Select if the WT control is also an F2 bulk (rather than a parental line) to compute ΔSNP-index"
      );
    }
    if ($("express-single-bulk-wrap")) {
      $("express-single-bulk-wrap").title = isCompare
        ? t(
            "直接以所选参考基因组（如水稻 NIP、玉米 B73、拟南芥 TAIR10 或本机 FASTA）作为野生型对照，无需上传 WT，只需在右侧选择待测材料序列",
            "Use the selected reference genome (e.g., NIP, Maize B73, TAIR10, or local FASTA) as WT control — only pick target files on the right"
          )
        : t(
            "仅适用于纯系参考基因组背景（如纯正 NIP / B73 / Col-0）：不传野生型，仅凭 F2 突变池对比参考基因组",
            "For isogenic reference backgrounds only (e.g., pure NIP / B73 / Col-0): run Mutant Bulk vs. Reference without WT"
          );
    }
    if ($("express-wt-hint")) {
      if (plan.singleBulk) {
        $("express-wt-hint").textContent = isCompare
          ? t(
              "已以参考基因组作对照（提示：即便是 ZH11/日本晴，不同实验室自留系亦有背景差异，建议测 1 次自有 WT 并复用 WT BAM）",
              "Using reference as WT (Tip: even ZH11/NIP lab sub-lines vary; sequence your own WT once & reuse its BAM)"
            )
          : t(
              "已启用无亲本模式：参考基因组充当虚拟 0/0 亲本（仅需在右侧选突变池）",
              "WT-free mode: reference genome acts as virtual 0/0 parent (only pick F₂ mutant bulk on right)"
            );
      } else {
        $("express-wt-hint").textContent = isCompare
          ? t(
              "强烈推荐配本实验室自有 WT（哪怕 ZH11/日本晴亦建议测 1 次后一键复用 WT BAM）",
              "Own lab WT strongly recommended even for ZH11/NIP (sequence once, reuse WT BAM)"
            )
          : plan.isPlus
          ? t("选野生型 F2 混池双端 R1 + R2", "Paired R1+R2 FASTQ for WT F2 Bulk")
          : t("双端 R1+R2 FASTQ、复用 WT .bam 或下方直选参考基因组", "Paired reads, a WT BAM or a reference genome");
      }
    }
    if ($("express-mut-slot-badge")) {
      $("express-mut-slot-badge").textContent = isCompare
        ? t("待测品种 / 突变材料", "Target Line / Mutant Material")
        : t("F2 突变株混池", "F₂ mutant bulk");
    }
    if ($("express-mut-hint")) {
      $("express-mut-hint").textContent = isCompare
        ? t("双端 R1+R2 FASTQ 或单独材料 VCF", "Paired reads or a test sample VCF")
        : t("双端 R1+R2 FASTQ 或合并 VCF", "Paired reads or a joint VCF");
    }
    if ($("btn-express-pick-mut-text")) {
      $("btn-express-pick-mut-text").textContent = isCompare
        ? t("选择待测材料", "Select test sample")
        : t("选择 F2 突变池", "Select F₂ bulk");
    }
    $("express-wt-slot-badge").textContent = isCompare ? t("野生型对照", "Control")
      : plan.isPlus ? t("野生型混池", "WT Bulk") : t("野生型亲本 (WT)", "Wild-Type Parent (WT)");
    renderExpressRefAsWtPills(plan);
  }

  function bindExpressEvents() {
    for (const id of ["express-n-bulk", "express-n-wt-bulk"]) $(id).addEventListener("input", syncExpressSendButton);
    const dropzone = $("express-dropzone");
    const fileInput = $("express-file-input");

    // 1. 分析目标切换（MutMap 定位克隆 / 转基因与 T-DNA 检测 / 材料对比 / 双基因组直比）
    $("express-intent-group").addEventListener("click", (e) => {
      const btn = e.target.closest(".mail-intent-pill");
      if (!btn) return;
      const chosen = btn.dataset.expressIntent || "mutmap";
      if (chosen === "transgene") {
        state.express.intent = "transgene";
        state.express.genomeCompare = false;
        state.express.isPlus = false;
        state.express.singleBulk = false;
        syncExpressSingleBulkSlotUI();
        syncExpressSendButton();
        return;
      }
      if (chosen === "two_genomes") {
        state.express.intent = "compare";
        state.express.genomeCompare = true;
        state.express.isPlus = false;
        state.express.singleBulk = false;
      } else {
        state.express.intent = chosen;
        state.express.genomeCompare = false;
        if (state.express.intent !== "mutmap") {
          state.express.isPlus = false;
        }
      }
      syncExpressSingleBulkSlotUI();
      if (state.express.genomeCompare) {
        syncExpressSendButton();
      } else if (hasAnyExpressFiles()) analyzeExpressAttachmentsUI();
      else renderExpressAnalysisUI();
    });
    bindTransgeneBoxEvents();
    bindCompareEditingEvents();

    // 1.5b WT 卡槽 2 态标签切换（选择文件 / 复用历史 WT BAM）
    if ($("express-wt-tabs")) {
      $("express-wt-tabs").addEventListener("click", (e) => {
        const tab = e.target.closest(".wt-mode-tab");
        if (!tab) return;
        setExpressWtTab(tab.dataset.wtTab || "file");
        renderReusableBamPills();
      });
    }

    // 1.5c Clean / Raw 测序数据类型二选一分段按钮
    if ($("express-dtype-seg")) {
      $("express-dtype-seg").addEventListener("click", (e) => {
        const btn = e.target.closest(".dtype-btn");
        if (!btn) return;
        const isClean = btn.dataset.dtype === "clean";
        state.express.skipFastp = isClean;
        state.express.fastpOverride = !isClean;
        state.express.guidedType = isClean ? "clean" : "raw";
        if ($("express-skip-fastp")) $("express-skip-fastp").checked = isClean;
        syncDtypeSegUI();
        renderExpressAnalysisUI();
      });
    }

    // 1.5d WGS / Exome 测序策略切换与 BED 选择
    if ($("express-capture-seg")) {
      $("express-capture-seg").addEventListener("click", (e) => {
        const btn = e.target.closest(".dtype-btn");
        if (!btn) return;
        state.express.captureMode = btn.dataset.capture === "exome" ? "exome" : "wgs";
        syncCaptureSegUI();
        renderExpressChecklist();
      });
    }
    if ($("btn-express-pick-bed")) {
      $("btn-express-pick-bed").addEventListener("click", async () => {
        const fp = await pickNativeFile("bed");
        if (!fp) return;
        state.express.captureMode = "exome";
        state.express.targetBedPath = fp;
        syncCaptureSegUI();
        renderExpressChecklist();
        toast(t(`已选定捕获靶区 BED：${fp.split(/[\\/]/).pop()}`, `Selected capture BED: ${fp.split(/[\\/]/).pop()}`), "ok");
      });
    }
    if ($("btn-express-clear-bed")) {
      $("btn-express-clear-bed").addEventListener("click", () => {
        state.express.targetBedPath = "";
        syncCaptureSegUI();
        renderExpressChecklist();
      });
    }
    if ($("express-skip-markdup")) {
      $("express-skip-markdup").addEventListener("change", (e) => {
        state.express.skipMarkdup = !!e.target.checked;
        renderExpressChecklist();
      });
    }

    // 1.5 三态/四态子模式分段条
    if ($("express-submode-seg")) {
      $("express-submode-seg").addEventListener("click", (e) => {
        const pill = e.target.closest(".submode-pill");
        if (!pill) return;
        state.express.manualMode = true;
        const sub = pill.dataset.expressSubmode || "standard";
        state.express.isPlus = sub === "plus";
        state.express.singleBulk = sub === "single";
        state.express.genomeCompare = sub === "genomes";
        if (state.express.singleBulk) {
          state.express.wtPaths = [];
        }
        syncExpressSingleBulkSlotUI();
        if (state.express.genomeCompare) {
          syncExpressSendButton();
        } else if (hasAnyExpressFiles()) analyzeExpressAttachmentsUI();
        else renderExpressAnalysisUI();
      });
    }

    // 1.6 双基因组序列对比事件绑定（autoMountGenomeAAnnotation 已提升为顶层函数供 genome_hub_ui.js 共享）
    const setLocalGenomeForSlot = async (slotKey, fp) => {
      if (!fp) return;
      const bn = fp.split(/[\\/]/).pop() || "Genome";
      state.express[slotKey] = { source: "local", name: bn, fasta_path: fp, gff_path: null, size_bytes: 0 };
      if (slotKey === "genomeA") {
        state.express.genomeAGff = null;
        state.express.genomeAGffAuto = false;
        await autoMountGenomeAAnnotation(fp);
      }
      renderExpressGenomePairUI();
      syncExpressSendButton();
    };
    const uploadGenomeForSlot = async (slotKey, files) => {
      const faFile = Array.from(files || []).find((f) => /\.(fa|fasta|fna)(\.gz)?$/i.test(f.name || ""));
      if (!faFile) {
        toast(t("请选择 .fa / .fasta / .fna(.gz) 格式的基因组文件", "Please select a .fa / .fasta / .fna(.gz) genome file"), "error");
        return;
      }
      state.express.uploading = true;
      syncExpressSendButton();
      const bar = $("express-upload-progress");
      const lbl = $("express-upload-label");
      const fill = $("express-upload-fill");
      if (bar) bar.classList.remove("hidden");
      try {
        if (lbl) lbl.textContent = t(`正在上传基因组：${faFile.name}…`, `Uploading genome: ${faFile.name}…`);
        if (fill) fill.style.width = "10%";
        const batchId = `genome_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
        const up = await uploadSingleAttachment(faFile, (pct) => {
          if (fill) fill.style.width = `${Math.max(10, pct)}%`;
        }, batchId);
        if (up?.path) {
          state.express[slotKey] = {
            source: "upload",
            name: up.name || faFile.name,
            fasta_path: up.path,
            gff_path: null,
            size_bytes: up.size_bytes || faFile.size || 0,
          };
          if (slotKey === "genomeA") {
            state.express.genomeAGff = null;
          }
          renderExpressGenomePairUI();
          toast(t(`已上传基因组：${faFile.name}`, `Uploaded genome: ${faFile.name}`), "ok");
        }
      } catch (err) {
        toast(err.message, "error");
      } finally {
        state.express.uploading = false;
        if (bar) bar.classList.add("hidden");
        if (fill) fill.style.width = "0%";
        syncExpressSendButton();
      }
    };
    if ($("btn-express-ga-pick")) {
      $("btn-express-ga-pick").addEventListener("click", async () => {
        const fp = await pickNativeFile("fasta");
        if (fp) await setLocalGenomeForSlot("genomeA", fp);
      });
    }
    if ($("btn-express-gb-pick")) {
      $("btn-express-gb-pick").addEventListener("click", async () => {
        const fp = await pickNativeFile("fasta");
        if (fp) await setLocalGenomeForSlot("genomeB", fp);
      });
    }
    if ($("btn-express-ga-upload") && $("express-ga-file-input")) {
      $("btn-express-ga-upload").addEventListener("click", () => $("express-ga-file-input").click());
      $("express-ga-file-input").addEventListener("change", async (ev) => {
        const fs = Array.from(ev.target.files || []);
        ev.target.value = "";
        if (fs.length) await uploadGenomeForSlot("genomeA", fs);
      });
    }
    if ($("btn-express-gb-upload") && $("express-gb-file-input")) {
      $("btn-express-gb-upload").addEventListener("click", () => $("express-gb-file-input").click());
      $("express-gb-file-input").addEventListener("change", async (ev) => {
        const fs = Array.from(ev.target.files || []);
        ev.target.value = "";
        if (fs.length) await uploadGenomeForSlot("genomeB", fs);
      });
    }
    if ($("btn-express-ga-hub")) {
      $("btn-express-ga-hub").addEventListener("click", () => openGenomeModal("express_genome_a"));
    }
    if ($("btn-express-gb-hub")) {
      $("btn-express-gb-hub").addEventListener("click", () => openGenomeModal("express_genome_b"));
    }
    if ($("btn-express-genome-swap")) {
      $("btn-express-genome-swap").addEventListener("click", () => {
        const tmp = state.express.genomeA;
        state.express.genomeA = state.express.genomeB;
        state.express.genomeB = tmp;
        state.express.genomeAGff = state.express.genomeA?.gff_path || null;
        state.express.genomeAGffAuto = Boolean(state.express.genomeAGff);
        if (!state.express.genomeAGff && state.express.genomeA?.fasta_path) {
          autoMountGenomeAAnnotation(state.express.genomeA.fasta_path);
        }
        const gaInput = $("express-ga-name");
        const gbInput = $("express-gb-name");
        if (gaInput && gbInput) {
          const tmpName = gaInput.value;
          gaInput.value = gbInput.value;
          gbInput.value = tmpName;
        }
        renderExpressGenomePairUI();
        syncExpressSendButton();
      });
    }
    if ($("btn-express-ga-pick-gff")) {
      $("btn-express-ga-pick-gff").addEventListener("click", async () => {
        const fp = await pickNativeFile("gff");
        if (!fp) return;
        state.express.genomeAGff = fp;
        state.express.genomeAGffAuto = false;
        renderExpressGenomePairUI();
        syncExpressSendButton();
      });
    }
    if ($("btn-express-ga-clear-gff")) {
      $("btn-express-ga-clear-gff").addEventListener("click", () => {
        state.express.genomeAGff = null;
        state.express.genomeAGffAuto = false;
        renderExpressGenomePairUI();
        syncExpressSendButton();
      });
    }
    if ($("express-genome-preset-seg")) {
      $("express-genome-preset-seg").addEventListener("click", (ev) => {
        const btn = ev.target.closest("[data-genome-preset]");
        if (!btn) return;
        state.express.genomePreset = btn.dataset.genomePreset || "asm5";
        renderExpressGenomePairUI();
        syncExpressSendButton();
      });
    }
    if ($("express-genome-max-indel")) {
      $("express-genome-max-indel").addEventListener("change", (ev) => {
        state.express.genomeMaxIndel = Math.max(50, Math.min(50000, parseInt(ev.target.value, 10) || 1000));
      });
    }
    if ($("express-genome-min-mapq")) {
      $("express-genome-min-mapq").addEventListener("change", (ev) => {
        const rawMq = parseInt(ev.target.value, 10);
        state.express.genomeMinMapq = Number.isFinite(rawMq) ? Math.max(0, Math.min(60, rawMq)) : 20;
      });
    }
    if ($("express-genome-engine")) {
      $("express-genome-engine").addEventListener("change", (ev) => {
        state.express.genomeEngine = ev.target.value || "auto";
        syncExpressSendButton();
      });
    }
    for (const [slotId, slotKey] of [["express-ga-slot", "genomeA"], ["express-gb-slot", "genomeB"]]) {
      const slotEl = $(slotId);
      if (!slotEl) continue;
      ["dragenter", "dragover"].forEach((evt) => {
        slotEl.addEventListener(evt, (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          slotEl.classList.add("drag-over");
        });
      });
      ["dragleave", "drop"].forEach((evt) => {
        slotEl.addEventListener(evt, (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          slotEl.classList.remove("drag-over");
        });
      });
      slotEl.addEventListener("drop", async (ev) => {
        const fs = ev.dataTransfer?.files;
        if (fs && fs.length) await uploadGenomeForSlot(slotKey, fs);
      });
    }

    $("express-is-plus").addEventListener("change", (e) => {
      state.express.manualMode = true;
      state.express.isPlus = !!e.target.checked;
      if (state.express.isPlus) state.express.singleBulk = false;
      syncExpressSingleBulkSlotUI();
      if (hasAnyExpressFiles()) analyzeExpressAttachmentsUI();
      else renderExpressAnalysisUI();
    });

    if ($("express-single-bulk")) {
      $("express-single-bulk").addEventListener("change", (e) => {
        state.express.manualMode = true;
        state.express.singleBulk = !!e.target.checked;
        if (state.express.singleBulk) {
          state.express.isPlus = false;
          state.express.wtPaths = [];
        }
        syncExpressSingleBulkSlotUI();
        if (hasAnyExpressFiles()) analyzeExpressAttachmentsUI();
        else renderExpressAnalysisUI();
      });
    }
    if ($("express-ems-only")) {
      $("express-ems-only").addEventListener("change", (e) => {
        state.express.emsOnly = !!e.target.checked;
        syncExpressSendButton();
      });
    }

    // 2. 清晰的「① 野生型」与「② F2 突变株混池」免复制秒选按钮（0.1 秒直挂本机几十 GB 文件）
    $("btn-express-pick-wt").addEventListener("click", async () => {
      const picked = await pickNativeMultiFiles(
        i18n.message("① 选择【野生型亲本 / WT 对照】文件（按住 Ctrl 框选 _1 和 _2，免复制）")
      );
      if (picked.length) {
        state.express.singleBulk = false;
        syncExpressSingleBulkSlotUI();
        addExpressGroupPaths("wt", picked);
        await analyzeExpressAttachmentsUI();
      }
    });

    $("btn-express-pick-mut").addEventListener("click", async () => {
      const picked = await pickNativeMultiFiles(
        i18n.message("② 选择【F2 突变株混池 / 待测材料】文件（按住 Ctrl 框选 _1 和 _2，免复制）")
      );
      if (picked.length) {
        addExpressGroupPaths("mut", picked);
        await analyzeExpressAttachmentsUI();
      }
    });

    // 3. 点击「网页上传小文件」或直接拖拽文件进来
    $("btn-express-add-upload").addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", async (e) => {
      const files = Array.from(e.target.files || []);
      e.target.value = "";
      if (files.length) await uploadExpressFiles(files);
    });

    const prevent = (e) => {
      e.preventDefault();
      e.stopPropagation();
    };
    ["dragenter", "dragover"].forEach((evt) => {
      dropzone.addEventListener(evt, (e) => {
        prevent(e);
        dropzone.classList.add("drag-over");
      });
    });
    ["dragleave", "drop"].forEach((evt) => {
      dropzone.addEventListener(evt, (e) => {
        prevent(e);
        if (evt === "dragleave" && dropzone.contains(e.relatedTarget)) return;
        dropzone.classList.remove("drag-over");
      });
    });
    dropzone.addEventListener("drop", async (e) => {
      const files = Array.from(e.dataTransfer?.files || []);
      if (files.length) await uploadExpressFiles(files);
    });

    // 4. 合并 VCF / FASTA / GFF3 免复制直选
    $("btn-express-add-native").addEventListener("click", async () => {
      const picked = await pickNativeMultiFiles(
        i18n.message("选择合并双样本 VCF，或参考基因组 FASTA / GFF3（免复制）")
      );
      if (picked.length) {
        addExpressPaths(picked);
        await analyzeExpressAttachmentsUI();
      }
    });

    // 4. 样本配对下拉与一键对调
    $("express-sample1").addEventListener("change", (e) => {
      state.express.sample1Index = parseInt(e.target.value, 10) || 0;
      $("express-sample-reason").textContent = t("已手动选择样本，请核对分组。", "Check the selected samples.");
      syncExpressSendButton();
    });
    $("express-sample2").addEventListener("change", (e) => {
      state.express.sample2Index = parseInt(e.target.value, 10) || 0;
      $("express-sample-reason").textContent = t("已手动选择样本，请核对分组。", "Check the selected samples.");
      syncExpressSendButton();
    });
    $("btn-express-swap").addEventListener("click", () => {
      if (state.express.checking || state.express.sending) return;
      const tmp = state.express.sample1Index;
      state.express.sample1Index = state.express.sample2Index;
      state.express.sample2Index = tmp;
      $("express-sample1").value = String(state.express.sample1Index);
      $("express-sample2").value = String(state.express.sample2Index);
      if (state.express.analysis?.recommendation?.mode === "mutmap_plus") {
        const wt = $("express-n-wt-bulk"), mut = $("express-n-bulk");
        [wt.value,mut.value] = [mut.value,wt.value];
      }
      $("express-sample-reason").textContent = t("已手动交换，请核对分组和株数。", "Samples swapped. Check assignments and bulk sizes.");
      toast(t("已对调样本", "Samples swapped"), "ok");
      syncExpressSendButton();
    });

    // 5. 自动匹配参考基因组开关 & Clean/Raw 跳 fastp 开关 & 快捷自动配置 WSL2
    $("btn-express-toggle-autogenome").addEventListener("click", () => {
      state.express.useAutoGenome = !state.express.useAutoGenome;
      renderExpressAnalysisUI();
    });
    if ($("btn-express-vcf-open-hub")) {
      $("btn-express-vcf-open-hub").addEventListener("click", () => openGenomeModal("express"));
    }
    if ($("btn-express-vcf-pick-local")) {
      $("btn-express-vcf-pick-local").addEventListener("click", async () => {
        const fp = await pickNativeFile("fasta");
        if (!fp) return;
        setExpressLocalFasta(fp);
        toast(t(`已挂载本机参考基因组：${fp.split(/[\\/]/).pop()}；正在自动扫描同目录 GFF3/GTF`, `Mounted local FASTA: ${fp.split(/[\\/]/).pop()}; scanning for sibling GFF3/GTF`), "ok");
        await analyzeExpressAttachmentsUI();
      });
    }
    if ($("btn-express-vcf-pick-gff")) {
      $("btn-express-vcf-pick-gff").addEventListener("click", async () => {
        const gp = await pickNativeFile("gff");
        if (!gp) return;
        setExpressLocalGff(gp);
        toast(t(`已挂载本机基因注释：${gp.split(/[\\/]/).pop()}`, `Mounted local GFF3/GTF: ${gp.split(/[\\/]/).pop()}`), "ok");
        await analyzeExpressAttachmentsUI();
      });
    }
    $("express-guide-reset").addEventListener("click", () => {
      state.express.fastpOverride = null;
      state.express.guidedType = null;
      state.express.manualMode = false;
      renderGuidePlan();
      if (hasAnyExpressFiles()) analyzeExpressAttachmentsUI();
    });
    $("express-keep-clean").addEventListener("change", () => {
      $("up-keep-clean").checked = $("express-keep-clean").checked;
      syncExpressSendButton();
    });
    $("up-keep-clean").addEventListener("change", () => {
      $("express-keep-clean").checked = $("up-keep-clean").checked;
      syncExpressSendButton();
    });
    $("express-skip-fastp").addEventListener("change", (e) => {
      state.express.skipFastp = !!e.target.checked;
      state.express.fastpOverride = !state.express.skipFastp;
      state.express.guidedType = state.express.skipFastp ? "clean" : "raw";
      syncDtypeSegUI();
      renderExpressAnalysisUI();
    });
    if ($("express-work-drive")) {
      $("express-work-drive").addEventListener("change", (e) => {
        setSelectedWorkDrive(e.target.value);
      });
    }
    if ($("up-work-drive")) {
      $("up-work-drive").addEventListener("change", (e) => {
        setSelectedWorkDrive(e.target.value);
      });
    }
    $("btn-express-setup-wsl").addEventListener("click", async () => {
      setSetupMode(state.express.skipFastp ? "clean" : "raw");
      switchView("setup");
      await startWslAutoSetup();
    });

    // 6. 清空与发送
    $("btn-express-clear").addEventListener("click", () => {
      resetExpressDraft({ silent: false, keepMode: true });
      syncExpressSingleBulkSlotUI();
      renderExpressAnalysisUI();
    });

    $("btn-express-send").addEventListener("click", sendExpressJob);

    // 7. 1 秒试发演示（VCF 与 Clean Data 均可直接 1 键装附件并自动发送出最终定位图！）
    $("btn-express-demo-clean").addEventListener("click", () => runExpressDemo("clean_fastq"));
    $("btn-express-demo-mutmap").addEventListener("click", () => runExpressDemo("mutmap"));
    $("btn-express-demo-plus").addEventListener("click", () => runExpressDemo("mutmap_plus"));
    $("btn-express-demo-pheno").addEventListener("click", () => runExpressDemo("rice_cloned_pheno"));
    if ($("btn-express-demo-transgene")) {
      $("btn-express-demo-transgene").addEventListener("click", () => runTransgeneDemo());
    }

    // 8. 切换到专业调参工作台（带入当前已附文件）
    $("btn-express-go-pro").addEventListener("click", async () => {
      const data = state.express.analysis;
      const rec = data?.recommendation;
      if (data?.input_kind === "fastq") {
        setSetupMode(state.express.skipFastp ? "clean" : "raw");
        const modeRadio = document.querySelector('input[name="up-mode"][value="' + (rec?.mode || "mutmap") + '"]');
        if (modeRadio) modeRadio.checked = true;
        const wslRadio = document.querySelector('input[name="up-target"][value="wsl"]');
        if (wslRadio) wslRadio.checked = true;
        setUpstreamS1Source(rec?.wt_bam_path ? "reuse_bam" : rec?.single_bulk_vs_ref ? "single_bulk" : "fastq");
        if (rec?.wt_bam_path) $("up-wt-bam").value = rec.wt_bam_path;
        switchView("setup");
        if (rec) {
          const ref = resolveExpressFastqGenome();
          $("up-ref-path").value = ref.ref_path || "";
          $("up-gff-path").value = ref.gff_path || "";
          const pairs = data.fastq_analysis?.pairs || [];
          const single = rec.wt_bam_path || rec.single_bulk_vs_ref;
          const a = single ? null : pairs[state.express.sample1Index];
          const b = single ? pairs[state.express.sample2Index] || pairs[0] : pairs[state.express.sample2Index];
          $("up-s1-r1").value = a?.r1 ?? "";
          $("up-s1-r2").value = a?.r2 ?? "";
          $("up-s2-r1").value = b?.r1 ?? "";
          $("up-s2-r2").value = b?.r2 ?? "";
          $("up-n-bulk").value = $("express-n-bulk").value;
          $("up-n-wt-bulk").value = $("express-n-wt-bulk").value;
          $("up-ems-only").checked = state.express.emsOnly;
          $("up-run-fastp").checked = !state.express.skipFastp;
          if ($("up-keep-clean")) $("up-keep-clean").checked = !state.express.skipFastp && Boolean($("express-keep-clean")?.checked);
          if ($("up-vcf-name")) $("up-vcf-name").value = ($("express-vcf-name")?.value || "").trim();
          if ($("up-include-indel")) $("up-include-indel").checked = Boolean($("express-include-indel")?.checked);
          if ($("up-capture-mode")) $("up-capture-mode").value = state.express.captureMode === "exome" ? "exome" : "wgs";
          if ($("up-target-bed")) $("up-target-bed").value = state.express.targetBedPath || "";
          if ($("up-skip-markdup")) $("up-skip-markdup").checked = Boolean(state.express.skipMarkdup);
          if ($("up-exome-panel")) $("up-exome-panel").classList.toggle("hidden", state.express.captureMode !== "exome");
          syncUpstreamTargetUI();
          syncUpstreamDataTypeUI();
          syncUpstreamModeUI();
          updateUpstreamReadiness();
          renderExpressEditingTargets();
        }
        return;
      }
      if (state.express.intent === "compare" || rec?.mode === "compare") {
        const preservedTargets = (state.express.editingTargets || []).map((it) => ({ ...it }));
        setSetupMode("compare");
        switchView("setup");
        if (rec?.vcf_path) {
          const {finalRef, finalGff} = expressVcfAnnotation(data, rec);
          await fillCompareFormFromConfig({
            ...rec,
            ref_path: finalRef,
            gff_path: finalGff,
            sample1_index: state.express.sample1Index,
            sample2_index: state.express.sample2Index,
            editing_targets: preservedTargets,
          });
        }
        return;
      }
      setSetupMode("vcf");
      setSelectedMode(state.express.singleBulk ? "mutmap_single" : state.express.isPlus ? "mutmap_plus" : "mutmap");
      switchView("setup");
      if (rec?.vcf_path) {
        const {finalRef, finalGff} = expressVcfAnnotation(data, rec);
        $("input-vcf").value = rec.vcf_path;
        $("input-ref").value = finalRef || "";
        $("input-gff").value = finalGff || "";
        $("input-n-bulk").value = $("express-n-bulk").value;
        $("input-n-wt-bulk").value = $("express-n-wt-bulk").value;
        $("chk-vcf-ems-only").checked = state.express.emsOnly;
        if ($("chk-include-indel")) $("chk-include-indel").checked = Boolean($("express-include-indel")?.checked);
        if ((finalRef || finalGff) && $("annotation-details")) $("annotation-details").open = true;
        syncAnnotationHint();
        await runVcfInspect(rec.vcf_path, state.express.sample1Index, state.express.sample2Index);
      }
    });
  }

  function hasAnyExpressFiles() {
    return state.express.paths.length > 0 || state.express.wtPaths.length > 0 || state.express.mutPaths.length > 0;
  }

  function addExpressGroupPaths(group, newPaths) {
    const clean = [];
    const seenClean = new Set();
    for (const raw of (newPaths || [])) {
      const s = String(raw || "").trim();
      const low = s.toLowerCase();
      if (s && !seenClean.has(low)) {
        seenClean.add(low);
        clean.push(s);
      }
    }
    if (!clean.length) return;
    const lowSet = new Set(clean.map((p) => p.toLowerCase()));
    const isWt = group === "wt";
    const cur = isWt ? (state.express.wtPaths || []) : (state.express.mutPaths || []);
    const hasSingleShotNew = clean.some((p) => EXPRESS_BAM_RE.test(p) || EXPRESS_VCF_RE.test(p));
    const hasSingleShotCur = cur.some((p) => EXPRESS_BAM_RE.test(p) || EXPRESS_VCF_RE.test(p));
    const shouldReplace = clean.length >= 2 || hasSingleShotNew || cur.length >= 2 || hasSingleShotCur;

    // 互斥去重：把已放入该组的文件从其他组和通用池移除
    state.express.paths = (state.express.paths || []).filter((p) => !lowSet.has(p.toLowerCase()));
    if (isWt) {
      state.express.mutPaths = (state.express.mutPaths || []).filter((p) => !lowSet.has(p.toLowerCase()));
      if (shouldReplace) {
        state.express.wtPaths = [...clean];
      } else {
        const ex = new Set(cur.map((p) => p.toLowerCase()));
        clean.forEach((p) => { if (!ex.has(p.toLowerCase())) { cur.push(p); ex.add(p.toLowerCase()); } });
        state.express.wtPaths = cur;
      }
    } else {
      state.express.wtPaths = (state.express.wtPaths || []).filter((p) => !lowSet.has(p.toLowerCase()));
      if (shouldReplace) {
        state.express.mutPaths = [...clean];
      } else {
        const ex = new Set(cur.map((p) => p.toLowerCase()));
        clean.forEach((p) => { if (!ex.has(p.toLowerCase())) { cur.push(p); ex.add(p.toLowerCase()); } });
        state.express.mutPaths = cur;
      }
    }
  }

  function addExpressPaths(newPaths) {
    const clean = [];
    const seenNew = new Set();
    for (const raw of (newPaths || [])) {
      const s = String(raw || "").trim();
      const low = s.toLowerCase();
      if (s && !seenNew.has(low)) {
        seenNew.add(low);
        clean.push(s);
      }
    }
    if (!clean.length) return;

    const hasFasta = clean.some((p) => EXPRESS_FASTA_RE.test(p));
    const hasGff = clean.some((p) => EXPRESS_GFF_RE.test(p));
    if (hasFasta) {
      stripExpressReferenceFiles({ removeFasta: true, removeGff: true });
      state.express.selectedGenomeId = null;
      state.express.manualGenome = true;
      state.express.useAutoGenome = false;
    } else if (hasGff) {
      stripExpressReferenceFiles({ removeFasta: false, removeGff: true });
    }

    const existing = new Set([
      ...state.express.paths.map((p) => p.toLowerCase()),
      ...state.express.wtPaths.map((p) => p.toLowerCase()),
      ...state.express.mutPaths.map((p) => p.toLowerCase()),
    ]);
    clean.forEach((s) => {
      if (!existing.has(s.toLowerCase())) {
        state.express.paths.push(s);
        existing.add(s.toLowerCase());
      }
    });
  }

  function uploadSingleAttachment(file, onProgress, batchId) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      const batch = encodeURIComponent(String(batchId || ""));
      xhr.open("POST", `/api/express/upload?filename=${encodeURIComponent(file.name)}&batch_id=${batch}`);
      xhr.setRequestHeader("Content-Type", "application/octet-stream");
      const csrfTok = document.querySelector('meta[name="phenobsa-token"]')?.content || "";
      if (csrfTok) xhr.setRequestHeader("X-PhenoBSA-Token", csrfTok);
      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable && onProgress) {
          onProgress(Math.round((ev.loaded / ev.total) * 100));
        }
      };
      xhr.onload = () => {
        try {
          const data = JSON.parse(xhr.responseText || "{}");
          if (xhr.status >= 200 && xhr.status < 300) {
            resolve(data);
          } else {
            reject(new Error(data.detail || `上传失败 (${xhr.status})`));
          }
        } catch {
          reject(new Error(`上传响应异常 (${xhr.status})`));
        }
      };
      xhr.onerror = () => reject(new Error("网络异常，未能上传附件"));
      xhr.send(file);
    });
  }

  async function uploadExpressFiles(files) {
    if (state.express.uploading) return;
    // 若用户通过网页上传超大 FASTQ (> 150 MB)，贴心提示改用免复制秒选按钮以避免重复复制等待
    const bigFile = files.find((f) => f.size > 150 * 1024 * 1024);
    if (bigFile) {
      const mb = (bigFile.size / (1024 * 1024)).toFixed(0);
      const goUpload = localizedConfirm(
        `检测到「${bigFile.name}」体积较大（约 ${mb} MB）。\n\n` +
        `• 推荐点击「取消」，改用上方【📂 选择野生型文件 / 选择 F2 突变池文件】：直接引用本机路径。\n` +
        `• 如仍希望复制上传到工作目录，请点「确定」。`
      );
      if (!goUpload) {
        toast("已取消大文件复制：请直接点上方「📂 选择野生型 / 选择 F2 突变池」。", "info");
        return;
      }
    }
    state.express.uploading = true;
    syncExpressSendButton();
    const bar = $("express-upload-progress");
    const lbl = $("express-upload-label");
    const fill = $("express-upload-fill");
    bar.classList.remove("hidden");

    let okCount = 0;
    const uploadBatchId = (window.crypto && typeof window.crypto.randomUUID === "function")
      ? window.crypto.randomUUID()
      : `batch_${Date.now()}_${Math.random().toString(36).slice(2, 12)}`;
    try {
      for (let i = 0; i < files.length; i++) {
        const f = files[i];
        lbl.textContent = `正在添加附件 (${i + 1}/${files.length})：${f.name}…`;
        fill.style.width = "8%";
        const uploaded = await uploadSingleAttachment(f, (pct) => {
          fill.style.width = `${Math.max(8, pct)}%`;
        }, uploadBatchId);
        if (uploaded && uploaded.path) {
          addExpressPaths([uploaded.path]);
          okCount += 1;
        }
      }
      if (okCount > 0) {
        const hasUploadedFasta = files.some((f) => /\.(fa|fasta|fna)(\.gz)?$/i.test(f.name || ""));
        const hasUploadedGff = files.some((f) => /\.(gff3?|gtf)(\.(gz|bgz))?$/i.test(f.name || ""));
        const uploadHint = hasUploadedFasta && !hasUploadedGff
          ? " 网页上传无法读取未选中的本机同目录文件；如需自动扫描原文件夹，请使用「选择本机参考基因组」按钮，或同时选择 FASTA 与 GFF3。"
          : "";
        toast(`已添加 ${okCount} 个附件，正在自动识别样本与参考基因组…${uploadHint}`, "ok");
        await analyzeExpressAttachmentsUI();
      }
    } catch (err) {
      toast(err.message, "error");
      if (okCount) await analyzeExpressAttachmentsUI();
    } finally {
      state.express.uploading = false;
      syncExpressSendButton();
      bar.classList.add("hidden");
      fill.style.width = "0%";
    }
  }

  async function analyzeExpressAttachmentsUI() {
    const e = state.express;
    const seq = ++e.inspectSeq;
    const previous = e.analysis?.recommendation;
    e.checking = false;
    $("express-problem").classList.add("hidden");
    if (!hasAnyExpressFiles()) {
      state.express.analysis = null;
      renderExpressAnalysisUI();
      return false;
    }
    e.checking = true;
    e.analysis = null;
    $("btn-express-clear").classList.remove("hidden");
    syncExpressSendButton();
    const reqIntent =
      state.express.intent === "compare"
        ? "compare"
        : state.express.isPlus
          ? "mutmap_plus"
          : "mutmap";
    try {
      const data = await apiFetch("/api/express/analyze", {
        method: "POST",
        body: JSON.stringify({
          paths: state.express.paths,
          wt_paths: state.express.wtPaths,
          mut_paths: state.express.mutPaths,
          intent: reqIntent,
          auto_mode: !e.manualMode,
          single_bulk_vs_ref: Boolean(state.express.singleBulk && (reqIntent === "mutmap" || reqIntent === "compare")),
          selected_genome_id: state.express.selectedGenomeId || null,
        }),
      });
      if (seq !== e.inspectSeq) return false;
      e.checking = false;
      e.analysis = data;
      const readyIds = new Set(getReadyGenomesForExpress().map((g) => g.id));
      if (e.manualGenome && e.selectedGenomeId && !readyIds.has(e.selectedGenomeId)) {
        e.manualGenome = false;
        e.selectedGenomeId = data.auto_genome?.id ?? null;
        toast(t("所选参考基因组文件当前不可访问（可能外置硬盘已拔出），已刷新基因组库状态", "Selected reference genome is currently inaccessible (drive may be unplugged); refreshed Genome Hub"), "error");
        refreshGenomeHub(true);
      } else if (!e.manualGenome || !e.selectedGenomeId) {
        e.manualGenome = false;
        e.selectedGenomeId = data.auto_genome?.id ?? null;
      }
      if (data.input_kind === "genomes" && data.genome_pair) {
        const gp = data.genome_pair;
        e.intent = "compare";
        e.genomeCompare = true;
        e.singleBulk = false;
        e.isPlus = false;
        e.genomeA = { source: "local", name: gp.ref_name, fasta_path: gp.ref_genome_path, gff_path: gp.gff_path || null, size_bytes: 0 };
        e.genomeB = { source: "local", name: gp.query_name, fasta_path: gp.query_genome_path, gff_path: null, size_bytes: 0 };
        if (gp.gff_path) e.genomeAGff = gp.gff_path;
        syncExpressSingleBulkSlotUI();
        renderExpressGenomePairUI();
        syncExpressSendButton();
        return true;
      }
      if (data.recommendation) {
        const r = data.recommendation;
        const sameVcf = r.vcf_path && r.vcf_path === previous?.vcf_path &&
          r.wt_vcf_path === previous.wt_vcf_path && r.mode === previous.mode &&
          r.single_bulk_vs_ref === previous.single_bulk_vs_ref;
        if (!sameVcf) {
          e.sample1Index = r.sample1_index ?? 0;
          e.sample2Index = r.sample2_index ?? 1;
        }
        if (data.input_kind === "fastq") {
          state.express.skipFastp = !(state.express.fastpOverride ?? data.recommendation.run_fastp);
          if (state.express.guidedType === "vcf") state.express.guidedType = null;
          $("express-skip-fastp").checked = state.express.skipFastp;
        }
        if (r.mode && data.ready) {
          e.isPlus = r.mode === "mutmap_plus";
          e.singleBulk = Boolean(r.single_bulk_vs_ref);
          e.intent = r.mode === "compare" ? "compare" : "mutmap";
          document.querySelectorAll("#express-intent-group .mail-intent-pill").forEach(b =>
            b.classList.toggle("active", b.dataset.expressIntent === e.intent));
          syncExpressSingleBulkSlotUI();
        }
      }
      renderExpressAnalysisUI();
      return true;
    } catch (err) {
      if (seq !== e.inspectSeq) return false;
      e.checking = false;
      e.analysis = null;
      renderExpressAnalysisUI();
      const alert = $("express-problem");
      alert.textContent = t("文件识别失败，请重新选择文件或清空后重试。", "Could not read files. Select again or clear and retry. ") + err.message;
      alert.classList.remove("hidden");
      $("btn-express-clear").classList.remove("hidden");
      return false;
    }
  }

  function syncDtypeSegUI() {
    const isClean = Boolean(state.express.skipFastp);
    if ($("btn-dtype-clean")) $("btn-dtype-clean").classList.toggle("active", isClean);
    if ($("btn-dtype-raw")) $("btn-dtype-raw").classList.toggle("active", !isClean);
  }

  function syncCaptureSegUI() {
    const isExome = state.express.captureMode === "exome";
    if ($("btn-cap-wgs")) $("btn-cap-wgs").classList.toggle("active", !isExome);
    if ($("btn-cap-exome")) $("btn-cap-exome").classList.toggle("active", isExome);
    if ($("express-exome-opts")) $("express-exome-opts").classList.toggle("hidden", !isExome);
    const bedPath = (state.express.targetBedPath || "").trim();
    const chip = $("express-bed-chip");
    const clr = $("btn-express-clear-bed");
    const status = $("express-exome-bed-status");
    if (chip) {
      chip.classList.toggle("hidden", !bedPath);
      chip.textContent = bedPath ? `✓ ${bedPath.split(/[\\/]/).pop()}` : "";
    }
    if (clr) clr.classList.toggle("hidden", !bedPath);
    if (status) {
      status.textContent = bedPath
        ? t("已指定捕获靶区 BED（替换自动提取）", "Using selected capture BED")
        : t("默认从 GFF3 自动提取外显子 ±200 bp（零配置）", "Auto-extracts exons ±200 bp from GFF3 (zero-config)");
    }
    if ($("express-skip-markdup")) $("express-skip-markdup").checked = Boolean(state.express.skipMarkdup);
  }

  function renderExpressStaticGenomePills() {
    const pillsEl = $("express-fq-genome-pills");
    if (!pillsEl) return;
    const readyList = getReadyGenomesForExpress();
    const manualGffSt = (state.express.paths || []).find((p) => /\.(gff3?|gtf)(\.gz)?$/i.test(p)) || "";
    const gffBadgeSt = manualGffSt
      ? `<span class="badge ok">✓ ${escapeHtml(t(`注释：${manualGffSt.split(/[\\/]/).pop()}`, `GFF3: ${manualGffSt.split(/[\\/]/).pop()}`))}</span>`
      : "";
    const actionBtnsHtml =
      gffBadgeSt +
      `<button type="button" class="genome-quick-chip more" id="btn-express-fq-open-hub">＋ ${escapeHtml(t("选择/下载其他作物…", "More Crops…"))}</button>` +
      `<button type="button" class="genome-quick-chip more" id="btn-express-fq-pick-local">📂 ${escapeHtml(t("选本机 FASTA", "Local FASTA"))}</button>` +
      `<button type="button" class="genome-quick-chip more" id="btn-express-fq-pick-gff">📂 ${escapeHtml(t("选本机 GFF3", "Local GFF3"))}</button>`;
    pillsEl.innerHTML = readyList
      .map((g) => {
        const active = state.express.selectedGenomeId === g.id;
        return `<button type="button" class="genome-quick-chip ${active ? "ready active-fqg" : ""}" data-fqg-id="${escapeHtml(g.id)}">${active ? "✓ " : ""}${escapeHtml(g.name)}</button>`;
      })
      .join("") + actionBtnsHtml;
    pillsEl.querySelectorAll("[data-fqg-id]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        setExpressHubGenome(btn.dataset.fqgId);
        renderExpressRefAsWtPills();
        renderExpressStaticGenomePills();
        renderExpressChecklist();
        syncExpressSendButton();
        if (hasAnyExpressFiles()) await analyzeExpressAttachmentsUI();
      });
    });
    const moreBtn = $("btn-express-fq-open-hub");
    if (moreBtn) moreBtn.addEventListener("click", () => openGenomeModal("express"));
    const localFqBtn = $("btn-express-fq-pick-local");
    if (localFqBtn) {
      localFqBtn.addEventListener("click", async () => {
        const fp = await pickNativeFile("fasta");
        if (!fp) return;
        setExpressLocalFasta(fp);
        renderExpressRefAsWtPills();
        await analyzeExpressAttachmentsUI();
      });
    }
    const localFqGffBtn = $("btn-express-fq-pick-gff");
    if (localFqGffBtn) {
      localFqGffBtn.addEventListener("click", async () => {
        const gp = await pickNativeFile("gff");
        if (!gp) return;
        setExpressLocalGff(gp);
        renderExpressRefAsWtPills();
        renderExpressStaticGenomePills();
        await analyzeExpressAttachmentsUI();
      });
    }
  }

  function renderExpressAnalysisUI() {
    renderGuidePlan();
    syncDtypeSegUI();
    syncCaptureSegUI();
    const data = state.express.analysis;
    const mode = data?.recommendation?.mode;
    $("express-bulk-sizes").classList.toggle("hidden", !mode || mode === "compare");
    $("express-wt-count-row").classList.toggle("hidden", mode !== "mutmap_plus");
    const listEl = $("express-attachments-list");
    const wtFilesEl = $("express-wt-files");
    const mutFilesEl = $("express-mut-files");
    const autoEl = $("express-autogenome-bar");
    const fqBarEl = $("express-fastq-bar");
    const sampleEl = $("express-sample-bar");
    const noticeEl = $("express-notices");
    const isTg = state.express.intent === "transgene";
    const isGenomeCmp = state.express.intent === "compare" && Boolean(state.express.genomeCompare);
    const hideGenericExpressPanels = isTg || isGenomeCmp;
    const hideStep3GenomePicker = Boolean(state.express.singleBulk) || hideGenericExpressPanels;
    const clearBtn = $("btn-express-clear");

    const emptyDropBox = (txt) => `<div class="slot-empty-drop">${escapeHtml(txt)}</div>`;
    const emptyWtHtml = emptyDropBox(
      t("或拖放野生型 R1/R2 文件到此处（大文件请点上方按钮）", "Drop WT R1/R2 here (use button above for large files)")
    );
    const emptyMutHtml = emptyDropBox(
      t("或拖放突变池 R1/R2 文件到此处（大文件请点上方按钮）", "Drop bulk R1/R2 here (use button above for large files)")
    );

    if (!hasAnyExpressFiles() || !data) {
      wtFilesEl.classList.toggle("hidden", Boolean(state.express.singleBulk));
      wtFilesEl.innerHTML = emptyWtHtml;
      mutFilesEl.classList.remove("hidden");
      mutFilesEl.innerHTML = emptyMutHtml;
      listEl.classList.add("hidden");
      listEl.innerHTML = "";
      autoEl.classList.add("hidden");
      fqBarEl.classList.toggle("hidden", hideGenericExpressPanels);
      const splitEl = fqBarEl.querySelector(".step-param-split");
      if (splitEl) splitEl.classList.remove("hidden");
      if ($("express-dtype-row")) $("express-dtype-row").classList.remove("hidden");
      if ($("express-capture-row")) $("express-capture-row").classList.remove("hidden");
      if ($("express-fq-genomes-wrap")) $("express-fq-genomes-wrap").classList.toggle("hidden", hideStep3GenomePicker);
      if ($("express-work-drive-wrap")) $("express-work-drive-wrap").classList.remove("hidden");
      if ($("express-vcf-name-wrap")) $("express-vcf-name-wrap").classList.remove("hidden");
      if ($("express-vcf-name")) $("express-vcf-name").value = "";
      if ($("up-vcf-name")) $("up-vcf-name").value = "";
      const showEmsInit = Boolean(state.express.singleBulk && state.express.intent === "mutmap");
      if ($("express-ems-wrap")) {
        $("express-ems-wrap").classList.toggle("hidden", !showEmsInit);
        if ($("express-ems-only")) $("express-ems-only").checked = state.express.emsOnly;
      }
      renderExpressStaticGenomePills();
      sampleEl.classList.add("hidden");
      noticeEl.classList.add("hidden");
      noticeEl.innerHTML = "";
      clearBtn.classList.add("hidden");
      syncExpressSendButton();
      return;
    }

    clearBtn.classList.remove("hidden");
    const isFastq = data.input_kind === "fastq";

    // 1. 分别渲染「🟢 野生型卡槽」、「🟠 F2 突变池卡槽」和「通用合并 VCF/注释」附件胶囊
    const atts = data.attachments || [];
    const roleLabelEn = (rl) => {
      if (!isEn()) return rl;
      const map = {
        "已比对 WT BAM": "Aligned WT BAM",
        "原始测序 FASTQ": "FASTQ",
        "变异 VCF": "VCF",
        "参考基因组": "FASTA",
        "基因注释": "GFF3",
      };
      return map[rl] || (window.PhenoI18n?.translateStringToEn ? window.PhenoI18n.translateStringToEn(rl) : rl);
    };
    const formatAttName = (a) => {
      if (a.role === "bam") {
        const rb = (state.reusableBams || []).find((x) => x.path.toLowerCase() === (a.path || "").toLowerCase());
        const lbl = rb?.wt_sample || "";
        if (lbl && !["cultivar", "material", "wildtype"].includes(lbl.toLowerCase()) && !a.name.toLowerCase().includes(lbl.toLowerCase())) {
          return `${lbl} · ${a.name}`;
        }
      }
      return a.name;
    };
    const renderChip = (a) => `
      <div class="mail-att-chip role-${escapeHtml(a.role)}" title="${escapeHtml(a.path)}">
        <span class="mail-att-role">${escapeHtml(roleLabelEn(a.role_label))}</span>
        ${a.auto_matched ? `<span class="badge ok">${escapeHtml(t("自动关联", "Auto-matched"))}</span>` : ""}
        <span data-i18n-skip="1" class="mail-att-name">${escapeHtml(formatAttName(a))}</span>
        <span class="mail-att-size">${formatBytes(a.size_bytes)}</span>
        <button type="button" class="mail-att-del" data-att-path="${escapeHtml(a.path)}" title="${escapeHtml(t("移除此附件", "Remove attachment"))}">×</button>
      </div>`;

    const wtAtts = atts.filter((a) => a.group === "wt");
    const mutAtts = atts.filter((a) => a.group === "mut");
    const commonAtts = atts.filter((a) => a.group !== "wt" && a.group !== "mut");

    wtFilesEl.classList.toggle("hidden", Boolean(state.express.singleBulk));
    wtFilesEl.innerHTML = wtAtts.length ? wtAtts.map(renderChip).join("") : emptyWtHtml;
    mutFilesEl.classList.remove("hidden");
    mutFilesEl.innerHTML = mutAtts.length ? mutAtts.map(renderChip).join("") : emptyMutHtml;
    listEl.classList.toggle("hidden", !commonAtts.length);
    listEl.innerHTML = commonAtts.map(renderChip).join("");

    $("express-dropzone").querySelectorAll(".mail-att-del").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const targetPath = (btn.dataset.attPath || "").toLowerCase();
        state.express.paths = state.express.paths.filter((p) => p.toLowerCase() !== targetPath);
        state.express.wtPaths = state.express.wtPaths.filter((p) => p.toLowerCase() !== targetPath);
        state.express.mutPaths = state.express.mutPaths.filter((p) => p.toLowerCase() !== targetPath);
        await analyzeExpressAttachmentsUI();
      });
    });

    // 2. Clean / Raw Data (FASTQ) 或无亲本单混池模式专属极简控制条
    const hasManualFasta = atts.some((a) => a.role === "fasta");
    const showFqPanel = isFastq || data.input_kind === "none";
    const isSingleBulkRec = Boolean(data.single_bulk_vs_ref || data.recommendation?.single_bulk_vs_ref);
    const showEmsToggle = isSingleBulkRec && state.express.intent === "mutmap";
    if ($("express-ems-wrap")) {
      $("express-ems-wrap").classList.toggle("hidden", !showEmsToggle);
      if ($("express-ems-only")) $("express-ems-only").checked = state.express.emsOnly;
    }
    const isCompareRec = (data.recommendation?.mode || state.express.intent) === "compare";
    if ($("express-include-indel-wrap")) $("express-include-indel-wrap").classList.toggle("hidden", isCompareRec || hideGenericExpressPanels);
    if ($("express-compare-qc-hint")) $("express-compare-qc-hint").classList.toggle("hidden", !isCompareRec || isFastq || hideGenericExpressPanels);
    const step3TitleEl = document.querySelector('#step-card-params [data-step-title="params"]');
    if (step3TitleEl && !hideGenericExpressPanels) {
      step3TitleEl.textContent = (!showFqPanel || state.express.singleBulk)
        ? t("基础参数", "Basic Parameters")
        : t("参考基因组与基础参数", "Reference Genome & Basic Parameters");
    }
    const splitEl = fqBarEl.querySelector(".step-param-split");
    if (splitEl) splitEl.classList.toggle("hidden", !showFqPanel);
    if ($("express-dtype-row")) $("express-dtype-row").classList.toggle("hidden", !showFqPanel);
    if ($("express-capture-row")) $("express-capture-row").classList.toggle("hidden", !showFqPanel);
    if ($("express-exome-opts")) $("express-exome-opts").classList.toggle("hidden", !showFqPanel || state.express.captureMode !== "exome");
    if ($("express-fq-genomes-wrap")) $("express-fq-genomes-wrap").classList.toggle("hidden", hideStep3GenomePicker || !showFqPanel);
    if ($("express-work-drive-wrap")) $("express-work-drive-wrap").classList.toggle("hidden", !showFqPanel);
    if ($("express-vcf-name-wrap")) $("express-vcf-name-wrap").classList.toggle("hidden", !showFqPanel);
    fqBarEl.classList.toggle("hidden", hideGenericExpressPanels);

    const pillsEl = $("express-fq-genome-pills");
    if (pillsEl) {
      const allOpts = [];
      const seenFqG = new Set();
      const pushFqG = (g) => {
        if (g && g.id && !seenFqG.has(g.id)) {
          seenFqG.add(g.id);
          allOpts.push(g);
        }
      };
      pushFqG(data.auto_genome);
      (data.ready_genomes || []).forEach(pushFqG);
      getReadyGenomesForExpress().forEach(pushFqG);

      const dynGffAtt = atts.find((a) => a.role === "gff");
      const dynGffBadge = dynGffAtt
        ? `<span class="badge ok">✓ ${escapeHtml(t(`注释：${dynGffAtt.name}`, `GFF3: ${dynGffAtt.name}`))}</span>`
        : "";
      const actionBtnsHtml =
        dynGffBadge +
        `<button type="button" class="genome-quick-chip more" id="btn-express-fq-open-hub">＋ ${escapeHtml(t("选择/下载其他作物（玉米/小麦/拟南芥…）", "More Crops (Maize, Wheat, Arabidopsis…)"))}</button>` +
        `<button type="button" class="genome-quick-chip more" id="btn-express-fq-pick-local">📂 ${escapeHtml(t("选本机 FASTA", "Local FASTA"))}</button>` +
        `<button type="button" class="genome-quick-chip more" id="btn-express-fq-pick-gff">📂 ${escapeHtml(t("选本机 GFF3", "Local GFF3"))}</button>`;

      const activeId = state.express.selectedGenomeId || (state.express.useAutoGenome ? data.auto_genome?.id : null);
      if (hasManualFasta) {
        const mf = atts.find((a) => a.role === "fasta");
        pillsEl.innerHTML = `<span class="badge ok">✓ ${escapeHtml(t(`已使用本机参考：${mf.name}`, `Using local FASTA: ${mf.name}`))}</span>${actionBtnsHtml}`;
      } else if (allOpts.length) {
        pillsEl.innerHTML =
          allOpts
            .map((g) => {
              const active = activeId === g.id;
              return `<button type="button" class="genome-quick-chip ${active ? "ready active-fqg" : ""}" data-fqg-id="${escapeHtml(g.id)}">${active ? "✓ " : ""}${escapeHtml(g.name)}</button>`;
            })
            .join("") + actionBtnsHtml;
        pillsEl.querySelectorAll("[data-fqg-id]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            setExpressHubGenome(btn.dataset.fqgId);
            renderExpressRefAsWtPills();
            renderExpressAnalysisUI();
            if (hasAnyExpressFiles()) await analyzeExpressAttachmentsUI();
          });
        });
      } else {
        pillsEl.innerHTML = actionBtnsHtml;
      }
      const moreBtn = $("btn-express-fq-open-hub");
      if (moreBtn) moreBtn.addEventListener("click", () => openGenomeModal("express"));
      const localFqBtn = $("btn-express-fq-pick-local");
      if (localFqBtn) {
        localFqBtn.addEventListener("click", async () => {
          const fp = await pickNativeFile("fasta");
          if (!fp) return;
          setExpressLocalFasta(fp);
          renderExpressRefAsWtPills();
          await analyzeExpressAttachmentsUI();
        });
      }
      const localFqGffBtn = $("btn-express-fq-pick-gff");
      if (localFqGffBtn) {
        localFqGffBtn.addEventListener("click", async () => {
          const gp = await pickNativeFile("gff");
          if (!gp) return;
          setExpressLocalGff(gp);
          renderExpressRefAsWtPills();
          await analyzeExpressAttachmentsUI();
        });
      }
    }

    if (showFqPanel) {
      $("express-skip-fastp").checked = state.express.skipFastp;
      autoEl.classList.add("hidden");
    } else {
      const rgsVcf = [];
      const seenVcfG = new Set();
      [...(data.ready_genomes || []), ...getReadyGenomesForExpress()].forEach((g) => {
        if (g && g.id && !seenVcfG.has(g.id)) {
          seenVcfG.add(g.id);
          rgsVcf.push(g);
        }
      });
      const pickedVcfGenome =
        rgsVcf.find((g) => g.id === state.express.selectedGenomeId) ||
        (data.auto_genome && data.auto_genome.id === state.express.selectedGenomeId ? data.auto_genome : null) ||
        data.auto_genome ||
        null;
      const ag = pickedVcfGenome || data.auto_genome;
      const toggleAutoBtn = $("btn-express-toggle-autogenome");
      autoEl.classList.remove("hidden");
      if (hasManualFasta) {
        const mf = atts.find((a) => a.role === "fasta");
        $("express-autogenome-text").innerHTML = `🧬 ${escapeHtml(t("已使用您附带的本机参考基因组：", "Using your local reference FASTA: "))}<strong>${escapeHtml(mf.name)}</strong>`;
        if (toggleAutoBtn) toggleAutoBtn.classList.add("hidden");
      } else if (ag) {
        const isManualPick = Boolean(
          state.express.selectedGenomeId &&
          pickedVcfGenome &&
          (!data.auto_genome || pickedVcfGenome.id !== data.auto_genome.id)
        );
        if (toggleAutoBtn) toggleAutoBtn.classList.remove("hidden");
        if (state.express.useAutoGenome) {
          const prefixTxt = isManualPick
            ? t("🧬 已选定参考基因组与注释：", "🧬 Selected Reference Genome & GFF3: ")
            : t("✨ 已按染色体自动配对参考基因组与注释：", "✨ Auto-Matched Reference Genome & GFF3: ");
          $("express-autogenome-text").innerHTML = `${prefixTxt}<strong>${escapeHtml(ag.name)}</strong>${ag.gff_path ? t("（含 GFF3 候选基因注释与引物支持）", " (with GFF3 gene annotation & primers)") : ""}`;
          if (toggleAutoBtn) toggleAutoBtn.textContent = t("不使用自动匹配", "Disable auto-match");
        } else {
          $("express-autogenome-text").innerHTML = escapeHtml(t(`已暂停自动配对（${ag.name}）— 可切换其他作物或附带本机 FASTA`, `Auto-match paused (${ag.name}) — switch crop or attach local FASTA`));
          if (toggleAutoBtn) toggleAutoBtn.textContent = t("恢复自动配对", "Resume auto-match");
        }
      } else {
        $("express-autogenome-text").innerHTML = escapeHtml(t("未自动匹配到本机参考基因组 — 可一键选择/下载玉米、小麦、拟南芥等参考基因组，或选本机 FASTA/GFF3", "No local reference auto-matched — pick/download Maize, Wheat, Arabidopsis, or attach local FASTA/GFF3"));
        if (toggleAutoBtn) toggleAutoBtn.classList.add("hidden");
      }
    }

    // 3. 智能样本配对条（同时支持 VCF 样本列 与 FASTQ 双端样本对！）
    const rec = data.recommendation;
    const fixedControl = !!(rec?.single_bulk_vs_ref || rec?.wt_bam_path);
    const separateVcfs = rec?.compare_input_mode === "two_vcf";
    $("express-sample1").parentElement.classList.toggle("hidden", fixedControl);
    $("btn-express-swap").classList.toggle("hidden", fixedControl || separateVcfs);
    if (isFastq && data.fastq_analysis && (data.fastq_analysis.pairs || []).length >= 2 && rec) {
      sampleEl.classList.remove("hidden");
      const pairs = data.fastq_analysis.pairs;
      const optHtml = pairs
        .map((p, idx) => `<option data-i18n-skip="1" value="${idx}">${escapeHtml(p.sample)} (R1+R2)</option>`)
        .join("");
      $("express-sample1").innerHTML = optHtml;
      $("express-sample2").innerHTML = optHtml;
      $("express-sample1").value = String(state.express.sample1Index);
      $("express-sample2").value = String(state.express.sample2Index);
      $("express-s1-tag").textContent = rec.mode === "mutmap_plus" ? "野生型混池" : "野生型对照";
      $("express-s2-tag").textContent = rec.mode === "compare" ? "待测材料" : "突变体混池";
      $("express-sample-reason").textContent = rec.sample_reason || "";
    } else {
      const vi = data.vcf_inspect;
      if (vi && rec && ((vi.samples || []).length >= 2 || separateVcfs)) {
        sampleEl.classList.remove("hidden");
        const samples = vi.samples;
        const optHtml = samples.map((s, idx) => `<option data-i18n-skip="1" value="${idx}">${escapeHtml(s)}（第 ${idx + 1} 列）</option>`).join("");
        $("express-sample1").innerHTML = separateVcfs
          ? (vi.wt_samples || []).map((s,i) => `<option data-i18n-skip="1" value="${i}">${escapeHtml(s)} (${i+1})</option>`).join("")
          : optHtml;
        $("express-sample2").innerHTML = optHtml;
        $("express-sample1").value = String(state.express.sample1Index);
        $("express-sample2").value = String(state.express.sample2Index);
        $("express-s1-tag").textContent = rec.mode === "mutmap_plus" ? "野生型混池" : "野生型对照";
        $("express-s2-tag").textContent = rec.mode === "compare" ? "待测材料" : "突变体混池";
        $("express-sample-reason").textContent = rec.sample_reason || "";
      } else {
        sampleEl.classList.add("hidden");
      }
    }

    // 4. 智能提示与预警
    if (hideGenericExpressPanels) {
      noticeEl.classList.add("hidden");
      noticeEl.innerHTML = "";
      syncExpressSendButton();
      return;
    }
    const resolvedRef = resolveExpressFastqGenome();
    const hasResolvedRef = Boolean(resolvedRef && resolvedRef.ref_path);
    const allNotes = [
      ...(data.warnings || [])
        .filter((w) => {
          if (!hasResolvedRef) return true;
          const ws = String(w || "");
          return !ws.includes("以参考基因组为对照比对需要配套 FASTA") && !ws.includes("requires a reference FASTA");
        })
        .map((w) => ({ level: "warn", text: `⚠ ${w}` })),
      ...(data.notices || []).filter(n => n.topic !== "fastp_auto" || state.express.fastpOverride === null)
        .map((n) => ({ level: n.level || "info", text: n.text })),
    ];
    if (isFastq && rec && state.express.fastpOverride !== null && rec.run_fastp !== state.express.fastpOverride) {
      allNotes.unshift({level:"warn", text:state.express.skipFastp
        ? t("当前将跳过 fastp，但抽检建议清洗。请核实数据类型，必要时取消 Clean Data 勾选。", "Your selection skips fastp, but the input check suggests trimming. Verify your data type.")
        : t("已选择 Raw Data。将先运行 fastp 质控，再进行比对。", "Your selection runs fastp even though the sample check suggests direct alignment.")});
    }
    if (allNotes.length) {
      noticeEl.classList.remove("hidden");
      noticeEl.innerHTML = allNotes
        .map((n) => `<div class="mail-notice-item ${escapeHtml(n.level)}">${escapeHtml(n.text)}</div>`)
        .join("");
    } else {
      noticeEl.classList.add("hidden");
      noticeEl.innerHTML = "";
    }

    syncExpressSendButton();
  }

  function resolveExpressFastqGenome() {
    const data = state.express.analysis;
    const manualFa = (data?.attachments || []).find((a) => a.role === "fasta")?.path || null;
    const manualGff = (data?.attachments || []).find((a) => a.role === "gff")?.path || null;
    if (manualFa) return { ref_path: manualFa, gff_path: manualGff };
    const rgs = getReadyGenomesForExpress();
    const picked =
      rgs.find((g) => g.id === state.express.selectedGenomeId) ||
      (data?.auto_genome && data.auto_genome.id === state.express.selectedGenomeId ? data.auto_genome : null) ||
      data?.auto_genome ||
      null;
    return {
      ref_path: picked?.ref_path || null,
      gff_path: manualGff || picked?.gff_path || null,
    };
  }

  function renderExpressChecklist() {
    const listEl = $("express-checklist-items");
    const metaEl = $("express-checklist-meta");
    const pillEl = $("checklist-status-pill");
    const headEl = $("checklist-heading");
    if (!listEl) return;
    if (headEl) headEl.textContent = t("分析就绪清单", "Analysis Readiness");

    const bindJumpTargets = (container) => {
      if (!container) return;
      container.querySelectorAll("[data-jump]").forEach((el) => {
        const jumpFn = () => {
          const target = document.querySelector(el.dataset.jump);
          if (!target) return;
          target.scrollIntoView({ behavior: "smooth", block: "center" });
          target.classList.remove("pulse-highlight");
          void target.offsetWidth;
          target.classList.add("pulse-highlight");
        };
        el.addEventListener("click", jumpFn);
        el.addEventListener("keydown", (ev) => {
          if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); jumpFn(); }
        });
      });
    };

    const renderSections = (checkRows, metaRows) => {
      const pendingCount = checkRows.filter((r) => r.st === "pending").length;
      if (pillEl) {
        pillEl.className = `checklist-pill ${pendingCount === 0 ? "ready" : "pending"}`;
        pillEl.textContent = pendingCount === 0 ? t("✓ 准备就绪", "✓ Ready") : t(`还差 ${pendingCount} 项`, `${pendingCount} left`);
      }
      listEl.innerHTML = checkRows.map((r) => {
        const icon = r.st === "done" ? "✓" : r.st === "pending" ? "!" : "•";
        const jumpAttr = r.jump ? ` data-jump="${escapeHtml(r.jump)}" role="button" tabindex="0"` : "";
        const arrow = r.jump ? `<span class="chk-arrow" aria-hidden="true">→</span>` : "";
        return `<li class="chk-item ${r.st}"${jumpAttr}><span class="chk-icon" aria-hidden="true">${icon}</span><div class="chk-text"><span class="chk-label">${escapeHtml(r.label)}</span><span class="chk-val">${escapeHtml(r.val)}</span></div>${arrow}</li>`;
      }).join("");
      if (metaEl) {
        const rows = (metaRows || []).filter(Boolean);
        metaEl.classList.toggle("hidden", rows.length === 0);
        metaEl.innerHTML = rows.map((r) => {
          const jumpAttr = r.jump ? ` data-jump="${escapeHtml(r.jump)}" role="button" tabindex="0"` : "";
          const arrow = r.jump ? `<span class="chk-meta-arrow" aria-hidden="true">→</span>` : "";
          return `<div class="chk-meta-row"${jumpAttr}><span class="chk-meta-k">${escapeHtml(r.label)}</span><span class="chk-meta-v">${escapeHtml(r.val)}${arrow}</span></div>`;
        }).join("");
      }
      bindJumpTargets(listEl);
      bindJumpTargets(metaEl);
    };

    const e = state.express;
    if (e.intent === "transgene") {
      const tg = state.transgene;
      const readySamples = (tg.samples || []).filter((s) => s.path || (s.fastq_r1 && s.fastq_r2));
      const readyCustomSeqs = getValidTgCustomElements();
      const checkRows = [
        { st: "done", label: t("分析模式", "Analysis Mode"), val: t("转基因成分与插入位点检测", "Transgene & Insertion Audit") },
        readySamples.length > 0
          ? { st: "done", label: t("待检株系测序 (Step 2)", "Lines to Screen (Step 2)"), val: t(`已配齐 ${readySamples.length} 株`, `${readySamples.length} line(s) ready`) }
          : { st: "pending", label: t("待检株系测序 (Step 2)", "Lines to Screen (Step 2)"), val: t("请选择 FASTQ 或 BAM/SAM", "Select FASTQ or BAM/SAM"), jump: "#btn-tg-pick-multi-samples" },
        tg.refPath
          ? { st: "done", label: t("宿主参考基因组 (Step 3)", "Host Reference (Step 3)"), val: tg.refPath.split(/[\\/]/).pop() }
          : { st: "pending", label: t("宿主参考基因组 (Step 3)", "Host Reference (Step 3)"), val: t("请选择参考基因组 FASTA", "Select host reference FASTA"), jump: "#tg-ref-path" },
        tg.gffPath
          ? { st: "done", label: t("宿主基因注释 GFF3 (Step 3)", "Host GFF3 Annotation (Step 3)"), val: tg.gffPath.split(/[\\/]/).pop() }
          : { st: "pending", label: t("宿主基因注释 GFF3 (Step 3)", "Host GFF3 Annotation (Step 3)"), val: t("请选择基因注释 GFF3/GTF（必填）", "Select host GFF3/GTF (required)"), jump: "#tg-gff-path" },
      ];
      const hasWt = Boolean(tg.wtPath || (tg.wtFastqR1 && tg.wtFastqR2));
      const panelParts = [];
      if (tg.vectorPath) panelParts.push(tg.vectorPath.split(/[\\/]/).pop());
      if (readyCustomSeqs.length) panelParts.push(t(`${readyCustomSeqs.length} 条自定义序列`, `${readyCustomSeqs.length} custom seq(s)`));
      if (tg.useBuiltinTdnaPanel) panelParts.push(t("内置 46 元件库", "46-element panel"));
      const metaRows = [
        {
          label: t("野生型对照 (可选)", "WT Control (Opt)"),
          val: hasWt
            ? (tg.wtPath ? tg.wtPath.split(/[\\/]/).pop() : `${tg.wtFastqR1.split(/[\\/]/).pop()} + R2`)
            : t("未选 · 可直接提交", "None · optional"),
          jump: "#tg-wt-slot",
        },
        {
          label: t("外源载体与元件 (Step 4)", "Vectors & Elements (Step 4)"),
          val: panelParts.length ? panelParts.join(" + ") : t("未启用外源参考", "None selected"),
          jump: "#tg-panel-section",
        },
      ];
      renderSections(checkRows, metaRows);
      return;
    }
    if (e.intent === "compare" && e.genomeCompare) {
      const ga = e.genomeA;
      const gb = e.genomeB;
      const same = Boolean(ga && gb && ga.fasta_path && gb.fasta_path && ga.fasta_path.toLowerCase() === gb.fasta_path.toLowerCase());
      const checkRows = [
        { st: "done", label: t("分析模式", "Analysis Mode"), val: t("双基因组组装差异比对", "Two-Genome Assembly Comparison") },
        ga
          ? { st: "done", label: t("基准品种 A", "Reference A"), val: ga.name }
          : { st: "pending", label: t("基准品种 A", "Reference A"), val: t("请选择或上传基因组 A", "Select or upload Genome A"), jump: "#express-ga-slot" },
        gb && !same
          ? { st: "done", label: t("对比品种 B", "Query B"), val: gb.name }
          : { st: "pending", label: t("对比品种 B", "Query B"), val: same ? t("不能与基准品种 A 相同", "Must differ from Genome A") : t("请选择或上传基因组 B", "Select or upload Genome B"), jump: "#express-gb-slot" },
        e.genomeAGff
          ? { st: "done", label: t("基因注释 GFF3", "GFF3 Annotation"), val: e.genomeAGff.split(/[\\/]/).pop() }
          : { st: "pending", label: t("基因注释 GFF3", "GFF3 Annotation"), val: t("请补充基准品种 A 的 GFF3/GTF（必填）", "Select Genome A GFF3/GTF (required)"), jump: "#express-genome-params-bar" },
      ];
      const metaRows = [
        { label: t("分歧度与引擎", "Preset & Engine"), val: `${e.genomePreset || "asm5"} · ${e.genomeEngine || "auto"}` },
      ];
      renderSections(checkRows, metaRows);
      return;
    }
    const data = e.analysis;
    const rec = data?.recommendation;
    const isCompare = e.intent === "compare" || rec?.mode === "compare";
    const isSingle = Boolean(e.singleBulk || rec?.single_bulk_vs_ref);
    const isPlus = Boolean(e.isPlus || rec?.mode === "mutmap_plus") && !isCompare;

    const modeName = isCompare
      ? (isSingle ? t("基因编辑与材料变异检测 (直比参考)", "Gene Editing & Line Diff (vs. Ref)") : t("基因编辑与材料变异检测", "Gene Editing & Line Variant Diff"))
      : isSingle
        ? t("无亲本单混池 (vs 参考)", "Single Bulk vs. Ref")
        : isPlus
          ? t("双混池 MutMap+ (ΔSNP-index)", "MutMap+ (ΔSNP-index)")
          : t("标准 MutMap (SNP-index)", "Standard MutMap (SNP-index)");

    const atts = data?.attachments || [];
    const wtAtts = atts.filter((a) => a.group === "wt");
    const mutAtts = atts.filter((a) => a.group === "mut");
    const vcfAtts = atts.filter((a) => a.role === "vcf");
    const isVcf = data?.input_kind === "vcf" || (vcfAtts.length > 0 && data?.input_kind !== "fastq");
    const isReuseBam = Boolean(rec?.wt_bam_path) || wtAtts.some((a) => a.role === "bam");

    // 1. 野生型对照状态
    let wtItem;
    if (isSingle) {
      wtItem = { st: "done", label: t("野生型对照", "Control"), val: t("参考基因组作虚拟对照", "Reference as virtual WT") };
    } else if (isVcf) {
      const s1Name = $("express-sample1")?.options?.[$("express-sample1")?.selectedIndex]?.textContent || t("已识别对照列", "VCF WT column");
      wtItem = { st: "done", label: t("野生型对照", "Control"), val: s1Name };
    } else if (wtAtts.length) {
      const sz = formatBytes(wtAtts.reduce((s, a) => s + (a.size_bytes || 0), 0));
      wtItem = {
        st: "done",
        label: t("野生型对照", "Control"),
        val: isReuseBam ? t(`复用 WT BAM (${sz})`, `Reused WT BAM (${sz})`) : t(`已选 ${wtAtts.length} 个文件 (${sz})`, `${wtAtts.length} file(s) (${sz})`),
      };
    } else {
      wtItem = { st: "pending", label: t("野生型对照", "Control"), val: t("待选择野生型文件", "Select WT files"), jump: "#express-wt-slot" };
    }

    // 2. 突变池 / 待测材料状态
    let mutItem;
    if (isVcf) {
      const s2Name = $("express-sample2")?.options?.[$("express-sample2")?.selectedIndex]?.textContent || vcfAtts[0]?.name || "VCF";
      mutItem = { st: "done", label: isCompare ? t("待测材料", "Target") : t("F2 突变池", "Mutant Bulk"), val: s2Name };
    } else if (mutAtts.length) {
      const sz = formatBytes(mutAtts.reduce((s, a) => s + (a.size_bytes || 0), 0));
      mutItem = {
        st: "done",
        label: isCompare ? t("待测材料", "Target") : t("F2 突变池", "Mutant Bulk"),
        val: t(`已选 ${mutAtts.length} 个文件 (${sz})`, `${mutAtts.length} file(s) (${sz})`),
      };
    } else {
      mutItem = {
        st: "pending",
        label: isCompare ? t("待测材料", "Target") : t("F2 突变池", "Mutant Bulk"),
        val: t("待选择突变池/待测文件", "Select bulk/target files"),
        jump: "#express-mut-slot",
      };
    }

    // 3. 参考基因组 FASTA + 基因注释 GFF3（缺一不可；仅内置水稻表型示范 VCF 免填）
    const gSel = resolveExpressFastqGenome();
    const manualFa = atts.find((a) => a.role === "fasta");
    const manualGff = atts.find((a) => a.role === "gff");
    const readyGenomes = getReadyGenomesForExpress();
    const isRiceDemoVcf = Boolean(isVcf && (rec?.vcf_path || "").toLowerCase().endsWith("demo_rice_cloned_pheno.vcf.gz"));
    let genomeName = "";
    let genomeOk = false;
    let gffName = "";
    let gffOk = false;
    if (isVcf) {
      const vcfAnn = data && rec ? expressVcfAnnotation(data, rec) : { finalRef: null, finalGff: null };
      const pickedVcfG = readyGenomes.find((g) => g.id === e.selectedGenomeId)
        || (data?.auto_genome && data.auto_genome.id === e.selectedGenomeId ? data.auto_genome : null)
        || (e.useAutoGenome ? data?.auto_genome : null);
      genomeOk = Boolean(vcfAnn.finalRef);
      genomeName = manualFa ? manualFa.name : (pickedVcfG?.name || (vcfAnn.finalRef ? vcfAnn.finalRef.split(/[\\/]/).pop() : ""));
      gffOk = Boolean(vcfAnn.finalGff);
      gffName = manualGff ? manualGff.name : (vcfAnn.finalGff ? vcfAnn.finalGff.split(/[\\/]/).pop() : "");
    } else {
      const pickedG = readyGenomes.find((g) => g.id === e.selectedGenomeId)
        || (data?.auto_genome && data.auto_genome.id === e.selectedGenomeId ? data.auto_genome : null)
        || data?.auto_genome
        || null;
      genomeName = manualFa ? manualFa.name : (pickedG?.name || "");
      genomeOk = Boolean(gSel.ref_path || manualFa || pickedG?.ref_path);
      gffOk = Boolean(gSel.gff_path || manualGff);
      gffName = manualGff ? manualGff.name : (gSel.gff_path ? gSel.gff_path.split(/[\\/]/).pop() : "");
    }
    const refJump = isVcf ? "#express-autogenome-bar" : (isSingle ? "#express-ref-as-wt" : "#step-card-params");
    const genomeItem = genomeOk
      ? { st: "done", label: t("参考基因组 FASTA", "Reference FASTA"), val: genomeName || t("已自动匹配", "Auto-matched") }
      : isRiceDemoVcf
        ? { st: "done", label: t("参考基因组 FASTA", "Reference FASTA"), val: t("内置示范已预注释", "Pre-annotated demo") }
        : { st: "pending", label: t("参考基因组 FASTA", "Reference FASTA"), val: t("请选择配套参考基因组 FASTA（必填）", "Select reference FASTA (required)"), jump: refJump };
    const gffItem = gffOk
      ? { st: "done", label: t("基因注释 GFF3", "GFF3 Annotation"), val: gffName || t("已关联 GFF3", "GFF3 linked") }
      : isRiceDemoVcf
        ? { st: "done", label: t("基因注释 GFF3", "GFF3 Annotation"), val: t("内置示范已预注释", "Pre-annotated demo") }
        : { st: "pending", label: t("基因注释 GFF3", "GFF3 Annotation"), val: t("缺少 GFF3/GTF 注释（必填）", "Missing GFF3/GTF annotation (required)"), jump: refJump };

    // 4. 预处理与混池株数
    const capTag = !isVcf && e.captureMode === "exome"
      ? ` · ${t("外显子捕获", "Exome")}${e.targetBedPath ? " (BED)" : " (GFF3 ±200bp)"}${e.skipMarkdup ? ` · ${t("免去重", "No markdup")}` : ""}`
      : "";
    const prepVal = isVcf
      ? t("直接分析 VCF · 跳过比对", "Direct VCF · skips alignment")
      : (e.skipFastp ? t("Clean Data 直连", "Clean Data Direct") : t("Raw Data 自动清洗", "Raw Data + fastp")) +
        capTag +
        (!isCompare ? ` · ${t("株数", "n")}=${$("express-n-bulk")?.value || 20}` : "");

    // 5. 工作盘与硬件
    const curDrv = state.selectedWorkDrive && state.selectedWorkDrive !== "auto"
      ? state.selectedWorkDrive
      : (state.autoDefaultDrive || "auto");
    const drvObj = (state.workDrives || []).find((d) => d.drive === curDrv);
    const drvDesc = drvObj
      ? `${drvObj.drive} (${drvObj.storage_tag ? t(drvObj.storage_tag, drvObj.storage_tag_en || drvObj.storage_tag) + " · " : ""}${t("剩", "free")} ${drvObj.free_gb} GB)`
      : (curDrv === "auto" ? t("自动优选高速盘", "Auto fast drive") : curDrv);
    const ramTotal = state.hardware?.ram?.total_gb ?? state.hardware?.ram_total_gb;
    const ramGb = ramTotal ? `${Math.round(ramTotal)} GB RAM` : "";
    const hwVal = ramGb ? `${drvDesc} · ${ramGb}` : drvDesc;

    // 6. 预计耗时
    let etaVal = t("选入文件后估算", "After adding files");
    if (isVcf) etaVal = t("约 1–2 分钟", "~1–2 min");
    else if (isReuseBam || isSingle) etaVal = t("约 25–45 分钟", "~25–45 min");
    else if (mutAtts.length && wtAtts.length) etaVal = t("约 50–80 分钟", "~50–80 min");

    const checkRows = [
      { st: "done", label: t("分析模式", "Analysis Mode"), val: modeName },
      wtItem,
      mutItem,
      genomeItem,
      gffItem,
    ];
    const validEdTargets = getValidExpressEditingTargets();
    const metaRows = [
      { label: t("预处理", "Prep"), val: prepVal },
      { label: t("工作盘", "Scratch"), val: hwVal },
      { label: t("预计耗时", "Est. Time"), val: etaVal },
      isCompare
        ? {
            label: t("基因编辑靶点 (Step 4)", "Editing Targets (Step 4)"),
            val: validEdTargets.length
              ? t(`已添加 ${validEdTargets.length} 个靶点`, `${validEdTargets.length} target(s) configured`)
              : t("未设置 · 可选", "None · optional"),
            jump: "#step-card-compare-targets",
          }
        : null,
    ];
    renderSections(checkRows, metaRows);
  }

  function syncExpressSendButton() {
    const btn = $("btn-express-send");
    const txt = $("btn-express-send-text");
    const sub = $("express-send-substatus");
    const setupWslBtn = $("btn-express-setup-wsl");
    const data = state.express.analysis;
    const rec = data?.recommendation;
    renderExpressChecklist();

    setupWslBtn.classList.add("hidden");
    const setSub = (msg, isReady = false) => {
      if (!sub) return;
      sub.textContent = msg;
      sub.classList.toggle("hidden", !msg);
      sub.classList.toggle("ready", Boolean(isReady));
    };

    const e = state.express;
    $("btn-express-clear").disabled = e.uploading || e.sending;
    $("btn-express-go-pro").disabled = e.uploading || e.sending || e.checking;
    if (e.intent === "transgene") {
      const tg = state.transgene;
      const readySamples = (tg.samples || []).filter((s) => s.path || (s.fastq_r1 && s.fastq_r2));
      const readyCustomSeqs = getValidTgCustomElements();
      $("btn-express-clear").classList.add("hidden");
      if (e.sending || tg.submitting) {
        btn.disabled = true;
        txt.textContent = t("正在提交转基因检测…", "Submitting transgene audit…");
        setSub(t("请稍候", "Please wait"));
        return;
      }
      if (!readySamples.length) {
        btn.disabled = true;
        txt.textContent = t("请选择待检株系数据 →", "Add line FASTQ / BAM files →");
        setSub(t("在 Step 2 中选择双端 FASTQ 自动配对或 BAM/SAM", "Select paired-end FASTQ or BAM/SAM in Step 2"), false);
        return;
      }
      if (!tg.refPath) {
        btn.disabled = true;
        txt.textContent = t("请选择宿主参考基因组 →", "Select host reference FASTA →");
        setSub(t("在 Step 3 中点选基因组库物种，或选择本机参考基因组 .fa/.fasta(.gz)", "Pick a species from Genome Hub or select a local FASTA in Step 3"), false);
        return;
      }
      if (!tg.gffPath) {
        btn.disabled = true;
        txt.textContent = t("请补充宿主 GFF3 注释 →", "Select host GFF3 annotation →");
        setSub(t("参考基因组与基因注释缺一不可：请在 Step 3 选择 .gff3/.gtf 或点选含完整注释的物种", "Both FASTA and GFF3/GTF are required: select a .gff3/.gtf in Step 3"), false);
        return;
      }
      if (!tg.vectorPath && !readyCustomSeqs.length && !tg.useBuiltinTdnaPanel) {
        btn.disabled = true;
        txt.textContent = t("请启用元件库或添加载体 →", "Enable panel or add vector →");
        setSub(t("在 Step 4 中启用内置 46 元件库、上传载体或添加自定义序列", "Enable built-in panel, pick a vector, or add custom sequences in Step 4"), false);
        return;
      }
      const tgNeedsFq = transgeneNeedsFastq(tg);
      const tgNeedsBam = transgeneNeedsBam(tg);
      const tgEnv = state.upstreamEnv;
      const tgSetupBtn = $("btn-express-setup-wsl");
      if (tgNeedsFq || tgNeedsBam) {
        const tgTools = tgEnv?.tools || {};
        const tgOk = tgEnv && (tgEnv.is_windows === false || tgEnv.wsl_ready)
          && Boolean(tgTools.samtools)
          && (!tgNeedsFq || (Boolean(tgTools.minibwa || tgTools.bwa || tgTools["bwa-mem2"]) && (tg.dataType !== "raw" || Boolean(tgTools.fastp))));
        if (tgSetupBtn) tgSetupBtn.classList.toggle("hidden", Boolean(tgOk));
        if (!tgOk) {
          btn.disabled = false;
          txt.textContent = t("✨ 配置环境并运行转基因检测 →", "✨ Setup Tools & Run Transgene Audit →");
          setSub(t("转基因 FASTQ/BAM 分析需先就绪 samtools / bwa（点击将自动配置）", "Transgene FASTQ/BAM requires samtools / bwa (click to configure)"), false);
          return;
        }
      } else if (tgSetupBtn) {
        tgSetupBtn.classList.add("hidden");
      }
      btn.disabled = false;
      txt.textContent = t(`🧬 开始转基因与 T-DNA 检测 (${readySamples.length} 株) →`, `🧬 Run Transgene & T-DNA Audit (${readySamples.length} lines) →`);
      setSub(t("外源片段比对 · 元件残留注释 · 植物基因组插入位点定位", "Exogenous alignment · Element annotation · Insertion-site mapping"), true);
      return;
    }
    if (e.intent === "compare" && e.genomeCompare) {
      $("btn-express-clear").classList.toggle("hidden", !e.genomeA && !e.genomeB && !e.genomeAGff);
      if (e.sending || e.uploading) {
        btn.disabled = true;
        txt.textContent = e.sending ? t("正在启动双基因组比对…", "Starting alignment…") : t("正在上传基因组…", "Uploading genome…");
        setSub(t("请稍候", "Please wait"));
        return;
      }
      if (!e.genomeA || !e.genomeB) {
        btn.disabled = true;
        txt.textContent = t("请选齐两个品种基因组 →", "Select both genomes →");
        setSub(t("在上方分别选择基准品种 A 与对比品种 B 的 FASTA", "Pick Reference A and Query B FASTA above"), false);
        return;
      }
      if (e.genomeA.fasta_path.toLowerCase() === e.genomeB.fasta_path.toLowerCase()) {
        btn.disabled = true;
        txt.textContent = t("两个基因组不能相同", "Genomes must differ");
        setSub(t("请为对比品种 B 选择不同的组装基因组", "Select a different assembly for Query B"), false);
        return;
      }
      if (!e.genomeAGff) {
        btn.disabled = true;
        txt.textContent = t("请补充基准基因组 GFF3 注释 →", "Select Genome A GFF3 annotation →");
        setSub(t("参考基因组与基因注释缺一不可：请在 Step 3 为基准品种 A 选择 GFF3/GTF 文件", "Both FASTA and GFF3/GTF are required: pick a GFF3/GTF in Step 3"), false);
        return;
      }
      btn.disabled = false;
      txt.textContent = t("🧬 开始双基因组序列对比 →", "🧬 Compare Two Genomes →");
      setSub(t("全基因组共线性比对 → 检出 SNP/InDel/SV → 基因与表型关联", "Synteny alignment → SNPs/InDels/SVs → Gene & phenotype annotation"), true);
      return;
    }
    if (e.sending || e.checking || e.uploading || e.demoBusy) {
      btn.disabled = true;
      txt.textContent = e.sending ? t("正在提交…", "Starting…") : e.uploading ? t("正在复制…", "Copying…") : t("正在识别文件…", "Checking inputs…");
      setSub(t("请稍候", "Please wait"));
      return;
    }
    if (rec && rec.mode !== "compare" && (!$("express-n-bulk").checkValidity() ||
        (rec.mode === "mutmap_plus" && !$("express-n-wt-bulk").checkValidity()))) {
      btn.disabled = true;
      txt.textContent = t("请核对混池株数", "Check bulk sizes");
      setSub(t("每个池请输入 1 至 5000 的整数", "Use 1–5000 individuals per bulk"));
      return;
    }
    if (!data || !rec) {
      btn.disabled = true;
      txt.textContent = t("请先添加测序文件", "Add input files first");
      setSub("", false);
      return;
    }

    if (data.input_kind === "fastq") {
      const pairs = data.fastq_analysis?.pairs || [];
      const isReuseBam = Boolean(rec.wt_bam_path);
      const isSingleBulk = Boolean(rec.single_bulk_vs_ref);
      const gSel = resolveExpressFastqGenome();
      if (!isReuseBam && !isSingleBulk && (pairs.length < 2 || state.express.sample1Index === state.express.sample2Index)) {
        btn.disabled = true;
        txt.textContent = t("一键启动全自动分析 →", "Run analysis →");
        setSub(t("请配齐 2 组双端样本（野生型 + 突变体）", "Select both paired-end samples (WT + Mutant Bulk)"), false);
        return;
      }
      if ((isReuseBam || isSingleBulk) && pairs.length < 1) {
        btn.disabled = true;
        txt.textContent = t("还差突变池/待测文件", "Missing bulk/target files");
        setSub(
          rec.mode === "compare"
            ? t("请在右侧卡槽 2 选入待测材料 / 突变体 R1+R2", "Select Target / Mutant R1+R2 in Slot 2")
            : t("请在右侧卡槽 2 选入 F2 突变池 R1+R2", "Select F₂ mutant bulk R1+R2 in Slot 2"),
          false
        );
        return;
      }
      if (!gSel.ref_path || !gSel.gff_path) {
        btn.disabled = true;
        txt.textContent = !gSel.ref_path
          ? t("请先选择参考基因组 FASTA →", "Select reference FASTA →")
          : t("请补充配套 GFF3 基因注释 →", "Select GFF3 gene annotation →");
        setSub(
          !gSel.ref_path
            ? t("参考基因组与基因注释缺一不可：请在基因组库选用或点击「选本机 FASTA」", "Both FASTA and GFF3 are required: pick from Genome Hub or Local FASTA")
            : t("参考基因组与基因注释缺一不可：请点击「选本机 GFF3」或在基因组库选用含注释物种", "Both FASTA and GFF3 are required: click Local GFF3 or pick a full Hub genome"),
          false
        );
        return;
      }
      const wslReady = Boolean(!state.upstreamSetupStarting && state.upstreamSetupStatus?.state !== "running" && !state.upstreamEnvLoading && !state.upstreamEnvError && state.upstreamEnv?.can_run_wsl && (state.express.skipFastp || state.upstreamEnv.tools?.fastp));
      if (!wslReady) {
        const isWinEnv = state.upstreamEnv?.is_windows !== false;
        if (state.upstreamSetupStarting || state.upstreamSetupStatus?.state === "running") {
          btn.disabled = true;
          txt.textContent = isWinEnv
            ? t("正在自动配置本机 WSL2 环境…", "Automatically configuring WSL2…")
            : t("正在自动配置本机生信环境…", "Automatically configuring local bioinformatics tools…");
          setSub(t("配置完成后自动检测并解锁；VCF 分析不受影响。", "FASTQ unlocks after verification; VCF analysis remains available."), false);
          return;
        }
        // Keep the main action clickable. It will retry the probe or start/resume
        // environment setup instead of silently leaving a disabled analysis button.
        btn.disabled = false;
        if (state.upstreamEnvLoading || (state.upstreamEnv === null && !state.upstreamEnvError)) {
          txt.textContent = isWinEnv
            ? t("检测 WSL2 环境并继续 →", "Check WSL2 and continue →")
            : t("检测本机生信环境并继续 →", "Check local tools and continue →");
          setSub(t("点击后等待检测；若缺少工具，将自动启动配置。", "Click to finish the check; missing tools will trigger setup."), false);
        } else if (state.upstreamEnvError) {
          txt.textContent = t("重新检测并配置环境 →", "Retry environment check and setup →");
          setSub(t("点击后重新检测；若仍未就绪，将启动安全配置。", "Recheck first; if still unavailable, safe setup will start."), false);
        } else {
          txt.textContent = t("配置本机环境后继续分析 →", "Set up local tools and continue →");
          setSub(t("首次 FASTQ 分析需要 WSL2；点击此按钮即可配置。", "First FASTQ run needs WSL2; click to configure it."), false);
        }
        setupWslBtn.classList.remove("hidden");
        return;
      }
      btn.disabled = false;
      const tag = (state.express.skipFastp ? "Clean Data" : ($("express-keep-clean").checked
        ? t("Raw Data · 保留清洗文件", "Raw Data · keep cleaned files") : t("Raw Data · 流式质控优先", "Raw Data · streaming QC preferred"))) + " · " + expressAligner();
      const mLbl = rec.mode === "mutmap_plus" ? "MutMap+" : rec.mode === "compare" ? t("材料对比", "Compare") : "MutMap";
      if (isReuseBam) {
        txt.textContent = t("⚡ 启动极速分析（复用 WT BAM）→", "⚡ Launch Fast Analysis (Reuse WT BAM) →");
        setSub(t("已跳过 WT 比对", "Skips WT alignment"), true);
      } else if (isSingleBulk && rec.mode === "compare") {
        txt.textContent = t("🧬 启动单材料 vs 参考基因组对比 →", "🧬 Launch Target vs. Reference Comparison →");
        setSub(t("待测材料 vs 所选参考基因组（支持多作物）· 输出全基因组差异位点、突变基因与克隆表型", "Target vs. Selected Reference Genome · Full variants, mutated genes & associated traits"), true);
      } else if (isSingleBulk) {
        txt.textContent = t("🧪 启动无亲本单混池分析 →", "🧪 Launch Single-Bulk Analysis →");
        setSub(state.express.emsOnly ? t("仅保留 EMS 转换", "Only EMS transitions") : t("已关闭 EMS 过滤", "EMS filter off"), true);
      } else {
        txt.textContent = t(`一键启动全自动分析 (${mLbl}) →`, `Run analysis (${mLbl}) →`);
        setSub(t(`已就绪：${tag} → VCF → ${mLbl} 定位克隆`, `Ready: ${tag} → VCF → ${mLbl}`), true);
      }
      return;
    }

    const isRiceDemoVcfBtn = Boolean((rec.vcf_path || "").toLowerCase().endsWith("demo_rice_cloned_pheno.vcf.gz"));
    const vcfAnnBtn = expressVcfAnnotation(data, rec);
    if (!isRiceDemoVcfBtn && (!vcfAnnBtn.finalRef || !vcfAnnBtn.finalGff)) {
      btn.disabled = true;
      txt.textContent = !vcfAnnBtn.finalRef
        ? t("请先选择参考基因组 FASTA →", "Select reference FASTA →")
        : t("请补充配套 GFF3 基因注释 →", "Select GFF3 gene annotation →");
      setSub(
        !vcfAnnBtn.finalRef
          ? t("参考基因组与基因注释缺一不可：请从基因组库选用或点击「选本机 FASTA」", "Both FASTA and GFF3 are required: pick from Genome Hub or Local FASTA")
          : t("参考基因组与基因注释缺一不可：请点击「选本机 GFF3」或选用含完整注释的参考基因组", "Both FASTA and GFF3 are required: click Local GFF3 or select a complete Hub genome"),
        false
      );
      return;
    }
    if (!data.ready) {
      btn.disabled = true;
      txt.textContent = t("一键启动全自动分析 →", "Run analysis →");
      setSub(t("请检查上方附件提示", "Check attachment notice above"), false);
      return;
    }
    const isSingleBulkVcf = Boolean(rec.single_bulk_vs_ref);
    const needTwoCols = !isSingleBulkVcf && (rec.mode !== "compare" || rec.compare_input_mode === "joint_vcf");
    if (needTwoCols && (data.vcf_inspect?.n_samples || 0) >= 2 && state.express.sample1Index === state.express.sample2Index) {
      btn.disabled = true;
      txt.textContent = t("一键启动全自动分析 →", "Run analysis →");
      setSub(t("野生型与突变体不能选同一列", "WT & Mutant cannot use the same VCF column"), false);
      return;
    }
    btn.disabled = false;
    const modeTitle =
      isSingleBulkVcf && rec.mode === "compare"
        ? t("🧬 启动单材料 vs 参考基因组对比 →", "🧬 Launch Target vs. Reference Comparison →")
        : isSingleBulkVcf
          ? t("🧪 启动无亲本单混池 MutMap →", "🧪 Launch Single-Bulk MutMap →")
          : rec.mode === "mutmap_plus"
            ? t("一键启动 MutMap+ 定位 →", "Launch MutMap+ Analysis →")
            : rec.mode === "compare"
              ? t("一键启动材料变异对比 →", "Launch Variant Comparison →")
              : t("启动 MutMap 分析 →", "Launch One-Click MutMap →");
    txt.textContent = modeTitle;
    setSub(t("已就绪 · 启动前请核对样本分组和参数", "Ready · Verify sample assignments and settings"), true);
  }

  async function sendExpressJob() {
    const e = state.express;
    if (e.sending || e.checking || e.uploading || e.demoBusy) return;
    if (e.intent === "transgene") {
      await submitTransgeneJob();
      return;
    }
    syncExpressSendButton();
    if ($("btn-express-send").disabled) return;

    // A FASTQ click is also an actionable route into setup. This avoids a dead
    // disabled button when WSL is absent or its first probe timed out.
    if (e.analysis?.input_kind === "fastq") {
      if (state.upstreamSetupStarting || state.upstreamSetupStatus?.state === "running") {
        toast(t("本机环境正在配置，请稍候。VCF 分析仍可使用。", "Local tools are being configured. VCF analysis remains available."), "info");
        return;
      }
      let env = state.upstreamEnv;
      if (state.upstreamEnvLoading || state.upstreamEnvError || !env) {
        env = await loadUpstreamEnv(true, true);
      }
      const needFastp = !e.skipFastp;
      const ready = Boolean(env?.can_run_wsl && (!needFastp || env.tools?.fastp));
      if (!ready) {
        await startWslAutoSetup(false);
        return;
      }
    }

    e.sending = true;
    syncExpressSendButton();
    try { await submitExpressJob(); }
    finally { e.sending = false; syncExpressSendButton(); }
  }

  function manualReferenceSelected(data) {
    return (data.attachments || []).some(a => a.role === "fasta");
  }

  function expressVcfAnnotation(data, rec) {
    const manualFa = (data.attachments || []).find((a) => a.role === "fasta")?.path || null;
    const manualGff = (data.attachments || []).find((a) => a.role === "gff")?.path || null;
    const useAuto = state.express.useAutoGenome;
    const rgsSend = getReadyGenomesForExpress();
    const pickedSendGenome =
      rgsSend.find((g) => g.id === state.express.selectedGenomeId) ||
      (data.auto_genome && data.auto_genome.id === state.express.selectedGenomeId ? data.auto_genome : null) ||
      null;
    const finalRef = manualFa || (useAuto ? (pickedSendGenome?.ref_path || rec.ref_path || null) : null);
    const finalGff = manualGff || (manualFa || !useAuto ? null : (pickedSendGenome ? pickedSendGenome.gff_path : rec.gff_path) || null);
    return {finalRef, finalGff: finalRef ? finalGff : null};
  }

  async function submitExpressJob() {
    if (state.express.intent === "compare" && state.express.genomeCompare) {
      const e = state.express;
      if (!e.genomeA?.fasta_path || !e.genomeB?.fasta_path) {
        toast(t("请先选择基准品种 A 和对比品种 B 的组装基因组 FASTA", "Select both Genome A and Genome B FASTA files first"), "error");
        return;
      }
      if (!e.genomeAGff) {
        toast(t("请补充基准品种 A 的基因注释 GFF3/GTF 文件（参考基因组与基因注释缺一不可）", "Select Genome A GFF3/GTF annotation first (both FASTA and GFF3 are required)"), "error");
        return;
      }
      const s1Name = ($("express-ga-name")?.value || "").trim() || e.genomeA.name || "Ref_A";
      const s2Name = ($("express-gb-name")?.value || "").trim() || e.genomeB.name || "Query_B";
      const payload = {
        name: t(`双基因组对比 - ${s2Name} vs ${s1Name}`, `Two-Genome Compare - ${s2Name} vs ${s1Name}`),
        vcf_path: "",
        mode: "compare",
        compare_input_mode: "two_genomes",
        ref_genome_path: e.genomeA.fasta_path,
        query_genome_path: e.genomeB.fasta_path,
        ref_path: e.genomeA.fasta_path,
        gff_path: e.genomeAGff || null,
        sample1_index: 0,
        sample2_index: 1,
        sample1_name: s1Name,
        sample2_name: s2Name,
        genome_align_preset: e.genomePreset || "asm5",
        genome_max_indel_len: Number(e.genomeMaxIndel || 1000),
        genome_min_mapq: Number(e.genomeMinMapq ?? 20),
        genome_engine: e.genomeEngine || "auto",
        compare_min_depth: 0,
        compare_min_qual: 0,
        compare_min_alt_af: 0.0,
        compare_zygosity: "all",
        compare_diff_scope: "target_mutations",
        include_indel: true,
        multi_method: false,
        html_report: true,
        out_format: "png",
        dpi: 300,
      };
      $("btn-express-send-text").textContent = t("正在启动双基因组比对…", "Starting two-genome comparison…");
      try {
        const res = await apiFetch("/api/jobs", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        resetExpressDraft({ silent: true });
        await refreshJobList();
        toastJobSubmitted(res.job, t("已启动双基因组序列差异对比！", "Two-genome comparison started!"));
        await selectJob(res.job.id, true);
      } catch (err) {
        toast(err.message, "error");
      } finally {
        syncExpressSendButton();
      }
      return;
    }

    const data = state.express.analysis;
    const rec = data?.recommendation;
    if (!data || !rec) {
      toast("请先添加有效的 VCF 或双端 FASTQ 附件", "error");
      return;
    }

    if (!validBulkSizes("express", rec.mode)) return;
    const btn = $("btn-express-send");
    btn.disabled = true;

    // 分支 A：Clean Data / Raw Data (FASTQ) → 本机 WSL2 自动比对出 VCF → 无缝直出 MutMap 最终结果！（支持复用 WT BAM 与无亲本单混池）
    if (data.input_kind === "fastq") {
      const pairs = data.fastq_analysis?.pairs || [];
      const isReuseBam = Boolean(rec.wt_bam_path);
      const isSingleBulk = Boolean(rec.single_bulk_vs_ref);
      const p1 = isReuseBam || isSingleBulk ? null : pairs[state.express.sample1Index];
      const p2 = isReuseBam || isSingleBulk ? (pairs[state.express.sample2Index] || pairs[0]) : pairs[state.express.sample2Index];
      const gSel = resolveExpressFastqGenome();
      if ((!isReuseBam && !isSingleBulk && !p1) || !p2 || !gSel.ref_path || !gSel.gff_path) {
        toast(
          !gSel.ref_path || !gSel.gff_path
            ? t("参考基因组 FASTA 与基因注释 GFF3/GTF 缺一不可，请补齐后再启动分析", "Both Reference FASTA and GFF3/GTF annotation are required before starting")
            : t("请确认已配齐双端 FASTQ 文件", "Please ensure paired-end FASTQ files are selected"),
          "error"
        );
        syncExpressSendButton();
        return;
      }
      $("btn-express-send-text").textContent = t("正在启动 FASTQ → VCF → MutMap 全自动分析…", "Starting end-to-end FASTQ → VCF → MutMap…");
      try {
        const res = await apiFetch("/api/upstream/run-wsl", {
          method: "POST",
          body: JSON.stringify({
            name: (rec.name || "").replace(/_(CleanData|RawData)_(?=MutMap\+?$|材料对比$)/,
              state.express.skipFastp ? "_CleanData_" : "_RawData_"),
            data_type: state.express.skipFastp ? "clean" : "raw",
            mode: rec.mode,
            ref_path: gSel.ref_path,
            gff_path: gSel.gff_path || null,
            sample1_r1: p1 ? p1.r1 : "",
            sample1_r2: p1 ? p1.r2 : "",
            wt_bam_path: isReuseBam ? rec.wt_bam_path : null,
            single_bulk_vs_ref: isSingleBulk,
            ems_only: isSingleBulk && rec.mode === "mutmap" ? Boolean(state.express.emsOnly) : false,
            sample2_r1: p2.r1,
            sample2_r2: p2.r2,
            run_fastp: !state.express.skipFastp,
            aligner: expressAligner(),
            keep_clean_fastq: !state.express.skipFastp && $("express-keep-clean").checked,
            capture_mode: state.express.captureMode === "exome" ? "exome" : "wgs",
            target_bed_path: state.express.captureMode === "exome" ? (state.express.targetBedPath || null) : null,
            target_padding: 200,
            skip_markdup: state.express.captureMode === "exome" ? Boolean(state.express.skipMarkdup) : false,
            parallel_samples: $("up-parallel").checked,
            threads: 0,
            sort_mem: "auto",
            target_env: "wsl",
            conda_env: "mutmap",
            work_drive: state.selectedWorkDrive && state.selectedWorkDrive !== "auto" ? state.selectedWorkDrive : null,
            vcf_name: ($("express-vcf-name")?.value || "").trim() || null,
            n_bulk: rec.mode === "compare" ? 20 : Number($("express-n-bulk").value),
            n_wt_bulk: rec.mode === "mutmap_plus" ? Number($("express-n-wt-bulk").value) : null,
            include_indel: rec.mode === "compare" ? true : Boolean($("express-include-indel")?.checked),
            editing_targets: rec.mode === "compare" ? getValidExpressEditingTargets() : [],
            multi_method: true,
          }),
        });
        const okMsg = isReuseBam
          ? t("⚡ 已启动！将直接复用野生型 BAM 跳过 WT 比对，完成后自动出图！", "⚡ Started! Reusing WT BAM to skip WT alignment!")
          : isSingleBulk && rec.mode === "compare"
            ? t("🧬 已启动！正在将待测材料直接对比所选参考基因组（跳过 WT 比对），完成后输出差异位点与克隆表型！", "🧬 Started! Comparing target material directly against the reference genome!")
            : t("已发送！本机正在全自动执行 FASTQ → 生成 VCF → MutMap 定位克隆，完成后自动出图！", "Started end-to-end FASTQ → VCF → MutMap analysis!");
        await refreshJobList();
        toastJobSubmitted(res.job, okMsg);
        resetExpressDraft({ silent: true });
        await selectJob(res.job.id, true);
      } catch (err) {
        toast(err.message, "error");
      } finally {
        syncExpressSendButton();
      }
      return;
    }

    if (!data.ready) {
      toast("请先添加有效的 VCF 附件", "error");
      syncExpressSendButton();
      return;
    }

    const {finalRef, finalGff} = expressVcfAnnotation(data, rec);
    const isRiceDemoSub = Boolean((rec.vcf_path || "").toLowerCase().endsWith("demo_rice_cloned_pheno.vcf.gz"));
    if (!isRiceDemoSub && (!finalRef || !finalGff)) {
      toast(
        !finalRef
          ? t("缺少参考基因组 FASTA（参考基因组与基因注释缺一不可），请补齐后再启动", "Reference FASTA is required (both FASTA and GFF3 must be provided)")
          : t("缺少基因注释 GFF3/GTF（参考基因组与基因注释缺一不可），请补齐后再启动", "GFF3/GTF annotation is required (both FASTA and GFF3 must be provided)"),
        "error"
      );
      syncExpressSendButton();
      return;
    }
    const samples = data.vcf_inspect?.samples || [];

    if (!manualReferenceSelected(data) && finalRef && !state.express.manualGenome && data.auto_genome &&
        data.auto_genome.id !== "official_demo_ref" &&
        !localizedConfirm(t(`染色体名称只能用于初步匹配。请确认此 VCF 与「${data.auto_genome.name}」来自同一物种、同一组装版本。若不确定，请取消并关闭自动匹配。`,
        `Confirm that the VCF uses the same species and assembly as "${data.auto_genome.name}". If unsure, cancel and turn off auto-match.`))) { syncExpressSendButton(); return; }
    const isSingleBulkVcf = Boolean(rec.single_bulk_vs_ref);
    const wtSamples = rec.compare_input_mode === "two_vcf" ? data.vcf_inspect.wt_samples || [] : samples;
    const payload = {
      name: rec.name,
      vcf_path: rec.vcf_path,
      mode: rec.mode,
      single_bulk_vs_ref: isSingleBulkVcf,
      ems_only: isSingleBulkVcf && rec.mode === "mutmap" ? Boolean(state.express.emsOnly) : false,
      sample1_index: isSingleBulkVcf ? state.express.sample2Index : state.express.sample1Index,
      sample2_index: state.express.sample2Index,
      sample1_name: isSingleBulkVcf ? "REF_PARENT" : (wtSamples[state.express.sample1Index] || null),
      sample2_name: samples[state.express.sample2Index] || null,
      ref_path: finalRef || null,
      gff_path: finalRef && finalGff ? finalGff : null,
      auto_params: true,
      window: "auto",
      step: "auto",
      min_depth: "auto",
      max_depth: "auto",
      min_contig_len: "auto",
      n_bulk: rec.mode === "compare" ? 20 : Number($("express-n-bulk").value),
      n_wt_bulk: rec.mode === "mutmap_plus" ? Number($("express-n-wt-bulk").value) : null,
      null_method: "exact",
      include_indel: rec.mode === "compare" ? true : Boolean($("express-include-indel")?.checked),
      multi_method: true,
      html_report: true,
      out_format: "png",
      dpi: 300,
    };

    if (rec.mode === "compare") {
      payload.compare_input_mode = rec.compare_input_mode || "joint_vcf";
      payload.wt_vcf_path = rec.wt_vcf_path || null;
      payload.compare_min_depth = 5;
      payload.compare_min_qual = 20;
      payload.compare_min_alt_af = 0.2;
      payload.compare_zygosity = "all";
      payload.compare_diff_scope = "target_mutations";
      payload.editing_targets = getValidExpressEditingTargets();
    }

    $("btn-express-send-text").textContent = "正在发送并启动分析…";
    try {
      const res = await apiFetch("/api/jobs", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      resetExpressDraft({ silent: true });
      await refreshJobList();
      toastJobSubmitted(res.job, "已发送！全自动分析启动中，完成后自动展示定位图与候选基因");
      await selectJob(res.job.id, true);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      syncExpressSendButton();
    }
  }

  async function runExpressDemo(kind) {
    const demoDropdown = $("express-demo-dropdown");
    if (demoDropdown) demoDropdown.open = false;
    const e = state.express;
    if (e.demoBusy || e.sending || e.checking || e.uploading) return;
    if (hasAnyExpressFiles() && !localizedConfirm(t("演示将替换当前已选文件并启动示例，继续吗？", "Replace selected inputs and run the demo?"))) return;
    e.demoBusy = true;
    const before = e.inspectSeq;
    const prepare = d => {
      if (before !== e.inspectSeq || e.uploading) return false;
      e.manualMode = true;
      e.genomeCompare = false;
      e.useAutoGenome = true;
      e.selectedGenomeId = null;
      e.manualGenome = false;
      e.emsOnly = false;
      $("express-vcf-name").value = $("up-vcf-name").value = "";
      $("express-n-bulk").value = d.n_bulk ?? 20;
      $("express-n-wt-bulk").value = d.n_wt_bulk ?? 20;
      return true;
    };
    syncExpressSendButton();
    try {
      state.express.fastpOverride = null;
      state.express.guidedType = null;
      if (kind === "clean_fastq") {
        const upDemo = await apiFetch("/api/upstream/demo");
        const cd = upDemo?.clean_demo;
        if (!upDemo?.available || !cd) throw new Error("未找到内置双端 Clean Data 演示数据");
        if (!prepare(cd)) return;
        state.express.intent = "mutmap";
        state.express.isPlus = false;
        state.express.singleBulk = false;
        document.querySelectorAll("#express-intent-group .mail-intent-pill").forEach((b) => {
          b.classList.toggle("active", b.dataset.expressIntent === "mutmap");
        });
        syncExpressSingleBulkSlotUI();

        state.express.wtPaths = [cd.sample1_r1, cd.sample1_r2].filter(Boolean);
        state.express.mutPaths = [cd.sample2_r1, cd.sample2_r2].filter(Boolean);
        state.express.paths = [cd.ref_path, cd.gff_path].filter(Boolean);
        if (!(await analyzeExpressAttachmentsUI())) return;
        e.demoBusy = false;
        state.express.skipFastp = true;
        $("express-skip-fastp").checked = true;
        renderExpressAnalysisUI();
        if (!state.upstreamEnv?.can_run_wsl) {
          toast("已装好 4 个双端 Clean Data 附件！请点右下角「先一键自动配置本机环境」即可直接跑出最终定位图", "info");
          return;
        }
        await sendExpressJob();
        return;
      }

      const demoRes = await apiFetch("/api/demo");
      const demos = demoRes.demos || {};
      if (before !== e.inspectSeq || e.uploading) return;
      let d = null;
      if (kind === "rice_cloned_pheno") {
        d = demos.rice_cloned_pheno;
        state.express.intent = "compare";
        state.express.isPlus = false;
      } else if (kind === "mutmap_plus") {
        d = demos.mutmap_plus;
        state.express.intent = "mutmap";
        state.express.isPlus = true;
      } else {
        d = demos.mutmap;
        state.express.intent = "mutmap";
        state.express.isPlus = false;
      }
      if (!d) throw new Error("未找到对应官方演示数据");

      if (!prepare(d)) return;
      // 同步目标按钮选中态
      state.express.singleBulk = false;
      document.querySelectorAll("#express-intent-group .mail-intent-pill").forEach((b) => {
        b.classList.toggle("active", b.dataset.expressIntent === state.express.intent);
      });
      syncExpressSingleBulkSlotUI();

      // 像装好邮件附件一样装载演示 VCF + FASTA + GFF3，再自动发送！
      state.express.wtPaths = [];
      state.express.mutPaths = [];
      state.express.paths = [d.vcf_path, d.ref_path, d.gff_path].filter(Boolean);
      if (!(await analyzeExpressAttachmentsUI())) return;
      e.demoBusy = false;
      if (d.sample1_index != null) state.express.sample1Index = d.sample1_index;
      if (d.sample2_index != null) state.express.sample2Index = d.sample2_index;
      renderExpressAnalysisUI();
      await sendExpressJob();
    } catch (err) {
      toast(`一键演示失败：${err.message}`, "error");
    } finally { e.demoBusy = false; syncExpressSendButton(); }
  }

  /* ==================== SeqFree 转基因与 T-DNA 检测前端逻辑 ==================== */
  async function syncTransgeneGffAuto(fastaPath, knownGffPath = null) {
    const fp = String(fastaPath || "").trim();
    const gffEl = $("tg-gff-path");
    if (knownGffPath) {
      state.transgene.gffPath = knownGffPath;
      if (gffEl) {
        gffEl.value = knownGffPath;
        gffEl.dataset.autoMatched = "true";
      }
      updateReadinessChecklist();
      syncExpressSendButton();
      return;
    }
    if (!fp) {
      if (gffEl && gffEl.dataset.autoMatched === "true") {
        clearAutoMatchedAnnotation("tg-gff-path");
        state.transgene.gffPath = "";
      }
      updateReadinessChecklist();
      syncExpressSendButton();
      return;
    }
    await autoMountSiblingAnnotation(fp, "tg-gff-path", () => {
      state.transgene.gffPath = gffEl ? gffEl.value.trim() : "";
      updateReadinessChecklist();
      syncExpressSendButton();
    });
  }

  function renderTgRefHubPills() {
    const wrap = $("tg-ref-hub-pills");
    if (!wrap) return;
    const allGenomes = state.genomeHub?.genomes || [];
    const ready = allGenomes.filter((g) => Boolean(g.is_ready || g.status === "ready") && g.fasta_path);
    const cur = String(state.transgene.refPath || "").toLowerCase();
    const chipsHtml = ready
      .map((g) => {
        const active = cur && String(g.fasta_path).toLowerCase() === cur;
        return `<button type="button" class="genome-quick-chip${active ? " ready active-fqg" : ""}" data-tg-hub-id="${escapeHtml(g.id)}" title="${escapeHtml(g.name || g.fasta_path)}">${active ? "✓ " : ""}${escapeHtml(g.short_name || g.name || g.id)}</button>`;
      })
      .join("");
    const moreLabel = ready.length
      ? t(`+ 全部 ${allGenomes.length} 套作物 / 下载管理`, `+ All ${allGenomes.length} Genomes / Manage`)
      : t("+ 打开基因组库下载或关联物种基因组", "+ Open Genome Hub to Download / Link");
    wrap.innerHTML = `${chipsHtml}<button type="button" class="genome-quick-chip more" data-tg-open-hub="1">${escapeHtml(moreLabel)}</button>`;
    wrap.querySelectorAll("[data-tg-hub-id]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const g = ready.find((item) => item.id === btn.dataset.tgHubId);
        if (!g) return;
        const prevRef = String(state.transgene.refPath || "").trim();
        state.transgene.refPath = g.fasta_path || "";
        if ($("tg-ref-path")) $("tg-ref-path").value = state.transgene.refPath;
        if (g.gff_path) {
          syncTransgeneGffAuto(state.transgene.refPath, g.gff_path);
        } else if (prevRef !== state.transgene.refPath) {
          state.transgene.gffPath = "";
          if ($("tg-gff-path")) {
            $("tg-gff-path").value = "";
            $("tg-gff-path").dataset.autoMatched = "false";
          }
          syncTransgeneGffAuto(state.transgene.refPath);
        } else {
          syncTransgeneGffAuto(state.transgene.refPath);
        }
        renderTgRefHubPills();
        updateReadinessChecklist();
        syncExpressSendButton();
      });
    });
    const openHubBtn = wrap.querySelector("[data-tg-open-hub]");
    if (openHubBtn) {
      openHubBtn.addEventListener("click", () => openGenomeModal("express_transgene"));
    }
  }

  function renderTgWtSlot() {
    const tg = state.transgene;
    const tab = tg.wtTab || "file";
    document.querySelectorAll("#tg-wt-tabs .wt-mode-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.tgWtTab === tab);
    });
    const bams = (state.reusableBams || []).filter((b) => b.path);
    if ($("tg-wt-reuse-count")) {
      $("tg-wt-reuse-count").textContent = String(bams.length);
      $("tg-wt-reuse-count").classList.toggle("hidden", bams.length === 0);
    }
    const pickBtn = $("btn-tg-pick-wt");
    const reuseBox = $("tg-reusable-bams");
    if (pickBtn) pickBtn.classList.toggle("hidden", tab === "reuse");
    if (reuseBox) {
      reuseBox.classList.toggle("hidden", tab !== "reuse");
      if (tab === "reuse") {
        reuseBox.innerHTML = bams.length
          ? bams.map((b) => {
              const sel = tg.wtPath && tg.wtPath.toLowerCase() === String(b.path).toLowerCase() ? " active" : "";
              return `<button type="button" class="reusable-bam-pill${sel}" data-tg-bam="${escapeHtml(b.path)}">${escapeHtml(b.label || b.filename || b.path.split(/[\\/]/).pop())}</button>`;
            }).join("")
          : `<div class="muted" style="font-size:12px;">${escapeHtml(t("暂无可复用的历史 WT BAM", "No reusable WT BAMs yet"))}</div>`;
        reuseBox.querySelectorAll("[data-tg-bam]").forEach((btn) => {
          btn.addEventListener("click", () => {
            tg.wtPath = btn.dataset.tgBam || "";
            tg.wtFastqR1 = "";
            tg.wtFastqR2 = "";
            renderTgWtSlot();
            updateReadinessChecklist();
            syncExpressSendButton();
          });
        });
      }
    }
    const filesEl = $("tg-wt-files");
    if (filesEl) {
      const items = [];
      if (tg.wtFastqR1 && tg.wtFastqR2) {
        items.push(`<span class="tg-file-chip">FASTQ R1+R2: ${escapeHtml(tg.wtFastqR1.split(/[\\/]/).pop())} <button type="button" class="tg-chip-clear" id="btn-tg-clear-wt">×</button></span>`);
      } else if (tg.wtPath) {
        items.push(`<span class="tg-file-chip">BAM/SAM: ${escapeHtml(tg.wtPath.split(/[\\/]/).pop())} <button type="button" class="tg-chip-clear" id="btn-tg-clear-wt">×</button></span>`);
      }
      filesEl.innerHTML = items.join("");
      const clr = $("btn-tg-clear-wt");
      if (clr) {
        clr.addEventListener("click", () => {
          tg.wtPath = "";
          tg.wtFastqR1 = "";
          tg.wtFastqR2 = "";
          renderTgWtSlot();
          updateReadinessChecklist();
          syncExpressSendButton();
          void autoDetectTransgeneExpressDataType();
        });
      }
    }
    const hasFastq = Boolean((tg.wtFastqR1 && tg.wtFastqR2) || (tg.samples || []).some((s) => s.fastq_r1 && s.fastq_r2));
    if ($("tg-fastq-opts-row")) $("tg-fastq-opts-row").classList.toggle("hidden", !hasFastq);
    if ($("tg-work-drive-wrap")) {
      const showTgDrive = hasFastq && (state.upstreamEnv ? state.upstreamEnv.is_windows !== false : /Win/i.test(`${navigator.platform || ""} ${navigator.userAgent || ""}`));
      $("tg-work-drive-wrap").classList.toggle("hidden", !showTgDrive);
    }
  }

  function renderTgSampleRows() {
    const wrap = $("tg-samples-list");
    if (!wrap) return;
    const rows = state.transgene.samples || [];
    wrap.innerHTML = rows
      .map((s, idx) => {
        const label = s.fastq_r1 && s.fastq_r2
          ? `R1: ${s.fastq_r1.split(/[\\/]/).pop()} · R2: ${s.fastq_r2.split(/[\\/]/).pop()}`
          : s.path
            ? s.path.split(/[\\/]/).pop()
            : t("未选择 FASTQ / BAM / SAM", "No FASTQ / BAM / SAM selected");
        return `
          <div class="tg-sample-card" data-tg-idx="${idx}">
            <input type="text" class="input-sm tg-sample-name" data-tg-name="${idx}" value="${escapeHtml(s.name || `Line_${idx + 1}`)}" />
            <span class="tg-sample-file muted" title="${escapeHtml(label)}">${escapeHtml(label)}</span>
            <button type="button" class="btn btn-secondary btn-xs" data-tg-pick="${idx}">${escapeHtml(t("选文件", "Pick"))}</button>
            <button type="button" class="btn btn-ghost btn-xs" data-tg-del="${idx}" title="${escapeHtml(t("删除株系", "Remove"))}">×</button>
          </div>`;
      })
      .join("");
    wrap.querySelectorAll("[data-tg-name]").forEach((inp) => {
      inp.addEventListener("input", () => {
        const i = Number(inp.dataset.tgName);
        if (state.transgene.samples[i]) state.transgene.samples[i].name = inp.value.trim() || `Line_${i + 1}`;
      });
    });
    wrap.querySelectorAll("[data-tg-pick]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const i = Number(btn.dataset.tgPick);
        const paths = await pickNativeMultiFiles(t("选择该株系的双端 FASTQ (R1+R2) 或 BAM/SAM", "Select paired FASTQ (R1+R2) or BAM/SAM"));
        if (!paths || !paths.length) return;
        try {
          const paired = await apiFetch("/api/transgene/pair-files", { method: "POST", body: JSON.stringify({ paths }) });
          const first = (paired.samples || [])[0];
          if (first) {
            state.transgene.samples[i] = {
              name: state.transgene.samples[i]?.name || first.name || `Line_${i + 1}`,
              path: first.alignment_path || "",
              fastq_r1: first.fastq_r1 || "",
              fastq_r2: first.fastq_r2 || "",
            };
          } else {
            state.transgene.samples[i].path = paths[0];
          }
          renderTgSampleRows();
          renderTgWtSlot();
          updateReadinessChecklist();
          syncExpressSendButton();
          void autoDetectTransgeneExpressDataType(paired.data_type_detection || null);
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
    wrap.querySelectorAll("[data-tg-del]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const i = Number(btn.dataset.tgDel);
        if (state.transgene.samples.length <= 1) {
          state.transgene.samples = [{ name: "Line_T1_01", path: "", fastq_r1: "", fastq_r2: "" }];
        } else {
          state.transgene.samples.splice(i, 1);
        }
        renderTgSampleRows();
        renderTgWtSlot();
        updateReadinessChecklist();
        syncExpressSendButton();
        void autoDetectTransgeneExpressDataType();
      });
    });
  }

  function getValidExpressEditingTargets() {
    const out = [];
    for (let i = 0; i < (state.express.editingTargets || []).length; i++) {
      const it = state.express.editingTargets[i] || {};
      const sg = String(it.sgrna || "").replace(/[^ACGTURYSWKMBDHVNacgturyswkmbdhvn]/g, "").toUpperCase().replace(/U/g, "T");
      const loc = String(it.locus || "").trim();
      if (sg.length >= 10 || loc) {
        out.push({
          name: String(it.name || "").trim() || `Target_${i + 1}`,
          sgrna: sg,
          pam: String(it.pam || "").replace(/[^ACGTURYSWKMBDHVNacgturyswkmbdhvn]/g, "").toUpperCase().replace(/U/g, "T"),
          pam_side: it.pam_side === "5prime" ? "5prime" : "3prime",
          locus: loc,
          window_bp: (() => {
            const rawW = Number(it.window_bp ?? 20);
            return Number.isFinite(rawW) ? Math.max(0, Math.min(500, rawW)) : 20;
          })(),
        });
      }
    }
    return out;
  }

  function renderExpressEditingTargets() {
    const wraps = ["cmp-targets-list", "setup-cmp-targets-list", "up-cmp-targets-list"]
      .map((id) => $(id))
      .filter(Boolean);
    if (!wraps.length) return;
    const rows = state.express.editingTargets || [];
    const html = !rows.length
      ? `<div class="cmp-targets-empty">${escapeHtml(t("未添加靶点，将执行常规全基因组差异对比；若用于 CRISPR/Cas 编辑验证，点击上方「+ 添加靶点 / PAM」可同时校验多个位点。", "No editing targets added (standard differential analysis). Click '+ Add Target / PAM' above to verify single or multiplex gene-editing loci."))}</div>`
      : rows
          .map((item, idx) => `
        <div class="cmp-target-row" data-cmp-ed-idx="${idx}">
          <input type="text" class="cmp-target-name" data-ed-field="name" data-ed-idx="${idx}" value="${escapeHtml(item.name || "")}" placeholder="${escapeHtml(t("靶点名称 (如 OsDEP1_sg1)", "Target name"))}" />
          <input type="text" class="cmp-target-sgrna" data-ed-field="sgrna" data-ed-idx="${idx}" value="${escapeHtml(item.sgrna || "")}" placeholder="${escapeHtml(t("sgRNA 靶点序列 (如 20 bp)", "sgRNA spacer (e.g. 20 bp)"))}" />
          <input type="text" class="cmp-target-pam" data-ed-field="pam" data-ed-idx="${idx}" value="${escapeHtml(item.pam ?? "NGG")}" placeholder="PAM (NGG)" />
          <select data-ed-field="pam_side" data-ed-idx="${idx}">
            <option value="3prime"${item.pam_side !== "5prime" ? " selected" : ""}>3' PAM (Cas9)</option>
            <option value="5prime"${item.pam_side === "5prime" ? " selected" : ""}>5' PAM (Cas12a)</option>
          </select>
          <input type="text" class="cmp-target-locus" data-ed-field="locus" data-ed-idx="${idx}" value="${escapeHtml(item.locus || "")}" placeholder="${escapeHtml(t("可选坐标 Chr09:100-123", "Optional Chr:start-end"))}" />
          <input type="number" min="0" max="500" step="5" data-ed-field="window_bp" data-ed-idx="${idx}" value="${Number(item.window_bp ?? 20)}" title="${escapeHtml(t("靶点上下游编辑判定窗口 (bp)", "Flank window (bp)"))}" />
          <button type="button" class="btn btn-ghost btn-xs" data-ed-del="${idx}" title="${escapeHtml(t("删除靶点", "Remove target"))}">×</button>
        </div>`)
          .join("");
    wraps.forEach((wrap) => {
      wrap.innerHTML = html;
      wrap.querySelectorAll("[data-ed-field]").forEach((el) => {
        const handler = () => {
          const i = Number(el.dataset.edIdx);
          const f = el.dataset.edField;
          if (!state.express.editingTargets[i]) return;
          state.express.editingTargets[i][f] = f === "window_bp"
            ? (() => {
                const rawW = el.value === "" ? NaN : Number(el.value);
                return Number.isFinite(rawW) ? rawW : 20;
              })()
            : el.value;
          wraps.forEach((other) => {
            if (other === wrap) return;
            const peer = other.querySelector(`[data-ed-field="${f}"][data-ed-idx="${i}"]`);
            if (peer && peer !== el) peer.value = el.value;
          });
          renderExpressChecklist();
        };
        el.addEventListener("input", handler);
        el.addEventListener("change", handler);
      });
      wrap.querySelectorAll("[data-ed-del]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const i = Number(btn.dataset.edDel);
          state.express.editingTargets.splice(i, 1);
          renderExpressEditingTargets();
          renderExpressChecklist();
        });
      });
    });
  }

  function applyBulkTargetsFromTextarea(inputEl, boxEl) {
    const raw = inputEl?.value || "";
    const lines = raw.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
    let added = 0;
    if (!Array.isArray(state.express.editingTargets)) state.express.editingTargets = [];
    for (const ln of lines) {
      const parts = ln.split(/[\t,，]+/).map((p) => p.trim());
      if (!parts.length) continue;
      let name = `Target_${state.express.editingTargets.length + 1}`;
      let sgrna = "";
      let pam = "NGG";
      let locus = "";
      if (parts.length === 1) {
        if (/:/.test(parts[0])) locus = parts[0];
        else sgrna = parts[0];
      } else {
        name = parts[0] || name;
        sgrna = parts[1] || "";
        pam = parts[2] || "NGG";
        locus = parts[3] || "";
      }
      if (sgrna || locus) {
        state.express.editingTargets.push({ name, sgrna, pam, pam_side: pam.toUpperCase().startsWith("TTT") ? "5prime" : "3prime", locus, window_bp: 20 });
        added++;
      }
    }
    if (added) {
      inputEl.value = "";
      if (boxEl) boxEl.classList.add("hidden");
      renderExpressEditingTargets();
      renderExpressChecklist();
      toast(t(`已导入 ${added} 个基因编辑靶点`, `Imported ${added} editing target(s)`), "ok");
    } else {
      toast(t("未识别到有效的靶点序列或坐标", "No valid sgRNA or locus lines found"), "info");
    }
  }

  function bindCompareEditingEvents() {
    [
      ["btn-cmp-add-target", "btn-cmp-bulk-toggle", "cmp-targets-bulk-box", "btn-cmp-bulk-apply", "cmp-targets-bulk-input"],
      ["btn-setup-cmp-add-target", "btn-setup-cmp-bulk-toggle", "setup-cmp-targets-bulk-box", "btn-setup-cmp-bulk-apply", "setup-cmp-targets-bulk-input"],
      ["btn-up-cmp-add-target", "btn-up-cmp-bulk-toggle", "up-cmp-targets-bulk-box", "btn-up-cmp-bulk-apply", "up-cmp-targets-bulk-input"],
    ].forEach(([addId, toggleId, boxId, applyId, inputId]) => {
      if ($(addId)) {
        $(addId).addEventListener("click", () => {
          if (!Array.isArray(state.express.editingTargets)) state.express.editingTargets = [];
          const n = state.express.editingTargets.length + 1;
          state.express.editingTargets.push({ name: `Target_${n}`, sgrna: "", pam: "NGG", pam_side: "3prime", locus: "", window_bp: 20 });
          renderExpressEditingTargets();
          renderExpressChecklist();
        });
      }
      if ($(toggleId) && $(boxId)) {
        $(toggleId).addEventListener("click", () => $(boxId).classList.toggle("hidden"));
      }
      if ($(applyId) && $(inputId)) {
        $(applyId).addEventListener("click", () => applyBulkTargetsFromTextarea($(inputId), $(boxId)));
      }
    });
  }

  function getSetupTransgeneState() {
    if (!state.setupTransgene) {
      state.setupTransgene = { samples: [], customSeqs: [], builtinElements: null };
    }
    return state.setupTransgene;
  }

  function renderSetupTransgeneSamples() {
    const wrap = $("stg-samples-list");
    if (!wrap) return;
    const st = getSetupTransgeneState();
    if (!st.samples.length) {
      wrap.innerHTML = `<div class="cmp-targets-empty">${escapeHtml(t("尚未添加待检株系，请点击「批量选择测序文件（自动配对）」或「+ 手动添加株系行」。", "No samples added yet. Click 'Batch Select Files' or '+ Add Sample Row'."))}</div>`;
      return;
    }
    wrap.innerHTML = st.samples
      .map((s, idx) => `
        <div class="tg-sample-row" data-stg-idx="${idx}" style="display:grid;grid-template-columns:140px 1fr 1fr 1fr auto;gap:8px;align-items:center;margin-bottom:8px;">
          <input type="text" class="input-sm" data-stg-f="name" data-stg-i="${idx}" value="${escapeHtml(s.name || `Line_${idx + 1}`)}" placeholder="株系名" />
          <input type="text" class="input-sm" data-stg-f="alignment_path" data-stg-i="${idx}" value="${escapeHtml(s.alignment_path || "")}" placeholder="BAM/SAM（可选）" />
          <input type="text" class="input-sm" data-stg-f="fastq_r1" data-stg-i="${idx}" value="${escapeHtml(s.fastq_r1 || "")}" placeholder="R1 FASTQ（可选）" />
          <input type="text" class="input-sm" data-stg-f="fastq_r2" data-stg-i="${idx}" value="${escapeHtml(s.fastq_r2 || "")}" placeholder="R2 FASTQ（可选）" />
          <button type="button" class="btn btn-ghost btn-xs" data-stg-del="${idx}" title="移除株系">×</button>
        </div>`)
      .join("");
    wrap.querySelectorAll("[data-stg-f]").forEach((el) => {
      const sync = () => {
        const i = Number(el.dataset.stgI);
        if (st.samples[i]) st.samples[i][el.dataset.stgF] = el.value;
      };
      el.addEventListener("input", sync);
      el.addEventListener("change", () => {
        sync();
        if (el.dataset.stgF === "fastq_r1" || el.dataset.stgF === "fastq_r2") {
          void autoDetectSetupTransgeneDataType();
        }
      });
    });
    wrap.querySelectorAll("[data-stg-del]").forEach((btn) => {
      btn.addEventListener("click", () => {
        st.samples.splice(Number(btn.dataset.stgDel), 1);
        renderSetupTransgeneSamples();
        void autoDetectSetupTransgeneDataType();
      });
    });
  }

  function renderSetupTransgeneCustomSeqs() {
    const wrap = $("stg-custom-seqs-list");
    if (!wrap) return;
    const st = getSetupTransgeneState();
    if (!st.customSeqs.length) {
      wrap.innerHTML = `<div class="muted" style="font-size:12px;">${escapeHtml(t("暂无自定义序列；如需检测特定启动子/报告基因片段，点击右侧「+ 添加自定义序列」。", "No custom sequences added."))}</div>`;
      return;
    }
    wrap.innerHTML = st.customSeqs
      .map((c, idx) => {
        const bpLen = cleanTgSeqText(c.sequence).length;
        return `
          <div class="tg-custom-seq-item" style="display:grid;grid-template-columns:180px 1fr auto;gap:8px;align-items:start;margin-bottom:8px;">
            <div>
              <input type="text" class="input-sm" data-stgc-f="name" data-stgc-i="${idx}" value="${escapeHtml(c.name || "")}" placeholder="元件名称" />
              <div class="muted" data-stgc-bp="${idx}" style="font-size:11px;margin-top:3px;">${bpLen} bp</div>
            </div>
            <textarea class="tg-custom-seq-input" rows="2" data-stgc-f="sequence" data-stgc-i="${idx}" placeholder="粘贴 DNA 序列（A/C/G/T/N，至少 20 bp，可含 FASTA 头）">${escapeHtml(c.sequence || "")}</textarea>
            <button type="button" class="btn btn-ghost btn-xs" data-stgc-del="${idx}" title="删除">×</button>
          </div>`;
      })
      .join("");
    wrap.querySelectorAll("[data-stgc-f]").forEach((el) => {
      el.addEventListener("input", () => {
        const i = Number(el.dataset.stgcI);
        if (!st.customSeqs[i]) return;
        st.customSeqs[i][el.dataset.stgcF] = el.value;
        if (el.dataset.stgcF === "sequence") {
          const bpEl = wrap.querySelector(`[data-stgc-bp="${i}"]`);
          if (bpEl) bpEl.textContent = `${cleanTgSeqText(el.value).length} bp`;
        }
      });
    });
    wrap.querySelectorAll("[data-stgc-del]").forEach((btn) => {
      btn.addEventListener("click", () => {
        st.customSeqs.splice(Number(btn.dataset.stgcDel), 1);
        renderSetupTransgeneCustomSeqs();
      });
    });
  }

  async function ensureBuiltinTransgeneElements() {
    if (Array.isArray(state.transgene.builtinElements)) {
      getSetupTransgeneState().builtinElements = state.transgene.builtinElements;
      return state.transgene.builtinElements;
    }
    if (state._tgElementsPromise) return state._tgElementsPromise;
    const task = (async () => {
      try {
        const data = await apiFetch("/api/transgene/elements", { timeoutMs: 20000 });
        const list = data.elements || [];
        state.transgene.builtinElements = list;
        getSetupTransgeneState().builtinElements = list;
        return list;
      } finally {
        if (state._tgElementsPromise === task) state._tgElementsPromise = null;
      }
    })();
    state._tgElementsPromise = task;
    return task;
  }

  function renderTgPanelDrawer() {
    const drawer = $("tg-panel-drawer");
    const list = state.transgene.builtinElements;
    if (!drawer || !Array.isArray(list)) return;
    drawer.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
        <strong>${escapeHtml(t(`内置植物转基因元件库 (${list.length} 项)`, `Built-in Plant Transgene Panel (${list.length})`))}</strong>
        <a href="/api/transgene/elements/fasta" download class="btn btn-secondary btn-xs">${escapeHtml(t("⬇ 下载元件库 FASTA", "⬇ Download FASTA"))}</a>
      </div>
      <div class="tg-panel-grid">
        ${list.map((el) => `
          <div class="tg-panel-item">
            <strong>${escapeHtml(isEn() ? el.name_en : el.name_zh)}</strong>
            <span class="mini-tag">${escapeHtml(isEn() ? el.category_en : el.category_zh)}</span>
            <div class="muted" style="font-size:11.5px;">${escapeHtml(isEn() ? el.annotation_en : el.annotation_zh)}</div>
          </div>`).join("")}
      </div>`;
  }

  function renderStgPanelDrawer() {
    const drawer = $("stg-panel-drawer");
    const list = state.transgene.builtinElements || getSetupTransgeneState().builtinElements;
    if (!drawer || !Array.isArray(list)) return;
    drawer.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
        <strong>${escapeHtml(t(`内置植物转基因元件库 (${list.length} 项)`, `Built-in Plant Transgene Panel (${list.length})`))}</strong>
        <a href="/api/transgene/elements/fasta" download class="btn btn-secondary btn-xs">${escapeHtml(t("⬇ 下载元件库 FASTA", "⬇ Download FASTA"))}</a>
      </div>
      <div style="max-height:240px;overflow:auto;">
        <table class="compact-table">
          <thead><tr><th>${escapeHtml(t("元件 ID", "Element ID"))}</th><th>${escapeHtml(t("长度", "Length"))}</th><th>${escapeHtml(t("分类", "Category"))}</th><th>${escapeHtml(t("说明", "Description"))}</th></tr></thead>
          <tbody>${list.map((e) => `<tr><td><code>${escapeHtml(e.id)}</code></td><td>${Number(e.length_bp || 0)}</td><td>${escapeHtml(isEn() ? (e.category_en || e.category_zh || "") : (e.category_zh || e.category || ""))}</td><td>${escapeHtml(isEn() ? (e.annotation_en || e.annotation_zh || "") : (e.annotation_zh || e.annotation_en || ""))}</td></tr>`).join("")}</tbody>
        </table>
      </div>`;
  }

  async function loadAndRenderTransgenePanel(kind) {
    const isStg = kind === "stg";
    const drawer = $(isStg ? "stg-panel-drawer" : "tg-panel-drawer");
    if (!drawer) return;
    if (Array.isArray(state.transgene.builtinElements)) {
      if (isStg) renderStgPanelDrawer();
      else renderTgPanelDrawer();
      return;
    }
    drawer.innerHTML = `<div class="muted" style="font-size:12px;">${escapeHtml(t("⏳ 正在加载 46 元件库…", "⏳ Loading 46-element panel…"))}</div>`;
    try {
      await ensureBuiltinTransgeneElements();
      if (isStg) renderStgPanelDrawer();
      else renderTgPanelDrawer();
    } catch (err) {
      const retryId = isStg ? "btn-stg-panel-retry" : "btn-tg-panel-retry";
      drawer.innerHTML = `<div class="muted" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:12px;"><span>⚠️ ${escapeHtml(
        t(`加载 46 元件库失败：${err?.message || "服务暂未响应"}`, `Failed to load 46-element panel: ${err?.message || "server unavailable"}`)
      )}</span><button type="button" id="${retryId}" class="btn btn-secondary btn-xs">${escapeHtml(t("重试", "Retry"))}</button></div>`;
      $(retryId)?.addEventListener("click", () => {
        void loadAndRenderTransgenePanel(kind);
      });
    }
  }

  function resetSetupTransgeneForm(silent = false) {
    ["stg-ref-path", "stg-gff-path", "stg-vector-path", "stg-wt-align", "stg-wt-r1", "stg-wt-r2", "stg-job-name"].forEach((id) => {
      if ($(id)) $(id).value = "";
    });
    if ($("stg-gff-path")) $("stg-gff-path").dataset.autoMatched = "false";
    if ($("stg-use-builtin-panel")) $("stg-use-builtin-panel").checked = true;
    if ($("stg-data-type")) $("stg-data-type").value = "clean";
    if ($("stg-threads")) $("stg-threads").value = "0";
    if ($("stg-host-pad-bp")) $("stg-host-pad-bp").value = "100";
    if ($("stg-host-exclude-ratio")) $("stg-host-exclude-ratio").value = "0.50";
    if ($("stg-format")) $("stg-format").value = "png";
    if ($("stg-dpi")) $("stg-dpi").value = "300";
    if ($("stg-dedup-pcr")) $("stg-dedup-pcr").checked = true;
    if ($("stg-panel-drawer")) $("stg-panel-drawer").classList.add("hidden");
    state.setupTransgene = {
      samples: [],
      customSeqs: [],
      builtinElements: getSetupTransgeneState().builtinElements,
      dataTypeOverride: null,
      dataTypeDetection: null,
    };
    renderDataTypeAutoNotice("stg-dtype-auto-notice", null, "clean", false);
    renderSetupTransgeneSamples();
    renderSetupTransgeneCustomSeqs();
    renderReusableBamPills();
    if (!silent) toast(t("已重置转基因专业调参表单", "Transgene advanced form reset"), "info");
  }

  function fillSetupTransgeneFromConfig(cfg) {
    if (!cfg) return;
    if ($("stg-ref-path")) $("stg-ref-path").value = cfg.ref_path || "";
    if ($("stg-gff-path")) $("stg-gff-path").value = cfg.gff_path || "";
    if ($("stg-vector-path")) $("stg-vector-path").value = cfg.vector_fasta_path || "";
    if ($("stg-wt-align")) $("stg-wt-align").value = cfg.wt_alignment_path || "";
    if ($("stg-wt-r1")) $("stg-wt-r1").value = cfg.wt_fastq_r1 || "";
    if ($("stg-wt-r2")) $("stg-wt-r2").value = cfg.wt_fastq_r2 || "";
    if ($("stg-job-name")) $("stg-job-name").value = cfg.name || "";
    if ($("stg-use-builtin-panel")) $("stg-use-builtin-panel").checked = cfg.use_builtin_tdna_panel !== false;
    if ($("stg-data-type")) $("stg-data-type").value = cfg.data_type === "raw" ? "raw" : "clean";
    if ($("stg-threads")) $("stg-threads").value = String(cfg.threads ?? 0);
    if ($("stg-host-pad-bp")) $("stg-host-pad-bp").value = String(cfg.host_mask_pad_bp ?? 100);
    if ($("stg-host-exclude-ratio")) $("stg-host-exclude-ratio").value = String(cfg.host_endogenous_exclude_ratio ?? 0.5);
    if ($("stg-format")) $("stg-format").value = cfg.out_format || "png";
    if ($("stg-dpi")) $("stg-dpi").value = String(cfg.dpi ?? 300);
    if ($("stg-dedup-pcr")) $("stg-dedup-pcr").checked = cfg.dedup_pcr !== false;
    if (cfg.work_drive) setSelectedWorkDrive(cfg.work_drive);
    const st = getSetupTransgeneState();
    st.samples = Array.isArray(cfg.samples)
      ? cfg.samples.map((s, idx) => ({
          name: s.name || `Line_${idx + 1}`,
          alignment_path: s.alignment_path || s.path || "",
          fastq_r1: s.fastq_r1 || "",
          fastq_r2: s.fastq_r2 || "",
        }))
      : [];
    st.customSeqs = Array.isArray(cfg.custom_elements)
      ? cfg.custom_elements.map((el, idx) => ({
          name: el.name || `CustomSeq_${idx + 1}`,
          sequence: el.sequence || "",
        }))
      : [];
    renderSetupTransgeneSamples();
    renderSetupTransgeneCustomSeqs();
    renderReusableBamPills();
  }

  async function autoDetectTransgeneExpressDataType(prefetched = null) {
    const tg = state.transgene;
    const pairs = [];
    if (tg.wtFastqR1 && tg.wtFastqR2) pairs.push([tg.wtFastqR1, tg.wtFastqR2]);
    for (const s of tg.samples || []) {
      if (s.fastq_r1 && s.fastq_r2) pairs.push([s.fastq_r1, s.fastq_r2]);
    }
    if (!pairs.length) {
      tg.dataTypeDetection = null;
      renderDataTypeAutoNotice("tg-dtype-auto-notice", null, tg.dataType, false);
      return;
    }
    const seq = (state._tgDetectSeq = (state._tgDetectSeq || 0) + 1);
    let det = null;
    if (prefetched && prefetched.detected && Number(prefetched.n_pairs_total || 0) >= pairs.length) {
      det = prefetched;
    } else {
      try {
        det = await apiFetch("/api/upstream/detect-data-type", {
          method: "POST",
          timeoutMs: 15000,
          body: JSON.stringify({ pairs }),
        });
      } catch {
        if (prefetched && prefetched.detected) det = prefetched;
        else return;
      }
    }
    if (seq !== state._tgDetectSeq || !det?.detected) return;
    tg.dataTypeDetection = det;
    if (tg.dataTypeOverride === null && det.data_type && tg.dataType !== det.data_type) {
      tg.dataType = det.data_type;
      syncTgDtypeButtons();
      toast(
        det.data_type === "raw"
          ? t("✨ 自动识别为 Raw FASTQ，已自动切换开启 fastp 质控去接头", "✨ Auto-detected Raw FASTQ — switched to Raw FASTQ (fastp enabled)")
          : t("✨ 自动识别为 Clean FASTQ，已自动切换为直连比对模式", "✨ Auto-detected Clean FASTQ — switched to Clean FASTQ direct alignment"),
        "info"
      );
    }
    renderDataTypeAutoNotice("tg-dtype-auto-notice", det, tg.dataType, tg.dataTypeOverride !== null);
  }

  async function autoDetectSetupTransgeneDataType(prefetched = null) {
    const st = getSetupTransgeneState();
    const pairs = [];
    const wtR1 = ($("stg-wt-r1")?.value || "").trim();
    const wtR2 = ($("stg-wt-r2")?.value || "").trim();
    if (wtR1 && wtR2) pairs.push([wtR1, wtR2]);
    for (const s of st.samples || []) {
      const r1 = (s.fastq_r1 || "").trim();
      const r2 = (s.fastq_r2 || "").trim();
      if (r1 && r2) pairs.push([r1, r2]);
    }
    if (!pairs.length) {
      st.dataTypeDetection = null;
      renderDataTypeAutoNotice("stg-dtype-auto-notice", null, $("stg-data-type")?.value || "clean", false);
      return;
    }
    const seq = (state._stgDetectSeq = (state._stgDetectSeq || 0) + 1);
    let det = null;
    if (prefetched && prefetched.detected && Number(prefetched.n_pairs_total || 0) >= pairs.length) {
      det = prefetched;
    } else {
      try {
        det = await apiFetch("/api/upstream/detect-data-type", {
          method: "POST",
          timeoutMs: 15000,
          body: JSON.stringify({ pairs }),
        });
      } catch {
        if (prefetched && prefetched.detected) det = prefetched;
        else return;
      }
    }
    if (seq !== state._stgDetectSeq || !det?.detected) return;
    st.dataTypeDetection = det;
    const sel = $("stg-data-type");
    if (!st.dataTypeOverride && sel && det.data_type && sel.value !== det.data_type) {
      sel.value = det.data_type;
      toast(
        det.data_type === "raw"
          ? t("✨ 自动识别为 Raw FASTQ，已自动切换为 Raw Data（开启 fastp 质控）", "✨ Auto-detected Raw FASTQ — switched to Raw Data (fastp enabled)")
          : t("✨ 自动识别为 Clean FASTQ，已自动切换为 Clean Data 直连模式", "✨ Auto-detected Clean FASTQ — switched to Clean Data direct mode"),
        "info"
      );
    }
    renderDataTypeAutoNotice("stg-dtype-auto-notice", det, sel?.value || "clean", Boolean(st.dataTypeOverride));
  }

  function bindSetupTransgeneEvents() {
    if (!$("setup-mode-transgene")) return;
    const bindPick = (btnId, inputId, kind) => {
      if (!$(btnId) || !$(inputId)) return;
      $(btnId).addEventListener("click", async () => {
        const p = await pickNativeFile(kind, $(inputId).value);
        if (p) {
          $(inputId).value = p;
          if (inputId === "stg-ref-path") {
            await autoMountSiblingAnnotation(p, "stg-gff-path", () => {});
          } else if (kind === "fastq") {
            void autoDetectSetupTransgeneDataType();
          }
        }
      });
    };
    bindPick("btn-stg-pick-ref", "stg-ref-path", "fasta");
    if ($("btn-stg-pick-gff")) {
      $("btn-stg-pick-gff").addEventListener("click", async () => {
        const p = await pickNativeFile("gff", $("stg-gff-path")?.value || $("stg-ref-path")?.value || "");
        if (p) {
          $("stg-gff-path").value = p;
          markAnnotationManual("stg-gff-path");
        }
      });
    }
    if ($("stg-ref-path")) {
      $("stg-ref-path").addEventListener("change", () => {
        const value = $("stg-ref-path").value.trim();
        if (value) autoMountSiblingAnnotation(value, "stg-gff-path", () => {});
        else clearAutoMatchedAnnotation("stg-gff-path");
      });
    }
    if ($("stg-gff-path")) {
      $("stg-gff-path").addEventListener("input", () => markAnnotationManual("stg-gff-path"));
    }
    bindPick("btn-stg-pick-vector", "stg-vector-path", "vector");
    bindPick("btn-stg-pick-wt-align", "stg-wt-align", "bam");
    bindPick("btn-stg-pick-wt-r1", "stg-wt-r1", "fastq");
    bindPick("btn-stg-pick-wt-r2", "stg-wt-r2", "fastq");
    ["stg-wt-r1", "stg-wt-r2"].forEach((id) => {
      if ($(id)) $(id).addEventListener("change", () => { void autoDetectSetupTransgeneDataType(); });
    });
    if ($("stg-data-type")) {
      $("stg-data-type").addEventListener("change", () => {
        const st = getSetupTransgeneState();
        st.dataTypeOverride = $("stg-data-type").value || "clean";
        renderDataTypeAutoNotice("stg-dtype-auto-notice", st.dataTypeDetection, st.dataTypeOverride, true);
      });
    }
    if ($("btn-stg-clear-ref")) $("btn-stg-clear-ref").addEventListener("click", () => { $("stg-ref-path").value = ""; clearAutoMatchedAnnotation("stg-gff-path"); });
    if ($("btn-stg-clear-gff")) $("btn-stg-clear-gff").addEventListener("click", () => { $("stg-gff-path").value = ""; markAnnotationManual("stg-gff-path"); });
    if ($("btn-stg-clear-vector")) $("btn-stg-clear-vector").addEventListener("click", () => { $("stg-vector-path").value = ""; });

    if ($("btn-stg-add-sample")) {
      $("btn-stg-add-sample").addEventListener("click", () => {
        const st = getSetupTransgeneState();
        st.samples.push({ name: `Line_${st.samples.length + 1}`, alignment_path: "", fastq_r1: "", fastq_r2: "" });
        renderSetupTransgeneSamples();
      });
    }
    if ($("btn-stg-pick-samples")) {
      $("btn-stg-pick-samples").addEventListener("click", async () => {
        try {
          const paths = await pickNativeMultiFiles(
            t("多选待检株系 FASTQ (R1+R2 自动配对) 或 BAM/SAM", "Select line FASTQ (auto-paired R1/R2) or BAM/SAM")
          );
          if (!paths || !paths.length) return;
          const res = await apiFetch("/api/transgene/pair-files", {
            method: "POST",
            body: JSON.stringify({ paths }),
          });
          const st = getSetupTransgeneState();
          const paired = res.samples || [];
          if (!paired.length) {
            toast("未能从所选文件中识别出有效 FASTQ / BAM 样本", "info");
            return;
          }
          st.samples.push(...paired.map((s) => ({
            name: s.name || "Line",
            alignment_path: s.alignment_path || "",
            fastq_r1: s.fastq_r1 || "",
            fastq_r2: s.fastq_r2 || "",
          })));
          renderSetupTransgeneSamples();
          toast(`已自动配对并添加 ${paired.length} 个待检株系`, "ok");
          void autoDetectSetupTransgeneDataType(res.data_type_detection || null);
        } catch (err) {
          toast(err.message || "自动配对失败", "error");
        }
      });
    }
    if ($("stg-work-drive")) {
      $("stg-work-drive").addEventListener("change", (ev) => {
        setSelectedWorkDrive(ev.target.value || "auto");
      });
    }
    if ($("btn-stg-add-custom-seq")) {
      $("btn-stg-add-custom-seq").addEventListener("click", () => {
        const st = getSetupTransgeneState();
        st.customSeqs.push({ name: `Custom_${st.customSeqs.length + 1}`, sequence: "" });
        renderSetupTransgeneCustomSeqs();
      });
    }
    if ($("btn-stg-toggle-panel") && $("stg-panel-drawer")) {
      $("btn-stg-toggle-panel").addEventListener("click", async () => {
        const drawer = $("stg-panel-drawer");
        const willOpen = drawer.classList.contains("hidden");
        drawer.classList.toggle("hidden", !willOpen);
        if (willOpen) {
          await loadAndRenderTransgenePanel("stg");
        }
      });
    }
    if ($("btn-stg-demo")) {
      $("btn-stg-demo").addEventListener("click", async () => {
        try {
          const res = await apiFetch("/api/transgene/demo?start=false", { method: "POST" });
          const cfg = res.config || res;
          fillSetupTransgeneFromConfig(cfg);
          toast("已载入 4 株系转基因残留标准示例，可调整参数后开始检测", "ok");
        } catch (err) {
          toast(err.message || "载入示例失败", "error");
        }
      });
    }
    if ($("btn-stg-reset")) {
      $("btn-stg-reset").addEventListener("click", () => resetSetupTransgeneForm(false));
    }
    if ($("btn-stg-start")) {
      $("btn-stg-start").addEventListener("click", async () => {
        const refPath = ($("stg-ref-path")?.value || "").trim();
        const gffPathStg = ($("stg-gff-path")?.value || "").trim();
        if (!refPath || !gffPathStg) {
          toast(
            !refPath && !gffPathStg
              ? t("请先同时选择宿主参考基因组 FASTA 与基因注释 GFF3/GTF（缺一不可）", "Select both host Reference FASTA and GFF3/GTF annotation first")
              : !refPath
                ? t("请先选择宿主参考基因组 FASTA 文件", "Select host Reference FASTA first")
                : t("请先选择宿主基因注释 GFF3/GTF 文件（缺一不可）", "Select host GFF3/GTF annotation first"),
            "error"
          );
          return;
        }
        const st = getSetupTransgeneState();
        const validSamples = st.samples.filter((s) => (s.alignment_path || "").trim() || ((s.fastq_r1 || "").trim() && (s.fastq_r2 || "").trim()));
        if (!validSamples.length) {
          toast(t("请至少添加一个含 BAM/SAM 或双端 FASTQ 的待检株系", "Add at least one line with BAM/SAM or paired FASTQ"), "error");
          return;
        }
        const cleanedCustomSeqs = [];
        for (let i = 0; i < (st.customSeqs || []).length; i++) {
          const item = st.customSeqs[i] || {};
          const cname = String(item.name || "").trim() || `Custom_${i + 1}`;
          const cseq = cleanTgSeqText(item.sequence);
          if (!cseq) continue;
          const vSeq = validateCustomDnaSequence(cseq, t);
          if (!vSeq.ok) {
            toast(`${t(`自定义序列「${cname}」`, `Custom sequence "${cname}"`)}: ${vSeq.error}`, "error");
            return;
          }
          cleanedCustomSeqs.push({ name: cname, sequence: vSeq.seq });
        }
        const vecPathStg = ($("stg-vector-path")?.value || "").trim() || null;
        const useBuiltinStg = Boolean($("stg-use-builtin-panel")?.checked);
        if (!vecPathStg && !cleanedCustomSeqs.length && !useBuiltinStg) {
          toast(t("请上传载体序列、添加自定义序列，或启用内置 46 元件库", "Provide a vector file, custom sequence, or enable the 46-element panel"), "error");
          return;
        }
        const stgDrive = ($("stg-work-drive")?.value || state.selectedWorkDrive || $("tg-work-drive")?.value || "auto").trim();
        const rawStgPad = parseInt($("stg-host-pad-bp")?.value ?? "100", 10);
        const rawStgRatio = parseFloat($("stg-host-exclude-ratio")?.value ?? "0.5");
        const payload = {
          name: ($("stg-job-name")?.value || "").trim(),
          ref_path: refPath,
          gff_path: gffPathStg,
          vector_fasta_path: vecPathStg,
          custom_elements: cleanedCustomSeqs,
          use_builtin_tdna_panel: useBuiltinStg,
          wt_alignment_path: ($("stg-wt-align")?.value || "").trim() || null,
          wt_fastq_r1: ($("stg-wt-r1")?.value || "").trim() || null,
          wt_fastq_r2: ($("stg-wt-r2")?.value || "").trim() || null,
          data_type: $("stg-data-type")?.value === "raw" ? "raw" : "clean",
          threads: Math.max(0, Math.min(128, parseIntSafe($("stg-threads")?.value, 0))),
          dedup_pcr: Boolean($("stg-dedup-pcr")?.checked),
          host_mask_pad_bp: Number.isFinite(rawStgPad) ? Math.max(0, Math.min(500, rawStgPad)) : 100,
          host_endogenous_exclude_ratio: Number.isFinite(rawStgRatio) ? Math.max(0.1, Math.min(1.0, rawStgRatio)) : 0.5,
          work_drive: stgDrive && stgDrive !== "auto" ? stgDrive : null,
          out_format: $("stg-format")?.value || "png",
          dpi: Math.max(72, Math.min(600, parseIntSafe($("stg-dpi")?.value, 300))),
          samples: validSamples.map((s, idx) => ({
            name: (s.name || "").trim() || `Line_${idx + 1}`,
            alignment_path: (s.alignment_path || "").trim() || null,
            fastq_r1: (s.fastq_r1 || "").trim() || null,
            fastq_r2: (s.fastq_r2 || "").trim() || null,
          })),
        };
        const stgNeedsFq = Boolean(payload.wt_fastq_r1 && payload.wt_fastq_r2) || payload.samples.some((s) => s.fastq_r1 && s.fastq_r2);
        const stgNeedsBam = Boolean((payload.wt_alignment_path || "").toLowerCase().endsWith(".bam")) || payload.samples.some((s) => (s.alignment_path || "").toLowerCase().endsWith(".bam"));
        if (!(await ensureTransgeneEnvReady(stgNeedsFq, stgNeedsBam, payload.data_type))) return;
        const btn = $("btn-stg-start");
        btn.disabled = true;
        try {
          const data = await apiFetch("/api/transgene/jobs", {
            method: "POST",
            body: JSON.stringify(payload),
          });
          resetSetupTransgeneForm(true);
          await refreshJobList();
          toastJobSubmitted(data?.job, t("转基因残留检测任务已提交", "Transgene screening job submitted"));
          if (data?.job?.id) selectJob(data.job.id, true);
        } catch (err) {
          toast(err.message || "提交转基因任务失败", "error");
        } finally {
          btn.disabled = false;
        }
      });
    }
  }

  function renderCompareEditingPanel(cmp) {
    const panel = $("cmp-editing-panel");
    if (!panel) return;
    const ev = cmp?.editing_verification;
    if (!ev || !ev.enabled || !(ev.targets || []).length) {
      panel.classList.add("hidden");
      panel.innerHTML = "";
      return;
    }
    panel.classList.remove("hidden");
    const badgeCls = (st) => (
      st === "EDITED_HOM" ? "hom"
        : st === "EDITED_HET" ? "het"
          : st === "UNEDITED" ? "uned"
            : st === "FLANKING_SNP_ONLY" || st === "LOW_COVERAGE" || st === "NO_COVERAGE" ? "miss"
              : "miss"
    );
    const rowsHtml = (ev.targets || []).map((tg) => {
      const posTxt = tg.chrom && tg.chrom !== "-" ? `${tg.chrom}:${tg.start}-${tg.end} (${tg.strand})` : (tg.locus_input || "-");
      const noteHtml = tg.phasing_note ? `<div style="font-size:11px;color:#64748B;margin-top:2px;">${escapeHtml(tg.phasing_note)}</div>` : "";
      return `
        <tr>
          <td><strong>${escapeHtml(tg.name)}</strong></td>
          <td><code>${escapeHtml(tg.sgrna || "-")}</code>${tg.pam ? ` <span class="mini-tag">${escapeHtml(tg.pam)}</span>` : ""}</td>
          <td><span class="cmp-edit-badge ${badgeCls(tg.status)}">${escapeHtml(tg.status_label || tg.status)}</span></td>
          <td><code>${escapeHtml(posTxt)}</code></td>
          <td class="tabular">${tg.n_variants ?? 0}${tg.has_lof_or_frameshift ? ` <span class="mini-tag" style="background:#FEE2E2;color:#B91C1C;">LOF/移码</span>` : ""}</td>
          <td style="max-width:340px;white-space:normal;font-size:12px;">${escapeHtml(tg.variants_summary || "-")}${noteHtml}</td>
        </tr>`;
    }).join("");
    panel.innerHTML = `
      <div class="cmp-editing-card">
        <div class="cmp-editing-head">
          <div>
            <strong>${escapeHtml(t(
              `🧬 基因编辑靶点验证结果（优先展示）· 共 ${ev.n_targets ?? (ev.targets || []).length} 个靶点，${ev.n_edited ?? 0} 个编辑成功`,
              `🧬 Gene-Editing Target Verification · ${ev.n_edited ?? 0} / ${ev.n_targets ?? (ev.targets || []).length} Targets Edited`
            ))}</strong>
            <div class="cmp-editing-badges" style="margin-top:6px;">
              <span class="cmp-edit-badge hom">${escapeHtml(t(`纯合编辑 ${ev.n_edited_hom ?? 0}`, `Hom Edited ${ev.n_edited_hom ?? 0}`))}</span>
              <span class="cmp-edit-badge het">${escapeHtml(t(`杂合/嵌合 ${ev.n_edited_het ?? 0}`, `Het/Candidate ${ev.n_edited_het ?? 0}`))}</span>
              <span class="cmp-edit-badge uned">${escapeHtml(t(`未编辑 ${ev.n_unedited ?? 0}`, `Unedited ${ev.n_unedited ?? 0}`))}</span>
              ${(ev.n_flanking_only ?? 0) > 0 ? `<span class="cmp-edit-badge miss">${escapeHtml(t(`仅旁侧SNP ${ev.n_flanking_only}`, `Flanking SNP Only ${ev.n_flanking_only}`))}</span>` : ""}
              ${(ev.n_no_coverage ?? 0) > 0 ? `<span class="cmp-edit-badge miss">${escapeHtml(t(`零覆盖 ${ev.n_no_coverage}`, `No Coverage ${ev.n_no_coverage}`))}</span>` : ""}
              ${(ev.n_low_coverage ?? 0) > 0 ? `<span class="cmp-edit-badge miss">${escapeHtml(t(`低覆盖 ${ev.n_low_coverage}`, `Low Coverage ${ev.n_low_coverage}`))}</span>` : ""}
              ${(ev.n_not_found ?? 0) > 0 ? `<span class="cmp-edit-badge miss">${escapeHtml(t(`未定位 ${ev.n_not_found}`, `Not Found ${ev.n_not_found}`))}</span>` : ""}
            </div>
          </div>
          ${cmp.editing_csv_url ? `<a href="${escapeHtml(cmp.editing_csv_url)}" download="editing_targets_summary.csv" class="btn btn-secondary btn-xs">⬇ ${escapeHtml(t("导出靶点验证表 (.csv)", "Export Targets (.csv)"))}</a>` : ""}
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>${escapeHtml(t("靶点名称", "Target"))}</th>
                <th>${escapeHtml(t("sgRNA / PAM", "sgRNA / PAM"))}</th>
                <th>${escapeHtml(t("编辑状态", "Status"))}</th>
                <th>${escapeHtml(t("基因组定位", "Genomic Locus"))}</th>
                <th>${escapeHtml(t("窗口变异数", "Variants"))}</th>
                <th>${escapeHtml(t("突变详情", "Variant Detail"))}</th>
              </tr>
            </thead>
            <tbody>${rowsHtml}</tbody>
          </table>
        </div>
      </div>`;
  }

  function cleanTgSeqText(raw) {
    return String(raw || "")
      .split(/\r?\n/)
      .filter((ln) => !ln.trim().startsWith(">"))
      .join("")
      .replace(/\s+/g, "")
      .toUpperCase();
  }

  function getValidTgCustomElements() {
    const out = [];
    for (let i = 0; i < (state.transgene.customElements || []).length; i++) {
      const item = state.transgene.customElements[i] || {};
      const seq = cleanTgSeqText(item.sequence);
      if (seq.length >= 20) {
        out.push({
          name: String(item.name || "").trim() || `CustomSeq_${i + 1}`,
          sequence: seq,
        });
      }
    }
    return out;
  }

  function syncTgDtypeButtons() {
    const val = state.transgene.dataType || "clean";
    if ($("tg-data-type")) $("tg-data-type").value = val;
    document.querySelectorAll("#tg-dtype-seg [data-tg-dtype]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tgDtype === val);
    });
  }

  function renderTgCustomSeqRows() {
    const wrap = $("tg-custom-seqs-list");
    if (!wrap) return;
    const rows = state.transgene.customElements || [];
    if (!rows.length) {
      wrap.innerHTML = `<div class="muted" style="font-size:11.5px;">${escapeHtml(t("未添加自定义序列单元；如需排查特定启动子/报告基因/sgRNA 片段，可点击右上角「+ 添加自定义序列」。", "No custom sequence units added. Click '+ Add Custom Sequence' above to paste specific vector/element DNA sequences."))}</div>`;
      return;
    }
    wrap.innerHTML = rows
      .map((item, idx) => {
        const cleaned = cleanTgSeqText(item.sequence);
        return `
          <div class="tg-custom-seq-card" data-tg-cseq-idx="${idx}">
            <div class="tg-custom-seq-top">
              <input type="text" class="tg-custom-seq-name" data-tg-cseq-name="${idx}" value="${escapeHtml(item.name || `CustomSeq_${idx + 1}`)}" placeholder="${escapeHtml(t("元件/序列名称 (如 OsUbi_Cas9)", "Element / sequence name"))}" />
              <span class="tg-custom-seq-bp" data-tg-cseq-bp="${idx}">${cleaned.length} bp</span>
              <button type="button" class="btn btn-ghost btn-xs" data-tg-cseq-del="${idx}" title="${escapeHtml(t("删除该序列", "Remove sequence"))}">×</button>
            </div>
            <textarea class="tg-custom-seq-input" data-tg-cseq-seq="${idx}" placeholder="${escapeHtml(t("粘贴 DNA 序列（A/C/G/T/N，至少 20 bp，可含 FASTA 标题行或换行）", "Paste DNA sequence (A/C/G/T/N, >= 20 bp; FASTA header & line breaks allowed)"))}">${escapeHtml(item.sequence || "")}</textarea>
          </div>`;
      })
      .join("");
    wrap.querySelectorAll("[data-tg-cseq-name]").forEach((inp) => {
      inp.addEventListener("input", () => {
        const i = Number(inp.dataset.tgCseqName);
        if (state.transgene.customElements[i]) {
          state.transgene.customElements[i].name = inp.value;
          updateReadinessChecklist();
        }
      });
    });
    wrap.querySelectorAll("[data-tg-cseq-seq]").forEach((ta) => {
      ta.addEventListener("input", () => {
        const i = Number(ta.dataset.tgCseqSeq);
        if (!state.transgene.customElements[i]) return;
        state.transgene.customElements[i].sequence = ta.value;
        const bpEl = wrap.querySelector(`[data-tg-cseq-bp="${i}"]`);
        if (bpEl) bpEl.textContent = `${cleanTgSeqText(ta.value).length} bp`;
        updateReadinessChecklist();
        syncExpressSendButton();
      });
    });
    wrap.querySelectorAll("[data-tg-cseq-del]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const i = Number(btn.dataset.tgCseqDel);
        state.transgene.customElements.splice(i, 1);
        renderTgCustomSeqRows();
        updateReadinessChecklist();
        syncExpressSendButton();
      });
    });
  }

  function bindTransgeneBoxEvents() {
    const tg = state.transgene;
    if ($("tg-ref-path")) {
      $("tg-ref-path").addEventListener("input", () => {
        tg.refPath = $("tg-ref-path").value.trim();
        renderTgRefHubPills();
        updateReadinessChecklist();
        syncExpressSendButton();
      });
      $("tg-ref-path").addEventListener("change", () => {
        const value = $("tg-ref-path").value.trim();
        tg.refPath = value;
        syncTransgeneGffAuto(value);
      });
    }
    if ($("tg-gff-path")) {
      $("tg-gff-path").addEventListener("input", () => {
        markAnnotationManual("tg-gff-path");
        tg.gffPath = $("tg-gff-path").value.trim();
        updateReadinessChecklist();
        syncExpressSendButton();
      });
    }
    if ($("tg-vector-path")) {
      $("tg-vector-path").addEventListener("input", () => {
        tg.vectorPath = $("tg-vector-path").value.trim();
        updateReadinessChecklist();
        syncExpressSendButton();
      });
    }
    if ($("tg-use-builtin-panel")) {
      $("tg-use-builtin-panel").addEventListener("change", () => {
        tg.useBuiltinTdnaPanel = $("tg-use-builtin-panel").checked;
        updateReadinessChecklist();
        syncExpressSendButton();
      });
    }
    if ($("tg-data-type")) {
      $("tg-data-type").addEventListener("change", () => {
        tg.dataType = $("tg-data-type").value || "clean";
        tg.dataTypeOverride = tg.dataType;
        syncTgDtypeButtons();
        renderDataTypeAutoNotice("tg-dtype-auto-notice", tg.dataTypeDetection, tg.dataType, true);
      });
    }
    if ($("tg-dtype-seg")) {
      $("tg-dtype-seg").addEventListener("click", (ev) => {
        const btn = ev.target.closest("[data-tg-dtype]");
        if (!btn) return;
        tg.dataType = btn.dataset.tgDtype || "clean";
        tg.dataTypeOverride = tg.dataType;
        syncTgDtypeButtons();
        renderDataTypeAutoNotice("tg-dtype-auto-notice", tg.dataTypeDetection, tg.dataType, true);
      });
    }
    if ($("btn-tg-add-custom-seq")) {
      $("btn-tg-add-custom-seq").addEventListener("click", () => {
        if (!Array.isArray(tg.customElements)) tg.customElements = [];
        const nextIdx = tg.customElements.length + 1;
        tg.customElements.push({ name: `CustomSeq_${nextIdx}`, sequence: "" });
        renderTgCustomSeqRows();
        updateReadinessChecklist();
        syncExpressSendButton();
      });
    }
    if ($("btn-tg-open-hub")) {
      $("btn-tg-open-hub").addEventListener("click", () => {
        openGenomeModal("express_transgene");
      });
    }
    if ($("btn-tg-pick-ref")) {
      $("btn-tg-pick-ref").addEventListener("click", async () => {
        const p = await pickNativeFile("fasta", tg.refPath);
        if (!p) return;
        tg.refPath = p;
        if ($("tg-ref-path")) $("tg-ref-path").value = p;
        await syncTransgeneGffAuto(p);
        renderTgRefHubPills();
        updateReadinessChecklist();
        syncExpressSendButton();
      });
    }
    if ($("btn-tg-pick-gff")) {
      $("btn-tg-pick-gff").addEventListener("click", async () => {
        const p = await pickNativeFile("gff", tg.gffPath || tg.refPath);
        if (!p) return;
        tg.gffPath = p;
        if ($("tg-gff-path")) {
          $("tg-gff-path").value = p;
          markAnnotationManual("tg-gff-path");
        }
        updateReadinessChecklist();
        syncExpressSendButton();
      });
    }
    if ($("btn-tg-pick-vector")) {
      $("btn-tg-pick-vector").addEventListener("click", async () => {
        const p = await pickNativeFile("vector", tg.vectorPath);
        if (!p) return;
        tg.vectorPath = p;
        if ($("tg-vector-path")) $("tg-vector-path").value = p;
        updateReadinessChecklist();
        syncExpressSendButton();
      });
    }
    if ($("tg-wt-tabs")) {
      $("tg-wt-tabs").addEventListener("click", (ev) => {
        const tab = ev.target.closest(".wt-mode-tab");
        if (!tab) return;
        tg.wtTab = tab.dataset.tgWtTab || "file";
        renderTgWtSlot();
      });
    }
    if ($("btn-tg-pick-wt")) {
      $("btn-tg-pick-wt").addEventListener("click", async () => {
        const paths = await pickNativeMultiFiles(t("选择野生型对照双端 FASTQ (R1+R2) 或 BAM/SAM", "Select WT paired FASTQ or BAM/SAM"));
        if (!paths || !paths.length) return;
        try {
          const paired = await apiFetch("/api/transgene/pair-files", { method: "POST", body: JSON.stringify({ paths }) });
          const first = (paired.samples || [])[0];
          if (first && first.fastq_r1 && first.fastq_r2) {
            tg.wtFastqR1 = first.fastq_r1;
            tg.wtFastqR2 = first.fastq_r2;
            tg.wtPath = "";
          } else {
            tg.wtPath = first?.alignment_path || paths[0];
            tg.wtFastqR1 = "";
            tg.wtFastqR2 = "";
          }
          renderTgWtSlot();
          updateReadinessChecklist();
          syncExpressSendButton();
          void autoDetectTransgeneExpressDataType(paired.data_type_detection || null);
        } catch (err) {
          toast(err.message, "error");
        }
      });
    }
    if ($("btn-tg-pick-multi-samples")) {
      $("btn-tg-pick-multi-samples").addEventListener("click", async () => {
        const paths = await pickNativeMultiFiles(t("多选待检株系 FASTQ (R1+R2 自动配对) 或 BAM/SAM", "Select line FASTQ (auto-paired R1/R2) or BAM/SAM"));
        if (!paths || !paths.length) return;
        try {
          const paired = await apiFetch("/api/transgene/pair-files", { method: "POST", body: JSON.stringify({ paths }) });
          if (paired.samples && paired.samples.length) {
            tg.samples = paired.samples.map((s) => ({
              name: s.name || "Line",
              path: s.alignment_path || "",
              fastq_r1: s.fastq_r1 || "",
              fastq_r2: s.fastq_r2 || "",
            }));
          }
          renderTgSampleRows();
          renderTgWtSlot();
          updateReadinessChecklist();
          syncExpressSendButton();
          void autoDetectTransgeneExpressDataType(paired.data_type_detection || null);
        } catch (err) {
          toast(err.message, "error");
        }
      });
    }
    if ($("btn-tg-add-sample")) {
      $("btn-tg-add-sample").addEventListener("click", () => {
        const nextIdx = (tg.samples?.length || 0) + 1;
        tg.samples.push({ name: `Line_T1_${String(nextIdx).padStart(2, "0")}`, path: "", fastq_r1: "", fastq_r2: "" });
        renderTgSampleRows();
        syncExpressSendButton();
      });
    }
    if ($("btn-tg-toggle-panel")) {
      $("btn-tg-toggle-panel").addEventListener("click", async () => {
        const drawer = $("tg-panel-drawer");
        if (!drawer) return;
        const willOpen = drawer.classList.contains("hidden");
        drawer.classList.toggle("hidden", !willOpen);
        if (willOpen) {
          await loadAndRenderTransgenePanel("tg");
        }
      });
    }
    if ($("btn-tg-run-demo")) {
      $("btn-tg-run-demo").addEventListener("click", () => runTransgeneDemo());
    }
    if ($("tg-work-drive")) {
      $("tg-work-drive").addEventListener("change", (ev) => {
        setSelectedWorkDrive(ev.target.value || "auto");
      });
    }
    if ($("tg-dedup-pcr")) {
      $("tg-dedup-pcr").addEventListener("change", (ev) => { state.transgene.dedupPcr = Boolean(ev.target.checked); });
    }
    if ($("tg-host-pad-bp")) {
      $("tg-host-pad-bp").addEventListener("change", (ev) => {
        const rawPad = parseInt(ev.target.value, 10);
        state.transgene.hostMaskPadBp = Number.isFinite(rawPad) ? Math.max(0, Math.min(500, rawPad)) : 100;
      });
    }
    if ($("tg-host-exclude-ratio")) {
      $("tg-host-exclude-ratio").addEventListener("change", (ev) => { state.transgene.hostExcludeRatio = Math.max(0.1, Math.min(1.0, parseFloatSafe(ev.target.value, 0.5))); });
    }
    if ($("btn-tg-go-pro")) {
      $("btn-tg-go-pro").addEventListener("click", () => {
        const tgNow = state.transgene;
        const activeSamples = (tgNow.samples || [])
          .filter((s) => (s.path || "").trim() || ((s.fastq_r1 || "").trim() && (s.fastq_r2 || "").trim()))
          .map((s, idx) => ({
            name: (s.name || "").trim() || `Line_${idx + 1}`,
            alignment_path: (s.path || "").trim(),
            fastq_r1: (s.fastq_r1 || "").trim(),
            fastq_r2: (s.fastq_r2 || "").trim(),
          }));
        fillSetupTransgeneFromConfig({
          ref_path: tgNow.refPath || "",
          gff_path: tgNow.gffPath || "",
          vector_fasta_path: tgNow.vectorPath || "",
          wt_alignment_path: tgNow.wtPath || "",
          wt_fastq_r1: tgNow.wtFastqR1 || "",
          wt_fastq_r2: tgNow.wtFastqR2 || "",
          use_builtin_tdna_panel: tgNow.useBuiltinTdnaPanel !== false,
          data_type: tgNow.dataType || "clean",
          dedup_pcr: Boolean(tgNow.dedupPcr),
          host_mask_pad_bp: tgNow.hostMaskPadBp ?? 100,
          host_endogenous_exclude_ratio: tgNow.hostExcludeRatio ?? 0.5,
          work_drive: ($("tg-work-drive")?.value || state.selectedWorkDrive || "auto"),
          samples: activeSamples,
          custom_elements: (tgNow.customElements || []).map((c, idx) => ({
            name: c.name || `CustomSeq_${idx + 1}`,
            sequence: c.sequence || "",
          })),
        });
        setSetupMode("transgene");
        switchView("setup");
      });
    }
    if ($("btn-setup-jump-twogenomes")) {
      $("btn-setup-jump-twogenomes").addEventListener("click", () => {
        state.express.intent = "compare";
        state.express.genomeCompare = true;
        state.express.singleBulk = false;
        state.express.isPlus = false;
        syncExpressSingleBulkSlotUI();
        renderExpressGenomePairUI();
        renderExpressAnalysisUI();
        if ($("express-genome-more-opts")) $("express-genome-more-opts").open = true;
        switchView("home");
      });
    }
  }

  async function runTransgeneDemo() {
    const demoDropdown = $("express-demo-dropdown");
    if (demoDropdown) demoDropdown.open = false;
    if (state.transgene.submitting || state.express.demoBusy) return;
    state.express.genomeCompare = false;
    state.transgene.submitting = true;
    state.express.demoBusy = true;
    syncExpressSendButton();
    try {
      const data = await apiFetch("/api/transgene/demo?start=true", { method: "POST" });
      await refreshJobList();
      if (data.job?.id) {
        selectJob(data.job.id, true);
        switchView("monitor");
        toastJobSubmitted(data.job, t("已一键启动 4 株水稻转基因与 T-DNA 检测示例！", "Started 4-line rice transgene & T-DNA demo!"));
      }
    } catch (err) {
      toast(t(`转基因示例启动失败：${err.message}`, `Demo failed: ${err.message}`), "error");
    } finally {
      state.transgene.submitting = false;
      state.express.demoBusy = false;
      syncExpressSendButton();
    }
  }

  function transgeneNeedsFastq(tg = state.transgene) {
    const hasWtFq = Boolean(tg?.wtFastqR1 && tg?.wtFastqR2);
    const hasSampleFq = (tg?.samples || []).some((s) => s.fastq_r1 && s.fastq_r2);
    return hasWtFq || hasSampleFq;
  }

  function transgeneNeedsBam(tg = state.transgene) {
    const hasWtBam = Boolean((tg?.wtPath || "").toLowerCase().endsWith(".bam"));
    const hasSampleBam = (tg?.samples || []).some((s) => (s.path || s.alignment_path || "").toLowerCase().endsWith(".bam"));
    return hasWtBam || hasSampleBam;
  }

  async function ensureTransgeneEnvReady(needsFq, needsBam, dataType) {
    if (!needsFq && !needsBam) return true;
    if (state.upstreamSetupStarting || state.upstreamSetupStatus?.state === "running") {
      toast(t("本机生信环境正在配置，请稍候完成后再提交。", "Local tools are being configured. Please wait and try again."), "info");
      return false;
    }
    let env = state.upstreamEnv;
    if (state.upstreamEnvLoading || state.upstreamEnvError || !env) {
      env = await loadUpstreamEnv(true, true);
    }
    const tools = env?.tools || {};
    const ready = Boolean(env && (env.is_windows === false || env.wsl_ready))
      && Boolean(tools.samtools)
      && (!needsFq || (Boolean(tools.minibwa || tools.bwa || tools["bwa-mem2"]) && (dataType !== "raw" || Boolean(tools.fastp))));
    if (!ready) {
      await startWslAutoSetup(false);
      return false;
    }
    return true;
  }

  function resetTransgeneExpressForm(silent = true) {
    const tg = state.transgene;
    tg.refPath = "";
    tg.gffPath = "";
    tg.vectorPath = "";
    tg.customElements = [];
    tg.useBuiltinTdnaPanel = true;
    tg.wtTab = "file";
    tg.wtPath = "";
    tg.wtFastqR1 = "";
    tg.wtFastqR2 = "";
    tg.dataType = "clean";
    tg.dataTypeOverride = null;
    tg.dataTypeDetection = null;
    tg.dedupPcr = true;
    tg.hostMaskPadBp = 100;
    tg.hostExcludeRatio = 0.5;
    tg.samples = [{ name: "Line_T1_01", path: "", fastq_r1: "", fastq_r2: "" }];
    ["tg-ref-path", "tg-gff-path", "tg-vector-path"].forEach((id) => {
      if ($(id)) $(id).value = "";
    });
    if ($("tg-gff-path")) $("tg-gff-path").dataset.autoMatched = "false";
    if ($("tg-use-builtin-panel")) $("tg-use-builtin-panel").checked = true;
    if ($("tg-dedup-pcr")) $("tg-dedup-pcr").checked = true;
    if ($("tg-host-pad-bp")) $("tg-host-pad-bp").value = "100";
    if ($("tg-host-exclude-ratio")) $("tg-host-exclude-ratio").value = "0.50";
    if ($("tg-more-opts")) $("tg-more-opts").open = false;
    if ($("tg-panel-drawer")) $("tg-panel-drawer").classList.add("hidden");
    renderDataTypeAutoNotice("tg-dtype-auto-notice", null, "clean", false);
    renderTgRefHubPills();
    renderTgWtSlot();
    renderTgSampleRows();
    renderTgCustomSeqRows();
    syncTgDtypeButtons();
    renderReusableBamPills();
    renderExpressChecklist();
    syncExpressSendButton();
    if (!silent) toast(t("已清空转基因检测表单", "Cleared transgene screening form"), "info");
  }

  async function submitTransgeneJob() {
    const tg = state.transgene;
    const readySamples = (tg.samples || []).filter((s) => s.path || (s.fastq_r1 && s.fastq_r2));
    if (!tg.refPath || !tg.gffPath || !readySamples.length) {
      toast(
        !tg.refPath || !tg.gffPath
          ? t("请先同时选择宿主参考基因组 FASTA 与基因注释 GFF3/GTF（缺一不可）", "Select both host Reference FASTA and GFF3/GTF annotation first")
          : t("请先选择待检株系文件", "Select line files first"),
        "error"
      );
      return;
    }
    const envOk = await ensureTransgeneEnvReady(transgeneNeedsFastq(tg), transgeneNeedsBam(tg), tg.dataType || "clean");
    if (!envOk) return;
    tg.submitting = true;
    state.express.sending = true;
    syncExpressSendButton();
    try {
      const tgDrive = ($("tg-work-drive")?.value || state.selectedWorkDrive || "auto").trim();
      const payload = {
        name: `TransgeneAudit_${readySamples.length}Lines`,
        ref_path: tg.refPath,
        gff_path: tg.gffPath || null,
        vector_fasta_path: tg.vectorPath || null,
        custom_elements: getValidTgCustomElements(),
        use_builtin_tdna_panel: Boolean(tg.useBuiltinTdnaPanel),
        wt_alignment_path: tg.wtPath || null,
        wt_fastq_r1: tg.wtFastqR1 || null,
        wt_fastq_r2: tg.wtFastqR2 || null,
        data_type: tg.dataType || "clean",
        dedup_pcr: Boolean($("tg-dedup-pcr") ? $("tg-dedup-pcr").checked : tg.dedupPcr),
        host_mask_pad_bp: (() => {
          const rawPad = parseInt($("tg-host-pad-bp") ? $("tg-host-pad-bp").value : String(tg.hostMaskPadBp ?? 100), 10);
          return Number.isFinite(rawPad) ? Math.max(0, Math.min(500, rawPad)) : 100;
        })(),
        host_endogenous_exclude_ratio: (() => {
          const rawR = parseFloat($("tg-host-exclude-ratio") ? $("tg-host-exclude-ratio").value : String(tg.hostExcludeRatio ?? 0.5));
          return Number.isFinite(rawR) ? Math.max(0.1, Math.min(1.0, rawR)) : 0.5;
        })(),
        work_drive: tgDrive && tgDrive !== "auto" ? tgDrive : null,
        samples: readySamples.map((s, i) => ({
          name: s.name || `Line_${i + 1}`,
          alignment_path: s.path || null,
          fastq_r1: s.fastq_r1 || null,
          fastq_r2: s.fastq_r2 || null,
        })),
      };
      const data = await apiFetch("/api/transgene/jobs", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      resetTransgeneExpressForm(true);
      await refreshJobList();
      if (data.job?.id) {
        selectJob(data.job.id, true);
        switchView("monitor");
        toastJobSubmitted(data.job, t("转基因与 T-DNA 检测任务已提交！", "Transgene & T-DNA screening job submitted!"));
      }
    } catch (err) {
      toast(t(`提交失败：${err.message}`, `Submit failed: ${err.message}`), "error");
    } finally {
      tg.submitting = false;
      state.express.sending = false;
      syncExpressSendButton();
    }
  }

  function renderTransgeneResults(res) {
    const tg = res?.transgene || {};
    const jobId = res?.job?.id || "";
    if (jobId && state.tgFilterJobId !== jobId) {
      state.tgFilterJobId = jobId;
      state.tgVerdictFilter = "ALL";
      state.tgSearch = "";
      if ($("tg-filter-search")) $("tg-filter-search").value = "";
      document.querySelectorAll("#tg-verdict-pills .filter-pill").forEach((b) => {
        b.classList.toggle("active", b.dataset.tgVerdict === "ALL");
      });
    }
    const allRows = tg.tdna_screening || [];
    const allInsRows = tg.insertion_loci || [];
    const allElemRows = tg.detected_elements || [];
    const nLines = tg.n_samples ?? allRows.length;
    const nPass = tg.n_transgene_free ?? allRows.filter((r) => r.verdict === "PASS").length;
    const nWarn = tg.n_warning ?? allRows.filter((r) => r.verdict === "WARNING").length;
    const nFail = tg.n_transgene_present ?? allRows.filter((r) => r.verdict === "FAIL").length;

    const fmtTgHostGene = (l) => {
      const g = String(l?.gene || "").trim();
      const sym = String(l?.gene_symbol || "").trim();
      if (!g || g === "-") return sym || "—";
      return sym && !g.toLowerCase().includes(sym.toLowerCase()) ? `${g} (${sym})` : g;
    };
    const vFilter = state.tgVerdictFilter || "ALL";
    const kw = (state.tgSearch || "").trim().toLowerCase();
    const rows = allRows.filter((r) => {
      if (vFilter !== "ALL" && String(r.verdict || "").toUpperCase() !== vFilter) return false;
      if (!kw) return true;
      const insHay = (r.insertion_loci || []).map((l) => `${l.chrom || ""} ${l.pos || ""} ${l.gene || ""} ${l.gene_symbol || ""} ${l.gene_aliases || ""} ${l.gene_pheno_summary || ""} ${l.locus_note || ""}`).join(" ");
      const hay = `${r.sample || ""} ${r.verdict || ""} ${r.status_label || ""} ${r.detected_elements_summary || ""} ${insHay}`.toLowerCase();
      return hay.includes(kw);
    });
    const matchedSamples = new Set(rows.map((r) => String(r.sample || "")));
    const hasFilter = vFilter !== "ALL" || Boolean(kw);
    const insRows = hasFilter
      ? allInsRows.filter((l) => {
          if (vFilter !== "ALL" && !matchedSamples.has(String(l.sample || ""))) return false;
          if (!kw) return true;
          const hay = `${l.sample || ""} ${l.chrom || ""} ${l.pos || ""} ${l.gene || ""} ${l.gene_symbol || ""} ${l.gene_aliases || ""} ${l.gene_pheno_summary || ""} ${l.locus_note || ""}`.toLowerCase();
          return hay.includes(kw) || matchedSamples.has(String(l.sample || ""));
        })
      : allInsRows;
    const elemRows = hasFilter
      ? allElemRows.filter((el) => {
          if (vFilter !== "ALL" && !matchedSamples.has(String(el.sample || ""))) return false;
          if (!kw) return true;
          const hay = `${el.sample || ""} ${el.element_id || ""} ${el.name_zh || ""} ${el.name_en || ""} ${el.category_zh || ""} ${el.annotation_zh || ""}`.toLowerCase();
          return hay.includes(kw) || matchedSamples.has(String(el.sample || ""));
        })
      : allElemRows;

    if ($("tg-filter-count")) {
      $("tg-filter-count").textContent = hasFilter
        ? t(`显示 ${rows.length} / ${allRows.length} 株`, `Showing ${rows.length} / ${allRows.length} lines`)
        : (allRows.length > 0 ? t(`共 ${allRows.length} 株`, `${allRows.length} lines total`) : "");
    }

    if ($("tg-verdict-title")) {
      $("tg-verdict-title").textContent = nFail === 0 && nWarn === 0
        ? t(`全部 ${nLines} 株未检出外源转基因或骨架残留 (PASS)`, `All ${nLines} lines are transgene-free (PASS)`)
        : t(`共检测 ${nLines} 株：无转基因 ${nPass} 株 · 疑似 ${nWarn} 株 · 阳性 ${nFail} 株（定位 ${allInsRows.length} 个插入断点）`,
            `Screened ${nLines} lines: ${nPass} PASS · ${nWarn} WARN · ${nFail} FAIL (${allInsRows.length} insertion loci)`);
    }
    if ($("tg-verdict-sub")) {
      $("tg-verdict-sub").textContent = t(
        `检出外源元件记录 ${allElemRows.length} 条${tg.wt_subtracted ? " · 已启用 WT 阴性对照屏蔽内源背景" : ""}`,
        `${allElemRows.length} exogenous element hits${tg.wt_subtracted ? " · WT background masked" : ""}`
      );
    }
    bindDownloadAnchor("btn-tg-dl-summary", tg.summary_csv_url);
    bindDownloadAnchor("btn-tg-dl-insertions", tg.insertions_csv_url);
    bindDownloadAnchor("btn-tg-dl-elements", tg.elements_csv_url);

    const sumWrap = $("tg-summary-table-wrap");
    if (sumWrap) {
      sumWrap.innerHTML = rows.length
        ? `<table class="data-table"><thead><tr>
            <th>${escapeHtml(t("株系", "Sample"))}</th>
            <th>${escapeHtml(t("判定", "Verdict"))}</th>
            <th>${escapeHtml(t("覆盖度", "Coverage"))}</th>
            <th>${escapeHtml(t("平均/峰值深度", "Mean / Max Depth"))}</th>
            <th>${escapeHtml(t("估算拷贝", "Copy Est"))}</th>
            <th>${escapeHtml(t("载体骨架", "Backbone"))}</th>
            <th>${escapeHtml(t("插入位点", "Insertion Loci"))}</th>
            <th>${escapeHtml(t("检出元件", "Detected Elements"))}</th>
          </tr></thead><tbody>${rows.map((r) => {
            const vCls = r.verdict === "PASS" ? "ok" : r.verdict === "WARNING" ? "moderate" : "high";
            const lociList = r.insertion_loci || [];
            const lociTotal = Number(r.insertion_loci_total || lociList.length);
            let insTxt = lociList.map((l) => `${l.chrom}:${l.pos} (${fmtTgHostGene(l)}, ${l.reads}r)`).join("; ") || "—";
            if (lociTotal > lociList.length) {
              insTxt += t(` …（已展示前 ${lociList.length} / 共 ${lociTotal} 个位点）`, ` … (showing top ${lociList.length} of ${lociTotal})`);
            }
            return `<tr>
              <td><strong>${escapeHtml(r.sample)}</strong></td>
              <td><span class="mini-tag ${vCls}">${escapeHtml(r.verdict)} · ${escapeHtml(r.status_label || "")}</span></td>
              <td class="tabular">${Number(r.coverage_pct || 0).toFixed(1)}%</td>
              <td class="tabular">${Number(r.mean_depth || 0).toFixed(1)}× / ${Number(r.max_depth || 0).toFixed(1)}×</td>
              <td class="tabular">${escapeHtml(String(r.copy_number_est ?? "0"))}</td>
              <td>${r.has_backbone_residual ? escapeHtml(t("检出残留", "Detected")) : escapeHtml(t("无", "None"))}</td>
              <td>${escapeHtml(insTxt)}</td>
              <td>${escapeHtml(r.detected_elements_summary || "—")}</td>
            </tr>`;
          }).join("")}</tbody></table>`
        : `<div class="empty-hint">${escapeHtml(hasFilter ? t("当前筛选条件下无匹配株系，可清空关键词或切回全部状态", "No lines match the current filter") : t("暂无株系筛查结果", "No screening rows"))}</div>`;
    }

    const insWrap = $("tg-insertions-table-wrap");
    if (insWrap) {
      insWrap.innerHTML = insRows.length
        ? `<table class="data-table"><thead><tr>
            <th>${escapeHtml(t("株系", "Sample"))}</th>
            <th>${escapeHtml(t("染色体", "Chrom"))}</th>
            <th>${escapeHtml(t("断点位置", "Breakpoint"))}</th>
            <th>${escapeHtml(t("支持读段", "Supporting Reads"))}</th>
            <th>${escapeHtml(t("匹配基因 (GFF3)", "Host Gene"))}</th>
            <th>${escapeHtml(t("基因组上下文", "Locus Context"))}</th>
          </tr></thead><tbody>${insRows.map((l) => `<tr>
            <td><strong>${escapeHtml(l.sample)}</strong></td>
            <td>${escapeHtml(l.chrom)}</td>
            <td class="tabular">${Number(l.pos || 0).toLocaleString()}</td>
            <td class="tabular">${escapeHtml(String(l.reads ?? 0))}</td>
            <td><strong>${escapeHtml(fmtTgHostGene(l))}</strong></td>
            <td>${escapeHtml(l.locus_note || "Intergenic")}</td>
          </tr>`).join("")}</tbody></table>`
        : `<div class="empty-hint">${escapeHtml(hasFilter ? t("当前筛选条件下无匹配插入位点", "No insertion loci match the current filter") : t("未检测到跨越外源序列与植物染色体的插入断点（全阴性株系或覆盖度不足）", "No host-genome insertion breakpoints detected"))}</div>`;
    }

    const elWrap = $("tg-elements-table-wrap");
    if (elWrap) {
      elWrap.innerHTML = elemRows.length
        ? `<table class="data-table"><thead><tr>
            <th>${escapeHtml(t("株系", "Sample"))}</th>
            <th>${escapeHtml(t("元件名称", "Element"))}</th>
            <th>${escapeHtml(t("分类 / 区域", "Category / Region"))}</th>
            <th>${escapeHtml(t("覆盖度", "Coverage"))}</th>
            <th>${escapeHtml(t("平均深度", "Mean Depth"))}</th>
            <th>${escapeHtml(t("生物学注释", "Annotation"))}</th>
          </tr></thead><tbody>${elemRows.map((el) => `<tr>
            <td><strong>${escapeHtml(el.sample)}</strong></td>
            <td><strong>${escapeHtml(isEn() ? (el.name_en || el.element_id) : (el.name_zh || el.element_id))}</strong></td>
            <td>${escapeHtml(isEn() ? `${el.category_en || ""} · ${el.region_type_en || ""}` : `${el.category_zh || ""} · ${el.region_type_zh || ""}`)}</td>
            <td class="tabular">${Number(el.coverage_pct || 0).toFixed(1)}%</td>
            <td class="tabular">${Number(el.mean_depth || 0).toFixed(1)}×</td>
            <td>${escapeHtml(isEn() ? (el.annotation_en || "") : (el.annotation_zh || ""))}</td>
          </tr>`).join("")}</tbody></table>`
        : `<div class="empty-hint">${escapeHtml(hasFilter ? t("当前筛选条件下无匹配外源元件", "No elements match the current filter") : t("未检出外源转基因元件或载体骨架残留", "No exogenous transgene elements detected"))}</div>`;
    }

    const plotsWrap = $("tg-plots-inline");
    if (plotsWrap) {
      const plots = (res.plots || []).filter((p) => /\.png$/i.test(p.filename || p.url || ""));
      plotsWrap.innerHTML = plots.length
        ? plots.map((p) => {
            const plotTitle = isEn()
              ? (p.title_en || i18n.message(p.title || "") || p.filename || "")
              : (p.title || p.filename || "");
            return `
            <div class="tg-plot-tile" data-zoom-url="${escapeHtml(p.url)}" data-zoom-title="${escapeHtml(plotTitle)}">
              <img src="${escapeHtml(p.url)}" alt="${escapeHtml(plotTitle)}" />
              <span>${escapeHtml(plotTitle)}</span>
            </div>`;
          }).join("")
        : `<div class="empty-hint">${escapeHtml(t("暂无转基因覆盖度图表", "No transgene plots available"))}</div>`;
      plotsWrap.querySelectorAll(".tg-plot-tile").forEach((tile) => {
        tile.addEventListener("click", () => openLightbox(tile.dataset.zoomUrl, tile.dataset.zoomTitle));
      });
    }
  }

  /* ==================== 结果中心首位「🎯 一站式克隆结论」首屏渲染 ==================== */
  function bindBriefEvents() {
    document.querySelectorAll("#tg-verdict-pills .filter-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.tgVerdictFilter = btn.dataset.tgVerdict || "ALL";
        document.querySelectorAll("#tg-verdict-pills .filter-pill").forEach((b) => b.classList.toggle("active", b === btn));
        if (state.activeJobResults?.job?.mode === "transgene") renderTransgeneResults(state.activeJobResults);
      });
    });
    if ($("tg-filter-search")) {
      $("tg-filter-search").addEventListener("input", (e) => {
        state.tgSearch = e.target.value || "";
        if (state.activeJobResults?.job?.mode === "transgene") renderTransgeneResults(state.activeJobResults);
      });
    }
    $("btn-brief-open-interactive").addEventListener("click", () => {
      const isCmp = state.activeJobResults?.job?.mode === "compare";
      if (isCmp) { switchSubtab("cmpgenes"); return; }
      setBriefPlotMode("interactive");
      switchSubtab("brief");
      const card = $("brief-plot-card");
      if (card && card.scrollIntoView) card.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    ["btn-brief-mode-interactive", "btn-brief-mode-static"].forEach((id) => {
      const b = $(id);
      if (b) b.addEventListener("click", () => setBriefPlotMode(b.dataset.briefPlotMode));
    });
    const dropGenes = $("btn-export-genes-dropdown");
    if (dropGenes) {
      dropGenes.addEventListener("click", () => {
        exportBriefCandidateGenesCsv();
        const dd = $("res-export-dropdown");
        if (dd) dd.open = false;
      });
    }
    const dropSciBundle = $("btn-export-sci-bundle");
    if (dropSciBundle) {
      dropSciBundle.addEventListener("click", async () => {
        const jobId = state.activeJobResults?.job?.id || state.activeJobId;
        if (!jobId) { toast("请先选择一个已完成的任务", "error"); return; }
        if (dropSciBundle.disabled) return;
        const dd = $("res-export-dropdown");
        if (dd) dd.open = false;
        dropSciBundle.disabled = true;
        const titleEl = dropSciBundle.querySelector("strong");
        const origTitle = titleEl ? titleEl.textContent : "";
        if (titleEl) titleEl.textContent = t("正在打包 SCI 投稿图包…", "Bundling SCI package…");
        try {
          const resp = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/sci-bundle?formats=png,pdf,svg&dpi=300`);
          if (!resp.ok) {
            let msg = `HTTP ${resp.status}`;
            try { const d = await resp.json(); msg = d.detail || msg; } catch (_) {}
            throw new Error(msg);
          }
          const blob = await resp.blob();
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          const stem = String(state.activeJobResults?.job?.name || jobId).replace(/[^A-Za-z0-9._\-\u4e00-\u9fa5]+/g, "_").slice(0, 60) || jobId;
          a.download = `${stem}_SCI_Submission_Bundle.zip`;
          document.body.appendChild(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(url), 4000);
          toast(t("SCI 投稿图包导出成功！", "SCI submission bundle exported!"), "ok");
        } catch (err) {
          toast(`导出 SCI 投稿图包失败：${err.message}`, "error");
        } finally {
          dropSciBundle.disabled = false;
          if (titleEl && origTitle) titleEl.textContent = origTitle;
        }
      });
    }
    if (!window.__phenobsaBriefScopeBound) {
      window.__phenobsaBriefScopeBound = true;
      window.addEventListener("message", (ev) => {
        const frame = $("report-iframe");
        if (!frame || ev.source !== frame.contentWindow || !ev.data || ev.data.type !== "phenobsa-plot-scope") return;
        if (ev.data.scope === "genome" || ev.data.scope === "detail") {
          frame.classList.toggle("is-genome-overview", ev.data.scope === "genome");
        }
      });
    }
    if (!window.__phenobsaDropdownOutsideBound) {
      window.__phenobsaDropdownOutsideBound = true;
      document.addEventListener("click", (ev) => {
        for (const id of ["express-demo-dropdown", "res-export-dropdown", "subtab-more-dropdown", "brief-plot-export-dropdown"]) {
          const d = $(id);
          if (d && d.open && !d.contains(ev.target)) d.open = false;
        }
      });
    }
    document.querySelectorAll(".res-exp-menu a.res-exp-item").forEach((a) => {
      a.addEventListener("click", () => {
        const dd = $("res-export-dropdown");
        if (dd) dd.open = false;
      });
    });
    document.querySelectorAll(".brief-plot-export-dropdown a.res-exp-item").forEach((a) => {
      a.addEventListener("click", () => {
        const dd = $("brief-plot-export-dropdown");
        if (dd) setTimeout(() => { dd.open = false; }, 0);
      });
    });
    ["btn-brief-view-genes", "btn-brief-view-sites"].forEach((id) => {
      const b = $(id);
      if (b) b.addEventListener("click", () => setBriefListMode(b.dataset.briefListMode));
    });
    const siteImp = $("brief-site-impact-group");
    if (siteImp) {
      siteImp.addEventListener("click", (e) => {
        const b = e.target.closest(".filter-pill");
        if (!b) return;
        siteImp.querySelectorAll(".filter-pill").forEach((x) => x.classList.toggle("active", x === b));
        state.briefSiteImpact = b.dataset.briefSiteImpact || "ALL";
        state.briefSitePage = 1;
        void loadBriefSitesPage(1);
      });
    }
    let briefSiteSearchTimer = null;
    const siteSearch = $("brief-site-search");
    if (siteSearch) {
      siteSearch.addEventListener("input", () => {
        state.briefSiteSearch = siteSearch.value;
        state.briefSiteGene = null;
        state.briefSitePage = 1;
        if (briefSiteSearchTimer) clearTimeout(briefSiteSearchTimer);
        briefSiteSearchTimer = setTimeout(() => {
          void loadBriefSitesPage(1);
        }, 250);
      });
    }
    if ($("brief-sites-pagesize")) {
      $("brief-sites-pagesize").addEventListener("change", (e) => {
        state.briefSitePageSize = Math.max(10, Math.min(200, parseInt(e.target.value, 10) || 50));
        state.briefSitePage = 1;
        void loadBriefSitesPage(1);
      });
    }
    if ($("btn-brief-sites-prev")) {
      $("btn-brief-sites-prev").addEventListener("click", () => {
        if ((state.briefSitePage || 1) > 1) void loadBriefSitesPage(state.briefSitePage - 1);
      });
    }
    if ($("btn-brief-sites-next")) {
      $("btn-brief-sites-next").addEventListener("click", () => {
        if ((state.briefSitePage || 1) < (state.briefSiteTotalPages || 1)) void loadBriefSitesPage(state.briefSitePage + 1);
      });
    }
    // 出版级图导出改用 fetch -> blob 下载：提供 loading 状态、防连点并发与真实错误提示
    [["man", "manhattan"], ["chr", "chromosomes"]].forEach(([k, kind]) => {
      ["png", "pdf", "svg"].forEach((fmt) => {
        const a = $(`btn-exp-plot-${k}-${fmt}`);
        if (!a || a.dataset.boundBlob) return;
        a.dataset.boundBlob = "1";
        a.addEventListener("click", async (ev) => {
          ev.preventDefault();
          const job = state.activeJobResults?.job;
          if (!job?.id || a.dataset.busy === "1") return;
          a.dataset.busy = "1";
          const drop = $("brief-plot-export-dropdown");
          const summaryEl = drop?.querySelector("summary");
          const oldLabel = summaryEl ? summaryEl.textContent : "";
          if (summaryEl) summaryEl.textContent = t("⏳ 正在绘制 300 DPI 图…", "⏳ Rendering 300 DPI…");
          try {
            const url = `/api/jobs/${encodeURIComponent(job.id)}/plots/export?kind=${kind}&fmt=${fmt}&dpi=300`;
            const resp = await fetch(url);
            if (!resp.ok) {
              let msg = `HTTP ${resp.status}`;
              try {
                const j = await resp.json();
                if (j?.detail) msg = j.detail;
              } catch {}
              throw new Error(msg);
            }
            const blob = await resp.blob();
            const bUrl = URL.createObjectURL(blob);
            const dl = document.createElement("a");
            dl.href = bUrl;
            dl.download = `${(job.name || job.id).replace(/[^A-Za-z0-9._\-\u4e00-\u9fa5]+/g, "_")}_${kind}.${fmt}`;
            dl.click();
            setTimeout(() => URL.revokeObjectURL(bUrl), 1000);
            if (drop) drop.open = false;
            toast(t(`已导出 ${kind} (${fmt.toUpperCase()})`, `Exported ${kind} (${fmt.toUpperCase()})`), "ok");
          } catch (err) {
            toast(t(`导出出版图失败：${err.message}`, `Plot export failed: ${err.message}`), "error");
          } finally {
            delete a.dataset.busy;
            if (summaryEl && oldLabel) summaryEl.textContent = oldLabel;
          }
        });
      });
    });
    $("btn-brief-goto-mm").addEventListener("click", () => switchSubtab("multimethod"));
    $("btn-brief-goto-pheno").addEventListener("click", () => switchSubtab("phenotype"));
    $("btn-brief-goto-allvars").addEventListener("click", () => {
      const isCmp = state.activeJobResults?.job?.mode === "compare";
      switchSubtab(isCmp ? "cmpvariants" : "candidates");
    });
    $("btn-brief-export-genes").addEventListener("click", exportBriefCandidateGenesCsv);
  }

  function exportBriefCandidateGenesCsv() {
    const res = state.activeJobResults;
    if (!res) return;
    const isCmp = res.job?.mode === "compare";
    const traitKw = ($("brief-trait-search")?.value || "").trim();
    const activeTrait = state.briefTraitFilter || "all";
    if (isCmp) {
      if (res.job?.id && (traitKw || activeTrait !== "all")) {
        const qs = new URLSearchParams();
        if (traitKw) qs.set("search", traitKw);
        if (activeTrait !== "all") qs.set("trait", activeTrait);
        window.location.href = `/api/jobs/${encodeURIComponent(res.job.id)}/compare/genes/export?${qs.toString()}`;
        return;
      }
      if (res.compare?.genes_csv_url) {
        window.location.href = res.compare.genes_csv_url;
        return;
      }
    }
    if (!isCmp && res.job?.id) {
      const qs = new URLSearchParams();
      if (state.briefRegionFilter) {
        qs.set("chrom", state.briefRegionFilter.chrom);
        qs.set("start", String(state.briefRegionFilter.start));
        qs.set("end", String(state.briefRegionFilter.end));
      }
      if (traitKw) qs.set("search", traitKw);
      if (activeTrait !== "all") qs.set("trait", activeTrait);
      window.location.href = `/api/jobs/${encodeURIComponent(res.job.id)}/candidate-genes/export?${qs.toString()}`;
      return;
    }
    const rows = state.briefGeneRows || [];
    if (!rows.length) {
      toast(t("当前暂无可导出的候选基因记录", "No candidate genes to export"), "info");
      return;
    }
    const header = ["Rank", "Gene", "Chrom", "Top_Pos", "Max_Impact", "Top_Effect", "HGVS", "Signal", "Cloned_Phenotype", "Variants_In_Gene", "Protein_Length_AA", "Grantham", "Protein_Function", "Domains", "Domain_Hit", "UniProt_ID"];
    const esc = (x) => {
      let s = String(x ?? "");
      if (/^[=+\-@]/.test(s)) s = "'" + s;
      return `"${s.replace(/"/g, '""')}"`;
    };
    const lines = [
      header.map(esc).join(","),
      ...rows.map((g, i) => {
        const p = g.protein_info || {};
        const doms = (p.domains || []).map((d) => `${d.name}(${d.pfam || d.ipr}:${d.start}-${d.end})`).join("; ");
        return [i + 1, g.gene_label, g.chrom, g.top_pos, g.max_impact, g.top_effect, g.hgvs, g.signal_text, g.pheno_text, g.n_variants,
          p.protein_len || "", p.aa_change?.grantham_score ?? "", p.desc || "", doms, p.has_domain_hit ? "YES" : "NO", p.uniprot_id || ""]
          .map(esc)
          .join(",");
      }),
    ];
    const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${res.job?.name || "mutmap"}_candidate_genes.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  const briefCorrelations = new WeakMap();
  let briefGeneration = 0;
  let briefGeneReqSeq = 0;
  let briefSiteReqSeq = 0;

  function stripTxSuffix(tok) {
    return String(tok || "").trim().replace(/\.\d+$/, "");
  }

  function lookupBriefPheno(phenoMap, ...names) {
    if (!phenoMap || !phenoMap.size) return null;
    for (const raw of names) {
      const low = String(raw || "").trim().toLowerCase();
      if (!low) continue;
      const hit = phenoMap.get(low) || phenoMap.get(stripTxSuffix(low));
      if (hit) return hit;
    }
    return null;
  }

  function buildBriefPhenoMap(ph) {
    const phenoMap = new Map();
    const putPh = (h) => {
      if (!h) return;
      [h.symbol, h.gene_id, h.locus_id, h.msu_id, h.rap_id].forEach((k) => {
        if (k) {
          const low = String(k).trim().toLowerCase();
          if (low && !phenoMap.has(low)) phenoMap.set(low, h);
          const base = stripTxSuffix(low);
          if (base && !phenoMap.has(base)) phenoMap.set(base, h);
        }
      });
    };
    if (ph && Array.isArray(ph.top_highlights)) ph.top_highlights.forEach(putPh);
    return phenoMap;
  }

  function mapCompareGeneItemToBriefRow(g, phenoMap) {
    const mapHit = lookupBriefPheno(phenoMap, g.gene_name, g.gene_id);
    const phHit = g.pheno_hit
      ? (mapHit ? { ...g.pheno_hit, ...mapHit } : g.pheno_hit)
      : mapHit;
    const catLbl = phHit ? trLabel(phHit.primary_category_id || phHit.primary_category, phHit.primary_category_zh) : "";
    const mutMatch = String(g.top_mutations || "").match(/\[(p\.[^,\]]+|c\.[^,\]]+)/i);
    const hgvsDisplay = g.top_hgvs_p || g.top_hgvs || (mutMatch ? mutMatch[1] : "") || `${g.top_ref}>${g.top_alt}`;
    const baseLabel = g.gene_name && g.gene_name !== g.gene_id ? `${g.gene_name} (${g.gene_id})` : (g.gene_id || g.gene_name || "");
    const phSym = String(phHit?.symbol || "").trim();
    const geneLabel =
      phSym && !baseLabel.toLowerCase().includes(phSym.toLowerCase())
        ? `${baseLabel} (${phSym})`
        : baseLabel;
    return {
      rank: g.rank,
      gene_id: g.gene_id || "",
      gene_label: geneLabel,
      gene_symbol: g.gene_name || g.gene_id,
      chrom: g.chrom,
      top_pos: g.top_pos,
      top_ref: g.top_ref,
      top_alt: g.top_alt,
      max_impact: g.max_impact || "MODIFIER",
      top_effect: isEn() ? (g.top_effect || g.top_effect_zh || "—") : (g.top_effect_zh || g.top_effect || "—"),
      hgvs: hgvsDisplay,
      signal_text: t(`总 ${g.n_total} 突变 · 纯合 ${g.n_hom}`, `${g.n_total} mut · ${g.n_hom} hom`),
      n_variants: g.n_total,
      pheno_hit: phHit,
      pheno_text: phHit ? `${catLbl} · ${phHit.phenotype_summary}` : (g.description || g.gene_desc || "—"),
    };
  }

  async function loadBriefGenesPage(page = 1, generationOverride = null) {
    const res = state.activeJobResults;
    const job = res?.job;
    if (!job?.id) return;
    const gen = generationOverride ?? briefGeneration;
    const reqId = ++briefGeneReqSeq;
    const isCmp = job.mode === "compare";
    const ps = Math.max(10, Math.min(200, Number(state.briefGenePageSize) || 25));
    const pg = Math.max(1, Number(page) || 1);
    const q = ($("brief-trait-search")?.value || "").trim();
    const trait = state.briefTraitFilter || "all";
    const ph = res.phenotype || null;
    const phenoMap = buildBriefPhenoMap(ph);
    const tbody = $("brief-genes-table")?.querySelector("tbody");
    const emptyNote = $("brief-genes-empty");
    const wrapEl = $("brief-genes-table-wrap");

    if (tbody) {
      tbody.innerHTML = `<tr><td colspan="7" class="muted" style="padding:18px;text-align:center;">${escapeHtml(t("正在加载突变基因列表…", "Loading mutated genes…"))}</td></tr>`;
    }

    try {
      let mapped = [];
      let total = 0;
      let totalAll = 0;
      let totalPages = 1;
      let curPage = pg;
      let domainScanLimit = null;
      let domainScanCapped = false;
      if (isCmp) {
        const qs = new URLSearchParams({
          page: String(pg),
          page_size: String(ps),
          sort_by: "impact",
        });
        if (q) qs.set("search", q);
        if (trait && trait !== "all") qs.set("trait", trait);
        const gData = await apiFetch(`/api/jobs/${encodeURIComponent(job.id)}/compare/genes?${qs.toString()}`);
        if (gen !== briefGeneration || reqId !== briefGeneReqSeq || res !== state.activeJobResults) return;
        mapped = (gData.items || []).map((g) => mapCompareGeneItemToBriefRow(g, phenoMap));
        total = Number(gData.total ?? mapped.length);
        totalAll = Number(gData.total_all ?? total);
        totalPages = Math.max(1, Number(gData.total_pages ?? 1));
        curPage = Math.max(1, Number(gData.page ?? pg));
        domainScanLimit = gData.domain_scan_limit ?? null;
        domainScanCapped = Boolean(gData.domain_scan_capped);
      } else {
        const rf = state.briefRegionFilter;
        const qs = new URLSearchParams({
          page: String(pg),
          page_size: String(ps),
        });
        if (rf) {
          qs.set("chrom", rf.chrom);
          qs.set("start", String(rf.start));
          qs.set("end", String(rf.end));
        }
        if (q) qs.set("search", q);
        if (trait && trait !== "all") qs.set("trait", trait);
        const gRes = await apiFetch(`/api/jobs/${encodeURIComponent(job.id)}/candidate-genes?${qs.toString()}`);
        if (gen !== briefGeneration || reqId !== briefGeneReqSeq || res !== state.activeJobResults) return;
        domainScanLimit = gRes.domain_scan_limit ?? null;
        domainScanCapped = Boolean(gRes.domain_scan_capped);
        const isPlus = job.mode === "mutmap_plus";
        const metricLbl = isPlus ? "ΔSNP-index" : "SNP-index";
        const cleanPhDesc = (txt) => (isEn() ? String(txt || "").replace(/性状关键词[：:]/g, "Keywords:") : String(txt || ""));
        mapped = (gRes.items || []).map((g) => {
          const mapHit = lookupBriefPheno(phenoMap, g.gene_symbol, g.gene_id);
          const phHit = g.pheno_hit
            ? (mapHit ? { ...g.pheno_hit, ...mapHit } : g.pheno_hit)
            : mapHit;
          const catLbl = phHit ? trLabel(phHit.primary_category_id || phHit.primary_category, phHit.primary_category_zh) : "";
          const symExtra = phHit && phHit.symbol && phHit.symbol.toLowerCase() !== String(g.gene_symbol || "").toLowerCase()
            ? ` (${phHit.symbol})`
            : "";
          const valStr = isPlus && Number(g.max_idx) >= 0 ? `+${Number(g.max_idx).toFixed(3)}` : Number(g.max_idx).toFixed(3);
          return {
            ...g,
            gene_label: `${g.gene_symbol}${symExtra}`,
            ph_score: phHit ? Number(phHit.best_score || phHit.correlation_score || 0) : 0,
            signal_text: t(
              `${g.sig ? `${g.sig} · ` : ""}${metricLbl} ${valStr}（共 ${g.n_variants} 个位点）`,
              `${g.sig ? `${g.sig} · ` : ""}${metricLbl} ${valStr} (${g.n_variants} ${g.n_variants === 1 ? "site" : "sites"})`
            ),
            pheno_hit: phHit,
            pheno_text: phHit
              ? `${catLbl} · ${cleanPhDesc(phHit.phenotype_summary)}`
              : t("未命中内置克隆库（可在表型页查看或导入自定义库）", "Not in built-in cloned-gene KB (import custom CSV in Phenotype tab)"),
          };
        });
        total = Number(gRes.total_genes ?? mapped.length);
        totalAll = Number(gRes.total_all ?? state.briefGeneTotalAll ?? total);
        totalPages = Math.max(1, Number(gRes.total_pages ?? 1));
        curPage = Math.max(1, Number(gRes.page ?? pg));
        state.briefTotalGenes = totalAll || total;
        const regs = res.candidate_regions || [];
        if (!rf && !q && trait === "all" && curPage === 1 && regs.length > 0 && $("brief-verdict-sub") && mapped.length > 0) {
          const codingGenes = mapped.filter((g) => g.max_impact === "HIGH" || g.max_impact === "MODERATE");
          const topNames = (codingGenes.length ? codingGenes : mapped)
            .slice(0, 4)
            .map((g) => g.gene_label)
            .join(isEn() ? ", " : "、");
          $("brief-verdict-sub").textContent = t(
            `定位区间内共梳理出 ${totalAll.toLocaleString()} 个候选基因（高优先排在首页，支持全量翻页与目标基因搜索${topNames ? `；前列代表：${topNames}` : ""}），可直接一键设计引物！`,
            `Prioritized ${totalAll.toLocaleString()} candidate genes inside mapped intervals (highest-ranked first, full pagination & search enabled${topNames ? `; leading: ${topNames}` : ""}).`
          );
        }
      }

      state.briefGeneServerPaged = true;
      state.briefGenePage = curPage;
      state.briefGeneTotal = total;
      if (totalAll > 0 || (!q && trait === "all" && !state.briefRegionFilter)) {
        state.briefGeneTotalAll = totalAll;
      }
      state.briefGeneTotalPages = totalPages;
      state.briefDomainScanLimit = domainScanLimit;
      state.briefDomainScanCapped = domainScanCapped;
      state.briefGeneRows = mapped;

      const hasAnyAtAll = (state.briefGeneTotalAll || total) > 0;
      if (!hasAnyAtAll && !q && trait === "all" && !state.briefRegionFilter) {
        if (tbody) tbody.innerHTML = "";
        wrapEl?.classList.add("hidden");
        $("brief-genes-pager")?.classList.add("hidden");
        if (emptyNote) {
          emptyNote.classList.remove("hidden");
          emptyNote.innerHTML = isCmp
            ? escapeHtml(t("当前对比结果暂无带基因注释的受累基因。请确认已附带与 VCF 染色体一致的参考基因组 FASTA 与 GFF3 文件。", "No annotated mutated genes found. Ensure matching reference FASTA and GFF3 files were provided."))
            : t(`当前定位区间暂未注释到基因本体（已检出 <strong>${res.candidate_variants_total ?? (res.candidate_variants || []).length}</strong> 个候选位点）。附带对应作物的参考基因组和 GFF3 即可输出完整候选基因列表！`, `No gene-body variants annotated inside mapped intervals (<strong>${res.candidate_variants_total ?? (res.candidate_variants || []).length}</strong> candidate sites found).`);
        }
        return;
      }

      emptyNote?.classList.add("hidden");
      wrapEl?.classList.remove("hidden");
      renderBriefGeneTableRows();
      if (mapped.length > 0) {
        void loadBriefProteinAnnotations(res, job, mapped, gen);
        void enrichBriefPhenotypeCorrelations(res, ph, job, mapped, isCmp, gen);
      }
    } catch {
      // 网络异常时保留已有内存渲染结果并降级为本地分页
      state.briefGeneServerPaged = false;
      renderBriefGeneTableRows();
    }
  }

  async function loadBriefSitesPage(page = 1, generationOverride = null) {
    const res = state.activeJobResults;
    const job = res?.job;
    if (!job?.id || job.mode === "compare") return;
    const gen = generationOverride ?? briefGeneration;
    const reqId = ++briefSiteReqSeq;
    const rf = state.briefRegionFilter;
    const ps = Math.max(10, Math.min(200, Number(state.briefSitePageSize) || 50));
    const pg = Math.max(1, Number(page) || 1);
    const vqs = new URLSearchParams({ page: String(pg), page_size: String(ps) });
    if (rf) {
      vqs.set("chrom", rf.chrom);
      vqs.set("start", String(rf.start));
      vqs.set("end", String(rf.end));
    }
    if (state.briefSiteImpact && state.briefSiteImpact !== "ALL") {
      vqs.set("impact", state.briefSiteImpact);
    }
    const qVal = (state.briefSiteGene?.symbol || state.briefSiteSearch || "").trim();
    if (qVal) vqs.set("search", qVal);
    try {
      const vRes = await apiFetch(`/api/jobs/${encodeURIComponent(job.id)}/candidate-variants?${vqs.toString()}`);
      if (gen !== briefGeneration || reqId !== briefSiteReqSeq || res !== state.activeJobResults) return;
      state.briefSiteRowsCache = vRes.items || [];
      state.briefSiteTotal = Number(vRes.total ?? state.briefSiteRowsCache.length);
      state.briefSitePage = Math.max(1, Number(vRes.page ?? pg));
      state.briefSiteTotalPages = Math.max(1, Number(vRes.total_pages ?? 1));
      renderBriefSiteTableRows();
    } catch {
      state.briefSiteRowsCache = null;
      renderBriefSiteTableRows();
    }
  }

  async function refreshBriefServerData(res, generation, genePage = 1, sitePage = 1) {
    const job = res?.job;
    if (!job?.id) return;
    if (job.mode === "compare") {
      await loadBriefGenesPage(genePage, generation);
      return;
    }
    await Promise.all([
      loadBriefGenesPage(genePage, generation),
      loadBriefSitesPage(sitePage, generation),
    ]);
  }

  function syncResultModeLabels(res) {
    const job = res?.job || {};
    const isCompare = job.mode === "compare";
    const isTwoGenomes = isCompare && job.config?.compare_input_mode === "two_genomes";
    const briefBtn = $("subtab-btn-brief");
    if (briefBtn) {
      briefBtn.textContent = isTwoGenomes
        ? t("🎯 双基因组对比总览", "🎯 Two-Genome Overview")
        : isCompare
          ? t("🎯 差异对比总览", "🎯 Comparison Overview")
          : t("🎯 定位结论总览", "🎯 Mapping Overview");
    }
    const dropGenesStrong = $("btn-export-genes-dropdown")?.querySelector("strong");
    if (dropGenesStrong) {
      dropGenesStrong.textContent = isCompare
        ? t("📊 导出突变基因清单 (Excel CSV)", "📊 Export Mutated Genes (CSV)")
        : t("📊 导出候选基因清单 (Excel CSV)", "📊 Export Candidate Genes (CSV)");
    }
    if ($("btn-brief-export-genes")) {
      $("btn-brief-export-genes").textContent = isCompare
        ? t("⬇ 导出全部突变基因 (Excel CSV)", "⬇ Export Mutated Genes (CSV)")
        : t("⬇ 导出候选基因清单 (Excel CSV)", "⬇ Export Candidate Genes (CSV)");
    }
    if ($("brief-col-signal")) {
      $("brief-col-signal").textContent = isCompare
        ? t("变异统计", "Variant Stats")
        : t("遗传学信号", "Genetic Signal");
    }
    if ($("btn-brief-goto-allvars")) {
      $("btn-brief-goto-allvars").textContent = isCompare
        ? t("查看全部差异位点 →", "All differential variants →")
        : t("查看全部明细位点 →", "All candidate sites →");
    }
  }

  async function enrichBriefPhenotypeCorrelations(res, ph, job, geneRows, isCmp, generation) {
    const nCorr = Number(ph?.kpi?.n_correlated_variants || 0);
    if (!ph || nCorr <= 0 || nCorr > 50000 || !geneRows.length || !job?.id) return;
    try {
      if (!briefCorrelations.has(ph)) {
        const request = apiFetch(`/api/jobs/${encodeURIComponent(job.id)}/phenotype/correlations?page=1&page_size=100`);
        briefCorrelations.set(ph, request);
        request.catch(() => briefCorrelations.delete(ph));
      }
      const phAll = await briefCorrelations.get(ph);
      if (generation !== briefGeneration || res !== state.activeJobResults) return;
      const corrMap = new Map();
      const putCorr = (h) => {
        [h.symbol, h.gene_id, h.locus_id, h.msu_id, h.rap_id].forEach((k) => {
          if (k) {
            const low = String(k).trim().toLowerCase();
            if (low && !corrMap.has(low)) corrMap.set(low, h);
            const base = stripTxSuffix(low);
            if (base && !corrMap.has(base)) corrMap.set(base, h);
          }
        });
      };
      (phAll.items || []).forEach((r) => {
        putCorr({
          ...r,
          best_tier: r.correlation_tier,
          best_score: r.correlation_score,
        });
      });
      if (!corrMap.size) return;
      const cleanPhDesc = (txt) => (isEn() ? String(txt || "").replace(/性状关键词[：:]/g, "Keywords:") : String(txt || ""));
      let updated = false;
      geneRows.forEach((g) => {
        if (g.pheno_hit) return;
        const hit = lookupBriefPheno(corrMap, g.gene_symbol, g.gene_id);
        if (!hit) return;
        const catLbl = trLabel(hit.primary_category_id || hit.primary_category, hit.primary_category_zh);
        g.pheno_hit = hit;
        g.pheno_text = `${catLbl} · ${cleanPhDesc(hit.phenotype_summary)}`;
        const phSym = String(hit.symbol || "").trim();
        if (phSym && g.gene_label && !String(g.gene_label).toLowerCase().includes(phSym.toLowerCase())) {
          g.gene_label = `${g.gene_label} (${phSym})`;
        }
        if (!isCmp) {
          g.ph_score = Number(hit.best_score || hit.correlation_score || 0);
        }
        updated = true;
      });
      if (updated) renderBriefGeneTableRows();
    } catch {}
  }

  async function renderBriefTab(res, opts = {}) {
    const generation = ++briefGeneration;
    const preserveState = Boolean(opts && opts.preserveState);
    const savedState = preserveState
      ? {
          regionFilter: state.briefRegionFilter,
          regionsExpanded: state.briefRegionsExpanded,
          listMode: state.briefListMode,
          plotMode: state.briefPlotMode,
          siteImpact: state.briefSiteImpact,
          siteSearch: state.briefSiteSearch,
          siteGene: state.briefSiteGene,
          traitFilter: state.briefTraitFilter,
          traitSearch: $("brief-trait-search")?.value || "",
          genePage: state.briefGenePage || 1,
          sitePage: state.briefSitePage || 1,
        }
      : null;
    const job = res.job || {};
    const isCmp = job.mode === "compare";
    const isTwoGenomes = isCmp && job.config?.compare_input_mode === "two_genomes";
    const plots = res.plots || [];
    const regions = res.candidate_regions || [];
    const variants = res.candidate_variants || [];
    const mm = res.multi_method || null;
    const ph = res.phenotype || null;

    syncResultModeLabels(res);

    // 同步建立轻量表型索引（复用 buildBriefPhenoMap，自动兼容去 .01 转录本后缀）
    const phenoMap = buildBriefPhenoMap(ph);

    // 1. 同步挑选主图并立即清理/隐藏非当前模式控件（绝不让 MutMap 图谱或控件残留在 Compare 视图中）
    const plotName = (p) => String(p?.filename || p?.name || "");
    const isMutMapPlot = (p) => /snp_index|mutmap|multi_method/i.test(plotName(p));
    let heroPlot = null;
    if (isCmp) {
      const cmpPlots = plots.filter((p) => !isMutMapPlot(p));
      heroPlot =
        cmpPlots.find((p) => /compare_chrom|compare_overview/i.test(plotName(p))) ||
        cmpPlots.find((p) => /compare_spectrum/i.test(plotName(p))) ||
        cmpPlots.find((p) => /genotype_phenotype/i.test(plotName(p))) ||
        cmpPlots[0] ||
        null;
    } else {
      heroPlot =
        plots.find((p) => /snp_index_manhattan/i.test(plotName(p))) ||
        plots.find((p) => /snp_index|mutmap/i.test(plotName(p)) && !/multi_method/i.test(plotName(p))) ||
        plots.find((p) => /multi_method/i.test(plotName(p))) ||
        plots[0] ||
        null;
    }

    state.briefHeroPlot = heroPlot;
    const plotCard = $("brief-plot-card");
    const modeTabs = $("brief-plot-mode-tabs");
    const expDrop = $("brief-plot-export-dropdown");
    const fsBtn = $("btn-brief-fullscreen-viewer");
    if (modeTabs) modeTabs.classList.toggle("hidden", !(!isCmp && Boolean(state.briefReportUrl) && Boolean(heroPlot)));
    if (isCmp) {
      if (fsBtn) fsBtn.classList.add("hidden");
      if (expDrop) { expDrop.classList.add("hidden"); expDrop.open = false; }
    }
    const heroFile = heroPlot ? plotName(heroPlot) : "";
    if (isCmp && !heroPlot) {
      if (plotCard) plotCard.classList.add("hidden");
      if ($("brief-plot-stage")) $("brief-plot-stage").innerHTML = "";
      if ($("btn-brief-download-plot")) $("btn-brief-download-plot").classList.add("hidden");
      setBriefPlotMode("static");
    } else {
      if (plotCard) plotCard.classList.remove("hidden");
      $("brief-plot-title").textContent = isTwoGenomes
        ? t("1. 双基因组全染色体差异分布与替换谱总览图", "1. Two-genome chromosome diff & substitution overview")
        : isCmp
          ? t("1. 全染色体差异突变与碱基替换谱总览图", "1. Genome-wide variant and substitution profiles")
          : job.mode === "mutmap_plus"
            ? t("1. 全基因组 ΔSNP-index 定位图（MutMap+）", "1. Genome-wide ΔSNP-index (MutMap+)")
            : t("1. 全基因组 SNP-index 定位图（MutMap）", "1. Genome-wide SNP-index (MutMap)");
      $("brief-plot-desc").textContent = heroPlot
        ? t(
            `高清出版图（${heroFile}）— 点击图片即可全屏放大检查，右上角一键下载原图`,
            `${heroFile} · Select to enlarge or download the original figure`
          )
        : t("未生成静态图片预览，可直接点击右上角打开交互式图谱查看。", "No static preview generated — open Interactive Viewer above.");

      if (heroPlot) {
        $("brief-plot-stage").innerHTML = `<img id="brief-hero-img" src="${escapeHtml(heroPlot.url)}" alt="${escapeHtml(heroFile)}" />`;
        $("brief-hero-img").addEventListener("click", () => openLightbox(heroPlot.url, heroFile));
        bindDownloadAnchor("btn-brief-download-plot", heroPlot.url);
      } else {
        $("brief-plot-stage").innerHTML = `<div class="brief-empty-note">${escapeHtml(
          t("未生成静态图片预览，可直接点击右上角打开交互式图谱查看。", "No static preview generated — open Interactive Viewer above.")
        )}</div>`;
        bindDownloadAnchor("btn-brief-download-plot", null);
      }

      const hasPlotData = !isCmp && (res.can_export_plot ?? ((res.summary?.n_variants_kept ?? 0) > 0 || plots.length > 0));
      if (expDrop && !isCmp) {
        expDrop.classList.toggle("hidden", !hasPlotData);
        expDrop.open = false;
        const base = `/api/jobs/${encodeURIComponent(job.id)}/plots/export`;
        [["man", "manhattan"], ["chr", "chromosomes"]].forEach(([k, kind]) => {
          ["png", "pdf", "svg"].forEach((fmt) => {
            const a = $(`btn-exp-plot-${k}-${fmt}`);
            if (a) {
              if (hasPlotData) a.href = `${base}?kind=${kind}&fmt=${fmt}&dpi=300`;
              else a.removeAttribute("href");
            }
          });
        });
        if (hasPlotData && $("btn-brief-download-plot")) $("btn-brief-download-plot").classList.add("hidden");
      } else if (expDrop) {
        [["man", "manhattan"], ["chr", "chromosomes"]].forEach(([k]) => {
          ["png", "pdf", "svg"].forEach((fmt) => {
            const a = $(`btn-exp-plot-${k}-${fmt}`);
            if (a) a.removeAttribute("href");
          });
        });
      }
      setBriefPlotMode(isCmp ? "static" : (savedState ? savedState.plotMode : (state.briefReportUrl ? "interactive" : "static")));
    }

    if ($("btn-brief-open-interactive")) $("btn-brief-open-interactive").classList.toggle("hidden", !isCmp);
    if (isCmp && $("btn-brief-open-interactive")) {
      $("btn-brief-open-interactive").textContent = t("🧬 全部突变基因全表", "🧬 Full Mutated Gene Table");
    }

    // 2. 预测定位区间卡片（BSA 专属；Compare 同步隐藏并清空）
    const regionsCard = $("brief-regions-card");
    if (isCmp) {
      if (regionsCard) regionsCard.classList.add("hidden");
      if ($("brief-regions-grid")) $("brief-regions-grid").innerHTML = "";
    } else {
      if (regionsCard) regionsCard.classList.remove("hidden");
      const consensusList = mm?.consensus_regions || [];
      const regGrid = $("brief-regions-grid");
      const sortedRegions = [...regions].sort((a, b) => {
        const a99 = String(a.SIGNIFICANCE || a.significance || "").toLowerCase().includes("99") ? 0 : 1;
        const b99 = String(b.SIGNIFICANCE || b.significance || "").toLowerCase().includes("99") ? 0 : 1;
        if (a99 !== b99) return a99 - b99;
        const ap = Math.abs(Number(a.PEAK_SNPINDEX ?? a.PEAK_DELTA_SNPINDEX ?? a.PEAK_VALUE ?? a.peak_value ?? a.MAX_SNP_INDEX ?? 0)) || 0;
        const bp = Math.abs(Number(b.PEAK_SNPINDEX ?? b.PEAK_DELTA_SNPINDEX ?? b.PEAK_VALUE ?? b.peak_value ?? b.MAX_SNP_INDEX ?? 0)) || 0;
        return bp - ap;
      });
      if (!sortedRegions.length) {
        regGrid.innerHTML = `<div class="brief-empty-note" style="grid-column:1/-1;">${escapeHtml(
          t(
            "本次未检出超过 p95 阈值的显著峰区。您可以在上方「交互缩放图谱」或「染色体 SNP 系数表」检查全基因组最高峰位点，或调整混池深度/滑窗后重跑。",
            "No significant peak interval exceeded p95. Open Interactive Viewer or Chrom SNP-index to inspect genome-wide peaks or adjust window/depth filters."
          )
        )}</div>`;
      } else {
        const renderRegionPills = () => {
          const shownRegs = state.briefRegionsExpanded ? sortedRegions : sortedRegions.slice(0, 8);
          const rfCur = state.briefRegionFilter;
          const pills = shownRegs.map((r, i) => {
            const chr = r.CHROM || r.chrom || "";
            const st = Number(r.START ?? r.start ?? 0);
            const ed = Number(r.END ?? r.end ?? 0);
            const sig = String(r.SIGNIFICANCE || r.significance || "p95");
            const is99 = sig.toLowerCase().includes("99");
            const rawPk = r.PEAK_SNPINDEX ?? r.PEAK_DELTA_SNPINDEX ?? r.PEAK_VALUE ?? r.peak_value ?? r.MAX_SNP_INDEX;
            const peak = rawPk != null && rawPk !== "" && !Number.isNaN(Number(rawPk)) ? Number(rawPk).toFixed(3) : "—";
            const hit3 = consensusList.some((c) => {
              const cChr = c.CHROM ?? c.chrom ?? "";
              const cSt = Number(c.START ?? c.start ?? 0);
              const cEd = Number(c.END ?? c.end ?? 0);
              const cN = Number(c.N_METHODS ?? c.n_methods ?? 3);
              return cN >= 3 && String(cChr) === String(chr) && (c.CORE_SEGMENTS || [{start:cSt,end:cEd}]).some(s => !(s.end < st || s.start > ed));
            });
            const isOn = Boolean(rfCur && rfCur.chrom === String(chr) && rfCur.start === st && rfCur.end === ed);
            return `<button type="button" class="brief-region-pill ${is99 ? "p99" : ""} ${isOn ? "active" : ""}" data-breg-idx="${i}"><strong>${escapeHtml(chr)}: ${(st / 1e6).toFixed(2)}–${(ed / 1e6).toFixed(2)} Mb</strong><span class="badge ${is99 ? "high" : "moderate"}">${escapeHtml(sig)}</span><span class="muted">${t("峰值", "Peak")} ${escapeHtml(peak)}</span>${hit3 ? `<span class="badge ok" style="font-size:10.5px;">${t("✓ 3/3共识", "✓ 3/3 core")}</span>` : ""}</button>`;
          });
          const moreBtn = sortedRegions.length > 8
            ? `<button type="button" class="brief-region-pill" id="btn-brief-more-regions">${state.briefRegionsExpanded ? t("收起峰区", "Show less") : t(`+${sortedRegions.length - 8} 更多峰区`, `+${sortedRegions.length - 8} more`)}</button>`
            : "";
          regGrid.innerHTML = `<button type="button" class="brief-region-pill ${!rfCur ? "active" : ""}" data-breg-idx="all"><strong>${t("全部峰区", "All intervals")} (${sortedRegions.length})</strong></button>` + pills.join("") + moreBtn;
          regGrid.querySelectorAll(".brief-region-pill[data-breg-idx]").forEach((card) => {
            card.addEventListener("click", () => {
              const isAll = card.dataset.bregIdx === "all";
              const r = isAll ? null : shownRegs[parseInt(card.dataset.bregIdx, 10)];
              const nf = r ? { chrom: String(r.CHROM || r.chrom), start: Number(r.START ?? r.start ?? 0), end: Number(r.END ?? r.end ?? 0) } : null;
              const cur = state.briefRegionFilter;
              state.briefRegionFilter = (nf && cur && cur.chrom === nf.chrom && cur.start === nf.start && cur.end === nf.end) ? null : nf;
              renderRegionPills();
              refreshBriefServerData(res, generation);
            });
          });
          const moreEl = $("btn-brief-more-regions");
          if (moreEl) {
            moreEl.addEventListener("click", () => {
              state.briefRegionsExpanded = !state.briefRegionsExpanded;
              renderRegionPills();
            });
          }
        };
        renderRegionPills();
      }
    }

    // 3. 同步更新无亲本单混池背景预警与结论横幅
    const bgWarnEl = $("brief-bg-warning");
    if (bgWarnEl) {
      const sba = !isCmp ? (res.qc?.single_bulk_audit || null) : null;
      if (sba && sba.high_background_warning) {
        bgWarnEl.classList.remove("hidden");
        bgWarnEl.innerHTML = `<span style="font-size:18px;line-height:1.2;">⚠️</span><div><strong>${escapeHtml(
          t("无亲本单混池背景失配预警", "WT-Free Single-Bulk Background Mismatch Warning")
        )}</strong><div style="margin-top:2px;">${escapeHtml(isEn() ? (sba.warning_en || sba.warning_zh) : sba.warning_zh)}</div></div>`;
      } else {
        bgWarnEl.classList.add("hidden");
        bgWarnEl.innerHTML = "";
      }
    }

    if (isCmp) {
      const kpi = res.compare?.kpi || {};
      const topPh = ph?.top_candidate;
      if (isTwoGenomes) {
        const refName = res.compare?.wt_sample_name || job.config?.genome_a_name || "Genome A";
        const qryName = res.compare?.target_sample_name || job.config?.genome_b_name || "Genome B";
        $("brief-verdict-title").textContent = t(
          `已完成双基因组共线性对比（${refName} vs ${qryName}）：共发现 ${(kpi.n_mutated_genes ?? 0).toLocaleString()} 个差异突变基因（含 ${(kpi.n_coding_genes ?? 0).toLocaleString()} 个 HIGH/MODERATE 编码基因）`,
          `Two-genome comparison (${refName} vs ${qryName}) · ${(kpi.n_mutated_genes ?? 0).toLocaleString()} mutated genes (${(kpi.n_coding_genes ?? 0).toLocaleString()} HIGH/MODERATE)`
        );
      } else {
        $("brief-verdict-title").textContent = t(
          `已完成全基因组差异分析：共发现 ${(kpi.n_mutated_genes ?? 0).toLocaleString()} 个突变基因（其中 ${(kpi.n_coding_genes ?? 0).toLocaleString()} 个含编码区 HIGH/MODERATE 突变）`,
          `Genome-wide comparison · ${(kpi.n_mutated_genes ?? 0).toLocaleString()} genes with variants (${(kpi.n_coding_genes ?? 0).toLocaleString()} with HIGH/MODERATE coding mutations)`
        );
      }
      $("brief-verdict-sub").textContent = topPh
        ? t(
            `克隆基因与同源表型库命中 ${ph?.kpi?.n_cloned_genes ?? 0} 个已克隆功能基因；最高优先靶点为 ${topPh.symbol}（${topPh.best_tier} 级 ${topPh.best_score} 分 · ${topPh.primary_category_zh}）。`,
            `Cloned-gene & ortholog KB matched ${ph?.kpi?.n_cloned_genes ?? 0} characterized genes. Highest-ranked candidate · ${topPh.symbol} (Tier ${topPh.best_tier}, Score ${topPh.best_score} · ${trLabel(topPh.primary_category_id || topPh.primary_category, topPh.primary_category_zh)}).`
          )
        : t(
            `共检出 ${(kpi.n_variants ?? 0).toLocaleString()} 个差异位点，可在下方候选基因表一键设计 Sanger / KASP / CAPS 验证引物。`,
            `${(kpi.n_variants ?? 0).toLocaleString()} differential variants called — click any gene below to design Sanger / KASP / CAPS validation primers.`
          );
    }

    // 4. 同步重置筛选状态，避免任何异步请求期间残留上一任务的数据
    state.briefRegionFilter = savedState ? savedState.regionFilter : null;
    state.briefRegionsExpanded = savedState ? Boolean(savedState.regionsExpanded) : false;
    state.briefSiteImpact = savedState ? (savedState.siteImpact || "ALL") : "ALL";
    state.briefSiteSearch = savedState ? (savedState.siteSearch || "") : "";
    state.briefSiteGene = savedState ? savedState.siteGene : null;
    state.briefSiteRowsCache = null;
    state.briefSiteTotal = null;
    const targetGenePage = savedState ? Math.max(1, savedState.genePage || 1) : 1;
    const targetSitePage = savedState ? Math.max(1, savedState.sitePage || 1) : 1;
    state.briefGenePage = targetGenePage;
    state.briefGeneTotal = 0;
    state.briefGeneTotalAll = 0;
    state.briefGeneTotalPages = 1;
    state.briefGeneServerPaged = false;
    state.briefDomainScanLimit = null;
    state.briefDomainScanCapped = false;
    state.briefSitePage = targetSitePage;
    state.briefSiteTotalPages = 1;
    if ($("brief-genes-pagesize")) $("brief-genes-pagesize").value = String(state.briefGenePageSize || 25);
    if ($("brief-sites-pagesize")) $("brief-sites-pagesize").value = String(state.briefSitePageSize || 50);
    state.briefTraitFilter = savedState ? (savedState.traitFilter || "all") : "all";
    if ($("brief-trait-search")) $("brief-trait-search").value = savedState ? (savedState.traitSearch || "") : "";
    if ($("brief-trait-chips")) {
      $("brief-trait-chips").querySelectorAll(".trait-chip").forEach((b) => b.classList.toggle("active", b.dataset.trait === state.briefTraitFilter));
    }
    if ($("brief-site-search")) $("brief-site-search").value = state.briefSiteSearch;
    document.querySelectorAll("#brief-site-impact-group .filter-pill").forEach((b) => b.classList.toggle("active", b.dataset.briefSiteImpact === state.briefSiteImpact));
    if ($("brief-list-mode-tabs")) $("brief-list-mode-tabs").classList.toggle("hidden", isCmp);
    if (isCmp) {
      const bsTb = $("brief-sites-table")?.querySelector("tbody");
      if (bsTb) bsTb.innerHTML = "";
    }
    setBriefListMode(isCmp ? "genes" : (savedState ? (savedState.listMode || "genes") : "genes"));

    const tbody = $("brief-genes-table").querySelector("tbody");
    const emptyNote = $("brief-genes-empty");
    const wrapEl = $("brief-genes-table-wrap");
    const impOrder = { HIGH: 0, MODERATE: 1, LOW: 2, MODIFIER: 3, "": 4 };
    $("brief-genes-title").textContent = isCmp
      ? t("2. 全部受累突变基因列表", "2. All mutated genes")
      : t("3. 定位区间全部候选突变基因列表（高优先在前）", "3. All candidate genes in mapped intervals (prioritized)");

    let geneRows = [];
    if (isCmp) {
      emptyNote.classList.add("hidden");
      wrapEl.classList.remove("hidden");
      await loadBriefGenesPage(targetGenePage, generation);
      return;
    } else {
      // 将 candidate_variants 按基因去重聚合，优先排序定位区间内 + 克隆表型匹配 + 高影响基因
      const cleanPhDesc = (txt) => (isEn() ? String(txt || "").replace(/性状关键词[：:]/g, "Keywords:") : String(txt || ""));
      const isInMappedRegion = (chr, pos) =>
        regions.some(
          (r) =>
            String(r.CHROM || r.chrom || "") === String(chr) &&
            pos >= Number(r.START ?? r.start ?? 0) &&
            pos <= Number(r.END ?? r.end ?? 0)
        );
      const byGene = new Map();
      variants.forEach((v) => {
        const rawG = String(v.GENE || v.GENE_ID || "").trim();
        const isIntergenic = !rawG || rawG === "." || rawG === "-" || /intergenic/i.test(rawG);
        if (isIntergenic) return;
        const imp = String(v.IMPACT || v.impact || "MODIFIER").toUpperCase();
        const idxVal = parseFloat(v.SNPINDEX ?? v.DELTA_SNPINDEX ?? v.SNP_INDEX ?? v.DELTA_SNP_INDEX ?? v.snp_index ?? "0");
        const eff = v.EFFECT || v.effect || "—";
        const hgvs = v.HGVS_P || v.HGVS_C || `${v.REF || ""}>${v.ALT || ""}`;
        const vChr = v.CHROM || v.chrom || "";
        const vPos = Number(v.POSI ?? v.POS ?? 0);
        const cur = byGene.get(rawG);
        if (!cur) {
          byGene.set(rawG, {
            gene_label: rawG,
            gene_symbol: rawG,
            chrom: vChr,
            top_pos: vPos,
            top_ref: v.REF || "",
            top_alt: v.ALT || "",
            max_impact: imp,
            top_effect: eff,
            hgvs,
            max_idx: isNaN(idxVal) ? 0 : idxVal,
            sig: v.SIGNIFICANCE || v.significance || "",
            in_region: isInMappedRegion(vChr, vPos),
            n_variants: 1,
          });
        } else {
          cur.n_variants += 1;
          if (isInMappedRegion(vChr, vPos)) cur.in_region = true;
          const better =
            (impOrder[imp] ?? 9) < (impOrder[cur.max_impact] ?? 9) ||
            ((impOrder[imp] ?? 9) === (impOrder[cur.max_impact] ?? 9) && Math.abs(idxVal) > Math.abs(cur.max_idx));
          if (better) {
            cur.max_impact = imp;
            cur.top_effect = eff;
            cur.hgvs = hgvs;
            cur.top_pos = vPos;
            cur.top_ref = v.REF || "";
            cur.top_alt = v.ALT || "";
            cur.max_idx = isNaN(idxVal) ? cur.max_idx : idxVal;
            cur.sig = v.SIGNIFICANCE || v.significance || cur.sig;
          }
        }
      });

      geneRows = Array.from(byGene.values())
        .map((g) => {
          const phHit = lookupBriefPheno(phenoMap, g.gene_symbol, g.gene_id);
          const catLbl = phHit ? trLabel(phHit.primary_category_id || phHit.primary_category, phHit.primary_category_zh) : "";
          const symExtra = phHit && phHit.symbol && phHit.symbol.toLowerCase() !== g.gene_symbol.toLowerCase()
            ? ` (${phHit.symbol})`
            : "";
          return {
            ...g,
            gene_label: `${g.gene_symbol}${symExtra}`,
            ph_score: phHit ? Number(phHit.best_score || phHit.correlation_score || 0) : 0,
            signal_text: t(
              `${g.sig ? `${g.sig} · ` : ""}SNP-index ${Number(g.max_idx).toFixed(3)}（共 ${g.n_variants} 个位点）`,
              `${g.sig ? `${g.sig} · ` : ""}SNP-index ${Number(g.max_idx).toFixed(3)} (${g.n_variants} ${g.n_variants === 1 ? "site" : "sites"})`
            ),
            pheno_hit: phHit,
            pheno_text: phHit
              ? `${catLbl} · ${cleanPhDesc(phHit.phenotype_summary)}`
              : t("未命中内置克隆库（可在表型页查看或导入自定义库）", "Not in built-in cloned-gene KB (import custom CSV in Phenotype tab)"),
          };
        })
        .sort((a, b) => {
          // 1. 位于显著定位区间内优先；2. HIGH/MODERATE 编码突变优先；3. 五物种克隆表型高分优先；4. SNP-index 峰值优先
          if (a.in_region !== b.in_region) return a.in_region ? -1 : 1;
          const aCoding = a.max_impact === "HIGH" || a.max_impact === "MODERATE" ? 0 : 1;
          const bCoding = b.max_impact === "HIGH" || b.max_impact === "MODERATE" ? 0 : 1;
          if (aCoding !== bCoding) return aCoding - bCoding;
          if (b.ph_score !== a.ph_score) return b.ph_score - a.ph_score;
          const dImp = (impOrder[a.max_impact] ?? 9) - (impOrder[b.max_impact] ?? 9);
          if (dImp !== 0) return dImp;
          return Math.abs(b.max_idx) - Math.abs(a.max_idx);
        });

      if (regions.length > 0) {
        const r0 = regions[0];
        const chr0 = r0.CHROM || r0.chrom || "";
        const st0 = (Number(r0.START ?? r0.start ?? 0) / 1e6).toFixed(2);
        const ed0 = (Number(r0.END ?? r0.end ?? 0) / 1e6).toFixed(2);
        const pk0 = r0.PEAK_SNPINDEX ?? r0.PEAK_DELTA_SNPINDEX ?? r0.PEAK_VALUE ?? r0.peak_value;
        const pk0Txt = pk0 != null && pk0 !== "" && !Number.isNaN(Number(pk0)) ? Number(pk0).toFixed(3) : "—";
        const sig0 = r0.SIGNIFICANCE || r0.significance || "p95";
        const codingGenes = geneRows.filter((g) => g.max_impact === "HIGH" || g.max_impact === "MODERATE");
        const topNames = (codingGenes.length ? codingGenes : geneRows)
          .slice(0, 4)
          .map((g) => g.gene_label)
          .join(isEn() ? ", " : "、");
        $("brief-verdict-title").textContent = t(
          `已锁定 ${regions.length} 个显著定位区间（首选 ${chr0}: ${st0}–${ed0} Mb，峰值 ${pk0Txt}，${sig0}）`,
          `Identified ${regions.length} significant mapping ${regions.length === 1 ? "interval" : "intervals"} (leading interval · ${chr0}: ${st0}–${ed0} Mb, peak ${pk0Txt}, ${sig0})`
        );
        const totalG = state.briefTotalGenes || geneRows.length;
        $("brief-verdict-sub").textContent = geneRows.length
          ? t(
              `定位区间内共梳理出 ${totalG} 个候选基因（高优先排在首页，支持全量翻页与目标基因搜索，含 ${codingGenes.length} 个 HIGH/MODERATE 编码突变基因${topNames ? `：${topNames}` : ""}），可直接一键设计引物！`,
              `Prioritized ${totalG} candidate genes inside mapped intervals (highest-ranked first, full pagination & search enabled, ${codingGenes.length} with HIGH/MODERATE coding mutations${topNames ? `: ${topNames}` : ""}). Select a gene below to design primers.`
            )
          : t(
              `本次未附带 GFF3 基因注释（或区间内均为基因间区），共检出 ${res.candidate_variants_total ?? variants.length} 个区间候选位点；附带 FASTA + GFF3 重跑即可直接列出具体候选基因名。`,
              `No GFF3 annotation attached (or intergenic variants only); ${res.candidate_variants_total ?? variants.length} interval candidate sites called. Attach FASTA + GFF3 to annotate coding genes.`
            );
      } else {
        $("brief-verdict-title").textContent = t(
          "全基因组 SNP-index 图谱与全染色体统计表已生成（未检出超过 p95 的尖锐峰区）",
          "Genome-wide SNP-index plot & chromosome statistics generated (no sharp peak above p95)"
        );
        $("brief-verdict-sub").textContent = t(
          "建议查看上方「交互缩放图谱」或「染色体 SNP 系数表」了解最高峰区域与位点详情。",
          "Open Interactive Viewer or Chrom SNP-index to inspect peak regions and individual variant scores."
        );
      }
    }

    if (generation !== briefGeneration || res !== state.activeJobResults) return;
    state.briefGeneRows = geneRows;
    state.briefTotalGenes = geneRows.length;
    if (!isCmp) renderBriefSiteTableRows();

    // 渲染候选基因表格
    if (!geneRows.length) {
      if ($("btn-brief-view-genes") && !isCmp) {
        $("btn-brief-view-genes").textContent = t("🧬 候选基因 (0)", "🧬 Candidate genes (0)");
      }
      tbody.innerHTML = "";
      wrapEl.classList.add("hidden");
      emptyNote.classList.remove("hidden");
      emptyNote.innerHTML = isCmp
        ? escapeHtml(
            t(
              "当前对比结果暂无带基因注释的受累基因。请确认已附带与 VCF 染色体一致的参考基因组 FASTA 与 GFF3 文件。",
              "No annotated mutated genes found. Ensure matching reference FASTA and GFF3 files were provided."
            )
          )
        : t(
            `当前定位区间暂未注释到基因本体（已检出 <strong>${res.candidate_variants_total ?? variants.length}</strong> 个候选位点）。若您只拖入了 VCF，可从顶部「基因组库」一键选用对应作物的参考基因组和 GFF3，即可立即输出完整候选基因列表！`,
            `No gene-body variants annotated inside mapped intervals (<strong>${res.candidate_variants_total ?? variants.length}</strong> candidate sites found). Attach matching FASTA + GFF3 from Genomes Hub to generate the full candidate gene list.`
          );
      if (!isCmp) refreshBriefServerData(res, generation, targetGenePage, targetSitePage);
      return;
    }

    emptyNote.classList.add("hidden");
    wrapEl.classList.remove("hidden");
    state.briefTraitFilter = savedState ? (savedState.traitFilter || "all") : "all";
    if ($("brief-trait-search")) $("brief-trait-search").value = savedState ? (savedState.traitSearch || "") : "";
    if ($("brief-trait-chips")) {
      $("brief-trait-chips").querySelectorAll(".trait-chip").forEach((b) => b.classList.toggle("active", b.dataset.trait === state.briefTraitFilter));
    }
    renderBriefGeneTableRows();
    loadBriefProteinAnnotations(res, job, geneRows, generation);
    void enrichBriefPhenotypeCorrelations(res, ph, job, geneRows, isCmp, generation);
    if (!isCmp) refreshBriefServerData(res, generation, targetGenePage, targetSitePage);
  }

  const briefProteinAnnotations = new WeakMap();
  async function loadBriefProteinAnnotations(res, job, geneRows, generation) {
    if (!job?.id || !geneRows.length) return;
    try {
      let cacheMap = briefProteinAnnotations.get(res);
      if (!cacheMap) {
        cacheMap = new Map();
        briefProteinAnnotations.set(res, cacheMap);
      }
      const missingAll = geneRows.filter((g) => g.gene_symbol && !cacheMap.has(g.gene_symbol));
      for (let off = 0; off < missingAll.length; off += 60) {
        const batch = missingAll.slice(off, off + 60);
        const body = {
          genes: batch.map((g) => ({
            gene_id: g.gene_symbol,
            hgvs: g.hgvs || "",
            impact: g.max_impact || "",
            pheno_hit: g.pheno_hit || null,
          })),
        };
        const data = await apiFetch(`/api/jobs/${encodeURIComponent(job.id)}/brief-protein-annotations`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        const ann = data?.annotations || {};
        batch.forEach((g) => {
          cacheMap.set(g.gene_symbol, ann[g.gene_symbol] || null);
        });
      }
      if (generation !== briefGeneration || res !== state.activeJobResults) return;
      geneRows.forEach((g) => {
        const cached = cacheMap.get(g.gene_symbol);
        if (cached) {
          g.protein_info = cached;
          if (!g.pheno_hit && cached.cloned_hit) {
            g.pheno_hit = cached.cloned_hit;
            const catLbl = trLabel(cached.cloned_hit.primary_category_id || cached.cloned_hit.primary_category, cached.cloned_hit.primary_category_zh);
            g.pheno_text = `${catLbl} · ${cached.cloned_hit.phenotype_summary}`;
            const phSym = String(cached.cloned_hit.symbol || "").trim();
            if (phSym && g.gene_label && !String(g.gene_label).toLowerCase().includes(phSym.toLowerCase())) {
              g.gene_label = `${g.gene_label} (${phSym})`;
            }
          }
        }
      });
      renderBriefGeneTableRows();
    } catch {}
  }

  function briefProteinCellHtml(g) {
    const p = g.protein_info || {};
    const parts = [];
    if (p.ortholog_id) {
      const pctTxt = p.ortholog_match_pct ? ` (${p.ortholog_match_pct}%)` : "";
      const isCrossSp = Boolean(p.ortholog_species && p.species && String(p.ortholog_species).toLowerCase() !== String(p.species).toLowerCase());
      const spZhMap = { rice: "水稻", arabidopsis: "拟南芥", maize: "玉米", tomato: "番茄", soybean: "大豆", wheat: "小麦", barley: "大麦", sorghum: "高粱", foxtail: "谷子", rapeseed: "油菜", cabbage: "白菜", cucumber: "黄瓜", potato: "马铃薯", pepper: "辣椒", peanut: "花生", cotton: "棉花" };
      const spLabel = isCrossSp ? (spZhMap[String(p.ortholog_species).toLowerCase()] || p.ortholog_species) : "";
      const tagPrefix = isCrossSp ? t(`跨物种同源 (${spLabel})`, `Ortholog (${p.ortholog_species})`) : t("同源参考", "Ortholog");
      parts.push(`<div style="margin-bottom:3px;"><span class="mini-tag" style="background:rgba(15,118,110,0.1);color:#0f766e;">🔗 ${escapeHtml(tagPrefix)}: ${escapeHtml(p.ortholog_id)}${escapeHtml(pctTxt)}</span></div>`);
    }
    if (p.has_domain_hit) {
      const d0 = (p.domain_hits || [])[0] || {};
      const did = d0.pfam || d0.ipr || "";
      parts.push(`<div style="margin-bottom:3px;"><span class="badge domain-hit">⚡ ${escapeHtml(t("命中结构域", "Domain Hit"))}: ${escapeHtml(d0.name || "")}${did ? ` (${escapeHtml(did)})` : ""}</span></div>`);
    }
    if (p.desc) {
      parts.push(`<div class="brief-prot-desc"><strong>${escapeHtml(t("蛋白功能", "Protein"))}：</strong>${escapeHtml(p.desc)}</div>`);
    }
    const doms = p.domains || [];
    if (p.domain_svg || doms.length) {
      const chips = doms.slice(0, 4).map((d) => {
        const did = d.pfam || d.ipr || "";
        const lbl = did ? `${d.name} (${did}: ${d.start}–${d.end})` : `${d.name} (${d.start}–${d.end})`;
        return `<span class="brief-dom-chip${d.hit ? " is-hit" : ""}">${escapeHtml(lbl)}</span>`;
      });
      if (doms.length > 4) chips.push(`<span class="brief-dom-chip more">+${doms.length - 4}</span>`);
      // domain_svg 由后端 protein_annotator 生成，为受信任 SVG
      parts.push(`<div class="brief-prot-dom-box">${p.domain_svg ? `<div class="brief-prot-svg-wrap">${p.domain_svg}</div>` : ""}${chips.length ? `<div class="brief-dom-chips">${chips.join("")}</div>` : ""}</div>`);
    }
    const hasKb = Boolean(g.pheno_hit);
    const phText = hasKb
      ? g.pheno_text
      : (p.desc || doms.length ? "" : g.pheno_text);
    return { badges: parts.join(""), phText };
  }

  function briefExternalLinksHtml(g) {
    const links = (g.protein_info?.external_links || []).filter((l) => /^https?:\/\//i.test(String(l.url || "")));
    if (!links.length) return "";
    return `<div class="brief-ext-links">${links.map((l) => `<a class="brief-ext-chip" href="${escapeHtml(l.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(l.label || "link")} ↗</a>`).join("")}</div>`;
  }

  function setBriefListMode(mode) {
    const m = mode === "sites" ? "sites" : "genes";
    state.briefListMode = m;
    const gp = $("brief-genes-pane"), sp = $("brief-sites-pane");
    if (gp) gp.classList.toggle("hidden", m !== "genes");
    if (sp) sp.classList.toggle("hidden", m !== "sites");
    [["btn-brief-view-genes", "genes"], ["btn-brief-view-sites", "sites"]].forEach(([id, k]) => {
      const b = $(id);
      if (b) { b.classList.toggle("active", m === k); b.setAttribute("aria-pressed", String(m === k)); }
    });
    if (m === "sites") renderBriefSiteTableRows();
  }

  function briefInRegion(chrom, pos) {
    const rf = state.briefRegionFilter;
    if (!rf) return true;
    return String(chrom) === rf.chrom && Number(pos) >= rf.start && Number(pos) <= rf.end;
  }

  function renderBriefSiteTableRows() {
    const tbody = $("brief-sites-table")?.querySelector("tbody");
    if (!tbody) return;
    const res = state.activeJobResults;
    const serverMode = state.briefSiteRowsCache != null;
    const all = state.briefSiteRowsCache ?? (res?.candidate_variants || []);
    const impOrder = { HIGH: 0, MODERATE: 1, LOW: 2, MODIFIER: 3 };
    const q = String(state.briefSiteSearch || "").trim().toLowerCase();
    const sg = state.briefSiteGene;
    const imp = state.briefSiteImpact || "ALL";
    const idxOf = (v) => Math.abs(parseFloat(v.SNPINDEX ?? v.DELTA_SNPINDEX ?? v.SNP_INDEX ?? v.snp_index ?? 0)) || 0;
    let shown = [];
    let matchedTotal = 0;
    let curPage = Math.max(1, Number(state.briefSitePage) || 1);
    let totalPages = 1;
    const ps = Math.max(10, Math.min(200, Number(state.briefSitePageSize) || 50));

    if (serverMode) {
      shown = all;
      matchedTotal = Number(state.briefSiteTotal ?? all.length);
      totalPages = Math.max(1, Number(state.briefSiteTotalPages || Math.ceil(matchedTotal / ps)));
    } else {
      const rows = all.filter((v) => {
        const chrom = v.CHROM || v.chrom || "";
        const pos = Number(v.POSI ?? v.POS ?? 0);
        if (!briefInRegion(chrom, pos)) return false;
        const vi = String(v.IMPACT || v.impact || "MODIFIER").toUpperCase();
        if (imp === "CODING" && vi !== "HIGH" && vi !== "MODERATE") return false;
        if ((imp === "HIGH" || imp === "MODERATE") && vi !== imp) return false;
        if (sg) {
          const vg = String(v.GENE || "").trim();
          const vgid = String(v.GENE_ID || "").trim();
          const matchExact = (sg.symbol && vg === sg.symbol) || (sg.id && (vgid === sg.id || vg === sg.id));
          if (!matchExact) return false;
        } else if (q) {
          const hay = `${chrom} ${pos} ${v.GENE || ""} ${v.GENE_ID || ""} ${v.EFFECT || ""} ${v.HGVS_P || ""} ${v.HGVS_C || ""} ${v.REF || ""} ${v.ALT || ""}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      }).sort((a, b) => {
        const d = (impOrder[String(a.IMPACT || a.impact || "MODIFIER").toUpperCase()] ?? 9) - (impOrder[String(b.IMPACT || b.impact || "MODIFIER").toUpperCase()] ?? 9);
        return d !== 0 ? d : idxOf(b) - idxOf(a);
      });
      matchedTotal = rows.length;
      totalPages = Math.max(1, Math.ceil(matchedTotal / ps));
      curPage = Math.max(1, Math.min(totalPages, curPage));
      state.briefSitePage = curPage;
      state.briefSiteTotalPages = totalPages;
      shown = rows.slice((curPage - 1) * ps, curPage * ps);
    }

    const cnt = $("btn-brief-view-sites");
    if (cnt) cnt.textContent = t(`📍 变异位点 (${matchedTotal.toLocaleString()})`, `📍 Variant sites (${matchedTotal.toLocaleString()})`);
    const cntEl = $("brief-site-count");
    if (cntEl) cntEl.textContent = t(`共 ${matchedTotal.toLocaleString()} 个位点`, `${matchedTotal.toLocaleString()} sites`);
    const more = $("brief-sites-more-note");
    if (more) more.classList.add("hidden");

    const sPager = $("brief-sites-pager");
    if (sPager) {
      sPager.classList.toggle("hidden", matchedTotal <= 0);
      if ($("brief-sites-page-info")) {
        $("brief-sites-page-info").textContent = t(
          `第 ${curPage} / ${totalPages} 页 · 共 ${matchedTotal.toLocaleString()} 个位点`,
          `Page ${curPage} / ${totalPages} · ${matchedTotal.toLocaleString()} sites`
        );
      }
      if ($("btn-brief-sites-prev")) $("btn-brief-sites-prev").disabled = curPage <= 1;
      if ($("btn-brief-sites-next")) $("btn-brief-sites-next").disabled = curPage >= totalPages;
    }

    if (!shown.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="muted" style="text-align:center;padding:18px;">${escapeHtml(t("当前峰区 / 筛选条件下暂无变异位点。", "No variant sites match the current interval / filters."))}</td></tr>`;
      return;
    }
    tbody.innerHTML = shown.map((v, i) => {
      const chrom = v.CHROM || v.chrom || "";
      const pos = Number(v.POSI ?? v.POS ?? 0);
      const vi = String(v.IMPACT || v.impact || "MODIFIER").toUpperCase();
      const gene = String(v.GENE || "");
      const phSym = String(v.PHENO_SYMBOL || "").trim();
      const geneDisp = gene && gene !== "." ? gene : "—";
      const phSymTag = phSym && geneDisp !== "—" && !geneDisp.toLowerCase().includes(phSym.toLowerCase())
        ? ` <span class="mini-tag crop-tag">${escapeHtml(phSym)}</span>`
        : "";
      const hgvs = v.HGVS_P || v.HGVS_C || "";
      return `<tr>
        <td><strong>${escapeHtml(chrom)}</strong>:${pos.toLocaleString()}</td>
        <td style="font-family:var(--mono);font-size:11.5px;">${escapeHtml(v.REF || "")} → ${escapeHtml(v.ALT || "")}</td>
        <td><span class="badge ${escapeHtml(vi.toLowerCase())}">${escapeHtml(vi)}</span><div style="font-size:11.5px;margin-top:3px;">${escapeHtml(v.EFFECT || "—")}</div></td>
        <td>${escapeHtml(geneDisp)}${phSymTag}</td>
        <td style="font-family:var(--mono);font-size:11.5px;">${escapeHtml(hgvs)}</td>
        <td style="font-size:12px;">${escapeHtml(v.DEPTH ?? "—")} / ${idxOf(v).toFixed(3)}</td>
        <td><button type="button" class="btn-table-action brief-site-primer-btn" data-site-idx="${i}">${t("设计引物 →", "Primers →")}</button></td>
      </tr>`;
    }).join("");
    tbody.querySelectorAll(".brief-site-primer-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const v = shown[parseInt(btn.dataset.siteIdx, 10)];
        if (!v) return;
        openPrimerDesignerForVariant({
          CHROM: v.CHROM || v.chrom, POSI: Number(v.POSI ?? v.POS ?? 0), REF: v.REF, ALT: v.ALT, GENE: v.GENE, EFFECT: v.EFFECT,
        });
      });
    });
  }

  function renderBriefGeneTableRows() {
    const geneRows = state.briefGeneRows || [];
    const tbody = $("brief-genes-table")?.querySelector("tbody");
    const countEl = $("brief-trait-count");
    if (!tbody) return;
    const activeTrait = state.briefTraitFilter || "all";
    const q = ($("brief-trait-search")?.value || "").trim().toLowerCase();
    const isServer = Boolean(state.briefGeneServerPaged);
    const ps = Math.max(10, Math.min(200, Number(state.briefGenePageSize) || 25));

    let pageRows = [];
    let totalMatched = 0;
    let totalAll = 0;
    let curPage = Math.max(1, Number(state.briefGenePage) || 1);
    let totalPages = 1;

    if (isServer) {
      pageRows = geneRows;
      totalMatched = Number(state.briefGeneTotal ?? geneRows.length);
      totalAll = Number(state.briefGeneTotalAll || totalMatched);
      totalPages = Math.max(1, Number(state.briefGeneTotalPages || 1));
    } else {
      const filteredAll = geneRows.filter((g) => {
        if (!briefInRegion(g.chrom, g.top_pos)) return false;
        if (activeTrait === "domain_hit") {
          if (!g.protein_info?.has_domain_hit) return false;
        } else if (activeTrait !== "all") {
          const cat = String(g.pheno_hit?.primary_category_id || g.pheno_hit?.primary_category || "").toLowerCase();
          const cats = (g.pheno_hit?.trait_categories || []).map((c) => String(c).toLowerCase());
          let hitCat = false;
          if (activeTrait === "stress") {
            hitCat = cat.includes("stress") || cats.some((c) => c.includes("stress"));
          } else if (activeTrait === "fertility_repro") {
            hitCat = cat === "fertility_repro" || cat === "heading_flower" || cats.includes("fertility_repro") || cats.includes("heading_flower");
          } else if (activeTrait === "leaf_chloroplast" || activeTrait === "leaf_pigment") {
            hitCat = cat === "leaf_chloroplast" || cat === "leaf_pigment" || cats.includes("leaf_chloroplast") || cats.includes("leaf_pigment");
          } else {
            hitCat = cat === activeTrait || cats.includes(activeTrait);
          }
          if (!hitCat) return false;
        }
        if (q) {
          const ph = g.pheno_hit || {};
          const aliases = Array.isArray(ph.aliases) ? ph.aliases.join(" ") : (ph.aliases || "");
          const kws = Array.isArray(ph.keywords) ? ph.keywords.join(" ") : (ph.keywords || "");
          const hay = `${g.gene_label || ""} ${g.gene_symbol || ""} ${g.gene_id || ""} ${g.top_effect || ""} ${g.pheno_text || ""} ${g.chrom || ""} ${ph.symbol || ""} ${aliases} ${ph.full_name || ""} ${kws} ${ph.locus_id || ""} ${ph.msu_id || ""} ${ph.rap_id || ""} ${ph.ortholog_id || ""} ${g.protein_info?.desc || ""} ${g.protein_info?.uniprot_id || ""} ${g.protein_info?.ortholog_id || ""} ${(g.protein_info?.domains || []).map((d) => `${d.name} ${d.pfam} ${d.ipr}`).join(" ")}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });
      totalMatched = filteredAll.length;
      totalAll = geneRows.length;
      totalPages = Math.max(1, Math.ceil(totalMatched / ps));
      curPage = Math.max(1, Math.min(totalPages, curPage));
      state.briefGenePage = curPage;
      state.briefGeneTotal = totalMatched;
      state.briefGeneTotalAll = totalAll;
      state.briefGeneTotalPages = totalPages;
      pageRows = filteredAll.slice((curPage - 1) * ps, curPage * ps);
    }

    const filtered = pageRows;
    if (countEl) {
      const hasFilter = activeTrait !== "all" || Boolean(q) || Boolean(state.briefRegionFilter);
      const domCapNote = (activeTrait === "domain_hit" && state.briefDomainScanCapped && state.briefDomainScanLimit)
        ? t(`（已按优先序筛查前 ${state.briefDomainScanLimit} 个基因）`, ` (scanned top ${state.briefDomainScanLimit} prioritized genes)`)
        : "";
      countEl.textContent = hasFilter
        ? `${t(`匹配 ${totalMatched.toLocaleString()} / ${totalAll.toLocaleString()} 个基因`, `${totalMatched.toLocaleString()} / ${totalAll.toLocaleString()} matched`)}${domCapNote}`
        : (totalAll > 0 ? t(`共 ${totalAll.toLocaleString()} 个基因（Top 25 排在首页）`, `${totalAll.toLocaleString()} genes total (Top 25 first)`) : "");
    }

    const genesTab = $("btn-brief-view-genes");
    if (genesTab && state.activeJobResults?.job?.mode !== "compare") {
      genesTab.textContent = t(`🧬 候选基因 (${totalMatched.toLocaleString()})`, `🧬 Candidate genes (${totalMatched.toLocaleString()})`);
    }

    const gPager = $("brief-genes-pager");
    if (gPager) {
      gPager.classList.toggle("hidden", totalMatched <= 0);
      const startN = totalMatched > 0 ? (curPage - 1) * ps + 1 : 0;
      const endN = Math.min(totalMatched, startN + filtered.length - 1);
      if ($("brief-genes-page-info")) {
        $("brief-genes-page-info").textContent = t(
          `第 ${curPage} / ${totalPages} 页 · 显示第 ${startN.toLocaleString()}–${endN.toLocaleString()} 条 / 共 ${totalMatched.toLocaleString()} 个基因`,
          `Page ${curPage} / ${totalPages} · Showing ${startN.toLocaleString()}–${endN.toLocaleString()} of ${totalMatched.toLocaleString()} genes`
        );
      }
      if ($("btn-brief-genes-first")) $("btn-brief-genes-first").disabled = curPage <= 1;
      if ($("btn-brief-genes-prev")) $("btn-brief-genes-prev").disabled = curPage <= 1;
      if ($("btn-brief-genes-next")) $("btn-brief-genes-next").disabled = curPage >= totalPages;
      if ($("btn-brief-genes-last")) $("btn-brief-genes-last").disabled = curPage >= totalPages;
    }

    if (!filtered.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="muted" style="text-align:center;padding:18px;">${escapeHtml(
        t("当前峰区 / 表型 / 关键词条件下无匹配候选基因，可清空筛选查看全部。", "No candidate genes match the selected interval, trait or keyword.")
      )}</td></tr>`;
      return;
    }

    const baseOffset = (curPage - 1) * ps;
    tbody.innerHTML = filtered
      .map((g, idx) => {
        const rankNum = Number(g.rank || (baseOffset + idx + 1));
        const rankCls = rankNum === 1 ? "top1" : rankNum === 2 ? "top2" : rankNum === 3 ? "top3" : "";
        const impLow = String(g.max_impact || "modifier").toLowerCase();
        const phIsOrtho = Boolean(g.pheno_hit?.via_ortholog);
        const phSpText = g.pheno_hit
          ? (phIsOrtho
              ? t(`${spLabel(g.pheno_hit.species || "rice", g.pheno_hit.species_zh || "水稻")}同源`, `${spLabel(g.pheno_hit.species || "rice", g.pheno_hit.species_zh || "水稻")} Ortholog`)
              : spLabel(g.pheno_hit.species || "rice", g.pheno_hit.species_zh || "水稻"))
          : "";
        const phTier = String(g.pheno_hit?.best_tier || g.pheno_hit?.correlation_tier || "").trim();
        const phTierHtml = phTier
          ? `<span class="tier-badge tier-${escapeHtml(phTier.toLowerCase())}" style="padding:1px 7px;font-size:10.5px;">${escapeHtml(t(`${phTier} 级`, `Tier ${phTier}`))}</span>`
          : `<span class="tier-badge tier-b" style="padding:1px 7px;font-size:10.5px;">${escapeHtml(t(phIsOrtho ? "同源克隆" : "克隆基因", phIsOrtho ? "Ortholog KB" : "Cloned KB"))}</span>`;
        const phBadge = g.pheno_hit
          ? `<div style="margin-bottom:3px;">${phTierHtml} <span class="ph-sp-badge sp-${escapeHtml(g.pheno_hit.species || "rice")}"${phIsOrtho ? ` title="${escapeHtml(t("跨物种直系同源表型参考", "Cross-species ortholog phenotype reference"))}"` : ""}>${escapeHtml(phSpText)}</span> <span class="mini-tag crop-tag">${escapeHtml(trLabel(g.pheno_hit.primary_category_id || g.pheno_hit.primary_category, g.pheno_hit.primary_category_zh))}</span></div>`
          : "";
        const prot = briefProteinCellHtml(g);
        const aa = g.protein_info?.aa_change || {};
        const aaLbl = isEn() ? aa.label_en : aa.label_zh;
        const aaParts = [];
        if (aa.pos_aa && g.protein_info?.protein_len) aaParts.push(`${aa.pos_aa} / ${g.protein_info.protein_len} aa`);
        else if (g.protein_info?.protein_len) aaParts.push(`${g.protein_info.protein_len} aa`);
        if (aaLbl) aaParts.push(aaLbl);
        const aaMeta = aaParts.length ? `<div class="brief-aa-meta">${escapeHtml(aaParts.join(" · "))}</div>` : "";
        return `
          <tr>
            <td><span class="brief-rank-pill ${rankCls}">#${rankNum}</span></td>
            <td>
              <div class="cmp-gene-cell">
                <strong>${escapeHtml(g.gene_label)}</strong>
                <span>${escapeHtml(g.chrom)}:${Number(g.top_pos || 0).toLocaleString()}</span>
              </div>
            </td>
            <td>
              <span class="badge ${escapeHtml(impLow)}">${escapeHtml(g.max_impact)}</span>
              <div style="font-size:11.5px;margin-top:3px;">${escapeHtml(g.top_effect)}</div>
            </td>
            <td style="font-size:11.5px;"><code style="font-family:var(--mono);">${escapeHtml(g.hgvs)}</code>${aaMeta}</td>
            <td style="font-size:12px;">${escapeHtml(g.signal_text)}</td>
            <td>
              <div class="ph-pheno-cell">
                ${phBadge}
                ${prot.badges}
                ${prot.phText ? `<span>${escapeHtml(prot.phText)}</span>` : ""}
                ${briefExternalLinksHtml(g)}
              </div>
            </td>
            <td>
              <div class="brief-row-actions">
                <button type="button" class="btn-table-action brief-primer-btn" data-bg-idx="${idx}">${t("设计引物 →", "Primers →")}</button>
                ${state.activeJobResults?.job?.mode !== "compare" && g.n_variants ? `<button type="button" class="btn-table-action brief-gene-sites-btn" data-bg-idx="${idx}">${t(`位点 (${g.n_variants})`, `Sites (${g.n_variants})`)}</button>` : ""}
              </div>
            </td>
          </tr>`;
      })
      .join("");

    tbody.querySelectorAll(".brief-gene-sites-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const g = filtered[parseInt(btn.dataset.bgIdx, 10)];
        if (!g) return;
        state.briefSiteGene = { symbol: g.gene_symbol || "", id: g.gene_id || g.gene_symbol || "" };
        state.briefSiteSearch = "";
        state.briefSitePage = 1;
        if ($("brief-site-search")) $("brief-site-search").value = g.gene_symbol;
        setBriefListMode("sites");
        void loadBriefSitesPage(1, briefGeneration);
      });
    });
    tbody.querySelectorAll(".brief-primer-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const g = filtered[parseInt(btn.dataset.bgIdx, 10)];
        if (!g) return;
        openPrimerDesignerForVariant({
          CHROM: g.chrom,
          POSI: g.top_pos,
          REF: g.top_ref,
          ALT: g.top_alt,
          GENE: g.gene_symbol,
          EFFECT: g.top_effect,
        });
      });
    });
  }

  // 本机硬件体检与页面文件预警模块已抽离至 ./modules/hardware_env.js
  /* ==================== 开源许可与学术引用弹窗 ==================== */
  function openLegalModal() {
    $("legal-backdrop")?.classList.remove("hidden");
    $("legal-modal")?.classList.remove("hidden");
  }

  function closeLegalModal() {
    $("legal-backdrop")?.classList.add("hidden");
    $("legal-modal")?.classList.add("hidden");
  }

  function bindLegalModalEvents() {
    $("btn-toggle-legal").addEventListener("click", openLegalModal);
    $("btn-close-legal").addEventListener("click", closeLegalModal);
    $("legal-backdrop").addEventListener("click", closeLegalModal);
    $("btn-legal-copy-cite").addEventListener("click", async () => {
      const text =
        "Routine plant resequencing analysis, bulked segregant mapping, and comparative variant profiling were performed using SeqFree v3.2.0 (evolved from PhenoBSA v1.x; GPL-3.0; https://github.com/killlove4047-cloud/SeqFree; project concept DOI: 10.5281/zenodo.25012994), which locally extends the MutMap v3.0.0 core engine (Sugihara et al., 2022, PeerJ 10:e13170; Abe et al., 2012, Nat Biotechnol 30:174-178) with complementary G'-value (Magwene et al., 2011) and ED^4 (Hill et al., 2013) concordance assessment (not independent evidence). Optional upstream read preprocessing, alignment, and variant calling workflows employ fastp (Chen, 2023, iMeta 2:e107), minibwa (Li & Homer, 2026, Bioinformatics btag856), SAMtools, and BCFtools (Danecek et al., 2021, GigaScience 10:giab008). Reference genomes and cloned-gene functional annotations were linked to public resources including FunRiceGenes (Huang et al., 2022), Oryzabase (Kurata & Yamazaki, 2006), RAP-DB (Sakai et al., 2013), MSU RGAP (Kawahara et al., 2013), MBKbase (Peng et al., 2020), Ensembl Plants (Yates et al., 2022, Nucleic Acids Res 50:D996-D1003; Release 60), NCBI Plant Gene (TAIR/Araport11 nomenclature), MaizeGDB (Woodhouse et al., 2021), Sol Genomics Network (Fernandez-Pozo et al., 2015), and SoyBase (Brown et al., 2021).";
      try {
        await navigator.clipboard.writeText(text);
        toast(t("已复制英文 SCI 论文 Methods 标准引用段落！", "English Methods template copied. Check the tools and references against your analysis."), "ok");
      } catch {
        toast(t("请手动从 THIRD_PARTY_LICENSES.md 复制引用文本", "Please copy citation text from THIRD_PARTY_LICENSES.md"), "info");
      }
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    void init();
  }
