"""
Smoke-test the optional DeepSeek client (SlabVersion6).

Does nothing destructive and is safe to run anytime:
  * If DEEPSEEK_API_KEY is NOT set, it just prints setup guidance and exits 0.
  * If set, it runs one tiny call per use case and prints the suggestions.

Run:  cd SlabVersion6 && set PYTHONPATH=src && python scripts/deepseek_smoke_test.py
"""

from __future__ import annotations

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from slab_dxf import deepseek_client as ds


def main() -> int:
    print(f"DeepSeek configured: {ds.is_configured()}")
    print(f"Model (general): {ds.model_name()}")
    print(f"Model (unbound): {ds.model_name_unbound()}")
    if not ds.is_configured():
        print(
            "\nNo API key found. To enable, open a NEW terminal after running:\n"
            '  setx DEEPSEEK_API_KEY "sk-...your key..."\n'
            "Optional (defaults to deepseek-v4-flash):\n"
            '  setx DEEPSEEK_MODEL "deepseek-v4-pro"\n'
            "\nThe estimation pipeline does not use this yet - scaffold only."
        )
        return 0

    print("\n--- Use case 1: propose an assumption ---")
    s1 = ds.propose_assumption(
        question="The slab plan has no thickness note. What thickness should I assume?",
        context="Residential RCC framing plan. A general note elsewhere reads "
        "'ALL SLABS ARE 150mm THK. U.N.O'.",
    )
    print(s1)

    print("\n--- Use case 2: suggest a mapping ---")
    s2 = ds.suggest_mapping(
        item_description="A tagged slab near the title 'UPPER GROUND FLR FRAMING'",
        candidates=[
            "GROUND FLOOR FRAMING LAYOUT",
            "UPPER GROUND FLOOR FRAMING LAYOUT",
            "TERRACE FLOOR FRAMING LAYOUT",
        ],
    )
    print(s2)

    print("\n--- Use case 3: correct a mistyped tag ---")
    s3 = ds.correct_tag(
        raw_tag="B1",
        valid_tags=[f"S{i}" for i in range(1, 43)],
        context="This label sits inside the SLAB WORKING DWG plan, not a beam plan.",
    )
    print(s3)
    print("\nResolved (auto-accept high confidence):", ds.resolve(s3))
    return 0


if __name__ == "__main__":
    sys.exit(main())
