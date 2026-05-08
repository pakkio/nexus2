import html
import json
import os
import re
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

import wiki
import generate_conversation as gc

_SESSIONS: dict[str, dict] = {}
_SESSIONS_LOCK = threading.Lock()


HOST = "0.0.0.0"
PORT = 6001
BASE_PATH = os.getenv("WIKI_BASE_PATH", "").rstrip("/")


def _url(path: str) -> str:
    if not path.startswith("/"):
        path = "/" + path
    return f"{BASE_PATH}{path}"


def _layout(title: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)}</title>
  <style>
    :root {{
      color-scheme: light dark;
      --bg: #0f172a;
      --panel: #111827;
      --panel-2: #1f2937;
      --text: #e5e7eb;
      --muted: #94a3b8;
      --link: #93c5fd;
      --border: #334155;
      --accent: #22c55e;
    }}
    body {{
      margin: 0;
      font-family: Arial, sans-serif;
      background: var(--bg);
      color: var(--text);
    }}
    a {{ color: var(--link); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .wrap {{ max-width: 1100px; margin: 0 auto; padding: 24px; }}
    .topbar {{ display: flex; gap: 12px; flex-wrap: wrap; align-items: center; margin-bottom: 20px; }}
    .brand {{ font-size: 20px; font-weight: 700; color: var(--text); }}
    .search {{ display: flex; gap: 8px; flex: 1; min-width: 280px; }}
    input[type=text] {{
      flex: 1;
      padding: 10px 12px;
      border: 1px solid var(--border);
      border-radius: 8px;
      background: var(--panel);
      color: var(--text);
    }}
    input[type=date] {{
      padding: 10px 12px;
      border: 1px solid var(--border);
      border-radius: 8px;
      background: var(--panel);
      color: var(--text);
    }}
    button {{
      padding: 10px 14px;
      border: 1px solid var(--border);
      border-radius: 8px;
      background: var(--panel-2);
      color: var(--text);
      cursor: pointer;
    }}
    .grid {{ display: grid; grid-template-columns: 280px 1fr; gap: 20px; }}
    .card {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px;
    }}
    .sidebar ul {{ list-style: none; margin: 0; padding: 0; }}
    .sidebar li {{ margin: 0 0 8px; }}
    .muted {{ color: var(--muted); }}
    .content h1, .content h2, .content h3 {{ line-height: 1.2; }}
    .content p, .content li {{ line-height: 1.6; }}
    .content code {{ background: #0b1220; padding: 2px 4px; border-radius: 4px; }}
    .content pre {{ overflow-x: auto; padding: 12px; background: #0b1220; border-radius: 8px; }}
    .content ul {{ padding-left: 20px; }}
    .pill {{ display: inline-block; padding: 2px 8px; border-radius: 999px; background: #052e16; color: #86efac; font-size: 12px; }}
    .results li {{ margin-bottom: 12px; }}
    .filters {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)) repeat(2, auto) minmax(120px, auto) auto; gap: 10px; margin-bottom: 16px; }}
    .filters .field {{ display: flex; flex-direction: column; gap: 6px; }}
    .filters label {{ color: var(--muted); font-size: 12px; }}
    .filters select {{ padding: 10px 12px; border: 1px solid var(--border); border-radius: 8px; background: var(--panel); color: var(--text); }}
    @media (max-width: 900px) {{
      .grid {{ grid-template-columns: 1fr; }}
      .filters {{ grid-template-columns: 1fr; }}
    }}
  </style>
</head>
<body>
  <div class="wrap">
    {body}
  </div>
</body>
</html>
"""


def _sidebar(current: str | None = None) -> str:
    all_pages = json.loads(wiki.list_pages())
    pages = [t for t in all_pages if wiki._is_lore_page(t)]
    items = []
    for title in pages:
        label = html.escape(title)
        href = _url(f"/page/{quote(title)}")
        if title == current:
            items.append(f'<li><span class="pill">open</span> <a href="{href}">{label}</a></li>')
        else:
            items.append(f'<li><a href="{href}">{label}</a></li>')
    return (
        '<div class="card sidebar">'
        '<h3>Pages</h3>'
        f'<div class="muted">{len(pages)} pages</div>'
        '<ul>' + "".join(items) + '</ul>'
        '</div>'
    )


def _conversation_sidebar(conversations: list[dict], current: str | None = None) -> str:
    items = []
    for meta in conversations[:20]:
        name = meta["filename"]
        label = html.escape(name)
        href = _url(f"/conversation/{quote(name)}")
        if name == current:
            items.append(f'<li><span class="pill">open</span> <a href="{href}">{label}</a></li>')
        else:
            items.append(f'<li><a href="{href}">{label}</a></li>')
    if not items:
        items.append('<li class="muted">No saved conversations.</li>')
    return (
        '<div class="card sidebar">'
        '<h3>Conversations</h3>'
        f'<div class="muted">{len(conversations)} saved</div>'
        '<ul>' + "".join(items) + '</ul>'
        '</div>'
    )


def _player_pages() -> list[str]:
    return [
        title
        for title in json.loads(wiki.list_pages())
        if title.startswith("Profilo Giocatore - ") or title.startswith("Inventario Giocatore - ")
    ]


def _player_sidebar(current: str | None = None) -> str:
    pages = _player_pages()
    items = []
    for title in pages:
        label = html.escape(title)
        href = _url(f"/page/{quote(title)}")
        if title == current:
            items.append(f'<li><span class="pill">open</span> <a href="{href}">{label}</a></li>')
        else:
            items.append(f'<li><a href="{href}">{label}</a></li>')
    if not items:
        items.append('<li class="muted">No player pages.</li>')
    return (
        '<div class="card sidebar">'
        '<h3>Players</h3>'
        f'<div class="muted">{len(pages)} pages</div>'
        '<ul>' + "".join(items) + '</ul>'
        '</div>'
    )


def _topbar(query: str = "") -> str:
    safe_query = html.escape(query)
    return f"""
    <div class="topbar">
      <a class="brand" href="{_url('/')}">Nexus Wiki</a>
      <a href="{_url('/conversations')}">Conversations</a>
      <a href="{_url('/players')}">Players</a>
      <a href="{_url('/graph')}">Graph</a>
      <a href="{_url('/chat')}">Chat</a>
      <form class="search" method="get" action="{_url('/search')}">
        <input type="text" name="q" value="{safe_query}" placeholder="Search wiki pages">
        <button type="submit">Search</button>
      </form>
    </div>
    """


def _render_inline(text: str) -> str:
    parts = re.split(r'(\[\[[^\]]+?\]\])', text)
    out = []
    for part in parts:
        m = re.fullmatch(r'\[\[([^\]|]+?)(?:\|([^\]]+))?\]\]', part)
        if m:
            target = m.group(1).strip()
            display = (m.group(2) or m.group(1)).strip()
            out.append(f'<a href="{_url(f"/page/{quote(target)}")}">{html.escape(display)}</a>')
        else:
            escaped = html.escape(part)
            escaped = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', escaped)
            escaped = re.sub(r'\*(.+?)\*', r'<em>\1</em>', escaped)
            escaped = re.sub(r'_(.+?)_', r'<em>\1</em>', escaped)
            out.append(escaped)
    return "".join(out)


def _render_markdown(md: str) -> str:
    lines = md.splitlines()
    out = []
    in_list = False
    in_code = False

    for line in lines:
        stripped = line.rstrip()

        if stripped.startswith("```"):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append("</pre>" if in_code else "<pre><code>")
            in_code = not in_code
            continue

        if in_code:
            out.append(html.escape(line))
            continue

        if not stripped:
            if in_list:
                out.append("</ul>")
                in_list = False
            continue

        if stripped.startswith("# "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<h1>{_render_inline(stripped[2:])}</h1>")
            continue

        if stripped.startswith("## "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<h2>{_render_inline(stripped[3:])}</h2>")
            continue

        if stripped.startswith("### "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<h3>{_render_inline(stripped[4:])}</h3>")
            continue

        if stripped.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_render_inline(stripped[2:])}</li>")
            continue

        if in_list:
            out.append("</ul>")
            in_list = False

        out.append(f"<p>{_render_inline(stripped)}</p>")

    if in_list:
        out.append("</ul>")
    if in_code:
        out.append("</code></pre>")

    return "\n".join(out)


def _conversation_structured_html(content: str) -> str:
    blocks = []
    lines = content.splitlines()
    i = 0

    while i < len(lines):
        line = lines[i]
        match = re.match(r"^\*\*(.+?)\s+(commands|applied_state|sl_commands):\*\*\s*(.*)$", line)
        if match:
            if blocks and blocks[-1]["kind"] == "markdown":
                blocks[-1]["lines"] = "\n".join(blocks[-1]["lines"]).strip()
            blocks.append(
                {
                    "kind": "structured",
                    "speaker": match.group(1),
                    "label": match.group(2),
                    "value": match.group(3),
                }
            )
        else:
            if not blocks or blocks[-1]["kind"] != "markdown":
                blocks.append({"kind": "markdown", "lines": []})
            blocks[-1]["lines"].append(line)
        i += 1

    html_blocks = []
    for block in blocks:
        if block["kind"] == "markdown":
            markdown = block["lines"] if isinstance(block["lines"], str) else "\n".join(block["lines"])
            markdown = markdown.strip()
            if markdown:
                html_blocks.append(_render_markdown(markdown))
            continue

        label = html.escape(block["label"].replace("_", " "))
        speaker = html.escape(block["speaker"])
        value = block["value"].strip()
        formatted = html.escape(value)
        if block["label"] in {"commands", "applied_state"}:
            try:
                formatted = html.escape(json.dumps(json.loads(value), indent=2, ensure_ascii=False))
            except json.JSONDecodeError:
                formatted = html.escape(value)

        html_blocks.append(
            '<section class="card" style="margin-top: 16px;">'
            f'<div class="muted">{speaker}</div>'
            f'<h3 style="margin-top: 6px;">{label}</h3>'
            f'<pre><code>{formatted}</code></pre>'
            '</section>'
        )

    return "".join(html_blocks)


def _home_page() -> str:
    index_html = _render_markdown(wiki.read_page("index"))
    body = (
        _topbar()
        + '<div class="grid">'
        + _sidebar()
        + f'<div class="card content">{index_html}</div>'
        + '</div>'
    )
    return _layout("Nexus Wiki", body)


def _page_view(title: str) -> str:
    content = wiki.read_page(title)
    if content == f"Page '{title}' does not exist.":
        return _not_found(title)
    page_html = _render_markdown(content)
    edit_href = _url(f"/page/{quote(title)}/edit")
    header = f'<div style="display:flex;justify-content:flex-end;margin-bottom:8px;"><a href="{edit_href}"><button>Edit</button></a></div>'
    body = (
        _topbar()
        + '<div class="grid">'
        + _sidebar(current=title)
        + f'<div class="card content">{header}{page_html}</div>'
        + '</div>'
    )
    return _layout(title, body)


def _edit_view(title: str) -> str:
    content = wiki.read_page(title)
    if content == f"Page '{title}' does not exist.":
        return _not_found(title)
    safe_title = html.escape(title)
    safe_content = html.escape(content)
    action = _url(f"/page/{quote(title)}/edit")
    form = (
        f'<h1>Edit: {safe_title}</h1>'
        f'<form method="post" action="{action}">'
        f'<textarea name="content" style="width:100%;height:60vh;font-family:monospace;font-size:14px;background:#0b1220;color:#e5e7eb;border:1px solid #334155;border-radius:8px;padding:12px;box-sizing:border-box;resize:vertical">{safe_content}</textarea>'
        '<div style="display:flex;gap:8px;margin-top:10px;">'
        '<button type="submit">Save</button>'
        f'<a href="{_url(f"/page/{quote(title)}")}"><button type="button">Cancel</button></a>'
        '</div>'
        '</form>'
    )
    body = (
        _topbar()
        + '<div class="grid">'
        + _sidebar(current=title)
        + f'<div class="card content">{form}</div>'
        + '</div>'
    )
    return _layout(f"Edit: {title}", body)


def _graph_view() -> str:
    all_pages = json.loads(wiki.list_pages())
    lore_pages = [t for t in all_pages if wiki._is_lore_page(t)]
    page_index = {title: i for i, title in enumerate(lore_pages)}
    page_set = set(lore_pages)

    npc_names = {p.stem.split(".")[-1].lower() for p in (wiki.WIKI_DIR.parent / "NPCs").glob("*.json")}

    inbound: dict[int, int] = {i: 0 for i in range(len(lore_pages))}
    edge_set: set[tuple[int, int]] = set()

    for title in lore_pages:
        content = wiki.read_page(title)
        links = re.findall(r'\[\[([^\]|]+)(?:\|[^\]]*)?\]\]', content)
        for link in links:
            if link in page_set and link != title:
                src, dst = page_index[title], page_index[link]
                if (src, dst) not in edge_set:
                    edge_set.add((src, dst))
                    inbound[dst] = inbound.get(dst, 0) + 1

    nodes = []
    for title in lore_pages:
        i = page_index[title]
        is_npc = title.lower() in npc_names
        is_player = title.startswith("Player ")
        color = "#f59e0b" if is_npc else ("#22c55e" if is_player else "#3b82f6")
        size = 16 + inbound.get(i, 0) * 4
        nodes.append({"id": i, "label": title, "color": color, "size": size, "url": _url(f"/page/{quote(title)}")})

    edges = [{"from": s, "to": d} for s, d in edge_set]

    nodes_json = json.dumps(nodes)
    edges_json = json.dumps(edges)

    graph_html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Nexus Wiki — Graph</title>
  <script src="https://unpkg.com/vis-network@9.1.9/standalone/umd/vis-network.min.js"></script>
  <style>
    :root {{
      --bg: #0f172a; --panel: #111827; --text: #e5e7eb;
      --muted: #94a3b8; --link: #93c5fd; --border: #334155;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ background: var(--bg); color: var(--text); font-family: Arial, sans-serif; overflow: hidden; }}
    .topbar {{ display: flex; gap: 12px; flex-wrap: wrap; align-items: center; padding: 12px 24px; border-bottom: 1px solid var(--border); height: 52px; }}
    .brand {{ font-size: 20px; font-weight: 700; color: var(--text); text-decoration: none; }}
    a {{ color: var(--link); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    #graph {{ position: absolute; top: 52px; left: 0; right: 0; bottom: 0; background: var(--bg); cursor: default; }}
    .legend {{ position: fixed; bottom: 16px; left: 16px; background: var(--panel); border: 1px solid var(--border); border-radius: 8px; padding: 10px 14px; font-size: 13px; }}
    .legend div {{ display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }}
    .dot {{ width: 12px; height: 12px; border-radius: 50%; flex-shrink: 0; }}
    .hint {{ position: fixed; bottom: 16px; right: 16px; background: var(--panel); border: 1px solid var(--border); border-radius: 8px; padding: 8px 12px; font-size: 12px; color: var(--muted); }}
  </style>
</head>
<body>
  <div class="topbar">
    <a class="brand" href="{_url('/')}">Nexus Wiki</a>
    <a href="{_url('/conversations')}">Conversations</a>
    <a href="{_url('/players')}">Players</a>
    <a href="{_url('/graph')}">Graph</a>
  </div>
  <div id="graph"></div>
  <div class="legend">
    <div><span class="dot" style="background:#f59e0b"></span> NPC</div>
    <div><span class="dot" style="background:#3b82f6"></span> Lore</div>
    <div><span class="dot" style="background:#22c55e"></span> Player</div>
  </div>
  <div class="hint">Click a node to open · Drag to move · Scroll to zoom</div>
  <script>
    const nodeData = {nodes_json};
    const urlMap = {{}};
    nodeData.forEach(n => {{ urlMap[n.id] = n.url; }});

    const nodes = new vis.DataSet(nodeData);
    const edges = new vis.DataSet({edges_json});
    const container = document.getElementById('graph');
    const network = new vis.Network(container, {{ nodes, edges }}, {{
      nodes: {{
        shape: 'dot',
        font: {{ color: '#e5e7eb', size: 13, strokeWidth: 2, strokeColor: '#0f172a' }},
        borderWidth: 1.5,
        borderWidthSelected: 3,
      }},
      edges: {{
        color: {{ color: '#334155', highlight: '#93c5fd', hover: '#93c5fd' }},
        arrows: {{ to: {{ enabled: true, scaleFactor: 0.4 }} }},
        smooth: {{ type: 'continuous' }},
        width: 1.5,
      }},
      physics: {{
        solver: 'barnesHut',
        barnesHut: {{ gravitationalConstant: -3000, springLength: 120, springConstant: 0.04, damping: 0.3 }},
        stabilization: false,
      }},
      interaction: {{ hover: true, tooltipDelay: 100, navigationButtons: false }},
    }});

    setTimeout(function() {{
      network.setOptions({{ physics: {{ enabled: false }} }});
      network.fit();
    }}, 3000);

    network.on('hoverNode', function() {{
      container.style.cursor = 'pointer';
    }});
    network.on('blurNode', function() {{
      container.style.cursor = 'default';
    }});

    network.on('selectNode', function(params) {{
      if (params.nodes.length > 0) {{
        window.location.href = urlMap[params.nodes[0]];
      }}
    }});
  </script>
</body>
</html>"""
    return graph_html


def _search_view(query: str) -> str:
    results = json.loads(wiki.search_pages(query)) if query else []
    items = []
    for match in results:
        title = html.escape(match["title"])
        snippet = html.escape(match["snippet"])
        href = _url(f'/page/{quote(match["title"])}')
        items.append(f'<li><a href="{href}">{title}</a><div class="muted">{snippet}</div></li>')
    if not items:
        items.append('<li class="muted">No matches.</li>')

    body = (
        _topbar(query)
        + '<div class="grid">'
        + _sidebar()
        + '<div class="card content">'
        + f'<h1>Search</h1><p class="muted">Query: {html.escape(query or "")}</p>'
        + '<ul class="results">' + "".join(items) + '</ul>'
        + '</div></div>'
    )
    return _layout(f"Search: {query}", body)


def _conversation_filters(
    npc: str,
    player: str,
    date_min: str,
    date_max: str,
    npc_exact: bool,
    player_exact: bool,
    sort: str,
) -> str:
    npc_checked = " checked" if npc_exact else ""
    player_checked = " checked" if player_exact else ""
    return (
        f'<form class="filters" method="get" action="{_url("/conversations")}">'
        f'<div class="field"><label for="npc">NPC</label><input type="text" id="npc" name="npc" value="{html.escape(npc)}"></div>'
        f'<div class="field"><label for="player">Player</label><input type="text" id="player" name="player" value="{html.escape(player)}"></div>'
        f'<div class="field"><label for="date_min">Date Min</label><input type="date" id="date_min" name="date_min" value="{html.escape(date_min)}"></div>'
        f'<div class="field"><label for="date_max">Date Max</label><input type="date" id="date_max" name="date_max" value="{html.escape(date_max)}"></div>'
        f'<div class="field"><label for="npc_exact">NPC Match</label><label><input type="checkbox" id="npc_exact" name="npc_exact" value="1"{npc_checked}> Exact</label></div>'
        f'<div class="field"><label for="player_exact">Player Match</label><label><input type="checkbox" id="player_exact" name="player_exact" value="1"{player_checked}> Exact</label></div>'
        '<div class="field"><label for="sort">Sort</label><select id="sort" name="sort">'
        + f'<option value="newest"{" selected" if sort == "newest" else ""}>Newest</option>'
        + f'<option value="oldest"{" selected" if sort == "oldest" else ""}>Oldest</option>'
        + '</select></div>'
        '<div class="field"><label>&nbsp;</label><button type="submit">Filter</button></div>'
        '</form>'
    )


def _conversations_view(
    npc: str = "",
    player: str = "",
    date_min: str = "",
    date_max: str = "",
    npc_exact: bool = False,
    player_exact: bool = False,
    sort: str = "newest",
) -> str:
    conversations = wiki.filter_conversations(
        npc=npc,
        player=player,
        date_min=date_min,
        date_max=date_max,
        npc_exact=npc_exact,
        player_exact=player_exact,
        sort=sort,
    )
    items = []
    for meta in conversations:
        safe_name = html.escape(meta["filename"])
        href = _url(f"/conversation/{quote(meta['filename'])}")
        details = f'{html.escape(meta["npc"])} · {html.escape(meta["player"])} · {html.escape(meta["date"])}'
        profile_title = wiki.player_profile_page_title(meta["player"])
        inventory_title = wiki.player_inventory_page_title(meta["player"])
        summary_title = wiki.conversation_summary_page_title(meta["filename"])
        commands_title = wiki.conversation_commands_page_title(meta["filename"])
        profile_href = _url(f"/page/{quote(profile_title)}")
        inventory_href = _url(f"/page/{quote(inventory_title)}")
        summary_href = _url(f"/page/{quote(summary_title)}")
        commands_href = _url(f"/page/{quote(commands_title)}")
        links = (
            f'<a href="{profile_href}">profile</a> · '
            f'<a href="{inventory_href}">inventory</a> · '
            f'<a href="{summary_href}">summary</a> · '
            f'<a href="{commands_href}">commands</a>'
        )
        items.append(f'<li><a href="{href}">{safe_name}</a><div class="muted">{details}</div><div class="muted">{links}</div></li>')
    if not items:
        items.append('<li class="muted">No saved conversations.</li>')

    delete_section = (
        '<div class="card" style="margin-top:16px;">'
        '<h3 style="margin-top:0">Delete all conversations</h3>'
        f'<form method="post" action="{_url("/conversations/delete")}" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px;" onsubmit="return confirm(\'Delete ALL conversations for this NPC?\')">'
        f'<input type="text" name="npc" placeholder="NPC name" value="{html.escape(npc)}" style="max-width:200px">'
        '<button type="submit" style="background:#7f1d1d;border-color:#991b1b;color:#fca5a5">Delete by NPC</button>'
        '</form>'
        f'<form method="post" action="{_url("/conversations/delete")}" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;" onsubmit="return confirm(\'Delete ALL conversations for this player?\')">'
        f'<input type="text" name="player" placeholder="Player name" value="{html.escape(player)}" style="max-width:200px">'
        '<button type="submit" style="background:#7f1d1d;border-color:#991b1b;color:#fca5a5">Delete by Player</button>'
        '</form>'
        '</div>'
    )

    body = (
        _topbar()
        + '<div class="grid">'
        + _conversation_sidebar(conversations)
        + '<div class="card content">'
        + '<h1>Saved Conversations</h1>'
        + delete_section
        + _conversation_filters(npc, player, date_min, date_max, npc_exact, player_exact, sort)
        + '<ul class="results">' + "".join(items) + '</ul>'
        + '</div></div>'
    )
    return _layout("Saved Conversations", body)


def _players_view() -> str:
    pages = _player_pages()
    items = []
    for title in pages:
        safe_title = html.escape(title)
        href = _url(f"/page/{quote(title)}")
        items.append(f'<li><a href="{href}">{safe_title}</a></li>')
    if not items:
        items.append('<li class="muted">No player pages.</li>')

    body = (
        _topbar()
        + '<div class="grid">'
        + _player_sidebar()
        + '<div class="card content">'
        + '<h1>Player Pages</h1>'
        + '<ul class="results">' + "".join(items) + '</ul>'
        + '</div></div>'
    )
    return _layout("Player Pages", body)


def _conversation_view(filename: str) -> str:
    content = wiki.read_conversation(filename)
    if content == f"Conversation '{filename}' does not exist.":
        return _not_found(filename)
    page_html = _conversation_structured_html(content)
    meta = wiki.conversation_metadata(filename) or {"player": "", "npc": ""}
    player_name = meta.get("player", "")
    reference_title = wiki.command_reference_page_title()
    summary_title = wiki.conversation_summary_page_title(filename)
    commands_title = wiki.conversation_commands_page_title(filename)
    reference_href = _url(f"/page/{quote(reference_title)}")
    summary_href = _url(f"/page/{quote(summary_title)}")
    commands_href = _url(f"/page/{quote(commands_title)}")
    extra_links = [
        f'<a href="{reference_href}">command reference</a>',
        f'<a href="{summary_href}">summary</a>',
        f'<a href="{commands_href}">commands page</a>',
    ]
    if player_name:
        profile_href = _url(f"/page/{quote(wiki.player_profile_page_title(player_name))}")
        inventory_href = _url(f"/page/{quote(wiki.player_inventory_page_title(player_name))}")
        extra_links.append(f'<a href="{profile_href}">profile</a>')
        extra_links.append(f'<a href="{inventory_href}">inventory</a>')
    body = (
        _topbar()
        + '<div class="grid">'
        + _conversation_sidebar(wiki.filter_conversations(), current=filename)
        + f'<div class="card content"><p class="muted">{" · ".join(extra_links)}</p>{page_html}</div>'
        + '</div>'
    )
    return _layout(filename, body)


def _not_found(title: str) -> str:
    body = (
        _topbar()
        + '<div class="grid">'
        + _sidebar()
        + '<div class="card content">'
        + f'<h1>Not Found</h1><p>Page <code>{html.escape(title)}</code> does not exist.</p>'
        + '</div></div>'
    )
    return _layout("Not Found", body)


def _chat_select_view() -> str:
    npc_names = gc.known_npc_names()
    options = "".join(f'<option value="{html.escape(n)}">{html.escape(n)}</option>' for n in npc_names)
    form = (
        '<div style="max-width:440px;margin:40px auto">'
        '<div class="card">'
        '<h1 style="margin-top:0;margin-bottom:20px">Chat with an NPC</h1>'
        f'<form method="post" action="{_url("/chat")}">'
        '<div style="margin-bottom:14px">'
        '<label style="display:block;margin-bottom:6px;color:var(--muted);font-size:13px">NPC</label>'
        f'<select name="npc" style="width:100%;padding:10px 12px;border:1px solid var(--border);border-radius:8px;background:var(--panel);color:var(--text)">{options}</select>'
        '</div>'
        '<div style="margin-bottom:20px">'
        '<label style="display:block;margin-bottom:6px;color:var(--muted);font-size:13px">Player name</label>'
        '<input type="text" name="player" value="Claudio" style="width:100%">'
        '</div>'
        '<button type="submit" style="width:100%;background:#166534;border-color:#16a34a;padding:12px">Start Conversation</button>'
        '</form>'
        '</div>'
        '</div>'
    )
    body = _topbar() + form
    return _layout("Chat", body)


def _chat_session_view(session_id: str) -> str:
    with _SESSIONS_LOCK:
        session = _SESSIONS.get(session_id)
    if not session:
        return _not_found(f"session/{session_id}")

    npc_name = session["npc_name"]
    player_name = session["player_name"]
    npc_data = session["npc_data"]
    area = html.escape(npc_data.get("area", ""))
    role = html.escape(npc_data.get("role", ""))
    inventory, credits = gc.load_player_state(player_name)

    inv_items = "".join(f"<li>{html.escape(i)}</li>" for i in inventory) or '<li style="color:var(--muted)">no items</li>'

    base_js = json.dumps(BASE_PATH)
    session_id_js = json.dumps(session_id)
    npc_name_js = json.dumps(npc_name)

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Chat: {html.escape(npc_name)} × {html.escape(player_name)}</title>
  <style>
    :root {{
      --bg: #0f172a; --panel: #111827; --panel-2: #1f2937;
      --text: #e5e7eb; --muted: #94a3b8; --link: #93c5fd;
      --border: #334155; --accent: #22c55e; --deep: #0b1220;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ background: var(--bg); color: var(--text); font-family: 'Segoe UI', Arial, sans-serif; height: 100vh; display: flex; flex-direction: column; overflow: hidden; }}
    a {{ color: var(--link); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    /* Topbar */
    .topbar {{ display: flex; align-items: center; gap: 12px; padding: 10px 20px; border-bottom: 1px solid var(--border); flex-shrink: 0; background: var(--panel); }}
    .brand {{ font-weight: 700; font-size: 18px; color: var(--text); text-decoration: none; }}
    /* Layout */
    .main {{ display: flex; flex: 1; overflow: hidden; }}
    .sidebar {{ width: 248px; flex-shrink: 0; overflow-y: auto; padding: 12px; border-right: 1px solid var(--border); display: flex; flex-direction: column; gap: 10px; background: var(--panel); }}
    .card {{ background: var(--panel-2); border: 1px solid var(--border); border-radius: 10px; padding: 14px; }}
    .card h3 {{ margin: 0 0 8px; font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.06em; }}
    .card .nname {{ font-size: 17px; font-weight: 700; margin-bottom: 3px; }}
    .card .role {{ font-size: 12px; color: var(--muted); line-height: 1.4; }}
    .tag {{ display: inline-block; padding: 2px 8px; border-radius: 999px; background: #052e16; color: #86efac; font-size: 11px; }}
    /* Chat column */
    .chat-col {{ flex: 1; display: flex; flex-direction: column; overflow: hidden; background: var(--bg); }}
    .messages {{ flex: 1; overflow-y: auto; padding: 20px 24px; display: flex; flex-direction: column; gap: 16px; }}
    /* Message bubbles */
    .msg-wrap {{ display: flex; align-items: flex-end; gap: 8px; }}
    .msg-wrap.player {{ justify-content: flex-end; }}
    .msg-wrap.npc {{ justify-content: flex-start; }}
    .bubble {{ max-width: 72%; padding: 11px 15px; border-radius: 16px; line-height: 1.6; word-wrap: break-word; font-size: 15px; }}
    .bubble.player {{ background: #1d4ed8; border-radius: 16px 16px 4px 16px; }}
    .bubble.npc {{ background: var(--panel); border: 1px solid var(--border); border-radius: 16px 16px 16px 4px; }}
    .bubble.thinking {{ opacity: 0.5; font-style: italic; color: var(--muted); animation: pulse 1.4s ease-in-out infinite; border-radius: 16px; }}
    @keyframes pulse {{ 0%,100% {{ opacity: 0.5; }} 50% {{ opacity: 0.85; }} }}
    .msg-meta {{ font-size: 11px; color: var(--muted); margin-top: 5px; }}
    .msg-wrap.player .msg-meta {{ text-align: right; }}
    /* Technical panel */
    .tech-wrap {{ margin-top: 6px; }}
    .tech-wrap > summary {{ cursor: pointer; font-size: 11px; color: var(--muted); user-select: none; letter-spacing: 0.03em; }}
    .tech-wrap > summary:hover {{ color: var(--link); }}
    .tech-body {{ margin-top: 8px; display: flex; flex-direction: column; gap: 6px; }}
    .tech-card {{ background: var(--deep); border: 1px solid #1e293b; border-radius: 8px; padding: 10px 12px; }}
    .tech-card-title {{ font-size: 10px; font-weight: 700; color: #60a5fa; text-transform: uppercase; letter-spacing: 0.08em; margin-bottom: 8px; }}
    .tech-row {{ display: flex; justify-content: space-between; align-items: baseline; gap: 8px; margin-bottom: 3px; font-size: 12px; }}
    .tech-row:last-child {{ margin-bottom: 0; }}
    .tech-label {{ color: var(--muted); white-space: nowrap; }}
    .tech-val {{ color: var(--text); font-family: 'Courier New', monospace; font-size: 11px; text-align: right; }}
    .tech-val.green {{ color: #86efac; }}
    .tech-val.yellow {{ color: #fde68a; }}
    .tech-val.blue {{ color: #93c5fd; }}
    .tech-topics {{ display: flex; flex-wrap: wrap; gap: 4px; margin-bottom: 6px; }}
    .tech-topic {{ padding: 2px 8px; border-radius: 999px; background: #1e3a5f; color: #93c5fd; font-size: 11px; }}
    .tech-summary {{ font-size: 12px; color: var(--text); line-height: 1.5; font-style: italic; border-left: 2px solid #334155; padding-left: 8px; }}
    .tech-cmds {{ margin-top: 2px; }}
    .tech-cmds > summary {{ cursor: pointer; font-size: 11px; color: #475569; user-select: none; }}
    .tech-cmds > summary:hover {{ color: var(--muted); }}
    .tech-cmds pre {{ margin-top: 6px; background: #060d1a; padding: 8px 10px; border-radius: 6px; font-size: 10.5px; font-family: 'Courier New', monospace; white-space: pre-wrap; word-break: break-word; max-height: 260px; overflow-y: auto; color: #94a3b8; line-height: 1.5; }}
    /* Input */
    .input-area {{ padding: 14px 20px; border-top: 1px solid var(--border); background: var(--panel); flex-shrink: 0; }}
    .input-row {{ display: flex; gap: 10px; }}
    input[type=text] {{ flex: 1; padding: 11px 16px; border: 1px solid var(--border); border-radius: 10px; background: var(--bg); color: var(--text); font-size: 15px; transition: border-color 0.15s; }}
    input[type=text]:focus {{ outline: none; border-color: #3b82f6; box-shadow: 0 0 0 3px #1d4ed820; }}
    button {{ padding: 11px 18px; border: 1px solid var(--border); border-radius: 10px; background: var(--panel-2); color: var(--text); cursor: pointer; font-size: 14px; transition: background 0.15s; }}
    button:hover {{ background: #374151; }}
    button:disabled {{ opacity: 0.4; cursor: not-allowed; }}
    .btn-save {{ background: #166534; border-color: #16a34a; }}
    .btn-save:hover {{ background: #15803d; }}
    /* Misc */
    .pill {{ display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 11px; margin-right: 3px; }}
    ul.inv {{ list-style: none; padding: 0; margin: 6px 0 0; font-size: 13px; }}
    ul.inv li {{ margin-bottom: 3px; color: var(--muted); }}
    ul.inv li::before {{ content: "• "; color: var(--accent); }}
    .credits {{ font-size: 22px; font-weight: 700; color: #fbbf24; }}
    @media (max-width: 700px) {{ .sidebar {{ display: none; }} }}
  </style>
</head>
<body>
  <div class="topbar">
    <a class="brand" href="{_url('/')}">Nexus Wiki</a>
    <span style="color:var(--muted)">›</span>
    <a href="{_url('/chat')}">Chat</a>
    <span style="color:var(--muted)">›</span>
    <span style="font-weight:600">{html.escape(npc_name)}</span>
    {f'<span class="tag">{area}</span>' if area else ''}
    <div style="flex:1"></div>
    <button id="save-btn" class="btn-save">Save</button>
    <a href="{_url('/chat')}"><button>New Chat</button></a>
  </div>

  <div class="main">
    <div class="sidebar">
      <div class="card">
        <h3>NPC</h3>
        <div class="nname">{html.escape(npc_name)}</div>
        {f'<div class="role">{role}</div>' if role else ''}
        {f'<div style="margin-top:6px"><span class="tag">{area}</span></div>' if area else ''}
      </div>
      <div class="card">
        <h3>Player</h3>
        <div class="nname">{html.escape(player_name)}</div>
        <div style="margin-top:8px">
          <span style="color:var(--muted);font-size:12px">Credits</span><br>
          <span class="credits" id="credits-display">{credits}</span>
        </div>
        <div style="margin-top:8px">
          <span style="color:var(--muted);font-size:12px">Inventory</span>
          <ul class="inv" id="inv-display">{inv_items}</ul>
        </div>
      </div>
      <div class="card" style="font-size:12px;color:var(--muted)">
        <div id="turn-count">0 turns</div>
      </div>
    </div>

    <div class="chat-col">
      <div class="messages" id="messages"></div>
      <div class="input-area">
        <div class="input-row">
          <input type="text" id="msg-input" placeholder="Talk to {html.escape(npc_name)}..." autocomplete="off">
          <button type="button" id="send-btn">Send</button>
        </div>
      </div>
    </div>
  </div>

  <script>
    const SESSION_ID = {session_id_js};
    const BASE = {base_js};
    const NPC_NAME = {npc_name_js};
    let turnCount = 0;

    const messagesEl = document.getElementById('messages');
    const inputEl = document.getElementById('msg-input');
    const sendBtn = document.getElementById('send-btn');
    const saveBtn = document.getElementById('save-btn');
    const creditsEl = document.getElementById('credits-display');
    const invEl = document.getElementById('inv-display');
    const turnCountEl = document.getElementById('turn-count');

    function scrollBottom() {{
      messagesEl.scrollTop = messagesEl.scrollHeight;
    }}

    function esc(s) {{
      return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
    }}

    function addPlayerMsg(text) {{
      const d = document.createElement('div');
      d.className = 'msg-wrap player';
      d.innerHTML = `<div><div class="bubble player">${{esc(text)}}</div><div class="msg-meta">You</div></div>`;
      messagesEl.appendChild(d);
      scrollBottom();
    }}

    function fmtF(n, d) {{ return (n == null) ? 'n/a' : Number(n).toFixed(d); }}
    function fmtN(n) {{ return (n == null) ? '0' : Number(n).toLocaleString(); }}
    function row(label, val, cls='') {{
      return `<div class="tech-row"><span class="tech-label">${{esc(label)}}</span><span class="tech-val ${{cls}}">${{esc(String(val))}}</span></div>`;
    }}

    function buildTechnical(commands, applied, sl, stats, cumulative, conv) {{
      const s = stats || {{}};
      const c = cumulative || {{}};
      const ca = conv || {{}};
      const costTurn  = s.cost_usd  != null ? '$' + fmtF(s.cost_usd, 5) : 'n/a';
      const costTotal = c.cost_usd  != null ? '$' + fmtF(c.cost_usd, 5) : 'n/a';
      const topics = ca.topics || [];
      const summary = ca.summary || '';
      const model = (s.model || '?').split('/').pop();

      const turnCard = `<div class="tech-card">
        <div class="tech-card-title">Turn #${{ca.npc_turn || '?'}}</div>
        ${{row('Latency', fmtF(s.elapsed,2)+'s', 'yellow')}}
        ${{row('LLM passes', s.turns || 1)}}
        ${{row('Model', model, 'blue')}}
        ${{row('Provider', s.provider || '?')}}
        ${{row('Tokens in / out', fmtN(s.prompt_tokens)+' / '+fmtN(s.completion_tokens))}}
        ${{row('Cost', costTurn, 'green')}}
      </div>`;

      const totalCard = `<div class="tech-card">
        <div class="tech-card-title">Session</div>
        ${{row('Turns', ca.npc_turn || '?')}}
        ${{row('Exchanges', ca.total_exchanges || '?')}}
        ${{row('Tokens in / out', fmtN(c.prompt_tokens)+' / '+fmtN(c.completion_tokens))}}
        ${{row('Total cost', costTotal, 'green')}}
        ${{row('Total elapsed', fmtF(c.elapsed,1)+'s', 'yellow')}}
      </div>`;

      const topicPills = topics.map(t => `<span class="tech-topic">${{esc(t)}}</span>`).join('');
      const analysisCard = `<div class="tech-card">
        <div class="tech-card-title">Analysis</div>
        ${{topics.length ? `<div class="tech-topics">${{topicPills}}</div>` : ''}}
        ${{summary ? `<div class="tech-summary">${{esc(summary)}}</div>` : '<div class="tech-label" style="font-size:12px">No analysis yet.</div>'}}
      </div>`;

      const cmdJson = esc(JSON.stringify(commands, null, 2));
      const appliedJson = esc(JSON.stringify(applied, null, 2));
      const slEsc = esc(sl || '—');
      const cmdsCard = `<details class="tech-cmds">
        <summary>Commands / Applied / SL ▸</summary>
        <pre>// commands\n${{cmdJson}}\n\n// applied\n${{appliedJson}}\n\n// sl\n${{slEsc}}</pre>
      </details>`;

      return `<div class="tech-body">${{turnCard}}${{totalCard}}${{analysisCard}}${{cmdsCard}}</div>`;
    }}

    function addNpcMsg(dialogue, commands, applied, sl, stats, cumulative, conv) {{
      const give = applied.give_items || [];
      const remove = applied.remove_items || [];
      const delta = applied.credits_delta || 0;
      let badges = '';
      if (give.length) badges += `<span class="pill" style="background:#052e16;color:#86efac">+${{esc(give.join(', '))}}</span>`;
      if (remove.length) badges += `<span class="pill" style="background:#450a0a;color:#fca5a5">-${{esc(remove.join(', '))}}</span>`;
      if (delta > 0) badges += `<span class="pill" style="background:#422006;color:#fdba74">+${{delta}} credits</span>`;
      if (delta < 0) badges += `<span class="pill" style="background:#450a0a;color:#fca5a5">${{delta}} credits</span>`;
      const techHTML = buildTechnical(commands, applied, sl, stats, cumulative, conv);
      const d = document.createElement('div');
      d.className = 'msg-wrap npc';
      d.innerHTML = `
        <div style="max-width:72%">
          <div class="bubble npc">${{esc(dialogue)}}</div>
          ${{badges ? `<div style="margin-top:6px">${{badges}}</div>` : ''}}
          <div class="msg-meta">${{esc(NPC_NAME)}}</div>
          <details class="tech-wrap">
            <summary>Technical ▸</summary>
            ${{techHTML}}
          </details>
        </div>`;
      messagesEl.appendChild(d);
      scrollBottom();
    }}

    function addThinking() {{
      const d = document.createElement('div');
      d.id = 'thinking';
      d.className = 'msg-wrap npc';
      d.innerHTML = `<div class="bubble npc thinking">${{esc(NPC_NAME)}} is thinking…</div>`;
      messagesEl.appendChild(d);
      scrollBottom();
    }}

    function removeThinking() {{
      const el = document.getElementById('thinking');
      if (el) el.remove();
    }}

    function updateState(inventory, credits) {{
      creditsEl.textContent = credits;
      invEl.innerHTML = inventory.length
        ? inventory.map(i => `<li>${{esc(i)}}</li>`).join('')
        : '<li style="color:var(--muted)">no items</li>';
    }}

    async function sendMessage() {{
      const text = inputEl.value.trim();
      if (!text || sendBtn.disabled) return;
      inputEl.value = '';
      sendBtn.disabled = true;
      inputEl.disabled = true;
      addPlayerMsg(text);
      addThinking();
      try {{
        const r = await fetch(`${{BASE}}/api/chat/${{SESSION_ID}}`, {{
          method: 'POST',
          headers: {{'Content-Type': 'application/x-www-form-urlencoded'}},
          body: 'message=' + encodeURIComponent(text),
        }});
        if (!r.ok) throw new Error(`HTTP ${{r.status}}`);
        const data = await r.json();
        removeThinking();
        addNpcMsg(data.dialogue, data.commands, data.applied_state, data.sl_commands, data.stats, data.cumulative, data.conv_analysis);
        if (data.inventory !== undefined) updateState(data.inventory, data.credits);
        turnCount++;
        turnCountEl.textContent = `${{turnCount}} turn${{turnCount !== 1 ? 's' : ''}}`;
      }} catch(err) {{
        removeThinking();
        const d = document.createElement('div');
        d.className = 'msg-wrap npc';
        d.innerHTML = `<div class="bubble npc" style="color:#fca5a5">Error: ${{esc(err.message)}}</div>`;
        messagesEl.appendChild(d);
        scrollBottom();
      }} finally {{
        sendBtn.disabled = false;
        inputEl.disabled = false;
        inputEl.focus();
      }}
    }}

    sendBtn.addEventListener('click', sendMessage);
    inputEl.addEventListener('keydown', e => {{
      if (e.key === 'Enter' && !e.shiftKey) {{ e.preventDefault(); sendMessage(); }}
    }});

    saveBtn.addEventListener('click', async () => {{
      if (turnCount === 0) {{ alert('No turns to save yet.'); return; }}
      saveBtn.disabled = true;
      saveBtn.textContent = 'Saving…';
      try {{
        const r = await fetch(`${{BASE}}/api/chat/${{SESSION_ID}}/save`, {{method: 'POST'}});
        const data = await r.json();
        if (data.filename) {{
          saveBtn.textContent = 'Saved ✓';
          saveBtn.style.cursor = 'pointer';
          saveBtn.addEventListener('click', () => {{
            window.open(`${{BASE}}/conversation/${{encodeURIComponent(data.filename)}}`, '_blank');
          }}, {{once: true}});
        }}
      }} catch(err) {{
        saveBtn.textContent = 'Error';
        saveBtn.disabled = false;
      }}
    }});

    inputEl.focus();
  </script>
</body>
</html>"""


class WikiHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/":
            self._send_html(_home_page())
            return

        if path.startswith("/page/") and path.endswith("/edit"):
            title = unquote(path[len("/page/"):-len("/edit")])
            self._send_html(_edit_view(title))
            return

        if path.startswith("/page/"):
            title = unquote(path[len("/page/"):])
            self._send_html(_page_view(title))
            return

        if path == "/search":
            q = query.get("q", [""])[0]
            self._send_html(_search_view(q))
            return

        if path == "/conversations":
            npc = query.get("npc", [""])[0]
            player = query.get("player", [""])[0]
            date_min = query.get("date_min", [""])[0]
            date_max = query.get("date_max", [""])[0]
            npc_exact = query.get("npc_exact", [""])[0] == "1"
            player_exact = query.get("player_exact", [""])[0] == "1"
            sort = query.get("sort", ["newest"])[0]
            self._send_html(
                _conversations_view(
                    npc=npc,
                    player=player,
                    date_min=date_min,
                    date_max=date_max,
                    npc_exact=npc_exact,
                    player_exact=player_exact,
                    sort=sort,
                )
            )
            return

        if path == "/players":
            self._send_html(_players_view())
            return

        if path.startswith("/conversation/"):
            filename = unquote(path[len("/conversation/"):])
            self._send_html(_conversation_view(filename))
            return

        if path == "/graph":
            self._send_html(_graph_view())
            return

        if path == "/chat":
            self._send_html(_chat_select_view())
            return

        if path.startswith("/chat/"):
            session_id = unquote(path[len("/chat/"):])
            self._send_html(_chat_session_view(session_id))
            return

        self.send_response(404)
        self._send_html(_not_found(path), status_sent=True)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/conversations/delete":
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length).decode("utf-8")
            params = parse_qs(body)
            npc = params.get("npc", [""])[0].strip()
            player = params.get("player", [""])[0].strip()
            if npc:
                wiki.delete_conversations_by(npc=npc)
            elif player:
                wiki.delete_conversations_by(player=player)
            self.send_response(302)
            self.send_header("Location", _url(f"/conversations?npc={quote(npc)}&player={quote(player)}"))
            self.end_headers()
            return

        if path.endswith("/edit") and path.startswith("/page/"):
            title = unquote(path[len("/page/"):-len("/edit")])
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length).decode("utf-8")
            params = parse_qs(body)
            content = params.get("content", [""])[0]
            wiki.write_page(title, content)
            self.send_response(302)
            self.send_header("Location", _url(f"/page/{quote(title)}"))
            self.end_headers()
            return

        if path == "/chat":
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length).decode("utf-8")
            params = parse_qs(body)
            npc = params.get("npc", [""])[0].strip()
            player = params.get("player", ["Claudio"])[0].strip()
            if not npc or not player:
                self.send_response(302)
                self.send_header("Location", _url("/chat"))
                self.end_headers()
                return
            session_id = str(uuid.uuid4())
            session = gc.create_session(npc, player)
            with _SESSIONS_LOCK:
                _SESSIONS[session_id] = session
            self.send_response(302)
            self.send_header("Location", _url(f"/chat/{quote(session_id)}"))
            self.end_headers()
            return

        if path.startswith("/api/chat/") and path.endswith("/save"):
            session_id = unquote(path[len("/api/chat/"):-len("/save")])
            with _SESSIONS_LOCK:
                session = _SESSIONS.get(session_id)
            if not session:
                self._send_json({"error": "session not found"}, 404)
                return
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            filename = gc.save_session(session)
            self._send_json({"filename": filename})
            return

        if path.startswith("/api/chat/"):
            session_id = unquote(path[len("/api/chat/"):])
            with _SESSIONS_LOCK:
                session = _SESSIONS.get(session_id)
            if not session:
                self._send_json({"error": "session not found"}, 404)
                return
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length).decode("utf-8")
            params = parse_qs(body)
            message = params.get("message", [""])[0].strip()
            if not message:
                self._send_json({"error": "empty message"}, 400)
                return
            result = gc.run_single_turn(session, message)
            result["npc_name"] = session["npc_name"]
            self._send_json(result)
            return

        self.send_response(404)
        self.end_headers()

    def log_message(self, format: str, *args) -> None:
        return

    def _send_html(self, content: str, status_sent: bool = False) -> None:
        encoded = content.encode("utf-8")
        if not status_sent:
            self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _send_json(self, data: dict, status: int = 200) -> None:
        encoded = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


def _watch_and_restart(paths: list[str]) -> None:
    mtimes = {p: os.stat(p).st_mtime for p in paths if os.path.exists(p)}
    while True:
        time.sleep(1)
        for p in paths:
            try:
                mtime = os.stat(p).st_mtime
            except FileNotFoundError:
                continue
            if mtimes.get(p) != mtime:
                print(f"Change detected in {p}, restarting...")
                os.execv(sys.executable, [sys.executable] + sys.argv)


def main() -> None:
    watched = [
        os.path.abspath(__file__),
        os.path.join(os.path.dirname(__file__), "wiki.py"),
    ]
    t = threading.Thread(target=_watch_and_restart, args=(watched,), daemon=True)
    t.start()

    server = ThreadingHTTPServer((HOST, PORT), WikiHandler)
    print(f"Wiki browser running at http://127.0.0.1:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
