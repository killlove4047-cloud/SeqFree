from __future__ import annotations

import inspect
import pathlib
import random
import unittest
from unittest.mock import patch

import numpy as np

from app import genome_compare as gc_mod


ROOT = pathlib.Path(__file__).resolve().parents[1]
BASE_MAP = {"A": 0, "C": 1, "G": 2, "T": 3}


def _naive_unique_kmers(seq: str, k: int, mask: int) -> dict[int, int]:
    counts: dict[int, int] = {}
    first_pos: dict[int, int] = {}
    for i in range(0, len(seq) - k + 1):
        km = seq[i : i + k]
        if any(ch not in BASE_MAP for ch in km):
            continue
        h = 0
        for ch in km:
            h = (h << 2) | BASE_MAP[ch]
        if mask > 0 and (h & mask) != 0:
            continue
        counts[h] = counts.get(h, 0) + 1
        if h not in first_pos:
            first_pos[h] = i
    return {h: pos for h, pos in first_pos.items() if counts[h] == 1}


class GenomeCompareOomFixTests(unittest.TestCase):
    def test_sampled_unique_kmers_exact_equivalence_and_multichunk(self) -> None:
        rng = random.Random(20261220)
        core = "".join(rng.choice("ACGT") for _ in range(380))
        # Include repeated region, N characters, and multi-chunk overlap
        seq = core + "NNNNN" + core[:60] + "".join(rng.choice("ACGT") for _ in range(260))

        for k in (11, 15, 19, 21):
            for mask in (0, 0x7F):
                expected = _naive_unique_kmers(seq, k=k, mask=mask)
                h_arr, p_arr = gc_mod._sampled_unique_kmers_numpy(seq, k=k, mask=mask, chunk_bp=120)
                actual = {int(h): int(p) for h, p in zip(h_arr.tolist(), p_arr.tolist())}
                self.assertEqual(actual, expected, f"Mismatch for k={k}, mask={mask}")

    def test_sampled_unique_kmers_memory_error_retry_fallback(self) -> None:
        rng = random.Random(42)
        seq = "".join(rng.choice("ACGT") for _ in range(1200))
        expected_h, expected_p = gc_mod._sampled_unique_kmers_numpy(seq, k=15, mask=0, chunk_bp=5000)

        real_frombuffer = np.frombuffer
        calls = {"n": 0}

        def flaky_frombuffer(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise MemoryError("simulated tight RAM")
            return real_frombuffer(*args, **kwargs)

        with patch("app.genome_compare.np.frombuffer", side_effect=flaky_frombuffer):
            # Force eff_chunk > 250_000 on first attempt so retry halves/quarters it
            h_arr, p_arr = gc_mod._sampled_unique_kmers_numpy(seq, k=15, mask=0, chunk_bp=2_000_000)
        self.assertGreaterEqual(calls["n"], 2)
        self.assertEqual(h_arr.tolist(), expected_h.tolist())
        self.assertEqual(p_arr.tolist(), expected_p.tolist())

    def test_wsl_minimap2_oom_guards_and_monitor_badge(self) -> None:
        src = inspect.getsource(gc_mod._align_genomes_wsl_minimap2)
        self.assertIn("/proc/meminfo", src)
        self.assertIn("-K 50M", src)
        self.assertIn("-t 2 -K 20M -I 200M", src)

        js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("isMonTwoGenomes", js)
        self.assertIn("isMonSingleBulk", js)
