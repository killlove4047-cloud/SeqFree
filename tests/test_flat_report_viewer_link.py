from __future__ import annotations

import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

from app import result_organizer as ro
from app import summary_report as sr


class _AttrCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.frames: list[dict[str, str | None]] = []
        self.links: list[dict[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        d = dict(attrs)
        if tag == "iframe":
            self.frames.append(d)
        elif tag == "a":
            self.links.append(d)


class FlatReportViewerLinkTests(unittest.TestCase):
    def test_large_interactive_viewer_maps_to_flat_deliverable_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp) / "Maize_Demo_Job"
            out_dir = job_dir / "out"
            out_dir.mkdir(parents=True)
            (out_dir / "interactive_viewer.html").write_text(
                "<html><script id='snpindex-embedded-data'>large</script></html>",
                encoding="utf-8",
            )
            with patch.object(sr, "INLINE_VIEWER_MAX_BYTES", 1):
                html_text = sr.build_cloning_summary_report_html(
                    {"job": {"id": "maize_demo", "mode": "mutmap", "name": "Maize_Demo"}},
                    str(out_dir),
                    lang="zh",
                )

            p = _AttrCollector()
            p.feed(html_text)
            self.assertEqual(len(p.frames), 1)
            frame = p.frames[0]
            self.assertEqual(frame.get("id"), "home-chromosome-viewer")
            self.assertEqual(frame.get("data-relative-viewer"), "interactive_viewer.html")
            self.assertEqual(frame.get("data-flat-viewer"), "02_交互式缩放图谱.html")

            viewer_links = [a for a in p.links if a.get("id") == "btn-open-interactive-viewer"]
            self.assertEqual(len(viewer_links), 1)
            self.assertEqual(viewer_links[0].get("data-flat-viewer"), "02_交互式缩放图谱.html")

            self.assertIn("00_核心结果直达", html_text)
            self.assertIn(r'/(?:^|[\\/])01_[^\\/]*_Report\.html$/i', html_text)
            self.assertIn("encodeURI(homeViewer.dataset.flatViewer)", html_text)
            self.assertIn("home-viewer-note", html_text)

            # 生成平铺目录后，01_*_Report.html 与 02_交互式缩放图谱.html 同目录并存
            (out_dir / "report.html").write_text(html_text, encoding="utf-8")
            flat_res = ro.organize_flat_deliverables(str(job_dir), str(out_dir), {"mode": "mutmap"})
            flat_dir = Path(flat_res["flat_dir"])
            self.assertTrue((flat_dir / "01_GeneCloning_MutMap_Report.html").is_file())
            self.assertTrue((flat_dir / "02_交互式缩放图谱.html").is_file())


if __name__ == "__main__":
    unittest.main()
