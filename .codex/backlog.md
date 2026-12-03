# Backlog
| ID | Priority | Status | Acceptance |
|---|---|---|---|
| ATEI-001 | P0 | In Progress | Destination port #2 merged 931fcf9 (61/61 tests each Ubuntu/Windows, formal zero findings); source cleanup pending caller/parity audit. |
| ATEI-002 | P0 | In Progress | #3/#4/#5 merged (ZIP inventory, paired delta, verified ZIP payload; #5 full 93/93 each OS, formal zero findings). #6 unified preview merged fefe3a0 (100/100 each OS, zero findings). #8/#9/#10/#11/#12 merged, full preview GUI; isolated temporary staging merged #13 3cdc0cc (155 tests each OS, formal clean). Next member destination verification refinements, durable staging/recovery and paired transaction. |
| ATEI-003 | P0 | In Progress | Content-addressed exact-byte pair backup merged #14 91b3ccb (167 tests each OS, formal clean); pure additive materialization pending CI/review; immutable pair versions, backups, lock/journal, staged validation, crash injection and restore tests before explicit human-confirmed commits. |
| ATEI-004 | P1 | Accepted | Main system opt-in version exchange and effective paired snapshot; common base, conflict handling and fallback; freeze per-run. Coordinate in main repo. |
| ATEI-005 | P1 | In Progress | User requested early read-only GUI and double-click BAT; merged #7 9e3cbc4 (104/104 each OS, Windows BAT/Tk smoke passed, zero findings), no apply. Later GUI batch Yes/No, select three ZIPs, target topic/date, stage outside corpus, exclude stage 1 link subtrees, keep stage 2 ZIP, extract stage 3; no mandatory text allowlist or per-document approval. |
| ATEI-006 | P2 | Accepted | Multi-task immutable base and delta review, three-way merge, serialize commits; no silent union/deletion. Start after single-task safety. |
