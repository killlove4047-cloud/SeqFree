"""SeqFree 3.0.0 转基因与 T-DNA 残留检测引擎（纯外源片段比对、46 元件注释与植物基因组插入位点定位）。"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import threading
from collections import Counter, defaultdict
from typing import Any, Callable, Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from app.transgene_elements import (
    annotate_custom_vector_seqs,
    get_builtin_transgene_elements,
    get_builtin_transgene_seqs,
)

try:
    from app.security import sanitize_csv_cell
except Exception:  # pragma: no cover
    def sanitize_csv_cell(v: Any) -> Any:
        s = str(v if v is not None else "")
        return "'" + s if s.startswith(("=", "+", "-", "@")) else s

_CIGAR_RE = re.compile(r"(\d+)([MIDNSHP=X])")


def open_text_auto(path: str, mode: str = "rt"):
    if str(path).lower().endswith(".gz"):
        return gzip.open(path, mode, encoding="utf-8", errors="replace")
    return open(path, mode, encoding="utf-8", errors="replace")


def _read_fasta_dict(path: str) -> tuple[list[str], dict[str, str]]:
    order: list[str] = []
    seqs: dict[str, list[str]] = {}
    cur: Optional[str] = None
    with open_text_auto(path, "rt") as fh:
        for raw in fh:
            line = raw.strip()
            if not line:
                continue
            if line.startswith(">"):
                cur = line[1:].strip().split()[0]
                if cur not in seqs:
                    order.append(cur)
                    seqs[cur] = []
            elif cur is not None:
                seqs[cur].append(line.upper())
    return order, {k: "".join(v) for k, v in seqs.items()}


def _read_fasta_contig_names(path: str) -> set[str]:
    """仅读取 FASTA 序列名（> 行），避免将大基因组整条序列加载进内存。"""
    names: set[str] = set()
    with open_text_auto(path, "rt") as fh:
        for raw in fh:
            if raw.startswith(">"):
                cid = raw[1:].strip().split()[0] if raw[1:].strip() else ""
                if cid:
                    names.add(cid)
    return names


def _read_vector_seqs(path: str) -> tuple[list[str], dict[str, str]]:
    """读取自定义载体序列，支持 FASTA (.fa/.fasta/.fna) 与 GenBank (.gb/.gbk/.genbank)。"""
    low = str(path).lower()
    if not re.search(r"\.(gb|gbk|genbank)(\.gz)?$", low):
        return _read_fasta_dict(path)

    order: list[str] = []
    seqs: dict[str, str] = {}
    cur_name: Optional[str] = None
    in_origin = False
    buf: list[str] = []
    with open_text_auto(path, "rt") as fh:
        for raw in fh:
            line = raw.rstrip("\r\n")
            if line.startswith("LOCUS"):
                parts = line.split()
                cur_name = parts[1] if len(parts) >= 2 else f"Vector_{len(order) + 1}"
                in_origin = False
                buf = []
            elif line.startswith("ORIGIN"):
                in_origin = True
            elif line.startswith("//"):
                if cur_name and buf:
                    if cur_name not in seqs:
                        order.append(cur_name)
                    seqs[cur_name] = "".join(buf).upper()
                cur_name = None
                in_origin = False
                buf = []
            elif in_origin:
                letters = re.sub(r"[^ACGTNacgtn]", "", line)
                if letters:
                    buf.append(letters)
    if cur_name and buf and cur_name not in seqs:
        order.append(cur_name)
        seqs[cur_name] = "".join(buf).upper()
    if not order:
        return _read_fasta_dict(path)
    return order, seqs


def _parse_gff_genes(gff_path: Optional[str]) -> dict[str, list[tuple[int, int, str, str]]]:
    genes: dict[str, list[tuple[int, int, str, str]]] = defaultdict(list)
    if not gff_path or not os.path.isfile(gff_path):
        return genes
    with open_text_auto(gff_path, "rt") as fh:
        for raw in fh:
            if not raw or raw.startswith("#"):
                continue
            parts = raw.rstrip("\r\n").split("\t")
            if len(parts) < 9 or parts[2].lower() != "gene":
                continue
            try:
                gs, ge = int(parts[3]), int(parts[4])
            except ValueError:
                continue
            attrs: dict[str, str] = {}
            for item in parts[8].split(";"):
                if "=" in item:
                    k, v = item.split("=", 1)
                    attrs[k.strip()] = v.strip()
            gid = attrs.get("ID", "-")
            gname = attrs.get("Name") or attrs.get("gene") or gid
            genes[parts[0]].append((gs, ge, gid, gname))
    return genes


def _annotate_locus_gene(chrom: str, pos: int, gff_genes: dict[str, list[tuple[int, int, str, str]]]) -> tuple[str, str]:
    """返回 (基因名, 位置关系说明：GeneBody / Upstream/Downstream / Intergenic)。"""
    best_dist: Optional[int] = None
    best_label = "-"
    for gs, ge, gid, gname in gff_genes.get(chrom, []):
        label = gname or gid or "-"
        if gs <= pos <= ge:
            return label, "GeneBody"
        d = min(abs(pos - gs), abs(pos - ge))
        if d <= 5000 and (best_dist is None or d < best_dist):
            best_dist = d
            best_label = label
    if best_dist is not None:
        return best_label, f"Near({best_dist}bp)"
    return "-", "Intergenic"


def _parse_cigar(cigar: str) -> tuple[int, list[tuple[int, str]]]:
    ops = [(int(n), op) for n, op in _CIGAR_RE.findall(cigar)]
    ref_len = sum(n for n, op in ops if op in ("M", "D", "N", "=", "X"))
    return ref_len, ops


def _wsl_conda_path_preamble(conda_env: str = "mutmap") -> list[str]:
    """Build bash PATH / Conda initialization lines for WSL2 and macOS/Linux."""
    return [
        "export LC_ALL=C",
        f"CONDA_ENV={shlex.quote(conda_env or 'mutmap')}",
        'for d in "/opt/homebrew/bin" "/usr/local/bin"; do',
        '  if [ -d "$d" ] && [[ ":$PATH:" != *":$d:"* ]]; then export PATH="$d:$PATH"; fi',
        "done",
        'for root in "$HOME/miniforge3" "$HOME/miniconda3" "$HOME/mambaforge" "$HOME/anaconda3" "/root/miniforge3" "/opt/conda" "/opt/homebrew/Caskroom/miniforge/base"; do',
        '  if [ -d "$root/envs/$CONDA_ENV/bin" ] && [[ ":$PATH:" != *":$root/envs/$CONDA_ENV/bin:"* ]]; then export PATH="$root/envs/$CONDA_ENV/bin:$PATH"; fi',
        '  if [ -d "$root/bin" ] && [[ ":$PATH:" != *":$root/bin:"* ]]; then export PATH="$root/bin:$PATH"; fi',
        "done",
        'if ! command -v samtools >/dev/null 2>&1; then',
        '  for root in "$HOME/miniforge3" "$HOME/miniconda3" "$HOME/mambaforge" "$HOME/anaconda3" "/root/miniforge3" "/opt/conda" "/opt/homebrew/Caskroom/miniforge/base"; do',
        '    if [ -f "$root/etc/profile.d/conda.sh" ]; then',
        '      source "$root/etc/profile.d/conda.sh" >/dev/null 2>&1 || true',
        '      if conda activate "$CONDA_ENV" >/dev/null 2>&1; then break; fi',
        "    fi",
        "  done",
        "fi",
    ]


def _iter_sam_records(
    path: str,
    region: Optional[str] = None,
    regions: Optional[list[str]] = None,
    wsl_distro: Optional[str] = None,
    conda_env: str = "mutmap",
) -> list[dict[str, Any]]:
    """读取 SAM/SAM.GZ 或通过 WSL2/本机 samtools 读取 BAM（保留补充比对以捕获嵌合断点）。"""
    records: list[dict[str, Any]] = []
    low = path.lower()

    def _parse_lines(fh) -> None:
        for raw in fh:
            if not raw or raw.startswith("@"):
                continue
            parts = raw.rstrip("\r\n").split("\t")
            if len(parts) < 11:
                continue
            qname, flag_s, rname, pos_s, mapq_s, cigar, rnext, pnext_s, tlen_s, seq = parts[:10]
            if rname == "*" or cigar == "*":
                continue
            try:
                flag = int(flag_s)
                pos = int(pos_s)
                mapq = int(mapq_s)
                pnext = int(pnext_s)
                tlen = int(tlen_s)
            except ValueError:
                continue
            if flag & 0x704:  # unmapped | secondary | QC-fail | PCR/optical duplicate
                continue
            ref_len, ops = _parse_cigar(cigar)
            sa_tag = ""
            for tag in parts[11:]:
                if tag.startswith("SA:Z:"):
                    sa_tag = tag[5:]
                    break
            records.append(
                {
                    "qname": qname,
                    "flag": flag,
                    "rname": rname,
                    "pos": pos,
                    "end": pos + max(1, ref_len) - 1,
                    "mapq": mapq,
                    "cigar": cigar,
                    "ops": ops,
                    "rnext": rname if rnext == "=" else rnext,
                    "pnext": pnext,
                    "tlen": tlen,
                    "seq": seq,
                    "sa": sa_tag,
                }
            )

    if low.endswith(".sam") or low.endswith(".sam.gz"):
        with open_text_auto(path, "rt") as fh:
            _parse_lines(fh)
        return records

    if low.endswith(".bam"):
        abs_bam = os.path.abspath(path)
        has_bai = any(
            os.path.isfile(cand)
            for cand in (abs_bam + ".bai", abs_bam + ".csi", os.path.splitext(abs_bam)[0] + ".bai")
        )
        reg_list: list[str] = []
        if region:
            reg_list = [region]
        elif regions and has_bai:
            seen_r: set[str] = set()
            for r_item in regions:
                if r_item and r_item not in seen_r:
                    seen_r.add(r_item)
                    reg_list.append(r_item)
                    if len(reg_list) >= 200:
                        break

        def _stream_samtools_view(
            cmd: list[str],
            *,
            stdin_bytes: Optional[bytes] = None,
            timeout_sec: float = 1800.0,
            creationflags: int = 0,
        ) -> tuple[int, str]:
            """流式读取 samtools view 输出并喂给 _parse_lines，避免大 BAM 解压成数十 GB SAM 撑爆内存。"""
            err_chunks: list[bytes] = []
            err_limit = 65536
            err_len = 0
            timed_out = False

            popen_kw: dict[str, Any] = {
                "stdin": subprocess.PIPE if stdin_bytes is not None else subprocess.DEVNULL,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
            }
            if creationflags:
                popen_kw["creationflags"] = creationflags

            proc = subprocess.Popen(cmd, **popen_kw)

            def _drain_stderr() -> None:
                nonlocal err_len
                if proc.stderr is None:
                    return
                try:
                    while True:
                        blk = proc.stderr.read(4096)
                        if not blk:
                            break
                        if err_len < err_limit:
                            keep = blk[: err_limit - err_len]
                            err_chunks.append(keep)
                            err_len += len(keep)
                except OSError:
                    pass

            def _feed_stdin() -> None:
                if proc.stdin is None or stdin_bytes is None:
                    return
                try:
                    proc.stdin.write(stdin_bytes)
                    proc.stdin.close()
                except OSError:
                    pass

            def _on_timeout() -> None:
                nonlocal timed_out
                timed_out = True
                try:
                    proc.kill()
                except OSError:
                    pass

            t_err = threading.Thread(target=_drain_stderr, daemon=True)
            t_err.start()
            t_in = None
            if stdin_bytes is not None:
                t_in = threading.Thread(target=_feed_stdin, daemon=True)
                t_in.start()
            timer = threading.Timer(timeout_sec, _on_timeout)
            timer.daemon = True
            timer.start()
            try:
                if proc.stdout is not None:
                    text_stream = io.TextIOWrapper(proc.stdout, encoding="utf-8", errors="replace")
                    try:
                        _parse_lines(text_stream)
                    finally:
                        try:
                            text_stream.close()
                        except OSError:
                            pass
                rc = proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                timed_out = True
                try:
                    proc.kill()
                except OSError:
                    pass
                rc = proc.wait()
            finally:
                timer.cancel()
                t_err.join(timeout=5)
                if t_in is not None:
                    t_in.join(timeout=5)
            err_txt = b"".join(err_chunks).decode("utf-8", errors="replace").strip()
            if timed_out:
                raise RuntimeError(f"读取 BAM 超时（超过 {int(timeout_sec)} 秒），已中止进程以防挂死。")
            return rc, err_txt

        if sys.platform != "win32":
            from app.upstream_pipeline import _build_posix_tool_search_path

            samtools_bin = shutil.which("samtools", path=_build_posix_tool_search_path(conda_env))
            if not samtools_bin:
                raise RuntimeError(
                    "读取 BAM 失败：本机未检测到 samtools。请先运行「安装上游生信工具_macOS.command」（或通过 conda/brew 安装 samtools），或改用 .sam / .sam.gz 文件。"
                )
            rc, err = _stream_samtools_view([samtools_bin, "view", "-F", "768", abs_bam, *reg_list])
            if rc != 0:
                if reg_list and "unknown reference name" in err.lower():
                    hdr = subprocess.run(
                        [samtools_bin, "view", "-H", abs_bam],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        timeout=60,
                    )
                    if hdr.returncode == 0:
                        sq_names = set()
                        for ln in hdr.stdout.decode("utf-8", errors="replace").splitlines():
                            if ln.startswith("@SQ\t"):
                                for tok in ln.split("\t")[1:]:
                                    if tok.startswith("SN:"):
                                        sq_names.add(tok[3:])
                                        break
                        filt_regs = [r for r in reg_list if r.split(":", 1)[0] in sq_names]
                        if not filt_regs:
                            return records
                        records.clear()
                        rc2, err2 = _stream_samtools_view([samtools_bin, "view", "-F", "768", abs_bam, *filt_regs])
                        if rc2 == 0:
                            return records
                        err = err2
                raise RuntimeError(f"本机 samtools 读取 BAM 失败：{err}")
            return records

        from app.upstream_pipeline import detect_upstream_env, win_to_wsl_path
        from app.wsl_transport import bash_command, bash_input

        distro = (wsl_distro or "").strip()
        if not distro:
            try:
                distro = str(detect_upstream_env(conda_env=conda_env).get("default_distro") or "").strip()
            except Exception:
                distro = ""

        wsl_bam = win_to_wsl_path(abs_bam)
        script_lines = [
            "set -euo pipefail",
            *_wsl_conda_path_preamble(conda_env),
            'command -v samtools >/dev/null 2>&1 || { echo "samtools not found in WSL2 PATH (env=$CONDA_ENV)" >&2; exit 127; }',
            f"BAM_PATH={shlex.quote(wsl_bam)}",
        ]
        if reg_list:
            regs_q = " ".join(shlex.quote(r) for r in reg_list)
            script_lines.extend([
                'SQ_LIST=$(samtools view -H "$BAM_PATH" | awk -F\'\\t\' \'/^@SQ/{for(i=2;i<=NF;i++) if($i~/^SN:/){print substr($i,4); break}}\')',
                "VALID_REGS=()",
                f"for r in {regs_q}; do",
                '  ctg="${r%%:*}"',
                '  if printf \'%s\\n\' "$SQ_LIST" | grep -Fxq -- "$ctg"; then',
                '    VALID_REGS+=("$r")',
                "  fi",
                "done",
                'if [ "${#VALID_REGS[@]}" -eq 0 ]; then exit 0; fi',
                'samtools view -F 768 "$BAM_PATH" "${VALID_REGS[@]}"',
            ])
        else:
            script_lines.append('samtools view -F 768 "$BAM_PATH"')

        rc, err = _stream_samtools_view(
            bash_command(distro),
            stdin_bytes=bash_input("\n".join(script_lines) + "\n"),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if rc != 0:
            raise RuntimeError(f"读取 BAM 失败（请确认 WSL2 已安装 samtools）：{err}")
        return records

    raise ValueError(f"不支持的比对文件格式（仅支持 .bam / .sam / .sam.gz）：{path}")


def pair_transgene_fastq_files(paths: list[str]) -> dict[str, Any]:
    """将用户多选的 FASTQ / BAM / SAM 路径自动配对成株系条目（兼容 Illumina _R1_001、_1.clean、_val_1 等标准命名）。"""
    from app.express_helper import pair_fastq_files
    from app.upstream_pipeline import _extract_clean_sample_token

    items: list[dict[str, str]] = []
    fastq_paths: list[str] = []

    for raw_p in paths:
        p = str(raw_p or "").strip()
        if not p:
            continue
        bname = os.path.basename(p)
        low = bname.lower()
        if low.endswith((".bam", ".sam", ".sam.gz")):
            stem = re.sub(r"\.(sorted\.)?(bam|sam)(\.gz)?$", "", bname, flags=re.IGNORECASE)
            items.append({"name": stem or "Line", "path": p, "fastq_r1": "", "fastq_r2": ""})
        elif low.endswith((".fastq", ".fq", ".fastq.gz", ".fq.gz", ".fastq.bgz", ".fq.bgz")):
            fastq_paths.append(p)

    paired_list, unpaired = pair_fastq_files(fastq_paths)
    for grp in paired_list:
        r1 = str(grp.get("r1") or "")
        r2 = str(grp.get("r2") or "")
        if r1 and r2:
            clean_name = _extract_clean_sample_token(r1) or str(grp.get("sample") or "Line")
            items.append({"name": clean_name, "path": "", "fastq_r1": r1, "fastq_r2": r2})
        else:
            if r1:
                unpaired.append(r1)
            if r2:
                unpaired.append(r2)

    return {"samples": items, "unpaired_fastq": unpaired}


def select_deduped_builtin_seqs(
    vec_seqs: dict[str, str],
    builtin_seqs: dict[str, str],
    vector_annotations: Optional[list[dict[str, Any]]] = None,
    min_cov_pct: float = 50.0,
) -> tuple[dict[str, str], list[str]]:
    """从内置元件库中剔除已包含在自定义载体内的重复元件，避免比对时 reads 分流稀释深度。"""
    if not builtin_seqs:
        return {}, []
    if not vec_seqs:
        return dict(builtin_seqs), []

    anns = vector_annotations if vector_annotations is not None else annotate_custom_vector_seqs(vec_seqs)
    dup_ids: set[str] = set()
    for ann in anns or []:
        eid = str(ann.get("element_id") or "").strip()
        try:
            cov_pct = float(ann.get("coverage_of_element_pct") or 0.0)
        except (TypeError, ValueError):
            cov_pct = 0.0
        if eid and cov_pct >= min_cov_pct:
            dup_ids.add(eid)

    kept: dict[str, str] = {}
    skipped: list[str] = []
    for eid, seq in builtin_seqs.items():
        if eid in vec_seqs or eid in dup_ids:
            skipped.append(eid)
        else:
            kept[eid] = seq
    return kept, skipped


def _merge_custom_elements_into_vec_seqs(
    vec_seqs: dict[str, str],
    custom_elements: Optional[list[dict[str, Any]]],
) -> tuple[list[str], dict[str, str]]:
    """将用户手动添加的自定义序列单元清洗并合并到 vec_seqs 字典中。"""
    merged = dict(vec_seqs or {})
    added_order: list[str] = []
    for idx, item in enumerate(custom_elements or [], start=1):
        if not isinstance(item, dict):
            continue
        raw_name = str(item.get("name") or f"CustomSeq_{idx}").strip()
        raw_lines = [ln.strip() for ln in str(item.get("sequence") or "").splitlines() if ln.strip() and not ln.lstrip().startswith(">")]
        seq = re.sub(r"[^ACGTN]", "", "".join(raw_lines).upper())
        if not seq:
            continue
        base_id = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_name).strip("_") or f"CustomSeq_{idx}"
        cid = base_id
        suffix = 2
        while cid in merged:
            cid = f"{base_id}_{suffix}"
            suffix += 1
        merged[cid] = seq
        added_order.append(cid)
    return added_order, merged


def _prepare_combined_ref_fasta(
    ref_path: str,
    vector_fasta_path: Optional[str],
    work_dir: str,
    *,
    use_builtin_tdna_panel: bool = True,
    circular_pad_bp: int = 500,
    custom_elements: Optional[list[dict[str, Any]]] = None,
    exclude_host_endogenous: bool = True,
    excluded_builtin_ids: Optional[set[str]] = None,
    host_endogenous_ratio: float = 0.50,
) -> str:
    """将宿主参考基因组 + 环状补尾自定义载体/自定义序列 + 去重并剔除当前宿主内源元件后的内置转基因元件库合并为单一 FASTA。"""
    os.makedirs(work_dir, exist_ok=True)
    vec_p = (vector_fasta_path or "").strip()
    has_vec_file = bool(vec_p and os.path.isfile(vec_p))
    builtin_seqs = get_builtin_transgene_seqs() if use_builtin_tdna_panel else {}

    v_order: list[str] = []
    v_seqs: dict[str, str] = {}
    if has_vec_file:
        v_order, v_seqs = _read_vector_seqs(vec_p)
    custom_order, v_seqs = _merge_custom_elements_into_vec_seqs(v_seqs, custom_elements)
    v_order.extend(custom_order)
    has_vec = bool(v_order)
    if not has_vec and not builtin_seqs:
        return os.path.abspath(ref_path)
    dedup_builtin, _ = select_deduped_builtin_seqs(v_seqs, builtin_seqs)
    if excluded_builtin_ids is not None:
        dedup_builtin = {k: v for k, v in dedup_builtin.items() if k not in excluded_builtin_ids}
    elif exclude_host_endogenous and dedup_builtin and ref_path and os.path.isfile(ref_path):
        dedup_builtin, _, _ = filter_host_endogenous_builtin_seqs(
            ref_path,
            dedup_builtin,
            exclude_ratio=host_endogenous_ratio,
        )

    combined = os.path.join(work_dir, "combined_ref_vector.fa")
    tmp_combined = combined + ".tmp"
    seen_contigs: set[str] = set()
    with open(tmp_combined, "w", encoding="utf-8", newline="\n") as fout:
        with open_text_auto(ref_path, "rt") as fin:
            for raw in fin:
                line = raw.rstrip("\r\n")
                if line.startswith(">"):
                    cid = line[1:].strip().split()[0] if line[1:].strip() else ""
                    if cid:
                        seen_contigs.add(cid)
                fout.write(line + "\n")
        if has_vec:
            for vcid in v_order:
                if vcid in seen_contigs:
                    continue
                seen_contigs.add(vcid)
                vseq = v_seqs[vcid]
                if circular_pad_bp > 0 and len(vseq) >= 1000:
                    pad_len = min(int(circular_pad_bp), len(vseq) // 4)
                    vseq = vseq + vseq[:pad_len]
                fout.write(f">{vcid}\n")
                for i in range(0, len(vseq), 80):
                    fout.write(vseq[i : i + 80] + "\n")
        for eid, eseq in dedup_builtin.items():
            if eid in seen_contigs:
                continue
            seen_contigs.add(eid)
            fout.write(f">{eid}\n")
            for i in range(0, len(eseq), 80):
                fout.write(eseq[i : i + 80] + "\n")

    if os.path.isfile(combined) and os.path.getsize(combined) == os.path.getsize(tmp_combined):
        try:
            same = True
            with open(combined, "rb") as f1, open(tmp_combined, "rb") as f2:
                while True:
                    c1 = f1.read(1024 * 1024)
                    c2 = f2.read(1024 * 1024)
                    if c1 != c2:
                        same = False
                        break
                    if not c1:
                        break
            if same:
                os.remove(tmp_combined)
                return combined
        except OSError:
            pass
    os.replace(tmp_combined, combined)
    return combined


def build_transgene_alignment_script(
    *,
    combined_ref_wsl: str,
    work_dir_wsl: str,
    sample_jobs: list[dict[str, str]],
    data_type: str = "clean",
    conda_env: str = "mutmap",
    threads: int = 0,
    dedup_pcr: bool = True,
) -> str:
    """生成 SeqFree 3.0 转基因双端 FASTQ 合并载体比对的 WSL2/macOS bash 脚本（保留跨界与分裂读段）。"""
    dtype = "raw" if str(data_type or "").strip().lower() == "raw" else "clean"
    req_threads = max(0, int(threads or 0))
    lines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        *_wsl_conda_path_preamble(conda_env),
        "",
        f"COMBINED_REF={shlex.quote(combined_ref_wsl)}",
        f"WORK_DIR={shlex.quote(work_dir_wsl)}",
        f"DATA_TYPE={shlex.quote(dtype)}",
        f"REQ_THREADS={req_threads}",
        "",
        "REF_CHECK_MB=0",
        'if [ -f "$COMBINED_REF" ]; then',
        '    if [ "$(uname -s 2>/dev/null || echo Linux)" = "Darwin" ]; then',
        '        REF_CHECK_MB=$(stat -Lf "%z" "$COMBINED_REF" 2>/dev/null || wc -c <"$COMBINED_REF")',
        "    else",
        '        REF_CHECK_MB=$(stat -Lc "%s" "$COMBINED_REF" 2>/dev/null || wc -c <"$COMBINED_REF")',
        "    fi",
        "    REF_CHECK_MB=$((REF_CHECK_MB/1048576 + 1))",
        "fi",
        "",
        'ALIGNER=""',
        'if (( REF_CHECK_MB >= 1000 )) && command -v bwa >/dev/null 2>&1; then',
        '    ALIGNER="bwa"',
        'elif command -v minibwa >/dev/null 2>&1; then',
        '    ALIGNER="minibwa"',
        'elif command -v bwa >/dev/null 2>&1; then',
        '    ALIGNER="bwa"',
        'elif command -v bwa-mem2 >/dev/null 2>&1; then',
        '    ALIGNER="bwa-mem2"',
        "fi",
        'if [ -z "$ALIGNER" ]; then',
        '    echo "[ERROR] 未检测到 minibwa / bwa / bwa-mem2，请先配置本机或 WSL2 生信环境。" >&2',
        "    exit 1",
        "fi",
        'command -v samtools >/dev/null 2>&1 || { echo "[ERROR] 缺少 samtools。" >&2; exit 1; }',
        "HAS_MARKDUP=false",
        f"ENABLE_MARKDUP={'true' if dedup_pcr else 'false'}",
        'if [ "$ENABLE_MARKDUP" = true ] && samtools fixmate --help >/dev/null 2>&1 && samtools markdup --help >/dev/null 2>&1; then',
        "    HAS_MARKDUP=true",
        "fi",
    ]
    if dtype == "raw":
        lines.append('command -v fastp >/dev/null 2>&1 || { echo "[ERROR] Raw FASTQ 模式缺少 fastp。" >&2; exit 1; }')
    lines.extend([
        "",
        "IS_WSL=false",
        'if grep -qiE \'microsoft|wsl\' /proc/version /proc/sys/kernel/osrelease 2>/dev/null; then',
        "    IS_WSL=true",
        "fi",
        "IS_DARWIN=false",
        'if [ "$(uname -s 2>/dev/null || echo Linux)" = "Darwin" ]; then IS_DARWIN=true; fi',
        "",
        "available_mb() {",
        "    local mb max current cache spare",
        '    if [ "$IS_DARWIN" = true ]; then',
        "        local ps free_pg tot_b",
        '        ps=$(vm_stat 2>/dev/null | awk \'/page size of/ {for(i=1;i<=NF;i++) if($i~/^[0-9]+$/) print $i; exit}\')',
        "        ps=${ps:-4096}",
        '        free_pg=$(vm_stat 2>/dev/null | awk -F: \'/^Pages (free|inactive|speculative|purgeable):/ {gsub(/[^0-9]/,"",$2); s+=$2} END{print s+0}\')',
        '        if [[ "$free_pg" =~ ^[0-9]+$ ]] && (( free_pg > 0 )); then',
        "            mb=$(( free_pg * ps / 1048576 ))",
        "        else",
        "            tot_b=$(sysctl -n hw.memsize 2>/dev/null || echo 0)",
        "            mb=$(( tot_b > 0 ? tot_b / 2 / 1048576 : 4096 ))",
        "        fi",
        '        echo "$(( mb > 0 ? mb : 2048 ))"',
        "        return",
        "    fi",
        '    mb=$(awk \'/^MemAvailable:/ {print int($2/1024)}\' /proc/meminfo 2>/dev/null || true)',
        '    if ! [[ "$mb" =~ ^[0-9]+$ ]]; then mb=2048; fi',
        "    if [ -r /sys/fs/cgroup/memory.max ] && [ -r /sys/fs/cgroup/memory.current ]; then",
        "        max=$(< /sys/fs/cgroup/memory.max)",
        '        if [[ "$max" =~ ^[0-9]+$ ]]; then',
        "            current=$(< /sys/fs/cgroup/memory.current)",
        '            cache=$(awk \'/^inactive_file / {print $2}\' /sys/fs/cgroup/memory.stat 2>/dev/null || echo 0)',
        "            spare=$(( (max - current + cache) / 1048576 ))",
        "            if (( spare < mb )); then mb=$spare; fi",
        "        fi",
        "    fi",
        '    echo "$(( mb > 0 ? mb : 2048 ))"',
        "}",
        "AVAIL_RAM_MB=$(available_mb)",
        "",
        "CPU=$(nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 2)",
        "if [ -r /sys/fs/cgroup/cpu.max ]; then",
        "    read -r quota period < /sys/fs/cgroup/cpu.max || true",
        '    if [[ "${quota:-}" =~ ^[0-9]+$ ]] && [[ "${period:-}" =~ ^[0-9]+$ ]] && (( period > 0 )); then',
        "        cap=$(( (quota + period - 1) / period ))",
        "        if (( cap > 0 && cap < CPU )); then CPU=$cap; fi",
        "    fi",
        "fi",
        'if (( REQ_THREADS > 0 && REQ_THREADS < CPU )); then CPU=$REQ_THREADS; fi',
        'if (( CPU < 1 )); then CPU=1; fi',
        "INDEX_T=$CPU",
        "BUDGET=$CPU",
        'if [ "$IS_WSL" = true ] && (( REQ_THREADS == 0 )) && (( CPU >= 6 )); then',
        "    INDEX_T=$((CPU - 2))",
        "    BUDGET=$((CPU - 2))",
        "fi",
        "VIEW_T=$(( BUDGET >= 8 ? 2 : 1 ))",
        "SORT_T=$(( BUDGET >= 12 ? 3 : (BUDGET >= 6 ? 2 : 1) ))",
        "MAP_T=$(( BUDGET - VIEW_T ))",
        "if (( MAP_T < 1 )); then MAP_T=1; fi",
        "",
        'case "$ALIGNER" in',
        "    minibwa) RESERVE_MB=$((1700 + REF_CHECK_MB * 3)) ;;",
        "    bwa-mem2) RESERVE_MB=$((2250 + REF_CHECK_MB * 5)) ;;",
        "    *) RESERVE_MB=$((1500 + REF_CHECK_MB * 25 / 10)) ;;",
        "esac",
        f"TG_IS_RAW={'true' if dtype == 'raw' else 'false'}",
        'if [ "$TG_IS_RAW" = true ]; then RESERVE_MB=$((RESERVE_MB + 1200)); fi',
        "REMAIN_MB=$(( AVAIL_RAM_MB - 768 - RESERVE_MB ))",
        "while (( SORT_T > 1 && REMAIN_MB < SORT_T * 320 )); do SORT_T=$((SORT_T - 1)); done",
        "SAFE_SORT_MB=$(( REMAIN_MB * 70 / 100 / SORT_T ))",
        "MAX_SORT_MB=1024",
        'if [ "$IS_WSL" = true ]; then MAX_SORT_MB=512; fi',
        "if (( SAFE_SORT_MB > MAX_SORT_MB )); then SAFE_SORT_MB=$MAX_SORT_MB; fi",
        "if (( SAFE_SORT_MB < 64 )); then SAFE_SORT_MB=64; fi",
        'SAFE_SORT_MEM="${SAFE_SORT_MB}M"',
        "TG_STREAM=false",
        "FASTP_T=1",
        'if [ "$TG_IS_RAW" = true ]; then',
        "    if (( REMAIN_MB >= 256 )); then",
        "        TG_STREAM=true",
        "        FASTP_T=$(( MAP_T >= 8 ? 4 : (MAP_T >= 4 ? 2 : 1) ))",
        "    else",
        "        FASTP_T=$(( BUDGET < 8 ? BUDGET : 8 ))",
        "    fi",
        "fi",
        "",
        'mkdir -p "$WORK_DIR/bam" "$WORK_DIR/qc" "$WORK_DIR/tmp"',
        'if [ "$TG_IS_RAW" = true ] && [ "$TG_STREAM" != true ]; then mkdir -p "$WORK_DIR/clean_fastq"; fi',
        'FAST_SORT_TMP=""',
        "cleanup_tg_tmp() {",
        '    rm -f -- "$WORK_DIR/clean_fastq"/*.partial.gz 2>/dev/null || true',
        '    if [ -d "$WORK_DIR/clean_fastq" ]; then',
        '        rmdir -- "$WORK_DIR/clean_fastq" 2>/dev/null || true',
        "    fi",
        '    if [ -n "${FAST_SORT_TMP:-}" ] && [ -d "$FAST_SORT_TMP" ]; then',
        '        rm -rf -- "$FAST_SORT_TMP" 2>/dev/null || true',
        "    fi",
        "}",
        "trap cleanup_tg_tmp EXIT",
        "dump_tg_err() {",
        "    local rc=$1",
        '    echo "[ERROR] 转基因比对脚本异常退出（exit=${rc}, line=${BASH_LINENO[0]:-?}）" >&2',
        '    df -h "$WORK_DIR" /tmp >&2 || true',
        '    if [ "$IS_DARWIN" != true ] && command -v free >/dev/null 2>&1; then free -h >&2 || true; fi',
        '    exit "$rc"',
        "}",
        "set -E",
        'trap \'rc=$?; if (( BASH_SUBSHELL == 0 )); then dump_tg_err "$rc"; fi\' ERR',
        "",
        'SORT_TMP="$WORK_DIR/tmp"',
        'if [ "$IS_WSL" = true ] && [[ "$WORK_DIR" == /mnt/* ]] && [ -w /tmp ]; then',
        '    tmp_free_mb=$(df -Pk /tmp 2>/dev/null | awk \'NR==2 {print int($4/1024)}\' || echo 0)',
        '    if [[ "$tmp_free_mb" =~ ^[0-9]+$ ]] && (( tmp_free_mb >= 4096 )); then',
        "        if FAST_SORT_TMP=$(mktemp -d /tmp/seqfree-tg-sort.XXXXXXXX 2>/dev/null); then",
        '            SORT_TMP="$FAST_SORT_TMP"',
        "        fi",
        "    fi",
        "fi",
        'echo "[tg_align] 调度：比对器=${ALIGNER} · 映射 ${MAP_T} 线程 · 排序 ${SORT_T}×${SAFE_SORT_MEM} · fastp 流式 ${TG_STREAM} · 可用内存 ${AVAIL_RAM_MB} MiB · 排序临时目录 ${SORT_TMP}"',
        "",
        'if [ ! -f "${COMBINED_REF}.fai" ]; then',
        '    samtools faidx "$COMBINED_REF"',
        "fi",
        'if [ "$ALIGNER" = "bwa-mem2" ]; then',
        '    if [ ! -f "${COMBINED_REF}.bwt.2bit.64" ]; then',
        '        echo "@@TG_ALIGN:INDEX@@ 正在建立参考+载体 bwa-mem2 索引..."',
        '        bwa-mem2 index "$COMBINED_REF"',
        "    fi",
        'elif [ "$ALIGNER" = "minibwa" ]; then',
        '    if [ ! -f "${COMBINED_REF}.l2b" ] || [ ! -f "${COMBINED_REF}.mbw" ]; then',
        '        echo "@@TG_ALIGN:INDEX@@ 正在建立参考+载体 minibwa 索引..."',
        '        IDX_CMD=(minibwa index -t "$INDEX_T")',
        "        idx_help=$(minibwa index --help 2>&1 || true)",
        '        if (( REF_CHECK_MB * 19 + 768 > AVAIL_RAM_MB )) && printf \'%s\\n\' "$idx_help" | grep -Eq \' -l +low-memory\'; then',
        "            IDX_CMD+=(-l)",
        '            echo "[tg_align] 可用内存较少，使用 minibwa 低内存建索引。"',
        "        fi",
        '        "${IDX_CMD[@]}" "$COMBINED_REF"',
        "    fi",
        "else",
        '    if [ ! -f "${COMBINED_REF}.bwt" ] && [ ! -f "${COMBINED_REF}.amb" ]; then',
        '        echo "@@TG_ALIGN:INDEX@@ 正在建立参考+载体 ${ALIGNER} 索引..."',
        '        "$ALIGNER" index "$COMBINED_REF"',
        "    fi",
        "fi",
        "",
    ])

    for sj in sample_jobs:
        key = sj["key"]
        name = sj["name"]
        r1 = sj["r1_wsl"]
        r2 = sj["r2_wsl"]
        out_bam = sj["out_bam_wsl"]
        r1_q = shlex.quote(r1)
        r2_q = shlex.quote(r2)
        bam_q = shlex.quote(out_bam)
        step_lines = [
            f'echo "@@TG_ALIGN:{key}@@ 正在比对 {name} (${{ALIGNER}})..."',
            f"IN_R1={r1_q}",
            f"IN_R2={r2_q}",
        ]
        out_tmp_q = shlex.quote(out_bam + ".tmp")
        if dtype == "raw":
            step_lines.extend([
                f'CLEAN_R1="$WORK_DIR/clean_fastq/{key}_R1.clean.fq.gz"',
                f'CLEAN_R2="$WORK_DIR/clean_fastq/{key}_R2.clean.fq.gz"',
                'if [ "$TG_STREAM" != true ]; then',
                '  mkdir -p "$WORK_DIR/clean_fastq"',
                f'  echo "[tg_align] {name} 内存余量有限，采用分步 fastp 质控（比对完成后自动清理中间 FASTQ）"',
                f'  fastp -z 1 -i "$IN_R1" -I "$IN_R2" -o "$CLEAN_R1.partial.gz" -O "$CLEAN_R2.partial.gz" -w "$FASTP_T" -j "$WORK_DIR/qc/{key}.fastp.json" -h "$WORK_DIR/qc/{key}.fastp.html"',
                '  mv -f "$CLEAN_R1.partial.gz" "$CLEAN_R1"',
                '  mv -f "$CLEAN_R2.partial.gz" "$CLEAN_R2"',
                '  IN_R1="$CLEAN_R1"',
                '  IN_R2="$CLEAN_R2"',
                "else",
                f'  echo "[tg_align] {name} 启用 fastp 流式直连比对（不写中间 Clean FASTQ）"',
                "fi",
                'if [ "$TG_STREAM" = true ]; then',
                '  if [ "$HAS_MARKDUP" = true ]; then',
                '    if [ "$ALIGNER" = "minibwa" ]; then',
                f'      fastp -i "$IN_R1" -I "$IN_R2" --stdout -w "$FASTP_T" -j "$WORK_DIR/qc/{key}.fastp.json" -h "$WORK_DIR/qc/{key}.fastp.html" \\',
                '        | minibwa map -t "$MAP_T" "$COMBINED_REF" - \\',
                '        | samtools view -u -F 768 -@ "$VIEW_T" - \\',
                '        | samtools fixmate -m -u -@ "$VIEW_T" - - \\',
                f'        | samtools sort -u -@ "$SORT_T" -m "$SAFE_SORT_MEM" -T "$SORT_TMP/{key}" - \\',
                f'        | samtools markdup -r -@ "$VIEW_T" -T "$SORT_TMP/{key}_md" - {out_tmp_q}',
                "    else",
                f'      fastp -i "$IN_R1" -I "$IN_R2" --stdout -w "$FASTP_T" -j "$WORK_DIR/qc/{key}.fastp.json" -h "$WORK_DIR/qc/{key}.fastp.html" \\',
                f'        | "$ALIGNER" mem -p -t "$MAP_T" -R "@RG\\tID:{key}\\tSM:{name}\\tPL:ILLUMINA" "$COMBINED_REF" - \\',
                '        | samtools view -u -F 768 -@ "$VIEW_T" - \\',
                '        | samtools fixmate -m -u -@ "$VIEW_T" - - \\',
                f'        | samtools sort -u -@ "$SORT_T" -m "$SAFE_SORT_MEM" -T "$SORT_TMP/{key}" - \\',
                f'        | samtools markdup -r -@ "$VIEW_T" -T "$SORT_TMP/{key}_md" - {out_tmp_q}',
                "    fi",
                "  else",
                '    if [ "$ALIGNER" = "minibwa" ]; then',
                f'      fastp -i "$IN_R1" -I "$IN_R2" --stdout -w "$FASTP_T" -j "$WORK_DIR/qc/{key}.fastp.json" -h "$WORK_DIR/qc/{key}.fastp.html" \\',
                '        | minibwa map -t "$MAP_T" "$COMBINED_REF" - \\',
                '        | samtools view -b -F 768 -@ "$VIEW_T" - \\',
                f'        | samtools sort -@ "$SORT_T" -m "$SAFE_SORT_MEM" -T "$SORT_TMP/{key}" -o {out_tmp_q} -',
                "    else",
                f'      fastp -i "$IN_R1" -I "$IN_R2" --stdout -w "$FASTP_T" -j "$WORK_DIR/qc/{key}.fastp.json" -h "$WORK_DIR/qc/{key}.fastp.html" \\',
                f'        | "$ALIGNER" mem -p -t "$MAP_T" -R "@RG\\tID:{key}\\tSM:{name}\\tPL:ILLUMINA" "$COMBINED_REF" - \\',
                '        | samtools view -b -F 768 -@ "$VIEW_T" - \\',
                f'        | samtools sort -@ "$SORT_T" -m "$SAFE_SORT_MEM" -T "$SORT_TMP/{key}" -o {out_tmp_q} -',
                "    fi",
                "  fi",
                "else",
                '  if [ "$HAS_MARKDUP" = true ]; then',
                '    if [ "$ALIGNER" = "minibwa" ]; then',
                '      minibwa map -t "$MAP_T" "$COMBINED_REF" "$IN_R1" "$IN_R2" \\',
                '        | samtools view -u -F 768 -@ "$VIEW_T" - \\',
                '        | samtools fixmate -m -u -@ "$VIEW_T" - - \\',
                f'        | samtools sort -u -@ "$SORT_T" -m "$SAFE_SORT_MEM" -T "$SORT_TMP/{key}" - \\',
                f'        | samtools markdup -r -@ "$VIEW_T" -T "$SORT_TMP/{key}_md" - {out_tmp_q}',
                "    else",
                f'      "$ALIGNER" mem -t "$MAP_T" -R "@RG\\tID:{key}\\tSM:{name}\\tPL:ILLUMINA" "$COMBINED_REF" "$IN_R1" "$IN_R2" \\',
                '        | samtools view -u -F 768 -@ "$VIEW_T" - \\',
                '        | samtools fixmate -m -u -@ "$VIEW_T" - - \\',
                f'        | samtools sort -u -@ "$SORT_T" -m "$SAFE_SORT_MEM" -T "$SORT_TMP/{key}" - \\',
                f'        | samtools markdup -r -@ "$VIEW_T" -T "$SORT_TMP/{key}_md" - {out_tmp_q}',
                "    fi",
                "  else",
                '    if [ "$ALIGNER" = "minibwa" ]; then',
                '      minibwa map -t "$MAP_T" "$COMBINED_REF" "$IN_R1" "$IN_R2" \\',
                '        | samtools view -b -F 768 -@ "$VIEW_T" - \\',
                f'        | samtools sort -@ "$SORT_T" -m "$SAFE_SORT_MEM" -T "$SORT_TMP/{key}" -o {out_tmp_q} -',
                "    else",
                f'      "$ALIGNER" mem -t "$MAP_T" -R "@RG\\tID:{key}\\tSM:{name}\\tPL:ILLUMINA" "$COMBINED_REF" "$IN_R1" "$IN_R2" \\',
                '        | samtools view -b -F 768 -@ "$VIEW_T" - \\',
                f'        | samtools sort -@ "$SORT_T" -m "$SAFE_SORT_MEM" -T "$SORT_TMP/{key}" -o {out_tmp_q} -',
                "    fi",
                "  fi",
                "fi",
                f"mv -f {out_tmp_q} {bam_q}",
                f'samtools index -@ "$SORT_T" {bam_q} || samtools index -c -@ "$SORT_T" {bam_q}',
                'rm -f -- "$CLEAN_R1" "$CLEAN_R2" "$CLEAN_R1.partial.gz" "$CLEAN_R2.partial.gz" 2>/dev/null || true',
                "",
            ])
        else:
            step_lines.extend([
                'if [ "$HAS_MARKDUP" = true ]; then',
                '  if [ "$ALIGNER" = "minibwa" ]; then',
                '    minibwa map -t "$MAP_T" "$COMBINED_REF" "$IN_R1" "$IN_R2" \\',
                '      | samtools view -u -F 768 -@ "$VIEW_T" - \\',
                '      | samtools fixmate -m -u -@ "$VIEW_T" - - \\',
                f'      | samtools sort -u -@ "$SORT_T" -m "$SAFE_SORT_MEM" -T "$SORT_TMP/{key}" - \\',
                f'      | samtools markdup -r -@ "$VIEW_T" -T "$SORT_TMP/{key}_md" - {out_tmp_q}',
                "  else",
                f'    "$ALIGNER" mem -t "$MAP_T" -R "@RG\\tID:{key}\\tSM:{name}\\tPL:ILLUMINA" "$COMBINED_REF" "$IN_R1" "$IN_R2" \\',
                '      | samtools view -u -F 768 -@ "$VIEW_T" - \\',
                '      | samtools fixmate -m -u -@ "$VIEW_T" - - \\',
                f'      | samtools sort -u -@ "$SORT_T" -m "$SAFE_SORT_MEM" -T "$SORT_TMP/{key}" - \\',
                f'      | samtools markdup -r -@ "$VIEW_T" -T "$SORT_TMP/{key}_md" - {out_tmp_q}',
                "  fi",
                "else",
                '  if [ "$ALIGNER" = "minibwa" ]; then',
                '    minibwa map -t "$MAP_T" "$COMBINED_REF" "$IN_R1" "$IN_R2" \\',
                '      | samtools view -b -F 768 -@ "$VIEW_T" - \\',
                f'      | samtools sort -@ "$SORT_T" -m "$SAFE_SORT_MEM" -T "$SORT_TMP/{key}" -o {out_tmp_q} -',
                "  else",
                f'    "$ALIGNER" mem -t "$MAP_T" -R "@RG\\tID:{key}\\tSM:{name}\\tPL:ILLUMINA" "$COMBINED_REF" "$IN_R1" "$IN_R2" \\',
                '      | samtools view -b -F 768 -@ "$VIEW_T" - \\',
                f'      | samtools sort -@ "$SORT_T" -m "$SAFE_SORT_MEM" -T "$SORT_TMP/{key}" -o {out_tmp_q} -',
                "  fi",
                "fi",
                f"mv -f {out_tmp_q} {bam_q}",
                f'samtools index -@ "$SORT_T" {bam_q} || samtools index -c -@ "$SORT_T" {bam_q}',
                "",
            ])
        lines.extend(step_lines)

    lines.append('echo "@@TG_ALIGN:DONE@@ 全部双端 FASTQ 合并载体比对完成"')
    return "\n".join(lines) + "\n"


def _align_transgene_fastq_batch(
    *,
    ref_path: str,
    vector_fasta_path: Optional[str],
    fastq_tasks: list[dict[str, str]],
    out_dir: str,
    job_id: str,
    data_type: str = "clean",
    wsl_distro: Optional[str] = None,
    conda_env: str = "mutmap",
    threads: int = 0,
    use_builtin_tdna_panel: bool = True,
    dedup_pcr: bool = True,
    custom_elements: Optional[list[dict[str, Any]]] = None,
    excluded_builtin_ids: Optional[set[str]] = None,
    work_drive: Optional[str] = None,
    stage_cb: Optional[Callable[[str, str], None]] = None,
) -> dict[str, str]:
    """在 WSL2 或本机 POSIX 环境中将待检株系（及可选 WT）双端 FASTQ 比对到参考+载体 FASTA（支持断点复用）。"""
    from app.upstream_pipeline import choose_upstream_work_dir, detect_upstream_env, win_to_wsl_path
    from app.wsl_transport import bash_command, bash_input

    is_win = sys.platform == "win32"
    env_info = detect_upstream_env(conda_env=conda_env)
    if not env_info.get("can_run_wsl"):
        if is_win:
            raise RuntimeError(
                "当前未检测到可用的 WSL2 生信环境（bwa/minibwa + samtools），无法直接比对双端 FASTQ；"
                "请先点击首页“一键配置 WSL2”，或改用已比对的 BAM/SAM 文件。"
            )
        raise RuntimeError(
            "当前未检测到本机生信工具链（bwa/minibwa + samtools），无法直接比对双端 FASTQ；"
            "请先双击目录中的「安装上游生信工具_macOS.command」，或改用已比对的 BAM/SAM 文件。"
        )
    distro = ((wsl_distro or "").strip() or (env_info.get("default_distro") or "")) if is_win else ""

    all_fq: list[str] = []
    for t in fastq_tasks:
        all_fq.extend([t["r1"], t["r2"]])
    default_work = os.path.join(out_dir, "transgene", "work")
    work_dir, work_notice = choose_upstream_work_dir(default_work, job_id=job_id or "transgene", hint_paths=all_fq, preferred_drive=work_drive)
    if work_notice:
        print(work_notice, flush=True)
    os.makedirs(work_dir, exist_ok=True)
    print(f"@@WORK_DIR:{work_dir}@@", flush=True)
    bam_dir = os.path.join(work_dir, "bam")
    os.makedirs(bam_dir, exist_ok=True)

    combined_ref = _prepare_combined_ref_fasta(
        ref_path,
        vector_fasta_path,
        work_dir,
        use_builtin_tdna_panel=use_builtin_tdna_panel,
        custom_elements=custom_elements,
        excluded_builtin_ids=excluded_builtin_ids,
    )
    combined_ref_wsl = win_to_wsl_path(os.path.abspath(combined_ref)) if is_win else os.path.abspath(combined_ref)
    work_dir_wsl = win_to_wsl_path(os.path.abspath(work_dir)) if is_win else os.path.abspath(work_dir)

    sample_jobs: list[dict[str, str]] = []
    win_bam_map: dict[str, str] = {}
    for t in fastq_tasks:
        key = t["key"]
        out_bam = os.path.join(bam_dir, f"{key}.sorted.bam")
        win_bam_map[key] = out_bam
        has_idx = any(
            os.path.isfile(idx_p) and os.path.getsize(idx_p) > 0
            for idx_p in (out_bam + ".bai", out_bam + ".csi")
        )
        if os.path.isfile(out_bam) and os.path.getsize(out_bam) > 1024 and has_idx:
            print(f"[断点复用] 已跳过已完成比对的 BAM：{out_bam}", flush=True)
            continue
        sample_jobs.append({
            "key": key,
            "name": t["name"],
            "r1_wsl": win_to_wsl_path(os.path.abspath(t["r1"])) if is_win else os.path.abspath(t["r1"]),
            "r2_wsl": win_to_wsl_path(os.path.abspath(t["r2"])) if is_win else os.path.abspath(t["r2"]),
            "out_bam_wsl": win_to_wsl_path(os.path.abspath(out_bam)) if is_win else os.path.abspath(out_bam),
        })

    if not sample_jobs:
        msg = f"[断点复用] 全部 {len(fastq_tasks)} 组双端 FASTQ 比对 BAM 已存在且含索引，直接复用进入下游检测。"
        print(msg, flush=True)
        if stage_cb:
            stage_cb("align", msg)
        return win_bam_map

    script = build_transgene_alignment_script(
        combined_ref_wsl=combined_ref_wsl,
        work_dir_wsl=work_dir_wsl,
        sample_jobs=sample_jobs,
        data_type=data_type,
        conda_env=conda_env,
        threads=threads,
        dedup_pcr=dedup_pcr,
    )
    script_copy = os.path.join(work_dir, "transgene_align.sh")
    with open(script_copy, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(script)

    if is_win:
        proc = subprocess.Popen(
            bash_command(distro),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    else:
        from app.runtime_helpers import _find_posix_bash
        proc = subprocess.Popen(
            [_find_posix_bash(), "--noprofile", "--norc", "-s", "--"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(bash_input(script))
    proc.stdin.close()

    tail_lines: list[str] = []
    for raw_b in proc.stdout:
        line = raw_b.decode("utf-8", errors="replace").rstrip("\r\n")
        if not line:
            continue
        tail_lines.append(line)
        if len(tail_lines) > 25:
            tail_lines.pop(0)
        if line.startswith("@@TG_ALIGN:"):
            msg = line.split("@@", 2)[-1].strip()
            if stage_cb and msg:
                stage_cb("align", msg)
            print(f"[tg_align] {msg}", flush=True)
        else:
            print(line, flush=True)
    rc = proc.wait()
    if rc != 0:
        diag = "\n".join(tail_lines[-8:])
        env_tag = "WSL2" if is_win else "本机生信环境"
        hint = ""
        if is_win:
            try:
                from app.runtime_helpers import _wsl_host_memory_hint
                hint = _wsl_host_memory_hint()
            except Exception:
                hint = ""
        msg = f"{env_tag} 双端 FASTQ 合并载体比对失败（exit={rc}）：\n{diag}"
        if hint:
            msg += f"\n{hint}"
        raise RuntimeError(msg)

    for key, bpath in win_bam_map.items():
        if not (os.path.isfile(bpath) and os.path.getsize(bpath) > 0):
            raise RuntimeError(f"比对未产出有效 BAM 文件：{bpath}")
    return win_bam_map


_REVCOMP_TRANS = str.maketrans("ACGTNacgtn", "TGCANtgcan")


def _revcomp_seq(seq: str) -> str:
    return (seq or "").upper().translate(_REVCOMP_TRANS)[::-1]


def compute_host_self_mask(
    ref_path: str,
    target_seqs: dict[str, str],
    *,
    k: int = 21,
    min_match_bp: int = 35,
    pad_bp: int = 100,
    host_stride: Optional[int] = None,
    cache_path: Optional[str] = None,
) -> tuple[dict[str, np.ndarray], list[dict[str, Any]]]:
    """扫描宿主参考基因组与外源载体/元件库的同源区段（如水稻 OsU3/OsU6a/OsREG2），向两侧外扩 pad_bp 自动屏蔽内源及跨界假阳性。"""
    clean_targets = {str(cid): str(seq or "").upper() for cid, seq in (target_seqs or {}).items() if len(seq or "") >= k}
    masks = {cid: np.zeros(len(seq), dtype=bool) for cid, seq in clean_targets.items()}
    if not clean_targets or not ref_path or not os.path.isfile(ref_path):
        return masks, []

    pad_len = max(0, int(pad_bp))
    try:
        st = os.stat(ref_path)
        ref_size = int(st.st_size)
        ref_mtime_ns = int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9)))
    except OSError:
        ref_size, ref_mtime_ns = 0, 0

    h = hashlib.sha1()
    for cid in sorted(clean_targets.keys()):
        s = clean_targets[cid]
        h.update(f"{cid}:{len(s)}:".encode("utf-8"))
        h.update(hashlib.sha1(s.encode("ascii", errors="ignore")).digest())
    target_sig = h.hexdigest()[:16]

    if cache_path and os.path.isfile(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as fh:
                cached = json.load(fh)
            if (
                isinstance(cached, dict)
                and cached.get("ref_size") == ref_size
                and cached.get("ref_mtime_ns") == ref_mtime_ns
                and cached.get("target_sig") == target_sig
                and cached.get("k") == k
                and cached.get("min_match_bp") == min_match_bp
                and cached.get("pad_bp", 0) == pad_len
            ):
                regions = cached.get("regions") or []
                for reg in regions:
                    cid = str(reg.get("contig") or "")
                    if cid in masks:
                        s0 = max(0, int(reg["start"]) - 1)
                        e0 = min(len(masks[cid]), int(reg["end"]))
                        if e0 > s0:
                            masks[cid][s0:e0] = True
                return masks, regions
        except Exception:
            pass

    if host_stride is None:
        if ref_size <= 2 * 1024 * 1024:
            stride = 1
        elif ref_size <= 500 * 1024 * 1024:
            stride = 20
        elif ref_size <= 1500 * 1024 * 1024:
            stride = 35
        else:
            stride = 50
    else:
        stride = max(1, int(host_stride))

    kmer_index: dict[str, list[tuple[str, int, str]]] = defaultdict(list)
    for cid, tseq in clean_targets.items():
        t_len = len(tseq)
        for pos in range(0, t_len - k + 1):
            km = tseq[pos : pos + k]
            if "N" in km:
                continue
            kmer_index[km].append((cid, pos, "+"))
            rc_km = _revcomp_seq(km)
            kmer_index[rc_km].append((cid, pos, "-"))

    if not kmer_index:
        return masks, []

    raw_hits: dict[str, list[tuple[int, int, str, int, int]]] = defaultdict(list)

    def _scan_chrom(chrom_name: str, seq_chunks: list[str]) -> None:
        if not chrom_name or not seq_chunks:
            return
        hseq = "".join(seq_chunks).upper()
        hlen = len(hseq)
        if hlen < k:
            return
        pos = 0
        limit = hlen - k + 1
        while pos < limit:
            km = hseq[pos : pos + k]
            hits = kmer_index.get(km)
            if not hits:
                pos += stride
                continue
            max_ext_right = pos + k
            for cid, t_start, strand in hits:
                tseq = clean_targets[cid]
                tlen = len(tseq)
                if strand == "+":
                    # 向前延伸
                    hl, tl = pos, t_start
                    while hl > 0 and tl > 0 and hseq[hl - 1] == tseq[tl - 1]:
                        hl -= 1
                        tl -= 1
                    # 向后延伸
                    hr, tr = pos + k, t_start + k
                    while hr < hlen and tr < tlen and hseq[hr] == tseq[tr]:
                        hr += 1
                        tr += 1
                    span_len = tr - tl
                    if span_len >= min_match_bp:
                        raw_hits[cid].append((tl, tr, chrom_name, hl + 1, hr))
                        if hr > max_ext_right:
                            max_ext_right = hr
                else:
                    # 负链匹配：hseq[pos:pos+k] == revcomp(tseq[t_start:t_start+k])
                    hl, tr = pos, t_start + k
                    while hl > 0 and tr < tlen and hseq[hl - 1] == _REVCOMP_TRANS_CHAR(tseq[tr]):
                        hl -= 1
                        tr += 1
                    hr, tl = pos + k, t_start
                    while hr < hlen and tl > 0 and hseq[hr] == _REVCOMP_TRANS_CHAR(tseq[tl - 1]):
                        hr += 1
                        tl -= 1
                    span_len = tr - tl
                    if span_len >= min_match_bp:
                        raw_hits[cid].append((tl, tr, chrom_name, hl + 1, hr))
                        if hr > max_ext_right:
                            max_ext_right = hr
            pos = max(pos + stride, max_ext_right)

    def _REVCOMP_TRANS_CHAR(ch: str) -> str:
        return {"A": "T", "T": "A", "C": "G", "G": "C"}.get(ch, "N")

    cur_chrom = ""
    buf: list[str] = []
    with open_text_auto(ref_path, "rt") as fh:
        for raw in fh:
            line = raw.strip()
            if not line:
                continue
            if line.startswith(">"):
                _scan_chrom(cur_chrom, buf)
                cur_chrom = line[1:].strip().split()[0] if line[1:].strip() else ""
                buf = []
            else:
                buf.append(line)
    _scan_chrom(cur_chrom, buf)

    regions: list[dict[str, Any]] = []
    for cid, ivs in raw_hits.items():
        seq_len = len(clean_targets[cid])
        ivs.sort()
        merged: list[list[Any]] = []
        for s0, e0, ch, hs1, he1 in ivs:
            ps0 = max(0, s0 - pad_len)
            pe0 = min(seq_len, e0 + pad_len)
            if not merged or ps0 > merged[-1][1] + 10:
                merged.append([ps0, pe0, ch, hs1, he1])
            else:
                if pe0 > merged[-1][1]:
                    merged[-1][1] = pe0
                if ch == merged[-1][2]:
                    merged[-1][3] = min(merged[-1][3], hs1)
                    merged[-1][4] = max(merged[-1][4], he1)
        for s0, e0, ch, hs1, he1 in merged:
            masks[cid][s0:e0] = True
            regions.append({
                "contig": cid,
                "start": s0 + 1,
                "end": e0,
                "length_bp": e0 - s0,
                "host_chrom": ch,
                "host_start": int(hs1),
                "host_end": int(he1),
            })

    if cache_path:
        try:
            os.makedirs(os.path.dirname(os.path.abspath(cache_path)), exist_ok=True)
            with open(cache_path, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "ref_size": ref_size,
                        "ref_mtime_ns": ref_mtime_ns,
                        "target_sig": target_sig,
                        "k": k,
                        "min_match_bp": min_match_bp,
                        "pad_bp": pad_len,
                        "regions": regions,
                    },
                    fh,
                    ensure_ascii=False,
                    indent=2,
                )
        except OSError:
            pass

    return masks, regions


def filter_host_endogenous_builtin_seqs(
    ref_path: str,
    builtin_seqs: dict[str, str],
    *,
    host_self_masks: Optional[dict[str, np.ndarray]] = None,
    exclude_ratio: float = 0.50,
    cache_path: Optional[str] = None,
) -> tuple[dict[str, str], list[str], dict[str, np.ndarray]]:
    """从内置元件库中自动剔除与当前宿主基因组高度同源的内源元件，避免品种 SNP 漏网或假插入断点。"""
    if not builtin_seqs:
        return {}, [], {}
    masks = host_self_masks
    if masks is None:
        masks, _ = compute_host_self_mask(ref_path, builtin_seqs, cache_path=cache_path)
    filtered: dict[str, str] = {}
    excluded: list[str] = []
    for eid, seq in builtin_seqs.items():
        m = masks.get(eid)
        if m is not None and len(m) == len(seq) and len(seq) > 0:
            ratio = float(np.sum(m)) / len(seq)
            if ratio >= exclude_ratio:
                excluded.append(eid)
                continue
        filtered[eid] = seq
    return filtered, excluded, masks


def _estimate_host_mean_depth(
    align_path: str,
    host_chroms: set[str],
    *,
    wsl_distro: Optional[str] = None,
    conda_env: str = "mutmap",
    read_len_est: int = 150,
) -> float:
    """利用 samtools idxstats 快速估算宿主染色体平均测序深度，供相对深度归一化与碎片阈值参考。"""
    if not align_path or not host_chroms or not align_path.lower().endswith(".bam"):
        return 20.0
    abs_bam = os.path.abspath(align_path)
    has_bai = any(
        os.path.isfile(cand)
        for cand in (abs_bam + ".bai", abs_bam + ".csi", os.path.splitext(abs_bam)[0] + ".bai")
    )
    if not has_bai:
        return 20.0

    lines: list[str] = []
    try:
        if sys.platform != "win32":
            from app.upstream_pipeline import _build_posix_tool_search_path

            samtools_bin = shutil.which("samtools", path=_build_posix_tool_search_path(conda_env))
            if not samtools_bin:
                return 20.0
            proc = subprocess.run(
                [samtools_bin, "idxstats", abs_bam],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
            )
            if proc.returncode == 0:
                lines = proc.stdout.decode("utf-8", errors="replace").splitlines()
        else:
            from app.upstream_pipeline import detect_upstream_env, win_to_wsl_path
            from app.wsl_transport import bash_command, bash_input

            distro = (wsl_distro or "").strip()
            if not distro:
                distro = str(detect_upstream_env(conda_env=conda_env).get("default_distro") or "").strip()
            wsl_bam = win_to_wsl_path(abs_bam)
            cmd = "\n".join([
                "set -euo pipefail",
                *_wsl_conda_path_preamble(conda_env),
                f"samtools idxstats {shlex.quote(wsl_bam)}",
            ]) + "\n"
            proc = subprocess.run(
                bash_command(distro),
                input=bash_input(cmd),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode == 0:
                lines = proc.stdout.decode("utf-8", errors="replace").splitlines()
    except Exception:
        return 20.0

    total_len = 0
    total_reads = 0
    for ln in lines:
        parts = ln.split("\t")
        if len(parts) < 3:
            continue
        chrom = parts[0]
        if chrom in host_chroms:
            try:
                clen = int(parts[1])
                mapped = int(parts[2])
            except ValueError:
                continue
            if clen > 0:
                total_len += clen
                total_reads += mapped
    if total_len <= 0 or total_reads <= 0:
        return 20.0
    est = (total_reads * max(50, int(read_len_est))) / float(total_len)
    return round(est, 2) if est >= 1.0 else 20.0


def _add_cov_interval(arr: np.ndarray, pos1: int, end1: int, *, wrap: bool = False) -> None:
    n = len(arr)
    if n <= 0:
        return
    s0 = max(0, int(pos1) - 1)
    e0 = max(s0, int(end1))
    if e0 <= s0:
        return
    if not wrap or e0 <= n:
        s_clamped = min(n, s0)
        e_clamped = min(n, e0)
        if e_clamped > s_clamped:
            arr[s_clamped:e_clamped] += 1
        return
    # 处理自定义载体环状补尾区域（超出原载体长度部分折叠回载体头部）
    if s0 < n:
        arr[s0:n] += 1
    over_s = max(0, s0 - n)
    over_e = min(n, e0 - n)
    if over_e > over_s:
        arr[over_s:over_e] += 1


def _find_max_contiguous_span(cov_dict: dict[str, np.ndarray], min_depth: float) -> dict[str, Any]:
    best = {"contig": "", "start": 0, "end": 0, "length_bp": 0, "mean_depth": 0.0, "max_depth": 0}
    thresh = max(1.0, float(min_depth))
    for cid, arr in cov_dict.items():
        if len(arr) == 0:
            continue
        hit = arr >= thresh
        if not np.any(hit):
            continue
        padded = np.concatenate(([False], hit, [False]))
        diffs = np.diff(padded.astype(np.int8))
        starts = np.flatnonzero(diffs == 1)
        ends = np.flatnonzero(diffs == -1)
        for s0, e0 in zip(starts, ends):
            span_len = int(e0 - s0)
            if span_len > best["length_bp"]:
                sub = arr[s0:e0]
                best = {
                    "contig": cid,
                    "start": int(s0) + 1,
                    "end": int(e0),
                    "length_bp": span_len,
                    "mean_depth": round(float(np.mean(sub)), 2),
                    "max_depth": int(np.max(sub)),
                }
    return best


def _extract_softclip_overhang(rec: dict[str, Any], max_len: int = 35) -> tuple[str, str]:
    ops = rec.get("ops") or []
    seq = str(rec.get("seq") or "")
    if not ops or not seq or seq == "*":
        return "", ""
    left_s = ops[0][0] if ops[0][1] == "S" else 0
    right_s = ops[-1][0] if ops[-1][1] == "S" else 0
    if left_s >= right_s and left_s >= 10:
        clip = seq[max(0, left_s - max_len) : left_s]
        return "L", clip.upper()
    if right_s > left_s and right_s >= 10:
        clip = seq[len(seq) - right_s : len(seq) - right_s + max_len]
        return "R", clip.upper()
    return "", ""


def _compute_softclip_consensus_pct(clip_seqs: list[str]) -> float:
    seqs = [s for s in clip_seqs if len(s) >= 10]
    if len(seqs) < 2:
        return 100.0 if seqs else 0.0
    min_len = min(len(s) for s in seqs)
    if min_len < 8:
        return 0.0
    cols_agree = 0.0
    for idx in range(min_len):
        cnt = Counter(s[idx] for s in seqs)
        top = cnt.most_common(1)[0][1]
        cols_agree += top / len(seqs)
    return round(100.0 * cols_agree / min_len, 1)


def _classify_element_hit(cov_pct: float, covered_bp: int, mean_depth: float, mapped_reads: int) -> str:
    if (cov_pct >= 30.0 and mean_depth >= 1.5) or (mapped_reads >= 5 and cov_pct >= 25.0):
        return "PRESENT"
    if (cov_pct >= 10.0 and mean_depth >= 0.5 and mapped_reads >= 2) or (
        covered_bp >= 80 and mean_depth >= 0.5 and mapped_reads >= 2
    ):
        return "FRAGMENT"
    return "ABSENT"


def compute_panel_sequence_overlaps(
    seqs: dict[str, str],
    min_shared_bp: int = 30,
) -> tuple[list[dict[str, Any]], dict[str, list[tuple[int, int, str]]]]:
    """检测内置转基因面板条目间的精确共享子串（如 gRNA_Scaffold 与 inTGR-HDV 76 bp），支持独立区域读段统计。"""
    ids = sorted(seqs.keys())
    pairs: list[dict[str, Any]] = []
    shared_intervals: dict[str, list[tuple[int, int, str]]] = defaultdict(list)
    k = max(15, min(25, min_shared_bp))
    for i in range(len(ids)):
        id_a = ids[i]
        sa = (seqs[id_a] or "").upper()
        if len(sa) < min_shared_bp:
            continue
        kmap: dict[str, list[int]] = defaultdict(list)
        for p in range(0, len(sa) - k + 1):
            kmap[sa[p : p + k]].append(p)
        for j in range(i + 1, len(ids)):
            id_b = ids[j]
            sb_fwd = (seqs[id_b] or "").upper()
            if len(sb_fwd) < min_shared_bp:
                continue
            best = (0, 0, 0, 0, 0, "+")
            for strand, sb in (("+", sb_fwd), ("-", _revcomp_seq(sb_fwd))):
                pos = 0
                lim = len(sb) - k + 1
                while pos < lim:
                    hits = kmap.get(sb[pos : pos + k])
                    if not hits:
                        pos += 1
                        continue
                    adv = 1
                    for pa in hits:
                        la, lb = pa, pos
                        while la > 0 and lb > 0 and sa[la - 1] == sb[lb - 1]:
                            la -= 1
                            lb -= 1
                        ra, rb = pa + k, pos + k
                        while ra < len(sa) and rb < len(sb) and sa[ra] == sb[rb]:
                            ra += 1
                            rb += 1
                        slen = ra - la
                        if slen >= min_shared_bp and slen > best[0]:
                            if strand == "+":
                                b_s, b_e = lb, rb
                            else:
                                b_s, b_e = len(sb_fwd) - rb, len(sb_fwd) - lb
                            best = (slen, la, ra, b_s, b_e, strand)
                        adv = max(adv, rb - pos)
                    pos += adv
            if best[0] >= min_shared_bp:
                slen, a_s, a_e, b_s, b_e, st = best
                pairs.append({
                    "element_a": id_a,
                    "element_b": id_b,
                    "shared_bp": slen,
                    "strand": st,
                    "a_span": [a_s + 1, a_e],
                    "b_span": [b_s + 1, b_e],
                })
                shared_intervals[id_a].append((a_s, a_e, id_b))
                shared_intervals[id_b].append((b_s, b_e, id_a))
    return pairs, shared_intervals


def analyze_tdna_status(
    records: list[dict[str, Any]],
    vec_seqs: dict[str, str],
    host_chroms: set[str],
    genome_mean_depth: float = 20.0,
    builtin_seqs: Optional[dict[str, str]] = None,
    vector_annotations: Optional[list[dict[str, Any]]] = None,
    wt_records: Optional[list[dict[str, Any]]] = None,
    gff_genes: Optional[dict[str, list[tuple[int, int, str, str]]]] = None,
    host_self_masks: Optional[dict[str, np.ndarray]] = None,
    host_homolog_regions: Optional[list[dict[str, Any]]] = None,
    panel_shared_intervals: Optional[dict[str, list[tuple[int, int, str]]]] = None,
) -> dict[str, Any]:
    """筛查载体与内置 46 植物转基因元件残留、骨架风险，并定位植物基因组插入位点。"""
    b_seqs = {k: v for k, v in (builtin_seqs or {}).items() if k not in vec_seqs}
    has_custom = bool(vec_seqs)
    has_builtin = bool(b_seqs)

    if not has_custom and not has_builtin:
        return {
            "checked": False,
            "verdict": "N/A",
            "status_label": "未提供载体或元件库",
            "coverage_pct": 0.0,
            "mean_depth": 0.0,
            "max_depth": 0,
            "mapped_reads": 0,
            "copy_number_est": 0.0,
            "relative_depth": 0.0,
            "max_contiguous_bp": 0,
            "max_contiguous_depth": 0.0,
            "max_contiguous_region": "-",
            "insertion_loci": [],
            "insertion_loci_total": 0,
            "detected_elements": [],
            "detected_elements_summary": "-",
            "has_backbone_residual": False,
            "panel_mode": "none",
            "wt_baseline_applied": False,
            "wt_masked_bp": 0,
            "host_self_mask_applied": False,
            "host_masked_bp": 0,
        }

    custom_cov = {cid: np.zeros(len(seq), dtype=np.int32) for cid, seq in vec_seqs.items()}
    builtin_cov = {eid: np.zeros(len(seq), dtype=np.int32) for eid, seq in b_seqs.items()}
    pending_breakpoints: list[tuple[dict[str, Any], str, Optional[dict[str, Any]]]] = []
    custom_records: list[dict[str, Any]] = []
    builtin_records: dict[str, list[dict[str, Any]]] = defaultdict(list)
    all_transgene_contigs = set(custom_cov.keys()) | set(builtin_cov.keys())

    def _collect_host_evidence(rec: dict[str, Any], tg_contig: str) -> None:
        clip_side, clip_seq = _extract_softclip_overhang(rec)
        strand = "-" if (int(rec.get("flag") or 0) & 0x10) else "+"
        if rec["sa"]:
            for seg in rec["sa"].split(";"):
                sp = seg.split(",")
                if len(sp) >= 2 and sp[0] in host_chroms and sp[1].isdigit():
                    sa_strand = sp[2] if len(sp) >= 3 and sp[2] in ("+", "-") else strand
                    sa_mapq = int(sp[4]) if len(sp) >= 5 and sp[4].isdigit() else int(rec.get("mapq") or 0)
                    pending_breakpoints.append((
                        {
                            "chrom": sp[0],
                            "pos": int(sp[1]),
                            "kind": "split",
                            "strand": sa_strand,
                            "clip_side": clip_side,
                            "clip_seq": clip_seq,
                            "mapq": sa_mapq,
                            "tg_contig": tg_contig,
                        },
                        tg_contig,
                        rec,
                    ))
        elif rec["rnext"] in host_chroms and rec["pnext"] > 0:
            pending_breakpoints.append((
                {
                    "chrom": rec["rnext"],
                    "pos": int(rec["pnext"]),
                    "kind": "discordant",
                    "strand": strand,
                    "clip_side": "",
                    "clip_seq": "",
                    "mapq": int(rec.get("mapq") or 0),
                    "tg_contig": tg_contig,
                },
                tg_contig,
                rec,
            ))

    for rec in records:
        rname = rec["rname"]
        if rname in custom_cov:
            custom_records.append(rec)
            _add_cov_interval(custom_cov[rname], rec["pos"], rec["end"], wrap=True)
            _collect_host_evidence(rec, rname)
        elif rname in builtin_cov:
            builtin_records[rname].append(rec)
            _add_cov_interval(builtin_cov[rname], rec["pos"], rec["end"], wrap=False)
            _collect_host_evidence(rec, rname)
        elif rname in host_chroms:
            strand = "-" if (int(rec.get("flag") or 0) & 0x10) else "+"
            clip_side, clip_seq = _extract_softclip_overhang(rec)
            sa_tg_contig = ""
            if rec["sa"]:
                for seg in rec["sa"].split(";"):
                    sp = seg.split(",")
                    if len(sp) >= 2 and sp[0] in all_transgene_contigs:
                        sa_tg_contig = sp[0]
                        break
            if sa_tg_contig:
                pending_breakpoints.append((
                    {
                        "chrom": rname,
                        "pos": int(rec["pos"]),
                        "kind": "split",
                        "strand": strand,
                        "clip_side": clip_side,
                        "clip_seq": clip_seq,
                        "mapq": int(rec.get("mapq") or 0),
                        "tg_contig": sa_tg_contig,
                    },
                    sa_tg_contig,
                    None,
                ))
            elif rec["rnext"] in all_transgene_contigs:
                pending_breakpoints.append((
                    {
                        "chrom": rname,
                        "pos": int(rec["pos"]),
                        "kind": "discordant",
                        "strand": strand,
                        "clip_side": "",
                        "clip_seq": "",
                        "mapq": int(rec.get("mapq") or 0),
                        "tg_contig": rec["rnext"],
                    },
                    rec["rnext"],
                    None,
                ))

    host_masked_bp = 0
    host_self_mask_applied = bool(host_self_masks)
    if host_self_masks:
        for cid, arr in custom_cov.items():
            hmask = host_self_masks.get(cid)
            if hmask is not None and len(hmask) == len(arr):
                host_masked_bp += int(np.sum((arr > 0) & hmask))
                arr[hmask] = 0
        for eid, arr in builtin_cov.items():
            hmask = host_self_masks.get(eid)
            if hmask is not None and len(hmask) == len(arr):
                host_masked_bp += int(np.sum((arr > 0) & hmask))
                arr[hmask] = 0

    wt_masked_bp = 0
    wt_baseline_applied = bool(wt_records)
    wt_panel_hits: list[dict[str, Any]] = []
    if wt_records:
        wt_custom_cov = {cid: np.zeros(len(seq), dtype=np.int32) for cid, seq in vec_seqs.items()}
        wt_builtin_cov = {eid: np.zeros(len(seq), dtype=np.int32) for eid, seq in b_seqs.items()}
        wt_elem_reads: dict[str, int] = defaultdict(int)
        for wrec in wt_records:
            wr = wrec["rname"]
            if wr in wt_custom_cov:
                _add_cov_interval(wt_custom_cov[wr], wrec["pos"], wrec["end"], wrap=True)
                wt_elem_reads[wr] += 1
            elif wr in wt_builtin_cov:
                _add_cov_interval(wt_builtin_cov[wr], wrec["pos"], wrec["end"], wrap=False)
                wt_elem_reads[wr] += 1
        for eid, warr in wt_builtin_cov.items():
            wbp = int(np.sum(warr > 0))
            if wbp > 0 or wt_elem_reads.get(eid, 0) > 0:
                wt_panel_hits.append({
                    "element_id": eid,
                    "element_len": len(warr),
                    "covered_bp_1x": wbp,
                    "coverage_pct_1x": round(100.0 * wbp / max(1, len(warr)), 2),
                    "mapped_reads": int(wt_elem_reads.get(eid, 0)),
                    "mean_depth": round(float(np.mean(warr)), 3),
                })
        wt_panel_hits.sort(key=lambda x: (-x["mapped_reads"], -x["covered_bp_1x"]))
        for cid, arr in custom_cov.items():
            wmask = wt_custom_cov[cid] > 0
            wt_masked_bp += int(np.sum((arr > 0) & wmask))
            arr[wmask] = 0
        for eid, arr in builtin_cov.items():
            wmask = wt_builtin_cov[eid] > 0
            wt_masked_bp += int(np.sum((arr > 0) & wmask))
            arr[wmask] = 0

    def _rec_has_unmasked_support(rec: dict[str, Any], arr: np.ndarray, *, start1: int = 1, end1: Optional[int] = None, wrap: bool = False) -> bool:
        n = len(arr)
        if n <= 0:
            return False
        s0 = max(0, int(rec["pos"]) - 1)
        e0 = max(s0, int(rec["end"]))
        win_s = max(0, int(start1) - 1)
        win_e = n if end1 is None else min(n, int(end1))
        if win_e <= win_s:
            return False
        if not wrap or e0 <= n:
            ov_s = max(win_s, min(n, s0))
            ov_e = min(win_e, min(n, e0))
            return ov_e > ov_s and bool(np.any(arr[ov_s:ov_e] > 0))
        if s0 < n:
            ov_s = max(win_s, s0)
            ov_e = min(win_e, n)
            if ov_e > ov_s and bool(np.any(arr[ov_s:ov_e] > 0)):
                return True
        over_s = max(win_s, max(0, s0 - n))
        over_e = min(win_e, min(n, e0 - n))
        return over_e > over_s and bool(np.any(arr[over_s:over_e] > 0))

    custom_mapped_reads = sum(
        1 for r in custom_records
        if r["rname"] in custom_cov and _rec_has_unmasked_support(r, custom_cov[r["rname"]], wrap=True)
    )
    builtin_reads: dict[str, int] = {
        eid: sum(1 for r in builtin_records.get(eid, []) if _rec_has_unmasked_support(r, arr, wrap=False))
        for eid, arr in builtin_cov.items()
    }
    builtin_mapped_reads = sum(builtin_reads.values())

    # 仅保留在宿主屏蔽与 WT 扣除后仍有未屏蔽外源支持的插入断点
    raw_breakpoints: list[dict[str, Any]] = []
    for bp_dict, tg_cid, tg_rec in pending_breakpoints:
        if tg_cid in custom_cov:
            cov_arr = custom_cov[tg_cid]
            is_wrap = True
        elif tg_cid in builtin_cov:
            cov_arr = builtin_cov[tg_cid]
            is_wrap = False
        else:
            continue
        if tg_rec is not None:
            if _rec_has_unmasked_support(tg_rec, cov_arr, wrap=is_wrap):
                raw_breakpoints.append(bp_dict)
        elif bool(np.any(cov_arr > 0)):
            raw_breakpoints.append(bp_dict)

    meta_by_id = {e["id"]: e for e in get_builtin_transgene_elements(include_sequence=False)}
    detected_elements: list[dict[str, Any]] = []
    has_backbone_residual = False

    def _cov_span(arr: np.ndarray) -> tuple[int, int]:
        nz = np.flatnonzero(arr > 0)
        if len(nz) == 0:
            return 0, 0
        return int(nz[0]) + 1, int(nz[-1]) + 1

    if vector_annotations:
        for ann in vector_annotations:
            vcid = ann.get("vector_contig") or ann.get("contig") or ""
            arr = custom_cov.get(vcid)
            if arr is None:
                continue
            s0 = max(0, int(ann["start"]) - 1)
            e0 = min(len(arr), int(ann["end"]))
            if e0 <= s0:
                continue
            sub = arr[s0:e0]
            cov_bp = int(np.sum(sub > 0))
            cov_pct = round(100.0 * cov_bp / max(1, len(sub)), 1)
            mdepth = round(float(np.mean(sub)), 2)
            xdepth = int(np.max(sub)) if len(sub) else 0
            sub_reads = sum(
                1 for r in custom_records
                if r["rname"] == vcid and _rec_has_unmasked_support(r, arr, start1=int(ann["start"]), end1=int(ann["end"]), wrap=True)
            )
            status = _classify_element_hit(cov_pct, cov_bp, mdepth, sub_reads)
            if status != "ABSENT":
                meta = meta_by_id.get(ann["element_id"], {})
                rtype = ann.get("region_type") or meta.get("region_type", "T-DNA")
                if rtype == "Vector_Backbone":
                    has_backbone_residual = True
                sp_s, sp_e = _cov_span(sub)
                detected_elements.append({
                    "element_id": ann["element_id"],
                    "name_zh": meta.get("name_zh", ann["element_id"]),
                    "name_en": meta.get("name_en", ann["element_id"]),
                    "category_zh": meta.get("category_zh", ""),
                    "category_en": meta.get("category_en", ""),
                    "region_type": rtype,
                    "region_type_zh": meta.get("region_type_zh", rtype),
                    "region_type_en": meta.get("region_type_en", rtype),
                    "status": status,
                    "coverage_pct": cov_pct,
                    "mean_depth": mdepth,
                    "max_depth": xdepth,
                    "mapped_reads": sub_reads,
                    "element_len": len(sub),
                    "covered_start": sp_s,
                    "covered_end": sp_e,
                    "vector_contig": vcid,
                    "vector_start": ann["start"],
                    "vector_end": ann["end"],
                    "strand": ann.get("strand", "+"),
                    "source": meta.get("source", ""),
                    "accession": meta.get("accession", ""),
                    "annotation_zh": meta.get("annotation_zh", ""),
                    "annotation_en": meta.get("annotation_en", ""),
                })

    seen_elem_ids = {d["element_id"] for d in detected_elements}
    subthreshold_elements: list[dict[str, Any]] = []
    shared_iv_map = panel_shared_intervals or {}
    g_depth = max(1.0, float(genome_mean_depth or 20.0))
    frag_min_depth = round(max(2.0, min(5.0, 0.15 * g_depth)), 2)

    for eid, arr in builtin_cov.items():
        if eid in seen_elem_ids:
            continue
        cov_bp = int(np.sum(arr > 0))
        cov_pct = round(100.0 * cov_bp / max(1, len(arr)), 1)
        mdepth = round(float(np.mean(arr)), 2)
        xdepth = int(np.max(arr)) if len(arr) else 0
        mreads = builtin_reads.get(eid, 0)
        status = _classify_element_hit(cov_pct, cov_bp, mdepth, mreads)

        # 统计非共享特有区域独立支持读段（透明化重叠条目）
        ov_ivs = shared_iv_map.get(eid) or []
        shared_with = sorted({other for _, _, other in ov_ivs})
        if ov_ivs and mreads > 0:
            uniq_mask = np.ones(len(arr), dtype=bool)
            for s0, e0, _ in ov_ivs:
                uniq_mask[max(0, s0) : min(len(arr), e0)] = False
            uniq_arr = np.where(uniq_mask, arr, 0)
            uniq_reads = sum(
                1 for r in builtin_records.get(eid, [])
                if _rec_has_unmasked_support(r, uniq_arr, wrap=False)
            )
        else:
            uniq_reads = mreads

        if status != "ABSENT":
            meta = meta_by_id.get(eid, {})
            rtype = meta.get("region_type", "T-DNA")
            if rtype == "Vector_Backbone":
                has_backbone_residual = True
            sp_s, sp_e = _cov_span(arr)
            detected_elements.append({
                "element_id": eid,
                "name_zh": meta.get("name_zh", eid),
                "name_en": meta.get("name_en", eid),
                "category_zh": meta.get("category_zh", ""),
                "category_en": meta.get("category_en", ""),
                "region_type": rtype,
                "region_type_zh": meta.get("region_type_zh", rtype),
                "region_type_en": meta.get("region_type_en", rtype),
                "status": status,
                "coverage_pct": cov_pct,
                "covered_bp": cov_bp,
                "mean_depth": mdepth,
                "max_depth": xdepth,
                "mapped_reads": mreads,
                "unique_region_reads": uniq_reads,
                "shared_with": shared_with,
                "element_len": len(arr),
                "covered_start": sp_s,
                "covered_end": sp_e,
                "vector_contig": eid,
                "vector_start": 1,
                "vector_end": len(arr),
                "strand": "+",
                "source": meta.get("source", ""),
                "accession": meta.get("accession", ""),
                "annotation_zh": meta.get("annotation_zh", ""),
                "annotation_en": meta.get("annotation_en", ""),
            })
        elif cov_bp > 0 or mreads > 0:
            # v3.2.0: 透明保留所有低于报告阈值（ABSENT）但存在非零覆盖的原始 BAM 观测，杜绝与 ≥1x/≥2x 混淆
            meta = meta_by_id.get(eid, {})
            sp_s, sp_e = _cov_span(arr)
            span_hi = _find_max_contiguous_span({eid: arr}, min_depth=frag_min_depth)
            subthreshold_elements.append({
                "element_id": eid,
                "name_en": meta.get("name_en", eid),
                "region_type": meta.get("region_type", "T-DNA"),
                "status": "ABSENT",
                "covered_bp_1x": cov_bp,
                "coverage_pct_1x": round(100.0 * cov_bp / max(1, len(arr)), 2),
                "element_len": len(arr),
                "covered_start": sp_s,
                "covered_end": sp_e,
                "mean_depth": round(float(np.mean(arr)), 3),
                "max_depth": xdepth,
                "mapped_reads": mreads,
                "max_contiguous_bp": int(span_hi["length_bp"]),
                "max_contiguous_min_depth": frag_min_depth,
                "max_contiguous_region": f"{span_hi['contig']}:{span_hi['start']}-{span_hi['end']}" if span_hi["length_bp"] > 0 else "-",
            })

    detected_elements.sort(key=lambda d: (0 if d["status"] == "PRESENT" else 1, -d["coverage_pct"], -d["mean_depth"]))
    subthreshold_elements.sort(key=lambda d: (-d["mapped_reads"], -d["covered_bp_1x"]))

    if has_custom:
        custom_all = np.concatenate(list(custom_cov.values())) if custom_cov else np.zeros(1, dtype=np.int32)
        cov_pct = round(100.0 * float(np.sum(custom_all > 0)) / max(1, len(custom_all)), 1)
        mean_depth = round(float(np.mean(custom_all)), 2)
        max_depth = int(np.max(custom_all)) if len(custom_all) else 0
        mapped_reads = custom_mapped_reads + builtin_mapped_reads
    else:
        mapped_reads = builtin_mapped_reads
        if detected_elements:
            top_el = detected_elements[0]
            cov_pct = top_el["coverage_pct"]
            mean_depth = top_el["mean_depth"]
            max_depth = top_el["max_depth"]
        else:
            cov_pct = 0.0
            mean_depth = 0.0
            max_depth = 0

    relative_depth = round(mean_depth / g_depth, 3) if mean_depth > 0 else 0.0
    copy_est = round(mean_depth / g_depth, 2) if (mean_depth >= 0.5 and cov_pct >= 5.0) else 0.0

    max_span = _find_max_contiguous_span(custom_cov if has_custom else builtin_cov, min_depth=frag_min_depth)
    max_contig_bp = int(max_span["length_bp"])
    max_contig_depth = float(max_span["mean_depth"])
    max_contig_region = f"{max_span['contig']}:{max_span['start']}-{max_span['end']}" if max_contig_bp > 0 else "-"

    # 建立宿主同源区间索引，识别并降级载体自带宿主启动子/内含子产生的内部拼接伪断点
    host_hom_by_chrom: dict[str, list[tuple[int, int, str]]] = defaultdict(list)
    for hreg in (host_homolog_regions or []):
        hch = str(hreg.get("host_chrom") or "")
        hs = int(hreg.get("host_start") or 0)
        he = int(hreg.get("host_end") or 0)
        if hch and hs > 0 and he >= hs:
            host_hom_by_chrom[hch].append((hs, he, str(hreg.get("contig") or "")))

    # 聚类植物基因组上的转基因插入断点并做方向一致性与软剪切共识校验
    raw_breakpoints.sort(key=lambda b: (b["chrom"], b["pos"]))
    clusters: list[list[dict[str, Any]]] = []
    for bp in raw_breakpoints:
        if not clusters or clusters[-1][-1]["chrom"] != bp["chrom"] or abs(bp["pos"] - clusters[-1][-1]["pos"]) > 500:
            clusters.append([bp])
        else:
            clusters[-1].append(bp)
    insertion_loci: list[dict[str, Any]] = []
    genes_db = gff_genes or {}
    for cl in clusters:
        if len(cl) < 2:
            continue
        split_ev = [b for b in cl if b.get("kind") == "split"]
        disc_ev = [b for b in cl if b.get("kind") == "discordant"]
        n_split = len(split_ev)
        n_disc = len(disc_ev)

        plus_n = sum(1 for b in cl if b.get("strand") == "+")
        minus_n = sum(1 for b in cl if b.get("strand") == "-")
        dom_ratio = max(plus_n, minus_n) / max(1, len(cl))
        balanced_flanks = n_split >= 2 and plus_n >= 1 and minus_n >= 1
        strand_consistent = (
            (n_split >= 2 and (dom_ratio >= 0.65 or balanced_flanks))
            or (n_disc >= 2 and dom_ratio >= 0.70)
        )

        clip_seqs = [b["clip_seq"] for b in split_ev if b.get("clip_seq")]
        consensus_pct = _compute_softclip_consensus_pct(clip_seqs)

        if n_split == 0 and len(cl) == 2 and not strand_consistent:
            continue
        if len(clip_seqs) >= 3 and consensus_pct < 55.0 and n_disc < 2:
            continue

        if n_split >= 2 and len(cl) >= 3 and (not clip_seqs or consensus_pct >= 75.0):
            confidence = "HIGH"
        elif n_split >= 1 or (n_disc >= 3 and strand_consistent):
            confidence = "MEDIUM"
        else:
            confidence = "LOW"

        ins_pos = int(np.median([x["pos"] for x in cl]))
        ch = cl[0]["chrom"]
        gene_name, locus_note = _annotate_locus_gene(ch, ins_pos, genes_db)
        linked_elems = sorted({str(x.get("tg_contig") or "") for x in cl if x.get("tg_contig")})
        raw_confidence = confidence
        junction_class = "CANDIDATE_INSERTION"
        matched_hom_elem = ""
        for hs, he, helem in host_hom_by_chrom.get(ch, []):
            if (hs - 2000) <= ins_pos <= (he + 2000):
                matched_hom_elem = helem
                break
        if matched_hom_elem:
            junction_class = "INTERNAL_HOST_HOMOLOG"
            confidence = "LOW_INTERNAL"
            locus_note = f"{locus_note}; overlaps host-homologous panel locus ({matched_hom_elem})"
        insertion_loci.append({
            "chrom": ch,
            "pos": ins_pos,
            "reads": len(cl),
            "split_reads": n_split,
            "discordant_reads": n_disc,
            "strand_consistent": strand_consistent,
            "softclip_consensus_pct": consensus_pct,
            "confidence": confidence,
            "raw_confidence": raw_confidence,
            "junction_class": junction_class,
            "cross_line_recurrent": False,
            "linked_elements": linked_elems,
            "gene": gene_name,
            "locus_note": locus_note,
        })
    insertion_loci.sort(key=lambda x: (0 if x["junction_class"] == "CANDIDATE_INSERTION" else 1, -x["split_reads"], -x["reads"]))

    has_present_elem = any(e["status"] == "PRESENT" for e in detected_elements)
    has_frag_elem = any(e["status"] == "FRAGMENT" for e in detected_elements)
    custom_has_signal = has_custom and (cov_pct > 0.0 or mean_depth > 0.0)
    custom_frag_fail = has_custom and max_contig_bp >= 150
    custom_frag_warn = has_custom and max_contig_bp >= 50

    if (custom_has_signal and ((cov_pct >= 25.0 and mean_depth >= 1.5) or custom_mapped_reads >= 20)) or has_present_elem or custom_frag_fail:
        verdict = "FAIL"
        if has_backbone_residual:
            status_label = "检出载体骨架与转基因残留"
        elif custom_frag_fail and not has_present_elem and cov_pct < 25.0:
            status_label = "检出载体局部连续片段残留"
        else:
            status_label = "检出转基因 / T-DNA 残留"
    elif (custom_has_signal and (cov_pct >= 5.0 or mean_depth >= 0.5 or custom_mapped_reads >= 3)) or has_frag_elem or custom_frag_warn:
        verdict = "WARNING"
        status_label = "疑似转基因微碎片残留" if custom_frag_warn else "疑似转基因片段残留"
    else:
        verdict = "PASS"
        status_label = "未检出转基因残留 (PASS)"

    elem_summary = "; ".join(f"{e['name_zh']}({e['coverage_pct']}%)" for e in detected_elements[:5]) if detected_elements else "-"
    panel_mode = "custom_plus_builtin" if (has_custom and has_builtin) else ("custom_only" if has_custom else "builtin_only")

    return {
        "checked": True,
        "verdict": verdict,
        "status_label": status_label,
        "coverage_pct": cov_pct,
        "mean_depth": mean_depth,
        "max_depth": max_depth,
        "mapped_reads": mapped_reads,
        "copy_number_est": copy_est,
        "relative_depth": relative_depth,
        "max_contiguous_bp": max_contig_bp,
        "max_contiguous_min_depth": frag_min_depth,
        "max_contiguous_depth": max_contig_depth,
        "max_contiguous_region": max_contig_region,
        "insertion_loci": insertion_loci[:20],
        "insertion_loci_total": len(insertion_loci),
        "high_confidence_loci": sum(1 for l in insertion_loci if l.get("confidence") == "HIGH"),
        "internal_junction_loci": sum(1 for l in insertion_loci if l.get("junction_class") != "CANDIDATE_INSERTION"),
        "detected_elements": detected_elements,
        "subthreshold_elements": subthreshold_elements,
        "detected_elements_summary": elem_summary,
        "has_backbone_residual": has_backbone_residual,
        "panel_mode": panel_mode,
        "wt_baseline_applied": wt_baseline_applied,
        "wt_masked_bp": wt_masked_bp,
        "wt_panel_hits": wt_panel_hits,
        "host_self_mask_applied": host_self_mask_applied,
        "host_masked_bp": host_masked_bp,
    }


def _write_sanitized_csv(path: str, headers: list[str], rows: list[list[Any]]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, lineterminator="\r\n")
        w.writerow([sanitize_csv_cell(h) for h in headers])
        for row in rows:
            w.writerow([sanitize_csv_cell(c) for c in row])


def _write_tsv(path: str, headers: list[str], rows: list[list[Any]]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(headers)
        for row in rows:
            w.writerow(row)


def generate_transgene_plots(
    summary: dict[str, Any],
    plots_dir: str,
    *,
    out_format: str = "png",
    dpi: int = 300,
) -> list[str]:
    """生成转基因与 T-DNA 残留检测图表：覆盖度/深度总览图与元件残留热图。"""
    os.makedirs(plots_dir, exist_ok=True)
    fmt = (out_format or "png").lower()
    if fmt not in ("png", "pdf", "svg"):
        fmt = "png"
    dpi = max(72, min(600, int(dpi or 300)))
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["PingFang SC", "Hiragino Sans GB", "STHeiti", "Arial Unicode MS", "Segoe UI", "Microsoft YaHei", "DejaVu Sans", "Arial"],
        "axes.unicode_minus": False,
    })
    created: list[str] = []

    rows = summary.get("tdna_screening") or []
    if rows:
        fig_w = max(7.0, 2.0 + 1.3 * len(rows))
        fig, ax = plt.subplots(figsize=(fig_w, 4.4), dpi=dpi)
        names = [r["sample"] for r in rows]
        covs = [float(r.get("coverage_pct") or 0.0) for r in rows]
        cols = [
            "#10B981" if r.get("verdict") == "PASS" else ("#F59E0B" if r.get("verdict") == "WARNING" else "#EF4444")
            for r in rows
        ]
        bars = ax.bar(names, covs, color=cols, edgecolor="#FFFFFF", width=0.52)
        for b, r in zip(bars, rows):
            h = b.get_height()
            ax.text(
                b.get_x() + b.get_width() / 2.0,
                h + 2.0,
                f"{r.get('verdict')}\n{h:.1f}% ({r.get('mean_depth', 0.0):.1f}×)",
                ha="center",
                va="bottom",
                fontsize=8.5,
                fontweight="bold",
            )
        ax.axhline(5.0, color="#64748B", linestyle="--", linewidth=1.0, label="PASS Threshold (5%)")
        ax.set_ylim(0, max(118.0, max(covs, default=0.0) + 18.0))
        ax.set_ylabel("Transgene / T-DNA Coverage (%)", fontsize=10, fontweight="bold")
        ax.set_title("Transgene / T-DNA Residual Screening Summary", fontsize=12, fontweight="bold", pad=10)
        ax.legend(frameon=False, loc="upper right")
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        plt.xticks(rotation=15 if len(names) > 5 else 0, ha="right" if len(names) > 5 else "center")
        plt.tight_layout()
        p1 = os.path.join(plots_dir, f"transgene_coverage_summary.{fmt}")
        fig.savefig(p1, dpi=dpi, bbox_inches="tight")
        plt.close(fig)
        created.append(p1)

    # 2. 元件残留热图（至少 1 个株系检出元件时绘制）
    elem_order: list[str] = []
    elem_labels: dict[str, str] = {}
    for r in rows:
        for el in r.get("detected_elements") or []:
            eid = el["element_id"]
            if eid not in elem_labels:
                elem_order.append(eid)
                elem_labels[eid] = el.get("name_en") or eid
    if rows and elem_order:
        mat = np.zeros((len(rows), len(elem_order)), dtype=float)
        for r_i, r in enumerate(rows):
            by_id = {e["element_id"]: e for e in (r.get("detected_elements") or [])}
            for c_i, eid in enumerate(elem_order):
                if eid in by_id:
                    mat[r_i, c_i] = float(by_id[eid].get("coverage_pct") or 0.0)
        fig_w = max(6.8, 2.2 + 0.95 * len(elem_order))
        fig_h = max(3.4, 1.4 + 0.55 * len(rows))
        fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=dpi)
        im = ax.imshow(mat, cmap="YlOrRd", vmin=0.0, vmax=100.0, aspect="auto")
        for r_i in range(len(rows)):
            for c_i in range(len(elem_order)):
                v = mat[r_i, c_i]
                if v > 0:
                    ax.text(c_i, r_i, f"{v:.0f}%", ha="center", va="center", fontsize=8.5, fontweight="bold",
                            color="#FFFFFF" if v >= 55 else "#0F172A")
        ax.set_xticks(range(len(elem_order)))
        ax.set_xticklabels([elem_labels[e] for e in elem_order], rotation=22, ha="right", fontsize=8.8, fontweight="bold")
        ax.set_yticks(range(len(rows)))
        ax.set_yticklabels([r["sample"] for r in rows], fontsize=9.2, fontweight="bold")
        ax.set_title("Detected Transgene / Backbone Element Coverage (%)", fontsize=11.5, fontweight="bold", pad=10)
        fig.colorbar(im, ax=ax, fraction=0.03, pad=0.04, label="Coverage (%)")
        plt.tight_layout()
        p2 = os.path.join(plots_dir, f"transgene_elements_heatmap.{fmt}")
        fig.savefig(p2, dpi=dpi, bbox_inches="tight")
        plt.close(fig)
        created.append(p2)

    return created


def run_transgene_pipeline(
    cfg: dict[str, Any],
    out_dir: str,
    job_dir: Optional[str] = None,
    stage_cb: Optional[Callable[[str, str], None]] = None,
) -> dict[str, Any]:
    """执行 SeqFree 3.0 转基因与 T-DNA 残留检测流水线。"""
    def _emit(st: str, msg: str) -> None:
        if stage_cb:
            stage_cb(st, msg)

    os.makedirs(out_dir, exist_ok=True)
    tg_dir = os.path.join(out_dir, "transgene")
    plots_dir = os.path.join(out_dir, "plots")
    os.makedirs(tg_dir, exist_ok=True)
    os.makedirs(plots_dir, exist_ok=True)

    _emit("prepare", "正在读取宿主参考基因组、外源载体与内置转基因元件库...")
    ref_path = str(cfg.get("ref_path") or "").strip()
    if not ref_path or not os.path.isfile(ref_path):
        raise FileNotFoundError(f"找不到宿主参考基因组 FASTA：{ref_path}")
    host_chroms = _read_fasta_contig_names(ref_path)
    gff_genes = _parse_gff_genes(cfg.get("gff_path"))

    vec_path = str(cfg.get("vector_fasta_path") or "").strip()
    vec_seqs: dict[str, str] = {}
    if vec_path and os.path.isfile(vec_path):
        _, vec_seqs = _read_vector_seqs(vec_path)
    custom_elements = cfg.get("custom_elements") or []
    _, vec_seqs = _merge_custom_elements_into_vec_seqs(vec_seqs, custom_elements)

    use_builtin_panel = bool(cfg.get("use_builtin_tdna_panel", True))
    raw_builtin_seqs = get_builtin_transgene_seqs() if use_builtin_panel else {}
    if not vec_seqs and not raw_builtin_seqs:
        raise ValueError("请至少上传自定义载体序列、添加自定义序列，或启用内置 46 植物转基因元件库。")
    vector_annotations = annotate_custom_vector_seqs(vec_seqs) if vec_seqs else []
    builtin_seqs, deduped_builtin_ids = select_deduped_builtin_seqs(
        vec_seqs,
        raw_builtin_seqs,
        vector_annotations=vector_annotations,
    )

    host_mask_pad_bp = max(0, min(500, int(cfg.get("host_mask_pad_bp", 100))))
    host_exclude_ratio = max(0.10, min(1.0, float(cfg.get("host_endogenous_exclude_ratio", 0.50))))
    host_self_masks, host_homolog_regions = compute_host_self_mask(
        ref_path,
        {**vec_seqs, **builtin_seqs},
        cache_path=os.path.join(tg_dir, "host_self_mask.json"),
        pad_bp=host_mask_pad_bp,
    )
    active_builtin_seqs, host_excluded_builtin_ids, _ = filter_host_endogenous_builtin_seqs(
        ref_path,
        builtin_seqs,
        host_self_masks=host_self_masks,
        exclude_ratio=host_exclude_ratio,
    )
    panel_overlap_pairs, panel_shared_intervals = compute_panel_sequence_overlaps(active_builtin_seqs)

    target_regions: list[str] = []
    for vcid in vec_seqs:
        target_regions.append(vcid)
    for eid in active_builtin_seqs:
        if eid not in vec_seqs:
            target_regions.append(eid)

    samples = cfg.get("samples") or []
    if not samples:
        raise ValueError("至少需要提供 1 个待检株系样本。")

    wt_align = str(cfg.get("wt_alignment_path") or "").strip()
    wt_r1 = str(cfg.get("wt_fastq_r1") or "").strip()
    wt_r2 = str(cfg.get("wt_fastq_r2") or "").strip()

    fastq_tasks: list[dict[str, str]] = []
    if wt_r1 and wt_r2 and not wt_align:
        fastq_tasks.append({"key": "WT_control", "name": "WT_control", "r1": wt_r1, "r2": wt_r2})
    sample_align_keys: dict[int, str] = {}
    for s_idx, smp in enumerate(samples):
        align_p = str(smp.get("alignment_path") or "").strip()
        r1 = str(smp.get("fastq_r1") or "").strip()
        r2 = str(smp.get("fastq_r2") or "").strip()
        if not align_p and r1 and r2:
            skey = f"S{s_idx + 1:03d}"
            sample_align_keys[s_idx] = skey
            sname = re.sub(r"[^A-Za-z0-9._-]+", "_", str(smp.get("name") or skey)).strip("_") or skey
            fastq_tasks.append({"key": skey, "name": sname, "r1": r1, "r2": r2})

    aligned_map: dict[str, str] = {}
    if fastq_tasks:
        env_tag = "WSL2" if sys.platform == "win32" else "本机生信环境"
        _emit("align", f"正在经 {env_tag} 合并参考与转基因序列并比对 {len(fastq_tasks)} 组双端 FASTQ...")
        aligned_map = _align_transgene_fastq_batch(
            ref_path=ref_path,
            vector_fasta_path=vec_path or None,
            fastq_tasks=fastq_tasks,
            out_dir=out_dir,
            job_id=os.path.basename(job_dir or out_dir) or "transgene",
            data_type=str(cfg.get("data_type") or "clean"),
            wsl_distro=cfg.get("wsl_distro"),
            conda_env=str(cfg.get("conda_env") or "mutmap"),
            threads=int(cfg.get("threads") or 0),
            use_builtin_tdna_panel=use_builtin_panel,
            dedup_pcr=bool(cfg.get("dedup_pcr", True)),
            custom_elements=custom_elements,
            excluded_builtin_ids=set(host_excluded_builtin_ids),
            work_drive=cfg.get("work_drive"),
            stage_cb=stage_cb,
        )
        if "WT_control" in aligned_map:
            wt_align = aligned_map["WT_control"]

    conda_env_name = str(cfg.get("conda_env") or "mutmap")
    wt_records: Optional[list[dict[str, Any]]] = None
    if wt_align and os.path.isfile(wt_align):
        wt_records = _iter_sam_records(wt_align, regions=target_regions, wsl_distro=cfg.get("wsl_distro"), conda_env=conda_env_name)

    tdna_rows: list[dict[str, Any]] = []
    insertion_rows: list[dict[str, Any]] = []
    element_rows: list[dict[str, Any]] = []

    for s_idx, smp in enumerate(samples):
        sname = str(smp.get("name") or f"Line_{s_idx + 1}").strip()
        align_path = str(smp.get("alignment_path") or "").strip() or aligned_map.get(sample_align_keys.get(s_idx, ""), "")
        if not align_path or not os.path.isfile(align_path):
            raise FileNotFoundError(f"株系 {sname} 缺少可用的 BAM/SAM 比对文件。")

        _emit("screen", f"正在筛查 {sname} ({s_idx + 1}/{len(samples)}) 的外源转基因成分与植物基因组插入位点...")
        host_depth = _estimate_host_mean_depth(
            align_path,
            host_chroms,
            wsl_distro=cfg.get("wsl_distro"),
            conda_env=conda_env_name,
        )
        records = _iter_sam_records(align_path, regions=target_regions, wsl_distro=cfg.get("wsl_distro"), conda_env=conda_env_name)
        tdna_res = analyze_tdna_status(
            records=records,
            vec_seqs=vec_seqs,
            host_chroms=host_chroms,
            genome_mean_depth=host_depth,
            builtin_seqs=active_builtin_seqs,
            vector_annotations=vector_annotations,
            wt_records=wt_records,
            gff_genes=gff_genes,
            host_self_masks=host_self_masks,
            host_homolog_regions=host_homolog_regions,
            panel_shared_intervals=panel_shared_intervals,
        )
        tdna_rows.append({"sample": sname, **tdna_res})
        for ins in tdna_res["insertion_loci"]:
            insertion_rows.append({"sample": sname, **ins})
        for el in tdna_res["detected_elements"]:
            element_rows.append({"sample": sname, **el})

    # v3.2.0: 跨株系重复断点检测（同一宿主坐标 ±50 bp 在 ≥2 个独立株系重复出现且不连 T-DNA 边界 → 疑似载体自带宿主启动子/内含子内部连接）
    if len(tdna_rows) >= 2 and len(insertion_rows) >= 2:
        border_ids = {"T-DNA_LB_Region", "T-DNA_RB_Region"}
        for i_loc, loc in enumerate(insertion_rows):
            if loc.get("junction_class") != "CANDIDATE_INSERTION":
                continue
            linked = set(loc.get("linked_elements") or [])
            if linked & border_ids:
                continue
            peer_samples = {
                other["sample"]
                for j_loc, other in enumerate(insertion_rows)
                if j_loc != i_loc
                and other["sample"] != loc["sample"]
                and other["chrom"] == loc["chrom"]
                and abs(int(other["pos"]) - int(loc["pos"])) <= 50
            }
            if peer_samples:
                loc["cross_line_recurrent"] = True
                loc["junction_class"] = "PUTATIVE_INTERNAL_JUNCTION"
                loc["confidence"] = "LOW_INTERNAL"
                loc["locus_note"] = (
                    f"{loc.get('locus_note', '')}; recurrent within 50 bp across {len(peer_samples) + 1} lines "
                    f"without T-DNA border linkage (putative internal vector host-promoter/intron junction)"
                ).lstrip("; ")
        # 同步回写每株系的 insertion_loci 与统计数
        by_smp_ins: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for loc in insertion_rows:
            by_smp_ins[loc["sample"]].append(loc)
        for r in tdna_rows:
            smp_loci = by_smp_ins.get(r["sample"], [])
            for d_loc in r.get("insertion_loci") or []:
                for src_loc in smp_loci:
                    if d_loc["chrom"] == src_loc["chrom"] and d_loc["pos"] == src_loc["pos"]:
                        d_loc["cross_line_recurrent"] = src_loc.get("cross_line_recurrent", False)
                        d_loc["junction_class"] = src_loc.get("junction_class", "CANDIDATE_INSERTION")
                        d_loc["confidence"] = src_loc.get("confidence", d_loc["confidence"])
                        d_loc["locus_note"] = src_loc.get("locus_note", d_loc.get("locus_note", ""))
                        break
            r["high_confidence_loci"] = sum(1 for l in (r.get("insertion_loci") or []) if l.get("confidence") == "HIGH")
            r["internal_junction_loci"] = sum(1 for l in (r.get("insertion_loci") or []) if l.get("junction_class") != "CANDIDATE_INSERTION")

    _emit("plot", "正在生成转基因检测汇总表、元件注释表、插入位点表与报告图表...")
    sum_headers = [
        "Sample", "Verdict", "Status", "Coverage_Pct", "Mean_Depth",
        "Max_Depth", "Mapped_Reads", "Copy_Est", "Relative_Depth",
        "Max_Contiguous_BP", "Host_Masked_BP", "Backbone_Residual",
        "Insertion_Count", "Insertion_Loci", "Detected_Elements",
    ]
    sum_table_rows = [
        [
            r["sample"], r["verdict"], r["status_label"], r["coverage_pct"], r["mean_depth"],
            r["max_depth"], r["mapped_reads"], r["copy_number_est"], r.get("relative_depth", 0.0),
            r.get("max_contiguous_bp", 0), r.get("host_masked_bp", 0),
            "YES" if r.get("has_backbone_residual") else "NO",
            r.get("insertion_loci_total", len(r.get("insertion_loci") or [])),
            "; ".join(f"{l['chrom']}:{l['pos']}({l['gene']}, {l['reads']}r)" for l in (r.get("insertion_loci") or [])) or "-",
            r.get("detected_elements_summary") or "-",
        ]
        for r in tdna_rows
    ]
    _write_sanitized_csv(os.path.join(tg_dir, "transgene_summary.csv"), sum_headers, sum_table_rows)
    _write_tsv(os.path.join(tg_dir, "transgene_summary.tsv"), sum_headers, sum_table_rows)

    elem_headers = [
        "Sample", "Element_ID", "Element_Name", "Category", "Region_Type",
        "Status", "Coverage_Pct", "Covered_Span", "Element_Len", "Mean_Depth",
        "Max_Depth", "Mapped_Reads", "Source", "Accession", "Annotation_ZH", "Annotation_EN",
    ]
    elem_table_rows = [
        [
            el["sample"], el["element_id"], el["name_zh"], el["category_zh"], el["region_type_zh"],
            el["status"], el["coverage_pct"],
            f"{el.get('covered_start', 0)}-{el.get('covered_end', 0)}" if el.get("covered_end") else "-",
            el.get("element_len", 0), el["mean_depth"], el["max_depth"], el["mapped_reads"],
            el.get("source", ""), el.get("accession", ""), el.get("annotation_zh", ""), el.get("annotation_en", ""),
        ]
        for el in element_rows
    ]
    _write_sanitized_csv(os.path.join(tg_dir, "transgene_elements_detail.csv"), elem_headers, elem_table_rows)
    _write_tsv(os.path.join(tg_dir, "transgene_elements_detail.tsv"), elem_headers, elem_table_rows)

    ins_headers = [
        "Sample", "Chrom", "Breakpoint_Pos", "Supporting_Reads", "Split_Reads",
        "Consensus_Pct", "Confidence", "Raw_Confidence", "Junction_Class",
        "Linked_Elements", "Host_Gene", "Locus_Context",
    ]
    ins_table_rows = [
        [
            ins["sample"], ins["chrom"], ins["pos"], ins["reads"],
            ins.get("split_reads", 0), ins.get("softclip_consensus_pct", 0.0),
            ins.get("confidence", "MEDIUM"), ins.get("raw_confidence", ins.get("confidence", "MEDIUM")),
            ins.get("junction_class", "CANDIDATE_INSERTION"),
            ",".join(ins.get("linked_elements") or []) or "-",
            ins.get("gene", "-"), ins.get("locus_note", "Intergenic"),
        ]
        for ins in insertion_rows
    ]
    _write_sanitized_csv(os.path.join(tg_dir, "transgene_insertions.csv"), ins_headers, ins_table_rows)
    _write_tsv(os.path.join(tg_dir, "transgene_insertions.tsv"), ins_headers, ins_table_rows)

    n_pass = sum(1 for r in tdna_rows if r["verdict"] == "PASS")
    n_warn = sum(1 for r in tdna_rows if r["verdict"] == "WARNING")
    n_fail = sum(1 for r in tdna_rows if r["verdict"] == "FAIL")

    summary: dict[str, Any] = {
        "mode": "transgene",
        "n_samples": len(samples),
        "n_transgene_free": n_pass,
        "n_warning": n_warn,
        "n_transgene_present": n_fail,
        "n_detected_elements": len(element_rows),
        "n_insertion_loci": len(insertion_rows),
        "has_fastq_inputs": bool(fastq_tasks),
        "aligned_bams": aligned_map,
        "wt_subtracted": bool(wt_records),
        "tdna_screening": tdna_rows,
        "insertion_loci": insertion_rows,
        "detected_elements": element_rows,
        "transgene_panel_info": {
            "enabled": use_builtin_panel,
            "n_elements": len(active_builtin_seqs),
            "deduped_builtin_elements": deduped_builtin_ids,
            "host_excluded_builtin_ids": host_excluded_builtin_ids,
            "overlapping_pairs": panel_overlap_pairs,
            "categories": sorted({e["category"] for e in get_builtin_transgene_elements(include_sequence=False)}) if use_builtin_panel else [],
        },
        "wt_panel_hits": (tdna_rows[0].get("wt_panel_hits") or []) if tdna_rows else [],
        "host_homolog_regions": host_homolog_regions,
        "host_excluded_builtin_ids": host_excluded_builtin_ids,
        "custom_vector_annotations": vector_annotations,
    }

    plot_paths = generate_transgene_plots(
        summary,
        plots_dir,
        out_format=str(cfg.get("out_format") or "png"),
        dpi=int(cfg.get("dpi") or 300),
    )
    summary["plots"] = [os.path.basename(p) for p in plot_paths]

    with open(os.path.join(tg_dir, "transgene_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(
            {
                "mode": "transgene",
                "n_samples": summary["n_samples"],
                "n_transgene_free": summary["n_transgene_free"],
                "n_transgene_present": summary["n_transgene_present"],
                "n_detected_elements": summary["n_detected_elements"],
                "n_insertion_loci": summary["n_insertion_loci"],
                "n_variants_kept": summary["n_detected_elements"],
                "candidate_regions": [],
            },
            fh,
            ensure_ascii=False,
            indent=2,
        )
    return summary


def ensure_transgene_demo_dataset(demo_dir: str) -> dict[str, Any]:
    """在本地生成一套 4 株水稻转基因与 T-DNA 检测离线演示数据集（含插入位点、元件残留与骨架污染）。"""
    os.makedirs(demo_dir, exist_ok=True)
    ref_fa = os.path.join(demo_dir, "mini_rice_ref.fa")
    gff_p = os.path.join(demo_dir, "mini_rice.gff3")
    vec_fa = os.path.join(demo_dir, "pYL_vector.fa")

    rng = random.Random(20261220)
    def _rand_seq(n: int) -> str:
        return "".join(rng.choice("ACGT") for _ in range(n))

    c1_s = _rand_seq(4000)
    c2_s = _rand_seq(4000)
    builtin_demo = get_builtin_transgene_seqs()
    vec_buf = list(_rand_seq(2400))
    for elem_id, offset in (("NOS_Terminator", 240), ("CaMV_35S_Promoter", 540), ("HPTII_HygR", 1320)):
        eseq = builtin_demo.get(elem_id, "")
        if eseq and offset + len(eseq) <= len(vec_buf):
            vec_buf[offset : offset + len(eseq)] = list(eseq)
    vec_s = "".join(vec_buf)

    with open(ref_fa, "w", encoding="utf-8") as fh:
        fh.write(f">Chr1\n{c1_s}\n>Chr2\n{c2_s}\n")
    with open(vec_fa, "w", encoding="utf-8") as fh:
        fh.write(f">pYL_Vector\n{vec_s}\n")
    with open(gff_p, "w", encoding="utf-8") as fh:
        fh.write("##gff-version 3\n")
        fh.write("Chr1\tMSU7\tgene\t800\t1400\t.\t+\t.\tID=LOC_Os09g26999;Name=OsDEP1\n")
        fh.write("Chr2\tMSU7\tgene\t1000\t1600\t.\t+\t.\tID=LOC_Os06g04200;Name=OsWx\n")

    def _sam_rec(qname: str, flag: int, rname: str, pos: int, cigar: str, seq: str, rnext: str = "=", pnext: int = 0, sa: str = "") -> str:
        extra = f"\tSA:Z:{sa}" if sa else ""
        return f"{qname}\t{flag}\t{rname}\t{pos}\t60\t{cigar}\t{rnext}\t{pnext}\t0\t{seq}\t{'I'*len(seq)}{extra}\n"

    def _write_line(fname: str, mode_kind: str) -> str:
        p = os.path.join(demo_dir, fname)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("@HD\tVN:1.6\tSO:coordinate\n@SQ\tSN:Chr1\tLN:4000\n@SQ\tSN:Chr2\tLN:4000\n@SQ\tSN:pYL_Vector\tLN:2400\n")
            for eid, eseq in builtin_demo.items():
                fh.write(f"@SQ\tSN:{eid}\tLN:{len(eseq)}\n")
            rid = 0
            # 宿主背景读段
            for i in range(6):
                rid += 1
                fh.write(_sam_rec(f"bg_{rid}", 99, "Chr1", 900 + i * 20, "100M", c1_s[899 : 999]))
            if mode_kind == "full_tdna":
                for start in range(1, 2201, 120):
                    frag = vec_s[start - 1 : start - 1 + 120]
                    if len(frag) >= 80:
                        for _ in range(3):
                            rid += 1
                            fh.write(_sam_rec(f"td_{rid}", 99, "pYL_Vector", start, f"{len(frag)}M", frag))
                # 跨界分裂读段定位到 Chr1:1050 (OsDEP1 内)
                for _ in range(6):
                    rid += 1
                    fh.write(_sam_rec(f"junc_{rid}", 99, "pYL_Vector", 10, "60M40S", vec_s[9:109], rnext="Chr1", pnext=1050, sa="Chr1,1050,+,60S40M,60,0;"))
            elif mode_kind == "backbone_only":
                nos_s = builtin_demo.get("NOS_Terminator", "")
                bb_s = builtin_demo.get("pVS1_STA_REP_Backbone", "")
                for _ in range(5):
                    rid += 1
                    fh.write(_sam_rec(f"nos_{rid}", 99, "NOS_Terminator", 1, f"{len(nos_s)}M", nos_s))
                for _ in range(4):
                    rid += 1
                    fh.write(_sam_rec(f"bb_{rid}", 99, "pVS1_STA_REP_Backbone", 1, f"{len(bb_s)}M", bb_s))
                for _ in range(4):
                    rid += 1
                    fh.write(_sam_rec(f"junc_{rid}", 99, "NOS_Terminator", 1, "60M40S", nos_s[:100], rnext="Chr2", pnext=1250, sa="Chr2,1250,+,60S40M,60,0;"))
        return p

    wt_sam = _write_line("WT_Control.sam", "clean")
    s1 = _write_line("Line_T1_01.sam", "clean")
    s2 = _write_line("Line_T1_02.sam", "full_tdna")
    s3 = _write_line("Line_T1_03.sam", "backbone_only")
    s4 = _write_line("Line_T1_04.sam", "clean")

    return {
        "name": "Demo_Rice_Transgene_4Lines",
        "mode": "transgene",
        "ref_path": ref_fa,
        "gff_path": gff_p,
        "vector_fasta_path": vec_fa,
        "use_builtin_tdna_panel": True,
        "wt_alignment_path": wt_sam,
        "samples": [
            {"name": "Line_T1_01", "alignment_path": s1},
            {"name": "Line_T1_02", "alignment_path": s2},
            {"name": "Line_T1_03", "alignment_path": s3},
            {"name": "Line_T1_04", "alignment_path": s4},
        ],
        "out_format": "png",
        "dpi": 150,
    }
