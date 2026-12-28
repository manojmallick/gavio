# Policy routing and fallback

The fixture adapters keep this example offline. A routingKey makes weighted
selection repeatable across SDKs. The router filters the over-limit estimate,
selects a primary route, and falls back after a scripted 429. Each call goes
through the Gateway executor, including its request residency check.

    npm install
    npm start

Inspector output includes route selection, reasons, eligibility, and per-attempt
route IDs. The configured costs are caller estimates for selection and do not
reserve or establish provider billing.
