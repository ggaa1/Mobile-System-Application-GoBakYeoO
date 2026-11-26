# Orange Pi 보드 세팅

## 환경
| 항목 | 값 |
|---|---|
| 보드 | Orange Pi 5 Plus (RK3588, NPU) |
| OS | Armbian, vendor kernel 6.1 |
| NPU 드라이버 | rknpu 0.9.8 |
| LLM 런타임 | RKLLM runtime 1.2.3 |
| 마이크 | USB 마이크 (`plughw:Mini,0`) |
| 스피커 | USB 사운드카드 (`plughw:Device,0`) |

## 1. 패키지
```bash
sudo apt install -y alsa-utils i2c-tools python3-venv g++
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## 2. RKLLM 런타임
`librkllmrt.so`는 `/usr/lib/`에, `rkllm.h`는 `/usr/local/include/`에 둡니다.

## 3. 빌드
```bash
./build.sh
```

## 4. 모델 (레포에 포함하지 않음)
`demo.py`와 같은 폴더에 아래 파일·폴더를 둡니다. 복사 대신 `ln -s` 링크로 둬도 됩니다.

| 파일 | 설명 |
|---|---|
| `hs-recycle_r6_W8A8_RK3588.rkllm` | 6차 파인튜닝 Llama 3.2 1B, W8A8 양자화 |
| `sherpa-onnx-zipformer-korean-2024-06-24/` | 한국어 STT |
| `vits-mimic3-ko_KO-kss_low/` | 한국어 TTS |

STT/TTS 모델은 sherpa-onnx GitHub Releases(asr-models, tts-models)에서 받습니다.

## 5. I2C (PCA9685)
I2C2_M0 (40핀 3·5번), 주소 `0x40`
```bash
sudo i2cdetect -y 2     # 40 이 보이면 정상
```

## 6. 실행
```bash
sudo python3 demo.py servo glass   # 서보만 확인
sudo python3 demo.py beep glass    # 부저만 확인
sudo python3 demo.py               # 전체 시연
HW_FAKE=1 python3 demo.py          # 하드웨어 없이 음성·LLM 흐름만
BEEP_COUNT=0 sudo python3 demo.py  # 부저 끄고 시연
```
입력창에서 엔터만 누르면 4초간 녹음하고, 문장을 치고 엔터를 누르면 그 문장으로 처리합니다.

## 7. 개별 테스트
```bash
python3 tools/stt_test.py sherpa-onnx-zipformer-korean-2024-06-24 test.wav
python3 tools/tts_test.py "플라스틱 칸이 열렸어요"
```
