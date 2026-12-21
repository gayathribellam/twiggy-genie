# Architecture and walkthrough

The browser sends chat turns to FastAPI. The agent calls FastMCP's in-process tool registry. External clients reach that same registry through the stateless Streamable HTTP endpoint. HTTP commerce routes also use the registry. Each tool reads the authenticated user from request context.

## State and trust

The startup loader indexes the supplied JSON by original ID and discards restaurant descriptions before any ranking or model calls. Signup stores a salted scrypt password hash. A random bearer token maps to one user via a stored SHA-256 digest. SQLite stores profile, cart, preview and order history as one JSON document per user. A synchronous transaction protects each tool mutation. Multi-tool chat turns are not atomic. Use one process for this prototype.

Only the server computes price and ETA. Travel time uses Haversine distance at an assumed 20 km/h. Without coordinates, the user's location defaults to the mean restaurant coordinates in their city. Typed addresses are stored but not geocoded. The slowest item determines cart ETA. Availability follows is_open. The simulator advances every 30 seconds when queried. The browser polls every ten seconds.

## Why enforce confirmation in code?

The backend binds a five-minute random ID to the user's current cart snapshot and authenticated session. Chat only accepts a yes for a preview marked for chat. Editing invalidates it. Placement rechecks the snapshot, budget and eligibility, then consumes the ID in the transaction. Above ₹2,000 the first placement attempt records a pending second approval. External clients must collect genuine user consent before sending approval flags. The server cannot verify what an external assistant actually showed its user.

## When to ask versus act

An ambiguous request or an edit without a target prompts a question. Search ranks eligible matches by rating, ETA and price. A matching item enters the cart for review. Explicit affirmative turns can place an order only with a pending preview. A new request invalidates that preview. The optional model proposes search parameters only. It cannot invoke checkout. Chat streams tool events followed by chunks of the assembled reply.

## Limits worth demonstrating

The local vocabulary is finite. Multi-item swaps, arbitrary preferences and follow-up edits are limited. A swap targets a single item, preserves quantity and can require lower spice. Free-text exclusions are weaker than saved profile checks. Use the dataset's allergen labels (peanut, tree_nut, gluten, dairy, soy, egg, shellfish). No catalogue can guarantee real-world allergen safety. Recall skips cancelled orders. Online logout revokes the current token. Offline logout only clears the browser copy. Production abuse controls, live provider testing and hosted client validation remain future work.

## Why a single service?

At 3,000 static dishes, exact price comparisons and set membership are easy to inspect. A vector search index would still require exact eligibility checks. Splitting orders, identity and MCP into independent services would add network failures to checkout and require coordinating state across services. This single-process design lets one developer trace a turn and test the real handlers locally. The cost is a shared failure domain. Synchronous catalogue scans and SQLite writes compete with other requests. If concurrent orders grow, first measure latency and move mutable state to normalized PostgreSQL tables. Split a service only when it needs independent scaling or ownership.

## Reading order

| File | What to follow |
| --- | --- |
| index.html | Follow ask through streamed tool events, then refresh for the cart and tracking. |
| server.py | Follow chat → respond → call_tool → preview_order → place_order. Compare with /mcp and the HTTP tools route. |
| catalogue.py | Inspect safe, item, eta and cart. These enforce profile eligibility and compute totals using catalogue prices. |
| data/restaurants.json | Restaurant IDs, opening flags, positions and untrusted descriptions. |
| data/dishes.json | Dish IDs, restaurant links, preparation times, prices, diets and allergens. |
| data/intents.json | Scenario profiles, utterances and expected outcomes. Used only for evaluation. |
| test_genie.py | Integration and regression checks with a temporary in-memory database. |
| evaluate.py | Drives the chat API and checks observed outcomes against source records. |
| results.json | Generated per-case results, including replies, timings and tool counts. |
| requirements.txt | Pinned Python dependencies. |
| Dockerfile | Builds a single-worker image and puts mutable state under /state. |
| .dockerignore | Limits which files enter the image build context. |
| .gitignore | Keeps local database files, environment files and virtual environments out of version control. |
| README.md | Setup, test token, MCP tool examples, metrics and deployment. |
| ARCHITECTURE.md | This design rationale and walkthrough. |

## Regression to explain in the interview

The original search joined dish and venue names before matching keywords. A chicken roll at Biryani Express therefore matched chicken biryani. The original evaluation checked confirmation without checking the dish. Search now matches dish terms separately, and the evaluator checks both the dish and portion count. Delhi returns no eligible match and Hyderabad returns actual chicken biryani. The original 35/40 overstated task success.
