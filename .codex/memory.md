# Memory
## Current Focus
ATEI-002: existing-report task pairing evidence, pending CI/formal review. Next cleaning record raw/output coverage and safe staged archive plan. No publish or pair writes yet.
## Recent Outcomes
- #7 merged 9e3cbc416cdee7cbd791077a45fa4ce948760939 (HEAD cb70bae, 104/104 each OS, Windows BAT/Tk smoke PASS, zero findings). User requested GUI file pickers; Start_ATEI_GUI.bat in TextClassificationDatasetOptimization. Local Windows acceptance pending.
- #6 merged fefe3a0 (100/100 each OS); #5 e966033d (93/93 each OS), #4 0bc033e (81/81 each OS); #3 inventory and #2 port merged. Main #386 merged 4f9ae0d; source cleanup pending compatibility audit.
- User-confirmed stage1 excludes labelled link subtrees, stage2 raw ZIP kept, stage3 cleaned TXT extracted; no mandatory training manifest/per-article approval; legacy scanner unchanged; don't revive stale case variants.
- Pairing uses actual archived format: crawler summary records 來源元素據, raw/clean retain 抓取摘要.txt, 抓取結果.csv, 索引展開結果.csv; package timestamp optional. New preview compares verified report SHA256 and source name, never proves Stage1 byte identity, no auto-approval. No transaction, staging, training changes, sync or multibranch merge yet.
