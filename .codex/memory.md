# Memory
## Current Focus
ATEI-005 early read-only Windows GUI per user: select three ZIPs via native file dialogs, double-click Start_ATEI_GUI.bat in TextClassificationDatasetOptimization. Hosted CI/formal review pending. ATEI-002 task pairing and staging remain next, no write UI until transaction safety.
## Recent Outcomes
- #6 merged fefe3a0dc8c5505e399f99dd527b02f033455a1e (HEAD 2550fd9, 100/100 each OS, formal zero findings); verified ZIP bytes linked to paired delta; exact cleaned labels checked, pairing unverified.
- #5 merged e966033d (93/93 each OS, one P2 resolved); #4 merged 0bc033e (81/81 each OS, two replay findings resolved); #3 ZIP inventory, #2 port merged. Main #386 merged 4f9ae0d; source cleanup pending compatibility audit.
- User-confirmed stage1 excludes labelled link subtrees, stage2 raw ZIP kept, stage3 cleaned TXT extracted; no mandatory training manifest/per-article approval; legacy scanner unchanged; don't revive stale case variants.
- Current GUI uses stdlib Tkinter, preview engine on worker thread, result/errors on Tk main thread, no extraction or writes. BAT chooses Python 3.11 launcher or compatible Python on PATH; no auto-install. Actual local Windows acceptance and task pairing, safe publication, pair transaction, sync, branch merge pending.
