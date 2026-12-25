/* One active job at a time. A silent/closed event stream falls back to
   non-overlapping HTTP requests. The server cursor is absolute, not a DOM count. */
(() => {
  "use strict";
  window.watchPhenoJob = function ({url, request, onState, onStatus, onEnd, onMissing}) {
    let closed = false, stream = null, timer = null, cursor = null;
    let failures = 0, inFlight = false, retryLiveAt = 0;
    const schedule = (fn, ms) => {
      clearTimeout(timer);
      if (!closed) timer = setTimeout(fn, ms);
    };
    const detach = () => {
      if (stream) stream.close();
      stream = null;
      clearTimeout(timer);
    };
    const close = () => { closed = true; detach(); };
    const consume = (data, mode) => {
      if (closed) return false;
      if (data.type === "not_found") {
        close();
        onMissing();
        return false;
      }
      if (!data.job) throw new Error("Invalid job response");
      const lines = data.logs || data.new_logs || [];
      const pos = data.log_cursor;
      const reset = data.log_reset || cursor === null;
      const skip = reset ? 0 : Math.max(0, cursor - (pos - lines.length));
      onState(data.job, lines.slice(skip), reset);
      if (Number.isInteger(pos)) cursor = pos;
      failures = 0;
      if (["completed", "cancelled", "failed"].includes(data.job.status)) {
        close();
        onStatus("finished");
        onEnd(data.job);
        return false;
      }
      onStatus(mode);
      return true;
    };
    function pollFallback() {
      detach();
      if (closed) return;
      retryLiveAt = Date.now() + 30000;
      onStatus("poll");
      schedule(read, 100);
    }
    function connect() {
      if (closed) return;
      if (typeof EventSource === "undefined") {
        retryLiveAt = Infinity;
        schedule(read, 3000);
        return;
      }
      const current = new EventSource(url + "/stream?after=" + (cursor ?? 0));
      stream = current;
      schedule(pollFallback, 20000);
      current.onmessage = event => {
        if (closed || current !== stream) return;
        try {
          if (consume(JSON.parse(event.data), "live")) schedule(pollFallback, 20000);
        } catch (e) { console.error(e); pollFallback(); }
      };
      current.onerror = () => { if (current === stream && !closed) pollFallback(); };
    }
    async function read() {
      if (closed || inFlight) return;
      inFlight = true;
      try {
        const snap = await request(url + (cursor === null ? "" : "?after=" + cursor), {timeoutMs: 25000});
        if (!consume(snap, "poll")) return;
        if (Date.now() >= retryLiveAt) connect();
        else schedule(read, 3000);
      } catch (e) {
        if (closed) return;
        if (e.status === 404) { close(); onMissing(); return; }
        failures++;
        onStatus("offline");
        schedule(read, Math.min(15000, 1500 * (2 ** Math.min(4, failures - 1))));
      } finally { inFlight = false; }
    }
    onStatus("connecting");
    read();
    return {close, refresh() {
      if (closed || inFlight) return;
      detach();
      retryLiveAt = 0;
      onStatus("connecting");
      read();
    }};
  };
})();
