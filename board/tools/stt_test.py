# 보드 STT 테스트: python3 stt_test.py 모델폴더 test.wav
import glob, os, sys, time, wave
import numpy as np
import sherpa_onnx

mdir, wav = sys.argv[1], sys.argv[2]

def pick(name):
    c = sorted(glob.glob(os.path.join(mdir, f"{name}*.onnx")))
    i8 = [p for p in c if "int8" in p]
    return (i8 or c)[0]

t0 = time.time()
rec = sherpa_onnx.OfflineRecognizer.from_transducer(
    encoder=pick("encoder"), decoder=pick("decoder"), joiner=pick("joiner"),
    tokens=os.path.join(mdir, "tokens.txt"), num_threads=4, decoding_method="greedy_search")
print(f"모델 로딩: {time.time() - t0:.2f}s")

with wave.open(wav) as f:
    assert f.getframerate() == 16000 and f.getnchannels() == 1, "16kHz 모노로 녹음해야 함"
    audio = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768
dur = len(audio) / 16000

t0 = time.time()
s = rec.create_stream()
s.accept_waveform(16000, audio)
rec.decode_stream(s)
el = time.time() - t0
print(f"인식 결과: {s.result.text}")
print(f"음성 길이 {dur:.1f}s / 인식 시간 {el:.2f}s")
