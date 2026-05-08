"""Rename English wiki page titles to Italian and sort Pagine Correlate links."""
import re
from pathlib import Path

WIKI_DIR = Path(__file__).parent / "wiki"

RENAME_MAP = {
    "Ancient Ruins":       "Rovine Antiche",
    "City":                "Città",
    "City Conflict":       "Conflitto della Città",
    "Command Reference":   "Riferimento Comandi",
    "Factions of Eldoria": "Fazioni di Eldoria",
    "Forest":              "Foresta",
    "Key Artifacts":       "Artefatti Chiave",
    "Liminal Void":        "Vuoto Liminale",
    "Mountain":            "Montagna",
    "Nexus of Paths":      "Nexus dei Sentieri",
    "Quest Chain":         "Catena delle Missioni",
    "Sanctum of Whispers": "Santuario dei Sussurri",
    "Tavern":              "Taverna",
    "The Shattered Veil":  "Il Velo Infranto",
    "The Veil":            "Il Velo",
    "Three Paths":         "Tre Vie",
    "Village":             "Villaggio",
    "Weavers":             "Tessitori",
    "Whispers of Oblivion":"Sussurri dell'Oblio",
    # Player pages
    "Player Profile - Claudio":   "Profilo Giocatore - Claudio",
    "Player Inventory - Claudio": "Inventario Giocatore - Claudio",
}

# Also rename Conversation Summary/Commands files (prefix rename)
CONV_PREFIX_MAP = {
    "Conversation Summary - ":  "Sommario della Conversazione - ",
    "Conversation Commands - ": "Comandi della Conversazione - ",
}

LINK_RE = re.compile(r'\[\[([^\]|]+?)(?:\|([^\]]+))?\]\]')
PAGINE_SECTION_RE = re.compile(r'^## Pagine Correlate\s*$', re.MULTILINE)


def replace_links(text: str) -> str:
    def sub(m: re.Match) -> str:
        target = m.group(1).strip()
        display = m.group(2)
        new_target = RENAME_MAP.get(target, target)
        # also apply conv prefix renames inside links (unlikely but safe)
        for old_pre, new_pre in CONV_PREFIX_MAP.items():
            if new_target.startswith(old_pre):
                new_target = new_pre + new_target[len(old_pre):]
                break
        return f"[[{new_target}]]" if display is None else f"[[{new_target}|{display}]]"
    return LINK_RE.sub(sub, text)


def sort_pagine_correlate(text: str) -> str:
    """Sort the bullet list under ## Pagine Correlate alphabetically."""
    lines = text.splitlines(keepends=True)
    result = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if re.match(r'^## Pagine Correlate\s*$', line.rstrip()):
            result.append(line)
            i += 1
            bullet_lines = []
            # collect consecutive bullet lines
            while i < len(lines) and lines[i].lstrip().startswith("- "):
                bullet_lines.append(lines[i])
                i += 1
            # sort by the link target (first [[...]])
            def sort_key(bl):
                m = LINK_RE.search(bl)
                return m.group(1).lower() if m else bl.lower()
            bullet_lines.sort(key=sort_key)
            result.extend(bullet_lines)
        else:
            result.append(line)
            i += 1
    return "".join(result)


def update_heading(text: str, old_title: str, new_title: str) -> str:
    """Replace '# OldTitle' heading if present."""
    return re.sub(
        r'^# ' + re.escape(old_title) + r'\s*$',
        f"# {new_title}",
        text,
        count=1,
        flags=re.MULTILINE,
    )


# ── Step 1: update content of every .md in wiki/ (not subdirs) ──────────────
for md in WIKI_DIR.glob("*.md"):
    text = md.read_text(encoding="utf-8")
    text = replace_links(text)
    text = sort_pagine_correlate(text)
    md.write_text(text, encoding="utf-8")

print("Step 1 done: WikiLinks updated and Pagine Correlate sorted.")

# ── Step 2: rename lore files and fix their headings ────────────────────────
for old, new in RENAME_MAP.items():
    old_path = WIKI_DIR / f"{old}.md"
    new_path = WIKI_DIR / f"{new}.md"
    if old_path.exists():
        text = old_path.read_text(encoding="utf-8")
        text = update_heading(text, old, new)
        old_path.write_text(text, encoding="utf-8")
        old_path.rename(new_path)
        print(f"  Renamed: {old!r} → {new!r}")
    elif new_path.exists():
        print(f"  Already done: {new!r}")
    else:
        print(f"  NOT FOUND: {old!r}")

# ── Step 3: rename Conversation Summary/Commands files ──────────────────────
for md in list(WIKI_DIR.glob("*.md")):
    stem = md.stem
    for old_pre, new_pre in CONV_PREFIX_MAP.items():
        if stem.startswith(old_pre):
            new_stem = new_pre + stem[len(old_pre):]
            new_path = WIKI_DIR / f"{new_stem}.md"
            md.rename(new_path)
            print(f"  Conv renamed: {stem!r} → {new_stem!r}")
            break

print("Migration complete.")
