# MCP governance across replicas (JavaScript)

This offline example creates two independent Gavio replica configurations with
the same MCP allow-list, then interleaves allowed and denied scripted calls.
Each call gets a fresh `InterceptorContext`. Audit records from both replicas
go to one collecting sink and contain MCP identifiers, actions, and redaction
categories only.

```bash
npm install
npm start
```

The example does not start a model, MCP server, or network load balancer. It
demonstrates request-state isolation between two interceptor configurations.
Production replicas need the same policy revision and an application-owned
shared audit sink. Gavio does not synchronize policy changes or create one
global hash chain across replicas.
