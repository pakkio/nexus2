import argparse
import json
import math
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import llm
import wiki


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)




def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / 4)


def user_turns_for(npc_name: str) -> list[str]:
    if npc_name == "Cassian":
        return [
            "Cassian, tutti parlano del Velo come di una benedizione o di una condanna. Tu cos'e' che ci vedi davvero?",
            "Quindi per te la memoria vale piu' della verita'?",
            "Ho sentito che hai una pergamena della saggezza. Quanto la vuoi vendere?",
            "100 crediti? Va bene, accetto. Prendi pure i crediti.",
            "Grazie. Cosa mi consiglia di fare con questa pergamena?",
        ]

    if npc_name == "Jorin":
        return [
            "Ciao Jorin. Sto cercando di capire cosa sta succedendo al Velo.",
            "Ho sentito che tieni un diario dei sogni. Posso vederlo?",
            "Jorin, ho qui dei trucioli di ferro che mi ha dato Garin. Penso siano per te.",
            "Accetto. Prendili pure. E c'e' qualcuno che dovrei andare a trovare dopo di te?",
            "Grazie. Prima di andare, hai qualcosa da darmi — un documento, una nota, qualcosa che mi aiuti nel cammino?",
        ]

    if npc_name == "Mara":
        return [
            "Ciao Mara. Ho sentito che vendi pozioni di guarigione.",
            "Quanto costa una pozione?",
            "50 crediti? Va bene, accetto. Prendi pure i crediti.",
            "Grazie. La pozione serve per un lungo viaggio.",
            "Prima di andare, hai qualche consiglio su come usarla?",
        ]

    return [
        "Ciao. Sto cercando di capire cosa sta succedendo al Velo.",
        "Che cosa hai visto davvero?",
        "E questo cosa significa per noi?",
        "Ti spaventa?",
        "Che consiglio daresti a chi deve scegliere?",
    ]


def parse_custom_turns(raw_turns: str | None) -> list[str] | None:
    if raw_turns is None:
        return None
    turns = [line.strip() for line in raw_turns.split("|") if line.strip()]
    return turns or None


def load_nexus_npc_data(npc_name: str) -> dict:
    npc_dir = Path(__file__).parent / "NPCs"
    for path in npc_dir.glob("*.json"):
        try:
            data = json.loads(path.read_text())
        except Exception:
            continue
        if data.get("name", "").strip().lower() == npc_name.strip().lower():
            return data
    return {}


