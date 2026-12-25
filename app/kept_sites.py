"""One-worker buffer for the filtered records from the bundled MutMap engine.

The buffer is never shared across datasets, processes or runs. If the memory
budget is exhausted, discard the buffer and use the original file readers.
"""
from __future__ import annotations

from array import array
import numpy as np


class KeptSites:
    def __init__(self, plus=False, include_indel=False, limit=160 * 1024 * 1024):
        self.plus = plus
        self.include_indel = include_indel
        self.remaining = limit
        self.blocks = {}
        self.rows = {}
        self.count = 0
        self.enabled = True
        self._common = {}

    def discard(self):
        self.enabled = False
        self.blocks.clear()
        self.rows.clear()

    def __call__(self, cols, record, gt, parent_ad):
        if not self.enabled:
            return
        # The genotype filter has already polarised the bulk to the parental allele.
        if self.plus:
            a, c = record['wt_ref_AD'], record['wt_alt_AD']
        else:
            a, c = map(int, parent_ad.split(','))
            if record['cultivar_GT'] == '1/1':
                a, c = c, a
        chrom, ref, alt = cols[0], cols[3], cols[4]
        gt = gt.replace('|', '/')
        is_snp = len(ref) == len(alt) == 1
        ann = cols[7] if 'ANN=' in cols[7] else ''
        if is_snp and not ann and len(self._common) < 256:
            key = (ref, alt, gt)
            meta = self._common.setdefault(key, (ref, alt, gt, ''))
            self.remaining -= 64
        else:
            meta = (ref, alt, gt, ann)
            self.remaining -= 360 + 4 * (len(ref) + len(alt) + len(gt) + len(ann))
        if chrom not in self.blocks:
            self.blocks[chrom] = (array('d'), [])
            self.remaining -= 640 + 4 * len(chrom)
        if self.remaining < 0:
            self.discard()
            return
        depths, metadata = self.blocks[chrom]
        depths.extend((int(cols[1]), a, record['bulk_ref_AD'], c, record['bulk_alt_AD'],
                       int(is_snp or self.include_indel)))
        metadata.append(meta)
        self.count += 1

    def finish(self, expected):
        if not self.enabled or self.count != expected:
            self.discard()
            return False
        if self.blocks:
            for chrom, (values, metadata) in self.blocks.items():
                arr = np.frombuffer(values, dtype=np.float64).reshape(-1, 6)
                if np.any(arr[1:, 0] < arr[:-1, 0]):
                    order = np.argsort(arr[:, 0], kind="stable")
                    arr = arr[order]
                    metadata = [metadata[i] for i in order]
                self.rows[chrom] = (arr, metadata)
            self.blocks.clear()
        return True

    def row(self, chrom, offset, pos, variant):
        arr, metadata = self.rows[chrom]
        ref, alt, gt, info = metadata[offset]
        actual = 'snp' if len(ref) == len(alt) == 1 else 'indel'
        if arr[offset, 0] != pos or actual != variant:
            raise ValueError("Filtered VCF row does not match SNP-index table")
        return ref, alt, gt, info

    def depths(self, chrom):
        if chrom not in self.rows:
            return np.empty((0, 5))
        arr, _ = self.rows[chrom]
        if not self.include_indel and not arr[:, 5].all():
            return arr[arr[:, 5] != 0, :5]
        return arr[:, :5]
