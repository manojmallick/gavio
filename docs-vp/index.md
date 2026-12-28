---
layout: home
title: Gavio — AI request runtime and inspector for production systems
description: Inspect, govern, and route AI requests with PII protection, audit trails, reliability, cost intelligence, and policy packs as composable interceptors. Same API in Python, Java, and JavaScript.

hero:
  name: Gavio
  text: AI request runtime and inspector
  tagline: "PII protection · audit trails · reliability · cost evidence · Policy Packs · Tool Runtime · Evals · Trust Packages — as composable interceptors. Same API in Python, Java, and JavaScript."
  actions:
    - theme: brand
      text: Get Started →
      link: /guide/getting-started
    - theme: alt
      text: Architecture
      link: /guide/architecture
    - theme: alt
      text: GitHub
      link: https://github.com/manojmallick/gavio

features:
  - icon: 🛡️
    title: Redact supported sensitive patterns locally
    details: When PiiGuard is registered, configured scanners can redact recognized patterns before provider dispatch. Pattern detectors can miss variants or match benign text. Redact mode restores matched values in the response. Full Inspector capture can retain content locally.
    link: /guide/interceptors#pii-guard-f-sec-01
    linkText: Detector limits and modes →
  - icon: 🔁
    title: Request runtime, not a black box
    details: Retry with backoff, fallback, timeouts, circuit breaker, and load balancing wrap every call. The Inspector shows live traces, agent graphs, replay, RED stats, a read-only production dashboard, and a v4.1.0 candidate Agent Flow timeline for model calls plus app-instrumented tool and memory work. v3.3.0 added semantic judges and task-level agent evidence. v4.0.0 shipped request-level residency, regulatory evidence artifacts, exact cost reconciliation, strict budget reservations, and progress-aware loop governance. The v4.1.0 candidate adds Bedrock, Mistral, vLLM/TGI, policy routing, and persisted cost attribution. External provider live and billing evidence remains open in the release plan.
    link: /guide/interceptors
    linkText: Production core →
  - icon: 🌐
    title: One API, three languages
    details: Python, Java, and JavaScript ship the same features at the same version — enforced by shared cross-SDK test vectors. Zero mandatory dependencies.
    link: /guide/python
    linkText: Pick your SDK →
  - icon: 🧪
    title: Zero-infra dev mode
    details: dev_mode runs the whole stack in-process with a mock provider and stdout audit. No API key, no network — write and test interceptor chains offline.
    link: /guide/getting-started
    linkText: Quickstart →
---

## Install

```bash
pip install gavio            # Python 3.10+
npm install gavio            # Node 18+
# Maven: io.github.manojmallick:gavio-core:4.1.0  (Java 17+)
```

## 30-second taste (Python, dev mode — no key)

```python
"""Gavio quickstart — PII redaction in dev mode.

Runs with zero setup: no API key, no network. Dev mode wires a mock provider
and a stdout audit sink automatically, so you can watch the whole pipeline.

    pip install gavio
    python quickstart.py
"""

import asyncio

from gavio import Gateway
from gavio.interceptors.pii import PiiGuard


async def main() -> None:
    # Dev mode = MockProvider + stdout audit, all in-process.
    gw = Gateway.builder().dev_mode(True).use(PiiGuard()).build()

    resp = await gw.complete(
        messages=[
            {
                "role": "user",
                "content": "Email jan@example.com about IBAN NL91ABNA0417164300",
            }
        ],
        agent_id="quickstart",
    )

    # The email + IBAN were redacted before the (mock) provider saw them,
    # then restored in the reply.
    print("\nReply    :", resp.content)
    print("PII found:", resp.audit.pii_entity_types)
    print("Fired    :", resp.interceptors_fired)
    print(f"Cost     : ${resp.cost_usd:.6f}   (mock = free)")
    print("Trace    :", resp.trace_id)


if __name__ == "__main__":
    asyncio.run(main())
```

The snippet comes from the [runnable Python quickstart](https://github.com/manojmallick/gavio/tree/main/examples/python/01-quickstart).
It shows two configured patterns in mock mode. It is not evidence that every
sensitive value will be detected. [JavaScript and Java →](/guide/getting-started)
