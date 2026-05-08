import os
import json
import time
from dotenv import load_dotenv
from openai import OpenAI

try:
    from rich.console import Console
    from rich.status import Status
    _console = Console(stderr=True)
    _rich = True
except ImportError:
    _console = None
    _rich = False

load_dotenv()

DEFAULT_PROVIDER = os.environ.get("LLM_PROVIDER", "deepseek").strip().lower()
DEFAULT_SYSTEM = "You are a helpful assistant."

# DeepSeek V4-Flash pricing (USD per token)
_DEEPSEEK_PRICE_INPUT = 0.14 / 1_000_000
_DEEPSEEK_PRICE_CACHED = 0.028 / 1_000_000
_DEEPSEEK_PRICE_OUTPUT = 0.28 / 1_000_000

# Per-model pricing for OpenRouter (USD per token)
_OPENROUTER_PRICING: dict[str, dict[str, float]] = {
    "google/gemini-3-flash-preview": {
        "input":  0.50 / 1_000_000,
        "output": 3.00 / 1_000_000,
    },
    "google/gemini-2.0-flash-001": {
        "input":  0.10 / 1_000_000,
        "output": 0.40 / 1_000_000,
    },
    "google/gemini-2.5-flash": {
        "input":  0.30 / 1_000_000,
        "output": 2.50 / 1_000_000,
    },
}


def _provider_config(provider: str | None = None) -> dict:
    selected = (provider or DEFAULT_PROVIDER or "deepseek").strip().lower()
    if selected == "openrouter":
        return {
            "provider": "openrouter",
            "api_key": os.environ.get("OPENROUTER_API_KEY", ""),
            "base_url": "https://openrouter.ai/api/v1",
            "default_model": os.environ.get("OPENROUTER_DEFAULT_MODEL", "openai/gpt-4.1-mini"),
            "fast_model": os.environ.get("OPENROUTER_FAST_MODEL", os.environ.get("OPENROUTER_DEFAULT_MODEL", "openai/gpt-4.1-mini")),
            "site_url": os.environ.get("OPENROUTER_APP_URL", "http://localhost"),
            "app_title": os.environ.get("OPENROUTER_APP_TITLE", "Nexus2"),
        }
    return {
        "provider": "deepseek",
        "api_key": os.environ.get("DEEPSEEK_API_KEY", ""),
        "base_url": "https://api.deepseek.com",
        "default_model": os.environ.get("DEEPSEEK_DEFAULT_MODEL", "deepseek-v4-flash"),
        "site_url": None,
        "app_title": None,
    }


def _build_client(provider: str | None = None) -> OpenAI:
    config = _provider_config(provider)
    if not config["api_key"]:
        env_var = "OPENROUTER_API_KEY" if config["provider"] == "openrouter" else "DEEPSEEK_API_KEY"
        raise RuntimeError(f"Missing {env_var} for provider {config['provider']}")
    default_headers = None
    if config["provider"] == "openrouter":
        default_headers = {
            "HTTP-Referer": config["site_url"],
            "X-Title": config["app_title"],
        }
    return OpenAI(
        api_key=config["api_key"],
        base_url=config["base_url"],
        default_headers=default_headers,
    )


DEFAULT_MODEL = _provider_config()["default_model"]
FAST_MODEL = _provider_config().get("fast_model", DEFAULT_MODEL)
_client = _build_client()


def _compute_cost(provider: str, prompt_tokens: int, completion_tokens: int, cached_tokens: int = 0, model: str = "") -> float | None:
    if provider == "deepseek":
        return (
            (prompt_tokens - cached_tokens) * _DEEPSEEK_PRICE_INPUT
            + cached_tokens * _DEEPSEEK_PRICE_CACHED
            + completion_tokens * _DEEPSEEK_PRICE_OUTPUT
        )
    if provider == "openrouter":
        pricing = _OPENROUTER_PRICING.get(model)
        if pricing:
            return prompt_tokens * pricing["input"] + completion_tokens * pricing["output"]
    return None


_TOOL_STYLES = {
    "read_page":    ("cyan",   ""),
    "write_page":   ("green",  ""),
    "list_pages":   ("blue",   ""),
    "search_pages": ("yellow", ""),
}


def _log_tool(name: str, args: dict, result: str) -> None:
    if not _rich:
        print(f"  [{name}] {args} → {result[:80]}")
        return
    color, icon = _TOOL_STYLES.get(name, ("white", ""))
    arg_str = ", ".join(f"{k}={repr(v)[:40]}" for k, v in args.items())
    snippet = result.replace("\n", " ")[:72]
    _console.print(f"  [{color}]{icon} {name}[/{color}]({arg_str}) [dim]→ {snippet}[/dim]")


