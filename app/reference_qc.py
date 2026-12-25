"""Bounded, deterministic reference preflight; not a proof of assembly identity."""
from collections import defaultdict
import os
import random
import re
from app.vcf_utils import open_text_auto


def validate_reference(vcf_paths, fasta_path, gff_path=None, samples_per_contig=32):
    """Check all observed contig names and bounds, declared lengths, and sampled REF alleles.

    Reservoir sampling is deterministic and memory bounded per contig. GFF features
    may legitimately cover only a subset of the assembly. No implicit contig aliasing.
    """
    from app.primer_designer import _get_fasta_index, extract_fasta_region
    rng = random.Random(42)
    samples = defaultdict(list)
    seen = defaultdict(int)
    max_pos = defaultdict(int)
    declared = {}
    for path in vcf_paths:
        if not path:
            continue
        with open_text_auto(path) as fh:
            for n, line in enumerate(fh, 1):
                if line.startswith('##contig=<'):
                    id_m = re.search(r'(?:<|,)ID=([^,>]+)', line)
                    ln_m = re.search(r'(?:<|,)length=(\d+)', line, re.I)
                    if id_m and ln_m:
                        c, ln = id_m.group(1), int(ln_m.group(1))
                        if c in declared and declared[c] != ln:
                            raise ValueError(f'VCF contig length conflict: {c}')
                        declared[c] = ln
                if line.startswith('#') or not line.strip():
                    continue
                cols = line.split('\t', 5)
                if len(cols) < 5:
                    raise ValueError(f'Malformed VCF at line {n}: {path}')
                c, p, ref = cols[0], int(cols[1]), cols[3].upper()
                if p < 1 or not ref:
                    raise ValueError(f'Invalid VCF coordinate/REF: {c}:{p}')
                max_pos[c] = max(max_pos[c], p + len(ref) - 1)
                if not set(ref) <= set('ACGT'):
                    continue
                seen[c] += 1
                bucket = samples[c]
                i = seen[c]
                if len(bucket) < samples_per_contig:
                    bucket.append((p, ref))
                else:
                    j = rng.randrange(i)
                    if j < samples_per_contig:
                        bucket[j] = (p, ref)
                if n % 500000 == 0:
                    print(f'[Reference QC] scanned {n:,} VCF lines', flush=True)
    if not max_pos:
        raise ValueError('VCF contains no variant records; reference cannot be verified.')
    lengths = {}
    checked = 0
    # Compressed FASTA: sequentially collect only sampled subsequences, not whole chromosomes.
    if str(fasta_path).lower().endswith(('.gz', '.bgz')):
        c = None
        offset = 0
        pending = []
        active = []
        idx = 0
        def finish():
            if c is not None:
                lengths[c] = offset
                if active or idx < len(pending):
                    raise ValueError(f'REF position outside FASTA: {c}')
        with open_text_auto(fasta_path) as fh:
            for line in fh:
                if line.startswith('>'):
                    finish()
                    c = line[1:].split()[0]
                    if c in lengths:
                        raise ValueError(f'Duplicate FASTA contig: {c}')
                    offset = 0
                    pending = sorted(samples.get(c, []))
                    active = []
                    idx = 0
                    continue
                if c is None:
                    continue
                seq = line.strip().upper()
                end = offset + len(seq)
                while idx < len(pending) and pending[idx][0] <= end:
                    p, ref = pending[idx]
                    active.append((p, ref, ''))
                    idx += 1
                rest = []
                for p, ref, value in active:
                    lo = max(p - 1, offset) - offset
                    hi = min(p - 1 + len(ref), end) - offset
                    value += seq[lo:hi]
                    if len(value) == len(ref):
                        if value != ref:
                            raise ValueError(f'REF-FASTA mismatch / 参考序列不匹配: {c}:{p}, VCF={ref}, FASTA={value}')
                        checked += 1
                    else:
                        rest.append((p, ref, value))
                active = rest
                offset = end
            finish()
    else:
        lengths = {c: e[0] for c,e in _get_fasta_index(fasta_path).items()}
        for c, bucket in samples.items():
            if c not in lengths:
                raise ValueError(f'VCF contig not found in FASTA: {c}')
            for p, ref in bucket:
                value, _, _, _ = extract_fasta_region(fasta_path, c, p, p+len(ref)-1)
                if value != ref:
                    raise ValueError(f'REF-FASTA mismatch / 参考序列不匹配: {c}:{p}, VCF={ref}, FASTA={value}')
                checked += 1
    unobserved_declared_mismatches = []
    for c, end in max_pos.items():
        if c not in lengths or end > lengths[c]:
            raise ValueError(f'VCF contig/coordinate not compatible with FASTA: {c}:{end}')
    for c, ln in declared.items():
        if c not in lengths or lengths[c] != ln:
            if c in max_pos:
                raise ValueError(f'VCF/FASTA contig length mismatch: {c}: VCF={ln}, FASTA={lengths.get(c)}')
            unobserved_declared_mismatches.append({'contig': c, 'vcf_length': ln, 'fasta_length': lengths.get(c)})
    gff_contigs = set()
    ignored_gff_contigs = set()
    if gff_path:
        with open_text_auto(gff_path) as fh:
            for line in fh:
                if line.startswith('##FASTA'):
                    break
                if line.startswith('#') or not line.strip():
                    continue
                cols = line.rstrip('\r\n').split('\t')
                if len(cols) != 9:
                    continue
                c = cols[0]
                if c not in lengths:
                    ignored_gff_contigs.add(c)
                    continue
                start, end = int(cols[3]), int(cols[4])
                if start < 1 or end < start or end > lengths[c]:
                    raise ValueError(f'GFF/FASTA contig or feature bounds mismatch: {c}:{start}-{end}')
                gff_contigs.add(c)
        if not gff_contigs or not (gff_contigs & set(max_pos)):
            raise ValueError('GFF has no features on VCF contigs.')
    if not checked:
        raise ValueError('No unambiguous VCF REF alleles available to check.')
    return dict(status='sampled_compatible', checked_ref=checked, observed_contigs=len(max_pos), declared_lengths=len(declared), gff_contigs=len(gff_contigs), unannotated_vcf_contigs=sorted(set(max_pos)-gff_contigs) if gff_path else [], ignored_gff_contigs=sorted(ignored_gff_contigs) if gff_path else [], unobserved_declared_mismatches=unobserved_declared_mismatches, limitation='Sampled REF and coordinates only; not a complete assembly identity or annotation version proof.')
