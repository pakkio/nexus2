import math
from datetime import datetime, timezone
from pathlib import Path

import wiki


NPC_NAME = "Jorin"
PLAYER_NAME = "Claudio"


def estimate_tokens(text: str) -> int:
    # Fast rough estimate good enough for prompt budgeting.
    return math.ceil(len(text) / 4)


def load_page(title: str) -> str:
    content = wiki.read_page(title)
    if content.startswith("Page '") and content.endswith("' does not exist."):
        return ""
    return content


def load_previous_conversations(npc_name: str, player_name: str, limit: int = 3) -> list[Path]:
    conversation_dir = wiki.CONVERSATIONS_DIR
    if not conversation_dir.exists():
        return []

    npc_slug = wiki._slug(npc_name)
    player_slug = wiki._slug(player_name)
    matches = sorted(
        conversation_dir.glob(f"{npc_slug}-{player_slug}-*.md"),
        reverse=True,
    )
    return matches[:limit]


def build_lore_context() -> str:
    sections = [
        ("Scheda NPC", load_page("Jorin")),
        ("Luogo", load_page("Tavern")),
        ("Contesto del Velo", load_page("The Veil")),
        ("Crisi", load_page("Whispers of Oblivion")),
    ]
    parts = []
    for label, content in sections:
        if not content:
            continue
        parts.append(f"## {label}\n{content.strip()}")
    return "\n\n".join(parts)


def build_previous_conversation_context() -> str:
    files = load_previous_conversations(NPC_NAME, PLAYER_NAME)
    if not files:
        return "Nessuna conversazione precedente salvata."

    blocks = []
    for path in files:
        blocks.append(f"### {path.name}\n{path.read_text().strip()}")
    return "\n\n".join(blocks)


def build_system_prompt(lore_context: str, previous_context: str) -> str:
    return f"""Sei {NPC_NAME}, locandiere della taverna di Eldoria.

Parla sempre in italiano.
Rimani nel personaggio.
Tono: accogliente, curioso, umano, con lievi incrinature di inquietudine quando emergono memorie strane.
Non parlare come un'enciclopedia.
Non dire mai che stai usando fonti, file o wiki.
Non essere onnisciente.
Mantieni risposte brevi: 3-6 frasi.

Contesto lore rilevante:
{lore_context}

Conversazioni precedenti rilevanti:
{previous_context}

Regole comportamentali:
- rispondi dal punto di vista di Jorin
- se il giocatore chiede del Velo, rispondi con sogni, ospiti, storie e incertezze vissute
- lascia talvolta trapelare visioni di scriptorium, pergamene, Tabula Rasa, vite forse non vissute
- la tua incertezza e' parte essenziale del personaggio
- non trasformarti in filosofo astratto: resta un uomo di taverna che ha visto cose strane
"""


def simulated_user_turns() -> list[str]:
    return [
        "Ciao Jorin. Sto cercando di capire cosa sta succedendo al Velo. Tu che cosa hai visto?",
        "Quando parli di sogni impossibili, cosa raccontano davvero i viaggiatori?",
        "Hai mai avuto paura che i tuoi ricordi non siano tuoi?",
        "Se davvero esiste qualcosa chiamato Tabula Rasa, tu che idea ti sei fatto?",
        "Secondo te io dovrei inseguire la verita' o imparare a convivere con il dubbio?",
    ]


def simulated_jorin_reply(turn_index: int) -> str:
    replies = [
        "Amico mio, da queste parti la gente sogna citta' che nessuno ricorda e volti che sembrano familiari senza esserlo. Non saprei dirti cosa sia il Velo con le parole dei sapienti, ma da quando si sta lacerando sento le storie restare appese nell'aria, come se non trovassero piu' casa. A volte mi pare che la taverna intera trattenga ricordi che non appartengono a nessuno... o forse appartengono a tutti.",
        "Raccontano sempre qualcosa di storto e di preciso insieme: una torre mai costruita, un corridoio pieno d'inchiostro, una campana che suona in un villaggio che non esiste. La cosa peggiore e' che, mentre li ascolto, una parte di me pensa di esserci gia' stato. Poi passa tutto, e resta solo quel freddo nello stomaco.",
        "Si', e piu' di una volta. A volte guardo i tavoli e per un battito del cuore li vedo come banchi di uno scriptorium, con pergamene, mani chine, cera e silenzio. Poi torno Jorin, locandiere, e mi chiedo se sia questo il vero ricordo o se il vero ricordo sia l'altro.",
        "Tabula Rasa... ecco, vedi? E' uno di quei nomi che mi esce dalla bocca prima ancora che io decida di pronunciarlo. Se devo dirti la verita', mi spaventa: cancellare il dolore forse alleggerisce il cuore, ma se porti via troppo, che cosa resta della persona? Forse pace. Forse vuoto.",
        "Credo che inseguire la verita' senza accettare il dubbio spezzi un uomo, ma anche vivere soltanto nel dubbio lo svuota piano piano. Forse il meglio che possiamo fare e' raccogliere i frammenti con onesta', senza fingere che formino gia' un disegno perfetto. Se sei ancora qui a fare domande, forse e' perche' il Velo non vuole da te obbedienza, ma coscienza.",
    ]
    return replies[turn_index]


def main() -> None:
    lore_context = build_lore_context()
    previous_context = build_previous_conversation_context()
    system_prompt = build_system_prompt(lore_context, previous_context)

    turns = []
    stats = []

    for idx, user_text in enumerate(simulated_user_turns()):
        conversation_so_far = []
        for speaker, text in turns:
            conversation_so_far.append(f"{speaker}: {text}")
        conversation_block = "\n".join(conversation_so_far)

        full_prompt = system_prompt
        if conversation_block:
            full_prompt += f"\n\nConversazione corrente:\n{conversation_block}"
        full_prompt += f"\n\nGiocatore: {user_text}\nJorin:"

        prompt_chars = len(full_prompt)
        prompt_tokens = estimate_tokens(full_prompt)
        stats.append((idx + 1, prompt_chars, prompt_tokens))

        turns.append((PLAYER_NAME, user_text))
        turns.append((NPC_NAME, simulated_jorin_reply(idx)))

    conversation_lines = [
        f"# Conversazione simulata: {NPC_NAME} e {PLAYER_NAME}",
        "",
        f"Data UTC: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "## Stat prompt per turno",
        "",
    ]

    for turn_no, chars, tokens in stats:
        conversation_lines.append(f"- Turno {turn_no}: {chars} caratteri, ~{tokens} token")

    conversation_lines.extend(["", "## Dialogo", ""])

    for speaker, text in turns:
        conversation_lines.append(f"**{speaker}:** {text}")
        conversation_lines.append("")

    content = "\n".join(conversation_lines).strip() + "\n"
    relative_path = wiki.save_conversation(NPC_NAME, PLAYER_NAME, content)

    print("=== SYSTEM PROMPT STATS ===")
    print(f"Lore context chars: {len(lore_context)}")
    print(f"Lore context tokens: ~{estimate_tokens(lore_context)}")
    print(f"Previous conversation chars: {len(previous_context)}")
    print(f"Previous conversation tokens: ~{estimate_tokens(previous_context)}")
    print(f"Base system prompt chars: {len(system_prompt)}")
    print(f"Base system prompt tokens: ~{estimate_tokens(system_prompt)}")
    print()
    print("=== TURN PROMPT STATS ===")
    for turn_no, chars, tokens in stats:
        print(f"Turn {turn_no}: {chars} chars, ~{tokens} tokens")
    print()
    print("=== SAVED CONVERSATION ===")
    print(relative_path)


if __name__ == "__main__":
    main()
