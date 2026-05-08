"""Sort ## Pagine Correlate bullet lists alphabetically in all lore wiki pages."""
import re
from pathlib import Path

WIKI_DIR = Path(__file__).parent / "wiki"
LINK_RE = re.compile(r'\[\[([^\]|]+?)(?:\|[^\]])?\]\]')


def sort_pagine_correlate(text: str) -> str:
    lines = text.splitlines(keepends=True)
    result = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if re.match(r'^## Pagine Correlate\s*$', line.rstrip()):
            result.append(line)
            i += 1
            # skip blank lines between heading and list
            while i < len(lines) and lines[i].strip() == "":
                result.append(lines[i])
                i += 1
            # collect bullet lines (deduplicated)
            seen = set()
            bullet_lines = []
            while i < len(lines) and lines[i].lstrip().startswith("- "):
                bl = lines[i]
                m = LINK_RE.search(bl)
                key = m.group(1) if m else bl.strip()
                if key not in seen:
                    seen.add(key)
                    bullet_lines.append(bl)
                i += 1
            bullet_lines.sort(key=lambda bl: (LINK_RE.search(bl).group(1).lower() if LINK_RE.search(bl) else bl.lower()))
            result.extend(bullet_lines)
        else:
            result.append(line)
            i += 1
    return "".join(result)


changed = 0
for md in sorted(WIKI_DIR.glob("*.md")):
    text = md.read_text(encoding="utf-8")
    new_text = sort_pagine_correlate(text)
    if new_text != text:
        md.write_text(new_text, encoding="utf-8")
        changed += 1
        print(f"  Sorted: {md.stem}")

print(f"\nDone. {changed} files updated.")
