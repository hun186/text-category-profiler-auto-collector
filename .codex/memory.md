# Memory
## Current Focus
ATEI-003 content-addressed paired backup (no committed generation), pending CI/formal review. Next additive materialization and cooperative lock/journal/recovery and publication transaction. GUI remains read-only.
## Recent Outcomes
- #13 merged 3cdc0cc2db2ad8ebafebeeb96752d6a672df1bce (HEAD f8c3cd4, 155 tests each OS, Windows GUI smoke PASS, formal zero findings).
- #12 merged affc578fdecba9d6ca84ef559ab0a9616a6bfebf (HEAD 3c9c317, 144 tests each OS and Windows BAT/Tk smoke, formal zero findings). GUI optional domain/topic/date, default ChatGPT提供 root; no guessed date. #11 merged de1d32b (139 each OS), #10 5c25471 (132), #8 4d1a6f4 (121), #9 55b551a (114), all formal clean.
- #7 merged 9e3cbc4 (104 each OS), Start_ATEI_GUI.bat in TextClassificationDatasetOptimization. #6 fefe3a0, #5 e966033d, #4 0bc033e, #3 inventory, #2 port. Main #386 merged 4f9ae0d; source cleanup pending parity/caller audit.
- User-confirmed stage1 excludes whole link container and labelled link subtrees, stage2 raw ZIP kept, stage3 cleaned TXT extracted; no mandatory training manifest/per-article approval; legacy scanner unchanged; don't revive stale case variants. Main scanner accepts labelled TXT, AI2, SQL3.
- New context-managed staging only writes private scratch outside declared scan roots/repo/archive root. Snapshots match expected hashes, repeat ZIP verification, extract selected members with actual size/CRC, copy raw unchanged, preserve member paths, cleanup on ordinary failure/exit. Requires complete caller-provided scan root list, not discovery. No formal data writes, publication, crash recovery, GUI apply, semantic or identity proof. Historical full ZIP replay and local Windows acceptance pending.

- Initial #13 Ubuntu 154 tests passed; Windows 2 failures/3 errors from lexical versus resolved source path changing PathPreviewId. Preserve selected absolute spelling for preview and snapshots; resolve distinct actual files separately for reads. Added alias regression; merged after fresh CI/review.

- Pair backup v1 stores both original CSV byte streams plus canonical version metadata in a single STORED ZIP. Rechecks reviewed pair hashes and repeated reads, validates historical CSV shape without rewriting, verified idempotent no-clobber hard-link publication inside explicit isolated root. No current pointer, pruning, restoration or live writes; hard-link unsupported fails closed. Default retention target 10 is informational until successful transactions. Lock/journal and power-loss recovery remain pending.
