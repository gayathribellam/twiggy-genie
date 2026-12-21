# Twiggy Genie

Order simulated meals through a web chat or a Streamable HTTP MCP client. The India AI Open Round 2 catalogue contains 120 restaurants and 3,000 dishes across six cities. No payments or real deliveries occur.

## Run locally on Windows

Use Python 3.13. Run these commands in PowerShell from the repository root.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn server:app --port 8000
```

Open [Genie](http://127.0.0.1:8000). Create a Bengaluru vegetarian profile with a peanut restriction. Try “spicy under ₹300”, “make it two”, “yes”, then “track my order”. Review the new total before accepting a budget increase. Use “cancel order” before dispatch. “My usual” repeats the latest order for review.

The default local agent uses rules and a small vocabulary. For model-assisted search, set LLM_KEY in the server environment before launch. LLM_URL defaults to the OpenAI chat completions endpoint and LLM_MODEL defaults to gpt-4o-mini. Use a compatible provider supporting required function calls. Search messages go to that provider and may incur charges. Provider failures can fall back to local parsing. Model-assisted search has not been validated with live credentials. Never commit keys.

## Connect an MCP client

In another PowerShell window, create a fresh user.

```powershell
$base = 'http://127.0.0.1:8000'
$body = '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
$session = Invoke-RestMethod -Method Post -Uri "$base/api/eval/token" -ContentType application/json -Body $body
$session.token
```

Select Streamable HTTP in MCP Inspector. Use `http://127.0.0.1:8000/mcp` and set Authorization to `Bearer <token>`. Sessions last 24 hours. Use the deployed HTTPS origin in place of the local base when hosted. See [API docs](http://127.0.0.1:8000/docs) for the HTTP routes. POST the same argument object to `/api/tools/{name}` with the bearer header to use the commerce API.

| Tool | Example input |
| --- | --- |
| search_restaurants | `{"veg":true,"max_price":300,"max_eta":30}` |
| get_menu | `{"restaurant_id":"R001"}` |
| add_to_cart | `{"dish_id":"D0001","quantity":1}` |
| view_cart | `{}` |
| preview_order | `{}` |
| place_order | `{"confirmation_id":"<fresh preview id>"}` |
| track_order | `{}` |
| cancel_order | `{"order_id":"<order id>"}` |

Choose an available dish from search. Use mode set and quantity zero to remove it. Show the preview and wait for affirmative consent. Only send approve_budget=true after approval. If second_confirmation_required is true, ask again before retrying with confirm_again=true.

## Verification

```powershell
.venv\Scripts\python -m pytest -q
.venv\Scripts\python evaluate.py
```

The integration test uses the official MCP ClientSession over an in-process HTTP transport. It checks the tool list, authentication, isolation, blocked dishes, stale confirmations, two-step approval, replay and cancellation.

The other tests cover logout, session ownership, expiry, search accuracy, exclusions, injection removal and multi-turn budgets.

The local evaluation runs all 40 supplied requests through the chat HTTP endpoint with fresh profiles and simulated yes replies. It disables model calls. [Recorded results](results.json) cover the deterministic path only.

| Metric | Local run |
| --- | ---: |
| Tasks passed | 34/40 (85%) |
| Detected constraint violations | 0 |
| Mean tool calls per scenario | 2.1 |
| Mean elapsed time per scenario | 16.8 ms |
| Model cost | ₹0 |

These are in-process measurements including cart checks and follow-up turns. The harness checks preview, placement, selected refusal or clarification outcomes, profile restrictions and specified price caps. It independently reads source records to check diets, allergens, availability and totals, verifies selected dish and quantity requirements, and compares the placed order with the preview. It cannot certify real-world safety or judge all conversation quality. Several scenarios repeat across cities. Hidden tests have not run.

Cases 5, 6, 15, 20, 29 and 34 remain unsuccessful. Pune has no paneer biryani for case 5, so the integration test exercises high-value confirmation separately. Case 6 names an absent Spice House 7. The initial parser silently picked another restaurant. It now asks for a different one, which still fails the exact-match check. Two dessert searches and two chicken biryani requests returned no eligible match with the active filters.

## Deployment

Build with `docker build -t twiggy .` and run with `docker run --rm -p 8000:8000 -v twiggy-state:/state twiggy`. The Dockerfile is provided for deployment and has not been built here. Use a single worker and a persistent /state volume. For remote MCP, set MCP_HOSTS to the exact public hostname (including port if present in the Host header) and MCP_ORIGINS to any required browser origins including scheme. Both accept comma-separated values. Localhost is enabled by default. Configure HTTPS, host and origin filtering, and rate limits at the reverse proxy before internet exposure, especially for the open evaluation token route. The app does not currently provide public hosting.

See [architecture and walkthrough](ARCHITECTURE.md) for design decisions and limitations.
