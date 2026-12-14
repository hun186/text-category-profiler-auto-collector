# Upgrade acceptance report
- Target repo / production branch / baseline SHA:
- Source template SHA / tested candidate SHA / report version:
- Effective acceptance policy / approved impact scope / matrix revision:
- Necessary platforms, verified adoption scope, retired/optional/unverified platform limitations:
- Reused evidence (original pins and limitations) vs newly executed cases; invalidated evidence:
- Independent evaluator and actual session evidence / limitations:
| Gate | Required count | Passed | Failed | Unverified / blocked | Evidence | Result |
|---|---:|---:|---:|---:|---|---|
| L1 Content | | | | | | |
| L2 Semantics | | | | | | |
| L3 Loading | | | | | | |
| L4 Behavior | | | | | | |
| L5 Cold start | | | | | | |
| L6 Retirement precheck | | | | | | |
- Rule / knowledge / loading / unfinished-work coverage (numerator and denominator):
- Baseline vs candidate differences; findings and retests:
- Candidate cleanup list; retained files and reasons; active reference checks:
- Evidence index; not run; unresolved risk:
- Production diff, recovery plan, final smoke cases:
- Recommendation: BLOCKED / PREPARED_PENDING_RUNTIME / READY_FOR_APPROVAL
- Human decision (do not self-populate): approval/rejection, exact repo/base/candidate/report, authorized cutover/retirement/merge/rollback scope, decision evidence:
- After approval only: actual final SHA, retirement results, smoke evidence, COMPLETE or BLOCKED; recovery if needed:
