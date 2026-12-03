# Evidence index

| Task ID | Tested SHA | Type (static/simulation/hosted/actual) | Command or method | Environment | Result | Evidence link | UTC |
|---|---|---|---|---|---|---|---|
| ATEI-001 | `931fcf9` | hosted | `python -m unittest discover -s tests -v` + Codex Review | Ubuntu / Windows Python 3.11 | PASS (61/61 per OS, 0 findings) | PR #2 | 2026-12-02 |
| ATEI-002 | `e966033d` | hosted | `python -m unittest discover -s tests -v` + Codex Review | Ubuntu / Windows Python 3.11 | PASS (93/93 per OS, 0 findings) | PR #5 | 2026-12-02 |
| ATEI-002 | `fefe3a0` | hosted | `python -m unittest discover -s tests -v` + Codex Review | Ubuntu / Windows Python 3.11 | PASS (100/100 per OS, 0 findings) | PR #6 | 2026-12-02 |
| ATEI-005 | `9e3cbc4` | hosted | `unittest` + `Start_ATEI_GUI.bat --smoke-test` + Codex Review | Ubuntu / Windows Python 3.11 | PASS (104/104 per OS, BAT/Tk smoke PASS, 0 findings) | PR #7 | 2026-12-02 |
| ATEI-002 | `55b551a` | hosted | `unittest` + Codex Review | Ubuntu / Windows Python 3.11 | PASS (114/114 per OS, 0 findings) | PR #9 | 2026-12-02 |
| ATEI-002 | `4d1a6f4` | hosted | `unittest` + Codex Review | Ubuntu / Windows Python 3.11 | PASS (121/121 per OS, 0 findings) | PR #8 | 2026-12-02 |
| ATEI-002 | `5c25471` | hosted | `unittest` + Windows BAT/Tk smoke + Codex Review | Ubuntu / Windows Python 3.11 | PASS (132/132 per OS, 0 findings) | PR #10 | 2026-12-02 |
| ATEI-002 | `de1d32b` | hosted | `unittest` + Codex Review | Ubuntu / Windows Python 3.11 | PASS (139/139 per OS, 0 findings) | PR #11 | 2026-12-02 |
| ATEI-002 | `affc578` | hosted | `unittest` + Windows BAT/Tk smoke + Codex Review | Ubuntu / Windows Python 3.11 | PASS (144/144 per OS, 0 findings) | PR #12 | 2026-12-02 |
| ATEI-002 | `3cdc0cc` | hosted | `unittest` + Windows GUI smoke + Codex Review | Ubuntu / Windows Python 3.11 | PASS (155/155 per OS, 0 findings) | PR #13 | 2026-12-02 |
| ATEI-003 | `91b3ccb` | hosted | `unittest` + GUI smoke + Codex Review | Ubuntu / Windows Python 3.11 | PASS (167/167 per OS, 0 findings) | PR #14 | 2026-12-03 |
| ATEI-003 | `1d55b94` | hosted | `unittest` + GUI smoke + Codex Review | Ubuntu / Windows Python 3.11 | PASS (179/179 per OS, 0 findings) | PR #15 | 2026-12-03 |
| ATEI-003 | `b86fb41` | actual (local VM) | `python3 -m unittest discover -s tests -v` | Ubuntu 24.04 Python 3.12 | PASS (192/192 OK) | Baseline check before migration | 2026-12-03T03:24Z |
| framework-migration | `b86fb41` (base) / `chore/ai-framework-migration` | actual (independent subagents) | 3x clean baseline runs (`8b715630`, `81897056`, `44baf64e`) + 4x clean candidate runs (`9e71c4be`, `a8446e93`, `103448ef`, `aa965b1e`) + 192/192 `unittest` + layout check | Antigravity (Gemini) Ubuntu 24.04 Python 3.12 | L1–L4 PASS, Antigravity L5 PASS; Codex L5 UNVERIFIED (`PREPARED_PENDING_RUNTIME`) | `.ai/archive/upgrade-2026-12-report.md` | 2026-12-03T03:34Z |
