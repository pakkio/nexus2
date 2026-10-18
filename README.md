# nexus2

AI-powered text RPG engine set in the fantasy world of Eldoria, designed to run NPCs inside a Second Life / OpenSim region. Successor of [nexus](https://github.com/pakkio/nexus).

- **Persistent wiki**: flat markdown files the NPCs read and write through LLM tool calling (`wiki.py`, `wiki/`)
- **NPC agents**: LLM-driven personalities defined in `NPCs/*.json` (`generate_conversation.py`, `llm.py`)
- **Player psychological profile** tracked across sessions
- **HTTP control panel** on port 6001 (`main.py`, stdlib `ThreadingHTTPServer`), wiki graph via vis.js

LLM backend: DeepSeek V4-Flash by default or OpenRouter (OpenAI-compatible SDK). Config in `.env`.

```bash
pip install openai python-dotenv rich
python main.py
```
See [TECHNICAL.md](TECHNICAL.md) for the full architecture.
