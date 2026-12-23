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
.venv\Scripts\python -m uvicorn server:app --port 8000
```

Open [Genie](http://127.0.0.1:8000). Create a Bengaluru vegetarian profile with a peanut restriction. Try “spicy under ₹300”, “make it two”, “yes”, then “track my order”. Review the new total before accepting a budget increase. Use “cancel order” before dispatch. If several orders are active, specify “cancel order #” followed by the ID shown under Orders. Use “track order #” with the same ID to check one particular order. “My usual” repeats the latest non-cancelled order for review. If you add new restrictions to a repeat request, Genie asks for clarification before changing the cart.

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

To verify a running server from a second terminal, run `.venv\Scripts\python verify_mcp.py http://127.0.0.1:8000`. For a deployment, substitute your own HTTPS origin. This creates a fresh test user, calls all eight tools through the official Python client, places and cancels a simulated order and checks missing and replayed confirmations.

Choose an available dish from search. Use mode set and quantity zero to remove it. Show the preview and wait for affirmative consent. Only send approve_budget=true after approval. If second_confirmation_required is true, ask again before retrying with confirm_again=true.

## Verification

```powershell
.venv\Scripts\python -m pytest -q
.venv\Scripts\python evaluate.py
```

The integration test uses the official MCP ClientSession over an in-process HTTP transport. It checks the tool list, authentication, isolation, blocked dishes, stale confirmations, two-step approval, replay and cancellation.

The suite has 4,405 separately collected cases. Three tests exercise temporary model outages and quota errors. On HTTP 502, 503 or 504, Gemini planning can retry after one second and then three seconds. HTTP 429 stops immediately. Retries never replay a commerce operation. The original 73 cover offer selection, refusal, expiry, cross-user isolation, budget revision and swaps. The boundary tests compare all 3,000 records against 36 combinations of diet and excluded allergens, cover all six cities, check every closed venue, and submit ten concurrent attempts on one approval. The API requires a positive integer budget, integer quantities and boolean approval flags. Chat carries explicit price limits, diet, exclusions and deadlines into replacement searches. Other checks cover logout, session ownership, expiry, search accuracy, exclusions, injection removal and multi-turn budgets.

The additional 4,329 cases in `test_matrix.py` run in-process HTTP requests with fresh synthetic users and offline planning. They cover 3,000 individual dish additions, 444 menu checks, 600 filter boundaries, 111 checkout sequences, 96 multi-turn conversations, 36 seeded cart sequences, 30 authorization checks and 12 malformed profiles. Expected menu and search IDs come from the source JSON. Counts include parameterized variants. For a quick regression run, use `python -m pytest test_genie.py test_boundaries.py -q`.

Run `python check_load.py` separately to start a disposable loopback server with an in-memory database. It runs 20 concurrent customers through 10 cart edits each and races 20 requests against one confirmation. The output reports local latency and request count. It does not measure hosted capacity or use Gemini.

The local evaluation runs all 40 supplied requests through the chat HTTP endpoint with fresh profiles and simulated yes replies. It disables model calls. [Recorded results](results.json) cover the deterministic path only.

| Metric | Local run |
| --- | ---: |
| Tasks passed | 34/40 (85%) |
| Detected constraint violations | 0 |
| Mean tool calls per scenario | 3.05 |
| Mean elapsed time per scenario | 37.1 ms |
| Model cost | ₹0 |

These are in-process measurements including cart checks and follow-up turns. The harness checks preview, placement, selected refusal or clarification outcomes, profile restrictions and specified price caps. It independently reads source records to check diets, allergens, availability and totals, verifies selected dish and quantity requirements, and compares the placed order with the preview. It cannot certify real-world safety or judge all conversation quality. Several scenarios repeat across cities. Hidden tests have not run.

### Alternative recommendations

An unavailable request never counts as an original success just because another meal is available. The offline run had 34 original passes and six separate completed checkouts after simulated changes. The harness checks every offered dish against the source data and verifies that the cart stays unchanged until the customer chooses. It then simulates choosing option 1 and approving the preview, including a second yes above ₹2,000. Acceptance is scripted, not a measure of real customer preferences.

| Case | Reason and follow-up |
| --- | --- |
| 5 | Pune has no paneer biryani. Offer ten portions of other paneer dishes, flag the saved budget and require two confirmations above ₹2,000. |
| 6 | Spice House 7 is absent. Show the actual alternative restaurants in Bengaluru and respect the peanut restriction. |
| 15 and 29 | Preserve two portions and suggest other chicken dishes in Delhi and Pune. |
| 20 | No eligible Mumbai dessert under ₹150. Label the ₹136 snacks as savoury alternatives. |
| 34 | No eligible vegetarian meal at ₹150 in Hyderabad. Show the ₹184 minimum. The simulated user explicitly changes the limit before viewing different dishes. |

Try “a dessert under 150” with a vegetarian Hyderabad profile. Enter “budget ₹184” to see other available dishes. Choose a numbered option, or decline with “no”. An option is valid for five minutes. A selection only previews the order. The saved profile budget is unchanged. When a chat request sets a lower cap, that cap stays with the cart during quantity edits. A preview above the effective budget requires explicit approval. Checkout or emptying the cart clears the temporary cap.

