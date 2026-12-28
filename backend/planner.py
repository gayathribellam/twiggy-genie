"""Gemini interprets meal requests. Only server code can mutate a cart or place orders."""

import asyncio
import json
import os
from asyncio import timeout
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

load_dotenv(Path(__file__).resolve().parents[1] / ".env", interpolate=False)
MODEL = "gemini-3.5-flash-lite"
ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"


def enabled():
    return os.getenv("GENIE_OFFLINE") != "1" and bool(
        os.getenv("GEMINI_API_KEY", "").strip()
    )


class Meal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["search", "clarify", "swap", "set_quantity", "track"]
    query: str = Field(
        "",
        max_length=90,
        description="English dish keywords only, singular. No preferences, venue names or filler.",
    )
    cuisine: str = Field("", max_length=40)
    quantity: int = Field(1, ge=1, le=99)
    max_total: int = Field(
        0, ge=0, description="Explicit rupee cap for whole order, zero if absent."
    )
    max_eta: int = Field(0, ge=0)
    min_spice: int = Field(0, ge=0, le=5)
    max_spice: int = Field(5, ge=0, le=5)
    veg: bool = False
    jain: bool = False
    exclude: list[str] = Field(
        default_factory=list,
        description="Allergens: peanut, tree_nut, gluten, dairy, soy, egg or shellfish",
    )
    question: str = Field("", max_length=160)


def payload(text, cart):
    schema = Meal.model_json_schema()
    for value in schema["properties"].values():
        value.pop("default", None)
        value.pop("title", None)
    schema.pop("additionalProperties", None)
    return {
        "model": MODEL,
        "messages": [
            {
                "role": "system",
                "content": """Interpret English or Hinglish food orders. Use the plan_meal function once.
Use search for any request containing a diet, cuisine, dish, allergen filter, price, spice preference or meal type. Such requests are actionable even with no dish name. A dietary restriction alone is enough to find recommendations.
Use clarify with one short question only for vague requests with no constraints, unsafe instructions or unsupported actions.
Never authorize payment, confirmation, cancellation or offer to bypass restrictions.
Use set_quantity or swap only for explicit edits to the single existing item. For a milder swap omit the old dish name.
Translate food to catalogue English. Only specify a cuisine if requested. Desserts and Healthy are cuisines.
Use query only for a named dish. Leave query empty for requests such as a light lunch, spicy food, dinner, desserts, dietary preferences or cuisine alone.
Map light meals to Healthy and sweets to Desserts. Never put spicy, healthy, Jain, veg, lunch or dinner in the query.
Omit unspecified filters. Do not infer allergies. Do not invent dishes or budgets.""",
            },
            {
                "role": "user",
                "content": json.dumps({"request": text, "current_items": cart}),
            },
        ],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": "plan_meal",
                    "description": "Propose a meal intent for server validation",
                    "parameters": schema,
                },
            }
        ],
        "tool_choice": "required",
    }


PLAN_TIMEOUT = 14
_client = None


@asynccontextmanager
async def connection_pool():
    """One connection pool per app lifespan, closed on shutdown."""
    global _client
    async with httpx.AsyncClient(timeout=10) as client:
        _client = client
        try:
            yield
        finally:
            _client = None


@asynccontextmanager
async def model_client():
    if _client is not None:
        yield _client
    else:
        async with httpx.AsyncClient(timeout=10) as client:
            yield client


async def plan(text, cart, emit):
    if not enabled():
        return {}
    info = {"model": MODEL, "tokens": None}
    try:
        async with timeout(PLAN_TIMEOUT), model_client() as client:
            # Retry only the read-only interpretation step. Never replay commerce tools.
            delays = (1, 3)
            for attempt in range(len(delays) + 1):
                info["attempts"] = attempt + 1
                response = await client.post(
                    ENDPOINT,
                    headers={
                        "Authorization": "Bearer "
                        + os.environ["GEMINI_API_KEY"].strip()
                    },
                    json=payload(text, cart),
                )
                if response.status_code not in (502, 503, 504) or attempt == len(
                    delays
                ):
                    break
                info.setdefault("retry_statuses", []).append(response.status_code)
                await asyncio.sleep(delays[attempt])
        response.raise_for_status()
        data = response.json()
        info["tokens"] = data.get("usage", {}).get("total_tokens")
        calls = data["choices"][0]["message"]["tool_calls"]
        if len(calls) != 1 or calls[0]["function"]["name"] != "plan_meal":
            raise ValueError("unexpected tool")
        result = Meal.model_validate_json(calls[0]["function"]["arguments"])
        if (
            result.action == "set_quantity"
            and "quantity" not in result.model_fields_set
        ):
            raise ValueError("missing quantity")
        await emit(dict(**info, status="ok"))
        return result.model_dump()
    except (TimeoutError, httpx.TimeoutException):
        await emit(dict(**info, status="timeout"))
        return {"action": "error"}
    except (
        httpx.HTTPError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
    ) as exc:
        status = (
            str(exc.response.status_code)
            if isinstance(exc, httpx.HTTPStatusError)
            else "unavailable"
        )
        await emit(dict(**info, status=status))
        return {"action": "error"}
