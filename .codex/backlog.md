# Backlog
| ID | Priority | Status | Acceptance |
|---|---|---|---|
| ATEI-001 | P0 | In Progress | Port upstream read-only engine + tests; verify Windows/Linux CI, exact-head formal review, then cross-repo parity/compatibility before removal. |
| ATEI-002 | P0 | Accepted | Single-task paired baseline read-only plan/diff, parse real candidate output formats; diagnostics and preservation of old rows. |
| ATEI-003 | P0 | Accepted | Immutable pair versions, backups, lock/journal, staged validation, crash injection and restore tests before explicit human-confirmed commits. |
| ATEI-004 | P1 | Accepted | Main system opt-in version exchange and effective paired snapshot; common base, conflict handling and fallback; freeze per-run. Coordinate in main repo. |
| ATEI-005 | P1 | Accepted | GUI batch Yes/No, conflict-only manual actions, safe text ingestion plan and transaction; no manual CSV paste required. |
| ATEI-006 | P2 | Accepted | Multi-task immutable base and delta review, three-way merge, serialize commits; no silent union/deletion. Start after single-task safety. |
