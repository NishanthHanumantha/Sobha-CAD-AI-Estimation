"""Quick DeepSeek check for demo — run from SlabVersion6: python scripts/check_llm.py"""
from __future__ import annotations

import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "src"))

from slab_dxf import deepseek_client as ds  # noqa: E402


def main() -> int:
    print("DeepSeek status")
    print("  configured:", ds.is_configured())
    print("  model (tags/thickness):", ds.model_name())
    print("  model (unbound/orphans):", ds.model_name_unbound())
    if not ds.is_configured():
        print("  FAIL: set DEEPSEEK_API_KEY in SlabVersion6/.env or repo-root .env")
        return 1
    t0 = time.perf_counter()
    try:
        ds._call_deepseek(
            [{"role": "user", "content": 'Reply JSON only: {"ok": true}'}],
            max_tokens=32,
            timeout_s=20,
            max_retries=1,
        )
        print(f"  API ping: OK ({time.perf_counter() - t0:.1f}s)")
    except ds.DeepSeekError as ex:
        print(f"  API ping: FAIL — {ex}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
