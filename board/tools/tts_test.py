# 보드 TTS 테스트: python3 tts_test.py "플라스틱 칸이 열렸어요"
import os, subprocess, sys, time, wave
import numpy as np
import sherpa_onnx

HERE = os.path.dirname(os.path.abspath(__file__))
TTS_DIR = os.path.join(HERE, "vits-mimic3-ko_KO-kss_low")
SPK = os.environ.get("SPK", "plughw:rockchipes8388,0")  # 스피커 장치
OUT_RATE = 48000


def load_tts():
    cfg = sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(
            vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                model=os.path.join(TTS_DIR, "ko_KO-kss_low.onnx"),
                tokens=os.path.join(TTS_DIR, "tokens.txt"),
                data_dir=os.path.join(TTS_DIR, "espeak-ng-data")),
            num_threads=4))
    return sherpa_onnx.OfflineTts(cfg)


def say(tts, text, path="/tmp/tts.wav", play=True):
    t0 = time.time()
    a = tts.generate(text, sid=0, speed=1.0)
    el = time.time() - t0
    x = np.clip(np.array(a.samples, dtype=np.float32), -1, 1)
    dur = len(x) / a.sample_rate
    # 보드 오디오(es8388)는 22050Hz 모노를 못 받아서 48kHz 스테레오로 변환
    n = int(dur * OUT_RATE)
    x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
    pcm = (x * 32767).astype(np.int16)
    pcm = np.repeat(pcm[:, None], 2, axis=1)
    with wave.open(path, "wb") as f:
        f.setnchannels(2); f.setsampwidth(2); f.setframerate(OUT_RATE)
        f.writeframes(pcm.tobytes())
    if play:
        subprocess.run(["aplay", "-q", "-D", SPK, path])
    return el, dur


if __name__ == "__main__":
    text = sys.argv[1] if len(sys.argv) > 1 else "플라스틱 칸이 열렸어요. 소리 나는 곳에 넣어 주세요."
    t0 = time.time()
    tts = load_tts()
    print(f"모델 로딩: {time.time() - t0:.2f}s")
    el, dur = say(tts, text)
    print(f"문장: {text}")
    print(f"음성 길이 {dur:.1f}s / 합성 시간 {el:.2f}s")
