# AWS Bedrock Converse

This example prints the local Converse request payload by default and makes no
provider call. A live, potentially billable request requires an explicit
`GAVIO_BEDROCK_LIVE=1` opt-in, `AWS_BEARER_TOKEN_BEDROCK`, and `AWS_REGION`.

From a source checkout with the v4.1 Java modules installed locally, run:

```bash
mvn -q compile exec:java
```

```bash
AWS_BEARER_TOKEN_BEDROCK='...' AWS_REGION='eu-west-1' \
BEDROCK_MODEL_ID='anthropic.claude-3-5-haiku-20241022-v1:0' \
GAVIO_BEDROCK_LIVE=1 mvn -q compile exec:java
```

The adapter uses Bedrock bearer API keys. AWS IAM credential-chain and SigV4
authentication are outside this scope. Streaming, image input, and Prompt
Management ARNs are rejected before dispatch. Geographic profiles declare
their jurisdiction as a routing hint and global profiles fail closed for
residency-scoped calls. Offline output does not certify
provider compatibility, billing, or processing geography.
