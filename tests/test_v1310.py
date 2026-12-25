"""Large table, ambiguous-coordinate, and integration regressions."""
import csv
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app.chrom_stats import (query_candidate_variants, stream_filtered_candidate_variants_csv,
                            _extract_vcf_site_meta)
from mutmap.window import _extract_vcf_annotations

class LargeTableTests(unittest.TestCase):
    def test_large_filtered_pagination_and_stream(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)/'candidates'; d.mkdir(); p=d/'candidate_variants.tsv'
            with p.open('w',encoding='utf-8-sig',newline='') as fh:
                w=csv.writer(fh,delimiter='\t'); w.writerow(['CHROM','POSI','IMPACT','GENE'])
                for i in range(20003):
                    w.writerow(['1' if i%2==0 else '2',i+1,'HIGH' if i%2==0 else 'LOW','gene '+('x'*230)])
            self.assertGreater(p.stat().st_size,4*1024**2)
            args=dict(impact='HIGH',chrom='1',start=100,end=20000,search='gene')
            with patch('app.chrom_stats._load_cached_candidate_variants',side_effect=AssertionError('loaded entire table')):
                r=query_candidate_variants(td,**args,page=2,page_size=17)
                last=query_candidate_variants(td,**args,page=999999,page_size=17)
                _, chunks=stream_filtered_candidate_variants_csv(td,**args)
                chunks=list(chunks)
            rows=list(csv.DictReader(io.StringIO(b''.join(chunks).decode('utf-8-sig'))))
            self.assertEqual(r['total'],9950)
            self.assertEqual(r['total_unfiltered'],20003)
            self.assertEqual(r['items'],rows[17:34])
            self.assertEqual(last['items'],rows[(last['page']-1)*17:])
            self.assertGreater(len(chunks),2)
            self.assertLess(max(map(len,chunks)),70000)

    def test_one_sided_coordinates_filter_and_bom(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)/'candidates';d.mkdir();(d/'candidate_variants.tsv').write_text('CHROM\tPOSI\tIMPACT\n1\t10\tHIGH\n1\t20\tHIGH\n',encoding='utf-8-sig')
            self.assertEqual(query_candidate_variants(td,start=15)['items'][0]['POSI'],'20')
            self.assertEqual(query_candidate_variants(td,end=15)['total'],1)

    def test_ambiguous_coordinate_is_not_guessed(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'test.vcf'
            p.write_text('##fileformat=VCFv4.2\n1\t10\t.\tA\tT\t50\tPASS\tANN=T|effect|HIGH|geneA\n1\t20\t.\tA\tC\t50\tPASS\tANN=C|effect|LOW|geneB\n1\t10\t.\tA\tG\t50\tPASS\tANN=G|effect|LOW|geneC\n')
            self.assertEqual(set(_extract_vcf_site_meta(str(p),{('1',10),('1',20)})),{('1',20)})
            self.assertEqual(set(_extract_vcf_annotations(str(p),{('1',10,'snp'),('1',20,'snp')})),{('1',20,'snp')})
