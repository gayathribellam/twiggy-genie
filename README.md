# Twiggy Genie

Order a simulated meal by chat or voice. Genie checks menu options against a budget and dietary preferences, asks for confirmation and lets you follow the order. The India AI Open Round 2 catalogue has 3,000 dishes across 120 restaurants in six cities. No money changes hands and no food is delivered.

**[Open Genie](https://twiggy-genie-gayathri.onrender.com)** · [App walkthrough](docs/) · [Test results](docs/evaluation.md) · [Run locally](docs/development.md)

## Try a ₹500 vegetarian order

1. Choose Bengaluru and select **Try a vegetarian demo**. The free host may take about a minute to wake up.
2. Ask **“spicy under ₹300”**. Choose a dish and ask **“make it two”**.
3. Check the quantity and total in **Cart**. Use **Review with Genie** and confirm only if the order looks right.
4. Ask **“track my order”** or open **Orders**.

![Twiggy Genie desktop catalogue](docs/wide.jpg)

[Mobile view](docs/mobile.jpg) · [Gemini chat example](docs/chat.jpg) · [Voice controls](docs/README.md#voice-ordering)

## What if the menu has no match?

In one Pune scenario, the customer asked for ten paneer biryanis. No restaurant listed biryani. Genie offered alternatives and checked the new total before checkout.

The local evaluation passed **34 of 40 original scenarios**. Six follow-up scenarios with explicitly accepted alternatives were scored separately. [Read all six cases](docs/evaluation.md#why-six-requests-could-not-be-fulfilled) or [inspect the raw results](results.json).

## Follow an order through the project

| Stage | Files |
|---|---|
| Browse and chat | [Web interface](index.html) and [API server](server.py) |
| Interpret the request | [Planner](planner.py) and [design decisions](ARCHITECTURE.md) |
| Check menu constraints | [Catalogue logic](catalogue.py) and [demo data](data/) |
| Save cart and order state | [Storage](storage.py) |
| Repeat the scenarios | [Evaluation runner](evaluate.py) and [verification guide](docs/evaluation.md) |

## Run locally

Use Python 3.13 from the repository root. The local parser works without a Gemini key.

```bash
python -m pip install -r requirements.txt
python -m uvicorn server:app --port 8000
```

Open [the local app](http://127.0.0.1:8000). See the [developer guide](docs/development.md) for Windows setup, Gemini and deployment.

[API documentation](https://twiggy-genie-gayathri.onrender.com/docs) · [MCP client setup](docs/development.md#connect-an-mcp-client) · [Service health](https://twiggy-genie-gayathri.onrender.com/healthz)
