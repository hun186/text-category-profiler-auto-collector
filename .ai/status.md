# Current status
- Initialization: UNIVERSAL_ACTIVE (COMPLETE; PR #19 merged `7051fed`; selective multi-tier review policy `ADR-0004` from `hun186/ai-project-md-template@9569bb7` merged in PR #25 `eb520fd`)
- Verified base SHA: 369b68ec54f6237794400cc45e31c552703497d3 (main)
- Current task IDs: ATEI-005 (Windows High-DPI crisp ClearType font & DPI-aware sizing fix for GUI/popups), ATEI-002/003/004/006 (engines complete; production writes / cross-repo consumer / real-ZIP replay await human acceptance)
- Focus:
  - ATEI-005 KPI historical scanner, append-only OS-locked isolated KPI ledger, Excel UTF-8-SIG CSV/Markdown exporter & GUI KPI dialog (`kpi_report.py`) merged #33 `369b68e` (325 tests/OS, formal clean).
  - Current PR enables Windows Per-Monitor DPI Awareness v2 before `tk.Tk()`, configures crisp `Microsoft JhengHei UI` / `Consolas` ClearType fonts across Tk/ttk/Text widgets, and scales window geometries and topology canvas coordinates by the active display DPI scale.
  - GUI remains strictly read-only on baseline CSVs and `ChatGPT提供/`.
- Next action: Ship Windows High-DPI crisp rendering PR so the user can pull and verify crisp GUI text on Windows.
- Updated UTC: 2026-12-04T02:53:00Z
