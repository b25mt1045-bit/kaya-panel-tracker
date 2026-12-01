# Evaluation report: split `holdout`

Projects: eval_holdout_0, eval_holdout_1, eval_holdout_2, eval_holdout_3, eval_holdout_4, eval_holdout_5

| check | total | correct | wrong | abstained | accuracy | accuracy when answered |
|---|---|---|---|---|---|---|
| release | 65 | 65 | 0 | 0 | 100.0% | 100.0% |
| missing_approvals | 65 | 65 | 0 | 0 | 100.0% | 100.0% |
| release_by | 27 | 27 | 0 | 0 | 100.0% | 100.0% |
| commitment | 65 | 65 | 0 | 0 | 100.0% | 100.0% |
| deviations | 65 | 65 | 0 | 0 | 100.0% | 100.0% |
| receipt | 65 | 65 | 0 | 0 | 100.0% | 100.0% |
| billing | 34 | 34 | 0 | 0 | 100.0% | 100.0% |
| **all** | 386 | 386 | 0 | 0 | 100.0% | 100.0% |

**Confident wrong answers** (wrong and not sent to a person): 0
**Citations verified** (quote found on the cited page): 545/545 (100.0%)

Calibration (answered checks only):

| confidence | answered | accuracy |
|---|---|---|
| 0.95+ | 248 | 100.0% |
| 0.85-0.95 | 135 | 100.0% |
| 0.60-0.85 | 3 | 100.0% |

Models: gemini-3.1-flash-lite
Per project (mean): 7.3 model calls, $0.0000, 189.5s model time (includes free-tier rate-limit waits; cached calls cost nothing and are not counted).
