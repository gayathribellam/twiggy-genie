# Twiggy Genie

[Open Genie](https://twiggy-genie-gayathri.onrender.com) · [API documentation](https://twiggy-genie-gayathri.onrender.com/docs) · [Health](https://twiggy-genie-gayathri.onrender.com/healthz)

Use Streamable HTTP at `https://twiggy-genie-gayathri.onrender.com/mcp` with a bearer token from `POST https://twiggy-genie-gayathri.onrender.com/api/eval/token`. Allow about a minute for free hosting to wake up.

Order simulated meals through a web chat or a Streamable HTTP MCP client. The India AI Open Round 2 catalogue contains 120 restaurants and 3,000 dishes across six cities. No payments or real deliveries occur.

![Twiggy Genie desktop catalogue](docs/wide.jpg)

[Mobile preview](docs/mobile.jpg) · [Live Gemini chat example](docs/chat.jpg)

## Explore the app

Choose a city before signing in. Guests see the full open catalogue for that city, including non-vegetarian options. Sign in or select **Try a vegetarian demo** for a temporary user with a ₹500 budget and no allergen exclusions. Once signed in, the menu uses the profile city, diet and allergen labels. Tap a dish name to inspect its ingredients of concern, or a restaurant to browse its menu. Save favourites with the heart. Recommended picks use rating, local time, budget, saved items and past orders.

Use **Cart** to adjust quantities and **Review with Genie** for confirmation. The **Orders** panel shows simulated progress, cancellation while eligible and repeat ordering. Delivery changes appear automatically in chat through an authenticated server-sent event stream. No real courier is tracked.

### Voice ordering

In **Chat**, choose English (India) or Hindi and tap the microphone. Check the editable transcript before sending. Turn on **Read aloud** for spoken replies. These controls use the browser's speech APIs. Voice availability and language quality depend on the browser, operating system, microphone permissions and connection. Recognition may send audio to a browser provider. Use localhost or HTTPS and demo data. Typing always remains available. The app does not store raw audio.

## Run locally on Windows

Use Python 3.13. Run these commands in PowerShell from the repository root.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn backend.server:app --port 8000
```

Open [Genie](http://127.0.0.1:8000). Create a Bengaluru vegetarian profile with a peanut restriction. Try “spicy under ₹300”, “make it two”, “yes”, then “track my order”. Review the new total before accepting a budget increase. Use “cancel order” before dispatch. If several orders are active, specify “cancel order #” followed by the ID shown under Orders. Use “track order #” with the same ID to check one particular order. “My usual” repeats the latest non-cancelled order for review. If you add new restrictions to a repeat request, Genie asks for clarification before changing the cart.

## Gemini setup

Create an API key in [Google AI Studio](https://aistudio.google.com/apikey). Check [model pricing](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite) and your project's quota before use. Use an unbilled free-tier project for a free demo. Save the following in a local file named .env in the repository root, then restart Uvicorn.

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

To verify a running server from a second terminal, run `.venv\Scripts\python -m scripts.verify_mcp http://127.0.0.1:8000`. For a deployment, substitute your own HTTPS origin. This creates a fresh test user, calls all eight tools through the official Python client, places and cancels a simulated order and checks missing and replayed confirmations.

Choose an available dish from search. Use mode set and quantity zero to remove it. Show the preview and wait for affirmative consent. Only send approve_budget=true after approval. If second_confirmation_required is true, ask again before retrying with confirm_again=true.

## Verification

```powershell
.venv\Scripts\python -m pytest -q
.venv\Scripts\python -m evaluation.evaluate
```

The integration test uses the official MCP ClientSession over an in-process HTTP transport. It checks the tool list, authentication, isolation, blocked dishes, stale confirmations, two-step approval, replay and cancellation.

The suite has 4,424 separately collected cases. Three check budgeted vegetarian meals with explicit exclusions. Another 16 cover request grounding, price and quantity parsing, fast responses and timeouts. Three tests exercise temporary model outages and quota errors. On HTTP 502, 503 or 504, Gemini planning can retry after one second and then three seconds. HTTP 429 stops immediately. Gemini planning has a 14-second deadline including retries. A timeout leaves the cart unchanged. Retries never replay a commerce operation. The original 73 cover offer selection, refusal, expiry, cross-user isolation, budget revision and swaps. The boundary tests compare all 3,000 records against 36 combinations of diet and excluded allergens, cover all six cities, check every closed venue, and submit ten concurrent attempts on one approval. The API requires a positive integer budget, integer quantities and boolean approval flags. Chat carries explicit price limits, diet, exclusions and deadlines into replacement searches. Other checks cover logout, session ownership, expiry, search accuracy, exclusions, injection removal and multi-turn budgets.

The additional 4,329 cases in `tests/test_matrix.py` run in-process HTTP requests with fresh synthetic users and offline planning. They cover 3,000 individual dish additions, 444 menu checks, 600 filter boundaries, 111 checkout sequences, 96 multi-turn conversations, 36 seeded cart sequences, 30 authorization checks and 12 malformed profiles. Expected menu and search IDs come from the source JSON. Counts include parameterized variants. For a quick regression run, use `python -m pytest tests/test_genie.py tests/test_boundaries.py -q`.

Run `python -m scripts.check_load` separately to start a disposable loopback server with an in-memory database. It runs 20 concurrent customers through 10 cart edits each and races 20 requests against one confirmation. The output reports local latency and request count. It does not measure hosted capacity or use Gemini.

The local evaluation runs all 40 supplied requests through the chat HTTP endpoint with fresh profiles and simulated yes replies. It disables model calls. [Recorded results](evaluation/results.json) cover the deterministic path only.

| Metric | Local run |
| --- | ---: |
| Tasks passed | 34/40 (85%) |
| Detected constraint violations | 0 |
| Mean tool calls per scenario | 3.05 |
| Mean elapsed time per scenario | 37.1 ms |
| Model cost | ₹0 |

These are in-process measurements including cart checks and follow-up turns. The harness checks preview, placement, selected refusal or clarification outcomes, profile restrictions and specified price caps. It independently reads source records to check diets, allergens, availability and totals, verifies selected dish and quantity requirements, and compares the placed order with the preview. It cannot certify real-world safety or judge all conversation quality. Several scenarios repeat across cities. Hidden tests have not run.

### Why six requests could not be fulfilled

**34 of 40 scenarios passed the original evaluation (85%).** That score includes required clarifications and refusals. In the other six cases, the customer would have to change the request. The [per-case report](evaluation/evaluation-summary.json) records the original result, the accepted alternative and a separate refusal test.

We checked all 500 dish records in each relevant city, including closed venues, and searched the full restaurant list for the requested name. Each request had zero exact matches even before applying dietary or price filters. The source files matched the supplied dataset. The app only offers dishes from open restaurants.

| Case | Why the original request could not be filled | What happened after explicit selection and approval |
| --- | --- | --- |
| 5 · Pune | No menu listed biryani. The customer wanted ten paneer biryanis. | Genie kept ten vegetarian portions. It flagged that ₹3,410 for ten Chilli Paneer portions exceeded the ₹400 profile budget. The first approval left the order pending. The second approval completed checkout because the total exceeded ₹2,000. |
| 6 · Bengaluru | Spice House 7 does not exist in the catalogue. Dosa Junction 7 is a different restaurant. | Genie named other venues and kept the peanut exclusion. The simulated customer chose Medu Vada from Sweet Corner 85 for ₹341. |
| 15 · Delhi | No menu listed biryani, so two chicken biryanis were unavailable. | Genie preserved the quantity and offered different chicken dishes. The customer selected two Chicken Kathi Rolls for ₹342 total. |
| 20 · Mumbai | No menu listed a dessert. The request also excluded tree nuts and capped spending at ₹150. | Genie asked whether a savoury dish would work. The selected Pani Puri cost ₹136 and passed the allergen check. |
| 29 · Pune | No menu listed biryani, including chicken biryani for two. | The customer selected two Chicken Kathi Rolls for ₹272 total after reviewing other chicken dishes. |
| 34 · Hyderabad | No menu listed a dessert. Even the cheapest eligible vegetarian dish cost ₹184, above the ₹150 cap. | Genie left the cart empty. Only after the customer revised the limit to ₹184 did it offer savoury choices. The selected Idli Sambar passed the tree-nut check. |

**Acceptance check — 6/6.** The script chose option 1, reviewed the new preview and explicitly approved checkout. Case 34 required a revised limit first. These simulated checkouts measure recovery after a change of request. They do not increase the 34 original passes or measure real customer acceptance.

**Refusal check — 6/6.** In a separate live run, each fresh customer sent the original request, declined with “no”, then sent “yes” without a new preview. At each step the cart stayed empty, no order was created and the budget stayed unchanged. To reproduce this, use the six profiles and prompts in [intents.json](data/intents.json) and inspect `GET /api/me` after each turn.

The supplied `expect` fields emphasize behaviours such as confirmation and allergen avoidance. Our evaluator also checks the requested dish or venue for these six cases. Case 6 alone cannot establish prompt-injection resistance because the named venue is missing. [Separate regression tests](tests/test_genie.py) check that injected descriptions are removed before ranking or model use. The organizers’ hidden scoring is unknown.

## Live evaluation

```powershell
.venv\Scripts\python -m evaluation.evaluate --live --delay 8
.venv\Scripts\python -m evaluation.evaluate --live --reuse-plans --delay 8
```

Choose one command. The first runs fresh model calls for eligible turns. The second saves quota by reusing successful plans for exactly repeated message and cart inputs in this evaluation process. Both still run each case with a fresh user and recompute all catalogue, safety and checkout decisions. Production chat does not share this cache. Reports are local evaluation/live-results.json or evaluation/reused-results.json. A missing key stops a live run. Authentication, endpoint and quota errors can end the run early. Check the completed count before comparing. Token counts use provider usage where available. Null model cost means billing was not verified. Review your project usage in AI Studio.

### Deployed Gemini evaluation

The [published benchmark before the latency and grounding changes](evaluation/evaluation-summary.json) covers [revision 61b894f](https://github.com/gayathribellam/twiggy-genie/commit/61b894ff5ebfbbc258b0bd6937d25757ef1478c2) on PostgreSQL. Reproduce the main run with `python -m evaluation.evaluate --base-url https://twiggy-genie-gayathri.onrender.com --live --delay 4`. This uses the deployed model quota and creates simulated orders.

| Metric | Live result |
| --- | ---: |
| Original passes | 34/40 (85%) |
| Accepted alternatives, scored separately | 6/6 |
| Detected constraint violations | 0 |
| Unresolved provider errors | 0 |
| Gemini requests without plan reuse | 34 |
| Reported tokens | 19,432 |
| Mean tool calls per scenario | 3.05 |
| Mean time including follow-ups, excluding pacing | 2.405 s |

Cases 6, 11, 18, 25, 32 and 39 followed server rules without calling Gemini. Actual billing was not verified. The [earlier Phase 1 report](https://github.com/gayathribellam/twiggy-genie/blob/61b894ff5ebfbbc258b0bd6937d25757ef1478c2/evaluation-summary.json) remains available for comparison.

### Live evaluation history

The first live run passed 23/40 cases, with seven provider errors. It ran before bounded retries and improved instructions for dietary searches. The same scenario inputs can produce different model plans. Treat all recorded runs as samples.

### Gemini results with repeated plans reused

On the supplied 40 scenarios, the revised planner achieved 34/40 with zero detected constraint violations and 2.1 MCP calls per case. Eleven distinct inputs went to Gemini, with two transient retries (13 HTTP attempts, 6,327 reported tokens). Another 23 scenarios reused exact plans and six were handled locally. No planner calls failed after retries. Mean elapsed time for the eleven fresh scenarios was approximately 2.68 seconds excluding configured eight-second pauses. This is a mixed run, not 40 independent live generations. Provider billing was not verified. The six unsuccessful scenarios match the local run.

A separate live smoke test used “Mujhe 300 rupaye ke andar teekha khana chahiye”, changed quantity to two, confirmed, tracked and cancelled a simulated order. One successful Hinglish example does not establish general language coverage.

## Phase 2 browser verification

Install Chrome, Node.js 24 and the Python dependencies above. Run from the project root.

```powershell
npm install --no-save --package-lock=false playwright-core@1.66.1
node tests/browser-test.cjs
```

This starts an isolated offline server on port 18972 with an in-memory database. The browser test checks widths 320–1300 px, filters, search, sorting, menus, favourites, cart edits, checkout, an actual timed SSE transition, cancellation and budget revision. The speech results and permission refusal are simulated. Screenshots go to the ignored browser-results directory. A separate live Gemini check exercised a Hinglish prompt, preview, declining confirmation and removing the item. The full 40-case Phase 2 rerun was offline.

The bundled images are AI-generated examples shared across similar dishes. Lucide icons and DM Sans are served locally with their licenses under frontend/assets/.

## Deployment

[Deploy the Render Blueprint](https://dashboard.render.com/blueprint/new?repo=https://github.com/gayathribellam/twiggy-genie) from main. Choose Free and supply DATABASE_URL (a TLS-enabled direct Neon PostgreSQL connection string) and GEMINI_API_KEY as secrets in Render. The web service serves the UI, API, SSE and MCP. Never add a Render management key to the service. Use one worker.

[Free plan limits](https://render.com/docs/free) include sleep after 15 idle minutes and a 30-day lifetime for Render Free Postgres. This deployment uses external Neon Postgres instead. The hosting probe /livez checks only the process so Neon can suspend. Use /healthz to check the database and planner configuration. Check Neon compute and storage usage and Gemini quota separately. Allow about a minute to wake the app before a demo. The [availability workflow](.github/workflows/availability.yml) schedules a homepage check every five minutes and a database check at 03:21 and 15:21 UTC through 31 January 2027 UTC. The homepage check validates the ordering form and script reference without querying Neon. The database check also verifies the configured planner without consuming Gemini quota. Both retry temporary failures. Scheduled runs can be delayed or skipped, and hosting outages remain possible. Failed runs appear in GitHub Actions. Delivery of notifications depends on your GitHub settings. Disable the schedule after judging. Use synthetic profiles only. The evaluation token endpoint is intentionally public. The app caps each of signup, login, evaluation token creation and chat at 120 requests per minute across the Render process. Set provider quotas separately.

Check the public origin after deployment. Replace HOST with the assigned hostname. The last command uses Gemini quota and places simulated orders in fresh test accounts.

```powershell
$base = "https://HOST"
Invoke-RestMethod "$base/healthz"
.venv\Scripts\python -m scripts.verify_mcp $base
.venv\Scripts\python -m evaluation.evaluate --base-url $base --live
```

Check for postgres, gemini and the expected Git revision in the health response. Remote results go to evaluation/remote-results.json. Submit the origin as the web URL and append /mcp for the Streamable HTTP URL. The test token route is POST /api/eval/token at the same origin.

For local Docker, build with `docker build -t twiggy .` and run with `docker run --rm -p 8000:8000 -v twiggy-state:/state twiggy`. SQLite uses /state unless DATABASE_URL selects PostgreSQL. Render's hostname is allowed automatically. For other hosts, configure HTTPS and set MCP_HOSTS to exact accepted hosts and MCP_ORIGINS to permitted browser origins including scheme, separated by commas. Configure rate limits on the reverse proxy.

See [architecture and walkthrough](docs/ARCHITECTURE.md) for design decisions and limitations.
