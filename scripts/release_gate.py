#!/usr/bin/env python3
"""SeqFree 一键发版前自动化质检门禁（Release Quality Gate）。

用途：
    在每次正式打包或发版前运行，约 10–15 秒自动完成 9 大硬门禁校验，
    将语法、重复 DOM ID、前后端断链、英文漏译、WSL 并行变量导出、
    真实对象联调、高危反模式及双端 ZIP 一致性问题拦截在发版之前。

用法：
    # 完整门禁（含自动探测同级目录 Win/macOS 3.1.0 ZIP 校验）
    runtime\\python.exe scripts\\release_gate.py

    # 仅本地源码门禁（跳过 ZIP 校验，开发自测 ~6 秒）
    runtime\\python.exe scripts\\release_gate.py --fast

    # 指定自定义双端压缩包路径
    runtime\\python.exe scripts\\release_gate.py --win-zip D:\\SeqFree-Windows-Portable-3.1.0.zip --mac-zip D:\\SeqFree-macOS-3.1.0.zip
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import html as html_mod
import io
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from collections import Counter
from pathlib import Path
from typing import Callable

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# 与前端动态创建或防御性兜底的已知非静态 DOM ID 白名单
KNOWN_DYNAMIC_JS_IDS = {
    "express-workspace-grid",
    "results-loading-banner",
}

# macOS 压缩包中必须保持 0o100755 可执行权限与纯 LF 换行符的脚本清单
MAC_EXEC_REL = (
    "启动_SeqFree.command",
    "Start_SeqFree_EN.command",
    "安装上游生信工具_macOS.command",
    "app/upstream_fast.sh",
    "vendor/MutMap-master/example/mutmap.sh",
)


class GateFailure(AssertionError):
    """单条门禁失败异常。"""


def gate_1_python_syntax() -> str:
    """全量 app/*.py 与核心脚本语法编译检查。"""
    py_files = sorted((PROJECT_ROOT / "app").rglob("*.py"))
    py_files = [p for p in py_files if "__pycache__" not in p.parts]
    if not py_files:
        raise GateFailure("未找到任何 app/**/*.py 文件")
    errors: list[str] = []
    for p in py_files:
        try:
            py_compile.compile(str(p), doraise=True)
        except py_compile.PyCompileError as exc:
            errors.append(f"{p.relative_to(PROJECT_ROOT)}: {exc}")
    if errors:
        raise GateFailure("Python 语法编译失败:\n  " + "\n  ".join(errors[:10]))
    return f"全部 {len(py_files)} 个 app Python 模块语法零错误"


def _strip_js_comments_and_quotes(src: str) -> str:
    """精确剥离 JS 注释、普通字符串、正则字面量及模板文本，仅保留代码与模板 ${...} 表达式。"""
    out: list[str] = []
    n = len(src)
    i = 0
    state = "code"
    brace_stack: list[int] = []
    prev_sig = ""
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if state == "line":
            if ch == "\n":
                state = "code"
                out.append("\n")
            i += 1
            continue
        if state == "block":
            if ch == "*" and nxt == "/":
                state = "code"
                i += 2
            else:
                if ch == "\n":
                    out.append("\n")
                i += 1
            continue
        if state in ("sq", "dq"):
            q = '"' if state == "dq" else "'"
            if ch == "\\":
                i += 2
                continue
            if ch == q:
                state = "code"
                out.append(" ")
                prev_sig = ")"
            elif ch == "\n":
                out.append("\n")
            i += 1
            continue
        if state == "regex":
            if ch == "\\":
                i += 2
                continue
            if ch == "[":
                i += 1
                while i < n and src[i] != "]" and src[i] != "\n":
                    i += 2 if src[i] == "\\" else 1
                if i < n and src[i] == "]":
                    i += 1
                continue
            if ch == "/" or ch == "\n":
                state = "code"
                out.append("\n" if ch == "\n" else " ")
                prev_sig = ")"
            i += 1
            continue
        if state == "bt":
            if ch == "\\":
                i += 2
                continue
            if ch == "$" and nxt == "{":
                state = "code"
                brace_stack.append(1)
                out.append(" ")
                prev_sig = "("
                i += 2
                continue
            if ch == "`":
                state = "code"
                out.append(" ")
                prev_sig = ")"
                i += 1
                continue
            if ch == "\n":
                out.append("\n")
            i += 1
            continue

        # state == "code"
        if ch == "/" and nxt == "/":
            state = "line"
            i += 2
            continue
        if ch == "/" and nxt == "*":
            state = "block"
            i += 2
            continue
        if ch == "/" and (not prev_sig or prev_sig in "(=,:[!&|?{};+-*%^~<>"):
            state = "regex"
            out.append(" ")
            i += 1
            continue
        if ch == "'":
            state = "sq"
            out.append(" ")
            i += 1
            continue
        if ch == '"':
            state = "dq"
            out.append(" ")
            i += 1
            continue
        if ch == "`":
            state = "bt"
            out.append(" ")
            i += 1
            continue
        if ch == "{" and brace_stack:
            brace_stack[-1] += 1
            out.append(ch)
            prev_sig = ch
            i += 1
            continue
        if ch == "}" and brace_stack:
            brace_stack[-1] -= 1
            if brace_stack[-1] == 0:
                brace_stack.pop()
                state = "bt"
                out.append(" ")
            else:
                out.append(ch)
                prev_sig = ch
            i += 1
            continue
        out.append(ch)
        if not ch.isspace():
            prev_sig = ch
        i += 1
    return "".join(out)


