#!/usr/bin/env python3
"""Cost estimate for rerunning note10-a, from the original run's recorded usage (no model calls).

    python3 experiment/estimate.py
    python3 experiment/estimate.py --usd-in 4 --usd-cached 0.20 --usd-out 20

Prices default to the list prices in the frozen configuration (dev.meta.ai, 2026-11-21; USD per million tokens) and
the cached-input price recorded in Note 07's API-CONFIG.md. They are historical: check current pricing. A new run
will differ, because the number of model turns and reasoning tokens depends on the model's behaviour. The caps are
enforced on a conservative bound (all input at the uncached price, failed attempts at their worst case).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "analysis"))
import common  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--usd-in", type=float)
    ap.add_argument("--usd-cached", type=float, default=0.20)
    ap.add_argument("--usd-out", type=float)
    a = ap.parse_args(argv)
    cfg = common.config()
    m = cfg["model"]
    pin, pout, pc = a.usd_in or m["usd_per_m_input"], a.usd_out or m["usd_per_m_output"], a.usd_cached
    tok = dict.fromkeys(("input", "cached", "output", "reasoning", "responses", "requests"), 0)
    recs = common.load_records()
    for r in recs:
        for t in r["turns"]:
            u = t["response"]["usage"]
            tok["input"] += u["input_tokens"]
            tok["cached"] += (u.get("input_tokens_details") or {}).get("cached_tokens", 0)
            tok["output"] += u["output_tokens"]
            tok["reasoning"] += (u.get("output_tokens_details") or {}).get("reasoning_tokens", 0)
            tok["responses"] += 1
            tok["requests"] += len(t["response"]["_meta"]["attempts"])
    billed = ((tok["input"] - tok["cached"]) * pin + tok["cached"] * pc + tok["output"] * pout) / 1e6
    upper = (tok["input"] * pin + tok["output"] * pout) / 1e6
    b = cfg["budget"]["live"]
    print(f"note10-a: {len(recs)} episodes, {m['model_id']}, effort {m['request_params']['reasoning']['effort']}, "
          f"max_output_tokens {m['request_params']['max_output_tokens']}")
    print(f"  original run: {tok['requests']} HTTP requests, {tok['responses']} model responses "
          f"({tok['responses'] / len(recs):.2f} per episode); input {tok['input']:,} tokens (cached {tok['cached']:,}), "
          f"output {tok['output']:,} (reasoning {tok['reasoning']:,})")
    print(f"  prices (USD per million tokens): input {pin}, cached input {pc}, output {pout}")
    print(f"  full rerun at the original usage: about ${billed:.2f} with cached input; ${upper:.2f} with all input "
          "charged at the uncached price (the figure the caps use)")
    print(f"  caps: at most {cfg['max_model_calls_per_episode']} model calls per episode and {m['max_retries']} transport "
          f"retries per call; per-run Budget {b['max_calls']} calls / ${b['max_usd']}; stage cap "
          f"${cfg['series_budget']['stage_cap_usd']}; a family starts only if committed + "
          f"${cfg['stopping']['family_start_guard_usd']:.2f} <= the stage cap")
    print(f"  smoke test (first family, 4 episodes): about ${billed / len(recs) * 4:.2f}")


if __name__ == "__main__":
    main()
