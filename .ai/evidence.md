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
| ATEI-003 | `b86fb41` | hosted | `unittest` + actual subprocess lock/termination + GUI smoke + Codex Review | Ubuntu / Windows Python 3.11 | PASS (192/192 per OS, 0 findings) | PR #16 | 2026-12-03 |
| ATEI-003 | `70cbe84` | hosted | `unittest` + ABA retry regressions + Codex Review | Ubuntu / Windows Python 3.11 | PASS (207/207 per OS, 0 findings) | PR #17 | 2026-12-03 |
| ATEI-003 | `5be9cbd` | hosted + actual (local VM) | `unittest` + subprocess `os._exit` recovery retry + Codex Review (HEAD `b7a8aac`) | Ubuntu / Windows Python 3.11; Ubuntu 24.04 Python 3.12 | PASS (220/220 OK, formal 0 findings) | PR #18 | 2026-12-03T05:11Z |
| framework-migration | `dc46cb0` (PR #19) -> `7051fed` (`main`) | hosted + actual (Antigravity + Codex Cloud) | L1–L4 + Antigravity L5 + Codex Cloud L5 on isolated private mirror `hun186/atei-l5-codex-verify-tmp` (`dc46cb0`) + Hosted CI (`47068622981`) + Codex Review (0 findings) + post-cutover `main` smoke (`36a09a25` + 220/220 `unittest`) | Antigravity Ubuntu 24.04 Python 3.12; Codex Cloud; Hosted Ubuntu/Windows Python 3.11 | **COMPLETE (`UNIVERSAL_ACTIVE`)** | PR #19, `.ai/archive/upgrade-2026-12-report.md` | 2026-12-03T08:55Z |
| ATEI-003 | `14fb411` (PR #21) -> `9042e51` (`main`) | hosted + actual (local VM) | `unittest` (235/235 OK) + subprocess `os._exit` mid-commit recovery + Windows GUI smoke + Hosted CI (`47080321157` PR, `47081377424` main) + Codex Review (0 findings) | Antigravity Ubuntu 24.04 Python 3.12; Hosted Ubuntu/Windows Python 3.11 | PASS (235/235 OK per OS, formal 0 findings) | PR #21 (`9042e51`) | 2026-12-03T09:58Z |
| ATEI-003 | `a65b216` (PR #22) -> `9cb62f7` (`main`) | hosted + actual (local VM) | `unittest` (249/249 OK) + TOCTOU empty-dir no-replace race + marker ownership regressions + Windows GUI smoke + Hosted CI (`47084358453` PR, `47084884793` main) + Codex Review (4 P2 fixed, final 0 findings) | Antigravity Ubuntu 24.04 Python 3.12; Hosted Ubuntu/Windows Python 3.11 | PASS (249/249 OK per OS, formal 0 findings) | PR #22 (`9cb62f7`) | 2026-12-03T10:19Z |