def gate_2_html_dom_integrity() -> str:
    """index.html 零重复 ID、前端 JS $('id') 引用一致性与未定义业务函数调用扫描（覆盖 app.js 与 modules/*.js）。"""
    html_path = PROJECT_ROOT / "app" / "static" / "index.html"
    js_path = PROJECT_ROOT / "app" / "static" / "app.js"
    html_txt = html_path.read_text(encoding="utf-8")
    mod_files = sorted((PROJECT_ROOT / "app" / "static" / "modules").glob("*.js")) if (PROJECT_ROOT / "app" / "static" / "modules").is_dir() else []
    js_txt = js_path.read_text(encoding="utf-8") + "\n" + "\n".join(p.read_text(encoding="utf-8") for p in mod_files)

    ids = re.findall(r'\bid="([^"]+)"', html_txt)
    dups = {k: v for k, v in Counter(ids).items() if v > 1}
    if dups:
        raise GateFailure(f"index.html 存在重复 DOM ID: {dups}")

    html_id_set = set(ids)
    js_refs = set(re.findall(r'\$\(\s*["\']([^"\']+)["\']\s*\)', js_txt))
    missing = []
    for rid in sorted(js_refs):
        if rid in html_id_set or rid in KNOWN_DYNAMIC_JS_IDS:
            continue
        if f'id="{rid}"' in js_txt or f"id='{rid}'" in js_txt or f'.id = "{rid}"' in js_txt or f".id = '{rid}'" in js_txt:
            continue
        missing.append(rid)
    if missing:
        raise GateFailure(f"app.js 引用了不存在的 DOM ID ({len(missing)}): {missing[:15]}")

    # 校验每个 JS 文件剥离注释/引号后的大括号、圆括号、方括号栈严格平衡，拦截语法闭合错误
    for jf in [js_path, *mod_files]:
        cleaned = _strip_js_comments_and_quotes(jf.read_text(encoding="utf-8"))
        stack: list[tuple[str, int]] = []
        pairs = {"}": "{", ")": "(", "]": "["}
        line_no = 1
        for ch in cleaned:
            if ch == "\n":
                line_no += 1
            elif ch in "{([":
                stack.append((ch, line_no))
            elif ch in "})]":
                if not stack or stack[-1][0] != pairs[ch]:
                    raise GateFailure(f"{jf.name}:{line_no} 存在不匹配的闭合符 '{ch}'")
                stack.pop()
        if stack:
            raise GateFailure(f"{jf.name}:{stack[-1][1]} 存在未闭合的 '{stack[-1][0]}'")

    # 静态扫描 app.js + modules/*.js 中的业务函数直接调用，拦截如 pickNativeFiles 等未定义函数引用
    js_clean = _strip_js_comments_and_quotes(js_txt)
    declared_fns = set(re.findall(r"\b(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(", js_clean))
    declared_fns.update(re.findall(r"\b(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=", js_clean))
    # 同步识别解构导入与对象属性解构引入的符号
    for imp_blk in re.findall(r"\bimport\s*\{([^}]+)\}", js_clean):
        for tok in imp_blk.split(","):
            tok = tok.strip()
            if not tok:
                continue
            name = tok.split(" as ")[-1].strip() if " as " in tok else tok
            if re.match(r"^[A-Za-z_$][A-Za-z0-9_$]*$", name):
                declared_fns.add(name)
    for dest_blk in re.findall(r"\b(?:const|let|var)\s*\{([^}]+)\}\s*=", js_clean):
        for tok in dest_blk.split(","):
            tok = tok.strip().split("=")[0].strip()
            name = tok.split(":")[-1].strip() if ":" in tok else tok
            if re.match(r"^[A-Za-z_$][A-Za-z0-9_$]*$", name):
                declared_fns.add(name)
    for fn_param_blk in re.findall(r"\bfunction\s+[A-Za-z_$][A-Za-z0-9_$]*\s*\(\s*\{([^}]+)\}", js_clean):
        for tok in fn_param_blk.split(","):
            tok = tok.strip().split("=")[0].strip()
            name = tok.split(":")[-1].strip() if ":" in tok else tok
            if re.match(r"^[A-Za-z_$][A-Za-z0-9_$]*$", name):
                declared_fns.add(name)
    # 兼容窗口全局及浏览器原生函数
    js_builtin_ok = {
        "setTimeout", "clearTimeout", "setInterval", "clearInterval",
        "getComputedStyle", "openExplorer", "requestAnimationFrame", "cancelAnimationFrame",
    }
    biz_call_re = re.compile(
        r"(?<![.\w$])("
        r"(?:pickNative|render|sync|fill|update|apply|submit|start|run|load|bind|open|close|"
        r"set|get|reset|toggle|format|compute|build|collect|clean|ensure|toast|switch|select|"
        r"detect|resolve|analyze|generate|copy|clear|mark|autoMount|preset|valid|hasAny|"
        r"addExpress|express|transgene|isWindows|localized|escape)[A-Z][A-Za-z0-9_]*"
        r")\s*\("
    )
    called_biz = set()
    for m in biz_call_re.finditer(js_clean):
        fn_name = m.group(1)
        # 跳过 function 声明头本身及对象方法简写 foo(...) {
        prefix = js_clean[max(0, m.start() - 18) : m.start()]
        if re.search(r"\bfunction\s+$", prefix):
            continue
        called_biz.add(fn_name)
    undef_fns = sorted(fn for fn in called_biz if fn not in declared_fns and fn not in js_builtin_ok)
    if undef_fns:
        raise GateFailure(f"app.js 存在未定义的函数调用 ({len(undef_fns)}): {undef_fns[:15]}")

    # 逐模块严格作用域检查：每个 ES Module 内部调用的业务函数必须在当前模块自身声明/import/形参解构中存在
    for mf in mod_files:
        m_clean = _strip_js_comments_and_quotes(mf.read_text(encoding="utf-8"))
        m_decl = set(re.findall(r"\b(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(", m_clean))
        m_decl.update(re.findall(r"\b(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=", m_clean))
        for blk in re.findall(r"\bimport\s*\{([^}]+)\}", m_clean):
            for tok in blk.split(","):
                tok = tok.strip()
                if tok:
                    nm = tok.split(" as ")[-1].strip() if " as " in tok else tok
                    if re.match(r"^[A-Za-z_$][A-Za-z0-9_$]*$", nm):
                        m_decl.add(nm)
        for blk in re.findall(r"\bfunction\s+[A-Za-z_$][A-Za-z0-9_$]*\s*\(\s*\{([^}]+)\}", m_clean):
            for tok in blk.split(","):
                tok = tok.strip().split("=")[0].strip()
                nm = tok.split(":")[-1].strip() if ":" in tok else tok
                if re.match(r"^[A-Za-z_$][A-Za-z0-9_$]*$", nm):
                    m_decl.add(nm)
        for blk in re.findall(r"\b(?:const|let|var)\s*\{([^}]+)\}\s*=", m_clean):
            for tok in blk.split(","):
                tok = tok.strip().split("=")[0].strip()
                nm = tok.split(":")[-1].strip() if ":" in tok else tok
                if re.match(r"^[A-Za-z_$][A-Za-z0-9_$]*$", nm):
                    m_decl.add(nm)
        m_undef = []
        for mm in biz_call_re.finditer(m_clean):
            fn_name = mm.group(1)
            prefix = m_clean[max(0, mm.start() - 18) : mm.start()]
            if re.search(r"\bfunction\s+$", prefix):
                continue
            if fn_name not in m_decl and fn_name not in js_builtin_ok:
                m_undef.append(fn_name)
        m_undef = sorted(set(m_undef))
        if m_undef:
            raise GateFailure(f"ES Module {mf.name} 存在未注入/未定义的函数调用: {m_undef[:15]}")

    return f"{len(html_id_set)} 个 HTML ID 全部唯一，{len(js_refs)} 处 DOM 引用与 {len(called_biz)} 个业务函数调用全部有效（{len(mod_files)} 个 ES Module 严格作用域通过）"


def gate_3_api_route_contract() -> str:
    """前后端 API 路由契约闭合检查（覆盖 app/main.py 与 app/routers/*.py，无断链路由）。"""
    route_files = [PROJECT_ROOT / "app" / "main.py"]
    routers_dir = PROJECT_ROOT / "app" / "routers"
    if routers_dir.is_dir():
        route_files.extend(sorted(routers_dir.glob("*.py")))
    routes: list[str] = []
    for rf in route_files:
        txt = rf.read_text(encoding="utf-8")
        routes.extend(re.findall(r'@(?:app|router)\.(?:get|post|put|delete|patch)\(\s*["\']([^"\']+)["\']', txt))
    patterns = [re.compile("^" + re.sub(r"\{[^}]+\}", r"[^/?]+", r) + "$") for r in routes]

    total_calls = 0
    broken: list[str] = []
    js_files = sorted((PROJECT_ROOT / "app" / "static").rglob("*.js"))
    for js_file in js_files:
        txt = js_file.read_text(encoding="utf-8", errors="replace")
        calls = set(re.findall(r'["`](/api/[^"`?\s]+)', txt))
        total_calls += len(calls)
        for ep in sorted(calls):
            norm = re.sub(r"\$\{[^}]+\}", "X", ep)
            if norm.endswith("/"):
                continue  # 字符串前缀拼接（如 "/api/jobs/" + id）
            if not any(rx.match(norm) for rx in patterns):
                broken.append(f"{js_file.relative_to(PROJECT_ROOT)}: {ep}")
    if broken:
        raise GateFailure("前端存在后端未定义的 API 路径:\n  " + "\n  ".join(broken[:15]))
    return f"{len(routes)} 条后端路由与 {total_calls} 处前端 API 调用 100% 闭合"


