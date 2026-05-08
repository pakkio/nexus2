import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

WIKI_DIR  = Path(__file__).parent / "wiki"
CACHE_DIR = Path(__file__).parent / "cache"
RAW_DIR   = Path(__file__).parent / "raw"
CONVERSATIONS_DIR = WIKI_DIR / "conversations"

for _d in (WIKI_DIR, CACHE_DIR, RAW_DIR, CONVERSATIONS_DIR):
    _d.mkdir(exist_ok=True)

_RESERVED = {"index", "log"}
_page_cache: dict[str, str] = {}


# --- Wiki pages ---

def _path(title: str) -> Path:
    return WIKI_DIR / f"{title.replace('/', '_')}.md"


def _slug(value: str) -> str:
    cleaned = re.sub(r'[^A-Za-z0-9._-]+', '-', value.strip())
    cleaned = cleaned.strip("-._")
    return cleaned or "unknown"


def conversation_path(npc_name: str, player_name: str, when: datetime | None = None) -> Path:
    when = when or datetime.now(timezone.utc)
    stamp = when.strftime("%Y%m%d_%H%M%S")
    filename = f"{_slug(npc_name)}-{_slug(player_name)}-{stamp}.md"
    return CONVERSATIONS_DIR / filename


def save_conversation(npc_name: str, player_name: str, content: str, when: datetime | None = None) -> str:
    path = conversation_path(npc_name, player_name, when=when)
    path.write_text(content)
    return str(path.relative_to(WIKI_DIR))


def list_conversations() -> list[str]:
    return sorted((path.name for path in CONVERSATIONS_DIR.glob("*.md")), reverse=True)


def conversation_metadata(filename: str) -> dict | None:
    safe_name = Path(filename).name
    match = re.match(r"^(?P<npc>.+)-(?P<player>.+)-(?P<stamp>\d{8}_\d{6})\.md$", safe_name)
    if not match:
        return None
    stamp = match.group("stamp")
    try:
        when = datetime.strptime(stamp, "%Y%m%d_%H%M%S")
    except ValueError:
        return None
    return {
        "filename": safe_name,
        "npc": match.group("npc"),
        "player": match.group("player"),
        "stamp": stamp,
        "date": when.strftime("%Y-%m-%d"),
        "datetime": when,
    }


def filter_conversations(
    npc: str = "",
    player: str = "",
    date_min: str = "",
    date_max: str = "",
    npc_exact: bool = False,
    player_exact: bool = False,
    sort: str = "newest",
    limit: int = 0,
) -> list[dict]:
    npc_filter = npc.strip().lower()
    player_filter = player.strip().lower()
    min_date = date_min.strip()
    max_date = date_max.strip()
    results = []

    for filename in list_conversations():
        meta = conversation_metadata(filename)
        if meta is None:
            continue
        if npc_filter:
            npc_value = meta["npc"].lower()
            if npc_exact and npc_filter != npc_value:
                continue
            if not npc_exact and npc_filter not in npc_value:
                continue
        if player_filter:
            player_value = meta["player"].lower()
            if player_exact and player_filter != player_value:
                continue
            if not player_exact and player_filter not in player_value:
                continue
        if min_date and meta["date"] < min_date:
            continue
        if max_date and meta["date"] > max_date:
            continue
        results.append(meta)
        if limit and len(results) >= limit:
            break

    results.sort(key=lambda item: item["stamp"], reverse=(sort != "oldest"))
    return results


def _serialize_conversation_meta(meta: dict) -> dict:
    return {
        "filename": meta["filename"],
        "npc": meta["npc"],
        "player": meta["player"],
        "stamp": meta["stamp"],
        "date": meta["date"],
    }


def read_conversation(filename: str) -> str:
    safe_name = Path(filename).name
    path = CONVERSATIONS_DIR / safe_name
    if not path.exists() or path.suffix != ".md":
        return f"Conversation '{filename}' does not exist."
    lines = []
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("**") and " commands" not in stripped and " applied_state" not in stripped and " sl_commands" not in stripped:
            lines.append(stripped)
        elif stripped.startswith("Data UTC:"):
            lines.append(stripped)
    return "\n".join(lines[-7:]) if lines else f"Conversation '{filename}' has no dialogue."


