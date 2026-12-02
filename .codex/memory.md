# Memory
## Current Focus
ATEI-002: unified in-memory task preview; Hosted CI/formal review pending. Next correlate real task identities and stage safe archive plan.
## Recent Outcomes
- #5 merged e966033df6ccf6c0ffc57a7e5c1eced35048dc0f (HEAD cd83846, 93/93 each OS, formal zero findings, one P2 resolved). Independent bounded STORED/DEFLATED EOF, CRC, size checks; unsupported formats fail closed.
- #4 merged 0bc033e (81/81 each OS, formal zero findings, two replay defects resolved). Optional metadata, legacy blank hierarchy preserved, no implicit edits. #3 ZIP inventory merged 2f4260c; #2 read-only port merged 931fcf9; main #386 merged 4f9ae0d. Source cleanup pending compatibility audit.
- User-confirmed stage 1 link-only subtrees excluded, stage 2 raw ZIP kept, stage 3 cleaned TXT extracted; no training allowlist or per-article approval. Legacy scanner unchanged. Recent case corrections must not be revived from stale main.
- Current PR joins verified candidate bytes to shared paired delta, checks exact cleaned labels against preview graph, binds archive and taxonomy hashes. Same-task identity, actual archive staging/publication, dual-table commit/recovery, GUI, sync and multibranch merge not implemented.
