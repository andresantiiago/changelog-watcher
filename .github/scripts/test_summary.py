"""pytest summary (JUnit XML) as Markdown for $GITHUB_STEP_SUMMARY.

python3 .github/scripts/test_summary.py pytest.xml >> "$GITHUB_STEP_SUMMARY"
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

STATUS = {"failure": "❌ failed", "error": "💥 error", "skipped": "⏭️ skipped", None: "✅ passed"}


def summarize(xml_text: str) -> str:
    root = ET.fromstring(xml_text)
    cases = root.iter("testcase")
    rows, problems = [], []
    counts = dict.fromkeys(STATUS, 0)
    for c in cases:
        name = f"{c.get('classname', '').removeprefix('tests.')}::{c.get('name')}"
        res = next((ch for ch in c if ch.tag in ("failure", "error", "skipped")), None)
        kind = res.tag if res is not None else None
        counts[kind] += 1
        rows.append(f"| {STATUS[kind]} | `{name}` | {float(c.get('time') or 0):.2f}s |")
        if kind in ("failure", "error"):
            detail = ((res.get("message") or "") + "\n" + (res.text or "")).strip()[-3000:]
            problems.append(
                f"<details><summary>{STATUS[kind]} <code>{name}</code></summary>\n\n```\n{detail}\n```\n</details>"
            )
    total = sum(counts.values())
    head = (
        "## Tests\n\n"
        f"**{total}** tests: ✅ {counts[None]} passed · ❌ {counts['failure']} failed · "
        f"💥 {counts['error']} errors · ⏭️ {counts['skipped']} skipped\n"
    )
    parts = [head]
    if problems:
        parts += ["### Failures\n", *problems, ""]
    parts += [
        "<details><summary>All tests</summary>\n",
        "| Result | Test | Time |",
        "|---|---|---|",
        *rows,
        "</details>",
    ]
    return "\n".join(parts) + "\n"


def main(path: str) -> None:
    file = Path(path)
    if not file.exists():  # pytest never ran (install/collection error)
        sys.stdout.write("## Tests\n\n💥 Report not generated: see the test step log.\n")
        return
    sys.stdout.write(summarize(file.read_text()))


if __name__ == "__main__":
    main(sys.argv[1])
