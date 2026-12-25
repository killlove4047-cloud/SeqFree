"""Regression cases for the scientific-safety changes in the local 1.3.9 build."""
import csv
import gzip
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd
from app.bsa_algorithms import _compute_consensus_regions
from app.compare_analyzer import run_compare_pipeline
from app.express_helper import auto_match_local_genome
from app.primer_designer import design_variant_markers, extract_fasta_region
from app.reference_qc import validate_reference
from app.runner import JobManager
from app.worker import _compute_stage_fingerprint
from app.phenotype_linker import _load_variants_for_phenotype
from mutmap.window import detect_candidate_regions, write_candidate_variants
from mutmap.index import _exact_f2_bulk_pmf, exact_mutmap_plus_pair

HEADER = '##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS\n'

class ScientificSafety(unittest.TestCase):
    def test_negative_and_positive_candidates_keep_sign(self):
        df = pd.DataFrame(dict(CHROM=['1']*2, POSI=[1000,3000], variant=['snp']*2,
                               depth=[30]*2, p99=[.8]*2,p95=[.6]*2,SNPindex=[-.95,.9]))
        win = pd.DataFrame(dict(CHROM=['1']*2, POSI=[1000,3000], mean_p99=[.8]*2,
                                mean_p95=[.6]*2, mean_SNPindex=[-.95,.9]))
        with tempfile.TemporaryDirectory() as tmp:
            regions = detect_candidate_regions(tmp,df,win,1,{'1':4000},mutmap_plus=True)
            self.assertEqual(len(regions),2)
            self.assertEqual(regions[0]['PEAK_SNPINDEX'],-.95)
            self.assertEqual(regions[0]['N_P99_SNPS'],1)
            rows=write_candidate_variants(tmp,df,'',mutmap_plus=True)
            self.assertEqual([r['SNPINDEX'] for r in rows],[-.95,.9])
            self.assertEqual([r['SIGNIFICANCE'] for r in rows],['p99','p99'])
            single=detect_candidate_regions(tmp,df,win,1,{'1':4000},mutmap_plus=False)
            self.assertEqual(len(single),1)
            self.assertEqual(single[0]['PEAK_SNPINDEX'],.9)

    def test_opposite_sign_overlapping_peaks_separate(self):
        df = pd.DataFrame(dict(CHROM=['1']*2, POSI=[1000,1300], variant=['snp']*2,depth=[30]*2,p99=[.8]*2,p95=[.6]*2,SNPindex=[-.95,.9]))
        win = pd.DataFrame(dict(CHROM=['1']*2, POSI=[1000,1300],mean_p99=[.8]*2,mean_p95=[.6]*2,mean_SNPindex=[-.95,.9]))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(len(detect_candidate_regions(tmp,df,win,1,{'1':4000},mutmap_plus=True)),2)

    def test_consensus_no_unsupported_gap_and_split_cores(self):
        win = pd.DataFrame(dict(CHROM=['1']*3,POSI=[1000,1700,2400],mean_SNPindex=[.9,.6,.9],G_prime=[2,1,2],G_FDR=[.01,.3,.01],ED4=[.5,.1,.5]))
        sig=np.array([True,False,True]); all_true=np.ones(3,dtype=bool)
        result=_compute_consensus_regions(win,sig,sig,sig,1000,{'1':4000})
        self.assertEqual(len(result),2)
        self.assertLess(result[0]['END'],result[1]['START'])
        broad=_compute_consensus_regions(win,all_true,sig,sig,1000,{'1':4000})
        self.assertEqual(len(broad),1)
        self.assertEqual(broad[0]['CORE_SEGMENT_COUNT'],2)
        self.assertLess(broad[0]['CORE_SEGMENTS'][0]['end'],broad[0]['CORE_SEGMENTS'][1]['start'])

    def test_two_vcf_missing_or_filtered_wt_not_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); wt=p/'wt.vcf'; mat=p/'mat.vcf'
            wt.write_text(HEADER+'1\t1\t.\tA\t.\t99\tPASS\t.\tGT:DP\t0/0:30\n1\t3\t.\tA\t.\t99\tPASS\t.\tGT:DP\t0/0:1\n1\t4\t.\tA\t.\t99\tLowQual\t.\tGT:DP\t0/0:30\n')
            mat.write_text(HEADER+''.join(f'1\t{i}\t.\tA\tG\t99\tPASS\t.\tGT:DP:AD\t1/1:30:0,30\n' for i in range(1,5)))
            cfg=dict(mode='compare',compare_input_mode='two_vcf',vcf_path=str(mat),wt_vcf_path=str(wt),sample1_index=0,sample2_index=0)
            with patch('app.compare_analyzer._generate_compare_plots'):
                r=run_compare_pipeline(cfg,str(p/'out'))
            self.assertEqual(r['kpi']['n_variants'],1)
            self.assertEqual(r['unverified_wt_count'],3)
            with open(p/'out/compare/unverified_wt_sites.tsv') as fh:
                self.assertEqual({int(row['pos']) for row in csv.DictReader(fh,delimiter='\t')},{2,3,4})

    def test_reference_qc_plain_and_compressed_and_cross_line_indel(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); fa=p/'ref.fa'; gz=p/'ref.fa.gz'; v=p/'v.vcf'; g=p/'g.gff3'
            seq='>1\nACGT\nACGT\n>2\nTTTT\n'
            fa.write_text(seq)
            with gzip.open(gz,'wt') as f:f.write(seq)
            v.write_text('##contig=<ID=1,length=8>\n'+HEADER+'1\t4\t.\tTA\tT\t99\tPASS\t.\tGT\t1/1\n2\t2\t.\tT\tC\t99\tPASS\t.\tGT\t1/1\n')
            g.write_text('1\tx\tgene\t1\t8\t.\t+\t.\tID=g\nChrUn\tx\tgene\t1\t200\t.\t+\t.\tID=un\n')
            for f in [fa,gz]:
                r=validate_reference([str(v)],str(f),str(g)); self.assertEqual(r['checked_ref'],2)
                self.assertEqual(r['unannotated_vcf_contigs'],['2'])
                self.assertEqual(r['ignored_gff_contigs'],['ChrUn'])
            g.write_text('chr01\tx\tgene\t1\t8\t.\t+\t.\tID=bad\n')
            with self.assertRaisesRegex(ValueError,'GFF has no features on VCF contigs'): validate_reference([str(v)],str(fa),str(g))
            g.write_text('1\tx\tgene\t1\t9\t.\t+\t.\tID=g\n')
            with self.assertRaisesRegex(ValueError,'GFF/FASTA'): validate_reference([str(v)],str(fa),str(g))
            v.write_text(v.read_text().replace('\tTA\tT\t','\tTC\tT\t'))
            for f in [fa,gz]:
                with self.assertRaisesRegex(ValueError,'REF-FASTA mismatch'): validate_reference([str(v)],str(f))

    def test_partial_and_ambiguous_auto_reference_not_selected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); a=p/'a.fa'; b=p/'b.fa'; a.write_text('>1\nAAAA\n'); b.write_text('>1\nAAAA\n>2\nCCCC\n')
            class Hub:
                def __init__(self,files):self.files=files
                def list_genomes(self):return {'genomes':[dict(id=str(f),name=f.name,is_ready=True,fasta_path=str(f)) for f in self.files]}
            self.assertIsNone(auto_match_local_genome(['1','2'],Hub([a])))
            self.assertEqual(auto_match_local_genome(['1','2'],Hub([a,b]))['ref_path'],str(b))
            self.assertIsNone(auto_match_local_genome(['1'],Hub([a,b])))

    def test_primer_rejects_mismatched_ref_and_cache_tracks_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            fa=Path(tmp)/'ref.fa';fa.write_text('>1\nAAAA\n')
            self.assertEqual(extract_fasta_region(str(fa),'1',1,2)[0],'AA')
            with self.assertRaisesRegex(ValueError,'REF-FASTA mismatch'):design_variant_markers(str(fa),'1',2,'C','T')
            fa.write_text('>1\nCCCCCC\n')
            self.assertEqual(extract_fasta_region(str(fa),'1',5,6)[0],'CC')

    def test_same_metadata_small_file_changes_fingerprint(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'f';p.write_bytes(b'AAAA');st=p.stat()
            old=_compute_stage_fingerprint(str(p),{})
            p.write_bytes(b'TTTT');os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns))
            self.assertNotEqual(old,_compute_stage_fingerprint(str(p),{}))

    def test_phenotype_signed_snpindex_field(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'candidates';p.mkdir();(p/'candidate_variants.tsv').write_text('CHROM\tPOSI\tREF\tALT\tSNPINDEX\tSIGNIFICANCE\n1\t1\tA\tG\t-0.95\tp99\n')
            self.assertEqual(_load_variants_for_phenotype(tmp,'mutmap_plus')[0]['genetic_ctx']['snp_index'],-.95)

    def test_pmf_exact_small_and_guard(self):
        from math import comb
        d,n=10,3
        expected=[sum(comb(2*n,k)/2**(2*n)*comb(d,x)*(k/(2*n))**x*(1-k/(2*n))**(d-x) for k in range(2*n+1)) for x in range(d+1)]
        actual=_exact_f2_bulk_pmf(d,n)
        self.assertEqual(len(actual),len(expected))
        self.assertTrue(np.allclose(actual,expected,rtol=1e-12,atol=1e-14),f"{actual!r} != {expected!r}")
        with self.assertRaisesRegex(ValueError,'safe budget'):exact_mutmap_plus_pair(2000,2000,20,20,.3)

if __name__ == '__main__':unittest.main()
