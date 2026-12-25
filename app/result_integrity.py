"""Lightweight output checks; not a biological validation or full checksum."""
import json
import os

def inspect_core_outputs(out_dir, mode):
    required = ["summary.json"]
    if mode == "compare":
        required += ["compare/compare_summary.json", "compare/mutated_genes_summary.csv", "compare/differential_variants.csv",
                     "compare/mutated_genes.json", "compare/differential_variants.json"]
    elif mode == "transgene":
        required += ["transgene/transgene_summary.json", "transgene/transgene_summary.csv"]
    else:
        required += ["qc/qc_metrics.json", "tables/snp_index.tsv", "tables/sliding_window.tsv",
                     "candidates/candidate_regions.tsv", "candidates/candidate_variants.tsv"]
    # A valid zero-window run intentionally does not produce candidate tables.
    if mode not in ("compare", "transgene"):
        try:
            with open(os.path.join(out_dir, "summary.json"), encoding="utf-8") as fh:
                summary = json.load(fh)
            if isinstance(summary, dict) and summary.get("n_windows") == 0:
                required = [r for r in required if not r.startswith("candidates/") and r != "tables/sliding_window.tsv"]
        except (OSError, ValueError):
            pass
    problems = []
    for rel in required:
        path = os.path.join(out_dir, *rel.split("/"))
        try:
            if not os.path.isfile(path):
                problems.append(rel + " (missing)")
            elif rel.endswith(".json") and rel not in ("compare/mutated_genes.json", "compare/differential_variants.json"):
                # These small summaries must be JSON objects. Large arrays are not read here.
                with open(path, encoding="utf-8") as fh:
                    if not isinstance(json.load(fh), dict):
                        problems.append(rel + " (invalid summary)")
            elif rel.startswith("compare/") and os.path.getsize(path) == 0:
                problems.append(rel + " (empty)")
            # Empty SNP/window tables may legitimately mean no retained variants/windows.
        except (OSError, ValueError):
            problems.append(rel + " (unreadable)")
    return {"checked": len(required), "problems": problems, "status": "warning" if problems else "present",
            "scope": "Core file presence and small JSON summary parsing only; no biological validation."}
