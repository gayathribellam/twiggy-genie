import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
import time
from collections import deque
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field, StrictBool, StrictInt

from backend import planner
from backend.catalogue import cart, check, cities, dishes, item, norm, restaurants, safe
from backend.storage import Database, IntegrityErrors

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"

db = Database()
host = os.getenv("RENDER_EXTERNAL_HOSTNAME")
uid = ContextVar("user")
session_key = ContextVar("session_key")
mcp = FastMCP(
    "Twiggy",
    stateless_http=True,
    json_response=True,
    streamable_http_path="/",
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[
            *([host, host + ":443"] if host else []),
            "localhost",
            "localhost:*",
            "127.0.0.1",
            "127.0.0.1:*",
            "[::1]:*",
            *[x.strip() for x in os.getenv("MCP_HOSTS", "").split(",") if x.strip()],
        ],
        allowed_origins=[
            *(["https://" + host] if host else []),
            "http://localhost:*",
            "http://127.0.0.1:*",
            *[x.strip() for x in os.getenv("MCP_ORIGINS", "").split(",") if x.strip()],
        ],
    ),
)
remote = mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(app):
    async with mcp.session_manager.run(), planner.connection_pool():
        yield


app = FastAPI(lifespan=lifespan)

app.mount(
    "/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets"
)


class Profile(BaseModel):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"] = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: StrictInt = Field(500, gt=0)
    address: str = ""
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)


class Login(BaseModel):
    email: str = Field(min_length=3, max_length=150)
    password: str = Field(min_length=8, max_length=200)


class Signup(Login, Profile):
    pass


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def session(user):
    token = secrets.token_urlsafe(32)
    db.execute(
        "INSERT INTO sessions VALUES(?,?,?)", (digest(token), user, time.time() + 86400)
    )
    return {"token": token}


def create(p, email=None, salt=None, pw=None):
    profile = Profile.model_validate(p.model_dump()).model_dump()
    if p.city not in cities:
        raise HTTPException(422, "Unsupported city")
    state = {"profile": profile, "cart": {}, "orders": [], "preview": None}
    try:
        user = db.execute(
            "INSERT INTO users(email,salt,pw,state) VALUES(?,?,?,?) RETURNING id",
            (email, salt, pw, json.dumps(state)),
        ).fetchone()[0]
    except IntegrityErrors:
        raise HTTPException(409, "Email already registered")
    return session(user)


@app.post("/api/eval/token")
async def test_token(p: Profile):
    return create(p)


def password(p, salt):
    return hashlib.scrypt(p.encode(), salt=salt, n=16384, r=8, p=1)


@app.post("/api/signup")
async def signup(p: Signup):
    salt = os.urandom(16)
    return create(p, p.email.strip().lower(), salt, password(p.password, salt))


@app.post("/api/login")
async def login(p: Login):
    row = db.execute(
        "SELECT id,salt,pw FROM users WHERE email=?", (p.email.strip().lower(),)
    ).fetchone()
    if not row or not secrets.compare_digest(row[2], password(p.password, row[1])):
        raise HTTPException(401, "Invalid login")
    return session(row[0])


@app.post("/api/logout")
async def logout():
    db.execute("DELETE FROM sessions WHERE key=?", (session_key.get(),))
    return {"signed_out": True}


@app.get("/")
async def home():
    return FileResponse(FRONTEND / "index.html")


@app.api_route("/livez", methods=["GET", "HEAD"])
async def liveness():
    # Frequent host probes must allow idle serverless Postgres to suspend.
    return {"status": "ok"}


@app.api_route("/healthz", methods=["GET", "HEAD"])
async def health():
    db.execute("SELECT 1").fetchone()
    return {
        "status": "ok",
        "planner": "gemini" if planner.enabled() else "offline",
        "storage": "postgres" if db.url else "sqlite",
        "revision": os.getenv("RENDER_GIT_COMMIT", "local")[:12],
    }


# Shared per-process limits for the single free web service.
limits = {
    path: deque()
    for path in ("/api/signup", "/api/login", "/api/eval/token", "/api/chat")
}


@app.middleware("http")
async def auth(req: Request, next_call):
    if host and req.method == "POST" and req.url.path in limits:
        recent = limits[req.url.path]
        now = time.monotonic()
        while recent and recent[0] <= now - 60:
            recent.popleft()
        if len(recent) >= 120:
            return JSONResponse(
                {"detail": "Try again in one minute"},
                429,
                headers={"Retry-After": "60"},
            )
        recent.append(now)
    if req.url.path.startswith(("/mcp", "/api/")) and req.url.path not in (
        "/api/eval/token",
        "/api/signup",
        "/api/login",
    ):
        header = req.headers.get("authorization", "")
        row = db.execute(
            "SELECT uid FROM sessions WHERE key=? AND expires>?",
            (digest(header[7:]), time.time()),
        ).fetchone()
        if header[:7].lower() != "bearer " or not row:
            return JSONResponse({"detail": "Sign in again"}, 401)
        uid.set(row[0])
        session_key.set(digest(header[7:]))
    if req.url.path == "/mcp":
        req.scope["path"] = "/mcp/"
    return await next_call(req)


