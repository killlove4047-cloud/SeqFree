"""Optional local WSL startup check. Never invokes a read-processing tool."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess

from app import __version__
from app.upstream_pipeline import _decode_wsl_output, _probe_wsl_distros, win_to_wsl_path
from app.wsl_transport import bash_command, bash_input


def latest_job(runs: Path):
    try:
        jobs = json.loads((runs / "jobs.json").read_text("utf-8"))
        return max((j for j in jobs.values() if (j.get("config") or {}).get("job_type") == "fastq_wsl"),
                   key=lambda j: j.get("started_at") or j.get("created_at") or "", default={})
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def check_script(job):
    cfg = job.get("config") or {}
    cmd = [r'''set -eo pipefail
echo PHENOBSA_STDIN_OK
echo "[通过] WSL 已接收完整的标准输入脚本。"
if [[ ! -d /tmp || ! -w /tmp ]]; then
    echo "[提示] /tmp 不可写。任务将尝试使用工作盘作为临时目录。"
fi''']
    cmd.append("CONDA_ENV=" + shlex.quote(cfg.get("conda_env") or "mutmap"))
    cmd.append(r'''for root in "$HOME/miniforge3" "$HOME/miniconda3" "$HOME/mambaforge" "$HOME/anaconda3"; do
    if [[ -f "$root/etc/profile.d/conda.sh" ]]; then
        source "$root/etc/profile.d/conda.sh"
        if conda activate "$CONDA_ENV" >/dev/null 2>&1; then break; fi
    fi
done
status=0
check_tool() {
    if command -v "$1" >/dev/null; then echo "[通过] $1"; else echo "[缺少工具] $1"; status=1; fi
}
check_file() {
    if [[ -f "$2" && -r "$2" && -s "$2" ]]; then echo "[可读取] $1"; else echo "[请检查文件或盘符挂载] $1  $2"; status=1; fi
}
for tool in samtools bcftools tabix flock mktemp; do check_tool "$tool"; done''')
    aligner = cfg.get("aligner") or "auto"
    if aligner in ("bwa", "bwa-mem2", "minibwa"):
        cmd.append("check_tool " + aligner)
    else:
        cmd.append('if ! command -v bwa minibwa bwa-mem2 >/dev/null; then echo "[缺少工具] 比对器"; status=1; fi')
    qc = cfg.get("run_fastp")
    if qc or (qc is None and cfg.get("data_type") == "raw"):
        cmd.append("check_tool fastp")
    fields = ["ref_path", "sample2_r1", "sample2_r2"]
    if not cfg.get("single_bulk_vs_ref"):
        fields += ["wt_bam_path"] if cfg.get("wt_bam_path") else ["sample1_r1", "sample1_r2"]
    for key in fields:
        if cfg.get(key):
            cmd.append("check_file " + key + " " + shlex.quote(win_to_wsl_path(cfg[key])))
    if job.get("upstream_work_dir"):
        cmd.append("work=" + shlex.quote(win_to_wsl_path(job['upstream_work_dir'])))
        cmd.append(r'''if [[ "$work" =~ ^(/mnt/[A-Za-z])(/|$) ]] && command -v mountpoint >/dev/null && ! mountpoint -q -- "${BASH_REMATCH[1]}"; then
    echo "[请检查工作盘挂载] $work"; status=1
else
    while [[ ! -d "$work" && "$work" != / && "$work" != . ]]; do work=$(dirname -- "$work"); done
    if [[ -w "$work" ]]; then echo "[通过] 工作目录或其上级目录具备写权限。"; else echo "[请检查写入权限] $work"; status=1; fi
fi''')
    cmd.append('echo PHENOBSA_CHECK_DONE\nexit "$status"')
    return bash_input('\n'.join(cmd))


def main():
    runs = Path(__file__).resolve().parents[1] / "runs"
    job = latest_job(runs)
    log = [f"SeqFree {__version__}  |  WSL 启动自检",
           "只核对启动、工具和文件可访问性。不会安装软件或执行比对。"]
    log.append("检查最近的 FASTQ 任务 " + str(job.get("name") or job.get("id")) if job else
               "没有历史 FASTQ 任务，仅检查脚本启动及基础工具。")
    exe = shutil.which("wsl.exe")
    result = 1
    try:
        if not exe:
            raise RuntimeError("未找到 wsl.exe。请先检查 Windows 的 WSL 环境。")
        distro = (job.get("config") or {}).get("wsl_distro") or ""
        if not distro:
            distros = _probe_wsl_distros(exe, 0, max_attempts=1, timeout_sec=15)
            if not distros:
                raise RuntimeError("未找到可用的 Linux 发行版。请在首页检查 WSL 环境。")
            distro = distros[0]
        log.append(f"发行版 {distro}")
        print(f"正在检查 {distro}，首次唤醒可能需要一些时间…", flush=True)
        proc = subprocess.run(bash_command(distro, exe), input=check_script(job),
                              capture_output=True, timeout=90)
        output = _decode_wsl_output(proc.stdout)
        log += [line for line in output.splitlines() if not line.startswith("PHENOBSA_")]
        if proc.stderr:
            log.append(_decode_wsl_output(proc.stderr).strip())
        if "PHENOBSA_STDIN_OK" not in output:
            log.append(f"未收到 Bash 启动回执，退出码 {proc.returncode}。")
        elif proc.returncode != 0 or "PHENOBSA_CHECK_DONE" not in output:
            log.append("脚本已启动。请根据上面的提示检查工具、原始文件或工作盘。")
        else:
            result = 0
            log.append("本次检查通过。尚未测试完整计算、可用空间或读取全部数据。")
    except subprocess.TimeoutExpired:
        log.append("等待 WSL 启动超时。请先确认该发行版可以正常打开。")
    except (OSError, ValueError, RuntimeError) as exc:
        log.append(str(exc))
    try:
        runs.mkdir(exist_ok=True)
        dest = runs / "WSL_start_check.txt"
        dest.write_text("\n".join(log) + "\n",encoding="utf-8-sig")
        log.append(f"自检记录保存在 {dest}")
    except OSError as exc:
        log.append(f"无法保存自检记录 {exc}")
    print("\n".join(log))
    return result


if __name__ == "__main__":
    raise SystemExit(main())
