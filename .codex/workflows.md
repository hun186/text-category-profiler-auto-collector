# Workflows
Run from `TextClassificationDatasetOptimization`: `python -m unittest discover -s tests -v`. Hosted workflow ATEI read-only review on Ubuntu/Windows Python 3.11. No external services for tests. CLI contract see contracts.md. Real model and Windows user machine acceptance not established.

Read-only ZIP preview from TextClassificationDatasetOptimization: `python -m taxonomy_review.task_zip_plan --stage1 PATH --stage2 PATH --stage3 PATH`. Explicit inputs, no extraction or publication; outputs inventory JSON, not integrity or approval proof.

Read-only paired additive preview: `python -m taxonomy_review.paired_delta_plan --candidate-dir PATH` from TextClassificationDatasetOptimization; optional custom pair via both --base-tree and --base-class. JSON status advisory; no writes.

Unified read-only entry: `python -m taxonomy_review.task_review --stage1 PATH --stage2 PATH --stage3 PATH` from TextClassificationDatasetOptimization. Optional custom baseline pair. JSON reports existing-record pairing evidence (not verified task identity) and exact graph-label conflicts; no extraction or writes.

Windows GUI: double-click `TextClassificationDatasetOptimization/Start_ATEI_GUI.bat`. Python 3.11+ with Tkinter required; no pip installation. Select each of three ZIPs and run read-only preview. CI smoke flag creates/destroys actual Tk root without opening files: `Start_ATEI_GUI.bat --smoke-test`.
