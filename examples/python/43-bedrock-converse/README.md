# AWS Bedrock Converse

This example shows the shared Bedrock Converse payload and, when explicitly
enabled, makes a real provider request. Its default run is offline and does not
read or send `AWS_BEARER_TOKEN_BEDROCK`.

From a source checkout with the v4.1 candidate SDK on `PYTHONPATH`, run:

```bash
PYTHONPATH=packages/gavio-py python3 examples/python/43-bedrock-converse/bedrock_converse.py
```

To make a live, potentially billable request, set the Bedrock bearer API key,
AWS Region and `GAVIO_BEDROCK_LIVE=1`:

```bash
export AWS_BEARER_TOKEN_BEDROCK='...'
export AWS_REGION='eu-west-1'
export BEDROCK_MODEL_ID='anthropic.claude-3-5-haiku-20241022-v1:0'
GAVIO_BEDROCK_LIVE=1 PYTHONPATH=packages/gavio-py \
  python3 examples/python/43-bedrock-converse/bedrock_converse.py
```

The first adapter scope uses bearer API keys. AWS IAM credential-chain and
SigV4 authentication are not implemented. Streaming, image input, and Prompt
Management ARNs are rejected before dispatch. A geographic inference profile
is declared as a routing hint for its named jurisdiction. A `global.` profile has unknown residency and fails
closed for scoped requests. Offline output proves local mapping only and does
not establish live model compatibility, provider billing, or residency behavior.