def player_profile_page_title(player_name: str) -> str:
    return f"Profilo Giocatore - {player_name}"


def player_inventory_page_title(player_name: str) -> str:
    return f"Inventario Giocatore - {player_name}"


def command_reference_page_title() -> str:
    return "Riferimento Comandi"


def conversation_stem(filename: str) -> str:
    return Path(filename).stem


def conversation_summary_page_title(filename: str) -> str:
    return f"Sommario della Conversazione - {conversation_stem(filename)}"


def conversation_commands_page_title(filename: str) -> str:
    return f"Comandi della Conversazione - {conversation_stem(filename)}"


def read_page(title: str) -> str:
    if title in _page_cache:
        return _page_cache[title]

    # Exact match
    p = _path(title)
    if p.exists():
        _page_cache[title] = p.read_text()
        return _page_cache[title]

    # Case-insensitive match
    title_lower = title.lower()
    for path in sorted(WIKI_DIR.glob("*.md")):
        if path.stem in _RESERVED:
            continue
        if path.stem.lower() == title_lower:
            _page_cache[title] = path.read_text()
            return _page_cache[title]

    # Content search fallback (handles Italian queries vs English titles)
    results_json = search_pages(title)
    if results_json and results_json != "[]":
        results = json.loads(results_json)
        title_lower = title.lower()
        for r in results:
            found = _path(r["title"])
            if not found.exists():
                continue
            first_heading = next(
                (l.lstrip("#").strip() for l in found.read_text().splitlines() if l.startswith("#")),
                ""
            )
            if title_lower in first_heading.lower():
                return found.read_text()
        if len(results) == 1:
            found = _path(results[0]["title"])
            if found.exists():
                return found.read_text()
        return f"Page '{title}' not found. Closest matches:\n{results_json}"

    return f"Page '{title}' does not exist."


def write_page(title: str, content: str) -> str:
    _path(title).write_text(content)
    _page_cache[title] = content
    return f"Page '{title}' written ({len(content)} chars)."


def append_page(title: str, content: str) -> str:
    existing = read_page(title)
    if existing == f"Page '{title}' does not exist.":
        return f"Page '{title}' does not exist. Use write_page to create it first."
    updated = existing + "\n" + content
    write_page(title, updated)
    return f"Appended {len(content)} chars to '{title}'."


def delete_page(title: str) -> str:
    if title in _RESERVED:
        return f"Page '{title}' is system-managed and cannot be deleted."
    p = _path(title)
    _page_cache.pop(title, None)
    if p.exists():
        p.unlink()
        return f"Page '{title}' deleted."
    return f"Page '{title}' does not exist."


def delete_conversations_by(npc: str = "", player: str = "") -> int:
    deleted = 0
    for meta in filter_conversations(npc=npc, player=player):
        path = CONVERSATIONS_DIR / meta["filename"]
        if path.exists():
            path.unlink()
            deleted += 1
        delete_page(conversation_summary_page_title(meta["filename"]))
        delete_page(conversation_commands_page_title(meta["filename"]))
    return deleted


def list_pages() -> str:
    pages = sorted(p.stem for p in WIKI_DIR.glob("*.md") if p.stem not in _RESERVED)
    return json.dumps(pages) if pages else "[]"


def _is_lore_page(stem: str) -> bool:
    low = stem.lower()
    return not (
        low.startswith("conversation") or
        low.startswith("sommario della conversazione") or
        low.startswith("comandi della conversazione") or
        low.startswith("player ") or
        low.startswith("profilo giocatore") or
        low.startswith("inventario giocatore")
    )


def search_pages(query: str) -> str:
    query_lower = query.lower()
    matches = []
    for p in sorted(WIKI_DIR.glob("*.md")):
        if p.stem in _RESERVED or not _is_lore_page(p.stem):
            continue
        text = p.read_text()
        if query_lower in p.stem.lower() or query_lower in text.lower():
            snippet = next((l.strip() for l in text.splitlines() if l.strip()), "")
            matches.append({"title": p.stem, "snippet": snippet[:120]})
    return json.dumps(matches) if matches else "[]"