@contextmanager
def state():
    # All operations within this transaction are synchronous on the event loop.
    with db.transaction():
        original = db.locked_state(uid.get())
        s = json.loads(original)
        yield s
        updated = json.dumps(s)
        if updated != original:
            db.execute("UPDATE users SET state=? WHERE id=?", (updated, uid.get()))


class Dish(BaseModel):
    id: str
    restaurant_id: str
    restaurant: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    eta: int


class Line(Dish):
    quantity: int


class Restaurant(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    lat: float
    lng: float
    open_hours: str
    price_band: int
    matches: list[Dish]


class Search(BaseModel):
    restaurants: list[Restaurant]


class Menu(BaseModel):
    dishes: list[Dish]


class Cart(BaseModel):
    items: list[Line]
    total: int
    eta: int


class Preview(Cart):
    confirmation_id: str
    budget: int
    over_budget: bool
    extra_confirmation: bool


class Order(Cart):
    order_id: str
    status: str
    created: float


class Placement(Cart):
    second_confirmation_required: bool = False
    order_id: str | None = None
    status: str | None = None
    created: float | None = None


@mcp.tool()
async def search_restaurants(
    cuisine: str = "",
    veg: bool = False,
    max_price: int = 100000,
    min_rating: float = 0,
    max_eta: int = 999,
    city: str = "",
    query: str = "",
    restaurant_id: str = "",
    min_spice: int = 0,
    exclude: list[str] | None = None,
    jain: bool = False,
) -> Search:
    """Open local restaurants with matching safe dishes. Query matches dish words or a complete restaurant name. Use restaurant_id to narrow by venue. ETA in minutes."""
    with state() as s:
        p = s["profile"]
        out = {}
        terms = query.lower().split()
        filters = dict(p, allergens=p["allergens"] + (exclude or []))

        for d in dishes.values():
            r = restaurants[d["restaurant_id"]]
            if (
                (restaurant_id and r["id"] != restaurant_id)
                or not r["is_open"]
                or r["city"] != p["city"]
                or (city and city.lower() != r["city"].lower())
            ):
                continue
            if cuisine.lower() not in r["cuisine"].lower() or r["rating"] < min_rating:
                continue
            if (
                not safe(d, filters)
                or (veg and d["veg_type"] != "veg")
                or (jain and (not d["jain_friendly"] or d["veg_type"] != "veg"))
            ):
                continue
            if d["price"] > max_price or d["spice_level"] < min_spice:
                continue
            if query.lower().strip() != r["name"].lower() and not all(
                w in d["name"].lower() for w in terms
            ):
                continue
            x = item(d, p)
            if x["eta"] <= max_eta:
                out.setdefault(r["id"], dict(r, matches=[]))["matches"].append(x)
        return {"restaurants": list(out.values())}


@mcp.tool()
async def get_menu(restaurant_id: str) -> Menu:
    """List available dishes compatible with this user's profile."""
    with state() as s:
        p = s["profile"]
        return {
            "dishes": [
                item(d, p)
                for d in dishes.values()
                if d["restaurant_id"] == restaurant_id and safe(d, p)
            ]
        }


@mcp.tool()
async def add_to_cart(
    dish_id: str,
    quantity: StrictInt = 1,
    mode: Literal["add", "set", "replace"] = "add",
) -> Cart:
    """Add, set quantity (zero removes), or replace the entire cart."""
    with state() as s:
        check(dish_id in dishes and 0 <= quantity <= 99, "Invalid item or quantity")
        check(quantity > 0 or mode == "set", "Only set mode can remove an item")
        c = {} if mode == "replace" else s["cart"]
        n = quantity + (c.get(dish_id, 0) if mode == "add" else 0)
        check(n <= 99, "Maximum 99")
        if n:
            c[dish_id] = n
        else:
            c.pop(dish_id, None)
        check(
            len({dishes[k]["restaurant_id"] for k in c}) <= 1,
            "Choose one restaurant per order",
        )
        if not c or mode == "replace":
            s.pop("cart_limit", None)
            s.pop("cart_rules", None)
        s.update(cart=c, preview=None, offer=None)
        return cart(s)


@mcp.tool()
async def view_cart() -> Cart:
    """Current user cart and total in INR."""
    with state() as s:
        return cart(s)


def budget_for(s):
    default = s["profile"]["budget"]
    return min(default, s.get("cart_limit", default))


@mcp.tool()
async def preview_order() -> Preview:
    """Present summary to user and request explicit confirmation. Valid for five minutes."""
    with state() as s:
        c = cart(s)
        check(c["items"], "Empty cart")
        s["offer"] = None
        s["preview"] = {
            "owner": session_key.get(),
            "id": secrets.token_urlsafe(24),
            "expires": time.time() + 300,
            "cart": c,
            "again": False,
        }
        return dict(
            c,
            confirmation_id=s["preview"]["id"],
            budget=budget_for(s),
            over_budget=c["total"] > budget_for(s),
            extra_confirmation=c["total"] > 2000,
        )


stages = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


def status(o):
    return dict(
        o,
        status="CANCELLED"
        if o.get("cancelled")
        else stages[max(0, min(4, int((time.time() - o["created"]) / 30)))],
    )


@mcp.tool()
async def place_order(
    confirmation_id: str,
    approve_budget: StrictBool = False,
    confirm_again: StrictBool = False,
) -> Placement:
    """Only after yes. Explicit budget approval required over budget. Ask again if second confirmation requested."""
    with state() as s:
        v = s["preview"]
        check(
            v
            and v.get("owner") == session_key.get()
            and v["id"] == confirmation_id
            and v["expires"] > time.time()
            and v["cart"] == cart(s),
            "Invalid or expired preview",
        )
        total = v["cart"]["total"]
        check(
            total <= budget_for(s) or approve_budget,
            "Approve budget increase first",
        )
        if total > 2000 and not (v["again"] and confirm_again):
            v["again"] = True
            return dict(v["cart"], second_confirmation_required=True)
        o = dict(v["cart"], order_id=secrets.token_hex(6), created=time.time())
        s["orders"].append(o)
        s.pop("cart_rules", None)
        s.pop("cart_limit", None)
        s.update(cart={}, preview=None)
        return status(o)


def find(s, key):
    result = next(
        (o for o in reversed(s["orders"]) if not key or o["order_id"] == key), None
    )
    check(result, "Order not found")
    return result


@mcp.tool()
async def track_order(order_id: str = "") -> Order:
    """Track an order, default latest."""
    with state() as s:
        return status(find(s, order_id))


@mcp.tool()
async def cancel_order(order_id: str) -> Order:
    """Cancel before dispatch. An explicit order ID is required."""
    check(bool(order_id.strip()), "Specify an order ID")
    with state() as s:
        o = find(s, order_id)
        check(status(o)["status"] in stages[:3], "Cannot cancel now")
        o["cancelled"] = True
        return status(o)


app.mount("/mcp", remote)


@app.get("/api/me")
async def me():
    with state() as s:
        return {
            "profile": s["profile"],
            "budget": budget_for(s),
            "cart": cart(s),
            "order": status(s["orders"][-1]) if s["orders"] else None,
            "orders": [status(o) for o in reversed(s["orders"])],
            "live_model": planner.enabled(),
            "saved": s.get("saved", []),
        }


@app.post("/api/tools/{name}")
async def commerce(name: str, args: dict):
    try:
        return (await mcp.call_tool(name, args))[1]
    except ToolError as e:
        raise HTTPException(400, str(e))


def number(pattern, t, default):
    m = re.search(pattern, t)
    return int(m[1]) if m else default


ALLERGEN_PATTERN = r"(?:tree[ _-]?nuts?|nuts?|peanuts?|groundnuts?|milk|dairy|soya?|gluten|wheat|shellfish|eggs?)"


def requested_exclusions(text):
    """Recognize catalogue allergens and common aliases, including lists."""
    label = ALLERGEN_PATTERN
    terms = []
    for m in re.finditer(
        r"\b(?:without|no|avoid|allergic to|allergy to|free of)\s+("
        + label
        + r"(?:\s*(?:,\s*(?:and|or)?|and|or)\s*"
        + label
        + r")*)\b",
        text,
    ):
        terms.extend(re.findall(label, m[1]))
    terms.extend(re.findall(r"\b(" + label + r")(?:[- ]free| allergy)\b", text))
    return [norm(x) for x in terms]


def rank_options(rows, query, q, remaining):
    """Prefer matching ingredients, then rating and delivery time. Avoid duplicate sizes."""
    words = set(query.lower().split())

    def score(x):
        common = words.intersection(x["name"].lower().split())
        return (
            len(common),
            q * x["price"] <= remaining,
            x["rating"],
            -x["eta"],
            -x["price"],
        )

    result = []
    seen = set()
    for x in sorted(rows, key=score, reverse=True):
        base = x["name"].split(" (")[0]
        if base in seen:
            continue
        seen.add(base)
        result.append(x)
        if len(result) == 2:
            break
    return result


async def suggest(
    call, emit, args, q, reason, query, cart_before, swap, max_spice, milder, cap
):
    """Relax only the venue and food keywords. Keep all eligibility filters."""
    filters = {
        k: v for k, v in args.items() if k not in {"restaurant_id", "query", "cuisine"}
    }
    previous = next(iter(cart_before), None)
    if previous and not swap:
        filters["restaurant_id"] = dishes[previous]["restaurant_id"]
    if milder and previous:
        max_spice = min(max_spice, dishes[previous]["spice_level"] - 1)

    async def lookup(parameters):
        results = await call("search_restaurants", **parameters)
        return [
            x
            for r in results["restaurants"]
            for x in r["matches"]
            if x["spice_level"] <= max_spice and (not swap or x["id"] != previous)
        ]

    rows = await lookup(filters)
    prefix = f"No matching {reason}. "
    existing = (
        0 if swap else sum(dishes[k]["price"] * n for k, n in cart_before.items())
    )
    if not rows:
        wider = await lookup(dict(filters, max_price=100000))
        if not wider:
            return (
                prefix
                + "I couldn't find another eligible dish. Your cart is unchanged."
            )
        floor = existing + min(x["price"] for x in wider) * q
        with state() as s:
            if s["cart"] != cart_before:
                return "Your cart changed. Please retry the search."
            s["offer"] = {
                "owner": session_key.get(),
                "expires": time.time() + 300,
                "cart": cart_before,
                "choices": [],
                "filters": filters,
                "quantity": q,
                "swap": swap,
                "max_spice": max_spice,
                "query": query,
                "reason": reason,
                "existing": existing,
            }
        await emit({"minimum_total": floor})
        return (
            prefix
            + f"Other dishes start at a cart total of ₹{floor}. Nothing was added. To see different dishes, reply ‘budget ₹{floor}’ or enter another limit."
        )
    with state() as s:
        if s["cart"] != cart_before:
            return "Your cart changed. Please retry the search."
        choices = rank_options(rows, query, q, s["profile"]["budget"] - existing)
        s["offer"] = {
            "owner": session_key.get(),
            "expires": time.time() + 300,
            "choices": choices,
            "filters": filters,
            "cap": cap,
            "quantity": q,
            "swap": swap,
            "cart": cart_before,
        }
        budget = s["profile"]["budget"]
    await emit({"alternatives": choices, "quantity": q})
    lines = []
    for n, x in enumerate(choices, 1):
        total = q * x["price"]
        label = " (above your saved budget)" if total + existing > budget else ""
        lines.append(
            f"{n}. {q} × {x['name']} from {x['restaurant']} · ₹{total}{label} · {x['eta']} min"
        )
    operation = "replace your cart" if swap else "add it to your cart"
    return (
        prefix
        + (
            "Would you consider a savoury dish instead?\n"
            if (args.get("cuisine") == "Desserts" or "dessert" in reason.lower())
            and all(
                restaurants[x["restaurant_id"]]["cuisine"] != "Desserts"
                for x in choices
            )
            else "You could try one of these instead.\n"
        )
        + "\n".join(lines)
        + f"\nReply with an option number to {operation}, or no to skip. I’ll show a preview before checkout."
    )


# Prefer a complete catalogue name over partial matches such as "dosa".
DISH_NAMES = sorted(
    {d["name"].lower().split(" (")[0] for d in dishes.values()}, key=len, reverse=True
)
DISH_PATTERN = re.compile(r"\b(?:" + "|".join(map(re.escape, DISH_NAMES)) + r")\b")
SIMPLE_SEARCH = re.compile(
    r"(?:order |get me |show me |add )?(?:something )?"
    r"(?:(?:spicy|mild|veg|vegetarian|jain|dosa|idli|biryani|dessert|pizza|paneer)"
    r"|(?:a )?(?:vegetarian|veg|jain) (?:breakfast|lunch|dinner|meal))"
    rf"(?: without {ALLERGEN_PATTERN})?"
    r" (?:under|below|up to) ₹?\d+(?: (?:within|in) \d+ min(?:utes?)?)?"
)
VAGUE = {"something nice", "something", "food", "hungry", "i am hungry", "i'm hungry"}


def quantity_evidence(text, quantity):
    """Require concrete support for model-supplied quantities and edits."""
    aliases = (
        "",
        "one|ek",
        "two|do|double",
        "three|teen|triple",
        "four|chaar",
        "five|paanch",
        "six|chhe",
        "seven|saat",
        "eight|aath",
        "nine|nau",
        "ten|das",
    )
    words = aliases[quantity] if 0 < quantity < len(aliases) else str(quantity)
    return bool(
        re.search(
            rf"(?<![₹\w])(?:{quantity}|{words})\b(?!\s*(?:min|rupees|rupaye))", text
        )
    )


def supported_query(query, text):
    """Ground model-only keywords in the request, including common Hinglish aliases."""
    words = {w.rstrip("s") for w in re.findall(r"[a-z]+", text)}
    aliases = {
        "dose": "dosa",
        "anda": "egg",
        "ande": "egg",
        "chawal": "rice",
        "biriyani": "biryani",
        "biryaani": "biryani",
    }
    words.update({aliases[w] for w in words if w in aliases})
    return all(w.rstrip("s") in words for w in query.split())


async def respond(t, call, emit):
    t = t.strip().lower().rstrip("!.")
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)
    cap = None
    selection = re.fullmatch(
        r"(?:(?:choose|option|select|pick|add|go with)\s+)?(?:option )?(\d+|first|second|pehla|dusra|one|two)(?: one)?",
        t,
    )

    with state() as s:
        p = s["profile"]
        offer = s.get("offer")
        if offer and (
            offer["owner"] != session_key.get()
            or offer["expires"] <= time.time()
            or offer["cart"] != s["cart"]
        ):
            offer = None
        v = s["preview"]
        quantities = s["cart"].copy()
        previous_limit = s.get("cart_limit")
        rules = s.get("cart_rules", {})
        new_rules = None
        old = list(quantities)
        last = s["orders"][-1] if s["orders"] else None
        if t not in (
            "yes",
            "yes, place it",
            "place it",
            "confirm",
            "haan",
            "yes again",
        ):
            s["preview"] = None
        if (
            offer
            and not selection
            and t
            not in ("yes", "haan", "yes, place it", "place it", "confirm", "yes again")
        ):
            s["offer"] = None
    if t in VAGUE:
        return "Which cuisine would you like?"
    if re.search(
        r"\b(?:do not|don['’]?t|never|not|no)\s+(?:add|buy|order|place|confirm|checkout)\b",
        t,
    ):
        return "Order paused. Your cart is unchanged."
    if offer and not offer["choices"]:
        revised = re.fullmatch(
            r"(?:budget|new budget|under|upto|up to|limit)\s*₹?\s*(\d{1,6})", t
        )
        if revised:
            filters = dict(
                offer["filters"],
                max_price=(int(revised[1]) - offer["existing"]) // offer["quantity"],
            )
            return await suggest(
                call,
                emit,
                filters,
                offer["quantity"],
                offer["reason"],
                offer["query"],
                quantities,
                offer["swap"],
                offer["max_spice"],
                False,
                int(revised[1]),
            )
        if selection or t in ("yes", "haan"):
            return "What new budget should I use for other dishes? Reply ‘budget ₹’ followed by the amount."
    if t in ("yes", "yes, place it", "place it", "confirm", "haan", "yes again"):
        if offer:
            return "Which option number would you like to review?"
        if not v or v.get("owner") != session_key.get() or not v.get("shown_in_chat"):
            return "What would you like to review before ordering?"
        result = await call(
            "place_order",
            confirmation_id=v["id"],
            approve_budget=True,
            confirm_again=v["again"],
        )
        if result.get("second_confirmation_required"):
            await emit({"checkout": "again"})
            return (
                f"₹{v['cart']['total']} exceeds ₹2,000. Confirm a second time with yes?"
            )
        await emit({"checkout": "placed"})
        return "Placed order " + result["order_id"] + ". Track it here."
    if t in ("no", "stop", "no thanks"):
        return "Order paused. Your cart is unchanged."
    if selection:
        if not offer or offer["expires"] <= time.time() or offer["cart"] != quantities:
            return "No current options. Please search again."
        word = selection[1]
        n = (
            int(word)
            if word.isdigit()
            else (1 if word in ("one", "first", "pehla") else 2)
        )
        if not 1 <= n <= len(offer["choices"]):
            return "Please select a listed option number."
        cap = offer.get("cap")
        new_rules = offer.get("filters")
        choice = offer["choices"][n - 1]
        if item(dishes[choice["id"]], p) != choice:
            return "That option changed. Please search again."
        await call(
            "add_to_cart",
            dish_id=choice["id"],
            quantity=offer["quantity"],
            mode="replace" if offer["swap"] else "add",
        )
        t = "review"
        old = [choice["id"]]
    unknown = None
    if (
        not t.startswith(
            ("remove", "delete", "change quantity", "make it", "swap", "replace")
        )
        and "usual" not in t
    ):
        unknown = re.search(
            r"\bfrom\s+([^,?!]+?)(?=\s+(?:under|below|within|without|with|for|please|in|and|up to)\b|[,?!]|$)",
            t,
        )
    missing = bool(
        unknown
        and not any(r["name"].lower() == unknown[1] for r in restaurants.values())
    )
    if missing:
        t = t.replace(unknown[0], "").strip()
    intent = {}
    direct = (
        "track",
        "where",
        "cancel order",
        "cancel my order",
        "make it",
        "remove",
        "delete",
        "change quantity",
    )
    if (
        not t.startswith(direct)
        and not (missing and "whatever" in t)
        and not SIMPLE_SEARCH.fullmatch(t)
        and t not in ("review", "checkout", "view cart", "show cart", "order now")
        and not re.search(r"\busual\b", t)
    ):
        intent = await planner.plan(
            t,
            [{"name": dishes[k]["name"], "quantity": n} for k, n in quantities.items()],
            emit,
        )
        # A remote model request can yield to another client editing this cart.
        with state() as current:
            if (
                current["cart"] != quantities
                or current["preview"]
                or current.get("offer")
            ):
                return "Your cart or review changed. Please review it again."
        action = intent.get("action")
        if action == "error":
            return "Gemini could not interpret this turn. Your cart is unchanged. Please try again."
        if action == "clarify":
            return "Which dish or cuisine would you prefer?"
        if action == "set_quantity":
            if not quantity_evidence(t, intent["quantity"]):
                return "How many portions would you like?"
            if len(old) != 1 or not re.search(
                r"\b(?:make|change|quantity|double|triple|increase|decrease|set|portions?)\b",
                t,
            ):
                return "Which dish and quantity should I change?"
            t = f"make it {intent['quantity']}"
        if action == "track":
            t = "track"
    if t.startswith(("track", "where", "cancel order", "cancel my order")):
        if not last:
            return "No orders yet."
        # IDs are generated from six random bytes. Never substitute the latest
        # order when the customer supplied a different or malformed reference.
        reference = re.search(r"(?<!\w)#?([a-f0-9]{12})(?!\w)", t)
        if t.startswith("cancel"):
            if not re.fullmatch(r"cancel (?:my )?order(?: #?[a-f0-9]{12})?", t):
                return "Which order ID should I cancel? You can find it under Orders."
            active = [o for o in s["orders"] if status(o)["status"] in stages[:3]]
            if not reference and len(active) > 1:
                return "Which order ID should I cancel? You have several active orders."
            if not reference and not active:
                return "There are no orders eligible for cancellation."
            result = await call(
                "cancel_order",
                order_id=reference[1] if reference else active[0]["order_id"],
            )
        else:
            if (
                t.startswith("track ")
                and not reference
                and not re.fullmatch(
                    r"track (?:my |the )?(?:latest )?(?:order|delivery)(?: please)?[?]?",
                    t,
                )
            ):
                return "Which order ID should I track?"
            result = await call(
                "track_order", order_id=reference[1] if reference else last["order_id"]
            )
        return result["order_id"] + " · " + result["status"]
    if t in ("review", "checkout", "view cart", "show cart", "order now"):
        if not old:
            return "Your cart is empty. What would you like?"
    elif t.startswith(("make it", "remove", "delete", "change quantity")):
        if not old:
            return "Which dish would you like to change?"
        remove = t.startswith(("remove", "delete"))
        target = re.sub(r"^(?:make it|remove|delete|change quantity)\s*", "", t)
        explicit = re.findall(r"\bd\d+\b", target)
        if explicit:
            if len(explicit) != 1 or explicit[0].upper() not in old:
                return "Which item in your cart should I change?"
            key = explicit[0].upper()
            target = target.replace(explicit[0], "")
        else:
            terms = set(re.findall(r"[a-z]+", target)) - {
                "one",
                "two",
                "three",
                "four",
                "five",
                "six",
                "seven",
                "eight",
                "nine",
                "ten",
                "to",
                "of",
                "the",
                "it",
                "please",
                "from",
                "my",
                "cart",
                "item",
                "portions",
                "portion",
            }
            candidates = [
                k
                for k in old
                if terms.issubset(set(re.findall(r"[a-z]+", dishes[k]["name"].lower())))
            ]
            if len(candidates) != 1:
                return "Which item in your cart should I change?"
            key = candidates[0]
        words = [
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
        ]
        numbers = re.findall(r"\b(?:\d+|" + "|".join(words) + r")\b", target)
        if not remove and (len(numbers) != 1 or re.search(r"-\s*\d", target)):
            return "How many portions?"
        q = (
            0
            if remove
            else int(numbers[0])
            if numbers[0].isdigit()
            else words.index(numbers[0])
        )
        if q > 99:
            return "Please choose at most 99 portions."
        c = await call("add_to_cart", dish_id=key, quantity=q, mode="set")
        if not c["items"]:
            return "Your cart is empty."
    elif re.search(r"\busual\b", t):
        if not re.fullmatch(
            r"(?:(?:order|reorder|get|repeat) )?(?:my |the )?usual(?: please)?", t
        ):
            return "I can repeat your usual unchanged. Which dish should I search for with your new preferences?"
        last = next((o for o in reversed(s["orders"]) if not o.get("cancelled")), None)
        if not last:
            return "No previous order yet. What would you like?"
        if old:
            return "Please clear the current cart before reordering."
        for x in last["items"]:
            await call("add_to_cart", dish_id=x["id"], quantity=x["quantity"])
    else:
        swap = (
            intent.get("action") == "swap"
            or "swap" in t
            or ("less spicy" in t and bool(old))
            or "replace" in t
        )
        if swap and not re.search(
            r"\b(?:swap|replace|instead|change|switch|less spicy|badlo)\b", t
        ):
            return "Which dish should I replace?"
        if swap and len(old) != 1:
            return "Which single dish should I swap?"
        q = number(
            r"^(?:order |add |get )?(\d+)\s+",
            t,
            number(
                r"\bfor (\d+)\b(?!\s*min)",
                t,
                2 if "for two" in t else intent.get("quantity", 1),
            ),
        )
        if not 1 <= q <= 99:
            return "How many portions would you like, from 1 to 99?"
        if swap:
            q = quantities[old[0]]
        elif q > 1 and not quantity_evidence(t, q):
            return "How many portions would you like?"
        limit = number(
            r"(?:under|below|within|budget|up ?to|₹)\s*₹?(\d+)\b(?!\s*min)",
            t,
            None,
        )
        if intent.get("max_total"):
            limit = (
                intent["max_total"]
                if limit is None
                else min(limit, intent["max_total"])
            )
        if limit is None:
            limit = previous_limit
        cap = limit
        if limit is None:
            limit = p["budget"] if q == 1 else 100000
        elif not swap:
            limit -= sum(dishes[k]["price"] * n for k, n in quantities.items())
        named = next(
            (
                r
                for r in restaurants.values()
                if re.search(r"\b" + re.escape(r["name"].lower()) + r"\b", t)
            ),
            None,
        )
        food_text = t.replace(named["name"].lower(), "") if named else t
        food_text = re.sub(
            r"\b(?:(?:no|without|allergic to) eggs?|egg[- ]free)\b", "", food_text
        )
        if swap:
            food_text = re.split(r"\b(?:with|for|instead of)\b", food_text)[-1]
        query = " ".join(
            w
            for w in [
                "egg",
                "fried",
                "rice",
                "chicken",
                "paneer",
                "biryani",
                "prawn",
                "curry",
                "dosa",
                "idli",
                "salad",
                "noodles",
                "pizza",
                "burger",
                "thali",
                "chaat",
                "brownie",
                "mutton",
                "paratha",
                "dal",
                "chole",
            ]
            if re.search(r"\b" + w + r"s?\b", food_text)
        )
        cuisine = next(
            (
                c
                for c in sorted({r["cuisine"] for r in restaurants.values()})
                if c.lower().rstrip("s") in food_text and c != "Biryani"
            ),
            "",
        )
        if "light" in t and not cuisine:
            cuisine = "Healthy"
        if swap and "less spicy" in t and not re.search(r"\b(with|for)\b", t):
            query = ""
        exact = DISH_PATTERN.search(food_text)
        if exact and not swap and set(query.split()) <= set(exact[0].split()):
            query = exact[0]
        suggestions = intent.get("query", "").lower().split()
        generic = {
            "light",
            "meal",
            "food",
            "dinner",
            "lunch",
            "jain",
            "vegetarian",
            "healthy",
            "dessert",
            "desserts",
            "something",
            "spicy",
            "breakfast",
            "chinese",
        }
        suggested = " ".join(w for w in suggestions if w not in generic)
        if not query and suggested and not supported_query(suggested, food_text):
            return "Which dish should I search for?"
        query = query or suggested
        if "less spicy" in t and swap:
            query = ""
        proposed = intent.get("cuisine", "").lower()
        if not cuisine and proposed and proposed not in food_text:
            if proposed == "desserts" and re.search(
                r"\b(?:sweet|sweets|meetha|mithai)\b", food_text
            ):
                cuisine = "Desserts"
            elif not query and not named and not missing and not swap:
                return "Which cuisine would you prefer?"
        else:
            cuisine = cuisine or proposed
        if swap and not (query or cuisine or "less spicy" in t):
            return "Which dish should replace it?"

        # A price alone does not identify an unfamiliar dish.
        if not (query or cuisine or named or missing or swap) and not re.search(
            r"\b(?:veg|vegetarian|jain|spicy|mild|teekha|khana|lunch|dinner|breakfast|food|meal|something|anything|recommend|surprise|spice)\b",
            food_text,
        ):
            return "Which dish or cuisine should I look for?"
        args = {
            k: intent[k] for k in ("veg", "jain", "exclude", "max_eta") if k in intent
        }
        mild = bool(
            re.search(
                r"\b(?:mild|not spicy|non[- ]spicy|less spicy|no spice|kam teekha)\b", t
            )
        )
        if re.search(r"\b(?:no spice|zero spice|spice[- ]free)\b", t):
            intent.update(min_spice=0, max_spice=0)
        elif mild and not swap:
            intent["max_spice"] = min(2, intent.get("max_spice", 5))
        args.update(
            max_price=min(args.get("max_price") or 100000, limit // q),
            max_eta=number(r"(\d+)\s*min", t, args.get("max_eta") or 999),
            min_spice=4
            if ("spicy" in t or "teekha" in t) and not swap and not mild
            else intent.get("min_spice", 0),
            veg=bool(
                re.search(
                    r"\bveg(?:etarian)?\b", re.sub(r"\bnon[ -]veg(?:etarian)?\b", "", t)
                )
            )
            or args.get("veg", False),
            jain="jain" in t or args.get("jain", False),
            exclude=list(args.get("exclude") or []) + requested_exclusions(t),
        )
        # Preserve explicit dietary exclusions and delivery deadlines across edits.
        for flag in ("veg", "jain"):
            args[flag] = args[flag] or rules.get(flag, False)
        args["exclude"] = sorted(set(args["exclude"] + rules.get("exclude", [])))
        args["max_eta"] = min(args["max_eta"], rules.get("max_eta", 999))
        new_rules = args
        args["query"] = query
        if named:
            args["restaurant_id"] = named["id"]
        if cuisine:
            args["cuisine"] = cuisine
        matches = (
            [] if missing else (await call("search_restaurants", **args))["restaurants"]
        )
        options = [
            x
            for r in matches
            for x in r["matches"]
            if x["spice_level"] <= intent.get("max_spice", 5)
            and (not old or swap or r["id"] == dishes[old[0]]["restaurant_id"])
            and (
                not swap
                or (
                    x["id"] != old[0]
                    and (
                        "less spicy" not in t
                        or x["spice_level"] < dishes[old[0]]["spice_level"]
                    )
                )
            )
        ]
        if not options:
            reason = (
                f"restaurant called {unknown[1]} in {p['city']}"
                if missing
                else f"{query or cuisine or 'dish'} available in {p['city']} with those filters"
            )
            return await suggest(
                call,
                emit,
                args,
                q,
                reason,
                query,
                quantities,
                swap,
                intent.get("max_spice", 5),
                "less spicy" in t,
                cap,
            )
        x = max(options, key=lambda d: (d["rating"], -d["eta"], -d["price"]))
        await call(
            "add_to_cart",
            dish_id=x["id"],
            quantity=q,
            mode="replace" if swap else "add",
        )
    if cap is not None or new_rules is not None:
        with state() as current:
            if cap is not None:
                current["cart_limit"] = cap
            if new_rules is not None:
                current["cart_rules"] = {
                    k: new_rules[k]
                    for k in ("veg", "jain", "exclude", "max_eta")
                    if k in new_rules
                }
    result = await call("preview_order")
    with state() as s:
        if not s["preview"] or s["preview"]["id"] != result["confirmation_id"]:
            return "Your cart changed. Please review it again."
        s["preview"]["shown_in_chat"] = True
    await emit({"checkout": "review"})
    lines = ", ".join(f"{i['quantity']} × {i['name']}" for i in result["items"])
    note = (
        f" Above your ₹{result['budget']} budget. Yes approves this increase."
        if result["over_budget"]
        else ""
    )
    if result["extra_confirmation"]:
        note += " Above ₹2,000 so I will ask twice."
    return f"{lines} from {result['items'][0]['restaurant']} · ₹{result['total']} · {result['eta']} min.{note} Place this order? Reply yes or no."


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=800)


