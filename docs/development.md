# Run and deploy Twiggy Genie

[← Project overview](../README.md)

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

Use Streamable HTTP at `https://twiggy-genie-gayathri.onrender.com/mcp` with a bearer token from `POST https://twiggy-genie-gayathri.onrender.com/api/eval/token`. Allow about a minute for free hosting to wake up.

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

## Deployment

[Deploy the Render Blueprint](https://dashboard.render.com/blueprint/new?repo=https://github.com/gayathribellam/twiggy-genie) from main. Choose Free and supply DATABASE_URL (a TLS-enabled direct Neon PostgreSQL connection string) and GEMINI_API_KEY as secrets in Render. The web service serves the UI, API, SSE and MCP. Never add a Render management key to the service. Use one worker.

[Free plan limits](https://render.com/docs/free) include sleep after 15 idle minutes and a 30-day lifetime for Render Free Postgres. This deployment uses external Neon Postgres instead. The hosting probe /livez checks only the process so Neon can suspend. Use /healthz to check the database and planner configuration. Check Neon compute and storage usage and Gemini quota separately. Allow about a minute to wake the app before a demo. The [availability workflow](../.github/workflows/availability.yml) schedules a homepage check every five minutes and a database check at 03:21 and 15:21 UTC through 31 January 2027 UTC. The homepage check validates the ordering form and script reference without querying Neon. The database check also verifies the configured planner without consuming Gemini quota. Both retry temporary failures. Scheduled runs can be delayed or skipped, and hosting outages remain possible. Failed runs appear in GitHub Actions. Delivery of notifications depends on your GitHub settings. Disable the schedule after judging. Use synthetic profiles only. The evaluation token endpoint is intentionally public. The app caps each of signup, login, evaluation token creation and chat at 120 requests per minute across the Render process. Set provider quotas separately.

Check the public origin after deployment. Replace HOST with the assigned hostname. The last command uses Gemini quota and places simulated orders in fresh test accounts.

```powershell
$base = "https://HOST"
Invoke-RestMethod "$base/healthz"
.venv\Scripts\python verify_mcp.py $base
.venv\Scripts\python evaluate.py --base-url $base --live
```

Check for postgres, gemini and the expected Git revision in the health response. Remote results go to remote-results.json. Submit the origin as the web URL and append /mcp for the Streamable HTTP URL. The test token route is POST /api/eval/token at the same origin.

For local Docker, build with `docker build -t twiggy .` and run with `docker run --rm -p 8000:8000 -v twiggy-state:/state twiggy`. SQLite uses /state unless DATABASE_URL selects PostgreSQL. Render's hostname is allowed automatically. For other hosts, configure HTTPS and set MCP_HOSTS to exact accepted hosts and MCP_ORIGINS to permitted browser origins including scheme, separated by commas. Configure rate limits on the reverse proxy.

See [architecture and walkthrough](../ARCHITECTURE.md) for design decisions and limitations.

[Verification commands and benchmark](evaluation.md)
