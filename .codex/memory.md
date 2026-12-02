# Memory
## Current Focus
ATEI-002: paired additive taxonomy CSV preview; Initial CI passed, formal review found 2 replay compatibility defects; fix checks exact historical rows before enforcing new-row rules, fresh CI/review pending. Next integrate ZIP payload validation and safe staging.
## Recent Outcomes
- Collector #3 merged 2f4260cc930e3971bc5501084640e96f688fc084 (HEAD 5aee857, 2/2 Hosted CI, zero formal findings). Read-only ZIP directory preview; no extraction or payload verification.
- Collector #2 merged 931fcf9 (61 tests each Windows/Ubuntu, formal zero findings); main #386 merged 4f9ae0d. Upstream source cleanup pending compatibility audit.
- User confirmed first-stage link-only subtrees excluded, raw ZIP retained, cleaned TXT extracted; no training allowlist or per-article approval. Legacy scanner unchanged. Collector's recent case corrections must not be revived from stale main.
- v12 template: graph authority, optional metadata subsets; legacy blank relation counts as hierarchy; existing row replay no-op, conflicts require review. Current follow-up plans additive differences only; revision files remain review-only. No actual writes, GUI, sync or branch merge.
