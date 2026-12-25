from __future__ import annotations

import gzip
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from app.models import FileDialogRequest, UpstreamConfigRequest
from app.upstream_pipeline import generate_upstream_bundle, prepare_exome_target_bed

ROOT = Path(__file__).resolve().parents[1]
_WSL_BASH_OK: bool | None = None


def _wsl_bash_available() -> bool:
    global _WSL_BASH_OK
    if _WSL_BASH_OK is not None:
        return _WSL_BASH_OK
    if sys.platform != "win32":
        _WSL_BASH_OK = bool(shutil.which("bash"))
        return _WSL_BASH_OK
    if not shutil.which("wsl"):
        _WSL_BASH_OK = False
        return False
    try:
        p = subprocess.run(
            ["wsl", "--exec", "bash", "-c", "true"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        _WSL_BASH_OK = p.returncode == 0
        return _WSL_BASH_OK
    except Exception:
        _WSL_BASH_OK = False
        return False


class ExomeCaptureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _write_ref_with_fai(self) -> tuple[str, str]:
        fa = self.dir / "maize_b73.fa"
        fai = self.dir / "maize_b73.fa.fai"
        fa.write_text(">chr1\n" + "A" * 1000 + "\n>chr2\n" + "C" * 800 + "\n", encoding="utf-8")
        fai.write_text("chr1\t1000\t6\t1000\t1001\nchr2\t800\t1013\t800\t801\n", encoding="utf-8")
        return str(fa), str(fai)

    def test_prepare_exome_target_bed_from_gzipped_gff_with_padding_and_merge(self) -> None:
        fa, _ = self._write_ref_with_fai()
        gff_gz = self.dir / "maize.gff3.gz"
        gff_text = (
            "##gff-version 3\n"
            "chr1\tgramene\texon\t250\t350\t.\t+\t.\tID=e1\n"
            "chr1\tgramene\texon\t450\t600\t.\t+\t.\tID=e2\n"
            "chr2\tgramene\texon\t50\t120\t.\t+\t.\tID=e3\n"
        )
        gff_gz.write_bytes(gzip.compress(gff_text.encode("utf-8")))
        out_bed = str(self.dir / "out" / "exome_targets.merged.bed")
        info = prepare_exome_target_bed(out_bed, ref_path=fa, gff_path=str(gff_gz), padding=200)
        self.assertEqual(info["source"], "gff_exon")
        self.assertEqual(info["n_intervals"], 2)
        lines = Path(out_bed).read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines, ["chr1\t49\t800", "chr2\t0\t320"])

    def test_prepare_exome_target_bed_falls_back_to_cds_and_supports_user_bed(self) -> None:
        fa, _ = self._write_ref_with_fai()
        gff_cds = self.dir / "cds_only.gff3"
        gff_cds.write_text("chr1\tsrc\tCDS\t10\t90\t.\t+\t0\tID=c1\n", encoding="utf-8")
        out_cds = str(self.dir / "cds.bed")
        info_cds = prepare_exome_target_bed(out_cds, ref_path=fa, gff_path=str(gff_cds), padding=50)
        self.assertEqual(info_cds["source"], "gff_cds")
        self.assertEqual(Path(out_cds).read_text(encoding="utf-8").strip(), "chr1\t0\t140")

        user_bed = self.dir / "company.bed"
        user_bed.write_text("# comment\nchr2\t100\t300\nchr2\t250\t950\n", encoding="utf-8")
        out_user = str(self.dir / "user.merged.bed")
        info_user = prepare_exome_target_bed(out_user, ref_path=fa, gff_path=str(gff_cds), user_bed_path=str(user_bed))
        self.assertEqual(info_user["source"], "user_bed")
        self.assertEqual(Path(out_user).read_text(encoding="utf-8").strip(), "chr2\t100\t800")

    def test_prepare_exome_target_bed_graceful_when_no_bed_or_gff(self) -> None:
        fa, _ = self._write_ref_with_fai()
        info = prepare_exome_target_bed(str(self.dir / "none.bed"), ref_path=fa)
        self.assertIsNone(info["bed_path"])
        self.assertEqual(info["source"], "none")

    def test_models_accept_exome_and_bed_dialog(self) -> None:
        dlg = FileDialogRequest(kind="bed", language="zh")
        self.assertEqual(dlg.kind, "bed")
        cfg = UpstreamConfigRequest(
            ref_path="/tmp/ref.fa",
            sample2_r1="/tmp/m_1.fq.gz",
            sample2_r2="/tmp/m_2.fq.gz",
            capture_mode="exome",
            target_bed_path="/tmp/targets.bed",
            target_padding=150,
            skip_markdup=True,
        )
        self.assertEqual(cfg.capture_mode, "exome")
        self.assertTrue(cfg.skip_markdup)

    def test_generate_upstream_bundle_exome_and_bash_syntax(self) -> None:
        fa, _ = self._write_ref_with_fai()
        gff = self.dir / "genes.gff3"
        gff.write_text("chr1\tsrc\texon\t100\t300\t.\t+\t.\tID=e1\n", encoding="utf-8")
        r1 = self.dir / "wt_1.fq.gz"
        r2 = self.dir / "wt_2.fq.gz"
        m1 = self.dir / "mut_1.fq.gz"
        m2 = self.dir / "mut_2.fq.gz"
        for p in (r1, r2, m1, m2):
            p.write_bytes(b"@r\nACGT\n+\nIIII\n")

        for skip_md in (False, True):
            bundle_dir = self.dir / f"bundle_{skip_md}"
            bundle = generate_upstream_bundle(
                str(bundle_dir),
                {
                    "data_type": "clean",
                    "mode": "mutmap",
                    "target_env": "wsl",
                    "ref_path": fa,
                    "gff_path": str(gff),
                    "sample1_r1": str(r1),
                    "sample1_r2": str(r2),
                    "sample2_r1": str(m1),
                    "sample2_r2": str(m2),
                    "capture_mode": "exome",
                    "target_padding": 200,
                    "skip_markdup": skip_md,
                },
            )
            self.assertEqual(bundle["capture_mode"], "exome")
            self.assertTrue(os.path.isfile(bundle["target_bed_path"]))
            sc = bundle["script_content"]
            self.assertIn('CAPTURE_MODE="exome"', sc)
            self.assertIn("MPILEUP_MAX_DEPTH=2000", sc)
            self.assertIn(f'SKIP_MARKDUP="{str(skip_md).lower()}"', sc)
            self.assertNotIn("\r\n", sc)

            if _wsl_bash_available():
                if sys.platform != "win32":
                    proc = subprocess.run(["bash", "-n"], input=sc.encode("utf-8"), capture_output=True, timeout=30)
                else:
                    from app.upstream_pipeline import win_to_wsl_path
                    tmp_sh = self.dir / f"check_exome_{skip_md}.sh"
                    tmp_sh.write_bytes(sc.encode("utf-8"))
                    proc = subprocess.run(
                        ["wsl", "--exec", "bash", "-n", win_to_wsl_path(str(tmp_sh))],
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        timeout=30,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))

    def test_frontend_and_runner_exome_wiring(self) -> None:
        html = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
        ids = re.findall(r'\bid="([^"]+)"', html)
        self.assertEqual(len(ids), len(set(ids)))
        for required_id in ("btn-cap-wgs", "btn-cap-exome", "btn-express-pick-bed", "express-skip-markdup", "up-capture-mode"):
            self.assertIn(f'id="{required_id}"', html)
        runner_py = (ROOT / "app" / "runner.py").read_text(encoding="utf-8")
        self.assertIn('"exome_qc": _read_json("exome_qc.json")', runner_py)

    def test_wsl_cache_imports_sibling_prebuilt_index(self) -> None:
        sh_path = ROOT / "app" / "upstream_fast.sh"
        sh_raw = sh_path.read_bytes()
        self.assertNotIn(b"\r", sh_raw)
        sh_text = sh_raw.decode("utf-8")
        self.assertIn("src_idx_fresh()", sh_text)
        self.assertIn("[预建索引导入]", sh_text)

        bash_test = """
set -euo pipefail
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/win" "$work/cache"
printf '>chr1\\nACGT\\n' > "$work/win/ref.fa"
for ext in fai amb ann bwt pac sa; do printf 'idx_%s\\n' "$ext" > "$work/win/ref.fa.$ext"; done
cp -f "$work/win/ref.fa" "$work/cache/ref.fa"
REF_REAL="$work/win/ref.fa"
REF_LINK="$work/cache/ref.fa"
ALIGNER="bwa"
suffixes=(amb ann bwt pac sa)
ref_check() {
    local ext
    for ext in "$@"; do
        [[ -s "$REF_LINK.$ext" && ! "$REF_REAL" -nt "$REF_LINK.$ext" ]] || return 1
    done
}
src_idx_fresh() {
    local s=$1
    [ -s "$s" ] || return 1
    if [ ! "$REF_REAL" -nt "$s" ]; then return 0; fi
    local ref_ts src_ts
    ref_ts=$(stat -Lc %Y "$REF_REAL" 2>/dev/null || echo 0)
    src_ts=$(stat -Lc %Y "$s" 2>/dev/null || echo 0)
    (( ref_ts - src_ts <= 600 ))
}
if [ "$REF_LINK" != "$REF_REAL" ] && ! ref_check fai "$ALIGNER.done" "${suffixes[@]}"; then
    if ! ref_check fai && src_idx_fresh "$REF_REAL.fai"; then
        cp -f "$REF_REAL.fai" "$REF_LINK.fai.partial" && mv -f "$REF_LINK.fai.partial" "$REF_LINK.fai" && touch "$REF_LINK.fai"
    fi
    all_sib=true
    for ext in "${suffixes[@]}"; do src_idx_fresh "$REF_REAL.$ext" || { all_sib=false; break; }; done
    if [ "$all_sib" = true ]; then
        for ext in "${suffixes[@]}"; do
            cp -f "$REF_REAL.$ext" "$REF_LINK.$ext.partial" && mv -f "$REF_LINK.$ext.partial" "$REF_LINK.$ext" && touch "$REF_LINK.$ext"
        done
        date -u > "$REF_LINK.$ALIGNER.done"
    fi
fi
ref_check fai "$ALIGNER.done" "${suffixes[@]}"
"""
        if not _wsl_bash_available():
            self.skipTest("当前环境 WSL/Bash 暂未响应，已通过静态断言并跳过实时 Bash 执行")
        if sys.platform != "win32":
            proc = subprocess.run(["bash", "-s"], input=bash_test.encode("utf-8"), capture_output=True, timeout=30)
        else:
            from app.upstream_pipeline import win_to_wsl_path
            tmp_bash = self.dir / "test_sib_idx.sh"
            tmp_bash.write_bytes(bash_test.encode("utf-8"))
            proc = subprocess.run(
                ["wsl", "--exec", "bash", win_to_wsl_path(str(tmp_bash))],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))


if __name__ == "__main__":
    unittest.main()
