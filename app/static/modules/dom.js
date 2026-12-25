/* SeqFree 前端基础 DOM、转义、空态下载锚点与数值安全工具模块（ES Module） */

export const $ = (id) => document.getElementById(id);

export function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function formatBytes(bytes) {
  if (bytes == null || isNaN(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
  return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

export function formatLogLines(lines) {
  return (lines || [])
    .map((line) => line.replace(/^@@(?:UP)?STAGE:[^@]+@@\s*/, "▸ "))
    .join("\n");
}

export function renderColoredBases(seq) {
  const s = String(seq ?? "");
  if (!s || s.length > 12) return escapeHtml(s);
  if (!/^[ACGTacgt]+$/.test(s)) return escapeHtml(s);
  return s
    .split("")
    .map((ch) => {
      const up = ch.toUpperCase();
      return `<span class="base-tag base-${up}">${up}</span>`;
    })
    .join("");
}

/**
 * 统一绑定带 download 属性的导出锚点；无有效 URL 时彻底移除 href 并隐藏，
 * 避免跨任务切换残留旧链接或 href="#" 误下载 index.html。
 */
export function bindDownloadAnchor(id, url) {
  const el = $(id);
  if (!el) return;
  const clean = String(url || "").trim();
  if (clean) {
    el.href = clean;
    el.classList.remove("hidden");
  } else {
    el.removeAttribute("href");
    el.classList.add("hidden");
  }
}

export function parseBoundedInt(raw, fallback, minVal, maxVal) {
  const n = parseInt(String(raw ?? "").trim(), 10);
  if (!Number.isFinite(n)) return fallback;
  return Math.max(minVal, Math.min(maxVal, n));
}
