# Provider Rate-Limit Feedback

An offline `429`-then-success scenario. The scripted adapter returns a
`RateLimitException` with a 25 ms provider hint. `RetryInterceptor` waits for
that hint and retries once. There is no provider key or network request.

Run with the in-repository SDK by using `node scripts/run-examples.mjs
--example 51 --java` from the repository root.
