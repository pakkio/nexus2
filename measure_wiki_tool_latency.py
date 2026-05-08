import statistics

import llm
import wiki


SYSTEM = "You answer briefly in Italian using wiki tools when needed."

PROMPTS = [
    "Chi e' Cassian? Rispondi in 2 frasi.",
    "Che cos'e' il Velo in Eldoria? Rispondi in 2 frasi.",
    "Chi e' Jorin e cosa offre? Rispondi in 2 frasi.",
    "Riassumi il ruolo di Theron in 2 frasi.",
    "Qual e' la differenza tra Player Profile e Player Inventory di Claudio? Rispondi in 2 frasi.",
]


def tools() -> list[dict]:
    allowed = {"read_page", "list_pages", "search_pages", "list_conversations", "read_conversation"}
    return [tool for tool in wiki.TOOLS if tool["function"]["name"] in allowed]


def dispatch() -> dict:
    allowed = {"read_page", "list_pages", "search_pages", "list_conversations", "read_conversation"}
    return {name: func for name, func in wiki.DISPATCH.items() if name in allowed}


def main() -> None:
    results = []
    for idx, prompt in enumerate(PROMPTS, start=1):
        reply, stats = llm.agent(
            prompt,
            tools=tools(),
            dispatch=dispatch(),
            system=SYSTEM,
            label=f"Latency test {idx}",
        )
        results.append({
            "prompt": prompt,
            "reply": reply,
            "elapsed": stats["elapsed"],
            "turns": stats["turns"],
            "prompt_tokens": stats["prompt_tokens"],
            "completion_tokens": stats["completion_tokens"],
            "provider": stats.get("provider"),
            "model": stats.get("model"),
        })

    elapsed_values = [item["elapsed"] for item in results]
    print(f"provider={results[0]['provider']}")
    print(f"model={results[0]['model']}")
    print(f"runs={len(results)}")
    print(f"avg_elapsed={statistics.mean(elapsed_values):.3f}")
    print(f"median_elapsed={statistics.median(elapsed_values):.3f}")
    print(f"min_elapsed={min(elapsed_values):.3f}")
    print(f"max_elapsed={max(elapsed_values):.3f}")
    for idx, item in enumerate(results, start=1):
        print(
            "RUN "
            f"{idx}|elapsed={item['elapsed']:.3f}|turns={item['turns']}|"
            f"prompt_tokens={item['prompt_tokens']}|completion_tokens={item['completion_tokens']}|"
            f"prompt={item['prompt']}|reply={item['reply'][:160].replace(chr(10), ' ')}"
        )


if __name__ == "__main__":
    main()
