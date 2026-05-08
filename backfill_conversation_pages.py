import re

import wiki
from generate_conversation import command_reference_page, commands_page_content, summarize_dialogue


def parse_turns(content: str) -> list[tuple[str, str]]:
    turns = []
    in_dialogue = False
    for line in content.splitlines():
        if line.strip() == "## Dialogo":
            in_dialogue = True
            continue
        if not in_dialogue:
            continue
        match = re.match(r"^\*\*(.+?):\*\*\s*(.*)$", line.strip())
        if match:
            turns.append((match.group(1), match.group(2)))
    return turns


def main() -> None:
    wiki.write_page(wiki.command_reference_page_title(), command_reference_page())
    count = 0
    for filename in wiki.list_conversations():
        meta = wiki.conversation_metadata(filename)
        if not meta:
            continue
        content = wiki.read_conversation(filename)
        turns = parse_turns(content)
        wiki.write_page(
            wiki.conversation_summary_page_title(filename),
            summarize_dialogue(turns, meta["npc"], meta["player"]),
        )
        wiki.write_page(
            wiki.conversation_commands_page_title(filename),
            commands_page_content(filename, meta["npc"], meta["player"], turns),
        )
        count += 1
    print(f"Backfilled {count} conversations")


if __name__ == "__main__":
    main()
