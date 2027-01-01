"""独立子进程分析执行器：安全运行 VCF 样本抽取与 mutmap.run_plot_pipeline。"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import traceback
from typing import Any

from app.upstream_pipeline import (
    _decode_wsl_output,
    archive_vcf_file,
    copy_vcf_atomic,
    can_use_wsl_fast_tmp,
    choose_upstream_work_dir,
    generate_upstream_bundle,
    resolve_safe_parallel_samples,
    win_to_wsl_path,
)
from app.wsl_transport import bash_command, bash_input
from app.vcf_utils import prepare_two_sample_vcf, synthesize_ref_parent_vcf


def _parse_auto_int(value: str | int) -> object:
    if isinstance(value, int):
        return value
    s = str(value).strip().lower()
    if s == "" or s == "auto":
        return "auto"
    return int(float(s))


def emit_stage(stage: str, message: str) -> None:
    print(f"@@STAGE:{stage}@@ {message}", flush=True)


def _run_wsl_script_via_stdin(
    script_content: str,
    distro: str = "",
    *,
    wsl_exe: str = "wsl",
    require_done: bool = False,
) -> int:
    """执行完整的 stdin 脚本。命令行不含 shell 语句，也不需要临时脚本文件。"""
    payload = bash_input(script_content)
    cmd = bash_command(distro, wsl_exe)
    print(
        "[上游 WSL2] Windows stdin → bash -s，直接执行，无需临时脚本；"
        "不再依赖 /mnt/<安装盘>/... 路径。输入文件和工作盘仍须在 WSL 中可访问。",
        flush=True,
    )
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=-1,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.stdin is None or proc.stdout is None:
        proc.kill()
        raise RuntimeError("无法建立 WSL 脚本输入/日志管道。")

    finished = False
    writer_errors: list[BaseException] = []

    def _feed_script() -> None:
        try:
            if proc.stdin.write(payload) != len(payload):
                raise OSError("上游脚本传输不完整")
            proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            writer_errors.append(exc)
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass

    writer = threading.Thread(target=_feed_script, name="phenobsa-wsl-script-stdin", daemon=True)
    writer.start()
    try:
        for raw_line in iter(proc.stdout.readline, b""):
            # WSL startup diagnostics can be UTF-16LE, unlike Bash output.
            if b"\x00" in raw_line and raw_line.endswith(b"\n") and len(raw_line) % 2:
                if proc.stdout.peek(1)[:1] == b"\x00":
                    raw_line += proc.stdout.read(1)
            line = _decode_wsl_output(raw_line).rstrip("\r\n")
            if line.startswith("@@UPSTAGE:done@@"):
                finished = True
            print(line, flush=True)
    finally:
        try:
            proc.stdout.close()
        except OSError:
            pass
        rc = proc.wait()
        writer.join(timeout=30)

    if writer.is_alive():
        writer_errors.append(TimeoutError("WSL 脚本传输未结束"))
    if writer_errors:
        print(f"[上游 WSL2] 脚本输入管道提示：{writer_errors[0]}", flush=True)
        if rc == 0:
            raise RuntimeError("WSL 已返回成功，但脚本输入管道报告异常；为防止空跑，任务已停止。")
    if rc == 0 and require_done and not finished:
        raise RuntimeError("WSL 提前退出，未收到 VCF 完成标记。已停止读取输出，请检查下方日志。")
    return rc


from app.runtime_helpers import _find_posix_bash, _wsl_host_memory_hint


def _run_local_bash_script_via_stdin(
    script_content: str,
    *,
    require_done: bool = False,
) -> int:
    """在 macOS / Linux 本机通过标准输入直接运行上游 Bash 脚本（保留同一进程组以便中止清理）。"""
    payload = bash_input(script_content)
    bash_bin = _find_posix_bash()
    cmd = [bash_bin, "--noprofile", "--norc", "-s", "--"]
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=-1,
    )
    if proc.stdin is None or proc.stdout is None:
        proc.kill()
        raise RuntimeError("无法建立本机 Bash 执行管道。")

    writer_errors: list[Exception] = []
    finished = False

    def _feed_script() -> None:
        try:
            proc.stdin.write(payload)
            proc.stdin.flush()
        except OSError as exc:
            writer_errors.append(exc)
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass

    writer = threading.Thread(target=_feed_script, name="seqfree-local-bash-stdin", daemon=True)
    writer.start()
    try:
        for raw_line in iter(proc.stdout.readline, b""):
            line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
            if line.startswith("@@UPSTAGE:done@@"):
                finished = True
            print(line, flush=True)
    finally:
        try:
            proc.stdout.close()
        except OSError:
            pass
        rc = proc.wait()
        writer.join(timeout=30)

    if writer.is_alive():
        writer_errors.append(TimeoutError("本机 Bash 脚本传输未结束"))
    if writer_errors:
        print(f"[上游本机 Bash] 脚本输入管道提示：{writer_errors[0]}", flush=True)
        if rc == 0:
            raise RuntimeError("本机 Bash 已返回成功，但脚本输入管道报告异常；为防止空跑，任务已停止。")
    if rc == 0 and require_done and not finished:
        raise RuntimeError("本机 Bash 提前退出，未收到 VCF 完成标记。已停止读取输出，请检查下方日志。")
    return rc


def _file_signature(path):
    if not path:
        return None
    cleaned = str(path).strip().strip('"').strip("'")
    if not cleaned:
        return None
    path = os.path.abspath(cleaned)
    try:
        st = os.stat(path)
        # A bounded content fingerprint catches ordinary same-size/same-mtime replacements.
        # Large files are sampled; this is not a complete cryptographic file hash.
        h = hashlib.sha256()
        block = 1024 * 1024
        with open(path, "rb") as fh:
            offsets = sorted(set([0, max(0, st.st_size//2-block//2), max(0, st.st_size-block)]))
            for off in offsets:
                fh.seek(off)
                h.update(fh.read(block))
        return [path, st.st_size, st.st_mtime_ns, h.hexdigest()]
    except OSError:
        return [path, None, None]


def _upstream_input_keys(cfg):
    keys = ["ref_path", "sample2_r1", "sample2_r2"]
    if not cfg.get("single_bulk_vs_ref"):
        keys += ["wt_bam_path"] if cfg.get("wt_bam_path") else ["sample1_r1", "sample1_r2"]
    return keys


def _diagnose_upstream_inputs(cfg):
    issues = []
    for k in _upstream_input_keys(cfg):
        raw = cfg.get(k)
        cleaned = str(raw).strip().strip('"').strip("'") if raw else ""
        if not cleaned:
            issues.append(f"{k}: 未设置路径")
            continue
        sig = _file_signature(cleaned)
        if not sig or len(sig) != 4:
            issues.append(f"{k}: 文件缺失或不可读 ({os.path.basename(cleaned)})")
        elif not sig[1]:
            issues.append(f"{k}: 文件为空 (0 bytes, {os.path.basename(cleaned)})")
    return issues


def _compare_input_stamps(before, after):
    if before is None:
        return "mismatch", "启动前输入指纹为空"
    if after is None:
        return "mismatch", "结束时有输入文件缺失、为空或不可读"
    if before == after:
        return "match", ""
    if before.get("options") != after.get("options"):
        b_opts = before.get("options") or {}
        a_opts = after.get("options") or {}
        changed_opts = sorted({k for k in set(b_opts) | set(a_opts) if b_opts.get(k) != a_opts.get(k)})
        return "mismatch", f"运行参数变更：{', '.join(changed_opts)}"
    b_files = before.get("inputs") or {}
    a_files = after.get("inputs") or {}
    if set(b_files.keys()) != set(a_files.keys()):
        return "mismatch", "输入文件项发生变化"
    mtime_only_keys = []
    mismatch_details = []
    for k in sorted(b_files.keys()):
        bs = b_files.get(k)
        asig = a_files.get(k)
        if bs == asig:
            continue
        name = os.path.basename(str((asig or bs or [k])[0]))
        if not bs or not asig or len(bs) != 4 or len(asig) != 4:
            mismatch_details.append(f"{k}({name}: 不可读)")
        elif bs[0] != asig[0]:
            mismatch_details.append(f"{k}({name}: 路径变化)")
        elif bs[1] != asig[1]:
            mismatch_details.append(f"{k}({name}: 大小变化 {bs[1]}→{asig[1]})")
        elif bs[3] != asig[3]:
            mismatch_details.append(f"{k}({name}: 内容指纹变化)")
        elif bs[2] != asig[2]:
            mtime_only_keys.append(f"{k}({name})")
    if mismatch_details:
        return "mismatch", "、".join(mismatch_details)
    if mtime_only_keys:
        return "mtime_only", "、".join(mtime_only_keys)
    return "match", ""


def _upstream_input_stamp(cfg):
    # Read at most three 1 MiB blocks per file, including the middle and tail.
    keys = _upstream_input_keys(cfg)
    files = {k: _file_signature(cfg.get(k)) for k in keys}
    if any(not sig or len(sig) != 4 or not sig[1] for sig in files.values()):
        return None
    options = ("mode", "single_bulk_vs_ref", "data_type", "run_fastp", "aligner", "force_aligner",
               "min_mq", "min_bq", "adjust_mq", "skip_indels", "fastp_strict_order", "keep_clean_fastq",
               "conda_env", "wsl_distro", "vcf_name")
    return {"inputs": files, "options": {k: cfg.get(k) for k in options}}


# _wsl_host_memory_hint 已抽离至 app.runtime_helpers（顶部已 re-export 保持兼容）


def _verified_output(path, cfg):
    from app.vcf_utils import inspect_vcf
    vcf = _file_signature(path)
    if not vcf or len(vcf) != 4 or not vcf[1]:
        raise ValueError(f"未找到完整的上游 VCF 文件 {path}")
    idx = next((x for x in (path + ".tbi", path + ".csi")
                if os.path.isfile(x) and os.path.getsize(x) > 0), None)
    signature = _file_signature(idx)
    if not signature or len(signature) != 4:
        raise ValueError(f"上游 VCF 索引缺失或不可读 {path}")
    info = inspect_vcf(path, max_scan_records=5)
    expected = 1 if cfg.get("single_bulk_vs_ref") else 2
    if len(info["samples"]) != expected or not info["can_run_single_bulk"]:
        raise ValueError(f"上游 VCF 需要 {expected} 列样本及有效的 GT、AD 记录，请检查变异检测日志。")
    return {"vcf": vcf, "index": signature}


def _save_upstream_checkpoint(job_dir, cfg, stamp, path):
    output = _verified_output(path, cfg)
    current_stamp = _upstream_input_stamp(cfg)
    status, detail = _compare_input_stamps(stamp, current_stamp)
    if status == "mismatch":
        raise ValueError(f"上游输入文件在计算期间发生变化或已不可读（{detail}）。请检查后重新提交。")
    if status == "mtime_only":
        print(
            f"[校验提醒] 上游输入文件仅修改时间戳变化，大小与内容指纹完全一致（{detail}）；已更新校验指纹并保留本次 VCF 成果。",
            flush=True,
        )
        saved_stamp = current_stamp
    else:
        saved_stamp = stamp
    dest = os.path.join(job_dir, "upstream", "verified_vcf.json")
    with open(dest + ".tmp", "w", encoding="utf-8") as fh:
        json.dump({"version": 1, "source": saved_stamp, "output": output}, fh, ensure_ascii=False)
    os.replace(dest + ".tmp", dest)


def verified_upstream_vcf(job_dir, cfg, expected_path=None):
    """Only a successfully published checkpoint from this job permits a direct skip."""
    data = _read_object(os.path.join(job_dir, "upstream", "verified_vcf.json"))
    if not data or data.get("version") != 1 or not data.get("source"):
        return None
    try:
        path = data["output"]["vcf"][0]
        if expected_path and os.path.normcase(os.path.abspath(expected_path)) != os.path.normcase(path):
            return None
        status, _ = _compare_input_stamps(data["source"], _upstream_input_stamp(cfg))
        if status == "mismatch":
            return None
        return path if _verified_output(path, cfg) == data["output"] else None
    except (KeyError, IndexError, TypeError, ValueError, OSError, EOFError):
        return None


def _compute_stage_fingerprint(active_vcf: str, cfg: dict[str, Any]) -> str:
    from app import __version__
    # Use the source VCF, never the mtime of a regenerated compressed subset.
    params = {k: v for k, v in cfg.items() if k not in {"name", "resume_work_dir", "resume_vcf_path"}}
    # 1.3.21 / 1.3.22 change job control/packaging only. The computation schema is identical.
    schema = "1.3.20" if __version__ in ("1.3.21", "1.3.22") else __version__
    payload = [schema, _file_signature(active_vcf), _file_signature(cfg.get("gff_path")),
               _file_signature(cfg.get("ref_path")), _file_signature(cfg.get("wt_vcf_path")),
               _file_signature(cfg.get("ref_genome_path")), _file_signature(cfg.get("query_genome_path")), params]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _read_object(path):
    try:
        with open(path, encoding="utf-8") as fh:
            obj = json.load(fh)
        return obj if isinstance(obj, dict) else None
    except (OSError, ValueError):
        return None


def _load_stage_checkpoints(out_dir: str, fingerprint: str) -> dict[str, Any]:
    ckpt_path = os.path.join(out_dir, ".stage_checkpoints.json")
    if os.path.isfile(ckpt_path):
        try:
            with open(ckpt_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and data.get("fingerprint") == fingerprint and isinstance(data.get("stages"), dict):
                return data
        except Exception:
            pass
    return {"fingerprint": fingerprint, "stages": {}}


def _save_stage_checkpoints(out_dir: str, ckpt: dict[str, Any]) -> None:
    ckpt_path = os.path.join(out_dir, ".stage_checkpoints.json")
    tmp_path = ckpt_path + ".tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(ckpt, fh, ensure_ascii=False, indent=2)
        os.replace(tmp_path, ckpt_path)
    except OSError:
        pass


def _store_single_bulk_qc(out_dir, audit):
    """Merge the background check into the same QC file read by both reports."""
    path = os.path.join(out_dir, "qc", "qc_metrics.json")
    qc = _read_object(path)
    if qc is None:
        raise ValueError("无法读取质控指标文件 qc_metrics.json")
    diag = qc.setdefault("diagnostics", {})
    if isinstance(diag, dict):
        rows = diag.get("warnings") or []
    elif isinstance(diag, list):
        rows = diag
    else:
        raise ValueError("质控文件中 diagnostics 的格式异常")
    rows = [r for r in rows if not isinstance(r,dict) or r.get("code") not in
            ("SINGLE_BULK_BACKGROUND_MISMATCH", "SINGLE_BULK_VS_REF_MODE")]
    if audit.get("high_background_warning"):
        entry = dict(level="warning", code="SINGLE_BULK_BACKGROUND_MISMATCH",
                     message=audit["warning_zh"], message_en=audit["warning_en"])
    else:
        pct = round(float(audit.get("fixed_alt_ratio",0))*100,1)
        flag = bool(audit.get("ems_only"))
        entry = dict(level="info", code="SINGLE_BULK_VS_REF_MODE",
                     message=f"无亲本单混池。EMS 过滤{'开启' if flag else '关闭'}，固定 ALT 位点占比 {pct}%。",
                     message_en=f"Single bulk vs reference. EMS filter {'on' if flag else 'off'}. Fixed ALT sites {pct}%.")
    rows.insert(0,entry)
    if isinstance(diag, dict):
        diag["warnings"] = rows
    else:
        qc["diagnostics"] = rows
    qc["single_bulk_audit"] = audit
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(qc, fh, ensure_ascii=False, indent=2)
    os.replace(path + ".tmp", path)


def main() -> int:
    if len(sys.argv) < 2:
        sys.stderr.write("Usage: python -m app.worker <job_payload.json>\n")
        return 2

    payload_path = sys.argv[1]
    with open(payload_path, "r", encoding="utf-8") as fh:
        payload = json.load(fh)

    cfg = payload["config"]
    job_dir = payload["job_dir"]
    out_dir = payload["out_dir"]
    os.makedirs(out_dir, exist_ok=True)
    warnings_list: list[dict[str, str]] = []

    def _record_warning(module: str, msg: str) -> None:
        warnings_list.append({"module": module, "message": msg})
        print(f"@@WARNING:{module}|{msg}@@", flush=True)

    # 若为 WSL2 端到端 Raw/Clean Data 任务，先在 WSL2 中跑完上游 FASTQ -> VCF（支持热重启与断点续跑）
    if cfg.get("job_type") == "fastq_wsl":
        resume_vcf = (cfg.get("resume_vcf_path") or "").strip()
        if resume_vcf and verified_upstream_vcf(job_dir, cfg, resume_vcf):
            print(f"[热重启续跑] 检测到已生成的完整上游 VCF，直接跳过比对与变异检测，衔接下游定位与表型分析：{resume_vcf}", flush=True)
            print("@@UPSTAGE:done@@", flush=True)
            print(f"@@UPSTREAM_VCF:{resume_vcf}@@", flush=True)
            produced_vcf = resume_vcf
        else:
            is_win = (sys.platform == "win32")
            target_env = "wsl" if is_win else "local_posix"
            if is_win:
                emit_stage("upstream", "正在生成上游测序脚本并通过 WSL2 执行（FASTQ → VCF）...")
            else:
                emit_stage("upstream", "正在生成上游测序脚本并在本机生信环境执行（FASTQ → VCF）...")
            if resume_vcf:
                print("[续跑] VCF 或输入在校验后发生变化，将重新核对上游断点。", flush=True)
            input_stamp = _upstream_input_stamp(cfg)
            if input_stamp is None:
                issues = _diagnose_upstream_inputs(cfg)
                detail = "；".join(issues) if issues else "未知原因"
                print(
                    f"[ERROR] 启动前校验失败：上游输入文件缺失、为空或不可读（{detail}）。请检查路径后重新提交。",
                    flush=True,
                )
                return 1
            up_dir = os.path.join(job_dir, "upstream")
            default_work = os.path.join(up_dir, "work")
            hint_paths = [
                cfg.get("sample1_r1"),
                cfg.get("sample1_r2"),
                cfg.get("wt_bam_path"),
                cfg.get("sample2_r1"),
                cfg.get("sample2_r2"),
                cfg.get("ref_path"),
            ]
            resume_work = (cfg.get("resume_work_dir") or "").strip()
            if resume_work and os.path.isdir(resume_work):
                chosen_work = resume_work
                print(f"[热重启续跑] 复用既有上游工作目录（自动跳过已完成的索引、BAM 与变异分块）：{chosen_work}", flush=True)
            else:
                chosen_work, space_notice = choose_upstream_work_dir(
                    default_work_dir=default_work,
                    job_id=payload.get("job_id") or os.path.basename(job_dir),
                    hint_paths=[p for p in hint_paths if p],
                    preferred_drive=cfg.get("work_drive"),
                )
                if space_notice:
                    print(space_notice, flush=True)
            print(f"@@WORK_DIR:{chosen_work}@@", flush=True)

            s1_active_paths = (
                [p for p in (cfg.get("sample1_r1"), cfg.get("sample1_r2")) if p]
                if (not cfg.get("wt_bam_path") and not cfg.get("single_bulk_vs_ref"))
                else []
            )
            s2_active_paths = [p for p in (cfg.get("sample2_r1"), cfg.get("sample2_r2")) if p]
            eff_parallel, parallel_notice = resolve_safe_parallel_samples(
                bool(cfg.get("parallel_samples", True)),
                s1_active_paths,
                s2_active_paths,
                work_dir=chosen_work,
                target_env=target_env,
                force_parallel=bool(cfg.get("force_parallel_samples", False)),
            )
            if parallel_notice:
                print(parallel_notice, flush=True)

            use_fast_tmp, fast_tmp_notice = can_use_wsl_fast_tmp(
                sample1_paths=s1_active_paths,
                sample2_paths=s2_active_paths,
                distro=(cfg.get("wsl_distro") or "").strip() or None,
                parallel_samples=eff_parallel,
            )
            print(fast_tmp_notice, flush=True)

            up_cfg = dict(cfg)
            up_cfg["target_env"] = target_env
            up_cfg["out_dir"] = chosen_work
            up_cfg["use_native_fast_tmp"] = use_fast_tmp
            up_cfg["parallel_samples"] = eff_parallel
            bundle = generate_upstream_bundle(up_dir, up_cfg)
            if bundle.get("aligner_notice"):
                print(f"[比对器保护] {bundle['aligner_notice']}", flush=True)
            if bundle.get("exome_notice"):
                print(f"[外显子捕获] {bundle['exome_notice']}", flush=True)
            distro = (cfg.get("wsl_distro") or "").strip() if is_win else ""
            # 记录运行时信息，供取消任务时精准终止进程树。
            try:
                pid_file_path = (
                    win_to_wsl_path(os.path.join(chosen_work, ".phenobsa.pid"))
                    if is_win
                    else os.path.join(chosen_work, ".phenobsa.pid")
                )
                with open(os.path.join(job_dir, "wsl_runtime.json"), "w", encoding="utf-8") as fh:
                    json.dump({
                        "execution_mode": target_env,
                        "distro": distro,
                        "work_dir": chosen_work,
                        "wsl_work_dir": win_to_wsl_path(chosen_work) if is_win else chosen_work,
                        "pid_file": pid_file_path,
                        "script_transport": "bash_stdin_direct",
                    }, fh, ensure_ascii=False, indent=2)
            except OSError:
                pass

            # 优先使用刚生成的内存脚本内容；不要求 WSL 能访问软件安装所在的 D:/C: 盘。
            script_content = bundle.get("script_content")
            if not isinstance(script_content, str) or not script_content.strip():
                run_script_path = bundle.get("run_script_path") or ""
                if run_script_path and os.path.isfile(run_script_path):
                    with open(run_script_path, "r", encoding="utf-8-sig", errors="strict") as fh:
                        script_content = fh.read()
            if not isinstance(script_content, str) or not script_content.strip():
                raise FileNotFoundError(
                    "上游脚本未能生成：run_upstream_bsa.sh 不存在且内存脚本内容为空。"
                )
            script_sha = hashlib.sha256(script_content.encode("utf-8")).hexdigest()
            if is_win:
                print(
                    f"[上游 WSL2] 已生成 run_upstream_bsa.sh（{len(script_content.encode('utf-8')):,} bytes；"
                    f"SHA-256 {script_sha[:16]}…）。将通过标准输入直接交给 WSL 中的 Bash。",
                    flush=True,
                )
                try:
                    rc = _run_wsl_script_via_stdin(script_content, distro, require_done=True)
                except FileNotFoundError:
                    print("[ERROR] 未找到 wsl.exe。请从首页检查 WSL2 安装状态。", flush=True)
                    return 1
                if rc != 0:
                    print(f"[ERROR] WSL2 上游流程已停止（退出码 {rc}）。", flush=True)
                    hint = _wsl_host_memory_hint()
                    if hint:
                        print(f"[诊断] {hint}", flush=True)
                    return 1
            else:
                print(
                    f"[上游本机 Bash] 已生成 run_upstream_bsa.sh（{len(script_content.encode('utf-8')):,} bytes；"
                    f"SHA-256 {script_sha[:16]}…）。正在本机生信环境直接执行。",
                    flush=True,
                )
                rc = _run_local_bash_script_via_stdin(script_content, require_done=True)
                if rc != 0:
                    print(f"[ERROR] 本机上游流程已停止（退出码 {rc}）。", flush=True)
                    return 1

            produced_vcf = bundle["expected_vcf_path"]
            _verified_output(produced_vcf, cfg)

            # 若上游在大容量非 C 盘运行，将轻量标准 VCF、索引与质控日志镜像回任务目录，方便归档与复用
            if os.path.normcase(os.path.abspath(chosen_work)) != os.path.normcase(os.path.abspath(default_work)):
                local_vcf_dir = os.path.join(default_work, "vcf")
                try:
                    os.makedirs(local_vcf_dir, exist_ok=True)
                    local_vcf = os.path.join(local_vcf_dir, os.path.basename(produced_vcf))
                    copy_vcf_atomic(produced_vcf, local_vcf)
                    produced_vcf = local_vcf
                    print(f"[空间保护] 已回传 VCF 至 {local_vcf}，中间 BAM 保留于 {chosen_work}。", flush=True)
                except OSError as exc:
                    _record_warning("VCF 回传", f"任务盘复制失败，继续使用工作盘上的完整文件 {produced_vcf}。{exc}")
                for sub in ("qc", "logs"):
                    src_sub = os.path.join(chosen_work, sub)
                    if os.path.isdir(src_sub):
                        try:
                            shutil.copytree(src_sub, os.path.join(default_work, sub), dirs_exist_ok=True)
                        except OSError as exc:
                            _record_warning("日志回传", f"请从原目录查看 {src_sub}。{exc}")

            _save_upstream_checkpoint(job_dir, cfg, input_stamp, produced_vcf)
            for qc_cand in (
                os.path.join(default_work, "qc", "exome_qc.json"),
                os.path.join(chosen_work, "qc", "exome_qc.json"),
            ):
                if os.path.isfile(qc_cand):
                    try:
                        shutil.copy2(qc_cand, os.path.join(out_dir, "exome_qc.json"))
                    except OSError:
                        pass
                    break
            print(f"@@UPSTREAM_VCF:{produced_vcf}@@", flush=True)
            # 自动按材料语义名归档一份到统一 VCF 库（含索引，重名自动加时间戳绝不覆盖旧材料）
            try:
                runs_root = os.path.dirname(os.path.abspath(job_dir))
                archived_vcf = archive_vcf_file(
                    produced_vcf,
                    runs_root,
                    preferred_filename=bundle.get("vcf_filename"),
                )
                print(f"@@UPSTREAM_VCF_ARCHIVE:{archived_vcf}@@", flush=True)
                print(f"[VCF 集中归档] 已按材料名保存至统一目录：{archived_vcf}", flush=True)
            except Exception as arch_exc:
                _record_warning("vcf_archive", str(arch_exc))
                print(f"[VCF 集中归档] 非致命警告：{arch_exc}", flush=True)

        emit_stage("prepare", "正在检查 VCF 样本列和参考信息...")
        cfg["vcf_path"] = produced_vcf
        # v3.2.0: 若上游产出了待测材料 BAM，透传给 W3 靶点核查以区分 UNEDITED 与 NO_COVERAGE
        if cfg.get("mode") == "compare" and not cfg.get("material_bam_path"):
            for bam_dir_cand in (
                os.path.join(chosen_work, "bam"),
                os.path.join(default_work, "bam"),
            ):
                if os.path.isdir(bam_dir_cand):
                    mat_bams = [
                        os.path.join(bam_dir_cand, fn)
                        for fn in sorted(os.listdir(bam_dir_cand))
                        if fn.lower().endswith(".material.markdup.bam")
                    ]
                    if mat_bams:
                        cfg["material_bam_path"] = mat_bams[0]
                        break
        if cfg.get("single_bulk_vs_ref"):
            cfg["sample1_index"] = 0
            cfg["sample2_index"] = 0
            if cfg.get("mode") == "compare":
                cfg["compare_input_mode"] = "single_vcf_vs_ref"
                print(f"[上游 WSL2] 已产出单材料 VCF，将以参考基因组作为野生型对照进入差异位点与表型关联分析：{produced_vcf}", flush=True)
            else:
                print(f"[上游 WSL2] 已产出单混池 VCF（无亲本模式），即将合成参考亲本并进入下游定位：{produced_vcf}", flush=True)
        else:
            cfg["sample1_index"] = 0
            cfg["sample2_index"] = 1
            print(f"[上游 WSL2] 已产出标准双样本 VCF，开始无缝衔接下游全可视化分析：{produced_vcf}", flush=True)

    if cfg.get("mode") == "transgene":
        from app.transgene_analyzer import run_transgene_pipeline
        from app.result_organizer import organize_flat_deliverables

        tg_res = run_transgene_pipeline(cfg=cfg, out_dir=out_dir, job_dir=job_dir, stage_cb=emit_stage)
        emit_stage("finalize", "正在校验结果文件完整性并写入任务摘要...")
        try:
            organize_flat_deliverables(job_dir, out_dir, cfg)
        except Exception as exc:
            _record_warning("result_organizer", str(exc))
        meta_out = os.path.join(job_dir, "worker_result.json")
        with open(meta_out + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "mode": "transgene",
                    "n_samples": tg_res.get("n_samples", 0),
                    "n_transgene_free": tg_res.get("n_transgene_free", 0),
                    "n_transgene_present": tg_res.get("n_transgene_present", 0),
                    "n_detected_elements": tg_res.get("n_detected_elements", 0),
                    "n_insertion_loci": tg_res.get("n_insertion_loci", 0),
                    "warnings": warnings_list,
                },
                fh,
                ensure_ascii=False,
                indent=2,
            )
        os.replace(meta_out + ".tmp", meta_out)
        emit_stage("done", "转基因与 T-DNA 检测报告生成完毕！")
        return 0

    is_two_genomes = cfg.get("mode") == "compare" and cfg.get("compare_input_mode") == "two_genomes"
    two_genome_fp = ""
    if is_two_genomes:
        from app.genome_compare import run_genome_pair_alignment

        two_genome_fp = _compute_stage_fingerprint(
            "",
            {k: v for k, v in cfg.items() if k not in {"vcf_path", "ref_path"}},
        )
        previous_tg = _read_object(os.path.join(out_dir, ".stage_checkpoints.json")) or {}
        existing_diff_vcf = os.path.join(out_dir, "compare", "genome_diff.vcf.gz")
        existing_stats = os.path.join(out_dir, "compare", "genome_alignment_stats.json")
        if (
            previous_tg.get("two_genome_fp") == two_genome_fp
            and os.path.isfile(existing_diff_vcf)
            and os.path.getsize(existing_diff_vcf) > 0
            and os.path.isfile(existing_stats)
        ):
            print(
                f"[热重启续跑] 检测到已完成的双基因组比对结果，直接复用并衔接下游注释与分析：{existing_diff_vcf}",
                flush=True,
            )
            cfg["vcf_path"] = existing_diff_vcf
        else:
            if previous_tg.get("fingerprint") or previous_tg.get("two_genome_fp"):
                import glob as _glob
                import shutil as _shutil
                from uuid import uuid4
                archive = os.path.join(job_dir, "previous_out_" + uuid4().hex[:10])
                try:
                    os.rename(out_dir, archive)
                except PermissionError as exc:
                    raise PermissionError(
                        f"续跑归档旧结果目录失败（文件正被占用，请先关闭 Excel、PDF/图片预览或正在进行的下载后重试）：{out_dir}"
                    ) from exc
                os.makedirs(out_dir, exist_ok=True)
                old_archives = sorted(_glob.glob(os.path.join(job_dir, "previous_out_*")), key=os.path.getmtime, reverse=True)
                for stale in old_archives[1:]:
                    try:
                        _shutil.rmtree(stale, ignore_errors=True)
                    except Exception:
                        pass
                print(f"[续跑] 输入或参数变化，旧输出已保留在 {archive}。本次重新比对双基因组。", flush=True)
            g_res = run_genome_pair_alignment(cfg=cfg, out_dir=out_dir, job_dir=job_dir, stage_cb=emit_stage)
            cfg["vcf_path"] = g_res["vcf_path"]

        cfg["ref_path"] = cfg.get("ref_genome_path") or cfg.get("ref_path")
        cfg["sample1_index"] = 0
        cfg["sample2_index"] = 1
        stage_fp = _compute_stage_fingerprint(cfg["vcf_path"], cfg)
        _save_stage_checkpoints(out_dir, {"fingerprint": stage_fp, "two_genome_fp": two_genome_fp, "stages": {}})
    else:
        stage_fp = _compute_stage_fingerprint(cfg["vcf_path"], cfg)
        previous = _read_object(os.path.join(out_dir, ".stage_checkpoints.json")) or {}
        previous_fp = previous.get("fingerprint")
        if previous_fp and previous_fp != stage_fp:
            import glob as _glob
            import shutil as _shutil
            from uuid import uuid4
            archive = os.path.join(job_dir, "previous_out_" + uuid4().hex[:10])
            try:
                os.rename(out_dir, archive)
            except PermissionError as exc:
                raise PermissionError(
                    f"续跑归档旧结果目录失败（文件正被占用，请先关闭 Excel、PDF/图片预览或正在进行的下载后重试）：{out_dir}"
                ) from exc
            os.makedirs(out_dir, exist_ok=True)
            # 仅保留最近 1 份历史归档目录，避免多次续跑后磁盘持续膨胀
            old_archives = sorted(_glob.glob(os.path.join(job_dir, "previous_out_*")), key=os.path.getmtime, reverse=True)
            for stale in old_archives[1:]:
                try:
                    _shutil.rmtree(stale, ignore_errors=True)
                except Exception:
                    pass
            print(f"[续跑] 输入或参数变化，旧输出已保留在 {archive}。本次重新计算。", flush=True)
        if cfg.get("mode") == "compare":
            _save_stage_checkpoints(out_dir, {"fingerprint": stage_fp, "stages": {}})

    # 分支 A：任意材料 / 品种 vs 野生型比较突变与受累基因分析模式
    if cfg.get("mode") == "compare":
        from app.compare_analyzer import run_compare_pipeline
        from app.phenotype_linker import PhenotypeKnowledgeBase, build_genotype_phenotype_analysis

        res = run_compare_pipeline(cfg=cfg, out_dir=out_dir, stage_cb=emit_stage)
        emit_stage("phenotype", "正在关联五物种克隆基因知识库（FunRiceGenes · Oryzabase · TAIR · MaizeGDB）...")
        try:
            proj_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            runs_root = os.path.dirname(os.path.abspath(job_dir))
            kb = PhenotypeKnowledgeBase(project_root=proj_root, runs_dir=runs_root)
            ph = build_genotype_phenotype_analysis(
                out_dir=out_dir,
                mode="compare",
                kb=kb,
                out_format=str(cfg.get("out_format", "png")),
                dpi=int(cfg.get("dpi", 300)),
                stage_cb=emit_stage,
            )
            pk = ph.get("kpi") or {}
            print(
                f"[基因型-表型克隆库关联] 完成：命中 {pk.get('n_cloned_genes', 0)} 个已克隆/性状基因"
                f"（S/A 级高关联 {pk.get('n_sa_genes', 0)} 个，覆盖 {pk.get('n_trait_categories_hit', 0)} 个农艺表型大类）。",
                flush=True,
            )
        except Exception as exc:
            _record_warning("phenotype", str(exc))
            print(f"[基因型-表型克隆库关联] 非致命警告：{exc}", flush=True)
        kpi = res.get("kpi") or {}
        emit_stage("finalize", "正在校验结果文件完整性并写入任务摘要...")
        try:
            from app.result_organizer import organize_flat_deliverables

            organize_flat_deliverables(job_dir, out_dir, cfg)
        except Exception as exc:
            _record_warning("result_organizer", str(exc))
        meta_out = os.path.join(job_dir, "worker_result.json")
        with open(meta_out + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "mode": "compare",
                    "source_fingerprint": stage_fp,
                    "n_variants_kept": kpi.get("n_variants", 0),
                    "n_mutated_genes": kpi.get("n_mutated_genes", 0),
                    "n_coding_genes": kpi.get("n_coding_genes", 0),
                    "n_high_impact": kpi.get("n_high_variants", 0),
                    "warnings": warnings_list,
                },
                fh,
                ensure_ascii=False,
                indent=2,
            )
        os.replace(meta_out + ".tmp", meta_out)
        emit_stage("done", "材料对比突变分析与基因型-表型关联汇总完毕！")
        return 0

    if cfg.get("ref_path"):
        from app.reference_qc import validate_reference
        emit_stage("prepare", "正在核对 VCF/FASTA/GFF3 参考版本和 REF 碱基 / Checking reference compatibility...")
        result = validate_reference([cfg["vcf_path"]], cfg["ref_path"], cfg.get("gff_path"))
        with open(os.path.join(out_dir, "reference_qc.json"), "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=2)
        print(f"[Reference QC] {result['checked_ref']} sampled REF alleles compatible; assembly identity not proven.", flush=True)
    # 分支 B：MutMap / MutMap+ BSA-seq 阶段 1：VCF 预处理与样本列抽取（支持无亲本单混池合成参考亲本）
    emit_stage("prepare", "正在校验输入 VCF 并检查样本列映射...")
    prepared_vcf_path = os.path.join(job_dir, "prepared_input.vcf.gz")
    single_bulk_audit = None
    extracted = False
    ckpt = _load_stage_checkpoints(out_dir, stage_fp)
    done_stages = ckpt.setdefault("stages", {})
    kept_sites = None
    is_single = bool(cfg.get("single_bulk_vs_ref", False))
    audit_path = os.path.join(out_dir, "single_bulk_audit.json")
    if is_single:
        single_bulk_audit = _read_object(audit_path)
    if (done_stages.get("prepared") == "done"
            and ckpt.get("prepared_signature") == _file_signature(prepared_vcf_path)
            and os.path.isfile(prepared_vcf_path) and (not is_single or single_bulk_audit)):
        active_vcf, extracted = prepared_vcf_path, not is_single
        print("[断点续跑] 已校验并复用双样本 VCF。", flush=True)
    elif is_single:
        active_vcf, single_bulk_audit, prep_msg = synthesize_ref_parent_vcf(
            src_vcf=cfg["vcf_path"],
            bulk_sample_idx=int(cfg.get("sample2_index", 0)),
            dst_vcf_gz=prepared_vcf_path,
            ems_only=bool(cfg.get("ems_only", False)),
        )
        print(f"[预处理] {prep_msg}", flush=True)
        if single_bulk_audit.get("high_background_warning"):
            print(f"[背景预警] {single_bulk_audit['warning_zh']}", flush=True)
        with open(os.path.join(out_dir, "single_bulk_audit.json"), "w", encoding="utf-8") as fh:
            json.dump(single_bulk_audit, fh, ensure_ascii=False, indent=2)
    else:
        active_vcf, extracted, prep_msg = prepare_two_sample_vcf(
            src_vcf=cfg["vcf_path"],
            sample1_idx=int(cfg.get("sample1_index", 0)),
            sample2_idx=int(cfg.get("sample2_index", 1)),
            dst_vcf_gz=prepared_vcf_path,
        )
        print(f"[预处理] {prep_msg}", flush=True)

    if active_vcf == prepared_vcf_path:
        done_stages["prepared"] = "done"
        ckpt["prepared_signature"] = _file_signature(prepared_vcf_path)
        _save_stage_checkpoints(out_dir, ckpt)

    # 导入 MutMap 引擎（在子进程中隔离 matplotlib 和 sys.exit）
    from mutmap import PlotConfig, run_plot_pipeline

    mutmap_plus = cfg.get("mode") == "mutmap_plus"
    no_auto = not bool(cfg.get("auto_params", True))

    gff_path = (cfg.get("gff_path") or "").strip() or None
    ref_path = (cfg.get("ref_path") or "").strip() or None
    if gff_path and not ref_path:
        raise ValueError("启用 GFF3/GTF 基因注释时，必须同时指定参考基因组 FASTA 文件。")

    if not gff_path:
        emit_stage("annotate_skip", "未提供 GFF3/GTF，跳过内置基因注释步骤。")

    eff_max_depth = _parse_auto_int(cfg.get("max_depth", "auto"))
    if str(cfg.get("capture_mode", "wgs")).strip().lower() == "exome" and eff_max_depth is None:
        eff_max_depth = 2000
        print("[外显子捕获适配] 已自动将下游 max_depth 放宽至 2000，避免核心外显子高深度真实突变被按 WGS 阈值误过滤。", flush=True)

    plot_cfg = PlotConfig(
        vcf=active_vcf,
        out=out_dir,
        ref=ref_path,
        gff=gff_path,
        n_bulk=int(cfg.get("n_bulk", 20)),
        n_wt_bulk=int(cfg["n_wt_bulk"]) if (mutmap_plus and cfg.get("n_wt_bulk")) else None,
        mutmap_plus=mutmap_plus,
        window=_parse_auto_int(cfg.get("window", "auto")),
        step=_parse_auto_int(cfg.get("step", "auto")),
        min_depth=_parse_auto_int(cfg.get("min_depth", "auto")),
        max_depth=eff_max_depth,
        min_contig_len=_parse_auto_int(cfg.get("min_contig_len", "auto")),
        no_auto_params=no_auto,
        min_snpindex=float(cfg.get("min_snpindex", 0.3)),
        strand_bias=int(cfg.get("strand_bias", 7)),
        null_method=str(cfg.get("null_method", "exact")),
        n_rep=int(cfg.get("n_rep", 5000)),
        seed=int(cfg.get("seed", 42)),
        indel=bool(cfg.get("include_indel", False)),
        chroms=(cfg.get("chroms") or "").strip() or None,
        max_contigs=int(cfg.get("max_contigs", 50)),
        out_format=str(cfg.get("out_format", "png")),
        dpi=int(cfg.get("dpi", 300)),
        line_colors=str(cfg.get("line_colors", "#007AFF,#FF9500,#FF3B30")),
        dot_color=str(cfg.get("dot_color", "#8E9AAF")),
        igv=bool(cfg.get("igv", False)),
        html_report=bool(cfg.get("html_report", True)),
    )

    summary_json_path = os.path.join(out_dir, "summary.json")
    snp_tsv_path = os.path.join(out_dir, "tables", "snp_index.tsv")
    sw_tsv_path = os.path.join(out_dir, "tables", "sliding_window.tsv")
    qc_metrics = os.path.join(out_dir, "qc", "qc_metrics.json")
    candidate_files = [os.path.join(out_dir,"candidates",name) for name in
                       ("candidate_variants.tsv", "candidate_regions.tsv")]
    if (
        done_stages.get("mutmap_core") == "done"
        and os.path.isfile(summary_json_path)
        and os.path.isfile(snp_tsv_path)
        and os.path.isfile(sw_tsv_path)
        and (summary := _read_object(summary_json_path))
        and ckpt.get("core_files") == [_file_signature(f) for f in (summary_json_path, snp_tsv_path, sw_tsv_path)]
        and _read_object(qc_metrics) is not None
        and ckpt.get("candidate_files") == [_file_signature(f) for f in candidate_files]
    ):
        emit_stage("report", "已命中阶段断点，跳过 MutMap 核心计算与绘图...")
        print("[断点续跑] 已复用已完成的 MutMap 核心计算与绘图结果，跳过重算。", flush=True)
    else:
        from app.kept_sites import KeptSites
        for stage in ("mutmap_core", "chrom_stats", "multi_method", "phenotype"):
            done_stages.pop(stage, None)
        _save_stage_checkpoints(out_dir, ckpt)
        kept_sites = KeptSites(plus=mutmap_plus, include_indel=plot_cfg.indel)
        summary = run_plot_pipeline(plot_cfg, kept_sites=kept_sites)
        ckpt["core_files"] = [_file_signature(f) for f in (summary_json_path, snp_tsv_path, sw_tsv_path)]
        ckpt["candidate_files"] = [_file_signature(f) for f in candidate_files]
        done_stages["mutmap_core"] = "done"
        _save_stage_checkpoints(out_dir, ckpt)

    try:
        from app.summary_report import migrate_legacy_interactive_report

        migrate_legacy_interactive_report(out_dir)
    except Exception:
        pass

    if single_bulk_audit is not None:
        try:
            _store_single_bulk_qc(out_dir, single_bulk_audit)
        except (OSError, ValueError) as exc:
            _record_warning("single_bulk_qc", str(exc))

    # 按染色体汇总统计全部 SNP-index 位点并生成 Excel 友好导出表
    emit_stage("chrom_stats", "正在导出染色体与位点统计表…")
    chrom_stats_json = os.path.join(out_dir, "tables", "chrom_snp_index_stats.json")
    chrom_sites_csv = os.path.join(out_dir, "tables", "snp_index_sites_by_chrom.csv")
    if (
        done_stages.get("chrom_stats") == "done"
        and _read_object(chrom_stats_json)
        and os.path.isfile(chrom_sites_csv)
    ):
        print("[断点续跑] 已复用已完成的染色体 SNP 系数统计表。", flush=True)
    else:
        try:
            from app.chrom_stats import build_chrom_snp_index_stats

            cs = build_chrom_snp_index_stats(
                out_dir=out_dir,
                mode=cfg.get("mode", "mutmap"),
                vcf_path=active_vcf, kept_sites=kept_sites,
            )
            tot = cs.get("total") or {}
            print(
                f"[染色体 SNP 系数统计] 完成：共统计 {len(cs.get('chroms') or [])} 条染色体、"
                f"{tot.get('n_sites', 0)} 个位点（≥p95: {tot.get('n_p95', 0)}，≥p99: {tot.get('n_p99', 0)}），"
                f"已导出 chrom_snp_index_summary.csv 与 snp_index_sites_by_chrom.csv。",
                flush=True,
            )
            done_stages["chrom_stats"] = "done"
            _save_stage_checkpoints(out_dir, ckpt)
        except Exception as exc:
            _record_warning("chrom_stats", str(exc))
            print(f"[染色体 SNP 系数统计] 非致命警告：{exc}", flush=True)

    n_consensus_3 = 0
    if bool(cfg.get("multi_method", True)):
        emit_stage("multi_method", "正在运行多算法 BSA 交叉验证（G'-value · ED⁴ · 三算法共识区间）...")
        mm_summary_path = os.path.join(out_dir, "multi_method", "multi_method_summary.json")
        if (done_stages.get("multi_method") == "done" and
                not all(os.path.isfile(os.path.join(out_dir, "multi_method", f)) for f in
                        ("multi_method_summary.json", "multi_method_windows.tsv", "consensus_regions.tsv"))):
            done_stages.pop("multi_method", None)
        if done_stages.get("multi_method") == "done":
            try:
                with open(mm_summary_path, "r", encoding="utf-8") as fh:
                    mm_res = json.load(fh)
                n_consensus_3 = int((mm_res.get("method_counts") or {}).get("consensus_3_of_3", 0))
                print(f"[断点续跑] 已复用已完成的多算法交叉验证结果（三算法共识区 {n_consensus_3} 个）。", flush=True)
            except Exception:
                done_stages.pop("multi_method", None)
        if done_stages.get("multi_method") != "done":
            try:
                from app.bsa_algorithms import run_multi_method_cross_validation
                mm_res = run_multi_method_cross_validation(
                    vcf_path=active_vcf,
                    out_dir=out_dir,
                    summary=summary, kept_sites=kept_sites,
                    out_format=str(cfg.get("out_format", "png")),
                    dpi=int(cfg.get("dpi", 300)),
                )
                mc = mm_res.get("method_counts") or {}
                n_consensus_3 = int(mc.get("consensus_3_of_3", 0))
                print(
                    f"[多算法交叉验证] 完成：SNP-index 区间 {mc.get('snp_index_regions', 0)} 个，"
                    f"G'-value 区间 {mc.get('g_prime_regions', 0)} 个，"
                    f"ED⁴ 区间 {mc.get('ed4_regions', 0)} 个，"
                    f"三算法高置信共识区 {n_consensus_3} 个。",
                    flush=True,
                )
                done_stages["multi_method"] = "done"
                _save_stage_checkpoints(out_dir, ckpt)
            except Exception as exc:
                _record_warning("multi_method", str(exc))
                print(f"[多算法交叉验证] 跳过或出现非致命警告：{exc}", flush=True)
    else:
        emit_stage("multi_method_skip", "未启用多算法交叉验证，跳过。")

    if kept_sites is not None:
        kept_sites.discard()

    # 自动关联内置克隆基因功能库（FunRiceGenes + Oryzabase + 自定义库），生成基因型-表型总览
    emit_stage("phenotype", "正在关联五物种克隆基因知识库（FunRiceGenes · Oryzabase · TAIR · MaizeGDB）...")
    pheno_summary_path = os.path.join(out_dir, "phenotype", "phenotype_summary.json")
    if done_stages.get("phenotype") == "done" and _read_object(pheno_summary_path):
        print("[断点续跑] 已复用已完成的基因型-表型克隆库关联结果。", flush=True)
    else:
        try:
            from app.phenotype_linker import PhenotypeKnowledgeBase, build_genotype_phenotype_analysis

            proj_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            runs_root = os.path.dirname(os.path.abspath(job_dir))
            kb = PhenotypeKnowledgeBase(project_root=proj_root, runs_dir=runs_root)
            ph = build_genotype_phenotype_analysis(
                out_dir=out_dir,
                mode=cfg.get("mode", "mutmap"),
                kb=kb,
                out_format=str(cfg.get("out_format", "png")),
                dpi=int(cfg.get("dpi", 300)),
                stage_cb=emit_stage,
            )
            pk = ph.get("kpi") or {}
            print(
                f"[基因型-表型克隆库关联] 完成：命中 {pk.get('n_cloned_genes', 0)} 个已克隆/性状基因"
                f"（S/A 级高关联 {pk.get('n_sa_genes', 0)} 个，覆盖 {pk.get('n_trait_categories_hit', 0)} 个农艺表型大类）。",
                flush=True,
            )
            done_stages["phenotype"] = "done"
            _save_stage_checkpoints(out_dir, ckpt)
        except Exception as exc:
            _record_warning("phenotype", str(exc))
            print(f"[基因型-表型克隆库关联] 非致命警告：{exc}", flush=True)

    emit_stage("finalize", "正在校验结果文件完整性并写入任务摘要...")
    try:
        from app.result_organizer import organize_flat_deliverables

        organize_flat_deliverables(job_dir, out_dir, cfg)
    except Exception as exc:
        _record_warning("result_organizer", str(exc))
    meta_out = os.path.join(job_dir, "worker_result.json")
    with open(meta_out + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(
            {
                "source_fingerprint": stage_fp,
                "extracted_vcf": extracted,
                "active_vcf": active_vcf,
                "n_variants_kept": summary.get("n_variants_kept", 0),
                "n_candidate_regions": len(summary.get("candidate_regions") or []),
                "n_consensus_3": n_consensus_3,
                "warnings": warnings_list,
            },
            fh,
            ensure_ascii=False,
            indent=2,
        )
    os.replace(meta_out + ".tmp", meta_out)
    emit_stage("done", "全部分析与可视化报告生成完毕！")
    return 0


if __name__ == "__main__":
    try:
        code = main()
        sys.exit(code)
    except SystemExit as exc:
        if isinstance(exc.code, int):
            sys.exit(exc.code)
        sys.exit(1 if exc.code else 0)
    except Exception as exc:
        sys.stderr.write(f"[ERROR] {exc}\n")
        traceback.print_exc(file=sys.stderr)
        sys.exit(1)