@app.post("/api/chat")
async def chat(msg: Message):
    queue = asyncio.Queue()

    async def call(name, **args):
        await queue.put({"tool": name})
        return (await mcp.call_tool(name, args))[1]

    async def run():
        try:
            reply = await respond(msg.text, call, queue.put)
        except ToolError as e:
            reply = str(e)
        except Exception:
            logging.getLogger(__name__).exception("Chat turn failed")
            reply = "Could not process request. Please check your cart."
        for word in reply.split(" "):
            await queue.put({"delta": word + " "})
            await asyncio.sleep(0)
        await queue.put({"reply": reply})

    async def stream():
        task = asyncio.create_task(run())
        try:
            while True:
                event = await queue.get()
                yield json.dumps(event) + "\n"
                if "reply" in event:
                    break
        finally:
            task.cancel()

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@app.get("/browse")
async def browse(city: str = "Bengaluru"):
    """Read-only public preview before a customer signs in."""
    if city not in cities:
        raise HTTPException(422, "Unsupported city")
    p = Profile(city=city, diet="nonveg").model_dump()
    group = {
        r["id"]: dict(r, matches=[])
        for r in restaurants.values()
        if r["city"] == city and r["is_open"]
    }
    for d in dishes.values():
        if d["restaurant_id"] in group:
            group[d["restaurant_id"]]["matches"].append(item(d, p))
    return {"restaurants": list(group.values())}