def chat(prompt: str, model: str = DEFAULT_MODEL, system: str = DEFAULT_SYSTEM, response_format: dict | None = None, timeout: float = 30.0) -> str:
    provider = DEFAULT_PROVIDER
    client = _build_client(provider)
    extra = {"response_format": response_format} if response_format else {}
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        timeout=timeout,
        **extra,
    )
    return response.choices[0].message.content


def chat_fast(prompt: str, system: str = DEFAULT_SYSTEM, response_format: dict | None = None, timeout: float = 15.0) -> str:
    """Fast chat using the secondary fast model (e.g. gemini-2.0-flash)."""
    return chat(prompt, model=FAST_MODEL, system=system, response_format=response_format, timeout=timeout)


def agent(
    prompt: str,
    tools: list,
    dispatch: dict,
    model: str = DEFAULT_MODEL,
    system: str = DEFAULT_SYSTEM,
    label: str = "Thinking",
    on_tool=None,
    response_format: dict | None = None,
    timeout: float = 90.0,
) -> tuple[str, dict]:
    """Run a tool-calling agent loop until the model stops calling tools.

    Returns (content, stats) where stats has elapsed, turns, token counts, cost_usd.
    """
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": prompt},
    ]
    provider = DEFAULT_PROVIDER
    client = _build_client(provider)
    turn = 0
    malformed_retries = 0
    t0 = time.time()
    total_prompt = total_completion = total_cached = 0

    while True:
        status_text = f"[bold]{label}[/bold] (turn {turn + 1})…" if _rich else f"{label}…"
        extra = {"response_format": response_format} if response_format else {}
        try:
            if _rich:
                with _console.status(status_text, spinner="dots"):
                    response = client.chat.completions.create(
                        model=model,
                        messages=messages,
                        tools=tools,
                        tool_choice="auto",
                        timeout=timeout,
                        **extra,
                    )
            else:
                print(status_text)
                response = client.chat.completions.create(
                    model=model,
                    messages=messages,
                    tools=tools,
                    tool_choice="auto",
                    timeout=timeout,
                    **extra,
                )
        except Exception as e:
            elapsed = time.time() - t0
            if _rich:
                _console.print(f"  [red]{label} error after {elapsed:.1f}s: {e}[/red]")
            stats = {
                "elapsed": elapsed, "turns": turn, "provider": provider, "model": model,
                "prompt_tokens": total_prompt, "completion_tokens": total_completion,
                "cost_usd": _compute_cost(provider, total_prompt, total_completion, total_cached, model),
                "error": str(e),
            }
            return "", stats

        u = getattr(response, "usage", None)
        if u is not None:
            total_prompt += getattr(u, "prompt_tokens", 0) or 0
            total_completion += getattr(u, "completion_tokens", 0) or 0
            details = getattr(u, "prompt_tokens_details", None)
            total_cached += getattr(details, "cached_tokens", 0) or 0

        choices = getattr(response, "choices", None) or []
        msg = getattr(choices[0], "message", None) if choices else None
        if msg is None:
            malformed_retries += 1
            if malformed_retries <= 2:
                time.sleep(0.5)
                continue
            elapsed = time.time() - t0
            stats = {
                "elapsed": elapsed,
                "turns": turn,
                "provider": provider,
                "model": model,
                "prompt_tokens": total_prompt,
                "completion_tokens": total_completion,
                "cost_usd": _compute_cost(provider, total_prompt, total_completion, total_cached, model),
                "error": "Malformed response: missing choices/message",
            }
            return "", stats

        malformed_retries = 0
        turn += 1

        if not msg.tool_calls:
            elapsed = time.time() - t0
            stats = {
                "elapsed": elapsed,
                "turns": turn,
                "provider": provider,
                "model": model,
                "prompt_tokens": total_prompt,
                "completion_tokens": total_completion,
                "cost_usd": _compute_cost(provider, total_prompt, total_completion, total_cached, model),
            }
            if _rich:
                cost_display = f"[green]${stats['cost_usd']:.4f}[/green]" if stats["cost_usd"] is not None else "[green]cost n/a[/green]"
                _console.print(
                    f"  [dim]{label} done — {turn} turn{'s' if turn != 1 else ''} · "
                    f"{elapsed:.1f}s · {cost_display} · "
                    f"{total_prompt:,} in / {total_completion:,} out tok[/dim]"
                )
            return msg.content, stats

        messages.append(msg.model_dump(exclude_unset=True))

        for tc in msg.tool_calls:
            args = json.loads(tc.function.arguments)
            result = dispatch[tc.function.name](args)
            _log_tool(tc.function.name, args, str(result))
            if on_tool:
                on_tool(tc.function.name, args, str(result))
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": result,
            })


if __name__ == "__main__":
    print(chat("Say hello in one sentence."))
