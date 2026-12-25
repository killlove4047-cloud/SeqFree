/* SeqFree 染色体 SNP 统计表、滑动窗口明细表与 KPI 联动模块（ES Module） */
import { $, escapeHtml, bindDownloadAnchor, renderColoredBases } from "./dom.js";

export function createChromWindowTablesModule({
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
}) {
  /* ==================== 染色体 SNP 系数统计表与位点明细模块 ==================== */
  function syncChromMiniCardActive(overrideKey = null) {
    const key = overrideKey || (state.csSig === "p99" ? "p99" : state.csSig === "p95" ? "p95" : "all");
    document.querySelectorAll("#subtab-chromstats [data-cs-kpi]").forEach((card) => {
      card.classList.toggle("mini-active", card.dataset.csKpi === key);
    });
  }

  function bindChromStatsEvents() {
    document.querySelectorAll("#subtab-chromstats [data-cs-kpi]").forEach((card) => {
      const trigger = () => {
        const k = card.dataset.csKpi || "all";
        if (k === "chroms") {
          state.csChrom = "ALL";
          state.csSig = "ALL";
          state.csPage = 1;
          document.querySelectorAll("#cs-chrom-pills .mm-chr-pill").forEach((p) => {
            p.classList.toggle("active", p.dataset.csChrom === "ALL");
          });
          document.querySelectorAll("#cs-summary-table tbody tr").forEach((tr) => {
            tr.classList.remove("cs-row-selected");
          });
          document.querySelectorAll("#cs-sig-group .filter-pill").forEach((b) => {
            b.classList.toggle("active", b.dataset.csSig === "ALL");
          });
          syncChromMiniCardActive("chroms");
          loadChromSitesPage();
          scrollElementIntoView($("cs-summary-card"));
          return;
        }
        const sigTarget = k === "p99" ? "p99" : k === "p95" ? "p95" : "ALL";
        state.csSig = sigTarget;
        state.csPage = 1;
        document.querySelectorAll("#cs-sig-group .filter-pill").forEach((b) => {
          b.classList.toggle("active", b.dataset.csSig === sigTarget);
        });
        syncChromMiniCardActive(k);
        loadChromSitesPage();
        scrollElementIntoView($("cs-sites-card"));
      };
      card.addEventListener("click", trigger);
      card.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          trigger();
        }
      });
    });

    document.querySelectorAll("#cs-sig-group .filter-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.csSig = btn.dataset.csSig || "ALL";
        state.csPage = 1;
        document.querySelectorAll("#cs-sig-group .filter-pill").forEach((b) => {
          b.classList.toggle("active", b === btn);
        });
        syncChromMiniCardActive();
        loadChromSitesPage();
      });
    });

    $("cs-min-index").addEventListener("input", () => {
      clearTimeout(state.csSearchTimer);
      state.csSearchTimer = setTimeout(() => {
        state.csMinIndex = $("cs-min-index").value.trim();
        state.csPage = 1;
        loadChromSitesPage();
      }, 220);
    });

    $("cs-sort-select").addEventListener("change", () => {
      const [sb, sd] = ($("cs-sort-select").value || "pos:asc").split(":");
      state.csSortBy = sb || "pos";
      state.csSortDir = sd || "asc";
      state.csPage = 1;
      loadChromSitesPage();
    });

    $("cs-search-input").addEventListener("input", () => {
      clearTimeout(state.csSearchTimer);
      state.csSearchTimer = setTimeout(() => {
        state.csSearch = $("cs-search-input").value.trim();
        state.csPage = 1;
        loadChromSitesPage();
      }, 220);
    });

    $("btn-cs-prev").addEventListener("click", () => {
      if (state.csPage > 1) {
        state.csPage -= 1;
        loadChromSitesPage();
      }
    });
    $("btn-cs-next").addEventListener("click", () => {
      if (state.csPage < state.csTotalPages) {
        state.csPage += 1;
        loadChromSitesPage();
      }
    });

    $("btn-cs-export-filtered").addEventListener("click", () => {
      if (!state.activeJobId) return;
      const params = new URLSearchParams({
        chrom: state.csChrom || "ALL",
        sig: state.csSig || "ALL",
        search: state.csSearch || "",
      });
      if (state.csMinIndex !== "") params.set("min_index", state.csMinIndex);
      const url = `/api/jobs/${encodeURIComponent(state.activeJobId)}/chrom-sites/export?${params.toString()}`;
      const a = document.createElement("a");
      a.href = url;
      a.download = "";
      a.click();
    });
  }

  function renderChromStatsTab(res) {
    const cs = res.chrom_stats;
    const emptyEl = $("cs-empty-msg");
    const contentEl = $("cs-content");
    if (!cs || !cs.enabled || !(cs.chroms || []).length) {
      bindDownloadAnchor("btn-cs-export-summary-csv", "");
      bindDownloadAnchor("btn-cs-export-summary-tsv", "");
      bindDownloadAnchor("btn-cs-export-all-sites", "");
      emptyEl.classList.remove("hidden");
      contentEl.classList.add("hidden");
      return;
    }

    emptyEl.classList.add("hidden");
    contentEl.classList.remove("hidden");

    const chroms = cs.chroms || [];
    const total = cs.total || {};
    const metric = cs.metric_name || "SNP-index";
    const binDefs = cs.bin_defs || [];

    $("cs-summary-title").textContent = `按染色体 ${metric} 统计汇总表`;
    $("cs-sites-title").textContent = `分染色体 ${metric} 全部位点明细表`;

    $("cs-kpi-chroms").textContent = String(chroms.length);
    $("cs-kpi-sites").textContent = (total.n_sites ?? 0).toLocaleString();
    $("cs-kpi-p95").textContent = `${(total.n_p95 ?? 0).toLocaleString()} (${total.pct_p95 ?? 0}%)`;
    $("cs-kpi-p99").textContent = `${(total.n_p99 ?? 0).toLocaleString()} (${total.pct_p99 ?? 0}%)`;

    bindDownloadAnchor("btn-cs-export-summary-csv", cs.summary_csv_url);
    bindDownloadAnchor("btn-cs-export-summary-tsv", cs.summary_tsv_url);
    bindDownloadAnchor("btn-cs-export-all-sites", cs.sites_csv_url);

    // 渲染按染色体汇总表
    const thead = $("cs-summary-table").querySelector("thead");
    const tbody = $("cs-summary-table").querySelector("tbody");
    thead.innerHTML = `
      <tr>
        <th>染色体</th>
        <th>有效位点 (SNP/INDEL)</th>
        <th>平均深度</th>
        <th>${escapeHtml(metric)} 均值 / 中位</th>
        <th>最大值</th>
        <th>≥ p95 (占比)</th>
        <th>≥ p99 (占比)</th>
        ${binDefs.map((b) => `<th>${escapeHtml(b.label)}</th>`).join("")}
        <th>峰值滑窗位置 (峰值)</th>
        <th>候选区 / HIGH+MOD</th>
      </tr>`;

    const buildRowHtml = (r, isTotal) => {
      const peakStr =
        r.peak_win_pos != null && r.peak_win_index != null
          ? `${Number(r.peak_win_pos).toLocaleString()} (${r.peak_win_index})`
          : "—";
      const cls = isTotal ? "cs-total-row" : (state.csChrom === r.chrom ? "cs-row-selected" : "");
      const dataAttr = isTotal ? 'data-chrom="ALL"' : `data-chrom="${escapeHtml(r.chrom)}"`;
      const p99Badge = r.n_p99 > 0 ? `<span class="badge high">${r.n_p99} (${r.pct_p99}%)</span>` : `0 (0%)`;
      const p95Text = r.n_p95 > 0 ? `<strong>${r.n_p95}</strong> (${r.pct_p95}%)` : `0 (0%)`;
      const hmText = r.n_high_mod > 0 ? `<span class="badge moderate">${r.n_high_mod}</span>` : "0";
      return `
        <tr class="${cls}" ${dataAttr} title="${isTotal ? "点击显示全基因组全部位点" : `点击筛选 ${escapeHtml(r.chrom)} 的全部位点`}">
          <td><strong>${escapeHtml(r.chrom)}</strong></td>
          <td class="tabular"><strong>${r.n_sites.toLocaleString()}</strong> <span class="muted">(${r.n_snps}/${r.n_indels})</span></td>
          <td class="tabular">${r.mean_depth}×</td>
          <td class="tabular">${r.mean_index} / ${r.median_index}</td>
          <td class="tabular"><strong>${r.max_index}</strong></td>
          <td class="tabular">${p95Text}</td>
          <td class="tabular">${p99Badge}</td>
          ${binDefs.map((b) => `<td class="tabular">${(r.bins?.[b.key] ?? 0).toLocaleString()}</td>`).join("")}
          <td class="tabular">${peakStr}</td>
          <td class="tabular">${r.n_candidate_regions} / ${hmText}</td>
        </tr>`;
    };

    tbody.innerHTML = chroms.map((r) => buildRowHtml(r, false)).join("") + buildRowHtml(total, true);
    tbody.querySelectorAll("tr").forEach((tr) => {
      tr.addEventListener("click", () => {
        selectChromStatsFilter(tr.dataset.chrom || "ALL");
      });
    });

    // 渲染染色体快速切换胶囊条
    const pillsWrap = $("cs-chrom-pills");
    const allPill = `<button type="button" class="mm-chr-pill active" data-cs-chrom="ALL">全部染色体 (${(total.n_sites ?? 0).toLocaleString()})</button>`;
    const chrPills = chroms
      .map(
        (c) =>
          `<button type="button" class="mm-chr-pill" data-cs-chrom="${escapeHtml(c.chrom)}">${escapeHtml(c.chrom)} (${c.n_sites.toLocaleString()})</button>`
      )
      .join("");
    pillsWrap.innerHTML = allPill + chrPills;
    pillsWrap.querySelectorAll(".mm-chr-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        selectChromStatsFilter(pill.dataset.csChrom || "ALL");
      });
    });

    // 重置筛选条件并拉取第 1 页明细
    state.csChrom = "ALL";
    state.csSig = "ALL";
    state.csPage = 1;
    state.csSortBy = "pos";
    state.csSortDir = "asc";
    state.csMinIndex = "";
    state.csSearch = "";
    $("cs-min-index").value = "";
    $("cs-search-input").value = "";
    $("cs-sort-select").value = "pos:asc";
    document.querySelectorAll("#cs-sig-group .filter-pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.csSig === "ALL");
    });
    syncChromMiniCardActive("all");
    state.pendingSites = true;
  }

  function selectChromStatsFilter(chromName) {
    state.csChrom = chromName || "ALL";
    state.csPage = 1;
    document.querySelectorAll("#cs-chrom-pills .mm-chr-pill").forEach((p) => {
      p.classList.toggle("active", p.dataset.csChrom === state.csChrom);
    });
    document.querySelectorAll("#cs-summary-table tbody tr").forEach((tr) => {
      if (tr.classList.contains("cs-total-row")) return;
      tr.classList.toggle("cs-row-selected", tr.dataset.chrom === state.csChrom);
    });
    loadChromSitesPage();
  }

  async function loadChromSitesPage() {
    state.pendingSites = false;
    if (!state.activeJobId) return;
    const params = new URLSearchParams({
      chrom: state.csChrom || "ALL",
      sig: state.csSig || "ALL",
      search: state.csSearch || "",
      sort_by: state.csSortBy || "pos",
      sort_dir: state.csSortDir || "asc",
      page: String(state.csPage || 1),
      page_size: "100",
    });
    if (state.csMinIndex !== "") params.set("min_index", state.csMinIndex);

    const ticket = state.pageRequests.chrom = {job:state.activeJobId};
    const csTbody = $("cs-sites-table")?.querySelector("tbody");
    if (csTbody) {
      csTbody.innerHTML = `<tr><td colspan="9" class="muted" style="text-align:center;padding:16px;">${escapeHtml(t("⏳ 正在加载位点明细…", "⏳ Loading site records…"))}</td></tr>`;
    }
    try {
      const data = await apiFetch(`/api/jobs/${encodeURIComponent(state.activeJobId)}/chrom-sites?${params.toString()}`);
      if (ticket !== state.pageRequests.chrom || ticket.job !== state.activeJobId) return;
      state.csTotalPages = data.total_pages || 1;
      state.csPage = data.page || 1;
      renderChromSitesTable(data);
    } catch (err) {
      if (ticket !== state.pageRequests.chrom || ticket.job !== state.activeJobId) return;
      if (csTbody) {
        csTbody.innerHTML = `<tr><td colspan="9" class="muted" style="text-align:center;padding:18px;">⚠️ ${escapeHtml(
          t(`加载位点明细失败：${err.message}`, `Failed to load site records: ${err.message}`)
        )} <button type="button" class="btn btn-secondary btn-xs" id="btn-cs-retry-inline" style="margin-left:8px;">${escapeHtml(t("重试", "Retry"))}</button></td></tr>`;
        $("btn-cs-retry-inline")?.addEventListener("click", () => loadChromSitesPage());
      }
      toast(t(`加载位点明细失败：${err.message}`, `Failed to load site records: ${err.message}`), "error");
    }
  }

  function renderChromSitesTable(data) {
    const metric = data.metric_name || "SNP-index";
    const items = data.items || [];
    const chromLabel = state.csChrom === "ALL" ? t("全基因组", "Whole genome") : state.csChrom;
    $("cs-sites-count-bar").textContent =
      t(`当前范围：${chromLabel} · 共匹配 ${(data.total || 0).toLocaleString()} 个位点（本页展示 ${items.length} 条）`, `Scope: ${chromLabel} · ${(data.total || 0).toLocaleString()} matches (${items.length} on this page)`);
    $("cs-page-info").textContent = t(`第 ${data.page} / ${data.total_pages} 页 · 共 ${(data.total || 0).toLocaleString()} 条`, `Page ${data.page}/${data.total_pages} · ${(data.total || 0).toLocaleString()} records`);
    $("btn-cs-prev").disabled = data.page <= 1;
    $("btn-cs-next").disabled = data.page >= data.total_pages;

    const thead = $("cs-sites-table").querySelector("thead");
    const tbody = $("cs-sites-table").querySelector("tbody");
    thead.innerHTML = `
      <tr>
        <th>染色体</th>
        <th>物理位置</th>
        <th>REF → ALT</th>
        <th>类型</th>
        <th>深度</th>
        <th>${escapeHtml(metric)}</th>
        <th>p95 / p99 阈值</th>
        <th>显著性</th>
        <th>影响级别</th>
        <th>基因 / 效应 / HGVS</th>
        <th>操作</th>
      </tr>`;

    if (!items.length) {
      tbody.innerHTML = `<tr><td colspan="11" class="empty-hint">${escapeHtml(t("当前筛选条件下无匹配位点，请放宽条件。", "No matching sites. Try broader filters."))}</td></tr>`;
      return;
    }

    tbody.innerHTML = items
      .map((s, idx) => {
        const pct = Math.max(0, Math.min(100, Math.abs(s.snp_index) * 100));
        const fillCls = s.sig === "p99" ? "high" : s.sig === "p95" ? "mid" : "";
        const sigBadge =
          s.sig === "p99"
            ? `<span class="badge high">p99</span>`
            : s.sig === "p95"
              ? `<span class="badge moderate">p95</span>`
              : `<span class="muted">—</span>`;
        const impUp = (s.impact || "").toUpperCase();
        const impBadge =
          impUp === "HIGH"
            ? `<span class="badge high">HIGH</span>`
            : impUp === "MODERATE"
              ? `<span class="badge moderate">MODERATE</span>`
              : impUp === "LOW"
                ? `<span class="badge low">LOW</span>`
                : impUp
                  ? `<span class="badge modifier">${escapeHtml(impUp)}</span>`
                  : `<span class="muted">—</span>`;
        const refAlt =
          s.ref && s.alt ? `${renderColoredBases(s.ref)} → ${renderColoredBases(s.alt)}` : `<span class="muted">—</span>`;
        const geneWithSym =
          s.gene && s.pheno_symbol && !String(s.gene).toLowerCase().includes(String(s.pheno_symbol).toLowerCase())
            ? `${s.gene} (${s.pheno_symbol})`
            : s.gene;
        const annParts = [geneWithSym, s.effect, s.hgvs_p].filter(Boolean);
        const annHtml = annParts.length ? escapeHtml(annParts.join(" · ")) : `<span class="muted">—</span>`;
        const canPrimer = Boolean(s.ref && s.alt);
        const actionBtn = canPrimer
          ? `<button type="button" class="btn-table-action cs-primer-btn" data-cs-idx="${idx}">设计引物</button>`
          : `<span class="muted">—</span>`;

        return `
          <tr>
            <td><strong>${escapeHtml(s.chrom)}</strong></td>
            <td class="tabular">${Number(s.pos).toLocaleString()} ${copyValueButton(`${s.chrom}:${s.pos}`)}</td>
            <td>${refAlt}</td>
            <td>${escapeHtml((s.variant || "").toUpperCase())}</td>
            <td class="tabular">${s.depth}×</td>
            <td>
              <span class="cs-idx-cell">
                <span class="cs-idx-bar"><span class="cs-idx-fill ${fillCls}" style="width:${pct.toFixed(1)}%"></span></span>
                <strong>${Number(s.snp_index).toFixed(4)}</strong>
              </span>
            </td>
            <td class="tabular muted">${Number(s.p95).toFixed(4)} / ${Number(s.p99).toFixed(4)}</td>
            <td>${sigBadge}</td>
            <td>${impBadge}</td>
            <td style="max-width:260px;white-space:normal;">${annHtml}</td>
            <td>${actionBtn}</td>
          </tr>`;
      })
      .join("");

    tbody.querySelectorAll(".cs-primer-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const s = items[parseInt(btn.dataset.csIdx, 10)];
        if (!s) return;
        openPrimerDesignerForVariant({
          CHROM: s.chrom,
          POSI: s.pos,
          REF: s.ref,
          ALT: s.alt,
          GENE: s.gene,
          EFFECT: s.effect,
        });
      });
    });
  }

  /* ==================== 滑动窗口明细表与顶部 KPI 点击联动 ==================== */
  function syncSwMiniCardActive(overrideKey = null) {
    const key = overrideKey || (state.swSig === "p99" ? "p99" : state.swSig === "p95" ? "p95" : "all");
    document.querySelectorAll("#subtab-windows [data-sw-kpi]").forEach((card) => {
      card.classList.toggle("mini-active", card.dataset.swKpi === key);
    });
  }

  function bindSlidingWindowsEvents() {
    document.querySelectorAll("#subtab-windows [data-sw-kpi]").forEach((card) => {
      const trigger = () => {
        const k = card.dataset.swKpi || "all";
        if (k === "chroms") {
          state.swChrom = "ALL";
          state.swSig = "ALL";
        } else {
          state.swSig = k === "p99" ? "p99" : k === "p95" ? "p95" : "ALL";
        }
        state.swPage = 1;
        document.querySelectorAll("#sw-chrom-pills .mm-chr-pill").forEach((p) => {
          p.classList.toggle("active", p.dataset.swChrom === state.swChrom);
        });
        document.querySelectorAll("#sw-sig-group .filter-pill").forEach((b) => {
          b.classList.toggle("active", b.dataset.swSig === state.swSig);
        });
        syncSwMiniCardActive(k);
        loadSlidingWindowsPage();
        scrollElementIntoView($("sw-table-card"));
      };
      card.addEventListener("click", trigger);
      card.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          trigger();
        }
      });
    });

    document.querySelectorAll("#sw-sig-group .filter-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.swSig = btn.dataset.swSig || "ALL";
        state.swPage = 1;
        document.querySelectorAll("#sw-sig-group .filter-pill").forEach((b) => {
          b.classList.toggle("active", b === btn);
        });
        syncSwMiniCardActive();
        loadSlidingWindowsPage();
      });
    });

    $("sw-min-index").addEventListener("input", () => {
      clearTimeout(state.swSearchTimer);
      state.swSearchTimer = setTimeout(() => {
        state.swMinIndex = $("sw-min-index").value.trim();
        state.swPage = 1;
        loadSlidingWindowsPage();
      }, 220);
    });

    $("sw-sort-select").addEventListener("change", () => {
      const [sb, sd] = ($("sw-sort-select").value || "snp_index:desc").split(":");
      state.swSortBy = sb || "snp_index";
      state.swSortDir = sd || "desc";
      state.swPage = 1;
      loadSlidingWindowsPage();
    });

    $("sw-search-input").addEventListener("input", () => {
      clearTimeout(state.swSearchTimer);
      state.swSearchTimer = setTimeout(() => {
        state.swSearch = $("sw-search-input").value.trim();
        state.swPage = 1;
        loadSlidingWindowsPage();
      }, 220);
    });

    $("btn-sw-prev").addEventListener("click", () => {
      if (state.swPage > 1) {
        state.swPage -= 1;
        loadSlidingWindowsPage();
      }
    });

    $("btn-sw-next").addEventListener("click", () => {
      if (state.swPage < state.swTotalPages) {
        state.swPage += 1;
        loadSlidingWindowsPage();
      }
    });

    $("btn-sw-export-filtered").addEventListener("click", () => {
      if (!state.activeJobId) return;
      const params = new URLSearchParams({
        chrom: state.swChrom || "ALL",
        sig: state.swSig || "ALL",
        search: state.swSearch || "",
      });
      if (state.swMinIndex !== "") params.set("min_index", state.swMinIndex);
      const url = `/api/jobs/${encodeURIComponent(state.activeJobId)}/sliding-windows/export?${params.toString()}`;
      const a = document.createElement("a");
      a.href = url;
      a.download = "";
      a.click();
    });
  }

  async function loadSlidingWindowsTab(resetFilters = false) {
    if (!state.activeJobId) return;
    if (resetFilters) {
      state.swChrom = "ALL";
      state.swSig = "ALL";
      state.swMinIndex = "";
      state.swSearch = "";
      state.swSortBy = "snp_index";
      state.swSortDir = "desc";
      state.swPage = 1;
      $("sw-min-index").value = "";
      $("sw-search-input").value = "";
      $("sw-sort-select").value = "snp_index:desc";
      document.querySelectorAll("#sw-sig-group .filter-pill").forEach((b) => {
        b.classList.toggle("active", b.dataset.swSig === "ALL");
      });
      syncSwMiniCardActive("all");
    }
    await loadSlidingWindowsPage(true);
  }

  async function loadSlidingWindowsPage(refreshChromPills = false) {
    if (!state.activeJobId) return;
    const params = new URLSearchParams({
      chrom: state.swChrom || "ALL",
      sig: state.swSig || "ALL",
      search: state.swSearch || "",
      sort_by: state.swSortBy || "snp_index",
      sort_dir: state.swSortDir || "desc",
      page: String(state.swPage || 1),
      page_size: "100",
    });
    if (state.swMinIndex !== "") params.set("min_index", state.swMinIndex);

    const ticket = state.pageRequests.sliding = {job:state.activeJobId};
    const swTbody = $("sw-table")?.querySelector("tbody");
    if (swTbody) {
      swTbody.innerHTML = `<tr><td colspan="6" class="muted" style="text-align:center;padding:16px;">${escapeHtml(t("⏳ 正在加载滑动窗口明细…", "⏳ Loading sliding windows…"))}</td></tr>`;
    }
    try {
      const data = await apiFetch(`/api/jobs/${encodeURIComponent(state.activeJobId)}/sliding-windows?${params.toString()}`);
      if (ticket !== state.pageRequests.sliding || ticket.job !== state.activeJobId) return;
      state.swTotalPages = data.total_pages || 1;
      state.swPage = data.page || 1;
      state.swLoadedJobId = state.activeJobId;

      const hasWindows = (data.total_all || 0) > 0;
      $("sw-empty-msg").classList.toggle("hidden", hasWindows);
      $("sw-content").classList.toggle("hidden", !hasWindows);
      if (!hasWindows) return;

      const chroms = data.chroms || [];
      $("sw-kpi-chroms").textContent = String(chroms.length);
      $("sw-kpi-total").textContent = (data.total_all ?? 0).toLocaleString();
      $("sw-kpi-p95").textContent = (data.n_p95 ?? 0).toLocaleString();
      $("sw-kpi-p99").textContent = (data.n_p99 ?? 0).toLocaleString();

      if (refreshChromPills || !$("sw-chrom-pills").children.length) {
        const pillsWrap = $("sw-chrom-pills");
        const allPill = `<button type="button" class="mm-chr-pill${state.swChrom === "ALL" ? " active" : ""}" data-sw-chrom="ALL">${escapeHtml(t("全部染色体", "All Chromosomes"))} (${(data.total_all ?? 0).toLocaleString()})</button>`;
        const chrPills = chroms
          .map(
            (c) =>
              `<button type="button" class="mm-chr-pill${state.swChrom === c.chrom ? " active" : ""}" data-sw-chrom="${escapeHtml(c.chrom)}">${escapeHtml(c.chrom)} (${c.n_windows.toLocaleString()})</button>`
          )
          .join("");
        pillsWrap.innerHTML = allPill + chrPills;
        pillsWrap.querySelectorAll(".mm-chr-pill").forEach((pill) => {
          pill.addEventListener("click", () => {
            state.swChrom = pill.dataset.swChrom || "ALL";
            state.swPage = 1;
            pillsWrap.querySelectorAll(".mm-chr-pill").forEach((p) => {
              p.classList.toggle("active", p.dataset.swChrom === state.swChrom);
            });
            loadSlidingWindowsPage();
          });
        });
      }

      renderSlidingWindowsTable(data);
    } catch (err) {
      if (ticket !== state.pageRequests.sliding || ticket.job !== state.activeJobId) return;
      const errTbody = $("sw-table")?.querySelector("tbody");
      if (errTbody) {
        errTbody.innerHTML = `<tr><td colspan="6" class="muted" style="text-align:center;padding:18px;">⚠️ ${escapeHtml(
          t(`加载滑动窗口明细失败：${err.message}`, `Failed to load sliding windows: ${err.message}`)
        )} <button type="button" class="btn btn-secondary btn-xs" id="btn-sw-retry-inline" style="margin-left:8px;">${escapeHtml(t("重试", "Retry"))}</button></td></tr>`;
        $("btn-sw-retry-inline")?.addEventListener("click", () => loadSlidingWindowsPage(refreshChromPills));
      }
      toast(t(`加载滑动窗口明细失败：${err.message}`, `Failed to load sliding windows: ${err.message}`), "error");
    }
  }

  function renderSlidingWindowsTable(data) {
    const metric = data.metric_name || "SNP-index";
    const items = data.items || [];
    const chromLabel = state.swChrom === "ALL" ? t("全基因组", "Genome-wide") : state.swChrom;
    const winMeta = data.window_kb
      ? t(` · 窗口 ${data.window_kb} kb / 步长 ${data.step_kb ?? "—"} kb`, ` · Window ${data.window_kb} kb / Step ${data.step_kb ?? "—"} kb`)
      : "";
    $("sw-count-bar").textContent = t(
      `当前范围：${chromLabel}${winMeta} · 共匹配 ${(data.total || 0).toLocaleString()} 个窗口（本页展示 ${items.length} 条）`,
      `Scope: ${chromLabel}${winMeta} · ${(data.total || 0).toLocaleString()} matching windows (showing ${items.length})`
    );
    $("sw-page-info").textContent = t(
      `第 ${data.page} / ${data.total_pages} 页 · 共 ${(data.total || 0).toLocaleString()} 条`,
      `Page ${data.page} / ${data.total_pages} · ${(data.total || 0).toLocaleString()} rows`
    );
    $("btn-sw-prev").disabled = data.page <= 1;
    $("btn-sw-next").disabled = data.page >= data.total_pages;

    const thead = $("sw-table").querySelector("thead");
    const tbody = $("sw-table").querySelector("tbody");
    thead.innerHTML = `
      <tr>
        <th>${escapeHtml(t("染色体", "Chromosome"))}</th>
        <th>${escapeHtml(t("窗口中心 (bp)", "Center (bp)"))}</th>
        <th>${escapeHtml(t("窗口区间 (bp)", "Window Range (bp)"))}</th>
        <th>${escapeHtml(metric)}</th>
        <th>${escapeHtml(t("p95 / p99 阈值", "p95 / p99 Thresholds"))}</th>
        <th>${escapeHtml(t("显著性", "Significance"))}</th>
      </tr>`;

    if (!items.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="empty-hint">${escapeHtml(t("当前筛选条件下无匹配滑动窗口，请放宽条件。", "No matching sliding windows for the current filters."))}</td></tr>`;
      return;
    }

    tbody.innerHTML = items
      .map((w) => {
        const pct = Math.max(0, Math.min(100, Math.abs(w.snp_index) * 100));
        const fillCls = w.sig === "p99" ? "high" : w.sig === "p95" ? "mid" : "";
        const sigBadge =
          w.sig === "p99"
            ? `<span class="badge high">p99</span>`
            : w.sig === "p95"
              ? `<span class="badge moderate">p95</span>`
              : `<span class="muted">—</span>`;
        const rangeStr =
          w.start && w.end && w.end > w.start
            ? `${Number(w.start).toLocaleString()} – ${Number(w.end).toLocaleString()}`
            : "—";
        return `
          <tr>
            <td><strong>${escapeHtml(w.chrom)}</strong></td>
            <td class="tabular">${Number(w.pos).toLocaleString()}</td>
            <td class="tabular muted">${rangeStr}</td>
            <td>
              <span class="cs-idx-cell">
                <span class="cs-idx-bar"><span class="cs-idx-fill ${fillCls}" style="width:${pct.toFixed(1)}%"></span></span>
                <strong>${Number(w.snp_index).toFixed(4)}</strong>
              </span>
            </td>
            <td class="tabular muted">${Number(w.p95).toFixed(4)} / ${Number(w.p99).toFixed(4)}</td>
            <td>${sigBadge}</td>
          </tr>`;
      })
      .join("");
  }

  function bindKpiCardDrilldownEvents() {
    document.querySelectorAll(".kpi-card-clickable[data-kpi-card]").forEach((card) => {
      const trigger = async () => {
        const res = state.activeJobResults;
        if (!res) return;
        const idx = Number(card.dataset.kpiCard);
        if (res.job?.mode === "transgene") {
          switchSubtab("transgene");
          setActiveKpiCard(idx);
          if (idx === 1 || idx === 2) {
            const tg = res.transgene || {};
            const nPass = tg.n_transgene_free ?? res.summary?.n_transgene_free ?? 0;
            const targetVerdict = idx === 2 && nPass > 0 ? "PASS" : "ALL";
            const pill = document.querySelector(`#tg-verdict-pills .filter-pill[data-tg-verdict="${targetVerdict}"]`);
            if (pill) pill.click();
          }
          const targetId = idx === 3 ? "tg-insertions-table-wrap" : idx === 4 ? "tg-elements-table-wrap" : "tg-summary-table-wrap";
          scrollElementIntoView($(targetId));
          return;
        }
        const isCompare = res.job?.mode === "compare";
        if (isCompare) {
          const kpi = res.compare?.kpi || {};
          const resetCmpvSecondary = () => {
            state.cmpvChrom = "ALL";
            state.cmpvDiffType = "ALL";
            state.cmpvVarType = "ALL";
            state.cmpvGene = "";
            state.cmpvSearch = "";
            if ($("cmpv-chrom-select")) $("cmpv-chrom-select").value = "ALL";
            if ($("cmpv-difftype-select")) $("cmpv-difftype-select").value = "ALL";
            if ($("cmpv-vartype-select")) $("cmpv-vartype-select").value = "ALL";
            if ($("cmpv-search-input")) $("cmpv-search-input").value = "";
            if ($("cmpv-gene-chip")) $("cmpv-gene-chip").classList.add("hidden");
          };
          if (idx === 1) {
            resetCmpvSecondary();
            state.cmpvImpact = "ALL";
            document.querySelectorAll("#cmpv-impact-group .filter-pill").forEach((b) => {
              b.classList.toggle("active", b.dataset.cmpvImpact === "ALL");
            });
            state.cmpvLoadedJobId = state.activeJobId;
            switchSubtab("cmpvariants");
            setActiveKpiCard(1);
            await fetchCompareVariants(1);
            scrollElementIntoView($("subtab-cmpvariants"));
          } else if (idx === 2) {
            state.cmpgImpact = "ALL";
            state.cmpgChrom = "ALL";
            state.cmpgHomOnly = false;
            state.cmpgBodyOnly = false;
            state.cmpgSearch = "";
            if ($("cmpg-chrom-select")) $("cmpg-chrom-select").value = "ALL";
            if ($("cmpg-hom-only")) $("cmpg-hom-only").checked = false;
            if ($("cmpg-body-only")) $("cmpg-body-only").checked = false;
            if ($("cmpg-search-input")) $("cmpg-search-input").value = "";
            document.querySelectorAll("#cmpg-impact-group .filter-pill").forEach((b) => {
              b.classList.toggle("active", b.dataset.cmpgImpact === "ALL");
            });
            document.querySelectorAll("#subtab-cmpgenes [data-cmpg-kpi]").forEach((c) => {
              c.classList.toggle("mini-active", c.dataset.cmpgKpi === "all");
            });
            state.cmpgLoadedJobId = state.activeJobId;
            switchSubtab("cmpgenes");
            setActiveKpiCard(2);
            await fetchCompareGenes(1);
            scrollElementIntoView($("subtab-cmpgenes"));
          } else if (idx === 3) {
            resetCmpvSecondary();
            const highCnt = kpi.n_high_variants ?? 0;
            const modCnt = kpi.n_moderate_variants ?? 0;
            const targetImpact = highCnt > 0 ? "HIGH" : modCnt > 0 ? "MODERATE" : "ALL";
            if (highCnt === 0 && modCnt > 0) {
              toast(
                t(`当前无 HIGH 变异，已自动为您展示 ${modCnt} 个 MODERATE 错义变异`, `No HIGH variants found; showing ${modCnt} MODERATE missense variants instead`),
                "info"
              );
            } else if (highCnt === 0 && modCnt === 0) {
              toast(
                t("当前无 HIGH/MODERATE 编码变异，已展示全部差异位点", "No HIGH/MODERATE coding variants; showing all differential sites"),
                "info"
              );
            }
            state.cmpvImpact = targetImpact;
            document.querySelectorAll("#cmpv-impact-group .filter-pill").forEach((b) => {
              b.classList.toggle("active", b.dataset.cmpvImpact === targetImpact);
            });
            state.cmpvLoadedJobId = state.activeJobId;
            switchSubtab("cmpvariants");
            setActiveKpiCard(3);
            await fetchCompareVariants(1);
            scrollElementIntoView($("subtab-cmpvariants"));
          } else if (idx === 4) {
            resetCmpvSecondary();
            const modCnt = kpi.n_moderate_variants ?? 0;
            const targetImpact = modCnt > 0 ? "MODERATE" : "ALL";
            if (modCnt === 0) {
              toast(
                t("当前无 MODERATE 错义变异，已展示全部差异位点", "No MODERATE missense variants; showing all differential sites"),
                "info"
              );
            }
            state.cmpvImpact = targetImpact;
            document.querySelectorAll("#cmpv-impact-group .filter-pill").forEach((b) => {
              b.classList.toggle("active", b.dataset.cmpvImpact === targetImpact);
            });
            state.cmpvLoadedJobId = state.activeJobId;
            switchSubtab("cmpvariants");
            setActiveKpiCard(4);
            await fetchCompareVariants(1);
            scrollElementIntoView($("subtab-cmpvariants"));
          }
          return;
        }

        // BSA / MutMap 模式
        if (idx === 1) {
          switchSubtab("chromstats");
          setActiveKpiCard(1);
          state.csChrom = "ALL";
          state.csSig = "ALL";
          state.csMinIndex = "";
          state.csSearch = "";
          state.csPage = 1;
          $("cs-min-index").value = "";
          $("cs-search-input").value = "";
          document.querySelectorAll("#cs-chrom-pills .mm-chr-pill").forEach((p) => {
            p.classList.toggle("active", p.dataset.csChrom === "ALL");
          });
          document.querySelectorAll("#cs-summary-table tbody tr").forEach((tr) => {
            tr.classList.remove("cs-row-selected");
          });
          document.querySelectorAll("#cs-sig-group .filter-pill").forEach((b) => {
            b.classList.toggle("active", b.dataset.csSig === "ALL");
          });
          syncChromMiniCardActive("all");
          await loadChromSitesPage();
          scrollElementIntoView($("cs-sites-card"));
        } else if (idx === 2) {
          switchSubtab("candidates");
          setActiveKpiCard(2);
          state.impactFilter = "ALL";
          document.querySelectorAll("#impact-filter-group .filter-pill").forEach((b) => {
            b.classList.toggle("active", b.dataset.impact === "ALL");
          });
          clearRegionFilter();
          scrollElementIntoView($("regions-card"));
        } else if (idx === 3) {
          const vars = res.candidate_variants || [];
          const highCnt = res.candidate_counts?.high ?? vars.filter((v) => (v.IMPACT || v.impact || "").toUpperCase() === "HIGH").length;
          const modCnt = res.candidate_counts?.moderate ?? vars.filter((v) => (v.IMPACT || v.impact || "").toUpperCase() === "MODERATE").length;
          let targetImpact = "HIGH";
          if (highCnt === 0 && modCnt > 0) {
            targetImpact = "MODERATE";
            toast(
              t(`当前无 HIGH 变异，已自动为您展示 ${modCnt} 个 MODERATE 错义变异`, `No HIGH variants found; showing ${modCnt} MODERATE missense variants instead`),
              "info"
            );
          } else if (highCnt === 0 && modCnt === 0) {
            targetImpact = "ALL";
            toast(
              t("当前无 HIGH/MODERATE 编码变异，已展示全部候选变异", "No HIGH/MODERATE coding variants; showing all candidate variants"),
              "info"
            );
          }
          switchSubtab("candidates");
          setActiveKpiCard(3);
          state.impactFilter = targetImpact;
          document.querySelectorAll("#impact-filter-group .filter-pill").forEach((b) => {
            b.classList.toggle("active", b.dataset.impact === targetImpact);
          });
          clearRegionFilter();
          scrollElementIntoView($("variants-card"));
        } else if (idx === 4) {
          switchSubtab("windows");
          setActiveKpiCard(4);
          await loadSlidingWindowsTab(true);
          scrollElementIntoView($("sw-table-card"));
        }
      };
      card.addEventListener("click", trigger);
      card.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          trigger();
        }
      });
    });
  }


  return {
    bindChromStatsEvents,
    renderChromStatsTab,
    loadChromSitesPage,
    bindSlidingWindowsEvents,
    loadSlidingWindowsTab,
    bindKpiCardDrilldownEvents,
  };
}
