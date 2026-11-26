# LLM 학습

- 베이스 모델: Llama 3.2 1B
- 방식: 발화 → 기능 토큰 + 인자 생성 (`<sort>`, `<open>`, `<stats>`, `<guide>`, `<none>`)
- 데이터: 학습 10,817건 / 평가 2,000건 (기능별 400건)
- 오답 분석 → 데이터 보강 → 재학습을 6회 반복 (최종 6차)
- 변환: RKLLM toolkit, W8A8 양자화, RK3588 타깃

`run_info.json`은 6차 학습 설정입니다 (lr 3e-5, epoch 2, batch 16, 평가 정확도 93.25%).

입력 프롬프트:
```
Below is the query from the users, please choose the correct function and generate the parameters to call the function. Query: <발화>
```
