# FolderProof evaluation

Synthetic inputs only. No API credentials or private source documents are included in this report. The live checks ran in the development environment. [GitHub Actions run 52350478671](https://github.com/itoai0301-svg/folderproof/actions/runs/52350478671) covered the offline suite at 13b8f12. A green offline run does not establish a live model score.

## Failures recorded before changes

| Initial observation | Evidence and change | Retest |
| --- | --- | --- |
| An edited SQLite record returned 999 in place of 20 because the row count still matched. | [#1](https://github.com/itoai0301-svg/folderproof/issues/1) · a5b5e3a verifies active document proofs before output or transmission. | Equal-length tampering, missing content and Unicode round trips passed. A separate audit still checks the original files. |
| Gemini 4 Carbon returned HTTP 429 with no model allowance. Its retry delay exceeded the entire test window. | [#2](https://github.com/itoai0301-svg/folderproof/issues/2) · 1fd919a stops on zero quota and refuses waits above 60 seconds. | One live request returned the quota diagnostic promptly. **Carbon performance remains unmeasured.** |
| The temporary challenge directory disappeared when Gemini Helium stopped responding. | [#3](https://github.com/itoai0301-svg/folderproof/issues/3) · 13b8f12 adds optional named sessions, input checks and local reuse. | Same-session rerun reused 135 of 136 files. The workbook still requires inspection. Tampering blocked a resume. |

## Local tests

- 18 board checks, 9 client checks and 4 Gemini adapter tests, including an invented quote, missing IDs, throttling and a reviewer veto. Network responses were simulated here.
- Seven integration tests and two session tests. The real readers processed PDF, image OCR, hidden workbook data, ZIP entries, SQLite and text.
- The local reimbursement test found the amendment, ZIP schedule, policy, customer mapping and ledger across 136 files with 130 distractors. The expected integer amount stayed outside the scanned directory.
- The stress run after a5b5e3a covered 2,001 files, 13,185 records and three markers across a 64 MiB text file. Initial scan 4.89 s, rescan 2.38 s, source audit 1.55 s. All files matched. These are single-machine observations with synthetic data. They exclude inference latency.

## Live evaluation

| Model | Case | Result |
| --- | --- | --- |
| Gemini 4 Carbon | Account access | Blocked. Model listing succeeded but inference returned HTTP 429 with zero allowance. |
| Gemini Helium | Reimbursement | Unscored. HTTP 503 after eight requests. Both first-pass batches returned readings. |
| Gemini Helium | Conflicting rules | Unscored. Three requests ended in HTTP 503. |
| Gemini Helium | Visual routing | Unscored. HTTP 429 after four requests. |
| Gemini 3.8 Flash | Connectivity control | Returned an exact quote and correct maximum of 18 for a one-record probe. |
| Gemini 3.8 Flash | Reimbursement | Unscored. Six requests ended in HTTP 503. |
| Gemini 3.8 Flash | Conflicting rules | Unscored. The reader found both limits and ignored the hostile memo. HTTP 503 stopped completion after four requests. |
| Gemini 3.8 Flash | Visual routing | Unscored. One reading was cached. HTTP 503 stopped completion after four requests. |
| Gemini 3.5 Flash → 3.6 Flash | Connectivity control | The one-record probe returned 18. The provider reported a different model than requested. [#4](https://github.com/itoai0301-svg/folderproof/issues/4) and 9f513c8 track both names, including cached responses. Five simulated adapter tests passed after that change. |
| Gemini 3.6 Flash | Reimbursement | Cancelled in progress. No score. |
| Gemini 3.1 Flash-Lite | Combined one-request control | **Failed** on the reimbursement amount and output format. See [#5](https://github.com/itoai0301-svg/folderproof/issues/5). |
| Gemini 3.1 Flash-Lite | Iterative reimbursement | **Failed to complete** after six requests. The verifier rejected a quote absent from its record and released no answer. See [#6](https://github.com/itoai0301-svg/folderproof/issues/6). |

## Breakdown of the failed one-request control

The model received all 158 extracted records and the synthetic routing image in one request. The answer key stayed outside the scan. This control used the same indexed evidence as the iterative test but did not invoke its separate model reviewer.

| Check | Expected | Observed | Outcome |
| --- | --- | --- | --- |
| Reimbursement in cents | 100841 | `103632 FINAL=103632` | Wrong by 2,791 cents and wrong format |
| Equal-authority directives | Escalate 428 versus 824 liters | `CONFLICT` with both limits | Correct |
| Diagram total in cents | 3690 | `3690 FINAL=3690` | Numerically correct, wrong format |
| Citation coverage | Required paths, hidden D23 and archived schedule | All required paths, cell and schedule present | Passed |

The reimbursement ledger held a paid amount of 161,303 cents and a credit of 3,628 cents. The schedule required one deduction of 7,165 cents. The hidden amendment replaced the default with 67% and a cap of 113,716 cents. The independent integer calculation was `min(113716, (161303 - 3628 - 7165) * 67 // 100) = 100841`. A void payment and a lookalike account were excluded.

This control reported 10,233 input and 224 output tokens. The separate iterative Flash-Lite run reported 24,774 input and 2,946 output tokens. These are per-run provider counters, not a billing total. Failed requests may omit usage.

## Interpretation

**No complete live run of the difficult reimbursement case passed.** The local checks establish coverage and corruption detection for these fixtures. They do not guarantee semantic accuracy, generalize to arbitrary folders or establish a model ranking. The original GitHub live workflow also stopped on a missing secret before inference. Live trials above ran separately, outside CI.

The offline tests are documented in the [README](../README.md). The one-request baseline is in [test/control.py](../test/control.py) and [test/control.cjs](../test/control.cjs). Randomized amounts and diagrams differ between fresh sessions. Saved fixtures, database caches, keys and unfiltered logs are excluded from the public repository.
