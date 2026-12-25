# Shared strict-budget journal (Java)

This offline example persists a USD 0.30 reservation, reopens the journal with
a new store instance, and settles a synthetic USD 0.20 actual. The journal
format is shared by the JavaScript, Python, and Java SDKs.

Run the complete local demonstration from this directory:

```bash
mvn -q compile exec:java
```

To inspect a journal written by another SDK, use the same absolute local path
and reservation ID:

```bash
mvn -q compile exec:java -Dexec.args="/tmp/gavio-budget.journal demo-run-1 status"
```

Java also accepts the `reserve` and `settle` phases with the same three
arguments.

The file store is scoped to a same-host local POSIX filesystem. It does not
claim network-filesystem or multi-host safety, and it fails closed on a stale
lock. Each operation replays and validates the journal, so latency grows with
record count. There is no automatic compaction. No provider is called.
