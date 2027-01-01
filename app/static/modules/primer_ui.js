/* SeqFree 引物与分子标记设计及灯箱预览模块（ES Module） */
import { $, escapeHtml } from "./dom.js";

export function createPrimerUiModule({
  state,
  apiFetch,
  copyValueButton,
  switchSubtab,
  t,
  toast,
}) {
  /* ==================== 引物与分子标记设计模块 ==================== */
  function renderPrimerTabSetup(res) {
    const vars = res.candidate_variants || [];
    const sel = $("primer-var-select");
    const jobCfg = res.job?.config || {};
    $("primer-fasta-input").value = jobCfg.ref_path || jobCfg.genome_a_path || "";
    $("primer-result-area").classList.add("hidden");
    $("btn-primer-export-fasta").classList.add("hidden");
    $("btn-primer-export-csv").classList.add("hidden");
    state.lastPrimerResult = null;

    if (!vars.length) {
      sel.innerHTML = `<option value="">（当前任务无候选变异，可手动填写坐标）</option>`;
      $("primer-chrom").value = "";
      $("primer-pos").value = "";
      $("primer-ref").value = "";
      $("primer-alt").value = "";
      $("primer-chrom").dataset.gene = "";
      $("primer-chrom").dataset.effect = "";
      return;
    }

    sel.innerHTML = vars
      .slice(0, 120)
      .map((v, idx) => {
        const chrom = v.CHROM || "";
        const pos = v.POSI || v.POS || "";
        const ref = v.REF || "";
        const alt = v.ALT || "";
        const imp = v.IMPACT || "—";
        const gene = v.GENE || "intergenic";
        const eff = v.EFFECT || "";
        return `<option value="${idx}">[${imp}] ${escapeHtml(gene)} · ${escapeHtml(chrom)}:${escapeHtml(pos)} (${escapeHtml(ref)}→${escapeHtml(alt)}) ${escapeHtml(eff)}</option>`;
      })
      .join("");

    populatePrimerInputsFromVariant(vars[0]);
  }

  function populatePrimerInputsFromVariant(v) {
    $("primer-chrom").value = v.CHROM || "";
    $("primer-pos").value = v.POSI || v.POS || "";
    $("primer-ref").value = v.REF || "";
    $("primer-alt").value = v.ALT || "";
    $("primer-chrom").dataset.gene = v.GENE || "";
    $("primer-chrom").dataset.effect = v.EFFECT || "";
  }

  async function openPrimerDesignerForVariant(v) {
    populatePrimerInputsFromVariant(v);
    switchSubtab("primers");
    if ($("primer-fasta-input").value.trim()) {
      await runPrimerDesign();
    } else {
      toast("请先指定参考基因组 FASTA 文件，再点击“提取序列并设计引物”", "info");
    }
  }

  async function runPrimerDesign() {
    const chrom = $("primer-chrom").value.trim();
    const pos = parseInt($("primer-pos").value || "0", 10);
    const ref = $("primer-ref").value.trim().toUpperCase();
    const alt = $("primer-alt").value.trim().toUpperCase();
    const fastaPath = $("primer-fasta-input").value.trim();

    if (!chrom || !pos || !ref || !alt) {
      toast("请填写完整的染色体、位置、REF 与 ALT 碱基", "error");
      return;
    }

    const btn = $("btn-run-primer-design");
    btn.disabled = true;
    btn.textContent = "正在热力学计算…";
    try {
      const data = await apiFetch("/api/primers/design", {
        method: "POST",
        body: JSON.stringify({
          job_id: state.activeJobId,
          fasta_path: fastaPath || null,
          chrom,
          pos,
          ref,
          alt,
          flank_bp: Number.isFinite(parseInt($("primer-flank").value, 10)) ? parseInt($("primer-flank").value, 10) : 250,
          min_prod: Number.isFinite(parseInt($("primer-min-prod").value, 10)) ? parseInt($("primer-min-prod").value, 10) : 150,
          max_prod: Number.isFinite(parseInt($("primer-max-prod").value, 10)) ? parseInt($("primer-max-prod").value, 10) : 450,
          opt_tm: 60.0,
          gene: $("primer-chrom").dataset.gene || null,
          effect: $("primer-chrom").dataset.effect || null,
        }),
      });
      state.lastPrimerResult = data;
      renderPrimerResults(data);
      toast("侧翼序列提取与引物/标记设计完成！", "ok");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "提取序列并设计引物";
    }
  }

  function renderPrimerResults(data) {
    $("primer-result-area").classList.remove("hidden");
    $("btn-primer-export-fasta").classList.remove("hidden");
    $("btn-primer-export-csv").classList.remove("hidden");

    const v = data.variant;
    const ctx = data.context;
    const pairs = data.sanger_primers || [];
    const kasp = data.kasp_primers;
    const caps = data.caps_enzymes || [];
    const dcaps = data.dcaps_primers || [];
    const genoDetails = $("primer-genotyping-details");
    if (genoDetails) genoDetails.open = false;
    const genoSum = $("primer-genotyping-summary");
    if (genoSum) {
      genoSum.textContent = t(
        `${kasp ? "KASP 可用" : "KASP 无"} · CAPS ${caps.length} 种酶 · dCAPS ${dcaps.length} 套`,
        `${kasp ? "KASP ready" : "KASP N/A"} · CAPS ${caps.length} · dCAPS ${dcaps.length}`
      );
      genoSum.className = (kasp || caps.length || dcaps.length) ? "badge teal" : "badge modifier";
    }

    $("primer-ctx-title").textContent = `侧翼参考序列 · ${v.locus_tag}`;
    $("primer-ctx-meta").textContent =
      `来源：${ctx.fasta_name} · 区间 ${v.chrom}:${ctx.region_start.toLocaleString()}–${ctx.region_end.toLocaleString()} · 区域 GC% = ${ctx.gc_context}%`;

    const refBadge = $("primer-ref-check-badge");
    if (ctx.ref_matches_fasta) {
      refBadge.className = "badge ok";
      refBadge.textContent = `✓ 参考碱基校验一致 (${ctx.extracted_ref})`;
    } else {
      refBadge.className = "badge high";
      refBadge.textContent = `⚠ FASTA 碱基(${ctx.extracted_ref}) 与 VCF REF(${v.ref}) 不符`;
    }

    // 在侧翼序列上高亮 Top 1 正/反向引物结合区与突变位点 [REF/ALT]
    const up = ctx.upstream || "";
    const dn = ctx.downstream || "";
    const topPair = pairs[0] || null;
    let upHtml = escapeHtml(up);
    let dnHtml = escapeHtml(dn);
    if (topPair) {
      const fS = topPair.forward.rel_start;
      const fE = topPair.forward.rel_end;
      if (fS >= 0 && fE <= up.length) {
        upHtml = `${escapeHtml(up.slice(0, fS))}<span class="seq-primer-fwd" title="Top 1 正向引物 (${topPair.forward.tm}°C)">${escapeHtml(up.slice(fS, fE))}</span>${escapeHtml(up.slice(fE))}`;
      }
      const varLen = v.ref.length;
      const rS = topPair.reverse.rel_start - up.length - varLen;
      const rE = topPair.reverse.rel_end - up.length - varLen;
      if (rS >= 0 && rE <= dn.length) {
        dnHtml = `${escapeHtml(dn.slice(0, rS))}<span class="seq-primer-rev" title="Top 1 反向引物结合区 (${topPair.reverse.tm}°C)">${escapeHtml(dn.slice(rS, rE))}</span>${escapeHtml(dn.slice(rE))}`;
      }
    }
    $("primer-seq-viewer").innerHTML = `${upHtml}<span class="seq-var-badge">[${escapeHtml(v.ref)}/${escapeHtml(v.alt)}]</span>${dnHtml}`;

    // 1. Sanger Top 3 引物对
    const specBadgeHtml = (obj) => {
      if (!obj || !obj.specificity_status) return `<span class="muted">—</span>`;
      const cls = escapeHtml(obj.specificity_status);
      const lbl = escapeHtml(obj.specificity_label || obj.specificity_status);
      const icon = obj.specificity_status === "unique" ? "✓ " : obj.specificity_status === "low_repeat" ? "⚠ " : obj.specificity_status === "multi_copy" ? "⛔ " : "";
      return `<span class="spec-badge ${cls}">${icon}${lbl}</span>`;
    };
    const sangerEl = $("primer-sanger-list");
    if (!pairs.length) {
      sangerEl.innerHTML = `<div class="muted">当前产物长度/GC 条件下未找到合适 Sanger 引物对，可适当放宽侧翼或产物上下限重试。</div>`;
    } else {
      sangerEl.innerHTML = pairs
        .map(
          (p, i) => `
          <div class="primer-pair-card">
            <div class="primer-pair-head">
              <div>
                <strong>优选方案 #${i + 1}</strong>
                <span class="badge teal" style="margin-left:6px;">产物 ${p.product_size} bp</span>
                <span class="badge" style="margin-left:4px;">ΔTm ${p.tm_diff}°C</span>
                <span class="badge" style="margin-left:4px;">突变距左端 ${p.var_offset_in_product} bp</span>
                ${p.overlaps_known_snp ? `<span class="badge moderate" style="margin-left:4px;">${escapeHtml(t("⚠ 结合区含已知背景 SNP", "⚠ Overlaps known SNP"))}</span>` : ""}
              </div>
              <span class="muted" style="font-size:12px;">热力学综合惩罚分：${p.pair_penalty}（越低越优）</span>
            </div>
            <table class="primer-seq-table">
              <thead>
                <tr><th>方向</th><th>引物序列 (5' → 3')</th><th>长度</th><th>Tm (NN)</th><th>GC%</th><th>全基因组特异性</th><th>基因组坐标</th></tr>
              </thead>
              <tbody>
                <tr>
                  <td><strong>Forward (F)</strong></td>
                  <td><code>${escapeHtml(p.forward.seq)}</code> ${copyValueButton(p.forward.seq)}</td>
                  <td>${p.forward.length} bp</td>
                  <td>${p.forward.tm} °C</td>
                  <td>${p.forward.gc}%</td>
                  <td>${specBadgeHtml(p.forward)}</td>
                  <td>${p.forward.genomic_start.toLocaleString()}–${p.forward.genomic_end.toLocaleString()}</td>
                </tr>
                <tr>
                  <td><strong>Reverse (R)</strong></td>
                  <td><code>${escapeHtml(p.reverse.seq)}</code> ${copyValueButton(p.reverse.seq)}</td>
                  <td>${p.reverse.length} bp</td>
                  <td>${p.reverse.tm} °C</td>
                  <td>${p.reverse.gc}%</td>
                  <td>${specBadgeHtml(p.reverse)}</td>
                  <td>${p.reverse.genomic_start.toLocaleString()}–${p.reverse.genomic_end.toLocaleString()}</td>
                </tr>
              </tbody>
            </table>
          </div>`
        )
        .join("");
    }

    // 2. KASP 套装
    const kaspEl = $("primer-kasp-box");
    if (!kasp) {
      kaspEl.innerHTML = `<div class="muted">该变异为长片段 INDEL 或邻近序列不足，暂无法生成标准 KASP 引物。</div>`;
    } else {
      const a1 = kasp.allele1_ref;
      const a2 = kasp.allele2_alt;
      const cr = kasp.common_reverse;
      const tail1 = a1.full_seq_with_tail.slice(0, a1.full_seq_with_tail.length - a1.core_seq.length);
      const tail2 = a2.full_seq_with_tail.slice(0, a2.full_seq_with_tail.length - a2.core_seq.length);
      kaspEl.innerHTML = `
        <div class="table-scroll">
          <table class="primer-seq-table">
            <thead>
              <tr><th>引物名称</th><th>合成序列 (5'→3'，彩字为荧光接头)</th><th>核心 Tm</th><th>特异性</th></tr>
            </thead>
            <tbody>
              <tr>
                <td><strong>Allele1-FAM (${escapeHtml(a1.allele)})</strong></td>
                <td style="white-space:normal;word-break:break-all;font-family:var(--mono);font-size:12px;"><span class="kasp-tail-fam">${escapeHtml(tail1)}</span>${escapeHtml(a1.core_seq)} ${copyValueButton(a1.full_seq_with_tail)}</td>
                <td>${a1.tm} °C</td>
                <td>${specBadgeHtml(a1)}</td>
              </tr>
              <tr>
                <td><strong>Allele2-HEX (${escapeHtml(a2.allele)})</strong></td>
                <td style="white-space:normal;word-break:break-all;font-family:var(--mono);font-size:12px;"><span class="kasp-tail-hex">${escapeHtml(tail2)}</span>${escapeHtml(a2.core_seq)} ${copyValueButton(a2.full_seq_with_tail)}</td>
                <td>${a2.tm} °C</td>
                <td>${specBadgeHtml(a2)}</td>
              </tr>
              <tr>
                <td><strong>Common-Rev</strong></td>
                <td style="white-space:normal;word-break:break-all;font-family:var(--mono);font-size:12px;">${escapeHtml(cr.seq)} ${copyValueButton(cr.seq)}</td>
                <td>${cr.tm} °C</td>
                <td>${specBadgeHtml(cr)}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="muted" style="margin-top:8px;font-size:12px;">预期扩增产物：REF ${kasp.product_size_ref} bp / ALT ${kasp.product_size_alt} bp · ${escapeHtml(kasp.note)}</div>
      `;
    }

    // 3. CAPS 限制性内切酶扫描
    const capsBadge = $("primer-caps-badge");
    const capsEl = $("primer-caps-box");
    capsBadge.textContent = caps.length ? `命中 ${caps.length} 种酶` : "无天然酶切变化";
    capsBadge.className = caps.length ? "badge ok" : "badge modifier";
    if (!caps.length) {
      capsEl.innerHTML = `<div class="muted">突变位点处未检测到常见 32 种限制性内切酶的天然切点增益或缺失，可查看下方 dCAPS 错配酶切方案，或采用 KASP / Sanger 引物。</div>`;
    } else {
      capsEl.innerHTML = caps
        .map((c) => {
          const fragTxt = c.digested_fragments_bp
            ? `搭配 Sanger #1 (${c.sanger_product_bp} bp) 预期酶切条带：<strong>${c.digested_fragments_bp.join(" bp + ")} bp</strong>`
            : "";
          return `
            <div class="caps-item ${c.change_type === "GAIN" ? "gain" : ""}">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:3px;">
                <strong>${escapeHtml(c.enzyme)}</strong>
                <code>${escapeHtml(c.recognition_site)}</code>
              </div>
              <div style="font-size:12px;color:var(--text-secondary);">${escapeHtml(c.change_label)}</div>
              ${fragTxt ? `<div style="font-size:12px;margin-top:3px;">${fragTxt}</div>` : ""}
            </div>`;
        })
        .join("");
    }

    // 4. dCAPS 1-bp 错配酶切引物方案
    const dcapsBadge = $("primer-dcaps-badge");
    const dcapsEl = $("primer-dcaps-box");
    if (dcapsBadge && dcapsEl) {
      dcapsBadge.textContent = dcaps.length
        ? t(`生成 ${dcaps.length} 套方案`, `${dcaps.length} designs`)
        : t("无适用方案", "None");
      dcapsBadge.className = dcaps.length ? "badge ok" : "badge modifier";
      if (!dcaps.length) {
        dcapsEl.innerHTML = `<div class="muted">${escapeHtml(
          t("当前位点（如 INDEL 或邻近序列受限）未找到 1-bp 错配 dCAPS 酶切方案。", "No 1-bp mismatch dCAPS enzyme design available for this locus.")
        )}</div>`;
      } else {
        dcapsEl.innerHTML = dcaps
          .map(
            (dc, i) => `
            <div class="dcaps-item">
              <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;margin-bottom:4px;">
                <div>
                  <strong>dCAPS #${i + 1} · ${escapeHtml(dc.enzyme)}</strong>
                  <code style="margin-left:6px;">${escapeHtml(dc.recognition_site)}</code>
                  <span class="badge teal" style="margin-left:6px;">${escapeHtml(dc.direction)} · 产物 ${dc.product_size} bp</span>
                  <span class="badge" style="margin-left:4px;">3' 端第 ${dc.mismatch_pos_from_3p} 位错配</span>
                </div>
                <span style="font-size:12px;color:var(--text-secondary);">${escapeHtml(dc.change_label)}</span>
              </div>
              <div style="font-size:12px;font-family:var(--mono);margin-top:4px;">
                <div><strong>错配引物 (${dc.tm_mismatch}°C):</strong> ${escapeHtml(dc.mismatch_primer_marked || dc.mismatch_primer)}</div>
                <div><strong>配对引物 (${dc.tm_pair}°C):</strong> ${escapeHtml(dc.paired_primer)} ${specBadgeHtml(dc)}</div>
                <div class="muted" style="font-family:var(--font);margin-top:2px;">预期酶切条带：<strong>${(dc.digested_fragments_bp || []).join(" bp + ")} bp</strong>（未切 ${dc.product_size} bp）</div>
              </div>
            </div>`
          )
          .join("");
      }
    }
  }

  async function runBatchPrimerExport() {
    const res = state.activeJobResults;
    const fastaPath = ($("primer-fasta-input")?.value || res?.job?.config?.ref_path || "").trim();
    if (!fastaPath) {
      toast(t("请先在下方指定参考基因组 FASTA 路径", "Please select a reference FASTA file first"), "warn");
      return;
    }
    const brief = state.briefGeneRows || [];
    const cands = res?.candidate_variants || [];
    const picked = [];
    const seen = new Set();
    const pushVar = (chrom, pos, ref, alt, gene, effect) => {
      if (!chrom || !pos || !ref || !alt) return;
      const key = `${chrom}:${pos}:${ref}>${alt}`;
      if (seen.has(key)) return;
      seen.add(key);
      picked.push({ chrom: String(chrom), pos: Number(pos), ref: String(ref), alt: String(alt), gene: gene || null, effect: effect || null });
    };
    brief.slice(0, 5).forEach((g) => pushVar(g.chrom, g.top_pos, g.top_ref, g.top_alt, g.gene_symbol, g.top_effect));
    if (picked.length < 5) {
      cands.slice(0, 20).forEach((v) => {
        if (picked.length < 5) pushVar(v.CHROM || v.chrom, v.POSI || v.POS, v.REF, v.ALT, v.GENE || v.GENE_ID, v.EFFECT);
      });
    }
    if (!picked.length) {
      toast(t("当前任务没有可批量设计的候选变异", "No candidate variants available for batch primer design"), "warn");
      return;
    }
    const btn = $("btn-primer-batch-export");
    if (btn) { btn.disabled = true; btn.textContent = t("正在批量计算…", "Designing…"); }
    try {
      const data = await apiFetch("/api/primers/design-batch", {
        method: "POST",
        body: JSON.stringify({
          job_id: state.activeJobId,
          fasta_path: fastaPath,
          variants: picked,
          flank_bp: Number.isFinite(parseInt($("primer-flank").value, 10)) ? parseInt($("primer-flank").value, 10) : 250,
          min_prod: Number.isFinite(parseInt($("primer-min-prod").value, 10)) ? parseInt($("primer-min-prod").value, 10) : 150,
          max_prod: Number.isFinite(parseInt($("primer-max-prod").value, 10)) ? parseInt($("primer-max-prod").value, 10) : 450,
          opt_tm: 60.0,
        }),
      });
      const blob = new Blob([data.csv_text || ""], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${(res?.job?.id || "seqfree")}_top${data.count}_primers_order.csv`;
      a.click();
      URL.revokeObjectURL(url);
      toast(t(`已批量设计 ${data.count} 个候选位点引物并导出合成单 CSV！`, `Designed primers for ${data.count} loci and exported order CSV!`), "ok");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = t("⚡ 批量设计 Top 5 引物合成单", "⚡ Batch Top 5 Primers CSV"); }
    }
  }

  function exportPrimerOrderCsv() {
    const d = state.lastPrimerResult;
    if (!d) return;
    const tag = d.variant.locus_tag;
    const rows = [["Primer_Name", "Type", "Sequence_5_to_3", "Length_bp", "Tm_C", "GC_pct", "Product_bp", "Notes"]];
    (d.sanger_primers || []).forEach((p, idx) => {
      rows.push([`${tag}_Sanger${idx + 1}_F`, "Sanger_Forward", p.forward.seq, p.forward.length, p.forward.tm, p.forward.gc, p.product_size, `offset=${p.var_offset_in_product}bp`]);
      rows.push([`${tag}_Sanger${idx + 1}_R`, "Sanger_Reverse", p.reverse.seq, p.reverse.length, p.reverse.tm, p.reverse.gc, p.product_size, `dTm=${p.tm_diff}C`]);
    });
    if (d.kasp_primers) {
      const k = d.kasp_primers;
      rows.push([`${tag}_KASP_A1_FAM`, "KASP_Allele1_REF", k.allele1_ref.full_seq_with_tail, k.allele1_ref.full_seq_with_tail.length, k.allele1_ref.tm, k.allele1_ref.gc, k.product_size_ref, `FAM_tail+REF(${k.allele1_ref.allele})`]);
      rows.push([`${tag}_KASP_A2_HEX`, "KASP_Allele2_ALT", k.allele2_alt.full_seq_with_tail, k.allele2_alt.full_seq_with_tail.length, k.allele2_alt.tm, k.allele2_alt.gc, k.product_size_alt, `HEX_tail+ALT(${k.allele2_alt.allele})`]);
      rows.push([`${tag}_KASP_Common_R`, "KASP_Common_Reverse", k.common_reverse.seq, k.common_reverse.length, k.common_reverse.tm, k.common_reverse.gc, k.product_size_ref, "Common_Reverse"]);
    }
    (d.dcaps_primers || []).forEach((dc, idx) => {
      rows.push([`${tag}_dCAPS${idx + 1}_${dc.enzyme}`, `dCAPS_${dc.direction}`, dc.mismatch_primer, dc.mismatch_primer.length, dc.tm_mismatch, "", dc.product_size, `${dc.enzyme}(${dc.recognition_site}) ${dc.change_type} 3'pos-${dc.mismatch_pos_from_3p}`]);
      rows.push([`${tag}_dCAPS${idx + 1}_Pair`, "dCAPS_Pair", dc.paired_primer, dc.paired_primer.length, dc.tm_pair, "", dc.product_size, dc.specificity_label || ""]);
    });
    const esc = (x) => `"${String(x ?? "").replace(/"/g, '""')}"`;
    const csvText = "\uFEFF" + rows.map((r) => r.map(esc).join(",")).join("\n");
    const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${tag}_primers_order.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  /* ==================== 灯箱 ==================== */
  function openLightbox(url, title) {
    $("lightbox-img").src = url;
    $("lightbox-title").textContent = title || "";
    $("lightbox-download").href = url;
    $("lightbox").classList.remove("hidden");
  }

  function closeLightbox() {
    $("lightbox").classList.add("hidden");
    $("lightbox-img").src = "";
  }


  return {
    renderPrimerTabSetup,
    populatePrimerInputsFromVariant,
    openPrimerDesignerForVariant,
    runPrimerDesign,
    runBatchPrimerExport,
    exportPrimerOrderCsv,
    openLightbox,
    closeLightbox,
  };
}