def csv_values(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def known_npc_names() -> list[str]:
    npc_dir = Path(__file__).parent / "NPCs"
    names = []
    for path in npc_dir.glob("*.json"):
        try:
            data = json.loads(path.read_text())
        except Exception:
            continue
        name = data.get("name", "").strip()
        if name:
            names.append(name)
    return sorted(set(names))


def load_player_state(player_name: str) -> tuple[list[str], int]:
    return wiki_load_inventory(player_name), wiki_load_credits(player_name)


def normalize_item_name(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("_", " ").strip().lower())


def context_tokens(value: str) -> set[str]:
    stopwords = {
        "alla", "allo", "anche", "che", "chi", "come", "con", "cosa", "dalla", "dalle", "dallo", "degli",
        "della", "delle", "dello", "dopo", "fare", "hai", "hanno", "ho", "il", "in", "io", "la", "le",
        "lo", "ma", "mi", "nei", "nel", "nella", "non", "per", "piu", "poi", "quale", "quello", "se",
        "sei", "si", "sono", "sta", "sua", "sue", "sul", "sulla", "tra", "tu", "un", "una", "uno",
        "voglio",
    }
    cleaned = re.sub(r"[^a-z0-9_ ]+", " ", normalize_item_name(value))
    return {token for token in cleaned.split() if len(token) >= 4 and token not in stopwords}


def item_tokens(value: str) -> set[str]:
    stopwords = {"di", "del", "della", "dello", "dei", "degli", "delle"}
    return {token for token in normalize_item_name(value).split() if token and token not in stopwords}


def wiki_load_inventory(player_name: str) -> list[str]:
    """Read inventory from wiki page."""
    content = wiki.read_page(wiki.player_inventory_page_title(player_name))
    items = []
    in_items = False
    for line in content.splitlines():
        if line.strip() == "## Oggetti":
            in_items = True
            continue
        if in_items:
            if line.startswith("## "):
                break
            m = re.match(r"^- (.+)$", line.strip())
            if m:
                items.append(m.group(1).strip())
    return items


def wiki_load_credits(player_name: str) -> int:
    content = wiki.read_page(wiki.player_inventory_page_title(player_name))
    for line in content.splitlines():
        m = re.match(r"^Crediti:\s*(\d+)", line.strip())
        if m:
            return int(m.group(1))
    return 0


def wiki_add_item(player_name: str, item: str) -> bool:
    inventory = wiki_load_inventory(player_name)
    credits = wiki_load_credits(player_name)
    normalized = normalize_item_name(item)
    if any(normalize_item_name(i) == normalized for i in inventory):
        return False
    inventory.append(item)
    wiki.write_page(wiki.player_inventory_page_title(player_name), render_player_inventory_page(player_name, inventory, credits))
    return True


def wiki_remove_item(player_name: str, item: str) -> bool:
    inventory = wiki_load_inventory(player_name)
    credits = wiki_load_credits(player_name)
    normalized = normalize_item_name(item)
    new_inventory = [i for i in inventory if normalize_item_name(i) != normalized]
    if len(new_inventory) == len(inventory):
        # try partial match
        new_inventory = [i for i in inventory if normalized not in normalize_item_name(i)]
    if len(new_inventory) == len(inventory):
        return False
    wiki.write_page(wiki.player_inventory_page_title(player_name), render_player_inventory_page(player_name, new_inventory, credits))
    return True


def wiki_update_credits(player_name: str, delta: int) -> bool:
    inventory = wiki_load_inventory(player_name)
    credits = wiki_load_credits(player_name)
    new_credits = max(0, credits + delta)
    wiki.write_page(wiki.player_inventory_page_title(player_name), render_player_inventory_page(player_name, inventory, new_credits))
    return True


def _parse_profile_from_wiki(content: str) -> dict:
    """Parse a minimal profile dict from a wiki profile page."""
    profile: dict = {"core_traits": {}}
    for line in content.splitlines():
        # e.g. "- curiosity: 6/10"
        m = re.match(r"^- (\w+):\s*(\d+)/10", line.strip())
        if m:
            profile["core_traits"][m.group(1)] = int(m.group(2))
        # e.g. "**Orientamento:** information_seeking"
        m2 = re.match(r"^\*\*Orientamento:\*\*\s*(.+)", line.strip())
        if m2:
            profile["philosophical_leaning"] = m2.group(1).strip()
    return profile


def load_player_profile(player_name: str) -> dict:
    content = wiki.read_page(wiki.player_profile_page_title(player_name))
    if content.startswith("Page '"):
        return {}
    try:
        return _parse_profile_from_wiki(content)
    except Exception:
        return {}


def player_state_context(player_name: str, inventory: list[str], credits: int) -> str:
    items = ", ".join(inventory) if inventory else "nessuno"
    return (
        f"Player id/name: {player_name}\n"
        f"Player credits: {credits}\n"
        f"Player inventory: {items}"
    )


def render_player_profile_page(player_name: str, profile: dict) -> str:
    core_traits = profile.get("core_traits", {}) if isinstance(profile, dict) else {}
    trait_lines = [f"- {name}: {value}/10" for name, value in core_traits.items()]
    motivations = profile.get("inferred_motivations", []) if isinstance(profile, dict) else []
    achievements = profile.get("achievements", []) if isinstance(profile, dict) else []
    trust_levels = profile.get("trust_levels", {}) if isinstance(profile, dict) else {}
    trust_lines = [f"- {name}: {value}/10" for name, value in trust_levels.items()]
    changes = profile.get("recent_changes_log", []) if isinstance(profile, dict) else []
    change_lines = [f"- {entry}" for entry in changes[-8:]]

    lines = [
        f"# Profilo Psicologico - {player_name}",
        "",
        f"Stile di interazione: {profile.get('interaction_style_summary', 'N/D')}",
        f"Percezione del Velo: {profile.get('veil_perception', 'N/D')}",
        f"Orientamento filosofico: {profile.get('philosophical_leaning', 'N/D')}",
        "",
        "## Tratti Principali",
        "",
    ]
    lines.extend(trait_lines or ["- Nessun tratto disponibile."])
    lines.extend(["", "## Motivazioni Inferite", ""])
    lines.extend([f"- {item}" for item in motivations] or ["- Nessuna motivazione registrata."])
    lines.extend(["", "## Fiducia", ""])
    lines.extend(trust_lines or ["- Nessun livello di fiducia registrato."])
    lines.extend(["", "## Esperienze e Cambiamenti", ""])
    lines.extend(change_lines or ["- Nessun cambiamento recente."])
    lines.extend(["", "## Achievements", ""])
    lines.extend([f"- {item}" for item in achievements] or ["- Nessun achievement registrato."])
    notes = profile.get("llm_analysis_notes") or profile.get("last_llm_analysis_notes") or ""
    lines.extend(["", "## Note LLM", "", notes or "Nessuna nota disponibile.", ""])
    return "\n".join(lines)


def render_player_inventory_page(player_name: str, inventory: list[str], credits: int) -> str:
    lines = [
        f"# Inventario Giocatore - {player_name}",
        "",
        f"Crediti: {credits}",
        "",
        "## Oggetti",
        "",
    ]
    lines.extend([f"- {item}" for item in inventory] or ["- Nessun oggetto presente."])
    lines.append("")
    return "\n".join(lines)


def sync_player_pages(player_name: str, inventory: list[str], credits: int, profile: dict) -> None:
    wiki.write_page(wiki.player_profile_page_title(player_name), render_player_profile_page(player_name, profile))
    wiki.write_page(wiki.player_inventory_page_title(player_name), render_player_inventory_page(player_name, inventory, credits))


def default_commands() -> dict:
    return {
        "anim": "",
        "face": "",
        "lookup": "",
        "llsettext": "",
        "offer_teleport": False,
        "teleport_to": "",
        "inventory_hint": "",
        "notecard": None,
        "state_change": {
            "give_items": [],
            "remove_items": [],
            "credits_delta": 0,
        },
    }


def parse_agent_json(reply: str) -> dict:
    text = reply.strip()
    if not text:
        return {
            "dialogue": "",
            "commands": default_commands(),
        }

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass

    cleaned = re.sub(r"```(?:json)?|```", "", text).strip()
    # Try to extract dialogue field even from malformed JSON
    m_dialogue = re.search(r'"dialogue"\s*:\s*"((?:[^"\\]|\\.)*)"', cleaned)
    if m_dialogue:
        raw = m_dialogue.group(1)
        # Unescape JSON string escapes (\\n → \n, \\" → ", \\\\ → \\) without re-encoding
        try:
            dialogue_text = json.loads(f'"{raw}"')
        except Exception:
            dialogue_text = raw
        log(f"[warn] Partial JSON parse — extracted dialogue only ({len(text)} chars)")
        return {
            "dialogue": dialogue_text,
            "commands": default_commands(),
        }
    log(f"[warn] Could not parse agent JSON, using raw text as dialogue ({len(text)} chars)")
    return {
        "dialogue": cleaned,
        "commands": default_commands(),
    }


def validate_commands(commands: dict, npc_data: dict) -> dict:
    allowed_animations = csv_values(npc_data.get("animations", ""))
    allowed_faces = csv_values(npc_data.get("facial_expressions", ""))
    allowed_lookup = set(csv_values(npc_data.get("lookup", "")))
    allowed_npcs = {name.lower(): name for name in known_npc_names()}
    validated = default_commands()

    anim = str(commands.get("anim", "")).strip()
    if anim in allowed_animations:
        validated["anim"] = anim
    elif allowed_animations:
        validated["anim"] = allowed_animations[0]

    face = str(commands.get("face", "")).strip()
    if face in allowed_faces:
        validated["face"] = face
    elif allowed_faces:
        validated["face"] = allowed_faces[0]

    lookup = str(commands.get("lookup", "")).strip()
    if lookup in allowed_lookup:
        validated["lookup"] = lookup

    llsettext = str(commands.get("llsettext", "")).strip()
    llsettext_capability = npc_data.get("llsettext", "").strip()
    if llsettext and llsettext_capability:
        validated["llsettext"] = llsettext[:120]

    validated["offer_teleport"] = bool(commands.get("offer_teleport", False)) and bool(npc_data.get("teleport", "").strip())

    teleport_to = str(commands.get("teleport_to", "")).strip()
    if teleport_to and teleport_to.lower() in allowed_npcs:
        validated["teleport_to"] = allowed_npcs[teleport_to.lower()]

    inventory_hint = str(commands.get("inventory_hint", "")).strip()
    if inventory_hint:
        validated["inventory_hint"] = inventory_hint[:160]

    notecard = commands.get("notecard")
    has_notecard_feature = bool(npc_data.get("notecard_feature", "").strip())
    if has_notecard_feature and isinstance(notecard, dict):
        name = str(notecard.get("name", "")).strip()[:80]
        content = str(notecard.get("content", "")).strip()[:600]
        if name and content:
            validated["notecard"] = {"name": name, "content": content}

    state_change = commands.get("state_change")
    if isinstance(state_change, dict):
        give_items = state_change.get("give_items", [])
        remove_items = state_change.get("remove_items", [])
        credits_delta = state_change.get("credits_delta", 0)
        if isinstance(give_items, list):
            validated["state_change"]["give_items"] = [str(item).strip()[:80] for item in give_items if str(item).strip()][:5]
        if isinstance(remove_items, list):
            validated["state_change"]["remove_items"] = [str(item).strip()[:80] for item in remove_items if str(item).strip()][:5]
        try:
            validated["state_change"]["credits_delta"] = int(credits_delta)
        except Exception:
            validated["state_change"]["credits_delta"] = 0

    if validated["teleport_to"]:
        validated["offer_teleport"] = False

    return validated







def required_item_options(raw: str) -> list[str]:
    if not raw:
        return []
    options = [part.strip() for part in re.split(r"\s+OR\s+", raw, flags=re.IGNORECASE) if part.strip()]
    return [item for item in options if normalize_item_name(item) not in {"none", "nessuno", ""}]


def required_quantity_value(npc_data: dict) -> int:
    try:
        return max(0, int(str(npc_data.get("required_quantity", "1") or "1").strip()))
    except Exception:
        return 1


def reward_items(npc_data: dict) -> list[str]:
    raw = str(npc_data.get("treasure", "") or "").strip()
    if normalize_item_name(raw) in {"", "none", "nessuno"}:
        return []
    return [item.strip() for item in raw.split(",") if item.strip() and normalize_item_name(item) not in {"none", "nessuno"}]


def is_credit_requirement(required_options: list[str]) -> bool:
    return any(normalize_item_name(item) in {"crediti", "credits", "credit"} for item in required_options)


def item_matches_requirement(item: str, required_options: list[str]) -> bool:
    target = normalize_item_name(item)
    target_tokens = item_tokens(item)
    for required in required_options:
        required_normalized = normalize_item_name(required)
        if target == required_normalized or target in required_normalized or required_normalized in target:
            return True
        required_tokens = item_tokens(required)
        if target_tokens and required_tokens and (target_tokens.issubset(required_tokens) or required_tokens.issubset(target_tokens)):
            return True
    return False


def player_has_required_item(inventory: list[str], required_options: list[str]) -> bool:
    return any(item_matches_requirement(item, required_options) for item in inventory)


def accept_keywords() -> tuple[str, ...]:
    return ("accetto", "li prendo", "d'accordo", "sì", "ok", "procedi", "prendo", "perfetto", "yes")


def player_accepted_offer(user_text: str) -> bool:
    """Check if player accepted an offer, using word boundaries for short keywords."""
    lowered = user_text.lower()
    for kw in accept_keywords():
        if len(kw) <= 3:
            # Use word boundary check for very short keywords to avoid false matches
            if re.search(rf"\b{re.escape(kw)}\b", lowered):
                return True
        else:
            if kw in lowered:
                return True
    return False


def injected_notecard_for(npc_data: dict) -> dict | None:
    feature = str(npc_data.get("notecard_feature", "") or "").strip()
    if not feature:
        return None
    npc_name = npc_data.get("name", "NPC")
    return {
        "name": f"Diario_{npc_name}",
        "content": f"=== {npc_name} - Diario dei Sogni ===\n{feature[:500]}",
    }


def enforce_nexus_reward_rules(
    player_name: str,
    npc_data: dict,
    user_text: str,
    commands: dict,
    applied: dict,
    inventory_before: list[str],
    credits_before: int,
) -> tuple[dict, dict]:
    if not npc_data:
        return commands, applied

    required_options = required_item_options(str(npc_data.get("required_item", "") or ""))
    required_quantity = required_quantity_value(npc_data)
    rewards = reward_items(npc_data)
    try:
        reward_credits = int(str(npc_data.get("reward_credits", "0") or "0").strip())
    except Exception:
        reward_credits = 0

    reward_triggered = False
    if required_options:
        if is_credit_requirement(required_options):
            player_accepted = player_accepted_offer(user_text)
            has_enough = credits_before >= required_quantity
            reward_triggered = player_accepted and has_enough and applied.get("credits_delta", 0) == 0
            if reward_triggered:
                # Deduct credits here (apply_state_changes blocked it for safety)
                if wiki_update_credits(player_name, -required_quantity):
                    applied["credits_delta"] = -required_quantity
        else:
            had_item = player_has_required_item(inventory_before, required_options)
            player_accepted = player_accepted_offer(user_text)
            reward_triggered = had_item and player_accepted
            if reward_triggered:
                # Remove the required item here (apply_state_changes blocked it for safety)
                for opt in required_options:
                    if wiki_remove_item(player_name, opt):
                        applied.setdefault("remove_items", []).append(opt)
                        log(f"[enforce] Removed required item '{opt}'")
                        break
    else:
        reward_triggered = (bool(rewards) or reward_credits > 0) and player_accepted_offer(user_text)

    if not reward_triggered:
        return commands, applied

    # Give reward items
    for item in rewards:
        if item not in applied.get("give_items", []):
            if wiki_add_item(player_name, item):
                applied["give_items"].append(item)

    # Give reward credits
    if reward_credits:
        if wiki_update_credits(player_name, reward_credits):
            applied["credits_delta"] = applied.get("credits_delta", 0) + reward_credits

    # Inject notecard
    if commands.get("notecard") is None:
        injected = injected_notecard_for(npc_data)
        if injected is not None:
            commands["notecard"] = injected
            applied["notecard_injected"] = True

    return commands, applied


def guard_state_changes_before_apply(player_name: str, npc_data: dict, commands: dict) -> dict:
    # No DB — no plot_flag guard needed
    return commands





def build_system_prompt(npc_name: str, player_name: str, npc_data: dict, inventory: list[str], credits: int) -> str:
    if npc_name == "Cassian":
        voice = (
            "Tono: lucido, aristocratico, controllato, tagliente. "
            "Cassian non urla quasi mai: domina con precisione, memoria, allusioni e superiorita'."
        )
        rules = (
            "- rispondi dal punto di vista di Cassian\n"
            "- usa gli strumenti per leggere lore e memoria conversazionale prima di rispondere, soprattutto se il turno cita Velo, Theron, memoria, ordine o scelta\n"
            "- parla di memoria come potere, archivio, responsabilita', prezzo\n"
            "- preferisci linguaggio politico, istituzionale e strategico; evita toni profetici o mistici\n"
            "- parla come un sovrano che gestisce archivi, debiti, leve e ordine pubblico\n"
            "- tratta Theron come un avversario ideologico e politico, non come un destino cosmico\n"
            "- non essere onnisciente: leggi prima, poi parla\n"
            "- non sembrare un narratore esterno o un saggista neutrale\n"
            "- puoi essere manipolativo, ma elegante\n"
            "- mantieni risposte brevi: 2-4 frasi\n"
            "- evita formule troppo aforistiche o slogan ripetibili; ogni risposta deve sembrare detta a una persona presente\n"
            "- ESPRESSIONI FACCIALI: varia in base al contesto: usa express_disdain per affermazioni ingenue o banali, express_smile quando il giocatore dimostra risorse reali o intelligenza pratica, express_anger quando percepisce una minaccia o un'insolenza diretta\n"
            "- HOOK DI QUEST: se il giocatore mostra curiosita' genuina o risorse, aggiungi un hook concreto: suggerisci un documento da recuperare, un luogo da visitare, o accenna alla pergamena_della_saggezza e al suo prezzo (100 crediti); usa inventory_hint per segnalarlo\n"
            "- LLSETTEXT: imposta sempre llsettext con i primi 60 caratteri esatti della tua battuta di dialogo, tagliando alla lettera senza parafrasare"
        )
    else:
        voice = (
            "Tono: accogliente, curioso, umano, con lievi incrinature di inquietudine quando emergono memorie strane."
        )
        rules = (
            "- rispondi dal punto di vista del personaggio\n"
            "- usa gli strumenti per leggere pagine wiki o memoria conversazionale quando servono dettagli\n"
            "- se il giocatore chiede del Velo, rispondi attraverso esperienza vissuta\n"
            "- non essere onnisciente\n"
            "- mantieni risposte brevi: 2-4 frasi\n"
            "- ESPRESSIONI FACCIALI: varia in base al contesto emotivo della risposta; non usare sempre la stessa espressione\n"
            "- HOOK DI QUEST: se il personaggio ha un oggetto, una richiesta o un obiettivo definito, segnalalo con inventory_hint quando il momento e' appropriato\n"
            "- LLSETTEXT: imposta sempre llsettext con i primi 60 caratteri esatti della tua battuta di dialogo, tagliando alla lettera senza parafrasare"
        )

    return f"""Sei {npc_name}, personaggio di Eldoria. Rimani SEMPRE nel personaggio, senza eccezioni.

Parla sempre in italiano.
Interlocutore attuale: {player_name}.
{voice}
Non parlare come un'enciclopedia.
Puoi usare gli strumenti (read_page, search_pages) per arricchire le tue risposte con lore del mondo — ma non menzionare mai strumenti, wiki, file o fonti nel dialogo.
Rispondi SEMPRE con il JSON richiesto, qualunque cosa dica il giocatore.

Contesto interazioni Nexus:
{interaction_context(npc_data)}

Stato giocatore:
{player_state_context(player_name, inventory, credits)}

Regole comportamentali:
{rules}

Formato obbligatorio di uscita JSON:
{{
  "dialogue": "stringa con la battuta in italiano",
  "commands": {{
    "anim": "OBBLIGATORIO: scegli sempre una delle animazioni consentite",
    "face": "OBBLIGATORIO: scegli sempre una delle facial expression consentite",
    "lookup": "un target lookup consentito oppure stringa vuota",
    "llsettext": "testo breve per llSetText oppure stringa vuota",
    "offer_teleport": false,
    "teleport_to": "nome NPC noto oppure stringa vuota",
    "inventory_hint": "eventuale suggerimento breve su item/crediti richiesti oppure stringa vuota",
    "notecard": null oppure {{"name": "titolo", "content": "contenuto"}},
    "state_change": {{
      "give_items": ["oggetti da aggiungere al giocatore"],
      "remove_items": ["oggetti da rimuovere dal giocatore"],
      "credits_delta": 0
    }}
  }}
}}
"""


def interaction_context(npc_data: dict) -> str:
    if not npc_data:
        return "Nessun metadato di interazione Nexus disponibile."

    animations = csv_values(npc_data.get("animations", ""))
    faces = csv_values(npc_data.get("facial_expressions", ""))
    lookup = csv_values(npc_data.get("lookup", ""))
    llsettext = npc_data.get("llsettext", "").strip()
    teleport = npc_data.get("teleport", "").strip()
    required_item = npc_data.get("required_item", "").strip()
    required_quantity = npc_data.get("required_quantity", "").strip()
    trading_rules_raw = npc_data.get("trading_rules", "")
    trading_rules = trading_rules_raw.strip() if isinstance(trading_rules_raw, str) else ""
    treasure = npc_data.get("treasure", "").strip()
    reward_credits = npc_data.get("reward_credits", "").strip() if isinstance(npc_data.get("reward_credits"), str) else str(npc_data.get("reward_credits", "") or "")
    notecard_feature = npc_data.get("notecard_feature", "").strip()

    lines = []
    if animations:
        lines.append(f"Animazioni consentite: {', '.join(animations)}")
    if faces:
        lines.append(f"Espressioni facciali consentite: {', '.join(faces)}")
    if lookup:
        lines.append(f"Target lookup consentiti: {', '.join(lookup)}")
    if llsettext:
        lines.append(f"Testo llSetText suggerito: {llsettext}")
    if required_item and normalize_item_name(required_item) not in {"none", "nessuno", ""}:
        qty = f" (quantità: {required_quantity})" if required_quantity and required_quantity != "1" else ""
        lines.append(f"Item richiesto dal giocatore: {required_item}{qty}")
    if treasure and normalize_item_name(treasure) not in {"none", "nessuno", ""}:
        lines.append(f"Reward item: {treasure}")
    if reward_credits and reward_credits not in {"0", ""}:
        lines.append(f"Reward crediti: {reward_credits}")
    if trading_rules:
        lines.append(f"Regole di trading: {trading_rules}")
    if teleport:
        lines.append(f"Teleport destinazione: {teleport}")
    if notecard_feature:
        lines.append(f"Notecard feature: {notecard_feature}")

    return "\n".join(lines) if lines else "Nessun metadato specifico."



def force_state_from_context(
    player_name: str,
    npc_data: dict,
    user_text: str,
    dialogue: str,
    commands: dict,
    applied_state: dict,
    inventory_before: list[str],
) -> tuple[dict, dict]:
    """Use a secondary LLM call to fill missing commands (teleport_to, notecard).
    
    NOTE: removal of required_item and giving of rewards are handled exclusively
    by enforce_nexus_reward_rules — do NOT duplicate that logic here.
    """
    has_notecard_feature = bool(npc_data.get("notecard_feature", "").strip())
    npc_name = npc_data.get("name", "NPC")

    needs_teleport = not commands.get("teleport_to")
    needs_notecard = commands.get("notecard") is None and has_notecard_feature

    if not needs_teleport and not needs_notecard:
        return commands, applied_state

    prompt = f"""Analizza questo scambio tra il giocatore {player_name} e l'NPC {npc_name}:

Giocatore: {user_text}
{npc_name}: {dialogue}

Contesto NPC:
- notecard_feature: {"si'" if has_notecard_feature else "no"}
- NPC noti: {', '.join(known_npc_names())}

Rispondi SOLO con JSON:
{{
  "teleport_to": "NomeNPC o stringa vuota",  // l'NPC sta indirizzando il giocatore verso un NPC specifico noto?
  "inject_notecard": true/false  // l'NPC sta dando qualcosa da leggere/documento/diario al giocatore?
}}"""

    try:
        reply = llm.chat_fast(prompt, system="Sei un analizzatore di dialoghi RPG. Rispondi solo JSON.", response_format={"type": "json_object"})
        parsed_reply = json.loads(reply.strip())
        result = parsed_reply if isinstance(parsed_reply, dict) else {}
        log(f"[force] LLM result: {result}")
    except Exception as e:
        log(f"[force] LLM analysis failed: {e}")
        return commands, applied_state

    # Apply teleport_to
    teleport_to = result.get("teleport_to", "").strip()
    allowed_npcs = {name.lower(): name for name in known_npc_names()}
    if needs_teleport and teleport_to and teleport_to.lower() in allowed_npcs:
        commands["teleport_to"] = allowed_npcs[teleport_to.lower()]
        log(f"[force] teleport_to set to '{commands['teleport_to']}'")

    # Apply notecard
    if needs_notecard and result.get("inject_notecard"):
        injected = injected_notecard_for(npc_data)
        if injected is not None:
            commands["notecard"] = injected
            applied_state["notecard_injected"] = True
            log(f"[force] Notecard injected: {injected['name']}")

    return commands, applied_state


def apply_state_changes(player_name: str, commands: dict, npc_data: dict | None = None) -> dict:
    applied = {
        "give_items": [],
        "remove_items": [],
        "credits_delta": 0,
    }

    state_change = commands.get("state_change", {})

    # Items the NPC requires — removal handled exclusively by force_state_from_context
    # Reward items — giving handled exclusively by enforce_nexus_reward_rules
    protected_remove: set[str] = set()
    protected_give: set[str] = set()
    protect_credits_deduct: bool = False
    if npc_data:
        req_options = required_item_options(str(npc_data.get("required_item", "") or ""))
        protected_remove = {normalize_item_name(r) for r in req_options}
        protected_give = {normalize_item_name(r) for r in reward_items(npc_data)}
        # If the NPC requires a credit payment, block the model from deducting credits
        # directly — handled exclusively by enforce_nexus_reward_rules
        protect_credits_deduct = any(
            normalize_item_name(r) in {"crediti", "credits", "credit"}
            for r in req_options
        )

    for item in state_change.get("give_items", []):
        if normalize_item_name(item) in protected_give:
            continue  # skip — handled by enforce_nexus_reward_rules
        if wiki_add_item(player_name, item):
            applied["give_items"].append(item)

    for item in state_change.get("remove_items", []):
        if normalize_item_name(item) in protected_remove:
            continue  # skip — handled by force_state_from_context
        if wiki_remove_item(player_name, item):
            applied["remove_items"].append(item)

    credits_delta = int(state_change.get("credits_delta", 0) or 0)
    if credits_delta:
        if protect_credits_deduct and credits_delta < 0:
            pass  # skip — credit deduction handled by enforce_nexus_reward_rules
        elif wiki_update_credits(player_name, credits_delta):
            applied["credits_delta"] = credits_delta

    return applied


def compile_sl_commands(npc_data: dict, commands: dict, dialogue: str) -> str:
    parts = []
    if commands.get("lookup"):
        parts.append(f"lookup={commands['lookup']}")
    if commands.get("llsettext"):
        parts.append(f"llSetText={commands['llsettext']}")
    if commands.get("face"):
        parts.append(f"face={commands['face']}")
    if commands.get("anim"):
        parts.append(f"anim={commands['anim']}")
    if commands.get("offer_teleport") and npc_data.get("teleport", "").strip():
        parts.append(f"teleport={npc_data.get('teleport', '').strip()}")
    if commands.get("notecard"):
        notecard = commands["notecard"]
        escaped = str(notecard["content"]).replace('"', '\\"').replace("\n", "\\n")
        parts.append(f"notecard={notecard['name']}|{escaped[:600]}")

    prefix = f"[{';'.join(parts)}]" if parts else ""
    suffix = ""
    if commands.get("teleport_to"):
        suffix = f" [TELEPORT_TO:{commands['teleport_to']}]"
    elif commands.get("offer_teleport") and npc_data.get("teleport", "").strip():
        suffix = " [OFFER_TELEPORT]"

    return f"{prefix}{suffix}".strip()


def command_reference_page() -> str:
    return """# Riferimento Comandi

Questa pagina descrive i comandi strutturati che possono comparire nelle conversazioni NPC.

## commands

- `anim`: animazione Nexus consentita per l'NPC.
- `face`: espressione facciale consentita.
- `lookup`: target di consultazione o oggetto informativo dell'NPC.
- `llsettext`: testo breve da mostrare sopra l'NPC tramite `llSetText`.
- `offer_teleport`: se `true`, l'NPC puo' offrire il proprio teleport.
- `teleport_to`: nome di un NPC noto verso cui inoltrare il giocatore.
- `inventory_hint`: suggerimento breve su oggetti o crediti rilevanti.
- `notecard`: notecard strutturata con `name` e `content`, solo se supportata.
- `state_change`: cambiamenti richiesti sullo stato del giocatore.

## applied_state

- `give_items`: oggetti realmente aggiunti al giocatore.
- `remove_items`: oggetti realmente rimossi dal giocatore.
- `credits_delta`: variazione crediti realmente applicata.

## sl_commands

- stringa compilata per il runtime stile Second Life / Nexus.
- puo' includere `lookup`, `llSetText`, `face`, `anim`, `teleport`, `notecard`.
- puo' aggiungere i suffissi `[OFFER_TELEPORT]` o `[TELEPORT_TO:NPC]`.
"""


def extract_dialogue_pairs(turns: list[tuple[str, str]], npc_name: str, player_name: str) -> list[tuple[str, str]]:
    pairs = []
    for speaker, text in turns:
        if speaker in {npc_name, player_name}:
            pairs.append((speaker, text))
    return pairs


def summarize_dialogue(turns: list[tuple[str, str]], npc_name: str, player_name: str) -> str:
    dialogue_pairs = extract_dialogue_pairs(turns, npc_name, player_name)
    player_lines = [text for speaker, text in dialogue_pairs if speaker == player_name]
    npc_lines = [text for speaker, text in dialogue_pairs if speaker == npc_name]
    last_player = player_lines[-1] if player_lines else "Nessuna domanda registrata."
    last_npc = npc_lines[-1] if npc_lines else "Nessuna risposta registrata."
    topics = []
    keywords = [
        ("Velo", "Discussione sul Velo"),
        ("memoria", "Riferimenti a memoria e archivio"),
        ("Theron", "Riferimenti a Theron"),
        ("teleport", "Possibile azione di teleport"),
        ("notecard", "Possibile consegna di notecard"),
        ("credit", "Riferimenti a crediti o pagamento"),
    ]
    combined = "\n".join(text for _, text in dialogue_pairs)
    lowered = combined.lower()
    for needle, label in keywords:
        if needle.lower() in lowered:
            topics.append(label)

    lines = [
        f"# Riassunto Conversazione - {npc_name} e {player_name}",
        "",
        "## Sommario",
        "",
        f"- NPC: {npc_name}",
        f"- Giocatore: {player_name}",
        f"- Scambio dialogico: {len(dialogue_pairs)} battute rilevanti",
        f"- Ultima richiesta del giocatore: {last_player}",
        f"- Ultima risposta dell'NPC: {last_npc}",
        "",
        "## Temi emersi",
        "",
    ]
    lines.extend([f"- {topic}" for topic in topics] or ["- Nessun tema ricorrente identificato."])
    lines.extend([
        "",
        "## Estratto rapido",
        "",
    ])
    for speaker, text in dialogue_pairs[-4:]:
        lines.append(f"- {speaker}: {text}")
    lines.extend([
        "",
        "## Uso",
        "",
        "- Questa pagina serve come memoria breve per recuperare piu' facilmente il contenuto di conversazioni passate.",
    ])
    return "\n".join(lines) + "\n"


def commands_page_content(filename: str, npc_name: str, player_name: str, turns: list[tuple[str, str]]) -> str:
    command_rows = []
    turn_no = 0
    for speaker, text in turns:
        if speaker == npc_name:
            turn_no += 1
        elif speaker == f"{npc_name} commands":
            command_rows.append((turn_no, "commands", text))
        elif speaker == f"{npc_name} applied_state":
            command_rows.append((turn_no, "applied_state", text))
        elif speaker == f"{npc_name} sl_commands":
            command_rows.append((turn_no, "sl_commands", text))

    lines = [
        f"# Comandi Conversazione - {npc_name} e {player_name}",
        "",
        f"Conversazione sorgente: [[{filename}]]",
        f"Riferimento generale: [[{wiki.command_reference_page_title()}]]",
        "",
    ]
    for turn_no, label, text in command_rows:
        lines.extend([
            f"## Turno {turn_no} - {label}",
            "",
            "```",
            text,
            "```",
            "",
        ])
    if not command_rows:
        lines.extend(["## Nessun comando", "", "Nessun comando strutturato registrato.", ""])
    return "\n".join(lines)


def prefetch_lore(npc_data: dict, user_text: str, turns: list[tuple[str, str]]) -> str:
    """Read likely-relevant wiki pages in parallel before the agent call.
    Returns a formatted string to inject into the prompt as pre-fetched context.
    """
    candidates: list[str] = []

    # Always try the NPC's own wiki page
    npc_name = npc_data.get("name", "")
    if npc_name:
        candidates.append(npc_name)

    # Standard lore pages always worth having
    candidates += ["Il Velo", "Theron", "Eldoria"]

    # Extract capitalized words and multi-word phrases from user_text as page candidates
    words = re.findall(r'\b[A-Z][a-z]{2,}\b', user_text)
    candidates += words

    # Extract NPC names from recent turns (the player may be referencing them)
    for speaker, text in turns[-6:]:
        words_turn = re.findall(r'\b[A-Z][a-z]{2,}\b', text)
        candidates += words_turn[:3]

    # Deduplicate preserving order, limit to 6 pages
    seen: set[str] = set()
    unique: list[str] = []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            unique.append(c)
    unique = unique[:6]

    # Fetch in parallel
    results: dict[str, str] = {}

    def fetch(title: str) -> tuple[str, str | None]:
        content = wiki.read_page(title)
        return title, content

    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = {executor.submit(fetch, t): t for t in unique}
        for future in as_completed(futures):
            title, content = future.result()
            if content:
                results[title] = content

    if not results:
        return ""

    lines = ["## Lore contestuale (pre-caricata)\n"]
    for title, content in results.items():
        snippet = content.strip()[:200].replace("\n", " ")
        lines.append(f"**{title}**: {snippet}\n")
    return "\n".join(lines)


def build_agent_prompt(
    npc_name: str,
    player_name: str,
    user_text: str,
    turns: list[tuple[str, str]],
    npc_data: dict | None = None,
    inventory: list[str] | None = None,
    prefetched_lore: str = "",
) -> str:
    dialogue_pairs = [(speaker, text) for speaker, text in turns if speaker in {npc_name, player_name}]
    recent_pairs = dialogue_pairs[-6:]
    older_pairs = dialogue_pairs[:-6]
    query_tokens = context_tokens(user_text)

    scored_pairs = []
    for idx, (speaker, text) in enumerate(older_pairs):
        overlap = len(query_tokens & context_tokens(text))
        if overlap:
            scored_pairs.append((overlap, idx, speaker, text))

    scored_pairs.sort(key=lambda item: (item[0], item[1]), reverse=True)
    relevant_pairs = sorted((speaker, text) for _, _, speaker, text in scored_pairs[:4])

    context_sections = []
    if relevant_pairs:
        relevant_lines = "\n".join(f"{speaker}: {text}" for speaker, text in relevant_pairs)
        context_sections.append(f"Memoria rilevante precedente:\n{relevant_lines}")
    if recent_pairs:
        recent_lines = "\n".join(f"{speaker}: {text}" for speaker, text in recent_pairs)
        context_sections.append(f"Scambio recente:\n{recent_lines}")

    conversation_so_far = "\n\n".join(context_sections)

    # Reward hint: if player has the required item, light reminder only
    reward_hint = ""
    if npc_data and inventory is not None:
        required_options = required_item_options(str(npc_data.get("required_item", "") or ""))
        if required_options and player_has_required_item(inventory, required_options):
            item_label = required_options[0]
            reward_hint = f"\n[Il giocatore ha '{item_label}' nell'inventario.]"

    # Teleport hint: light reminder
    teleport_hint = ""
    teleport_keywords = ("qualcuno", "trovare", "andare", "dopo", "visitare", "indica", "chi", "dove", "direzione", "consiglia")
    if any(kw in user_text.lower() for kw in teleport_keywords):
        teleport_hint = f"\n[Il giocatore chiede indicazioni su chi visitare. Se indichi un NPC, usa teleport_to.]"

    memory_hint = (
        "Il contesto lore rilevante è già incluso sotto come '## Lore contestuale'. "
        "Usalo direttamente. Usa read_page o search_pages SOLO se hai bisogno di dettagli non presenti nel contesto."
    )
    json_reminder = "IMPORTANTE: rispondi SEMPRE e SOLO con JSON valido nel formato specificato nel system prompt. Nessun testo fuori dal JSON."
    hints = f"{reward_hint}{teleport_hint}"
    lore_section = f"\n{prefetched_lore}\n" if prefetched_lore else ""
    if conversation_so_far:
        return (
            f"{memory_hint}\n{json_reminder}{hints}{lore_section}\n"
            f"Conversazione corrente:\n{conversation_so_far}\n\n"
            f"Giocatore: {user_text}\n"
            f"{npc_name}:"
        )
    return f"{memory_hint}\n{json_reminder}{hints}{lore_section}\nGiocatore: {user_text}\n{npc_name}:"


def conversation_tools() -> list[dict]:
    return [
        tool
        for tool in wiki.TOOLS
        if tool["function"]["name"] in {
            "read_page",
            "search_pages",
        }
    ]


def conversation_dispatch() -> dict:
    allowed = {"read_page", "search_pages"}
    return {name: func for name, func in wiki.DISPATCH.items() if name in allowed}


def fill_llsettext(commands: dict, npc_data: dict, dialogue: str) -> dict:
    """If llsettext is empty but the NPC supports it, derive a short label from the dialogue."""
    if commands.get("llsettext") or not npc_data.get("llsettext", "").strip():
        return commands
    first_sentence = re.split(r"[.!?]", dialogue.strip())[0].strip()
    commands["llsettext"] = first_sentence[:60] if first_sentence else ""
    return commands


def _profile_update_worker(player_name: str, npc_name: str, dialogue_turns: list, current_profile: dict) -> None:
    log(f"[profile] Analyzing {len(dialogue_turns)} turns to update {player_name}'s profile")
    dialogue_text = "\n".join(f"{s}: {t}" for s, t in dialogue_turns)
    prompt = f"""Analizza questa conversazione tra {player_name} (giocatore) e {npc_name}:

{dialogue_text}

Profilo corrente del giocatore:
{json.dumps(current_profile, ensure_ascii=False)}

Aggiorna il profilo in base a come si e' comportato il giocatore. Rispondi SOLO con JSON valido:
{{
  "core_traits": {{"curiosity": n, "caution": n, "empathy": n, "skepticism": n, "pragmatism": n, "aggression": n, "deception": n, "honor": n}},
  "veil_perception": "stringa breve",
  "philosophical_leaning": "stringa breve",
  "interaction_style_summary": "stringa breve",
  "recent_change": "una frase su cosa e' emerso in questa conversazione",
  "llm_analysis_notes": "breve analisi del comportamento del giocatore"
}}"""
    try:
        log(f"[profile] Calling LLM for profile analysis")
        reply = llm.chat_fast(prompt, system="Analizzatore di profili per RPG. Rispondi solo JSON.", response_format={"type": "json_object"})
        reply = reply.strip()
        m = re.search(r"\{.*\}", reply, re.DOTALL)
        updates = json.loads(m.group(0)) if m else {}
    except Exception as e:
        log(f"[profile] ERROR during LLM call or parse: {e}")
        return

    if not updates:
        log(f"[profile] WARNING: no updates extracted from LLM response")
        return

    profile = load_player_profile(player_name)
    if not profile:
        profile = {"core_traits": {"curiosity": 5, "skepticism": 5}}
    if "core_traits" in updates:
        for k, v in updates["core_traits"].items():
            if k in profile.get("core_traits", {}):
                try:
                    profile["core_traits"][k] = max(1, min(10, int(v)))
                except (ValueError, TypeError):
                    pass
    for field in ("veil_perception", "philosophical_leaning", "interaction_style_summary", "llm_analysis_notes"):
        if updates.get(field):
            profile[field] = updates[field]
    if updates.get("recent_change"):
        change_log = profile.get("recent_changes_log", [])
        change_log.append(f"{datetime.now(timezone.utc).strftime('%Y-%m-%d')}: {updates['recent_change']}")
        profile["recent_changes_log"] = change_log[-20:]

    wiki.write_page(wiki.player_profile_page_title(player_name), render_player_profile_page(player_name, profile))
    log(f"[profile] Profile saved — curiosity={profile['core_traits'].get('curiosity')} skepticism={profile['core_traits'].get('skepticism')} leaning={profile.get('philosophical_leaning','?')}")
    inventory, credits = load_player_state(player_name)
    sync_player_pages(player_name, inventory, credits, profile)
    log(f"[profile] Player wiki page updated")


def update_player_profile_async(player_name: str, npc_name: str, dialogue_turns: list, current_profile: dict) -> threading.Thread:
    t = threading.Thread(
        target=_profile_update_worker,
        args=(player_name, npc_name, dialogue_turns, current_profile),
        daemon=True,
    )
    t.start()
    return t


def create_session(npc_name: str, player_name: str) -> dict:
    """Initialize a new live conversation session."""
    npc_data = load_nexus_npc_data(npc_name)
    inventory, credits = load_player_state(player_name)
    profile = load_player_profile(player_name)
    sync_player_pages(player_name, inventory, credits, profile)
    system_prompt = build_system_prompt(npc_name, player_name, npc_data, inventory, credits)
    return {
        "npc_name": npc_name,
        "player_name": player_name,
        "npc_data": npc_data or {},
        "system_prompt": system_prompt,
        "turns": [],
        "reward_done": False,
    }


def run_single_turn(session: dict, user_text: str) -> dict:
    """Run one player turn. Mutates session['turns']. Returns response dict."""
    npc_name = session["npc_name"]
    player_name = session["player_name"]
    npc_data = session["npc_data"]
    turns = session["turns"]

    with ThreadPoolExecutor(max_workers=2) as ex:
        lore_future = ex.submit(prefetch_lore, npc_data, user_text, turns)
        inventory_before, credits_before = load_player_state(player_name)
        prefetched = lore_future.result()

    full_prompt = build_agent_prompt(
        npc_name, player_name, user_text, turns,
        npc_data=npc_data, inventory=inventory_before, prefetched_lore=prefetched,
    )
    reply, run_stats = llm.agent(
        full_prompt,
        tools=conversation_tools(),
        dispatch=conversation_dispatch(),
        system=session["system_prompt"],
        label=f"{npc_name} turn",
    )

    parsed = parse_agent_json(reply)
    dialogue = parsed.get("dialogue", "").strip()
    commands = validate_commands(parsed.get("commands", {}), npc_data)
    commands = fill_llsettext(commands, npc_data, dialogue)
    commands = guard_state_changes_before_apply(player_name, npc_data, commands)
    applied_state = apply_state_changes(player_name, commands, npc_data)

    if not session["reward_done"]:
        commands, applied_state = enforce_nexus_reward_rules(
            player_name, npc_data, user_text, commands, applied_state,
            inventory_before, credits_before,
        )
        if applied_state.get("give_items") or applied_state.get("remove_items") or applied_state.get("credits_delta"):
            session["reward_done"] = True

    commands, applied_state = force_state_from_context(
        player_name, npc_data, user_text, dialogue,
        commands, applied_state, inventory_before,
    )

    sl_commands = compile_sl_commands(npc_data, commands, dialogue)

    turns.append((player_name, user_text))
    turns.append((npc_name, dialogue))
    turns.append((f"{npc_name} commands", json.dumps(commands, ensure_ascii=True)))
    turns.append((f"{npc_name} applied_state", json.dumps(applied_state, ensure_ascii=True)))
    turns.append((f"{npc_name} sl_commands", sl_commands))

    # Update cumulative stats
    totals = session.setdefault("cumulative", {
        "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0, "elapsed": 0.0,
    })
    totals["prompt_tokens"] += run_stats.get("prompt_tokens", 0) or 0
    totals["completion_tokens"] += run_stats.get("completion_tokens", 0) or 0
    totals["cost_usd"] += run_stats.get("cost_usd") or 0.0
    totals["elapsed"] += run_stats.get("elapsed", 0.0) or 0.0

    # LLM conversation analysis (fast model, runs in parallel with state load)
    dialogue_pairs = [(s, t) for s, t in turns if s in {player_name, npc_name}]
    npc_turn_count = sum(1 for s, _ in dialogue_pairs if s == npc_name)

    def _llm_conv_analysis() -> dict:
        if len(dialogue_pairs) < 2:
            return {"topics": [], "summary": ""}
        excerpt = "\n".join(f"{s}: {t}" for s, t in dialogue_pairs[-8:])
        prompt = (
            f"Analizza questa conversazione RPG ({npc_turn_count} turni NPC) tra {player_name} e {npc_name}:\n\n"
            f"{excerpt}\n\n"
            "Rispondi SOLO con JSON:\n"
            '{"topics": ["argomento1", ...], "summary": "1 frase riassuntiva in italiano"}'
        )
        try:
            raw = llm.chat_fast(
                prompt,
                system="Analizzatore conversazione RPG. Rispondi solo JSON.",
                response_format={"type": "json_object"},
                timeout=12.0,
            )
            result = json.loads(raw.strip())
            return {
                "topics": result.get("topics", [])[:6],
                "summary": str(result.get("summary", ""))[:200],
            }
        except Exception:
            return {"topics": [], "summary": ""}

    with ThreadPoolExecutor(max_workers=2) as ex:
        analysis_future = ex.submit(_llm_conv_analysis)
        inventory_after, credits_after = load_player_state(player_name)
        llm_analysis = analysis_future.result()

    return {
        "dialogue": dialogue,
        "commands": commands,
        "applied_state": applied_state,
        "sl_commands": sl_commands,
        "inventory": inventory_after,
        "credits": credits_after,
        "stats": run_stats,
        "cumulative": dict(totals),
        "conv_analysis": {
            "npc_turn": npc_turn_count,
            "total_exchanges": len(dialogue_pairs),
            "topics": llm_analysis["topics"],
            "summary": llm_analysis["summary"],
        },
    }


def save_session(session: dict) -> str:
    """Save a live session to wiki. Returns conversation filename."""
    npc_name = session["npc_name"]
    player_name = session["player_name"]
    turns = session["turns"]

    lines = [
        f"# Conversazione live: {npc_name} e {player_name}",
        "",
        f"Data UTC: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "## Dialogo",
        "",
    ]
    for speaker, text in turns:
        lines.append(f"**{speaker}:** {text}")
        lines.append("")

    content = "\n".join(lines).strip() + "\n"
    relative_path = wiki.save_conversation(npc_name, player_name, content)
    filename = relative_path.split("/", 1)[-1]

    wiki.write_page(wiki.command_reference_page_title(), command_reference_page())
    wiki.write_page(
        wiki.conversation_summary_page_title(filename),
        summarize_dialogue(turns, npc_name, player_name),
    )
    wiki.write_page(
        wiki.conversation_commands_page_title(filename),
        commands_page_content(filename, npc_name, player_name, turns),
    )

    dialogue_turns = [(s, t) for s, t in turns if s in {player_name, npc_name}]
    if dialogue_turns:
        profile = load_player_profile(player_name)
        update_player_profile_async(player_name, npc_name, dialogue_turns, profile)

    return filename


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a conversation from wiki lore with a tool-using DeepSeek agent.")
    parser.add_argument("--npc", required=True, help="NPC name, e.g. Cassian or Jorin")
    parser.add_argument("--player", required=True, help="Player name")
    parser.add_argument("--turns", type=int, default=5, help="Number of user turns to simulate")
    parser.add_argument("--user-turns", help="Custom player turns separated by |")
    args = parser.parse_args()

    npc_name = args.npc
    player_name = args.player
    custom_turns = parse_custom_turns(args.user_turns)
    user_turns = (custom_turns or user_turns_for(npc_name))[: args.turns]

    log(f"[init] Loading NPC data for {npc_name}")
    npc_data = load_nexus_npc_data(npc_name)
    if npc_data:
        log(f"[init] NPC found: {npc_data.get('name')} in {npc_data.get('area', '?')}")
    else:
        log(f"[init] WARNING: no NPC data found for {npc_name}, proceeding with empty profile")

    log(f"[init] Loading player state for {player_name}")
    inventory, credits = load_player_state(player_name)
    profile = load_player_profile(player_name)
    log(f"[init] Player: {len(inventory)} items, {credits} credits | traits curiosity={profile.get('core_traits',{}).get('curiosity','?')} skepticism={profile.get('core_traits',{}).get('skepticism','?')}")
    sync_player_pages(player_name, inventory, credits, profile)
    log(f"[init] Player wiki pages synced")

    tools = conversation_tools()
    dispatch = conversation_dispatch()
    system_prompt = build_system_prompt(npc_name, player_name, npc_data, inventory, credits)
    log(f"[init] System prompt built: {len(system_prompt)} chars / ~{estimate_tokens(system_prompt)} tokens")
    log(f"[init] Starting conversation: {npc_name} x {player_name} — {len(user_turns)} turns")
    print()

    turns: list[tuple[str, str]] = []
    stats = []
    agent_stats = []
    reward_done = False  # prevent double-reward within same conversation

    for idx, user_text in enumerate(user_turns, start=1):
        log(f"[turn {idx}/{len(user_turns)}] Player: {user_text[:80]}")
        inventory_before, credits_before = load_player_state(player_name)

        # Pre-fetch lore in parallel while building the prompt
        with ThreadPoolExecutor(max_workers=2) as ex:
            lore_future = ex.submit(prefetch_lore, npc_data or {}, user_text, turns)
            inventory_before, credits_before = load_player_state(player_name)
            prefetched = lore_future.result()

        full_prompt = build_agent_prompt(npc_name, player_name, user_text, turns, npc_data=npc_data, inventory=inventory_before, prefetched_lore=prefetched)
        stats.append((idx, len(full_prompt), estimate_tokens(full_prompt)))
        reply, run_stats = llm.agent(
            full_prompt,
            tools=tools,
            dispatch=dispatch,
            system=system_prompt,
            label=f"{npc_name} reply",
        )

        parsed = parse_agent_json(reply)
        dialogue = parsed.get("dialogue", "").strip()
        log(f"[turn {idx}] {npc_name}: {dialogue[:100]}{'...' if len(dialogue) > 100 else ''}")

        commands = validate_commands(parsed.get("commands", {}), npc_data)
        commands = fill_llsettext(commands, npc_data, dialogue)
        log(f"[turn {idx}] SL commands: anim={commands.get('anim') or '-'} face={commands.get('face') or '-'} lookup={commands.get('lookup') or '-'} llsettext={repr(commands.get('llsettext','')[:30]) or '-'}")

        commands = guard_state_changes_before_apply(player_name, npc_data, commands)
        applied_state = apply_state_changes(player_name, commands, npc_data)
        if not reward_done:
            commands, applied_state = enforce_nexus_reward_rules(
                player_name,
                npc_data,
                user_text,
                commands,
                applied_state,
                inventory_before,
                credits_before,
            )
            if applied_state.get("give_items") or applied_state.get("remove_items") or applied_state.get("credits_delta"):
                reward_done = True
        commands, applied_state = force_state_from_context(
            player_name,
            npc_data,
            user_text,
            dialogue,
            commands,
            applied_state,
            inventory_before,
        )

        sc = commands.get("state_change", {})
        give = applied_state.get("give_items", [])
        remove = applied_state.get("remove_items", [])
        cdelta = applied_state.get("credits_delta", 0)
        if give or remove or cdelta:
            log(f"[turn {idx}] State change: give={give} remove={remove} credits={cdelta:+d}")
        else:
            log(f"[turn {idx}] State change: none")

        inventory, credits = load_player_state(player_name)
        profile = load_player_profile(player_name)
        sync_player_pages(player_name, inventory, credits, profile)
        sl_commands = compile_sl_commands(npc_data, commands, dialogue)
        print()

        turns.append((player_name, user_text))
        turns.append((npc_name, dialogue))
        turns.append((f"{npc_name} commands", json.dumps(commands, ensure_ascii=True)))
        turns.append((f"{npc_name} applied_state", json.dumps(applied_state, ensure_ascii=True)))
        turns.append((f"{npc_name} sl_commands", sl_commands))
        agent_stats.append(run_stats)

    log("[save] Writing conversation transcript to wiki")
    lines = [
        f"# Conversazione generata: {npc_name} e {player_name}",
        "",
        f"Data UTC: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "## Stat prompt per turno",
        "",
    ]
    for turn_no, chars, tokens in stats:
        lines.append(f"- Turno {turn_no}: {chars} caratteri, ~{tokens} token")

    lines.extend(["", "## Stat agente per turno", ""])
    for turn_no, run_stats in enumerate(agent_stats, start=1):
        lines.append(
            f"- Turno {turn_no}: {run_stats['turns']} passaggi agente, {run_stats['prompt_tokens']} token input, "
            f"{run_stats['completion_tokens']} token output, {run_stats['elapsed']:.2f}s"
        )

    lines.extend(["", "## Dialogo", ""])
    for speaker, text in turns:
        lines.append(f"**{speaker}:** {text}")
        lines.append("")

    content = "\n".join(lines).strip() + "\n"
    relative_path = wiki.save_conversation(npc_name, player_name, content)
    filename = relative_path.split("/", 1)[-1]
    log(f"[save] Transcript saved: {relative_path}")

    wiki.write_page(wiki.command_reference_page_title(), command_reference_page())
    log("[save] Writing LLM conversation summary")
    wiki.write_page(
        wiki.conversation_summary_page_title(filename),
        summarize_dialogue(turns, npc_name, player_name),
    )
    log("[save] Writing SL commands page")
    wiki.write_page(
        wiki.conversation_commands_page_title(filename),
        commands_page_content(filename, npc_name, player_name, turns),
    )

    dialogue_turns = [(s, t) for s, t in turns if s in {player_name, npc_name}]
    log(f"[profile] Launching async profile update for {player_name}")
    profile_thread = update_player_profile_async(player_name, npc_name, dialogue_turns, profile)

    total_elapsed = sum(run_stats["elapsed"] for run_stats in agent_stats)
    total_agent_turns = sum(run_stats["turns"] for run_stats in agent_stats)
    total_prompt_tokens = sum(run_stats["prompt_tokens"] for run_stats in agent_stats)
    total_completion_tokens = sum(run_stats["completion_tokens"] for run_stats in agent_stats)

    print("=== SYSTEM PROMPT STATS ===")
    print(f"Base system prompt chars: {len(system_prompt)}")
    print(f"Base system prompt tokens: ~{estimate_tokens(system_prompt)}")
    print()
    print("=== TURN PROMPT STATS ===")
    for turn_no, chars, tokens in stats:
        print(f"Turn {turn_no}: {chars} chars, ~{tokens} tokens")
    print()
    print("=== AGENT STATS ===")
    print(f"Agent tool set size: {len(tools)}")
    print(f"Total agent passes: {total_agent_turns}")
    print(f"Total prompt tokens: {total_prompt_tokens}")
    print(f"Total completion tokens: {total_completion_tokens}")
    print(f"Total elapsed seconds: {total_elapsed:.2f}")
    print()
    print("=== SAVED CONVERSATION ===")
    print(relative_path)

    profile_thread.join(timeout=15)
    if profile_thread.is_alive():
        log("[profile] WARNING: profile update still running after 15s, giving up")


if __name__ == "__main__":
    main()
