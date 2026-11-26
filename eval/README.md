# 보드 정확도 평가

`eval_r6.tsv`: 평가셋 2,000건 (발화 \t 정답 출력 \t 기능:인자), 기능별 400건

```bash
../board/build.sh                      # eval_board도 같이 빌드됨
./eval_board hs-recycle_r6_W8A8_RK3588.rkllm eval_r6.tsv
```
결과 요약은 화면에, 건별 결과는 `eval_result.tsv`에 저장됩니다.

## Orange Pi 5 Plus 실측 (NPU, W8A8)
| 기능 | 정확도 |
|---|---|
| sort | 93.8% |
| none | 93.8% |
| guide | 93.5% |
| open | 93.0% |
| stats | 91.8% |
| **전체** | **93.2%** (양자화 전과 동일) |

첫 토큰 73ms · 평균 응답 296ms · 19.0 tok/s
