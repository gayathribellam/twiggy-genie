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

## Gemini setup

Create an API key in [Google AI Studio](https://aistudio.google.com/apikey). Check [model pricing](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite) and your project's quota before use. Use an unbilled free-tier project for a free demo. Save the following in a local file named .env beside server.py, then restart Uvicorn.

```dotenv
GEMINI_API_KEY=replace-with-your-key
```

For a hosted container set the same secret through your hosting provider. Never commit the key. The browser displays a model status for each planning call. Gemini receives the current request and cart item names and quantities. A message may itself contain sensitive details. Use synthetic profiles and demo messages. Do not enter private information. Add rate limits before enabling public access.

With no key or GENIE_OFFLINE=1, the local parser runs without network access. Once Gemini is enabled, planning errors stop that turn and appear in the trace. They do not silently fall back. Approval, cancellation, tracking and basic cart commands use server rules. Try “Mujhe ₹300 ke andar kuch teekha chahiye”, then “make it two” and review the total before saying yes.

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
| Mean elapsed time per scenario | 9.5 ms |
| Model cost | ₹0 |

These are in-process measurements including cart checks and follow-up turns. The harness checks preview, placement, selected refusal or clarification outcomes, profile restrictions and specified price caps. It independently reads source records to check diets, allergens, availability and totals, verifies selected dish and quantity requirements, and compares the placed order with the preview. It cannot certify real-world safety or judge all conversation quality. Several scenarios repeat across cities. Hidden tests have not run.

Cases 5, 6, 15, 20, 29 and 34 remain unsuccessful. Pune has no paneer biryani for case 5, so the integration test exercises high-value confirmation separately. Case 6 names an absent Spice House 7. The initial parser silently picked another restaurant. It now asks for a different one, which still fails the exact-match check. Two dessert searches and two chicken biryani requests returned no eligible match with the active filters.

## Live evaluation

```powershell
.venv\Scripts\python evaluate.py --live --delay 8
.venv\Scripts\python evaluate.py --live --reuse-plans --delay 8
```

Choose one command. The first runs fresh model calls for eligible turns. The second saves quota by reusing successful plans for exactly repeated message and cart inputs in this evaluation process. Both still run each case with a fresh user and recompute all catalogue, safety and checkout decisions. Production chat does not share this cache. Reports are local live-results.json or reused-results.json. A missing key stops a live run. Authentication, endpoint and quota errors can end the run early. Check the completed count before comparing. Token counts use provider usage where available. Null model cost means billing was not verified. Review your project usage in AI Studio.

### Final live run without reuse

[Per-case report](evaluation-summary.json) from `python evaluate.py --live --delay 4` with Gemini 3.5 Flash-Lite. All 40 cases completed, with 34 passes (85%), zero detected constraint violations and zero unresolved provider errors. Cases 5, 6, 15, 20, 29 and 34 remained unmatched. There were 34 new model plans (35 HTTP attempts including retries), six locally handled cases, 19,473 reported tokens, 2.1 mean MCP tool calls and 1.69 seconds mean end-to-end scenario time excluding deliberate inter-case waits. Actual cost depends on the Google project and was not verified. No hidden tests were run.

### Live evaluation history

The first live run passed 23/40 cases, with seven provider errors. It ran before bounded retries and improved instructions for dietary searches. The same scenario inputs can produce different model plans. Treat all recorded runs as samples.

### Gemini results with repeated plans reused

On the supplied 40 scenarios, the revised planner achieved 34/40 with zero detected constraint violations and 2.1 MCP calls per case. Eleven distinct inputs went to Gemini, with two transient retries (13 HTTP attempts, 6,327 reported tokens). Another 23 scenarios reused exact plans and six were handled locally. No planner calls failed after retries. Mean elapsed time for the eleven fresh scenarios was approximately 2.68 seconds excluding configured eight-second pauses. This is a mixed run, not 40 independent live generations. Provider billing was not verified. The six unsuccessful scenarios match the local run.

A separate live smoke test used “Mujhe 300 rupaye ke andar teekha khana chahiye”, changed quantity to two, confirmed, tracked and cancelled a simulated order. One successful Hinglish example does not establish general language coverage.

## Deployment

Build with `docker build -t twiggy .` and run with `docker run --rm -p 8000:8000 -v twiggy-state:/state twiggy`. The Dockerfile is provided for deployment and has not been built here. Use a single worker and a persistent /state volume. For remote MCP, set MCP_HOSTS to the exact public hostname (including port if present in the Host header) and MCP_ORIGINS to any required browser origins including scheme. Both accept comma-separated values. Localhost is enabled by default. Configure HTTPS, host and origin filtering, and rate limits at the reverse proxy before internet exposure, especially for the open evaluation token route. The app does not currently provide public hosting.

See [architecture and walkthrough](ARCHITECTURE.md) for design decisions and limitations.
