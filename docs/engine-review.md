# Engine review log

Findings from testing the engine against [engine-contract.md](engine-contract.md), by any agent. One row per finding.

| Date | Who | Case / property | Expected | Got | Verdict | Change |
|---|---|---|---|---|---|---|
| 2026-12-09 | mutation check | property 1 — closed section never shown | removing one of the two guards fails the test | removing only the score filter changed nothing: closed sections also get weight 0 | finding about the tests, not the engine | generators strengthened; each property now fails on a real injected bug |