# --- Cache (QA answers) ---

def _cache_path(question: str) -> Path:
    safe = re.sub(r'[/:*?"<>|\\]', '_', question.strip())[:120]
    return CACHE_DIR / f"{safe}.md"


def read_cache(question: str) -> str | None:
    p = _cache_path(question)
    return p.read_text() if p.exists() else None


def write_cache(question: str, content: str) -> None:
    _cache_path(question).write_text(content)


# --- Raw ingested documents ---

def save_raw(text: str, source: str = "") -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    safe_src = re.sub(r'[/:*?"<>|\\]', '_', source)[:40]
    name = f"{ts}_{safe_src}.txt" if safe_src else f"{ts}.txt"
    (RAW_DIR / name).write_text(text)
    return name


# --- System-managed wiki files ---

def rebuild_index() -> None:
    page_titles = json.loads(list_pages())
    pages = [(title, read_page(title)) for title in page_titles]
    if not pages:
        _path("index").write_text("# Wiki Index\n\n_Empty._\n")
        return

    lines = ["# Wiki Index\n", f"_{len(pages)} pages — last updated {_now()}_\n"]
    for title, text in pages:
        summary = next(
            (l.strip() for l in text.splitlines() if l.strip() and not l.startswith("#")),
            ""
        )
        summary = re.sub(r"\*\*([^*]+)\*\*", r"\1", summary)[:300]
        links = sorted(set(re.findall(r'\[\[([^\]|]+)(?:\|[^\]]*)?\]\]', text)))
        link_str = ", ".join(f"[[{l}]]" for l in links[:5]) + ("…" if len(links) > 5 else "")
        lines.append(f"## [[{title}]]\n{summary}\n\n_Links: {link_str}_\n")

    _path("index").write_text("\n".join(lines))


def append_log(operation: str, detail: str) -> None:
    log_path = _path("log")
    header = "# Wiki Log\n\n" if not log_path.exists() else ""
    entry = f"- `{_now()}` **{operation}** — {detail}\n"
    with open(log_path, "a") as f:
        f.write(header + entry)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


# --- Tool definitions for the LLM agent ---

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_page",
            "description": "Read an existing wiki page by title.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Page title (filename without .md)"},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_page",
            "description": "Create or overwrite a wiki page. Use markdown with [[WikiLinks]] for related pages.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Page title"},
                    "content": {"type": "string", "description": "Full markdown content of the page"},
                },
                "required": ["title", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "append_page",
            "description": "Append markdown content to the end of an existing wiki page.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Page title"},
                    "content": {"type": "string", "description": "Markdown content to append"},
                },
                "required": ["title", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_page",
            "description": "Delete a wiki page.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Page title to delete"},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_pages",
            "description": "List all existing wiki page titles.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_pages",
            "description": "Search wiki pages by keyword (checks titles and content).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search keyword or phrase"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_conversations",
            "description": "List saved conversation memories.",
            "parameters": {
                "type": "object",
                "properties": {
                    "npc": {"type": "string", "description": "Optional NPC name filter"},
                    "player": {"type": "string", "description": "Optional player name filter"},
                    "date_min": {"type": "string", "description": "Optional minimum date YYYY-MM-DD"},
                    "date_max": {"type": "string", "description": "Optional maximum date YYYY-MM-DD"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_conversation",
            "description": "Read a saved conversation memory by filename.",
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {"type": "string", "description": "Conversation filename"},
                },
                "required": ["filename"],
            },
        },
    },
]

DISPATCH = {
    "read_page":    lambda args: read_page(**args),
    "write_page":   lambda args: write_page(**args),
    "append_page":  lambda args: append_page(**args),
    "delete_page":  lambda args: delete_page(**args),
    "list_pages":   lambda _: list_pages(),
    "search_pages": lambda args: search_pages(**args),
    "list_conversations": lambda args: json.dumps([
        _serialize_conversation_meta(meta)
        for meta in filter_conversations(**{**args, "limit": 3})
    ]),
    "read_conversation": lambda args: read_conversation(**args),
}
