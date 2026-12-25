from __future__ import annotations

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import app.transgene_analyzer as tg_mod

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_SH = ROOT / "app" / "upstream_fast.sh"


def _find_bash_runner() -> list[str] | None:
    if sys.platform != "win32":
        bash = shutil.which("bash")
        return [bash] if bash else None
    wsl = shutil.which("wsl.exe") or shutil.which("wsl")
    candidates: list[list[str]] = []
    if wsl:
        candidates.append([wsl, "--exec", "bash"])
    for gb in (
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
    ):
        if os.path.isfile(gb):
            candidates.append([gb])
    for cmd in candidates:
        try:
            p = subprocess.run(
                cmd + ["-c", "echo ok"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=35,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if p.returncode == 0 and b"ok" in (p.stdout or b""):
                return cmd
        except Exception:
            continue
    return None


class CleanFastqRetentionTests(unittest.TestCase):
    def test_upstream_fast_sh_lf_only_and_auto_cleans_unrequested_clean_fastq(self) -> None:
        raw = UPSTREAM_SH.read_bytes()
        self.assertNotIn(b"\r", raw, "upstream_fast.sh 必须保持纯 LF 换行符")
        sh = raw.decode("utf-8")

        # 1. macOS 可用内存计算应纳入 purgeable 可回收页
        self.assertIn("/^Pages (free|inactive|speculative|purgeable):/", sh)

        # 2. 未勾选 KEEP_CLEAN 时，回退分步质控在单样本 BAM 完成后自动清理中间 Clean FASTQ
        self.assertIn('if [ "$RUN_FASTP" = true ] && [ "$KEEP_CLEAN" != true ]; then', sh)
        self.assertIn('rm -f -- "$CLN_R1" "$CLN_R2" "$CLN_R1.partial.gz" "$CLN_R2.partial.gz" "$QC_PREFIX.saved"', sh)
        self.assertIn('rmdir', sh)
        self.assertIn('clean_fastq', sh)

        # 3. 保留 mkdir 兼容旧测试与显式 KEEP_CLEAN=true 路径
        self.assertIn('mkdir -p "$OUT_DIR"/{ref,clean_fastq,qc/fastp,qc/bam,bam,vcf,logs}', sh)

    def test_transgene_raw_script_streams_fastp_and_cleans_fallback_fastq(self) -> None:
        sample_jobs = [
            {
                "key": "S001",
                "name": "Line_01",
                "r1_wsl": "/tmp/in/Line_01_R1.fq.gz",
                "r2_wsl": "/tmp/in/Line_01_R2.fq.gz",
                "out_bam_wsl": "/tmp/work/bam/S001.sorted.bam",
            }
        ]
        raw_script = tg_mod.build_transgene_alignment_script(
            combined_ref_wsl="/tmp/work/combined.fa",
            work_dir_wsl="/tmp/work",
            sample_jobs=sample_jobs,
            data_type="raw",
            conda_env="mutmap",
            threads=4,
            dedup_pcr=True,
        )
        self.assertNotIn("\r", raw_script)
        for token in (
            "TG_STREAM=false",
            "TG_STREAM=true",
            '--stdout -w "$FASTP_T"',
            '"$ALIGNER" mem -p -t "$MAP_T"',
            'minibwa map -t "$MAP_T" "$COMBINED_REF" -',
            'rm -f -- "$CLEAN_R1" "$CLEAN_R2"',
            'rmdir -- "$WORK_DIR/clean_fastq"',
            "purgeable",
        ):
            self.assertIn(token, raw_script)

        # Clean 模式下默认不创建 clean_fastq 目录
        clean_script = tg_mod.build_transgene_alignment_script(
            combined_ref_wsl="/tmp/work/combined.fa",
            work_dir_wsl="/tmp/work",
            sample_jobs=sample_jobs,
            data_type="clean",
            conda_env="mutmap",
            threads=4,
            dedup_pcr=False,
        )
        self.assertNotIn('mkdir -p "$WORK_DIR/bam" "$WORK_DIR/clean_fastq"', clean_script)

    def test_bash_syntax_and_darwin_available_mb_calculation(self) -> None:
        runner = _find_bash_runner()
        if not runner:
            self.skipTest("当前环境无可用 bash，跳过 bash -n 与函数实测")

        kwargs = {"capture_output": True, "timeout": 15}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        # 1. upstream_fast.sh 语法检查
        p_up = subprocess.run(runner + ["-n", "-s"], input=UPSTREAM_SH.read_bytes(), **kwargs)
        self.assertEqual(p_up.returncode, 0, f"upstream_fast.sh bash -n 失败: {p_up.stderr.decode('utf-8', 'replace')}")

        # 2. transgene_align.sh (raw & clean) 语法检查
        for dtype in ("raw", "clean"):
            sc = tg_mod.build_transgene_alignment_script(
                combined_ref_wsl="/tmp/work/combined.fa",
                work_dir_wsl="/tmp/work",
                sample_jobs=[
                    {
                        "key": "S001",
                        "name": "Line_01",
                        "r1_wsl": "/tmp/in/Line_01_1.fq.gz",
                        "r2_wsl": "/tmp/in/Line_01_2.fq.gz",
                        "out_bam_wsl": "/tmp/work/bam/S001.sorted.bam",
                    }
                ],
                data_type=dtype,
                conda_env="mutmap",
                threads=4,
            )
            p_tg = subprocess.run(runner + ["-n", "-s"], input=sc.encode("utf-8"), **kwargs)
            self.assertEqual(
                p_tg.returncode,
                0,
                f"transgene({dtype}) bash -n 失败: {p_tg.stderr.decode('utf-8', 'replace')}",
            )

        # 3. 实测 macOS 16GB Apple Silicon 场景（16384B 页，活跃文件缓存多、free+inactive 仅 ~2.5GB，但真实可用约 8.5GB）
        sh_text = UPSTREAM_SH.read_text(encoding="utf-8")
        start = sh_text.index("available_mb() {")
        end = sh_text.index("\nAVAIL_RAM_MB=", start)
        avail_fn = sh_text[start:end]
        probe = (
            "set -euo pipefail\n"
            "IS_DARWIN=true\n"
            "sysctl() { echo 17179869184; }\n"  # 16 GiB
            "vm_stat() {\n"
            "cat <<'EOF'\n"
            "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
            "Pages free:                                15000.\n"
            "Pages active:                             400000.\n"
            "Pages inactive:                           140000.\n"
            "Pages speculative:                          5000.\n"
            "Pages wired down:                         163840.\n"  # 2560 MiB
            "Pages purgeable:                           32768.\n"  # 512 MiB
            "File-backed pages:                        350000.\n"
            "Anonymous pages:                          294912.\n"  # 4608 MiB -> app = 4096 MiB
            "Pages occupied by compressor:              65536.\n"  # 1024 MiB
            "EOF\n"
            "}\n"
            f"{avail_fn}\n"
            "available_mb\n"
        )
        p_mac = subprocess.run(runner + ["-s"], input=probe.encode("utf-8"), **kwargs)
        self.assertEqual(p_mac.returncode, 0, p_mac.stderr.decode("utf-8", "replace"))
        reported_mb = int(p_mac.stdout.decode("utf-8").strip())
        # free(15000) + inactive(140000) + speculative(5000) + purgeable(32768) = 192768 pages * 16384 / 1048576 = 3012 MiB（旧版漏算 purgeable 仅 2500 MiB）
        self.assertGreaterEqual(reported_mb, 3012)


if __name__ == "__main__":
    unittest.main()
