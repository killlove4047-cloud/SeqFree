import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from html.parser import HTMLParser
from app import summary_report as sr

class FrameParser(HTMLParser):
    def __init__(self):
        super().__init__(); self.frames = []
    def handle_starttag(self, tag, attrs):
        if tag == 'iframe': self.frames.append(dict(attrs))

class ReportHomeViewerTests(unittest.TestCase):
    def test_embedded_viewer_is_self_contained_and_escaped(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)/'interactive_viewer.html'
            raw = '<html><script id="snpindex-embedded-data">x</script><script>const savedTheme = localStorage.getItem("snpindex-viewer-theme");</script></html>'
            path.write_text(raw,encoding='utf-8')
            markup = sr._inline_viewer_markup(td, '/runs/x/out/interactive_viewer.html', 'en')
            parser = FrameParser(); parser.feed(markup); frame = parser.frames[0]
            self.assertEqual(frame['id'], 'home-chromosome-viewer')
            self.assertIn('snpindex-embedded-data',frame['srcdoc'])
            self.assertIn('try { savedTheme',frame['srcdoc'])
            self.assertNotIn('allow-same-origin',frame['sandbox'])
            self.assertEqual(path.read_text(encoding='utf-8'),raw)
    def test_large_viewer_uses_companion_path(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td)/'interactive_viewer.html').write_text('large viewer',encoding='utf-8')
            with patch.object(sr,'INLINE_VIEWER_MAX_BYTES',1):
                markup = sr._inline_viewer_markup(td,'/runs/encoded/out/interactive_viewer.html','zh')
            parser = FrameParser(); parser.feed(markup); frame=parser.frames[0]
            self.assertNotIn('srcdoc',frame)
            self.assertEqual(frame['data-relative-viewer'],'interactive_viewer.html')
            self.assertEqual(frame['data-server-viewer-url'],'/runs/encoded/out/interactive_viewer.html')
    def test_missing_viewer_and_compare_have_no_frame(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(sr._inline_viewer_markup(td,'','en'),'')
            (Path(td)/'interactive_viewer.html').write_text('<html>snpindex-embedded-data</html>')
            txt=sr.build_cloning_summary_report_html({'job':{'mode':'compare','name':'Test'}},td,'en')
            parser=FrameParser();parser.feed(txt);self.assertFalse(parser.frames)
    def test_layout_marker_invalidates_old_report(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'report.html';p.write_text(sr.CLONING_REPORT_MARKER)
            self.assertTrue(sr.is_cloning_summary_html(str(p)))
            self.assertFalse(sr.has_current_report_layout(str(p)))
            p.write_text(sr.CLONING_REPORT_MARKER+sr.REPORT_LAYOUT_MARKER)
            self.assertTrue(sr.has_current_report_layout(str(p)))
    def test_plot_views_are_exclusive_and_print_keeps_static(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td)/'interactive_viewer.html').write_text('<html>snpindex-embedded-data</html>')
            plots=[{'filename':'snp_index_manhattan.png','title':'test','data_uri':'data:image/png;base64,AA=='}]
            with patch.object(sr,'_collect_plots',return_value=plots):
                txt=sr.build_cloning_summary_report_html({'job':{'mode':'mutmap','name':'Test'}},td,'en')
                self.assertIn('id="sec-plot" class="card showing-interactive"',txt)
                self.assertIn('id="btn-plot-interactive" aria-pressed="true"',txt)
                self.assertIn('data-plot-idx="0" aria-pressed="false"',txt)
                self.assertIn('.showing-interactive .static-plot-panel { display: none; }',txt)
                self.assertIn('.showing-interactive .static-plot-panel { display: block !important; }',txt)
                self.assertEqual(txt.count('id="home-chromosome-viewer"'),1)
                self.assertEqual(txt.count('data-server-viewer-url="" target="_blank"'),1)
                cmp=sr.build_cloning_summary_report_html({'job':{'mode':'compare'}},td,'en')
                self.assertIn('id="sec-plot" class="card"',cmp)
                self.assertNotIn('id="btn-plot-interactive"',cmp)

    def test_results_center_has_single_plot_entry(self):
        import re
        static = Path(__file__).resolve().parents[1] / 'app' / 'static'
        html = (static/'index.html').read_text(encoding='utf-8')
        js = (static/'app.js').read_text(encoding='utf-8')
        for gone in ('data-subtab="viewer"', 'id="subtab-viewer"', 'id="btn-open-report-tab"', 'id="btn-brief-switch-viewer"'):
            self.assertNotIn(gone, html)
        ids = re.findall(r'\bid="([^"]+)"', html)
        self.assertEqual(len(ids), len(set(ids)))
        brief = html[html.index('id="subtab-brief"'):html.index('id="subtab-cmpgenes"')]
        for need in ('btn-brief-mode-interactive', 'btn-brief-mode-static', 'btn-brief-fullscreen-viewer',
                     'brief-interactive-wrap', 'id="report-iframe"', 'data-trait="domain_hit"'):
            self.assertIn(need, brief)
        self.assertIn('phenobsa-plot-scope', js)
        self.assertIn('brief-protein-annotations', js)
        self.assertNotIn('btn-open-report-tab', js)
        self.assertNotIn('btn-brief-switch-viewer', js)

    def test_brief_protein_annotations_endpoint(self):
        from fastapi import HTTPException
        from app import main
        with patch.object(main.job_manager, 'get_job', return_value=None):
            with self.assertRaises(HTTPException) as cm:
                main.api_brief_protein_annotations('nope', main.BriefProteinAnnotationsRequest(genes=[]))
            self.assertEqual(cm.exception.status_code, 404)
        with tempfile.TemporaryDirectory() as td:
            with patch.object(main.job_manager, 'get_job', return_value={'out_dir': td, 'config': {}}):
                req = main.BriefProteinAnnotationsRequest(
                    genes=[{'gene_id': 'LOC_Os01g00010', 'hgvs': 'p.Arg10Cys', 'impact': 'MODERATE'}])
                out = main.api_brief_protein_annotations('x', req)
                self.assertIn('LOC_Os01g00010', out['annotations'])

    def test_publication_plot_export_and_results_layout(self):
        import re
        from fastapi import HTTPException
        from app import main
        from app.models import JobCreateRequest
        static = Path(__file__).resolve().parents[1] / 'app' / 'static'
        html = (static/'index.html').read_text(encoding='utf-8')
        ids = re.findall(r'\bid="([^"]+)"', html)
        self.assertEqual(len(ids), len(set(ids)))
        for need in ('brief-plot-export-dropdown', 'btn-exp-plot-man-pdf', 'btn-exp-plot-chr-svg', 'btn-brief-view-genes',
                     'btn-brief-view-sites', 'brief-sites-table', 'result-alerts-wrap'):
            self.assertIn('id="%s"' % need, html)
        self.assertIn('id="input-dpi" type="number" min="72" max="600" value="300"', html)
        self.assertEqual(html.count('id="brief-sites-pane"'), 1)
        self.assertEqual(JobCreateRequest.model_fields['dpi'].default, 300)
        with tempfile.TemporaryDirectory() as td:
            tables = Path(td)/'tables'; tables.mkdir()
            snp = ''.join('Chr%d\t%d\tsnp\tMODERATE\t30\t0.8000\t0.7000\t%.4f\n' % (c, p*100000, 0.5+0.01*p)
                          for c in (1, 2) for p in range(1, 15))
            win = ''.join('Chr%d\t%d\t0.8000\t0.7000\t%.4f\n' % (c, p*100000, 0.5+0.01*p)
                          for c in (1, 2) for p in range(1, 15))
            (tables/'snp_index.tsv').write_text(snp)
            (tables/'sliding_window.tsv').write_text(win)
            job = {'out_dir': td, 'config': {}, 'name': 't', 'mode': 'mutmap'}
            with patch.object(main.job_manager, 'get_job', return_value=job):
                for kind in ('manhattan', 'chromosomes'):
                    for fmt, mt in (('png', 'image/png'), ('pdf', 'application/pdf'), ('svg', 'image/svg+xml')):
                        r = main.api_export_publication_plot('x', kind, fmt, 100)
                        self.assertEqual(r.media_type, mt)
                        self.assertGreater(len(r.body), 500)
                with self.assertRaises(HTTPException) as cm:
                    main.api_export_publication_plot('x', 'bad', 'png', 100)
                self.assertEqual(cm.exception.status_code, 400)
            with patch.object(main.job_manager, 'get_job', return_value=None):
                with self.assertRaises(HTTPException) as cm:
                    main.api_export_publication_plot('x', 'manhattan', 'png', 100)
                self.assertEqual(cm.exception.status_code, 404)

    def test_single_plot_explorer_assets(self):
        root = Path(__file__).resolve().parents[1] / 'vendor/MutMap-master/mutmap/_viewer/static'
        markup = (root/'index.html').read_text(encoding='utf-8')
        controller = (root/'js/app.js').read_text(encoding='utf-8')
        self.assertEqual(markup.count('id="overview-canvas"'), 1)
        self.assertEqual(markup.count('id="chr-canvas"'), 1)
        self.assertIn('id="chromosome-detail-panel" hidden', markup)
        self.assertNotIn('class="minimap-strip"', markup)
        self.assertIn('$("genome-overview-panel").hidden = !overview', controller)
        self.assertIn('$("chromosome-detail-panel").hidden = overview', controller)
        self.assertIn('ev.source !== homeViewer.contentWindow', (Path(sr.__file__).read_text(encoding='utf-8')))
