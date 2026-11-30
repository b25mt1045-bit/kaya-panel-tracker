# Evaluation report: split `dev` (offline rules check, model stubbed)

Projects: eval_dev_0, eval_dev_1, eval_dev_2, eval_dev_3, eval_dev_4, eval_dev_5

| check | total | correct | wrong | abstained | accuracy | accuracy when answered |
|---|---|---|---|---|---|---|
| release | 72 | 72 | 0 | 0 | 100.0% | 100.0% |
| missing_approvals | 72 | 72 | 0 | 0 | 100.0% | 100.0% |
| commitment | 72 | 72 | 0 | 0 | 100.0% | 100.0% |
| deviations | 72 | 72 | 0 | 0 | 100.0% | 100.0% |
| receipt | 72 | 72 | 0 | 0 | 100.0% | 100.0% |
| billing | 33 | 33 | 0 | 0 | 100.0% | 100.0% |
| **all** | 393 | 393 | 0 | 0 | 100.0% | 100.0% |

**Confident wrong answers** (wrong and not sent to a person): 0
**Citations verified** (quote found on the cited page): 469/469 (100.0%)

Calibration (answered checks only):

| confidence | answered | accuracy |
|---|---|---|
| 0.95+ | 243 | 100.0% |
| 0.85-0.95 | 150 | 100.0% |

Models: none
Per project (mean): 0.0 model calls, $0.0000, 0.0s model time (includes free-tier rate-limit waits; cached calls cost nothing and are not counted).
