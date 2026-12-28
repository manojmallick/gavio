# Policy routing and fallback

This uses local fixture adapters. A routingKey makes weighted selection
repeatable across SDKs. The router excludes a route whose operator estimate is
over the configured limit, then falls back after a scripted 429. Each attempt
passes through the Gateway executor and request residency enforcement.

From the repository root after installing the Java reactor modules:

    mvn -q -f examples/java/46-policy-routing/pom.xml compile exec:java

The Inspector output shows the selected route, selection reason, exclusions,
and per-attempt route IDs. These estimates only constrain route selection and
do not reserve or establish billed cost.
