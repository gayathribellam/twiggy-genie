# Architecture and walkthrough

The browser sends chat turns to FastAPI. The agent calls FastMCP's in-process tool registry. External clients reach that same registry through the stateless Streamable HTTP endpoint. HTTP commerce routes also use the registry. Each tool reads the authenticated user from request context.

## State and trust

The startup loader indexes the supplied JSON by original ID and discards restaurant descriptions before any ranking or model calls. Signup stores a salted scrypt password hash. A random bearer token maps to one user via a stored SHA-256 digest. SQLite stores profile, cart, preview and order history as one JSON document per user. A synchronous transaction protects each tool mutation. Multi-tool chat turns are not atomic. Use one process for this prototype.

Only the server computes price and ETA. Travel time uses Haversine distance at an assumed 20 km/h. Without coordinates, the user's location defaults to the mean restaurant coordinates in their city. Typed addresses are stored but not geocoded. The slowest item determines cart ETA. Availability follows is_open. The simulator advances every 30 seconds when queried. The browser polls every ten seconds.

## Why enforce confirmation in code?

The backend binds a five-minute random ID to the user's current cart snapshot. Editing invalidates it. Placement rechecks the snapshot, budget and eligibility, then consumes the ID in the transaction. Above ₹2,000 the first placement attempt records a pending second approval. External clients must collect genuine user consent before sending approval flags. The server cannot verify what an external assistant actually showed its user.

## When to ask versus act

An ambiguous request or an edit without a target prompts a question. Search ranks eligible matches by rating, ETA and price. A matching item enters the cart for review. Explicit affirmative turns can place an order only with a pending preview. A new request invalidates that preview. The optional model proposes search parameters only. It cannot invoke checkout. Chat streams tool events followed by chunks of the assembled reply.

## Limits worth demonstrating

The local vocabulary is finite. Multi-item swaps, arbitrary preferences and follow-up edits are limited. A swap currently targets a single item and looks for lower spice. Free-text exclusions are weaker than saved profile checks. Use the dataset's allergen labels (peanut, tree_nut, gluten, dairy, soy, egg, shellfish). No catalogue can guarantee real-world allergen safety. Latest-order recall includes cancelled orders. Sign-out clears the browser token locally. Token revocation, production abuse controls, live provider testing and hosted client validation remain future work.
