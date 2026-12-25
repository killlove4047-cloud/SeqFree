/* SeqFree 本机硬件体检、WSL2 内存与页面文件预警条及环境健康弹窗模块（ES Module） */
import { $, escapeHtml } from "./dom.js";

export function createHardwareEnvModule({
  state,
  apiFetch,
  t,
  isEn,
  toast,
  isWindowsHost,
  renderExpressChecklist,
  renderHomeEnvStatus,
  getGuide,
}) {
  /* ==================== 本机硬件配置自动体检与运行建议 ==================== */
  function renderHardwareModalLoading() {
    const sumEl = $("hw-modal-summary");
    if (sumEl) {
      sumEl.className = "hw-summary-banner";
      sumEl.innerHTML = `<div class="hw-sum-main"><span>⏳</span><div><strong>${escapeHtml(
        t("正在检测本机内存、WSL2 限额与硬盘分区…", "Inspecting host RAM, WSL2 limits, and disk partitions…")
      )}</strong></div></div>`;
    }
  }

  function renderHardwareModalError(errMsg) {
    const sumEl = $("hw-modal-summary");
    if (!sumEl) return;
    sumEl.className = "hw-summary-banner danger";
    sumEl.innerHTML = `<div class="hw-sum-main" style="justify-content:space-between;width:100%;flex-wrap:wrap;gap:10px;">
      <div>
        <strong>⚠️ ${escapeHtml(t("本机硬件体检暂未完成", "Hardware diagnostics unavailable"))}</strong>
        <div class="muted" style="font-size:12px;margin-top:3px;">${escapeHtml(errMsg || t("后台服务暂未响应", "Backend did not respond"))}</div>
      </div>
      <button type="button" id="btn-hw-retry-inline" class="btn btn-primary btn-sm">${escapeHtml(t("🔄 重新检测", "🔄 Retry"))}</button>
    </div>`;
    $("btn-hw-retry-inline")?.addEventListener("click", () => {
      void refreshHardwareReport(false, { force: true });
    });
  }

  function openHardwareModal() {
    $("hw-backdrop").classList.remove("hidden");
    $("hw-modal").classList.remove("hidden");
    if (!state.hardware) {
      renderHardwareModalLoading();
      void refreshHardwareReport(false);
    }
  }

  function closeHardwareModal() {
    $("hw-backdrop").classList.add("hidden");
    $("hw-modal").classList.add("hidden");
  }

  function bindHardwareModalEvents() {
    $("btn-toggle-hardware").addEventListener("click", () => {
      openHardwareModal();
    });
    $("btn-home-hw-detail").addEventListener("click", () => {
      openHardwareModal();
    });
    $("btn-close-hw").addEventListener("click", closeHardwareModal);
    $("hw-backdrop").addEventListener("click", closeHardwareModal);
    $("btn-hw-recheck").addEventListener("click", async () => {
      const btn = $("btn-hw-recheck");
      if (btn) btn.disabled = true;
      try {
        const ok = await refreshHardwareReport(false, { force: true });
        if (ok) {
          toast(t("已刷新本机内存与硬盘容量体检！", "Hardware memory & disk report refreshed!"), "ok");
        } else {
          toast(
            t(
              `刷新本机硬件体检失败：${state._hwLastError || "服务暂未响应"}`,
              `Failed to refresh hardware report: ${state._hwLastError || "server unavailable"}`
            ),
            "error"
          );
        }
      } finally {
        if (btn) btn.disabled = false;
      }
    });
  }

  async function refreshHardwareReport(isStartup = false, { force = false } = {}) {
    if (state._hwPromise && !force) {
      return state._hwPromise;
    }
    const task = (async () => {
      try {
        const hw = await apiFetch("/api/system/hardware", { timeoutMs: 25000 });
        state.hardware = hw;
        state._hwLastError = "";
        renderHardwareUI(hw);
        renderHomeEnvStatus();
        renderExpressChecklist();
        getGuide()?.refresh();

        // 若是新电脑首次打开且存在明显硬件瓶颈（内存 <16G 或最大空盘 <40G 或 C 盘极紧），温和弹出一次装前体检建议
        if (isStartup && (hw.overall_grade === "vcf_recommended" || hw.overall_grade === "warning")) {
          try {
            if (!localStorage.getItem("mutmap_studio_hw_welcomed_v1")) {
              localStorage.setItem("mutmap_studio_hw_welcomed_v1", "1");
              if (!getGuide()?.wasShown()) openHardwareModal();
            }
          } catch {
            // 忽略无痕模式 localStorage 异常
          }
        }
        return true;
      } catch (err) {
        state._hwLastError = err?.message || String(err || "unknown error");
        if (!state.hardware) {
          renderHardwareModalError(state._hwLastError);
        }
        return false;
      } finally {
        if (state._hwPromise === task) state._hwPromise = null;
      }
    })();
    state._hwPromise = task;
    return task;
  }

  function renderPagefileBanner(pfStatus, wslMemStatus = state.hardware?.wsl_memory_status) {
    const banner = $("home-pagefile-banner");
    const txt = $("home-pagefile-text");
    const enableBtn = $("btn-home-enable-pagefile");
    const applyWslBtn = $("btn-home-apply-wsl-mem");
    const rebootBtn = $("btn-home-reboot-windows");
    if (!banner || !txt || !enableBtn || !rebootBtn) return;
    const isWin = Boolean(pfStatus?.is_windows || wslMemStatus?.is_windows);
    if (!isWin) {
      banner.classList.add("hidden");
      return;
    }
    const pfNeeds = Boolean(pfStatus?.needs_enable) && !state.pagefileEnabledPendingReboot;
    const wslRisk = Boolean(wslMemStatus && (wslMemStatus.risk_level === "warn" || wslMemStatus.risk_level === "danger"));
    if (state.pagefileEnabledPendingReboot) {
      banner.classList.remove("hidden");
      txt.textContent = t(
        "已开启 Windows 系统托管虚拟内存页面文件，重启电脑后立即生效。",
        "Windows system-managed pagefile enabled. Restart Windows to apply."
      );
      enableBtn.classList.add("hidden");
      if (applyWslBtn) applyWslBtn.classList.add("hidden");
      rebootBtn.classList.remove("hidden");
      return;
    }
    if (!pfNeeds && !wslRisk) {
      banner.classList.add("hidden");
      return;
    }
    banner.classList.remove("hidden");
    const pfVal = pfStatus?.pagefile_gb != null ? Number(pfStatus.pagefile_gb).toFixed(1) : "0.0";
    const wslMemVal = wslMemStatus?.configured_memory_gb != null ? `${wslMemStatus.configured_memory_gb} GB` : t("未指定", "unset");
    const wslSwapVal = wslMemStatus?.configured_swap_gb != null ? `${wslMemStatus.configured_swap_gb} GB` : t("默认", "default");
    if (wslRisk && wslMemStatus.risk_message) {
      txt.textContent = isEn()
        ? (wslMemStatus.risk_message_en || wslMemStatus.risk_message)
        : wslMemStatus.risk_message;
    } else if (pfStatus?.fixed_too_small) {
      const maxVal = pfStatus?.max_pagefile_gb != null ? Number(pfStatus.max_pagefile_gb).toFixed(1) : pfVal;
      txt.textContent = t(
        `检测到 Windows 页面文件被手动固定偏小（当前 ${pfVal} GB，上限 ${maxVal} GB），建议切换为系统托管页面文件以免大任务被强杀。`,
        `Windows pagefile is manually capped too low (${pfVal} GB, max ${maxVal} GB). Switch to system-managed pagefile to avoid OS OOM kills.`
      );
    } else {
      txt.textContent = t(
        `检测到 Windows 页面文件仅 ${pfVal} GB（当前 WSL2 内存 ${wslMemVal} / Swap ${wslSwapVal}），大基因组比对易被系统强制终止。`,
        `Windows pagefile is only ${pfVal} GB (WSL2 ${wslMemVal} / Swap ${wslSwapVal}); large alignments may be terminated by the OS.`
      );
    }
    enableBtn.classList.toggle("hidden", !pfNeeds);
    if (applyWslBtn) {
      applyWslBtn.classList.toggle("hidden", !wslRisk);
      if (wslMemStatus?.recommended_memory_gb) {
        applyWslBtn.textContent = t(
          `一键调整 WSL2 内存至 ${wslMemStatus.recommended_memory_gb} GB`,
          `Set WSL2 Memory to ${wslMemStatus.recommended_memory_gb} GB`
        );
      }
    }
    rebootBtn.classList.add("hidden");
  }

  function openEnvHealthDialog(health) {
    const dlg = $("env-health-dialog");
    const list = $("env-health-checklist");
    const note = $("env-health-note");
    const enableBtn = $("btn-env-health-enable-pf");
    const rebootBtn = $("btn-env-health-reboot");
    if (!dlg || !list || !note || !enableBtn || !rebootBtn) return;
    state.lastMemoryHealth = health;
    const toolsOk = Boolean(state.upstreamEnv?.can_run_wsl && state.upstreamEnv?.tools?.fastp);
    const wslCfg = health?.wslconfig || {};
    const pf = health?.pagefile || {};
    const pfVal = pf.pagefile_gb != null ? Number(pf.pagefile_gb).toFixed(1) : "0.0";
    const pfNeeds = Boolean(pf.needs_enable && !state.pagefileEnabledPendingReboot);
    const rows = [
      {
        ok: toolsOk,
        text: toolsOk
          ? t("WSL2 与生信工具链已就绪", "WSL2 and bioinformatics tools ready")
          : t("WSL2 或部分生信工具未就绪", "WSL2 or some tools not ready"),
      },
      {
        ok: !wslCfg.restart_required,
        text: wslCfg.restarted_wsl
          ? t(".wslconfig 内存/swap 已自动修复并重启生效", ".wslconfig repaired and WSL2 restarted")
          : wslCfg.restart_required
            ? t(".wslconfig 已更新，需重启 WSL2 或电脑生效", ".wslconfig updated; restart WSL2 or Windows")
            : wslCfg.swapfile_dir_created
              ? t("已自动补建缺失的 WSL2 swap 目录", "Missing WSL2 swap directory recreated")
              : t(".wslconfig 内存与 swap 配置正常", ".wslconfig memory and swap OK"),
      },
      {
        ok: !pfNeeds && !state.pagefileEnabledPendingReboot,
        text: state.pagefileEnabledPendingReboot
          ? t("已开启 Windows 页面文件（重启电脑后正式生效）", "Windows pagefile enabled (restart to apply)")
          : pfNeeds
            ? t(`Windows 虚拟内存页面文件偏低（当前 ${pfVal} GB）`, `Windows pagefile too low (${pfVal} GB)`)
            : t(`Windows 虚拟内存页面文件正常（${pfVal} GB）`, `Windows pagefile OK (${pfVal} GB)`),
      },
    ];
    list.innerHTML = rows
      .map((r) => `<li style="display:flex;align-items:center;gap:8px;"><span>${r.ok ? "✅" : "⚠️"}</span><span>${escapeHtml(r.text)}</span></li>`)
      .join("");
    note.textContent = state.pagefileEnabledPendingReboot
      ? t("请先保存正在编辑的文档，再点击下方按钮重启电脑。", "Save open documents first, then restart Windows below.")
      : pfNeeds
        ? t("开启系统托管页面文件需要一次 Windows 管理员授权，重启电脑后即可避免大任务被系统强杀。", "Enabling a system-managed pagefile needs one UAC approval and a restart to prevent OOM kills.")
        : (health?.summary || "");
    enableBtn.classList.toggle("hidden", !pfNeeds);
    rebootBtn.classList.toggle("hidden", !state.pagefileEnabledPendingReboot && !wslCfg.restart_required);
    if (!dlg.open) dlg.showModal();
  }

  async function checkWindowsMemoryHealthAndPrompt({ showToastIfRepaired = true } = {}) {
    const isWin = state.upstreamEnv ? state.upstreamEnv.is_windows !== false : /Win/i.test(`${navigator.platform || ""} ${navigator.userAgent || ""}`);
    if (!isWin) return null;
    try {
      const health = await apiFetch("/api/system/memory-health-check", { method: "POST" });
      if (!health?.is_windows) return health;
      state.lastMemoryHealth = health;
      if (state.hardware) state.hardware.pagefile_status = health.pagefile;
      renderPagefileBanner(health.pagefile);
      if (health.needs_modal) {
        openEnvHealthDialog(health);
      } else if (showToastIfRepaired && health.repaired_wslconfig && health.summary) {
        toast(health.summary, "ok");
      }
      return health;
    } catch {
      return null;
    }
  }

  function renderHardwareUI(hw) {
    if (!hw) return;
    renderPagefileBanner(hw.pagefile_status, hw.wsl_memory_status);
    const ram = hw.ram || {};
    const best = hw.best_work_drive;
    const rec = hw.recommended_params || {};
    const gradeDotCls =
      hw.overall_grade === "excellent" || hw.overall_grade === "good"
        ? "ok"
        : hw.overall_grade === "warning"
        ? "danger"
        : "warn";

    // 1. 顶部栏紧凑系统与硬件状态胶囊
    const pillBtn = $("btn-toggle-hardware");
    const pillDot = $("hw-pill-dot");
    const pillLbl = $("hw-pill-label");
    if (pillDot) pillDot.className = `hw-dot ${gradeDotCls}`;
    const ramG = Math.round(ram.total_gb || 0);
    const drvFreeTxt = best
      ? (best.free_gb >= 1000 ? `${(best.free_gb / 1024).toFixed(1)}T` : `${Math.round(best.free_gb)}G`)
      : "";
    if (pillLbl) {
      pillLbl.textContent = isEn()
        ? `${ramG}G${drvFreeTxt ? " · " + drvFreeTxt : ""}`
        : `${ramG}G${drvFreeTxt ? " · 剩" + drvFreeTxt : ""}`;
    }
    if (pillBtn) {
      pillBtn.title = isEn()
        ? `Engine Ready · ${ramG} GB RAM${best ? ` · ${best.drive} ${drvFreeTxt} free` : ""} (click for hardware diagnostics)`
        : `引擎就绪 · 本机硬件：${ramG} GB RAM${best ? ` · ${best.drive} 剩 ${drvFreeTxt}` : ""}（点击查看体检详情）`;
    }

    const headlineTxt = isEn() ? (hw.headline_en || hw.headline || "Hardware scan complete") : (hw.headline || "本机硬件体检已完成");

    // 2. 首页开箱硬件体检条（将 WSL2 内存与页面文件描述提升至外层作用域，供 2/3/4 区共用）
    const strip = $("home-hw-strip");
    const isWinHw = isWindowsHost() && !/Darwin|macOS|Linux/i.test(hw.os || "");
    const wslSt = hw.wsl_memory_status || {};
    const pfSt = hw.pagefile_status || {};
    const wslMemTxtZh = wslSt.configured_memory_gb != null
      ? `WSL2 内存 ${wslSt.configured_memory_gb} GB / Swap ${wslSt.configured_swap_gb != null ? wslSt.configured_swap_gb + " GB" : "默认"}`
      : `WSL2 约 ${ram.wsl_effective_gb} GB（未单独限制）`;
    const wslMemTxtEn = wslSt.configured_memory_gb != null
      ? `WSL2 ${wslSt.configured_memory_gb} GB / Swap ${wslSt.configured_swap_gb != null ? wslSt.configured_swap_gb + " GB" : "default"}`
      : `WSL2 ~${ram.wsl_effective_gb} GB (default)`;
    const pfGbTxt = pfSt.pagefile_gb != null ? `${Number(pfSt.pagefile_gb).toFixed(1)} GB` : "--";
    const pfTxtZh = pfSt.fixed_too_small
      ? `页面文件 ${pfGbTxt}（固定偏小）`
      : pfSt.needs_enable
        ? `页面文件 ${pfGbTxt}（未开启）`
        : pfSt.system_managed
          ? `页面文件 ${pfGbTxt}（系统托管）`
          : `页面文件 ${pfGbTxt}`;
    const pfTxtEn = pfSt.fixed_too_small
      ? `Pagefile ${pfGbTxt} (Capped Low)`
      : pfSt.needs_enable
        ? `Pagefile ${pfGbTxt} (Disabled)`
        : pfSt.system_managed
          ? `Pagefile ${pfGbTxt} (Auto)`
          : `Pagefile ${pfGbTxt}`;
    if (strip) {
      strip.classList.remove("hidden", "grade-ok", "grade-warn", "grade-danger");
      strip.classList.add(gradeDotCls === "ok" ? "grade-ok" : gradeDotCls === "danger" ? "grade-danger" : "grade-warn");
      $("home-hw-dot").className = `hw-dot ${gradeDotCls}`;
      $("home-hw-headline").textContent = headlineTxt;
      if (typeof renderExpressChecklist === "function") renderExpressChecklist();

      const metricItems = isEn()
        ? (isWinHw
            ? [
                `${hw.cpu_cores} CPU Cores`,
                `${ram.total_gb} GB RAM`,
                wslMemTxtEn,
                pfTxtEn,
                `C: ${hw.c_drive_free_gb} GB Free`,
              ]
            : [
                `${hw.cpu_cores} CPU Cores`,
                `${ram.total_gb} GB RAM (${ram.avail_gb} GB Avail)`,
                `Disk ${best ? best.free_gb : hw.max_drive_free_gb} GB Free`,
              ])
        : (isWinHw
            ? [
                `CPU ${hw.cpu_cores} 核`,
                `物理内存 ${ram.total_gb} GB`,
                wslMemTxtZh,
                pfTxtZh,
                `C 盘剩余 ${hw.c_drive_free_gb} GB`,
              ]
            : [
                `CPU ${hw.cpu_cores} 核`,
                `物理内存 ${ram.total_gb} GB（当前可用 ${ram.avail_gb} GB）`,
                `可用磁盘 ${best ? best.free_gb : hw.max_drive_free_gb} GB`,
              ]);
      if (isWinHw && best && !best.is_system_c) {
        metricItems.push(
          isEn()
            ? `Best Scratch ${best.drive} ${best.free_gb} GB Free`
            : `最佳数据盘 ${best.drive} 剩余 ${best.free_gb} GB`
        );
      }
      $("home-hw-metrics").innerHTML = metricItems
        .map((m) => `<span class="hw-metric-chip">${escapeHtml(m)}</span>`)
        .join("");

      const shortLabels = isEn()
        ? {
            vcf: "VCF Cloning",
            fastq_small: "Rice/Arabidopsis FASTQ",
            fastq_large: "Maize/Wheat Large Genomes",
          }
        : {
            vcf: "VCF 定位克隆",
            fastq_small: "水稻/拟南芥等 FASTQ",
            fastq_large: "玉米/小麦大基因组",
          };
      $("home-hw-caps").innerHTML = (hw.capabilities || [])
        .map((c) => {
          const stCls = c.status === "optimal" ? "ok" : c.status === "capable" ? "teal" : c.status === "limited" ? "warn" : "muted";
          const icon = c.status === "optimal" ? "✅" : c.status === "capable" ? "🟢" : c.status === "limited" ? "⚠️" : "🖥️";
          const cBadge = isEn() ? (c.badge_en || c.badge) : c.badge;
          const cSum = isEn() ? (c.summary_en || c.summary) : c.summary;
          return `<span class="hw-cap-pill ${stCls}" title="${escapeHtml(cSum)}">${icon} <strong>${escapeHtml(shortLabels[c.id] || (isEn() ? c.title_en : c.title))}</strong>${isEn() ? ": " : "："}${escapeHtml(cBadge)}</span>`;
        })
        .join("");
    }

    // 3. Raw/Clean Data 页「安装 WSL2 前硬件可行性提示条」
    const upPre = $("up-hw-precheck");
    if (upPre) {
      const fqCap = (hw.capabilities || []).find((c) => c.id === "fastq_small");
      if (fqCap) {
        const isBad = fqCap.status === "unsupported";
        const isLimited = fqCap.status === "limited";
        upPre.classList.remove("hidden", "ok", "warn", "danger");
        upPre.classList.add(isBad ? "danger" : isLimited ? "warn" : "ok");
        const bestTxt = best
          ? t(`${best.drive} 盘剩余 ${best.free_gb} GB`, `${best.drive} ${best.free_gb} GB free`)
          : t(`最大剩余 ${hw.max_drive_free_gb} GB`, `max free ${hw.max_drive_free_gb} GB`);
        const capSummary = isEn() ? (fqCap.summary_en || fqCap.summary) : fqCap.summary;
        upPre.innerHTML = `
          <div>
            <strong>${
              isBad
                ? t("⚠️ 装前硬件提示：不建议在本机跑几十 GB FASTQ", "⚠️ Pre-Flight Notice: Local Multi-10 GB FASTQ Not Recommended")
                : isLimited
                  ? t("⚠️ 装前硬件提示：本机内存/硬盘偏紧", "⚠️ Pre-Flight Notice: Tight RAM / Disk Capacity")
                  : t("✅ 硬件体检通过：适合本机一键运行水稻/拟南芥等 Clean & Raw Data", "✅ Hardware Verified: Ready for Local 1-Click Rice / Arabidopsis Clean & Raw Data")
            }</strong>
            <span> (${hw.cpu_cores} ${t("核", "cores")} · ${ram.total_gb} GB RAM${isWinHw ? ` · ${escapeHtml(isEn() ? wslMemTxtEn : wslMemTxtZh)} · ${escapeHtml(isEn() ? pfTxtEn : pfTxtZh)}` : ""} · ${escapeHtml(bestTxt)}, ${t("手动设置参考", "Manual settings")} ${rec.threads || 8} ${t("线程", "threads")} / sort ${escapeHtml(rec.sort_mem || "512M")}) — ${escapeHtml(capSummary)}</span>
          </div>
          <button type="button" class="btn btn-ghost btn-sm" id="btn-up-open-hw">${t("详细分区报告", "Disk & HW Report")}</button>
        `;
        const b = $("btn-up-open-hw");
        if (b) b.addEventListener("click", openHardwareModal);
      }
    }

    // 4. 完整硬件体检弹窗渲染
    const sumEl = $("hw-modal-summary");
    if (sumEl) {
      sumEl.className = `hw-summary-banner ${gradeDotCls}`;
      sumEl.innerHTML = `
        <div class="hw-sum-main">
          <span class="hw-dot ${gradeDotCls}" style="width:10px;height:10px;"></span>
          <div>
            <strong>${escapeHtml(headlineTxt)}</strong>
            <div class="muted" style="font-size:12px;margin-top:3px;">
              ${
                isEn()
                  ? `OS: ${escapeHtml(hw.os)} · ${hw.cpu_cores} CPU Cores · ${ram.total_gb} GB Physical RAM (${ram.avail_gb} GB Avail${isWinHw ? ` · ${escapeHtml(wslMemTxtEn)} · ${escapeHtml(pfTxtEn)}` : ""}) · Manual setting guidance: <code>${rec.threads || 8} threads / sort ${escapeHtml(rec.sort_mem || "512M")}</code>`
                  : `系统：${escapeHtml(hw.os)} · CPU ${hw.cpu_cores} 核 · 物理内存 ${ram.total_gb} GB（当前可用 ${ram.avail_gb} GB${isWinHw ? ` · ${escapeHtml(wslMemTxtZh)} · ${escapeHtml(pfTxtZh)}` : ""}）· 手动设置参考：<code>${rec.threads || 8} 线程 / sort ${escapeHtml(rec.sort_mem || "512M")}</code>`
              }
            </div>
          </div>
        </div>
      `;
    }

    const capsEl = $("hw-modal-caps");
    if (capsEl) {
      capsEl.innerHTML = (hw.capabilities || [])
        .map((c) => {
          const badgeCls = c.status === "optimal" ? "ok" : c.status === "capable" ? "teal" : c.status === "limited" ? "high" : "muted";
          const cTitle = isEn() ? (c.title_en || c.title) : c.title;
          const cBadge = isEn() ? (c.badge_en || c.badge) : c.badge;
          const cReq = isEn() ? (c.requirement_en || c.requirement) : c.requirement;
          const cDesc = isEn() ? (c.summary_en || c.summary) : c.summary;
          return `
            <div class="hw-cap-card status-${escapeHtml(c.status)}">
              <div class="hw-cap-head">
                <strong>${escapeHtml(cTitle)}</strong>
                <span class="badge ${badgeCls}">${escapeHtml(cBadge)}</span>
              </div>
              <div class="hw-cap-req">${t("推荐配置：", "Requirement: ")}${escapeHtml(cReq)}</div>
              <p class="hw-cap-desc">${escapeHtml(cDesc)}</p>
            </div>
          `;
        })
        .join("");
    }

    const drvEl = $("hw-modal-drives");
    if (drvEl) {
      drvEl.innerHTML = (hw.drives || [])
        .map((d) => {
          const tags = [];
          if (d.is_system_c) tags.push(`<span class="mini-tag">${t("系统盘", "System Drive")}</span>`);
          if (d.is_best_work_drive) tags.push(`<span class="mini-tag crop-tag">${t("推荐数据/缓存盘", "Best Scratch Drive")}</span>`);
          if (d.is_app_drive) tags.push(`<span class="mini-tag">${t("当前工作台所在盘", "App Drive")}</span>`);
          const barCls = d.is_system_c && d.free_gb < 20 ? "danger" : d.used_pct >= 85 ? "warn" : "ok";
          return `
            <div class="hw-drive-row">
              <div class="hw-drive-top">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <strong class="hw-drive-letter">${escapeHtml(d.drive)}</strong>
                  ${tags.join("")}
                </div>
                <span class="tabular" style="font-size:12.5px;">
                  ${
                    isEn()
                      ? `<strong>${d.free_gb} GB</strong> free / ${d.total_gb} GB total (${d.used_pct}% used)`
                      : `剩余 <strong>${d.free_gb} GB</strong> / 总计 ${d.total_gb} GB（已用 ${d.used_pct}%）`
                  }
                </span>
              </div>
              <div class="hw-drive-track">
                <div class="hw-drive-fill ${barCls}" style="width:${Math.min(100, Math.max(2, d.used_pct))}%"></div>
              </div>
            </div>
          `;
        })
        .join("");
    }

    const recEl = $("hw-modal-recs");
    if (recEl) {
      const icons = { ok: "✅", info: "💡", warn: "⚠️", danger: "🚨" };
      recEl.innerHTML = (hw.recommendations || [])
        .map(
          (r) => `
          <div class="hw-rec-item level-${escapeHtml(r.level)}">
            <span class="hw-rec-icon">${icons[r.level] || "💡"}</span>
            <div>
              <strong>${escapeHtml(isEn() ? (r.title_en || r.title) : r.title)}</strong>
              <p>${escapeHtml(isEn() ? (r.detail_en || r.detail) : r.detail)}</p>
            </div>
          </div>
        `
        )
        .join("");
    }
  }


  return {
    bindHardwareModalEvents,
    closeHardwareModal,
    refreshHardwareReport,
    renderPagefileBanner,
    openEnvHealthDialog,
    checkWindowsMemoryHealthAndPrompt,
    renderHardwareUI,
  };
}
