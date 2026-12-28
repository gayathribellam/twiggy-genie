# Architecture and walkthrough

The browser sends chat turns to FastAPI. The agent calls FastMCP's in-process tool registry. External clients reach that same registry through the stateless Streamable HTTP endpoint. HTTP commerce routes also use the registry. Each tool reads the authenticated user from request context.

## State and trust

The startup loader indexes the supplied JSON by original ID and discards restaurant descriptions before any ranking or model calls. Signup stores a salted scrypt password hash. A random bearer token maps to one user via a stored SHA-256 digest. SQLite locally or PostgreSQL on Neon stores profile, cart, preview and order history as one JSON document per user. A synchronous transaction protects each tool mutation. Multi-tool chat turns are not atomic. Use one process for this prototype.

Only the server computes price and ETA. Travel time uses Haversine distance at an assumed 20 km/h. Without coordinates, the user's location defaults to the mean restaurant coordinates in their city. Typed addresses are stored but not geocoded. The slowest item determines cart ETA. Availability follows is_open. The simulator advances every 30 seconds when queried. The browser uses a fetch-based SSE connection while orders are active, with the bearer token in a request header. The server checks session validity and status every two seconds, sends changes and closes when all orders are terminal. The browser refreshes state and reconnects on interruptions.

## Why enforce confirmation in code?

The backend binds a five-minute random ID to the user's current cart snapshot and authenticated session. Chat only accepts a yes for a preview marked for chat. Editing invalidates it. Placement rechecks the snapshot, budget and eligibility, then consumes the ID in the transaction. Above ₹2,000 the first placement attempt records a pending second approval. External clients must collect genuine user consent before sending approval flags. The server cannot verify what an external assistant actually showed its user.

## When to ask versus act

An ambiguous request or an edit without a target prompts a question. Search ranks eligible matches by rating, ETA and price. A matching item enters the cart for review. Explicit affirmative turns can place an order only with a pending preview. A new request invalidates that preview. Gemini proposes a typed meal plan. Only server code chooses and executes MCP operations. The model cannot propose checkout, confirmation or cancellation. Chat streams tool events followed by chunks of the assembled reply.

## Limits worth demonstrating

The local vocabulary is finite. Multi-item swaps, arbitrary preferences and follow-up edits are limited. A swap targets a single item, preserves quantity and can require lower spice. Free-text exclusions are weaker than saved profile checks. Use the dataset's allergen labels (peanut, tree_nut, gluten, dairy, soy, egg, shellfish). No catalogue can guarantee real-world allergen safety. Recall skips cancelled orders. Online logout revokes the current token. Offline logout only clears the browser copy. Production abuse controls, hosted client validation and broader conversational testing remain future work.

## Why a single service?

At 3,000 static dishes, exact price comparisons and set membership are easy to inspect. A vector search index would still require exact eligibility checks. Splitting orders, identity and MCP into independent services would add network failures to checkout and require coordinating state across services. This single-process design lets one developer trace a turn and test the real handlers locally. The cost is a shared failure domain. Synchronous catalogue scans and database writes compete with other requests. If concurrent orders grow, first measure latency and move mutable state to normalized PostgreSQL tables. Split a service only when it needs independent scaling or ownership.

## Reading order

| File | What to follow |
| --- | --- |
| frontend/index.html | Accessible forms, navigation, catalogue and sliding panel. |
| frontend/assets/app.js | Catalogue ranking, chat events, voice input and output, cart operations and delivery SSE. |
| frontend/assets/style.css | Responsive layouts, cards and photo crops. |
| tests/browser-test.cjs | Headless Chrome integration test with a disposable server. |
| backend/server.py | Follow chat → respond → call_tool → preview_order → place_order. Compare with /mcp and the HTTP tools route. |
| backend/planner.py | Sends one structured planning request to Gemini, validates the response and reports model usage or errors. |
| backend/catalogue.py | Inspect safe, item, eta and cart. These enforce profile eligibility and compute totals using catalogue prices. |
| data/restaurants.json | Restaurant IDs, opening flags, positions and untrusted descriptions. |
| data/dishes.json | Dish IDs, restaurant links, preparation times, prices, diets and allergens. |
| data/intents.json | Scenario profiles, utterances and expected outcomes. Used only for evaluation. |
| scripts/verify_mcp.py | Exercises the eight tools over a real HTTP connection to a running Twiggy instance. |
| tests/test_genie.py | Integration and regression checks with a temporary in-memory database. |
| evaluation/evaluate.py | Drives the chat API and checks observed outcomes against source records. |
| evaluation/evaluation-summary.json | Sanitized per-case live evaluation, excluding chat text. |
| evaluation/results.json | Generated per-case results, including replies, timings and tool counts. |
| requirements.txt | Pinned Python dependencies. |
| Dockerfile | Builds a single-worker image and puts mutable state under /state. |
| .dockerignore | Limits which files enter the image build context. |
| .gitignore | Keeps local database files, environment files and virtual environments out of version control. |
| backend/storage.py | Selects SQLite or PostgreSQL. A SQLite write lock or PostgreSQL row lock protects cart and confirmation updates. |
| render.yaml | Defines a free Docker web service, external Postgres secret and lightweight liveness check. |
| README.md | Setup, test token, MCP tool examples, metrics and deployment. |
| ARCHITECTURE.md | This design rationale and walkthrough. |