def order_snapshot(user, key):
    row = db.execute(
        "SELECT state FROM users JOIN sessions ON users.id=sessions.uid WHERE users.id=? AND sessions.key=? AND sessions.expires>?",
        (user, key, time.time()),
    ).fetchone()
    if not row:
        return None
    return [status(o) for o in reversed(json.loads(row[0])["orders"])]


async def order_events(user, key):
    # Never hold a transaction while waiting for the next transition.
    previous = None
    while True:
        orders = order_snapshot(user, key)
        if orders is None:
            return
        version = [(o["order_id"], o["status"]) for o in orders]
        if version != previous:
            yield "data: " + json.dumps(orders) + "\n\n"
            previous = version
        else:
            yield ": heartbeat\n\n"
        if all(o["status"] in ("DELIVERED", "CANCELLED") for o in orders):
            return
        await asyncio.sleep(2)


@app.get("/api/orders/events")
async def live_orders():
    return StreamingResponse(
        order_events(uid.get(), session_key.get()),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.put("/api/saved/{dish_id}")
async def save_dish(dish_id: str, saved: bool):
    with state() as s:
        values = set(s.get("saved", []))
        if saved:
            if dish_id not in dishes:
                raise HTTPException(404, "Unknown dish")
            try:
                item(dishes[dish_id], s["profile"])
            except ValueError:
                raise HTTPException(400, "Dish unavailable for this profile")
            values.add(dish_id)
        else:
            values.discard(dish_id)
        s["saved"] = sorted(values)
        return {"saved": s["saved"]}
