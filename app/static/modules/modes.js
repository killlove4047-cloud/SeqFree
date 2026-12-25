/* SeqFree 四大分析模式单一事实来源（模式元数据、徽标文案、双入口共享校验 Schema） */

export const ANALYSIS_MODES = Object.freeze({
  mutmap: { id: "mutmap", group: "bsa", badgeClass: "badge teal" },
  mutmap_plus: { id: "mutmap_plus", group: "bsa", badgeClass: "badge teal" },
  mutmap_single: { id: "mutmap_single", group: "bsa", badgeClass: "badge teal" },
  compare: { id: "compare", group: "compare", badgeClass: "badge purple" },
  two_genomes: { id: "two_genomes", group: "compare", badgeClass: "badge purple" },
  transgene: { id: "transgene", group: "transgene", badgeClass: "badge teal" },
});

/**
 * 统一计算结果中心任务模式徽标文案（渲染结果页与中英文切换共享同一逻辑，杜绝分叉）。
 */
export function getModeBadgeText(job, t) {
  const j = job || {};
  const isTransgene = j.mode === "transgene";
  const isCompare = j.mode === "compare";
  const isTwoGenomes = isCompare && j.config?.compare_input_mode === "two_genomes";
  const isCompareVsRef = isCompare && (Boolean(j.config?.single_bulk_vs_ref) || j.config?.compare_input_mode === "single_vcf_vs_ref");
  const isSingleBulk = !isCompare && (j.mode === "mutmap_single" || Boolean(j.config?.single_bulk_vs_ref));
  if (isTransgene) return t("转基因与 T-DNA 检测", "Transgene & T-DNA Screening");
  if (isTwoGenomes) return t("双基因组序列对比", "Two-Genome Comparison");
  if (isCompareVsRef) return t("材料直比参考基因组", "Target vs. Reference");
  if (isCompare) return t("材料 vs 野生型比较", "Sample vs. wild type");
  if (j.mode === "mutmap_plus") return "MutMap+ (ΔSNP-index)";
  if (isSingleBulk) return t("无亲本单混池 (MutMap)", "WT-Free Single Bulk (MutMap)");
  return t("标准 MutMap", "Standard MutMap");
}

/**
 * 统一清洗与校验自定义外源 DNA 序列（新建分析与专业调参双入口共享）。
 */
export function validateCustomDnaSequence(rawSeq, t) {
  const cleanSeq = String(rawSeq || "").replace(/^>.*$/gm, "").replace(/\s+/g, "").toUpperCase();
  if (!cleanSeq) {
    return { ok: false, seq: "", error: t("请输入外源 DNA 序列（仅含 A/C/G/T/N，≥ 20 bp）", "Enter an exogenous DNA sequence (A/C/G/T/N, >= 20 bp)") };
  }
  if (/[^ACGTN]/.test(cleanSeq)) {
    return { ok: false, seq: cleanSeq, error: t("序列中包含非 A/C/G/T/N 字符，请检查后重试", "Sequence contains non-ACGTN characters") };
  }
  if (cleanSeq.length < 20) {
    return { ok: false, seq: cleanSeq, error: t(`序列长度仅 ${cleanSeq.length} bp（需 ≥ 20 bp）`, `Sequence is only ${cleanSeq.length} bp (>= 20 bp required)`) };
  }
  return { ok: true, seq: cleanSeq, error: "" };
}
