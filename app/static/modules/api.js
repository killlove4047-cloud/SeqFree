/* SeqFree 前端 HTTP / CSRF / 并发只读表请求去重客户端（ES Module） */

export function createApiClient({ t, isEn }) {
  // Only coalesce identical, read-only table requests. Never coalesce mutations or job monitors.
  const tableRequests = new Map();

  async function apiFetchRaw(url, options = {}) {
    const { timeoutMs = 120000, ...fetchOpts } = options;
    let ctrl = null;
    let timer = null;
    if (timeoutMs > 0 && !fetchOpts.signal && typeof AbortController !== "undefined") {
      ctrl = new AbortController();
      fetchOpts.signal = ctrl.signal;
      timer = setTimeout(() => ctrl.abort(), timeoutMs);
    }
    let resp;
    let text;
    const reqMethod = String(fetchOpts.method || "GET").toUpperCase();
    const csrfTok = document.querySelector('meta[name="phenobsa-token"]')?.content || "";
    const reqHeaders = { "Content-Type": "application/json", ...(fetchOpts.headers || {}) };
    if (csrfTok && reqMethod !== "GET" && reqMethod !== "HEAD" && reqMethod !== "OPTIONS") {
      reqHeaders["X-PhenoBSA-Token"] = csrfTok;
    }
    try {
      resp = await fetch(url, {
        ...fetchOpts,
        headers: reqHeaders,
      });
      text = await resp.text();
    } catch (err) {
      if (err && err.name === "AbortError") {
        throw new Error(t("请求超时，请检查后台任务状态或稍后重试。", "Request timed out; please check job status or retry."));
      }
      throw err;
    } finally {
      if (timer) clearTimeout(timer);
    }

    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { detail: text };
    }
    if (!resp.ok) {
      const labels = {
        n_bulk: "突变池株数",
        n_wt_bulk: "野生型池株数",
        dpi: "绘图分辨率",
        min_snpindex: "SNP-index 下限",
        strand_bias: "链偏好阈值",
        n_rep: "模拟次数",
        max_contigs: "序列数上限",
      };
      const detail = Array.isArray(data.detail)
        ? data.detail
            .map((e) => {
              const key = e.loc?.at(-1);
              return (isEn() ? key : labels[key] || key) + " · " + e.msg;
            })
            .join(" / ")
        : data.detail;
      const error = new Error(detail || `请求失败（HTTP ${resp.status}）`);
      error.status = resp.status;
      throw error;
    }
    return data;
  }

  function apiFetch(url, options = {}) {
    const readOnlyTable =
      /^\/api\/jobs\/[^/]+\/(candidate-variants|chrom-sites|sliding-windows|compare\/(genes|variants)|phenotype\/correlations)\?/.test(url) &&
      Object.keys(options).length === 0;
    if (!readOnlyTable) return apiFetchRaw(url, options);
    if (tableRequests.has(url)) return tableRequests.get(url);
    const pending = apiFetchRaw(url, options).finally(() => {
      if (tableRequests.get(url) === pending) tableRequests.delete(url);
    });
    tableRequests.set(url, pending);
    return pending;
  }

  return { apiFetch, apiFetchRaw };
}
