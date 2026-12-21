"""Find current Token Factory chat endpoints and estimate pilot spend without inference."""

import argparse
import http.client
import json
import os
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

CATALOG = "tokenfactory.nebius.com"
API = "api.tokenfactory.nebius.com"


def get(host, path, key=None):
    conn = http.client.HTTPSConnection(host, timeout=25)
    try:
        headers = {"Authorization": "Bearer " + key} if key else {}
        conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        if response.status != 200:
            raise SystemExit(
                f"{host}{path} returned HTTP {response.status}. Check access or retry later."
            )
        return json.loads(response.read(), parse_float=Decimal)
    finally:
        conn.close()


def candidates(catalog, vision, allowed):
    if not isinstance(catalog, list):
        raise TypeError()
    rows = {}
    for base in catalog:
        if base["status"] != "active":
            continue
        for item in base["flavors"]:
            model = item["model_id"]
            if item.get("deprecated") or (allowed is not None and model not in allowed):
                continue
            kind = item.get("model_type") or base["type"]
            if kind not in {"text2text", "image2text"}:
                continue
            if (
                vision
                and kind != "image2text"
                and "image" not in (item.get("use_cases") or [])
            ):
                continue
            rows[model] = (
                item.get("input_price_per_million_tokens"),
                item.get("output_price_per_million_tokens"),
            )
    if not rows:
        raise SystemExit(
            "No eligible endpoints found. Check the live catalog and your project's access."
        )
    return rows


def estimate(prices, cases, inputs, cap):
    if None in prices:
        return None
    return (Decimal(prices[0]) * inputs + Decimal(prices[1]) * cap) * cases / 1_000_000


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument(
        "--vision", action="store_true", help="Filter for advertised image input"
    )
    cli.add_argument(
        "--account", action="store_true", help="Also check access with environment key"
    )
    cli.add_argument(
        "--model", action="append", help="Exact endpoint ID. Repeat to compare."
    )
    cli.add_argument(
        "--cases", type=int, help="Planned calls per endpoint before retries"
    )
    cli.add_argument(
        "--input-tokens",
        type=int,
        help="Assumed average input tokens, including images",
    )
    cli.add_argument(
        "--max-tokens", type=int, help="Completion limit per call, including reasoning"
    )
    cli.add_argument(
        "--save-prices", type=Path, help="New JSON file in private/ for --prices"
    )
    args = cli.parse_args()
    params = [args.cases, args.input_tokens, args.max_tokens]
    pricing = any(v is not None for v in params)
    if pricing and (not args.model or any(v is None or v <= 0 for v in params)):
        cli.error(
            "For an estimate supply --model and positive --cases, --input-tokens and --max-tokens."
        )
    if args.model and len(set(args.model)) != len(args.model):
        cli.error("Remove repeated endpoint IDs.")
    allowed = None
    if args.account:
        key = os.getenv("NEBIUS_API_KEY", "").strip()
        if not key:
            cli.error(
                "NEBIUS_API_KEY is unavailable to this process. Omit --account for a public listing."
            )
        allowed = {row["id"] for row in get(API, "/v1/models", key)["data"]}
    # Only the official account endpoint receives credentials. No redirects, no inference.
    rows = candidates(get(CATALOG, "/api/public/models_info"), args.vision, allowed)
    models = args.model or sorted(rows)
    missing = set(models) - set(rows)
    if missing:
        raise SystemExit(
            "Not in this filtered catalog. Verify availability: "
            + ", ".join(sorted(missing))
        )
    if args.save_prices:
        target = args.save_prices.resolve()
        root = Path(__file__).resolve().parent
        if target.suffix != ".json" or not target.is_relative_to(root / "private"):
            cli.error("Choose a new JSON file inside private/")
        if any(None in rows[m] for m in models):
            cli.error("Missing price for one or more models. Narrow the selection.")
        rates = {
            m: {"input": float(rows[m][0]), "output": float(rows[m][1])} for m in models
        }
        target.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
        try:
            with target.open("x", encoding="utf-8") as f:
                json.dump(rates, f, indent=2)
                f.write("\n")
        except FileExistsError:
            cli.error("Choose a new price filename to preserve your earlier estimate")
        print("Saved list prices to", args.save_prices)
    source = "Account + public catalog" if args.account else "Public catalog only"
    print(source, datetime.now(UTC).isoformat(timespec="seconds"))
    print(
        "Endpoint ID\tInput USD/1M\tOutput USD/1M" + ("\tEst. USD" if pricing else "")
    )
    costs = []
    for model in models:
        rates = rows[model]
        fields = [model, *("unknown" if v is None else str(v) for v in rates)]
        if pricing:
            value = estimate(rates, *params)
            costs.append(value)
            fields.append("unknown" if value is None else f"{value:.6f}")
        print("\t".join(fields))
    if pricing:
        total = "unknown" if None in costs else f"USD {sum(costs):.6f}"
        print(
            f"{len(models) * args.cases} calls, estimated total {total} at {args.input_tokens} input "
            f"and {args.max_tokens} output tokens per call. Excludes retries and discounts. "
            "Actual token counts and charges can vary."
        )


if __name__ == "__main__":
    try:
        main()
    except (OSError, http.client.HTTPException) as exc:
        raise SystemExit(
            f"Catalog unavailable ({type(exc).__name__}). No inference attempted."
        ) from None
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError):
        raise SystemExit(
            "Unexpected catalog format. Check models and prices in Token Factory."
        ) from None