def gate_4_i18n_coverage() -> str:
    """英文模式 UI 标签与占位符漏译扫描。"""
    html_txt = (PROJECT_ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
    i18n_txt = (PROJECT_ROOT / "app" / "static" / "i18n.js").read_text(encoding="utf-8")

    def _covered(raw_s: str) -> bool:
        s = re.sub(r"\s+", " ", html_mod.unescape(raw_s)).strip()
        if not s:
            return True
        if s in i18n_txt or s.replace("\\", "\\\\") in i18n_txt:
            return True
        # 检查是否命中简单正则翻译（如 “第 1 / 1 页”）
        if re.fullmatch(r"第\s*\d+\s*/\s*\d+\s*页", s):
            return True
        return False

    missing_ui: list[str] = []
    for raw in re.findall(
        r"<(?:button|h2|h3|h4|option|th)[^>]*>([^<]*[\u4e00-\u9fff][^<]*)</(?:button|h2|h3|h4|option|th)>",
        html_txt,
    ):
        s = re.sub(r"\s+", " ", html_mod.unescape(raw)).strip()
        if 2 <= len(s) <= 80 and not _covered(s):
            missing_ui.append(s)
    # 同步扫描含内嵌子标签（如 <span>）的标题/按钮直接中文片段
    for m_mix in re.finditer(r"<(?:h2|h3|h4|button)[^>]*>(.*?)</(?:h2|h3|h4|button)>", html_txt, re.S):
        inner = m_mix.group(1)
        if "<" not in inner:
            continue
        for chunk in re.split(r"<[^>]+>", inner):
            s = re.sub(r"\s+", " ", html_mod.unescape(chunk)).strip()
            if 2 <= len(s) <= 80 and re.search(r"[\u4e00-\u9fff]", s) and not _covered(s):
                missing_ui.append(s)
    missing_ui = list(dict.fromkeys(missing_ui))

    missing_ph: list[str] = []
    for raw in re.findall(r'placeholder="([^"]*[\u4e00-\u9fff][^"]*)"', html_txt):
        s = html_mod.unescape(raw).strip()
        if s and not _covered(s):
            missing_ph.append(s)
    missing_ph = list(dict.fromkeys(missing_ph))

    if missing_ui or missing_ph:
        parts = []
        if missing_ui:
            parts.append(f"漏译标签 ({len(missing_ui)}): {missing_ui[:10]}")
        if missing_ph:
            parts.append(f"漏译占位符 ({len(missing_ph)}): {missing_ph[:10]}")
        raise GateFailure("; ".join(parts))

    # 校验 i18n.js 零重复键，避免后续条目静默覆盖前文译文
    i18n_keys = re.findall(r'^\s*"([^"]+)"\s*:', i18n_txt, re.M)
    dup_i18n = [k for k, c in Counter(i18n_keys).items() if c > 1]
    if dup_i18n:
        raise GateFailure(f"i18n.js 存在重复键 ({len(dup_i18n)}): {dup_i18n[:10]}")

    # 校验转基因结果页关键导出按钮与说明文案英文全覆盖
    for must_k in (
        "⬇ 导出检测总表 (CSV)",
        "📍 插入位点表 (CSV)",
        "元件注释表 (CSV)",
        "转基因 / T-DNA 覆盖度与深度总览图",
        "残留转基因与骨架元件覆盖热图",
    ):
        if must_k not in i18n_txt:
            raise GateFailure(f"i18n.js 缺少转基因结果页关键译文: {must_k}")

    return f"index.html 全部关键中文标签与占位符在 i18n.js 中 0 漏译（{len(i18n_keys)} 键零重复）"


def gate_5_upstream_shell_and_exports() -> str:
    """upstream_fast.sh 并行子进程变量导出检查与 bash -n 语法检查（防 WSL 123）。"""
    sh_path = PROJECT_ROOT / "app" / "upstream_fast.sh"
    raw_bytes = sh_path.read_bytes()
    if b"\r" in raw_bytes:
        raise GateFailure("app/upstream_fast.sh 包含 Windows CRLF (\\r)，可能导致 WSL/macOS bash 执行失败")
    sh = raw_bytes.decode("utf-8")

    # 查找 xargs -P 前的 export 变量行
    exp_matches = re.findall(r"(?m)^\s*export\s+(?!-f\b|PATH=|LC_ALL=|TMPDIR=)([A-Z0-9_ ]+)$", sh)
    exported_vars: set[str] = set()
    for grp in exp_matches:
        exported_vars.update(grp.split())

    for fn in ("call_variants", "call_one_chunk"):
        m = re.search(rf"(?m)^{fn}\(\)\s*\{{(.*?)^\}}", sh, re.S)
        if not m:
            raise GateFailure(f"未在 upstream_fast.sh 中解析到函数 {fn}()")
        body = m.group(1)
        locals_set: set[str] = set()
        for lm in re.finditer(r"\blocal\s+([^\n;#]+)", body):
            for tok in lm.group(1).split():
                vn = tok.split("=")[0]
                if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", vn):
                    locals_set.add(vn)
        for am in re.finditer(r"(?m)^\s*([A-Za-z_][A-Za-z0-9_]*)=", body):
            locals_set.add(am.group(1))
        bare_refs: set[str] = set()
        for rm in re.finditer(r"\$\{([A-Za-z_][A-Za-z0-9_]*)([^}]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)", body):
            if rm.group(1):
                if not rm.group(2).startswith((":-", "-", ":+", "+")):
                    bare_refs.add(rm.group(1))
            elif rm.group(3):
                bare_refs.add(rm.group(3))
        missing = sorted(
            v for v in bare_refs
            if v not in locals_set and v not in exported_vars
            and v not in {"PATH", "HOME", "TMPDIR", "LC_ALL", "BASH_SOURCE", "LINENO"}
        )
        if missing:
            raise GateFailure(f"upstream_fast.sh::{fn}() 在 set -u 下存在未 export 的变量: {missing}")

    # 若本机有 bash / wsl，补跑 bash -n 语法校验
    bash_checked = "静态扫描通过"
    if sys.platform != "win32" and shutil.which("bash"):
        p = subprocess.run(["bash", "-n", str(sh_path)], capture_output=True, text=True, timeout=15)
        if p.returncode != 0:
            raise GateFailure(f"upstream_fast.sh bash -n 失败: {p.stderr.strip()}")
        bash_checked = "静态扫描 + bash -n 通过"
    elif sys.platform == "win32" and shutil.which("wsl"):
        from app.upstream_pipeline import win_to_wsl_path

        try:
            wsl_sh = win_to_wsl_path(str(sh_path))
            p = subprocess.run(
                ["wsl", "--exec", "bash", "-n", wsl_sh],
                capture_output=True,
                text=True,
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if p.returncode == 0:
                bash_checked = "静态扫描 + WSL bash -n 通过"
            else:
                raise GateFailure(f"upstream_fast.sh WSL bash -n 失败: {p.stderr.strip()}")
        except GateFailure:
            raise
        except Exception:
            pass
    return f"upstream_fast.sh 纯 LF 且导出变量 0 缺失（{bash_checked}）"


def gate_6_knowledge_bases_integrity() -> str:
    """46 种转基因元件库 + 16 作物离线蛋白结构域库 + 10 水稻品种同源库 + 外链大小写与死链防复发检查。"""
    from app.phenotype_linker import _build_external_links as _pheno_ext_links
    from app.protein_annotator import annotate_gene_protein, format_gene_fallback_desc, lookup_gene_ortholog
    from app.transgene_analyzer import get_builtin_transgene_elements

    elems = get_builtin_transgene_elements(include_sequence=True)
    if len(elems) < 46:
        raise GateFailure(f"内置转基因元件数量不足: {len(elems)} < 46")
    dup_ids = [k for k, v in Counter(e["id"] for e in elems).items() if v > 1]
    if dup_ids:
        raise GateFailure(f"内置转基因元件存在重复 ID: {dup_ids}")
    for e in elems:
        seq = str(e.get("sequence") or "").upper()
        bad = set(seq) - set("ACGTN")
        if len(seq) < 20 or bad:
            raise GateFailure(f"转基因元件 {e['id']} 序列异常: len={len(seq)}, bad={bad}")

    # 抽检关键作物/品种离线注释与同源桥接
    zh11_o = lookup_gene_ortholog("OsZH11G0304653200.01")
    if not zh11_o or zh11_o.get("ortholog_id") != "LOC_Os03g22600":
        raise GateFailure(f"水稻 ZH11 同源桥接异常: {zh11_o}")
    wheat_p = annotate_gene_protein("TraesCS4B02G043100.1", hgvs_p="p.Gly42Glu", impact="MODERATE")
    if not wheat_p.get("has_domain_hit") or not wheat_p.get("cloned_hit"):
        raise GateFailure(f"小麦 Rht-B1 离线结构域/跨物种同源注释异常: {wheat_p}")
    wheat_urls = [lk.get("url", "") for lk in (wheat_p.get("external_links") or [])]
    if "https://plants.ensembl.org/Triticum_aestivum/Gene/Summary?g=TraesCS4B02G043100" not in wheat_urls:
        raise GateFailure(f"小麦 Ensembl 外链未保留原始大小写或未剥离转录本后缀: {wheat_urls}")

    barley_p = annotate_gene_protein("HORVU.MOREX.r3.7HG0737000.1", hgvs_p="p.Ala10Val", impact="MODERATE")
    barley_urls = [lk.get("url", "") for lk in (barley_p.get("external_links") or [])]
    if "https://plants.ensembl.org/Hordeum_vulgare/Gene/Summary?g=HORVU.MOREX.r3.7HG0737000" not in barley_urls:
        raise GateFailure(f"大麦 Ensembl 外链未保留小写 r3 原始大小写: {barley_urls}")
    barley_fb = format_gene_fallback_desc("HORVU.MOREX.R3.7HG0737000")
    if not barley_fb:
        raise GateFailure("大麦基因离线回退描述为空")

    cuc_p = annotate_gene_protein("CsaV3_1G000010.1", impact="HIGH")
    cuc_urls = [lk.get("url", "") for lk in (cuc_p.get("external_links") or [])]
    cuc_ph_urls = [lk.get("url", "") for lk in _pheno_ext_links("CsaV3_1G000010.1", "", "", "", "cucumber")]
    for u in (*cuc_urls, *cuc_ph_urls):
        if "cucurbitgenomics.org/v2/feature/gene/" in u:
            raise GateFailure(f"黄瓜外链仍残留已失效 404 路径: {u}")
    if not any("Multi/Search/Results?q=CsaV3_1G000010;species=Cucumis_sativus" in u for u in cuc_urls):
        raise GateFailure(f"黄瓜蛋白外链缺少有效 Ensembl Plants 搜索链接: {cuc_urls}")

    rice_p = annotate_gene_protein("LOC_Os01g66100", impact="HIGH")
    rice_urls = [lk.get("url", "") for lk in (rice_p.get("external_links") or [])]
    rice_ph_urls = [lk.get("url", "") for lk in _pheno_ext_links("LOC_Os01g66100", "SD1", "LOC_Os01g66100", "Os01g0883800", "rice")]
    for u in (*rice_urls, *rice_ph_urls):
        if "https://www.ricedata.cn/" in u:
            raise GateFailure(f"RiceData 仍使用触发自签名拦截的 https 协议: {u}")

    return f"{len(elems)} 种转基因元件 + 多作物离线注释 + 外链大小写与死链防复发校验通过"


def gate_7_real_object_e2e_smoke() -> str:
    """使用真实 PhenotypeKnowledgeBase（严禁 Mock）执行 4 大模式关键链路冒烟联调。"""
    from app.chrom_stats import query_candidate_genes, stream_candidate_genes_csv
    from app.compare_analyzer import query_compare_genes, run_compare_pipeline
    from app.phenotype_linker import PhenotypeKnowledgeBase
    from app.pub_export import build_sci_submission_bundle
    from app.transgene_analyzer import analyze_tdna_status, pair_transgene_fastq_files

    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        kb = PhenotypeKnowledgeBase(str(PROJECT_ROOT), str(td_p / "runs"))

        # 1) MutMap 真实 PhenotypeKB 表型聚焦 + ZH11 domain_hit + 筛选导出一致
        mm_out = td_p / "mm_out"
        (mm_out / "candidates").mkdir(parents=True)
        (mm_out / "candidates" / "candidate_variants.tsv").write_text(
            "CHROM\tPOSI\tREF\tALT\tIMPACT\tEFFECT\tGENE\tGENE_ID\tHGVS_P\tSNPINDEX\tSIGNIFICANCE\n"
            "Chr1\t38382382\tG\tA\tHIGH\tstop_gained\tLOC_Os01g66100\tLOC_Os01g66100\tp.Trp100*\t0.95\tp99\n"
            "Chr6\t13434386\tG\tGGC\tHIGH\tframeshift_variant\tOsZH11G0612908300.01\tOsZH11G0612908300.01\tp.Ala100fs\t0.88\tp95\n"
            "Chr4B\t30861268\tG\tA\tMODERATE\tmissense_variant\tTraesCS4B02G043100\tTraesCS4B02G043100\tp.Gly42Glu\t0.92\tp99\n",
            encoding="utf-8",
        )
        r_arch = query_candidate_genes(str(mm_out), phenotype_kb=kb, page=1, page_size=25, trait="plant_arch")
        if r_arch["total_genes"] < 2:
            raise GateFailure(f"MutMap 真实 KB plant_arch 筛选失败: {r_arch}")
        r_dom = query_candidate_genes(str(mm_out), phenotype_kb=kb, page=1, page_size=25, trait="domain_hit")
        if "OsZH11G0612908300.01" not in {x["gene_symbol"] for x in r_dom["items"]}:
            raise GateFailure(f"MutMap ZH11 domain_hit 筛选失败: {r_dom}")
        _, cks = stream_candidate_genes_csv(str(mm_out), search="SD1", trait="plant_arch", phenotype_kb=kb)
        csv_lines = [ln for ln in b"".join(cks).decode("utf-8-sig").splitlines() if ln.strip()]
        if len(csv_lines) != 2:
            raise GateFailure(f"MutMap 筛选导出 CSV 行数异常: {len(csv_lines)}")

        # 2) Compare 双等位 1/2 合并 VCF 单行 + 靶点判 EDITED_HOM + 非水稻同源搜索
        ref_fa = td_p / "ref.fa"
        seq = "ATG" + "GCT" * 18 + "TAA"
        ref_fa.write_text(f">Chr1\n{seq}\n", encoding="utf-8")
        gff = td_p / "ref.gff3"
        gff.write_text(
            "##gff-version 3\n"
            "Chr1\tsrc\tgene\t1\t60\t.\t+\t.\tID=TraesCS4B02G043100;Name=TraesCS4B02G043100\n"
            "Chr1\tsrc\tmRNA\t1\t60\t.\t+\t.\tID=TX1;Parent=TraesCS4B02G043100\n"
            "Chr1\tsrc\tCDS\t1\t60\t.\t+\t0\tID=CDS1;Parent=TX1\n",
            encoding="utf-8",
        )
        vcf = td_p / "joint.vcf"
        vcf.write_text(
            "##fileformat=VCFv4.2\n"
            "##FORMAT=<ID=GT,Number=1,Type=String,Description=\"GT\">\n"
            "##FORMAT=<ID=DP,Number=1,Type=Integer,Description=\"DP\">\n"
            "##FORMAT=<ID=AD,Number=R,Type=Integer,Description=\"AD\">\n"
            "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tWT\tMUT\n"
            "Chr1\t10\t.\tGCT\tG,GCTG\t120\tPASS\t.\tGT:DP:AD\t0/0:30:30,0,0\t1/2:30:0,15,15\n",
            encoding="utf-8",
        )
        cmp_out = td_p / "cmp_out"
        import contextlib

        with contextlib.redirect_stdout(io.StringIO()):
            run_compare_pipeline(
                cfg={
                    "compare_input_mode": "joint_vcf",
                    "vcf_path": str(vcf),
                    "ref_path": str(ref_fa),
                    "gff_path": str(gff),
                    "sample1_index": 0,
                    "sample2_index": 1,
                    "compare_min_qual": 20.0,
                    "compare_min_depth": 5,
                    "compare_min_alt_af": 0.15,
                },
                out_dir=str(cmp_out),
            )
        with gzip.open(cmp_out / "compare" / "differential_annotated.vcf.gz", "rt", encoding="utf-8") as fh:
            vcf_rows = [ln for ln in fh if ln.strip() and not ln.startswith("#")]
        if len(vcf_rows) != 1:
            raise GateFailure(f"1/2 双等位复合杂合写出重复 VCF 行: {len(vcf_rows)}")
        r_slr1 = query_compare_genes(str(cmp_out), search="SLR1")
        if r_slr1["total"] != 1:
            raise GateFailure(f"Compare 非水稻小麦跨物种同源搜索 SLR1 失败: {r_slr1}")

        # 3) Transgene 标准命名 FASTQ 配对 + insertion_loci_total
        for pair in (
            ["Line1_R1_001.fastq.gz", "Line1_R2_001.fastq.gz"],
            ["Line1_1.clean.fq.gz", "Line1_2.clean.fq.gz"],
            ["sample_1_val_1.fq.gz", "sample_2_val_2.fq.gz"],
        ):
            pr = pair_transgene_fastq_files(pair)
            if len(pr["samples"]) != 1:
                raise GateFailure(f"转基因 FASTQ 配对失败: {pair} -> {pr}")
        tg_res = analyze_tdna_status([], {}, {}, gff_genes={})
        if "insertion_loci_total" not in tg_res:
            raise GateFailure("analyze_tdna_status 缺少 insertion_loci_total")

        # 4) SCI 投稿打包完整附表
        (cmp_out / "phenotype").mkdir(parents=True, exist_ok=True)
        (cmp_out / "phenotype" / "genotype_phenotype_correlations.csv").write_text("Gene,Symbol\nG1,SD1\n", encoding="utf-8")
        (cmp_out / "compare" / "editing_targets_validation.csv").write_text("Target,Status\nT1,EDITED_HOM\n", encoding="utf-8")
        (cmp_out / "compare" / "structural_variants.tsv").write_text("chrom\tstart\tend\nChr1\t1\t100\n", encoding="utf-8")
        zbytes = build_sci_submission_bundle(
            out_dir=str(cmp_out),
            job={"id": "gate_smoke", "mode": "compare", "config": {"compare_input_mode": "two_genomes"}},
            formats=("png",),
            dpi=120,
        )
        with zipfile.ZipFile(io.BytesIO(zbytes), "r") as zf:
            znames = set(zf.namelist())
            for req in (
                "tables/Table_S6_Phenotype_Correlations.csv",
                "tables/Table_S7_Compare_Summary.csv",
                "tables/Table_S8_Editing_Targets_Validation.csv",
                "tables/Table_S9_Structural_Variants.csv",
            ):
                if req not in znames:
                    raise GateFailure(f"SCI 投稿包缺少关键附表: {req}")

        # 5) UpstreamConfigRequest 材料对比模式 include_indel 缺省防静默丢弃校验
        from app.models import UpstreamConfigRequest

        req_cmp = UpstreamConfigRequest(
            mode="compare",
            ref_path="r.fa",
            sample2_r1="a_1.fq.gz",
            sample2_r2="a_2.fq.gz",
        )
        if req_cmp.include_indel is not None:
            raise GateFailure(f"UpstreamConfigRequest.include_indel 默认值应为 None 以支持 compare 自动启用: {req_cmp.include_indel}")

    return "MutMap(真KB) / Compare(1/2+同源+InDel防丢) / Transgene(配对) / SCI投稿包 链路全通"


def gate_8_antipattern_and_security_audit() -> str:
    """历史高危反模式防复发与静态安全检查。"""
    runner_src = (PROJECT_ROOT / "app" / "runner.py").read_text(encoding="utf-8")
    if "stop_input(up_work)" in runner_src:
        raise GateFailure("runner.py 存在未执行的死调用 stop_input(up_work)")

    cs_src = (PROJECT_ROOT / "app" / "chrom_stats.py").read_text(encoding="utf-8")
    if 'hasattr(phenotype_kb, "lookup")' not in cs_src:
        raise GateFailure("chrom_stats.py 未优先使用 PhenotypeKnowledgeBase.lookup()")

    main_and_sys_src = (PROJECT_ROOT / "app" / "main.py").read_text(encoding="utf-8")
    sys_router_p = PROJECT_ROOT / "app" / "routers" / "system.py"
    if sys_router_p.is_file():
        main_and_sys_src += "\n" + sys_router_p.read_text(encoding="utf-8")
    for token in ("clear_under(old_runs_dir)", "rebind_runs_dir(new_dir)", "rebind_protein_cache_dir(new_dir)"):
        if token not in main_and_sys_src:
            raise GateFailure(f"main/routers 切换 runs_dir 缺少必要同步逻辑: {token}")

    mod_dir = PROJECT_ROOT / "app" / "static" / "modules"
    js_src = (PROJECT_ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
    if mod_dir.is_dir():
        js_src += "\n" + "\n".join(p.read_text(encoding="utf-8") for p in sorted(mod_dir.glob("*.js")))
    html_src = (PROJECT_ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
    if 'b.dataset.expressIntent === "two_genomes"' not in js_src:
        raise GateFailure("app.js 双基因组重跑未高亮 two_genomes 胶囊")
    if "if (!refPath || !gffPathStg)" not in js_src:
        raise GateFailure("app.js 专业调参转基因按钮未校验必填 GFF3，与后端必填要求不一致")
    if 'id="stg-gff-path" type="text" placeholder="可选' in html_src:
        raise GateFailure("index.html #stg-gff-path 占位符仍写着可选，与后端必填要求冲突")
    if 'pickNativeFiles(' in js_src:
        raise GateFailure("app.js 存在未定义函数调用 pickNativeFiles(")
    if 'e.description_zh' in js_src:
        raise GateFailure("app.js 专业调参 46 元件库抽屉仍引用不存在的 description_zh 字段")
    if 'pickNativeFile("fasta", tg.vectorPath)' in js_src:
        raise GateFailure("app.js 新建分析转基因选载体仍误传 fasta 而非 vector")
    if 'include_indel: mode === "compare"' not in js_src:
        raise GateFailure("app.js collectUpstreamPayload() 缺少材料对比模式 include_indel 传递")
    if 'fillSetupTransgeneFromConfig(' not in js_src:
        raise GateFailure("app.js 缺少专业调参转基因全量带参/重跑函数 fillSetupTransgeneFromConfig()")
    if '$("stg-work-drive")' not in js_src:
        raise GateFailure("app.js 未同步专业调参转基因工作盘 #stg-work-drive")
    if "genePage: state.briefGenePage || 1" not in js_src:
        raise GateFailure("app.js preserveState 缺少分页页码保留")
    if "${g.pheno_hit.best_tier} 级" in js_src:
        raise GateFailure("app.js 候选基因表直接拼接未兜底的 best_tier，可能渲染出 undefined 级")
    pos_wsl_decl = js_src.find("const wslMemTxtZh =")
    pos_strip_if = js_src.find("if (strip) {")
    if pos_wsl_decl < 0 or pos_strip_if < 0 or pos_wsl_decl > pos_strip_if:
        raise GateFailure("app.js wslMemTxtZh 未在 if (strip) 块外层声明，会触发 ReferenceError")
    if "function bindDownloadAnchor(" not in js_src:
        raise GateFailure("app.js 缺少下载锚点空态保护函数 bindDownloadAnchor()")
    for bad_anchor in (
        'btn-cmpg-export-all").href = cmp.genes_csv_url || "#"',
        'btn-ph-export-genes").href = ph.gene_csv_url || "#"',
    ):
        if bad_anchor in js_src:
            raise GateFailure(f"app.js 仍存在未隐藏的 download=# 空态风险: {bad_anchor}")

    gh_src = (PROJECT_ROOT / "app" / "genome_hub.py").read_text(encoding="utf-8")
    http_urls = re.findall(r"http://[^\s\"'<>]+", gh_src)
    if http_urls:
        raise GateFailure(f"genome_hub.py 存在明文 http:// 链接: {http_urls[:5]}")
    if "plants.ensembl.org/species.html" in gh_src:
        raise GateFailure("genome_hub.py 仍使用易超时的 plants.ensembl.org/species.html")

    # WSL2 内存推荐与页面文件托管模式防误降 / 防循环回归校验
    from app.wsl_memory_config import recommend_wsl_memory_profile, _parse_paging_files_entries
    pf_auto = _parse_paging_files_entries([r"?:\pagefile.sys"])
    if pf_auto.get("system_managed") is not True:
        raise GateFailure("wsl_memory_config 未能识别 Windows 全局系统托管页面文件 ?:\\pagefile.sys")
    prof_15g_auto = recommend_wsl_memory_profile(15.0, pagefile_gb=2.4, pagefile_system_managed=True)
    if prof_15g_auto["memory_gb"] != 10:
        raise GateFailure(f"15GB 系统托管页面文件(当前2.4GB)被误压低内存: {prof_15g_auto}")
    prof_15g_fixed = recommend_wsl_memory_profile(15.0, pagefile_gb=2.0, pagefile_system_managed=False, pagefile_max_gb=2.0)
    if prof_15g_fixed["memory_gb"] != 4:
        raise GateFailure(f"15GB 手动固定2GB页面文件未触发保守内存限制: {prof_15g_fixed}")
    wm_src = (PROJECT_ROOT / "app" / "wsl_memory_config.py").read_text(encoding="utf-8")
    if "and rec_mem > cfg_mem_gb:" not in wm_src:
        raise GateFailure("wsl_memory_config.py too_low 分支缺少 rec_mem > cfg_mem_gb 防循环条件")

    # 阶段 1 热修防复发：流式 BAM、流式差异 JSON 建库、原子重绑 runs_dir、转基因切语言徽标与下载锚点全覆盖
    tg_src = (PROJECT_ROOT / "app" / "transgene_analyzer.py").read_text(encoding="utf-8")
    if "def _stream_samtools_view(" not in tg_src:
        raise GateFailure("transgene_analyzer.py 缺少流式 BAM 读取器 _stream_samtools_view()")
    cmp_src = (PROJECT_ROOT / "app" / "compare_analyzer.py").read_text(encoding="utf-8")
    if "iter_json_array_objects(json_path)" not in cmp_src:
        raise GateFailure("compare_analyzer.py _ensure_variants_sqlite 未使用流式 JSON 解析")
    if "def rebind_runs_dir(" not in runner_src:
        raise GateFailure("runner.py JobManager 缺少原子目录重绑方法 rebind_runs_dir()")
    if "getModeBadgeText(job, t)" not in js_src or 'const isTransgene = j.mode === "transgene";' not in js_src:
        raise GateFailure("app.js / modes.js 缺少统一的模式徽标计算 getModeBadgeText() 或漏判 transgene")
    if 'bindDownloadAnchor("btn-tg-dl-summary"' not in js_src:
        raise GateFailure("app.js 转基因导出按钮未纳入 bindDownloadAnchor 空态保护")
    if "function renderGenomeHubError(" not in js_src or "btn-genome-retry-inline" not in js_src:
        raise GateFailure("genome_hub_ui.js 缺少参考基因组库加载失败提示与一键重试按钮")
    if "def _safe_file_size(" not in gh_src or "def rebind_runs_dir(" not in gh_src:
        raise GateFailure("genome_hub.py 缺少 _safe_file_size 异常盘符容错或 rebind_runs_dir() 方法")
    for gh_tok in ("def _ensure_writable_dir(", "def ensure_storage_dir_exists("):
        if gh_tok not in gh_src:
            raise GateFailure(f"genome_hub.py 缺少默认基因组目录自动创建与回退保护: {gh_tok}")
    dlw_idx = gh_src.find("def _download_worker(")
    if dlw_idx >= 0:
        dlw_head = gh_src[dlw_idx : dlw_idx + 450]
        if dlw_head.find("try:") < 0 or (dlw_head.find("os.makedirs(") >= 0 and dlw_head.find("os.makedirs(") < dlw_head.find("try:")):
            raise GateFailure("genome_hub.py _download_worker 中 os.makedirs 必须位于 try: 块内，防止建目录失败卡死在 1%")
    shared_src = (PROJECT_ROOT / "app" / "routers" / "_shared.py").read_text(encoding="utf-8")
    if "def register_main_module(" not in shared_src or "register_main_module(" not in main_and_sys_src:
        raise GateFailure("app/main.py 与 routers/_shared.py 缺少主模块上下文注册，python -m app.main 会报 500")
    for retry_tok in (
        "btn-hw-retry-inline",
        "btn-kb-retry-inline",
        "btn-jobs-retry-inline",
        "loadAndRenderTransgenePanel",
        "resetTransgeneExpressForm(true);",
        "autoDetectTransgeneExpressDataType(",
        "autoDetectUpstreamDataType()",
        "function lookupBriefPheno(",
        "const fmtTgHostGene =",
    ):
        if retry_tok not in js_src:
            raise GateFailure(f"前端弹窗/表单/自动识别/表型展示缺少必要防复发标识: {retry_tok}")

    # 全模式表型符号检索、胶囊一致性与导出文件名防复发校验
    for tok in (
        'os.path.join(pheno_dir, "correlations.json")',
        "_matching_gene_ids_from_pheno",
        "_matching_editing_target_windows",
        "_iter_variants_sqlite",
        '{"fertility_repro", "heading_flower"}',
    ):
        if tok not in cmp_src:
            raise GateFailure(f"compare_analyzer.py 缺少表型检索/导出防复发逻辑: {tok}")
    for tok in (
        "_matching_gene_ids_from_out_pheno",
        '{"fertility_repro", "heading_flower"}',
        "_load_out_pheno_lookup",
    ):
        if tok not in cs_src:
            raise GateFailure(f"chrom_stats.py 缺少 MutMap 表型联动检索防复发逻辑: {tok}")
    pub_src = (PROJECT_ROOT / "app" / "pub_export.py").read_text(encoding="utf-8")
    for tok in ('"editing_targets_summary.csv"', 'row.get("POSI")', 'data.get("top_highlights")', '"g_prime_fdr05"', '"ed4_cutoff"'):
        if tok not in pub_src:
            raise GateFailure(f"pub_export.py 缺少真实产物文件名/表头/阈值键兼容逻辑: {tok}")
    gc_src = (PROJECT_ROOT / "app" / "genome_compare.py").read_text(encoding="utf-8")
    if "query_summary=query_summary" in gc_src:
        raise GateFailure("genome_compare.py 仍存在 macOS minimap2 必崩的 query_summary=query_summary NameError")
    eh_src = (PROJECT_ROOT / "app" / "express_helper.py").read_text(encoding="utf-8")
    jobs_router_src = (PROJECT_ROOT / "app" / "routers" / "jobs.py").read_text(encoding="utf-8")
    if 'sample_dir=_ctx("SAMPLE_DIR")' not in jobs_router_src:
        raise GateFailure("routers/jobs.py 调用 analyze_express_attachments 缺少 sample_dir=_ctx('SAMPLE_DIR')")
    if "mutmap_demo_dir = demo_dir if demo_vcf else None" not in eh_src:
        raise GateFailure("express_helper.py VCF 分支不得覆写 demo_dir，须保留独立 mutmap_demo_dir")
    if eh_src.count("if not ref_path and selected_genome_id:") < 2:
        raise GateFailure("express_helper.py FASTQ 与 VCF 双分支均须读取 selected_genome_id")
    if 'const demoDropdown = $("express-demo-dropdown");' not in js_src:
        raise GateFailure("app.js 示例菜单点击后须自动收起 express-demo-dropdown")
    lic_src = (PROJECT_ROOT / "THIRD_PARTY_LICENSES.md").read_text(encoding="utf-8")
    for bad_doi, fix_hint in (
        ("10.1038/nbt.2074", "应为 10.1038/nbt.2095"),
        ("gigascience/gix110", "应为 gigascience/gix119"),
        ("10.1186/s12870-021-03097-0", "应为 10.1186/s12870-021-03173-5"),
    ):
        if bad_doi in lic_src or bad_doi in html_src:
            raise GateFailure(f"THIRD_PARTY_LICENSES.md 或 index.html 仍残留错误引文 {bad_doi}（{fix_hint}）")
    org_src = (PROJECT_ROOT / "app" / "result_organizer.py").read_text(encoding="utf-8")
    if "phenotype/genotype_phenotype_correlations.csv" not in org_src:
        raise GateFailure("result_organizer.py 仍未指向真实的 phenotype/genotype_phenotype_correlations.csv")
    rep_src = (PROJECT_ROOT / "app" / "summary_report.py").read_text(encoding="utf-8")
    for tok in ("_load_compare_pheno_lookup", "data-traits=", "_trait_groups_for_hit"):
        if tok not in rep_src:
            raise GateFailure(f"summary_report.py 缺少离线报告全量表型映射/多分类筛选逻辑: {tok}")
    ph_src = (PROJECT_ROOT / "app" / "phenotype_linker.py").read_text(encoding="utf-8")
    if "def _corr_search_blob(" not in ph_src or 'f"v2:' not in ph_src:
        raise GateFailure("phenotype_linker.py 缺少统一搜索索引 _corr_search_blob 或 SQLite v2 签名")

    # 校验 app/**/*.py 零循环导入（确保架构分层清洁）
    import ast as _ast
    app_py_files = [p for p in sorted((PROJECT_ROOT / "app").rglob("*.py")) if "__pycache__" not in p.parts]
    mod_deps: dict[str, set[str]] = {}
    for pf in app_py_files:
        rel = pf.relative_to(PROJECT_ROOT).with_suffix("")
        mname = ".".join(rel.parts)
        if mname.endswith(".__init__"):
            mname = mname[:-9]
        tree = _ast.parse(pf.read_text(encoding="utf-8", errors="replace"), filename=str(pf))
        deps: set[str] = set()
        for nd in _ast.walk(tree):
            if isinstance(nd, _ast.Import):
                for a in nd.names:
                    if a.name.startswith("app."):
                        deps.add(a.name)
            elif isinstance(nd, _ast.ImportFrom) and nd.module and nd.module.startswith("app"):
                if nd.module == "app":
                    for a in nd.names:
                        deps.add(f"app.{a.name}")
                else:
                    deps.add(nd.module)
        mod_deps[mname] = deps - {mname}
    known_mods = set(mod_deps)
    cyc_found: list[str] = []
    def _dfs_cyc(u: str, path: list[str]) -> None:
        if cyc_found:
            return
        for v in sorted(mod_deps.get(u, ())):
            if v not in known_mods:
                continue
            if v in path:
                cyc_found.append(" -> ".join(path[path.index(v):] + [v]))
                return
            if len(path) < 10:
                _dfs_cyc(v, path + [v])
    for km in sorted(known_mods):
        _dfs_cyc(km, [km])
    if cyc_found:
        raise GateFailure(f"app/ 模块存在循环导入: {cyc_found[0]}")

    return "反模式防复发、新建/专业模式一致性、流式防OOM、0循环导入与外链安全检查全绿"


def gate_9_real_main_module_launch() -> str:
    """按 SeqFree.exe / 启动脚本完全一致的方式 `python -s -m app.main` 实机拉起并验证核心 API 全部 200。"""
    import socket as _socket
    import tempfile as _tempfile
    from urllib.request import urlopen as _urlopen

    with _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])

    with _tempfile.TemporaryDirectory(prefix="seqfree_gate_launch_") as tmpdir:
        env = os.environ.copy()
        env["SEQFREE_RUNS_DIR"] = tmpdir
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONNOUSERSITE"] = "1"
        env["MPLBACKEND"] = "Agg"
        env["PYTHONPATH"] = os.pathsep.join(
            [str(PROJECT_ROOT), str(PROJECT_ROOT / "vendor" / "MutMap-master")]
        )
        proc = subprocess.Popen(
            [sys.executable, "-s", "-m", "app.main", "--no-browser", "--port", str(port)],
            cwd=str(PROJECT_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        try:
            base = f"http://127.0.0.1:{port}"
            ready = False
            last_err = None
            deadline = time.time() + 25.0
            while time.time() < deadline:
                if proc.poll() is not None:
                    out, err = proc.communicate(timeout=3)
                    raise GateFailure(f"python -s -m app.main 提前退出 (code={proc.returncode}): {(err or out)[-400:]}")
                try:
                    with _urlopen(f"{base}/api/health", timeout=2.0) as resp:
                        if resp.status == 200:
                            body = json.loads(resp.read().decode("utf-8"))
                            if body.get("status") == "ok":
                                ready = True
                                break
                except Exception as exc:
                    last_err = exc
                    time.sleep(0.25)
            if not ready:
                raise GateFailure(f"python -s -m app.main 启动 25s 内 /api/health 未就绪: {last_err}")

            endpoints = (
                "/api/genomes",
                "/api/upstream/drives",
                "/api/jobs",
                "/api/settings/runs-dir",
                "/api/transgene/elements",
                "/api/pheno-db/status",
                "/api/upstream/cache",
                "/api/system/hardware",
            )
            for ep in endpoints:
                try:
                    with _urlopen(f"{base}{ep}", timeout=15.0) as resp:
                        if resp.status != 200:
                            raise GateFailure(f"{ep} 返回非 200 状态码: {resp.status}")
                        json.loads(resp.read().decode("utf-8"))
                except GateFailure:
                    raise
                except Exception as exc:
                    raise GateFailure(f"{ep} 实机请求失败: {exc}") from exc
            return f"python -s -m app.main 实机启动成功，/api/health + {len(endpoints)} 项核心路由全部 200 OK"
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
            for strm in (proc.stdout, proc.stderr):
                if strm is not None:
                    try:
                        strm.close()
                    except OSError:
                        pass


def _make_gate_10_zip_audit(win_zip: Path | None, mac_zip: Path | None) -> Callable[[], str]:
    def _run() -> str:
        checked_parts: list[str] = []
        win_app_hashes: dict[str, str] | None = None
        mac_app_hashes: dict[str, str] | None = None

        if win_zip and win_zip.is_file():
            with zipfile.ZipFile(win_zip, "r") as zf:
                bad = zf.testzip()
                if bad is not None:
                    raise GateFailure(f"Windows ZIP CRC 损坏: {bad}")
                win_app_hashes = {
                    n.split("SeqFree-Windows-Portable/", 1)[1]: hashlib.sha256(zf.read(n)).hexdigest()
                    for n in zf.namelist()
                    if n.startswith("SeqFree-Windows-Portable/app/") and not n.endswith("/")
                }
                # 抽验当前展开目录与 Windows ZIP 的 app/ 一致性
                local_diffs = []
                for rel, zsha in win_app_hashes.items():
                    lp = PROJECT_ROOT / rel
                    if not lp.is_file() or hashlib.sha256(lp.read_bytes()).hexdigest() != zsha:
                        local_diffs.append(rel)
                if local_diffs:
                    raise GateFailure(f"Windows 目录与 Windows ZIP 的 app/ 不一致 ({len(local_diffs)}): {local_diffs[:8]}")
                checked_parts.append(f"WIN({len(zf.namelist())}条目)")

        if mac_zip and mac_zip.is_file():
            with zipfile.ZipFile(mac_zip, "r") as zf:
                bad = zf.testzip()
                if bad is not None:
                    raise GateFailure(f"macOS ZIP CRC 损坏: {bad}")
                for rel in MAC_EXEC_REL:
                    arc = f"SeqFree-macOS/{rel}"
                    if arc not in zf.namelist():
                        raise GateFailure(f"macOS ZIP 缺少关键脚本: {arc}")
                    zi = zf.getinfo(arc)
                    if zi.create_system != 3 or (zi.external_attr >> 16) != 0o100755:
                        raise GateFailure(f"macOS 脚本权限异常 ({rel}): sys={zi.create_system}, mode={oct(zi.external_attr >> 16)}")
                    data = zf.read(zi)
                    if b"\r" in data:
                        raise GateFailure(f"macOS 脚本包含 CRLF ({rel})")
                start_txt = zf.read("SeqFree-macOS/启动_SeqFree.command").decode("utf-8")
                if "import fastapi, uvicorn, pydantic, matplotlib, numpy, pandas" not in start_txt:
                    raise GateFailure("macOS 启动_SeqFree.command 缺少断网依赖自愈检查")
                mac_app_hashes = {
                    n.split("SeqFree-macOS/", 1)[1]: hashlib.sha256(zf.read(n)).hexdigest()
                    for n in zf.namelist()
                    if n.startswith("SeqFree-macOS/app/") and not n.endswith("/")
                }
                checked_parts.append(f"MAC({len(zf.namelist())}条目)")

        if win_app_hashes is not None and mac_app_hashes is not None:
            diffs = [k for k in set(win_app_hashes) | set(mac_app_hashes) if win_app_hashes.get(k) != mac_app_hashes.get(k)]
            if diffs:
                raise GateFailure(f"双端 ZIP app/ 存在字节差异 ({len(diffs)}): {diffs[:10]}")
            checked_parts.append(f"双端 app/ {len(win_app_hashes)} 文件 100% 一致")

        if not checked_parts:
            return "未发现待检 ZIP（已跳过，可传入 --win-zip / --mac-zip 指定）"
        return " · ".join(checked_parts)

    return _run


def _auto_detect_zips() -> tuple[Path | None, Path | None]:
    """自动探测同级目录或上级目录中的 Windows / macOS 发行压缩包。"""
    from app import __version__ as ver

    search_dirs = [PROJECT_ROOT.parent.parent, PROJECT_ROOT.parent]
    win_z = None
    mac_z = None
    for d in search_dirs:
        if win_z is None:
            cand = d / f"SeqFree-Windows-Portable-{ver}.zip"
            if cand.is_file():
                win_z = cand
        if mac_z is None:
            cand = d / f"SeqFree-macOS-{ver}.zip"
            if cand.is_file():
                mac_z = cand
    return win_z, mac_z


def main() -> int:
    parser = argparse.ArgumentParser(description="SeqFree 一键发版前自动化质检门禁")
    parser.add_argument("--fast", action="store_true", help="快速模式：跳过双端 ZIP 完整性校验")
    parser.add_argument("--win-zip", default="", help="指定 Windows 发行版 ZIP 路径")
    parser.add_argument("--mac-zip", default="", help="指定 macOS 发行版 ZIP 路径")
    args = parser.parse_args()

    from app import __version__ as ver

    win_zip = Path(args.win_zip) if args.win_zip else None
    mac_zip = Path(args.mac_zip) if args.mac_zip else None
    if not args.fast and (win_zip is None or mac_zip is None):
        auto_w, auto_m = _auto_detect_zips()
        win_zip = win_zip or auto_w
        mac_zip = mac_zip or auto_m

    gates: list[tuple[str, Callable[[], str]]] = [
        ("G1 全量 Python 语法编译", gate_1_python_syntax),
        ("G2 HTML 唯一 ID 与 JS DOM 引用", gate_2_html_dom_integrity),
        ("G3 前后端 API 路由契约闭合", gate_3_api_route_contract),
        ("G4 英文多语言 (i18n) 漏译扫描", gate_4_i18n_coverage),
        ("G5 上游 Shell 导出变量与语法", gate_5_upstream_shell_and_exports),
        ("G6 转基因元件与多作物离线知识库", gate_6_knowledge_bases_integrity),
        ("G7 四大模式真实对象端到端冒烟", gate_7_real_object_e2e_smoke),
        ("G8 历史高危反模式与安全防线", gate_8_antipattern_and_security_audit),
        ("G9 真进程 -m app.main 实机启动校验", gate_9_real_main_module_launch),
    ]
    if not args.fast:
        gates.append(("G10 双端 ZIP 完整性与字节级一致", _make_gate_10_zip_audit(win_zip, mac_zip)))

    print("=" * 68)
    print(f"  SeqFree v{ver} 发版前自动化质检门禁（共 {len(gates)} 项）")
    print("=" * 68)

    t_all = time.perf_counter()
    n_pass = 0
    n_fail = 0
    for name, fn in gates:
        t0 = time.perf_counter()
        try:
            detail = fn()
            dt = time.perf_counter() - t0
            print(f"  [PASS] {name} ({dt:.2f}s) -> {detail}")
            n_pass += 1
        except Exception as exc:
            dt = time.perf_counter() - t0
            print(f"  [FAIL] {name} ({dt:.2f}s) -> {exc}")
            n_fail += 1

    total_dt = time.perf_counter() - t_all
    print("-" * 68)
    if n_fail == 0:
        print(f"  [结果] 全部 {n_pass}/{len(gates)} 项门禁通过（总耗时 {total_dt:.2f}s），可以安全发版！")
        print("=" * 68)
        return 0
    print(f"  [结果] 存在 {n_fail} 项门禁未通过（通过 {n_pass}/{len(gates)}，耗时 {total_dt:.2f}s），禁止发版！")
    print("=" * 68)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
