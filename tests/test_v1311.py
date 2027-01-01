"""Maintenance regression tests: results, cache limits, retries, report and diagnostics."""
import csv
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from concurrent.futures import ThreadPoolExecutor

from app import result_cache as cache
from app.result_export import csv_chunks
from app.result_integrity import inspect_core_outputs
from app.chrom_stats import query_sliding_windows, stream_filtered_sliding_windows_csv
from app.compare_analyzer import query_compare_variants, stream_compare_variants_csv, query_compare_genes
from app.phenotype_linker import query_phenotype_correlations

class CacheTests(unittest.TestCase):
    def test_json_hit_and_replace(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)/'rows.json'; p.write_text('[{"x":1}]')
            x=cache.load_json(p)
            self.assertIs(cache.load_json(p), x)
            tmp=p.with_suffix('.tmp'); tmp.write_text('[{"x":2}]'); os.replace(tmp,p)
            self.assertEqual(cache.load_json(p), [{'x':2}])
            cache.clear_under(td)
            self.assertFalse(any(k[1].startswith(td) for k in cache._entries))

    def test_byte_budget_and_large_bypass(self):
        with tempfile.TemporaryDirectory() as td:
            cache.clear_under(td)
            with patch.object(cache,'MAX_BYTES', 2048), patch.object(cache,'MAX_ENTRIES', 2):
                for i in range(8):
                    p=Path(td)/f'{i}.json';p.write_text(json.dumps([{'x':str(i)*200}]))
                    cache.load_json(p)
                self.assertLessEqual(cache._bytes, 2048)
                self.assertLessEqual(len(cache._entries), 2)
                p=Path(td)/'huge.json';p.write_text(json.dumps(['x'*3000]))
                self.assertEqual(len(cache.load_json(p)[0]),3000)
                self.assertIsNone(cache.get(cache._signature(p)))
                with patch.object(cache,'MAX_FILE', 1):
                    p=Path(td)/'large.json';p.write_text('[1,2]')
                    self.assertEqual(cache.load_json(p),[1,2]);self.assertIsNone(cache.get(cache._signature(p)))
            cache.clear_under(td)

    def test_same_file_parallel_load_once(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'rows.json';p.write_text('[1,2,3]')
            with patch.object(cache.json, 'load', wraps=json.load) as load:
                with ThreadPoolExecutor(max_workers=5) as ex:
                    rows=list(ex.map(lambda _:cache.load_json(p), range(10)))
                self.assertEqual(load.call_count,1)
                self.assertTrue(all(r==[1,2,3] for r in rows))
            cache.clear_under(td)

    def test_sliding_window_cache_includes_window_parameters(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);(d/'tables').mkdir();(d/'tables/sliding_window.tsv').write_text('Chr1\t100000\t0.8\t0.6\t0.85\n')
            (d/'summary.json').write_text('{"parameters_resolved":{"window":20,"step":5}}')
            a=query_sliding_windows(td)
            (d/'summary.json').write_text('{"parameters_resolved":{"window":40,"step":5}}')
            b=query_sliding_windows(td)
            self.assertEqual(a['window_kb'],20);self.assertEqual(b['window_kb'],40)
            self.assertNotEqual(a['items'][0]['start'],b['items'][0]['start'])
            cache.clear_under(td)

class ExportTests(unittest.TestCase):
    def test_csv_stream_is_byte_identical(self):
        rows=[['Chr1',i,'中文,带引号"', 'line\nwrap'] for i in range(10000)]
        headers=['chr','pos','text','comment']
        buf=io.StringIO();w=csv.writer(buf);w.writerow(headers);w.writerows(rows)
        expected=('\ufeff'+buf.getvalue()).encode('utf-8')
        chunks=list(csv_chunks(headers,rows,chunk_size=4096))
        self.assertEqual(b''.join(chunks),expected)
        self.assertLess(max(map(len,chunks)), 4200)

    def test_compare_filter_cache_export_and_order(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)/'compare';d.mkdir()
            rows=[dict(chrom='1',pos=i,impact='HIGH' if i%2 else 'LOW',mat_zyg='hom',gene_id='g') for i in range(100)]
            (d/'differential_variants.json').write_text(json.dumps(rows))
            args=dict(impact='HIGH',chrom='1')
            r=query_compare_variants(td,**args,sort_by='pos',sort_dir='desc',page=2,page_size=10)
            self.assertEqual([v['pos'] for v in r['items']],list(range(79,59,-2)))
            _, chunks=stream_compare_variants_csv(td,**args)
            parsed=list(csv.DictReader(io.StringIO(b''.join(chunks).decode('utf-8-sig'))))
            self.assertEqual([int(v['pos']) for v in parsed],list(range(1,100,2)))
            self.assertEqual(query_compare_variants(td,**args)['total'],50)
            cache.clear_under(td)

    def test_small_window_export(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)/'tables';d.mkdir();(d/'sliding_window.tsv').write_text('Chr1\t100000\t0.8\t0.6\t0.85\n')
            _, chunks=stream_filtered_sliding_windows_csv(td,sig='p99')
            self.assertEqual(len(list(csv.DictReader(io.StringIO(b''.join(chunks).decode('utf-8-sig'))))),1)
            cache.clear_under(td)

class RuntimeTests(unittest.TestCase):
    def test_retry_guard_only_active_same_input(self):
        from collections import OrderedDict
        import app.main as main
        import app.routers._shared as shared
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'vcf';p.write_text('a')
            mgr=Mock();mgr.create_and_start_job.side_effect=[{'id':'a','status':'queued'},{'id':'b','status':'queued'},{'id':'c','status':'queued'}]
            mgr.get_job.return_value={'id':'a','status':'running'}
            with patch.object(main,'job_manager',mgr),patch.object(shared,'_recent_submissions',OrderedDict()):
                cfg={'vcf_path':str(p),'mode':'mutmap'}
                self.assertEqual(main._submit_once(cfg)['id'],'a');self.assertEqual(main._submit_once(cfg)['id'],'a')
                self.assertEqual(mgr.create_and_start_job.call_count,1)
                p.write_text('changed');self.assertEqual(main._submit_once(cfg)['id'],'b')
                mgr.get_job.return_value={'id':'b','status':'completed'}
                self.assertEqual(main._submit_once(cfg)['id'],'c')

    def test_valid_report_file_response_and_invalidation(self):
        import app.main as main
        import app.routers.jobs as jobs_router
        from fastapi.responses import FileResponse, HTMLResponse
        from app.summary_report import CLONING_REPORT_MARKER, REPORT_LAYOUT_MARKER
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);(d/'plots').mkdir();plot=d/'plots/p.png';plot.write_bytes(b'x')
            text=CLONING_REPORT_MARKER+REPORT_LAYOUT_MARKER+'<html>report</html>'
            for f in ['report.html','cloning_report.en.html']:(d/f).write_text(text)
            job={'id':'x','name':'x','status':'completed','out_dir':td}
            with patch.object(main.job_manager,'get_job',return_value=job),patch.object(main.job_manager,'get_job_results',return_value={'job':job}),patch.object(jobs_router,'build_cloning_summary_report_html',return_value=text) as build:
                r=main.api_job_summary_report('x',True,'en')
                self.assertIsInstance(r,FileResponse);build.assert_not_called()
                os.utime(plot,(os.path.getmtime(plot)+10,os.path.getmtime(plot)+10))
                r=main.api_job_summary_report('x',False,'en')
                self.assertIsInstance(r,HTMLResponse);build.assert_called_once()

    def test_core_check_handles_zero_window_and_corrupt_summary(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);(d/'qc').mkdir();(d/'tables').mkdir()
            (d/'summary.json').write_text('{"n_windows":0}');(d/'qc/qc_metrics.json').write_text('{}');(d/'tables/snp_index.tsv').write_text('')
            self.assertEqual(inspect_core_outputs(td,'mutmap')['status'],'present')
            (d/'summary.json').write_text('broken')
            self.assertEqual(inspect_core_outputs(td,'mutmap')['status'],'warning')

    def test_diagnostics_do_not_include_logs_by_default(self):
        import app.main as main
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'summary.json';p.write_text('{}')
            job={'id':'a','status':'completed','mode':'mutmap','out_dir':td,'config':{'n_bulk':25}}
            with patch.object(main.job_manager,'get_job',return_value=job),patch.object(main.job_manager,'get_logs',return_value=['log1']) as logs:
                res=json.loads(main.api_job_diagnostics('a').body)
                self.assertNotIn('recent_logs',res);logs.assert_not_called()
                self.assertEqual(res['job']['config']['n_bulk'],25)
                self.assertIn('sha256',res['artifacts']['summary.json'])
                self.assertEqual(json.loads(main.api_job_diagnostics('a',True).body)['recent_logs'],['log1'])