## Regression to explain in the interview

The original search joined dish and venue names before matching keywords. A chicken roll at Biryani Express therefore matched chicken biryani. The original evaluation checked confirmation without checking the dish. Search now matches dish terms separately, and the evaluator checks both the dish and portion count. Delhi returns no eligible match and Hyderabad returns actual chicken biryani. The original 35/40 overstated task success.

## Gemini and checkout

The server handles exact yes/no replies before planning. For other eligible turns, planner.py sends the text and minimal cart context to Gemini 3.5 Flash-Lite through Google's OpenAI-compatible endpoint. Only the plan_meal function is advertised. Its validated actions are search, clarify, swap, set_quantity and track. The application does not send a user's session token or a confirmation ID to the model. The text users type is included, so they should never type credentials in chat. A single retry is allowed for HTTP 502, 503 or 504 during planning. Cart writes and checkout are never retried by this client.

The model does not generate the final receipt. Python uses the actual prices, item names and delivery estimate from preview_order. A provider error leaves cart contents unchanged, but any previously pending approval must be reviewed again. A successful model response means a valid plan was returned. It does not guarantee a suitable item exists.

## Competition checks before submission

1. Use a real hosted MCP client with the eval token route. Confirm the tool list, cross-user isolation, blocked items and expired or reused confirmations.
2. Demonstrate a search, quantity change, explicit yes and order tracking. Show the additional confirmation for a total above ₹2,000. Check the active cart and model trace on screen.
3. Run the supplied evaluation, inspect failures and compare against the offline baseline. Keep provider errors visible. Do not extrapolate a local run to the hidden tests.
4. Before publishing the service, configure a persistent database volume, HTTPS, access controls for model usage, quota limits and the allowed host and origin settings. GitHub publication alone does not host the server.

## When an exact match is unavailable

The server reruns the registered search tool without the original venue and dish or cuisine keywords. It keeps profile checks, explicit exclusions, spice and ETA filters, quantity, the applicable price cap and any existing restaurant constraint. Candidate ranking uses overlapping dish words, saved budget fit, rating, ETA and price. Size variants share one slot. These are heuristics, so a user may prefer to decline.

Suggestions are separate from previews. A five-minute session-bound offer holds an ordered list and cart snapshot. A numbered choice is checked against current catalogue data, then goes through add_to_cart and preview_order. A yes by itself cannot select an alternative. New cart writes and previews invalidate pending offers. If price is the blocker, a second read finds the minimum feasible total without adding items. Only an explicit new amount reruns the alternative search under a different cap. This does not edit the profile.

## Catalogue and personalization

The public /browse route only returns open restaurants and illustrative menu data for a city. Authenticated discovery uses the search_restaurants tool. Saved IDs are written via PUT /api/saved/{dish_id} after eligibility checks. Recommendations use a transparent client-side ranking heuristic and the user's own saved dishes and order history. Cart eligibility and monetary totals stay server-side.

Voice transcription populates a text field and never submits it automatically. The actual submit action enters the same chat route as typed input. The delivery stream is separate from the streamed chat response so status updates can arrive between messages. Configure proxies to avoid buffering SSE.

## Checkout and concurrent edits

The browser displays confirmation buttons only when the server emits a structured checkout event. A clarification returned by the model cannot trigger these controls just by mentioning a phrase such as “Reply yes or no”. The backend independently validates the preview and approval. During a model request, a second client can modify the cart. Before using the plan, the server rechecks the cart and pending preview or offer and asks for a fresh review if they conflict. This is a guard for the model wait, not a transaction spanning the whole conversation.

The effective approval threshold is the lower of the profile budget and any explicit cart limit. Quantity edits retain the limit. An empty cart or completed order clears it. A cancellation must name an eligible owned order, or resolve unambiguously to a single cancellable order in chat. The MCP cancellation tool always requires the ID.

## Grounding and response time

The chat route handles a small set of simple price searches and vague requests locally. For requests that need Gemini, the planner reuses HTTP connections and limits the entire planning attempt, including retries, to 14 seconds. This deadline excludes hosting startup, database work and network time between the user and the app.

The server checks model suggestions against request words and known aliases, prefers full catalogue dish names over partial matches, and asks for clarification when a proposed change lacks support. The server supplies clarification text so model output cannot falsely announce a completed order. Read-only operations still lock the user state for consistency but skip the database update when the serialized state is unchanged.


## Database availability

Render hosts the single application worker. It reads the direct Neon Postgres connection from the DATABASE_URL secret. After 30 seconds of inactivity, the worker probes the connection before the next statement or transaction and reconnects on a failed probe. It never retries a write or reconnects inside a transaction. A connection failure during a transaction can still surface as an error to the caller.

Render uses GET /livez for frequent process checks. GitHub Actions checks the public ordering page every five minutes during judging. Twice daily it also calls GET /healthz to query Postgres and verify the configured planner. Probes stop on 1 February 2027 UTC. It does not test provider quota or place orders. Free hosting can still take time to wake.
