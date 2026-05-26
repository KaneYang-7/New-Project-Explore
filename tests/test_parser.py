"""Offline parser smoke test — no network required.

Run with:  python3 tests/test_parser.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from update_earnings import extract_metrics, render_results_block, Extracted


def main() -> int:
    fixture = Path(__file__).parent / "fixtures" / "crm_q4fy26_sample.txt"
    text = fixture.read_text(encoding="utf-8")
    ex = extract_metrics(text)

    failures = []
    if ex.revenue != "$11.2 billion":
        failures.append(f"revenue: got {ex.revenue!r}, want '$11.2 billion'")
    if not ex.eps_gaap or "1.81" not in ex.eps_gaap:
        failures.append(f"eps_gaap: got {ex.eps_gaap!r}, want one containing '1.81'")
    if not ex.eps_non_gaap or "3.15" not in ex.eps_non_gaap:
        failures.append(f"eps_non_gaap: got {ex.eps_non_gaap!r}, want one containing '3.15'")
    if not any("Agentforce" in s for s in ex.snippets):
        failures.append("no AI/Agentforce snippet captured")

    print("Extracted:")
    print(f"  revenue:      {ex.revenue}")
    print(f"  eps_gaap:     {ex.eps_gaap}")
    print(f"  eps_non_gaap: {ex.eps_non_gaap}")
    print(f"  snippets:     {len(ex.snippets)}")
    for s in ex.snippets[:3]:
        print(f"    - {s[:120]}")

    ex.filing_url = "https://example.com/fixture"
    ex.filing_date = "2026-02-25"
    block = render_results_block("CRM", ex)
    assert "<!-- RESULTS:CRM:START -->" in block
    assert "<!-- RESULTS:CRM:END -->" in block

    if failures:
        print("\nFAIL:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("\nOK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
