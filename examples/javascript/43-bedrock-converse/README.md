# AWS Bedrock Converse

The default run prints the local Converse request payload without making a
provider request. A live, potentially billable request requires an explicit
`GAVIO_BEDROCK_LIVE=1` opt-in plus `AWS_BEARER_TOKEN_BEDROCK`, `AWS_REGION`,
and optionally `BEDROCK_MODEL_ID`.

```bash
npm install
npm start
```

```bash
AWS_BEARER_TOKEN_BEDROCK='...' AWS_REGION='eu-west-1' \
BEDROCK_MODEL_ID='anthropic.claude-3-5-haiku-20241022-v1:0' \
GAVIO_BEDROCK_LIVE=1 npm start
```

This candidate adapter uses Bedrock bearer API keys. AWS IAM credential-chain
and SigV4 support are not included. Streaming, image input, and Prompt
Management ARNs are rejected before dispatch. Geographic inference profiles
declare their jurisdiction as a routing hint, while global profiles fail closed
for residency-scoped requests. Offline output
does not validate live provider compatibility, billing, or actual processing
geography.
