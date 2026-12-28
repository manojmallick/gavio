# Policy routing and fallback

This example uses scripted provider adapters and an offline Inspector. A
routingKey makes the weighted selection repeatable across SDKs. The policy
filters an over-limit cost estimate, selects a weighted primary route, then
falls back after a scripted 429 response. Every attempt stays inside the
Gateway executor, where request residency is enforced.

Run it from the repository root with Python 3.10 or newer:

    PYTHONPATH=packages/gavio-py python3 examples/python/46-policy-routing/policy_routing.py

The printed Inspector data includes the selected route, selection reason,
eligible and excluded routes, and per-attempt route IDs. Costs in this example
are operator estimates used for selection. They do not reserve or establish
provider billing. The fixture adapters never call a model or network service.
