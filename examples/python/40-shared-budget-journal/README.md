# Shared strict-budget journal (Python)

This offline example persists a USD 0.30 reservation, reopens the journal with
a new store instance, and settles a synthetic USD 0.20 actual. The journal
format is shared by the JavaScript, Python, and Java SDKs.

Run the complete local demonstration from the repository root:

```bash
PYTHONPATH=packages/gavio-py python examples/python/40-shared-budget-journal/shared_budget_journal.py
```

To share one journal across SDKs, use the same absolute local path and
reservation ID for each phase:

```bash
node examples/javascript/40-shared-budget-journal/shared-budget-journal.mjs /tmp/gavio-budget.journal demo-run-1 reserve
python examples/python/40-shared-budget-journal/shared_budget_journal.py /tmp/gavio-budget.journal demo-run-1 settle
cd examples/java/40-shared-budget-journal
mvn -q compile exec:java -Dexec.args="/tmp/gavio-budget.journal demo-run-1 status"
```

Use a fresh reservation ID for each run. The file store is scoped to a
same-host local POSIX filesystem. It does not claim network-filesystem or
multi-host safety, and it fails closed on a stale lock. Each operation replays
and validates the journal, so latency grows with record count. There is no
automatic compaction. No provider is called.
