# Twiggy Genie walkthrough

[← Project overview](../README.md)

[Run locally](development.md) · [Connect an MCP client](development.md#connect-an-mcp-client) · [Test results](evaluation.md) · [Deploy](development.md#deployment)

## Explore the app

Choose a city before signing in. Guests see the full open catalogue for that city, including non-vegetarian options. Sign in or select **Try a vegetarian demo** for a temporary user with a ₹500 budget and no allergen exclusions. Once signed in, the menu uses the profile city, diet and allergen labels. Tap a dish name to inspect its ingredients of concern, or a restaurant to browse its menu. Save favourites with the heart. Recommended picks use rating, local time, budget, saved items and past orders.

Use **Cart** to adjust quantities and **Review with Genie** for confirmation. The **Orders** panel shows simulated progress, cancellation while eligible and repeat ordering. Delivery changes appear automatically in chat through an authenticated server-sent event stream. No real courier is tracked.

### Voice ordering

In **Chat**, choose English (India) or Hindi and tap the microphone. Check the editable transcript before sending. Turn on **Read aloud** for spoken replies. These controls use the browser's speech APIs. Voice availability and language quality depend on the browser, operating system, microphone permissions and connection. Recognition may send audio to a browser provider. Use localhost or HTTPS and demo data. Typing always remains available. The app does not store raw audio.

[Desktop catalogue](wide.jpg) · [Mobile view](mobile.jpg) · [Gemini conversation](chat.jpg)
