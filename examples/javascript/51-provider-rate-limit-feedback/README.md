# Provider Rate-Limit Feedback

An offline `429`-then-success scenario. The scripted adapter returns a
`RateLimitError` with a 25 ms provider hint. `retryInterceptor()` waits for that
hint and retries once. There is no provider key or network request.

Run with the in-repository SDK by using `node scripts/run-examples.mjs
--example 51 --javascript` from the repository root.
