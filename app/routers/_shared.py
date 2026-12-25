"""路由层共享运行时上下文访问器与防重提交/响应头工具（零循环导入）。"""

from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import os
import re
import sys
import threading
import time
from typing import Any, Optional
from urllib.parse import quote


_MAIN_MODULE: Any = None


def register_main_module(mod: Any) -> None:
    """显式注册主服务模块引用，兼容 `python -m app.main`（仅注册为 __main__）与常规导入。"""
    global _MAIN_MODULE
    if mod is not None:
        _MAIN_MODULE = mod


def _resolve_main_module() -> Any:
    main_mod = sys.modules.get("app.main")
    if main_mod is not None:
        return main_mod
    if _MAIN_MODULE is not None:
        return _MAIN_MODULE
    entry_mod = sys.modules.get("__main__")
    if entry_mod is not None and hasattr(entry_mod, "RUNS_DIR") and hasattr(entry_mod, "job_manager"):
        return entry_mod
    return None


def _ctx(name: str) -> Any:
    """动态读取 app.main 模块上的运行时单例/路径，确保切换 RUNS_DIR 与单测 patch 实时生效。"""
    main_mod = _resolve_main_module()
    if main_mod is None:
        raise RuntimeError(f"app.main 尚未初始化，无法读取上下文属性 {name}")
    return getattr(main_mod, name)


def _set_ctx(name: str, value: Any) -> None:
    main_mod = _resolve_main_module()
    if main_mod is not None:
        setattr(main_mod, name, value)


_submit_lock = threading.Lock()
_recent_submissions: OrderedDict[bytes, tuple[float, str]] = OrderedDict()


def _submit_once(config: dict[str, Any]) -> dict[str, Any]:
    """Short retry/double-click guard, never suppress intentional later reruns."""
    signatures = {}
    for k in ("vcf_path", "wt_vcf_path", "gff_path", "ref_path", "wt_r1", "wt_r2", "mut_r1", "mut_r2", "wt_bam", "mut_bam"):
        p = config.get(k)
        if isinstance(p, str) and p:
            try:
                st = os.stat(p)
                signatures[k] = (st.st_size, st.st_mtime_ns)
            except OSError:
                signatures[k] = None
    key = hashlib.sha256(json.dumps([config, signatures], sort_keys=True, ensure_ascii=False, default=str).encode()).digest()
    jm = _ctx("job_manager")
    with _submit_lock:
        now = time.monotonic()
        for k, (ts, _) in list(_recent_submissions.items()):
            if now - ts > 15:
                _recent_submissions.pop(k, None)
        if key in _recent_submissions:
            _, jid = _recent_submissions[key]
            job = jm.get_job(jid)
            if job and job.get("status") in ("queued", "running"):
                return job
        job = jm.create_and_start_job(config)
        _recent_submissions[key] = (time.monotonic(), job["id"])
        while len(_recent_submissions) > 64:
            _recent_submissions.popitem(last=False)
        return job


def _attachment_headers(filename: str, extra: Optional[dict[str, str]] = None) -> dict[str, str]:
    ascii_fb = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("_") or "download"
    hdr = {
        "Content-Disposition": f'attachment; filename="{ascii_fb}"; filename*=UTF-8\'\'{quote(filename)}',
        "Cache-Control": "no-store",
    }
    if extra:
        hdr.update(extra)
    return hdr