## Live evaluation

```powershell
.venv\Scripts\python evaluate.py --live --delay 8
.venv\Scripts\python evaluate.py --live --reuse-plans --delay 8
```

Choose one command. The first runs fresh model calls for eligible turns. The second saves quota by reusing successful plans for exactly repeated message and cart inputs in this evaluation process. Both still run each case with a fresh user and recompute all catalogue, safety and checkout decisions. Production chat does not share this cache. Reports are local live-results.json or reused-results.json. A missing key stops a live run. Authentication, endpoint and quota errors can end the run early. Check the completed count before comparing. Token counts use provider usage where available. Null model cost means billing was not verified. Review your project usage in AI Studio.

### Phase 1 live evaluation without reuse

[Per-case report](evaluation-summary.json) from `python evaluate.py --live --delay 4` with Gemini 3.5 Flash-Lite. All 40 cases ran. The original rubric recorded 34 passes (85%). The six remaining scenarios completed a separate alternative checkout after simulated acceptance. Case 34 required a new budget. These follow-ups do not change the original score.

The run recorded zero detected violations and zero unresolved provider errors. There were 34 new plans (34 HTTP attempts including retries), six locally handled cases, 19,456 reported tokens, 3.05 mean MCP calls and 2.87 seconds per scenario including follow-ups and excluding inter-case pauses. Actual cost was not verified. Hidden tests have not run.

### Live evaluation history

The first live run passed 23/40 cases, with seven provider errors. It ran before bounded retries and improved instructions for dietary searches. The same scenario inputs can produce different model plans. Treat all recorded runs as samples.

### Gemini results with repeated plans reused

On the supplied 40 scenarios, the revised planner achieved 34/40 with zero detected constraint violations and 2.1 MCP calls per case. Eleven distinct inputs went to Gemini, with two transient retries (13 HTTP attempts, 6,327 reported tokens). Another 23 scenarios reused exact plans and six were handled locally. No planner calls failed after retries. Mean elapsed time for the eleven fresh scenarios was approximately 2.68 seconds excluding configured eight-second pauses. This is a mixed run, not 40 independent live generations. Provider billing was not verified. The six unsuccessful scenarios match the local run.

A separate live smoke test used “Mujhe 300 rupaye ke andar teekha khana chahiye”, changed quantity to two, confirmed, tracked and cancelled a simulated order. One successful Hinglish example does not establish general language coverage.

## Phase 2 browser verification

Install Chrome, Node.js 24 and the Python dependencies above. Run from the project root.

```powershell
npm install --no-save --package-lock=false playwright-core@1.66.1
node browser-test.cjs
```

This starts an isolated offline server on port 18972 with an in-memory database. The browser test checks widths 320–1300 px, filters, search, sorting, menus, favourites, cart edits, checkout, an actual timed SSE transition, cancellation and budget revision. The speech results and permission refusal are simulated. Screenshots go to the ignored browser-results directory. A separate live Gemini check exercised a Hinglish prompt, preview, declining confirmation and removing the item. The full 40-case Phase 2 rerun was offline.

The bundled images are AI-generated examples shared across similar dishes. Lucide icons and DM Sans are served locally with their licenses under assets/.

## Deployment

[Deploy the Render Blueprint](https://dashboard.render.com/blueprint/new?repo=https://github.com/gayathribellam/twiggy-genie) from main. Check that both resources show Free. Supply GEMINI_API_KEY as a secret in Render. The Blueprint connects a private PostgreSQL database to the same web service that serves the UI, API, SSE and MCP. Never add a Render management key to the service. Use one worker.

[Free plan limits](https://render.com/docs/free) include sleep after 15 idle minutes and database expiry after 30 days. Allow about a minute to wake the app before a demo. Ensure the database remains active through judging. Use synthetic profiles only. The evaluation token endpoint is intentionally public. The app caps each of signup, login, evaluation token creation and chat at 120 requests per minute across the Render process. Set provider quotas separately.

Check the public origin after deployment. Replace HOST with the assigned hostname. The last command uses Gemini quota and places simulated orders in fresh test accounts.

```powershell
$base = "https://HOST"
Invoke-RestMethod "$base/healthz"
.venv\Scripts\python verify_mcp.py $base
.venv\Scripts\python evaluate.py --base-url $base --live
```

Check for postgres, gemini and the expected Git revision in the health response. Remote results go to remote-results.json. Submit the origin as the web URL and append /mcp for the Streamable HTTP URL. The test token route is POST /api/eval/token at the same origin.

For local Docker, build with `docker build -t twiggy .` and run with `docker run --rm -p 8000:8000 -v twiggy-state:/state twiggy`. SQLite uses /state unless DATABASE_URL selects PostgreSQL. Render's hostname is allowed automatically. For other hosts, configure HTTPS and set MCP_HOSTS to exact accepted hosts and MCP_ORIGINS to permitted browser origins including scheme, separated by commas. Configure rate limits on the reverse proxy.

See [architecture and walkthrough](ARCHITECTURE.md) for design decisions and limitations.
