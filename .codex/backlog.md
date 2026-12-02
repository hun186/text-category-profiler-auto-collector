# Backlog
| ID | Priority | Status | Acceptance |
|---|---|---|---|
| ATEI-001 | P0 | In Progress | Destination port #2 merged 931fcf9 (61/61 tests each Ubuntu/Windows, formal zero findings); source cleanup pending caller/parity audit. |
| ATEI-002 | P0 | In Progress | Three-stage ZIP read-only inventory first; then real candidate CSV paired diff, optional metadata subset, conflict diagnostics and preservation of old rows. |
| ATEI-003 | P0 | Accepted | Immutable pair versions, backups, lock/journal, staged validation, crash injection and restore tests before explicit human-confirmed commits. |
| ATEI-004 | P1 | Accepted | Main system opt-in version exchange and effective paired snapshot; common base, conflict handling and fallback; freeze per-run. Coordinate in main repo. |
| ATEI-005 | P1 | Accepted | GUI batch Yes/No, select three ZIPs, target topic/date, stage outside corpus, exclude stage 1 link subtrees, keep stage 2 ZIP, extract stage 3; no mandatory text allowlist or per-document approval. |
| ATEI-006 | P2 | Accepted | Multi-task immutable base and delta review, three-way merge, serialize commits; no silent union/deletion. Start after single-task safety. |
