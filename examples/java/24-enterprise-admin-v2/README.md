# 24 · Enterprise Admin v2 (Java)

Starts the local control plane with its deterministic demo seed, then uses the
Java `ControlPlaneClient` to load the approved runtime policy, rollout, and
budget configuration. The server and its temporary state are stopped when the
example exits.

```bash
mvn -q compile exec:java
```

Requires Node.js to start the in-repository control plane. No API key, external
service, or network access is required.
