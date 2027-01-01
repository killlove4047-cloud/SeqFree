import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from app import express_helper as eh
from app import main as main_mod
from app import models
from app import wsl_installer as wi

ROOT = Path(__file__).resolve().parents[1]


class TestV310AuditLogicAndAutoSetup(unittest.TestCase):
    def test_upstream_fast_sh_unified_win_oom_and_mac_compat(self):
        sh = (ROOT / "app/upstream_fast.sh").read_text(encoding="utf-8")
        # Windows WSL2 OOM guards preserved
        self.assertIn("MAX_SORT_MB=256", sh)
        self.assertIn("Cannot allocate memory", sh)
        # macOS BSD stat & Bash 3.2 safe empty-array expansion merged
        self.assertEqual(sh.count("stat -Lc"), 3)  # only inside portable helpers
        self.assertIn('sz=$(file_size "$f")', sh)
        self.assertEqual(sh.count('${extra[@]+"${extra[@]}"}'), 2)
        self.assertNotIn("\r", sh)

    def test_wsl_installer_supports_darwin_auto_setup_and_keeps_linux_noop(self):
        with tempfile.TemporaryDirectory() as tmp:
            setup_linux = wi.WslAutoInstaller(tmp, tmp)
            with patch.object(wi, "sys", SimpleNamespace(platform="linux")):
                res = setup_linux.start(automatic=True)
                self.assertEqual(res["state"], "idle")

        with tempfile.TemporaryDirectory() as tmp:
            setup_mac = wi.WslAutoInstaller(tmp, tmp)
            with patch.object(wi, "sys", SimpleNamespace(platform="darwin")), patch.object(
                setup_mac, "_worker_macos"
            ) as m_mac:
                res = setup_mac.start(automatic=True)
                self.assertEqual(res["state"], "running")
                if setup_mac._worker_thread:
                    setup_mac._worker_thread.join(timeout=3)
                m_mac.assert_called_once()

    def test_express_analyze_single_bulk_resolves_selected_genome_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "ZH11.fa"
            gff = Path(tmp) / "ZH11.gff3"
            r1 = Path(tmp) / "mut_1.fastq.gz"
            r2 = Path(tmp) / "mut_2.fastq.gz"
            ref.write_text(">Chr1\nACGTACGT\n", encoding="utf-8")
            gff.write_text("##gff-version 3\n", encoding="utf-8")
            r1.write_text("@r1\nACGT\n+\nIIII\n", encoding="utf-8")
            r2.write_text("@r2\nACGT\n+\nIIII\n", encoding="utf-8")

            fake_ready = [
                {
                    "id": "rice_zh11",
                    "name": "水稻 ZH11",
                    "species": "Oryza sativa",
                    "ref_path": str(ref),
                    "gff_path": str(gff),
                }
            ]
            with patch.object(eh, "_list_ready_local_genomes", return_value=fake_ready):
                out = eh.analyze_express_attachments(
                    paths=[],
                    mut_paths=[str(r1), str(r2)],
                    intent="compare",
                    single_bulk_vs_ref=True,
                    selected_genome_id="rice_zh11",
                )
            self.assertTrue(out["ready"])
            self.assertEqual(out["recommendation"]["ref_path"], str(ref))
            self.assertEqual(out["recommendation"]["gff_path"], str(gff))
            self.assertFalse(
                any("以参考基因组为对照比对需要配套 FASTA" in str(w) for w in out.get("warnings", []))
            )

    def test_transgene_api_prechecks_env_for_fastq_and_passes_for_sam(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "ref.fa"
            gff = Path(tmp) / "ref.gff3"
            r1 = Path(tmp) / "s_1.fq.gz"
            r2 = Path(tmp) / "s_2.fq.gz"
            sam = Path(tmp) / "s.sam"
            ref.write_text(">Chr1\nACGTACGTACGT\n", encoding="utf-8")
            gff.write_text("##gff-version 3\nChr1\t.\tgene\t1\t12\t.\t+\t.\tID=G1\n", encoding="utf-8")
            r1.write_text("@r1\nACGT\n+\nIIII\n", encoding="utf-8")
            r2.write_text("@r2\nACGT\n+\nIIII\n", encoding="utf-8")
            sam.write_text("@HD\tVN:1.6\n", encoding="utf-8")

            from app.routers import transgene as tg_router
            # FASTQ missing tools -> HTTP 400
            req_fq = models.TransgeneJobRequest(
                name="tg_test",
                ref_path=str(ref),
                gff_path=str(gff),
                data_type="raw",
                use_builtin_tdna_panel=True,
                samples=[models.TransgeneSampleInput(name="L1", fastq_r1=str(r1), fastq_r2=str(r2))],
            )
            with patch.object(
                tg_router,
                "detect_upstream_env",
                return_value={"can_run_wsl": False, "wsl_ready": True, "tools": {"samtools": False}},
            ):
                with self.assertRaises(HTTPException) as ctx:
                    main_mod.api_create_transgene_job(req_fq)
                self.assertEqual(ctx.exception.status_code, 400)
                self.assertIn("samtools", str(ctx.exception.detail))

            # SAM-only -> bypasses upstream env check cleanly
            req_sam = models.TransgeneJobRequest(
                name="tg_sam",
                ref_path=str(ref),
                gff_path=str(gff),
                use_builtin_tdna_panel=True,
                samples=[models.TransgeneSampleInput(name="L1", alignment_path=str(sam))],
            )
            with patch.object(tg_router, "detect_upstream_env") as m_env, patch.object(
                tg_router, "_submit_once", return_value={"id": "job_sam"}
            ):
                res = main_mod.api_create_transgene_job(req_sam)
                self.assertEqual(res["job"]["id"], "job_sam")
                m_env.assert_not_called()

    def test_frontend_duplication_and_macos_copy_fixes(self):
        js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
        html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
        # VCF mode hides Step 3 duplicate genome picker
        self.assertIn("hideStep3GenomePicker || !showFqPanel", js)
        # compare+single_bulk_vs_ref gets distinct label
        self.assertIn('t("直比参考", "vs. Ref")', js)
        # transgene submit checks env before submitting
        self.assertIn("ensureTransgeneEnvReady(", js)
        # macOS auto-setup enabled in initializeStartupEnvironment
        init_fn = js[js.index("async function initializeStartupEnvironment(") : js.index("function renderHomeEnvStatus(")]
        self.assertIn("if (!isWindows && !isMac) return;", init_fn)
        # macOS tool chip list omits minibwa / bwa-mem2
        self.assertIn('const toolList = isMac\n      ? ["fastp", "bwa", "minimap2", "samtools", "bcftools", "tabix"]', js)
        # selected_genome_id sent on analyze
        self.assertIn("selected_genome_id: state.express.selectedGenomeId || null", js)
        # dual-genome engine text is cross-platform
        self.assertIn("智能自动（大基因组用本机/WSL2 minimap2，小序列纯 Python）", html)
        self.assertIn('id="tg-work-drive"', html)
        self.assertIn('id="express-include-indel"', html)

    def test_copy_conciseness_branding_links_and_i18n_sync(self):
        html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
        js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
        i18n = (ROOT / "app/static/i18n.js").read_text(encoding="utf-8")
        wi_txt = (ROOT / "app/wsl_installer.py").read_text(encoding="utf-8")
        up_txt = (ROOT / "app/upstream_pipeline.py").read_text(encoding="utf-8")

        # No stale branding / hype / broken UI references
        self.assertNotIn("点击上方“快速体验”", html)
        self.assertNotIn("点击上方“快速体验”", js)
        self.assertNotIn("纯 Windows 体检", html)
        self.assertNotIn("纯 Windows 体检", js)
        self.assertNotIn("在资源管理器中打开结果总目录", html)
        self.assertNotIn("在资源管理器中查看全部结果", html)
        self.assertNotIn("iPhone 级", html)
        self.assertNotIn("e.g., 载入 4 株系转基因残留标准示例", html)
        self.assertNotIn("# MutMap Studio 材料对比模式", js)
        self.assertNotIn("iPhone 级", wi_txt)
        self.assertNotIn("打开 MutMap Studio", wi_txt)
        self.assertNotIn("# MutMap Studio · 上游生信工具链", up_txt)
        self.assertNotIn("可在 MutMap Studio 点击", up_txt)

        # Link hygiene: download anchors must not hardcode href="#" (prevents accidental index.html downloads)
        for aid in ("link-up-run-sh", "link-up-setup-sh", "link-up-env-yml"):
            self.assertIn(f'id="{aid}"', html)
            self.assertNotIn(f'id="{aid}" href="#"', html)
        self.assertIn('id="btn-preview-report" href="#" target="_blank" rel="noopener noreferrer"', html)
        self.assertIn('id="btn-brief-fullscreen-viewer" href="#" target="_blank" rel="noopener noreferrer"', html)

        # Zero duplicate keys in i18n.js EXACT_TEXT_EN
        import re
        from collections import Counter
        exact_blk = i18n[i18n.index("const EXACT_TEXT_EN = {") : i18n.index("const PLACEHOLDER_EN = {")]
        exact_keys = re.findall(r'^\s*"((?:[^"\\]|\\.)*)"\s*:', exact_blk, re.M)
        self.assertEqual([k for k, c in Counter(exact_keys).items() if c > 1], [])

        # Zero unmapped Chinese button text nodes in index.html
        import html as htmllib
        cat = (ROOT / "app/static/catalog.js").read_text(encoding="utf-8")
        combined_i18n = i18n + "\n" + cat
        missing_btns = []
        for b in re.findall(r"<button[^>]*>(.*?)</button>", html, re.S):
            for p in re.split(r"<[^>]+>", b):
                if re.search(r"[\u4e00-\u9fff]", p):
                    txt = " ".join(htmllib.unescape(p).split())
                    core = re.sub(r"^[\s✓✔⚡✦✕↻🧬🧪⚠→•▸🔄📂✨🎉⚙📦▶▷＋+\-]+", "", txt).strip()
                    if txt not in combined_i18n and core not in combined_i18n:
                        missing_btns.append(txt)
        self.assertEqual(sorted(set(missing_btns)), [])

        # Newly added & polished strings synced to i18n.js
        for key in (
            "纳入小片段 InDel 定位",
            "智能自动（大基因组用本机/WSL2 minimap2，小序列纯 Python）",
            "打开结果总目录",
            "打开全部结果目录",
            "本机直接运行上游流程",
            "体检 R1/R2",
            "点选上方参考库自动填入，或浏览本地 .fa / .fasta 文件…",
        ):
            self.assertIn(key, i18n)


if __name__ == "__main__":
    unittest.main()
