# 시각장애인을 위한 분리수거 도우미

> 모바일시스템응용프로젝트 [N]분반 1팀 **고박여오** · 산학협력: 마음AI (MAUM.AI)

버릴 물건을 말하면 맞는 칸에서 부저가 울리고 칸이 열립니다. 음성 인식, 판단, 음성 안내를 **Orange Pi 5 Plus 한 대에서 인터넷 없이** 처리합니다.

![demo](docs/media/demo.gif)

▶ 전체 시연 영상: [docs/media/demo.mp4](docs/media/demo.mp4)

## 동작 구조

```
 마이크 ─▶ STT ─▶ LLM (NPU) ─▶ 기능 토큰 ─┬─▶ PCA9685 ─▶ 서보 5 (칸 열기) / 부저 5 (칸 위치)
         sherpa   Llama 3.2 1B             ├─▶ TTS ─▶ 스피커 (음성 안내)
         -onnx    RKLLM W8A8               ├─▶ 배출 기록 (dump_log.jsonl)
                                           └─▶ 웹 대시보드 (선택)
```

| 기능 토큰 | 예시 발화 | 동작 |
|---|---|---|
| `<sort>(material=…)` | "이 페트병 어디에 버려" | 해당 칸 부저 3번 → 열림 → 안내 → 5초 뒤 닫힘, 기록 저장 |
| `<open>(bin=…)` | "유리 칸 열어 줘" | 해당 칸 열기 |
| `<stats>(period=…)` | "오늘 내가 버린 횟수 알려 줘" | 기록을 세어 음성 안내 |
| `<guide>()` | "이 기계 쓰는 법 좀 알려 줘" | 사용법 안내 |
| `<none>()` | "오늘 좀 피곤하네" | 칸을 열지 않음 |

분류 칸: 플라스틱 · 캔 · 유리 · 종이 · 비닐 (칸이 없는 품목은 종량제 봉투 안내)

## 실측 결과 (Orange Pi 5 Plus, NPU)

| 항목 | 결과 |
|---|---|
| 기능 선택 정확도 (평가 2,000건) | **93.2%** (양자화 전과 동일) |
| LLM 첫 토큰 / 평균 응답 | 73ms / 0.30s |
| STT (4초 발화) | 0.23s |
| 말 끝난 뒤 응답까지 | 약 0.7s |

## 폴더 구성

| 폴더 | 내용 |
|---|---|
| [`board/`](board) | 보드에서 실행하는 시연 프로그램 `demo.py`, RKLLM 추론 서버 `llm_server.cpp`, [세팅 방법](board/SETUP.md) |
| [`dashboard/`](dashboard) | 보드 처리 결과를 실시간으로 보여 주는 웹 대시보드 (FastAPI + WebSocket) |
| [`pc_chat/`](pc_chat) | 양자화 전 모델을 PC(GPU)에서 텍스트로 테스트하는 웹 |
| [`training/`](training) | 6차 학습 설정 |
| [`eval/`](eval) | 보드 정확도 평가 코드와 평가셋 2,000건 |
| [`hardware/`](hardware) | 하드웨어 구성도, 설계서, 배선 가이드 |
| [`docs/`](docs) | 결과보고서, 판넬, 최종 발표자료, 시연 발화, 사진·영상 |

## 개발문서 6종

2026-10-27 제출본(PDF)입니다. 보드 실측 결과는 위 "실측 결과"와 [결과보고서](docs/결과보고서.pdf)에 반영되어 있습니다.

| 번호 | 문서 |
|---|---|
| 1 | [요구사항 정의서](docs/dev/01_요구사항_정의서.pdf) |
| 2 | [아키텍처 설계서](docs/dev/02_아키텍처_설계서.pdf) |
| 3 | [모델 설계 및 최적화 문서](docs/dev/03_모델_설계_및_최적화_문서.pdf) |
| 4 | [API 및 인터페이스 정의서](docs/dev/04_API_및_인터페이스_정의서.pdf) |
| 5 | [테스트 계획서 및 결과 보고서](docs/dev/05_테스트_계획서_및_결과_보고서.pdf) |
| 6 | [배포 및 통합 가이드](docs/dev/06_배포_및_통합_가이드.pdf) |

## 하드웨어

![hardware](docs/media/hardware.jpg)

| 부품 | 연결 |
|---|---|
| Orange Pi 5 Plus | 40핀 3번(SDA)·5번(SCL) → PCA9685 (I2C2, 0x40) |
| PCA9685 | CH0~4 서보 (플라스틱·캔·유리·종이·비닐), CH5~9 액티브 부저 |
| 서보모터 ×5 | 전원은 건전지 6V로 분리, 1000µF 커패시터, GND 공통 |
| USB 마이크 / USB 사운드카드 + 스피커 | 음성 입력 / 출력 |

## 빠른 실행

```bash
# 보드
cd board
pip install -r requirements.txt
./build.sh
sudo python3 demo.py

# 대시보드 (보드 또는 같은 Tailscale 망의 PC)
cd dashboard
pip install -r requirements.txt
python3 -m uvicorn app:app --host 0.0.0.0 --port 8000
```

모델 파일(`.rkllm`, STT/TTS)은 용량 때문에 레포에 넣지 않았습니다. 받는 방법은 [board/SETUP.md](board/SETUP.md)를 참고하세요.

## 팀

| 이름 | 역할 |
|---|---|
| 고범창 (팀장) | 하드웨어, 보드 포팅, 통합 |
| 박진수 | 요구사항, UI |
| 여동희 | 온디바이스 코드, 성능 측정 |
| 오현록 | LLM 학습, 평가 |

지도교수 정병덕 · 산업체 마음AI

---
Built with Llama. Llama 3.2 is licensed under the Llama 3.2 Community License.
