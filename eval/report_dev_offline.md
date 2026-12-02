# Evaluation report: split `dev` (offline rules check, model stubbed)

Projects: eval_dev_0, eval_dev_1, eval_dev_2, eval_dev_3, eval_dev_4, eval_dev_5

| check | total | correct | wrong | abstained | accuracy | accuracy when answered |
|---|---|---|---|---|---|---|
| release | 72 | 72 | 0 | 0 | 100.0% | 100.0% |
| missing_approvals | 72 | 72 | 0 | 0 | 100.0% | 100.0% |
| release_by | 32 | 32 | 0 | 0 | 100.0% | 100.0% |
| commitment | 72 | 72 | 0 | 0 | 100.0% | 100.0% |
| deviations | 72 | 72 | 0 | 0 | 100.0% | 100.0% |
| receipt | 72 | 72 | 0 | 0 | 100.0% | 100.0% |
| billing | 31 | 31 | 0 | 0 | 100.0% | 100.0% |
| **all** | 423 | 423 | 0 | 0 | 100.0% | 100.0% |

**Confident wrong answers** (wrong and not sent to a person): 0
**Citations verified** (quote found on the cited page): 555/555 (100.0%)

Calibration (answered checks only):

| confidence | answered | accuracy |
|---|---|---|
| 0.95+ | 246 | 100.0% |
| 0.85-0.95 | 171 | 100.0% |
| 0.60-0.85 | 6 | 100.0% |

Models: none
Per project (mean): 0.0 model calls, $0.0000, 0.0s model time (includes free-tier rate-limit waits; cached calls cost nothing and are not counted).
