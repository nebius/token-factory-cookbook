# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "openai>=2.48.0,<3",
# ]
# ///
"""Measure prompt caching on Nebius Token Factory.

For every model in NEBIUS_MODEL (comma separated), phase 1 sends one warm-up call
and then several questions that share a long prefix, printing cached tokens, latency
and list-price cost per call, and phase 2 shows what a timestamp in the system prompt
does to the cache. Then a comparison table lines the models up, and phase 3 prints
the cached-input discount of every model in the public catalog.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from dataclasses import dataclass

DEFAULT_BASE_URL = "https://api.tokenfactory.nebius.com/v1"
DEFAULT_MODELS = "moonshotai/Kimi-K3.1-Pro,zai-org/GLM-5.3-Flash,deepseek-ai/DeepSeek-V4.1-Flash-1017"
DEFAULT_CATALOG_URL = "https://tokenfactory.nebius.com/api/public/models_info"
# The catalog answers 403 to urllib's default "Python-urllib/x.y" user agent.
USER_AGENT = "token-factory-cookbook/prompt-caching"
SENTENCE = (
    "The Northwind parts catalog lists item {i} with its unit price, warehouse shelf, "
    "supplier code, reorder point and preferred shipping lane. "
)


class CatalogError(Exception):
    """The public model catalog could not be read."""


@dataclass
class CallResult:
    prompt_tokens: int
    cached_tokens: int
    completion_tokens: int
    seconds: float
    answer: str

    @property
    def hit(self) -> bool:
        return self.cached_tokens > 0


@dataclass
class Prices:
    """USD per 1M tokens."""

    input: float
    cached: float
    output: float


@dataclass
class Summary:
    calls: int
    hits: int
    cached_tokens: int
    cost_usd: float
    uncached_cost_usd: float


def build_document(paragraphs: int) -> str:
    """A deterministic document: same input, same bytes, every run."""
    return "\n".join(f"Paragraph {i}: " + SENTENCE.format(i=i) * 3 for i in range(paragraphs))


def system_prompt(document: str, salt: str = "") -> str:
    """The static prefix. A salt in front of it makes every call a fresh prefix."""
    header = f"Run: {salt}\n" if salt else ""
    return header + "You answer briefly from the document.\n\nDOCUMENT:\n" + document


def questions(n: int, paragraphs: int) -> list[str]:
    """n questions spread across the document; the first one is the warm-up question."""
    return [f"What is paragraph {i * paragraphs // n} about?" for i in range(n)]


def parse_catalog(data: list[dict]) -> list[dict]:
    """One row per live flavor that has a cached price."""
    rows = []
    for model in data:
        for flavor in model.get("flavors", []):
            cached = flavor.get("input_cached_price_per_million_tokens")
            if flavor.get("deprecated") or cached is None:
                continue
            rows.append(
                {
                    "model_id": flavor["model_id"],
                    "input": float(flavor["input_price_per_million_tokens"]),
                    "cached": float(cached),
                    "output": float(flavor["output_price_per_million_tokens"]),
                }
            )
    return rows


def fetch_catalog(url: str, timeout: float = 10) -> list[dict]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.load(response)
    except (OSError, ValueError) as exc:
        raise CatalogError(f"could not read {url}: {exc}") from exc
    return parse_catalog(data)


def price_of(catalog: list[dict], model: str) -> Prices:
    for row in catalog:
        if row["model_id"] == model:
            return Prices(row["input"], row["cached"], row["output"])
    raise KeyError(model)


def prices_from_env(env: dict) -> Prices | None:
    keys = ("NEBIUS_INPUT_PRICE", "NEBIUS_CACHED_PRICE", "NEBIUS_OUTPUT_PRICE")
    if not all(key in env for key in keys):
        return None
    return Prices(*(float(env[key]) for key in keys))


def cost(result: CallResult, prices: Prices) -> float:
    uncached = result.prompt_tokens - result.cached_tokens
    total = uncached * prices.input + result.cached_tokens * prices.cached + result.completion_tokens * prices.output
    return total / 1_000_000


def uncached_cost(result: CallResult, prices: Prices) -> float:
    total = result.prompt_tokens * prices.input + result.completion_tokens * prices.output
    return total / 1_000_000


def summarize(results: list[CallResult], prices: Prices) -> Summary:
    return Summary(
        calls=len(results),
        hits=sum(1 for r in results if r.hit),
        cached_tokens=sum(r.cached_tokens for r in results),
        cost_usd=sum(cost(r, prices) for r in results),
        uncached_cost_usd=sum(uncached_cost(r, prices) for r in results),
    )


def break_the_cache(system: str, now: str) -> str:
    """Put something that changes every call in front of the static prefix."""
    return f"Current time: {now}\n" + system


def discount_table(catalog: list[dict]) -> list[tuple[str, float, float, int]]:
    rows = []
    for row in catalog:
        discount = 0 if row["input"] == 0 else round(100 * (1 - row["cached"] / row["input"]))
        rows.append((row["model_id"], row["input"], row["cached"], discount))
    return sorted(rows, key=lambda r: (-r[3], r[0]))


def ask(client, model: str, system: str, question: str, max_tokens: int = 40) -> CallResult:
    """One chat call. Cached tokens come from usage.prompt_tokens_details.cached_tokens."""
    started = time.perf_counter()
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": question}],
        max_tokens=max_tokens,
    )
    seconds = time.perf_counter() - started
    usage = response.usage
    details = getattr(usage, "prompt_tokens_details", None)
    cached = getattr(details, "cached_tokens", None) or 0
    return CallResult(
        prompt_tokens=usage.prompt_tokens,
        cached_tokens=cached,
        completion_tokens=usage.completion_tokens,
        seconds=seconds,
        answer=response.choices[0].message.content or "",
    )


def _call_line(index: int, result: CallResult, prices: Prices) -> str:
    verdict = "hit " if result.hit else "miss"
    line = (
        f"call {index:<2} prompt={result.prompt_tokens:<6} cached={result.cached_tokens:<6} "
        f"{verdict}  {result.seconds:4.1f}s  ${cost(result, prices):.6f}"
    )
    return line + "  (warm-up)" if index == 0 else line


def _saved_pct(summary: Summary) -> int:
    if summary.uncached_cost_usd == 0:
        return 0
    return round(100 * (1 - summary.cost_usd / summary.uncached_cost_usd))


def measure_model(client, model: str, prices: Prices, source: str, system: str, asks: list[str], now: str) -> Summary | None:
    """Phases 1 and 2 for one model. Prints the per-call lines; returns None after an API error."""
    print(f"model: {model}  prices: in=${prices.input:g} cached=${prices.cached:g} out=${prices.output:g} per 1M ({source})")
    results = []
    for index, question in enumerate([asks[0], *asks]):
        try:
            result = ask(client, model, system, question)
        except Exception as exc:
            print(f"error: {type(exc).__name__}: {exc}")
            return None
        results.append(result)
        print(_call_line(index, result, prices))

    summary = summarize(results, prices)
    print(
        f"summary: {summary.calls} calls, {summary.hits} hits, {summary.cached_tokens} cached tokens, "
        f"${summary.cost_usd:.4f} total vs ${summary.uncached_cost_usd:.4f} uncached, {_saved_pct(summary)}% saved"
    )

    try:
        broken = ask(client, model, break_the_cache(system, now), asks[0])
    except Exception as exc:
        print(f"error: {type(exc).__name__}: {exc}")
        return None
    verdict = "hit" if broken.hit else "miss"
    print(
        f"anti-pattern: timestamp in system prompt -> prompt={broken.prompt_tokens} "
        f"cached={broken.cached_tokens} {verdict} {broken.seconds:.1f}s"
    )
    return summary


def main(argv=None, client=None, catalog=None, now=None, env=None) -> int:
    env = os.environ if env is None else env
    now = now or time.strftime("%Y-%m-%d %H:%M:%S")
    models = [m.strip() for m in env.get("NEBIUS_MODEL", DEFAULT_MODELS).split(",") if m.strip()]
    try:
        paragraphs = int(env.get("CACHE_PARAGRAPHS", "400"))
        count = int(env.get("CACHE_QUESTIONS", "6"))
    except ValueError:
        print("error: CACHE_PARAGRAPHS and CACHE_QUESTIONS must be integers")
        return 2
    if count < 1:
        print("error: CACHE_QUESTIONS must be at least 1")
        return 2

    if catalog is None:
        try:
            catalog = fetch_catalog(env.get("CATALOG_URL", DEFAULT_CATALOG_URL))
        except CatalogError as exc:
            print(f"warning: {exc}")
            catalog = []

    override = prices_from_env(env)
    prices = {}
    for model in models:
        if override is not None:
            prices[model] = (override, "env")
            continue
        try:
            prices[model] = (price_of(catalog, model), f"catalog, {now[:10]}")
        except KeyError:
            print(
                f"error: no catalog price for {model}; set NEBIUS_INPUT_PRICE, "
                "NEBIUS_CACHED_PRICE and NEBIUS_OUTPUT_PRICE (USD per 1M tokens)"
            )
            return 2

    if client is None:
        if "NEBIUS_API_KEY" not in env:
            print("error: NEBIUS_API_KEY is not set")
            return 2
        from openai import OpenAI

        client = OpenAI(api_key=env["NEBIUS_API_KEY"], base_url=env.get("NEBIUS_BASE_URL", DEFAULT_BASE_URL))

    system = system_prompt(build_document(paragraphs), env.get("CACHE_SALT", ""))
    asks = questions(count, paragraphs)
    summaries = {}
    for model in models:
        model_prices, source = prices[model]
        summary = measure_model(client, model, model_prices, source, system, asks, now)
        if summary is None:
            return 1
        summaries[model] = summary
        print()

    if len(models) > 1:
        print("compare: hits, cached tokens and cost per model")
        for model, summary in summaries.items():
            print(
                f"  {model:<40} {summary.hits}/{summary.calls} hits  cached={summary.cached_tokens:<7} "
                f"${summary.cost_usd:.4f} vs ${summary.uncached_cost_usd:.4f}  {_saved_pct(summary):>3}% saved"
            )
        print()

    if catalog:
        print("catalog: cached input discounts (USD per 1M, read live)")
        for model_id, input_price, cached_price, discount in discount_table(catalog):
            print(f"  {model_id:<40} in={input_price:<6g} cached={cached_price:<7g} {discount:>3}%")
    else:
        print("catalog: skipped (catalog unavailable)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
