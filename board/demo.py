#!/usr/bin/env python3
"""
시각장애인을 위한 분리수거 도우미 · 최종 시연 프로그램

  말하기 → STT → LLM(NPU) → 부저·뚜껑(PCA9685) + 안내 음성(TTS) + 배출 기록

실행 (~/myproject/final 에서):
    sudo python3 demo.py              # 기본: 엔터 누르고 말하기
    HW_FAKE=1 python3 demo.py         # 서보·부저 없이 흐름만

하드웨어만 테스트 (음성·모델 로딩 없이 바로):
    sudo python3 demo.py servo glass      # 서보만 (부저 없음): 닫힘 → 열림 → 5초 → 닫힘
    sudo python3 demo.py open glass       # 시연 동작: 부저 3번 → 열림 → 닫힘
    sudo python3 demo.py angle glass 90   # 서보를 지정 각도로 (각도 찾기)
    sudo python3 demo.py beep glass       # 부저만
    (칸을 안 적으면 다섯 칸 전부)

웹 모니터링: 같은 보드에서 app.py(대시보드)를 켜 두면 http://<보드 IP>:8000 에 실시간 표시
    (DASH_URL 환경변수로 주소 변경, 대시보드가 꺼져 있어도 시연은 그대로 동작)

입력창에서
    [엔터]만 누르면  → 4초 녹음 후 처리
    글자를 치고 엔터 → 말 대신 그 문장으로 처리 (마이크 문제 생길 때 비상용)
    q                → 종료

같은 폴더에 있어야 하는 것:
    llm_server(빌드한 실행 파일),
    hs-recycle_r6_W8A8_RK3588.rkllm,
    sherpa-onnx-zipformer-korean-2024-06-24/, vits-mimic3-ko_KO-kss_low/
    (모델은 복사 대신 ln -s 링크로 둬도 됨)
"""
import datetime as dt
import glob
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
import wave

import numpy as np
import sherpa_onnx

# ================= 하드웨어 (서보·부저, PCA9685) =================
# ===== 설정 (hw_test.py 와 같은 값) =====
I2C_BUS = int(os.environ.get("I2C_BUS", "2"))
PCA_ADDR = 0x40

BINS = ["plastic", "can", "glass", "paper", "vinyl"]      # 칸 순서
SERVO_CH = {b: i for i, b in enumerate(BINS)}              # 채널 0~4
BUZZ_CH = {b: i + 5 for i, b in enumerate(BINS)}           # 채널 5~9

BUZZER_DUTY = 1.0     # 1.0 = 계속 ON(최대). 1.0 미만이면 작아지지만 거친 소리
BEEP_TIME = 0.03      # 한 번 울리는 시간(초)
BEEP_COUNT = int(os.environ.get("BEEP_COUNT", "3"))   # 칸 위치 알림 횟수 (BEEP_COUNT=0 이면 부저 끔)
BEEP_GAP = 0.25       # 알림 사이 간격(초)

MIN_US, MAX_US = 500, 2400   # SG90 펄스 폭
CLOSE_DEG = 95               # 뚜껑 닫힘 각도  ← 설치 후 실제에 맞게 조정
OPEN_DEG = 0                  # 뚜껑 열림 각도  ← 설치 후 실제에 맞게 조정
OPEN_SEC = 5                 # 열려 있는 시간(초)
MOVE_SEC = 0.6               # 서보가 다 움직일 때까지 기다리는 시간

FAKE = os.environ.get("HW_FAKE") == "1"
# =========================================

MODE1, MODE2, PRESCALE, LED0_ON_L = 0x00, 0x01, 0xFE, 0x06
FULL_BIT = 0x10


class PCA9685:
    def __init__(self, bus=I2C_BUS, addr=PCA_ADDR):
        from smbus2 import SMBus
        self.addr = addr
        self.bus = SMBus(bus)
        try:
            self.bus.read_byte_data(addr, MODE1)
        except OSError:
            raise RuntimeError(f"I2C 버스 {bus}, 주소 0x{addr:02X} 에서 PCA9685 응답 없음 "
                               f"(sudo i2cdetect -y {bus} 로 확인)")
        self.resets = 0
        self._init()

    def _init(self):
        a = self.addr
        self.bus.write_byte_data(a, MODE1, 0x10)                        # sleep
        self.bus.write_byte_data(a, PRESCALE, round(25_000_000 / (4096 * 50)) - 1)  # 50Hz
        self.bus.write_byte_data(a, MODE2, 0x04)                        # 토템폴
        self.bus.write_byte_data(a, MODE1, 0x20)                        # wake + auto-increment
        time.sleep(0.005)
        self.bus.write_byte_data(a, MODE1, 0xA0)                        # restart

    def ensure_awake(self):
        """서보가 힘을 많이 쓰면 PCA9685가 리셋되어 잠든 상태(SLEEP)로 돌아갈 수 있음 → 다시 깨움"""
        m = self.bus.read_byte_data(self.addr, MODE1)
        if m & 0x10 or not m & 0x20:
            self.resets += 1
            print(f"  [HW] PCA9685 리셋 감지 (MODE1=0x{m:02X}) → 다시 초기화. 서보 전원·GND를 확인하세요.")
            self._init()

    def _write(self, ch, on_l, on_h, off_l, off_h):
        self.bus.write_i2c_block_data(self.addr, LED0_ON_L + 4 * ch, [on_l, on_h, off_l, off_h])

    def pulse(self, ch, off_ticks):
        self._write(ch, 0, 0, off_ticks & 0xFF, (off_ticks >> 8) & 0x0F)

    def angle(self, ch, deg):
        self.ensure_awake()
        deg = max(0, min(180, deg))
        us = MIN_US + (MAX_US - MIN_US) * deg / 180
        self.pulse(ch, int(us * 4096 / 20000))

    def on(self, ch):
        self.ensure_awake()
        if BUZZER_DUTY >= 1.0:
            self._write(ch, 0, FULL_BIT, 0, 0)
        else:
            self.pulse(ch, int(4095 * max(0.0, BUZZER_DUTY)))

    def off(self, ch):
        self._write(ch, 0, 0, 0, FULL_BIT)

    def close(self):
        self.bus.close()


class FakePCA:
    def angle(self, ch, deg): print(f"  [HW] 서보 CH{ch} → {deg}°")
    def on(self, ch): print(f"  [HW] 부저 CH{ch} 삐")
    def off(self, ch): pass
    def close(self): pass


class Bins:
    def __init__(self):
        self.p = FakePCA() if FAKE else PCA9685()
        self.all_off()

    def all_off(self):
        for ch in list(SERVO_CH.values()) + list(BUZZ_CH.values()):
            self.p.off(ch)

    def beep(self, b, n=BEEP_COUNT):
        ch = BUZZ_CH[b]
        for i in range(n):
            self.p.on(ch); time.sleep(BEEP_TIME)
            self.p.off(ch)
            if i < n - 1:
                time.sleep(BEEP_GAP)

    def open(self, b, sec=OPEN_SEC, during=None):
        """부저 → 뚜껑 열림 → (during: 안내 음성) → sec초 뒤 닫힘 → 서보 힘 풀기"""
        ch = SERVO_CH[b]
        self.beep(b)
        self.p.angle(ch, OPEN_DEG)
        t0 = time.time()
        if during:
            during()
        time.sleep(max(0.0, sec - (time.time() - t0)))
        self.p.angle(ch, CLOSE_DEG)
        time.sleep(MOVE_SEC)
        self.p.off(ch)

    def close_all(self):
        for ch in SERVO_CH.values():
            self.p.angle(ch, CLOSE_DEG)
        time.sleep(MOVE_SEC)
        self.all_off()

    def shutdown(self):
        try:
            self.all_off()
        finally:
            self.p.close()
# ================================================================


HERE = os.path.dirname(os.path.abspath(__file__))

# ===== 설정 =====
MIC = os.environ.get("MIC", "plughw:Mini,0")      # Razer Seiren Mini
SPK = os.environ.get("SPK", "plughw:Device,0")    # USB 사운드카드 → 스피커
REC_SEC = 4
LLM_MODEL = os.path.join(HERE, "hs-recycle_r6_W8A8_RK3588.rkllm")
LLM_SERVER = os.path.join(HERE, "llm_server")
STT_DIR = os.path.join(HERE, "sherpa-onnx-zipformer-korean-2024-06-24")
TTS_DIR = os.path.join(HERE, "vits-mimic3-ko_KO-kss_low")
LOG = os.path.join(HERE, "dump_log.jsonl")        # 배출 기록
OUT_RATE = 48000
DASH_URL = os.environ.get("DASH_URL", "http://127.0.0.1:8000/api/ingest")   # 웹 대시보드 (없으면 그냥 무시)
DASH_TOKEN = os.environ.get("ORANGE_PI_API_TOKEN", "")
# ================

KO = {"plastic": "플라스틱", "can": "캔", "glass": "유리", "paper": "종이", "vinyl": "비닐",
      "etc": "일반쓰레기", "today": "오늘", "day": "오늘", "yesterday": "어제", "week": "이번 주",
      "last_week": "지난주", "month": "이번 달", "last_month": "지난달", "year": "올해"}


def josa(word, a, b):
    """받침 있으면 a, 없으면 b (을/를, 은/는)"""
    c = word[-1]
    return a if "가" <= c <= "힣" and (ord(c) - 0xAC00) % 28 else b


# ---------- 음성 입력 / STT ----------
def load_stt():
    def pick(n):
        c = sorted(glob.glob(os.path.join(STT_DIR, f"{n}*.onnx")))
        return ([p for p in c if "int8" in p] or c)[0]
    return sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=pick("encoder"), decoder=pick("decoder"), joiner=pick("joiner"),
        tokens=os.path.join(STT_DIR, "tokens.txt"), num_threads=4)


def record(path):
    subprocess.run(["arecord", "-q", "-D", MIC, "-f", "S16_LE", "-r", "16000", "-c", "1",
                    "-d", str(REC_SEC), path], check=True)


def stt(rec, path):
    with wave.open(path) as f:
        a = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    s = rec.create_stream()
    s.accept_waveform(16000, a)
    rec.decode_stream(s)
    return s.result.text.strip()


# ---------- TTS ----------
def load_tts():
    cfg = sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
        vits=sherpa_onnx.OfflineTtsVitsModelConfig(
            model=os.path.join(TTS_DIR, "ko_KO-kss_low.onnx"),
            tokens=os.path.join(TTS_DIR, "tokens.txt"),
            data_dir=os.path.join(TTS_DIR, "espeak-ng-data")),
        num_threads=4))
    return sherpa_onnx.OfflineTts(cfg)


def synth(tts, text, path="/tmp/tts.wav"):
    a = tts.generate(text, sid=0, speed=1.0)
    x = np.clip(np.array(a.samples, dtype=np.float32), -1, 1)
    n = int(len(x) / a.sample_rate * OUT_RATE)                  # 48kHz 스테레오로 변환
    x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
    pcm = np.repeat((x * 32767).astype(np.int16)[:, None], 2, axis=1)
    with wave.open(path, "wb") as f:
        f.setnchannels(2); f.setsampwidth(2); f.setframerate(OUT_RATE)
        f.writeframes(pcm.tobytes())
    return path


def play(path="/tmp/tts.wav"):
    subprocess.run(["aplay", "-q", "-D", SPK, path])


def say(tts, text):
    synth(tts, text); play()


# ---------- LLM ----------
class LLM:
    def __init__(self):
        self.p = subprocess.Popen([LLM_SERVER, LLM_MODEL], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, bufsize=1)
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("llm_server 가 시작되지 않음 (모델 경로·빌드 확인)")
            if line.strip() == "READY":
                break

    def ask(self, text):
        self.p.stdin.write(text.replace("\n", " ") + "\n"); self.p.stdin.flush()
        return self.p.stdout.readline().rstrip("\n").split("\t")[0]

    def close(self):
        try:
            self.p.stdin.close(); self.p.wait(timeout=5)
        except Exception:
            self.p.kill()


def parse(out):
    m = re.search(r"<(\w+)>\((.*?)\)", out)
    if not m:
        return "none", {}
    return m.group(1), dict(re.findall(r'(\w+)="([^"]*)"', m.group(2)))


# ---------- 배출 기록 ----------
def log_add(b):
    with open(LOG, "a") as f:
        f.write(json.dumps({"t": time.time(), "bin": b}) + "\n")


def log_count(period, material=None):
    now = dt.datetime.now()
    d0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    w0 = d0 - dt.timedelta(days=now.weekday())
    m0 = d0.replace(day=1)
    pm0 = (m0 - dt.timedelta(days=1)).replace(day=1)
    s, e = {"today": (d0, now), "day": (d0, now), "yesterday": (d0 - dt.timedelta(days=1), d0),
            "week": (w0, now), "last_week": (w0 - dt.timedelta(days=7), w0),
            "month": (m0, now), "last_month": (pm0, m0),
            "year": (d0.replace(month=1, day=1), now),
            "all": (dt.datetime(2000, 1, 1), now)}.get(period, (d0, now))
    if not os.path.exists(LOG):
        return 0
    n = 0
    for line in open(LOG):
        if line.strip():
            r = json.loads(line)
            if s.timestamp() <= r["t"] < e.timestamp() and (not material or r["bin"] == material):
                n += 1
    return n


# ---------- 웹 대시보드로 이벤트 전송 ----------
FUNC_KO = {"sort": "품목 배출", "open": "칸 열기", "stats": "배출 통계", "guide": "사용법 안내", "none": "일반 대화"}


def dash(**event):
    """대시보드(app.py)의 /api/ingest 로 보냄. 서버가 꺼져 있어도 시연은 멈추지 않음"""
    if not DASH_URL:
        return
    def _send():
        try:
            req = urllib.request.Request(DASH_URL, data=json.dumps(event).encode(),
                                         headers={"Content-Type": "application/json",
                                                  **({"X-API-Key": DASH_TOKEN} if DASH_TOKEN else {})})
            urllib.request.urlopen(req, timeout=1.5).read()
        except Exception:
            pass
    threading.Thread(target=_send, daemon=True).start()


# ---------- 기능별 동작 ----------
def act(func, args, bins, tts):
    if func in ("sort", "open"):
        b = args.get("material") or args.get("bin") or ""
        if b not in BINS:
            msg = f"{KO.get(b, b)}{josa(KO.get(b, b), '은', '는')} 따로 칸이 없어요. 종량제 봉투에 버려 주세요."
            say(tts, msg)
            return msg
        msg = (f"{KO[b]} 칸이에요. 소리 나는 칸에 넣어 주세요." if func == "sort" else f"{KO[b]} 칸을 열었어요.")
        synth(tts, msg)
        bins.open(b, during=play)        # 부저 → 열림 → 안내 음성 → 닫힘
        log_add(b)
        return msg
    if func == "stats":
        p, m = args.get("period", "all"), args.get("material")
        what = f"{KO.get(m, m)}{josa(KO.get(m, m), '을', '를')} " if m else ""
        when = "지금까지" if p == "all" else KO.get(p, p)
        n = log_count(p, m)
        if n:
            msg = f"{when} {what}{n}번 버렸어요."
        else:
            item = f"{KO.get(m, m)}{josa(KO.get(m, m), '을', '를')} " if m else ""
            past = p in ("yesterday", "last_week", "last_month")
            head = "" if p == "all" else f"{when}{'에는' if past else josa(when, '은', '는')} "
            msg = f"{head}{item}{'' if past else '아직 '}버린 기록이 없어요."
    elif func == "guide":
        msg = ("칸은 " + ", ".join(KO[b] for b in BINS) + " 순서로 있어요. "
               "버릴 물건을 말하면 맞는 칸에서 소리가 나고 뚜껑이 열려요.")
    else:
        msg = "분리수거할 물건을 말씀해 주세요."
    say(tts, msg)
    return msg


def check_files():
    need = [("llm_server", LLM_SERVER), ("LLM 모델", LLM_MODEL),
            ("STT 모델", STT_DIR), ("TTS 모델", TTS_DIR)]
    miss = [f"  - {n}: {p}" for n, p in need if not os.path.exists(p)]
    if miss:
        print("[오류] 아래 파일이 없습니다. 같은 폴더에 두거나 ln -s 로 연결하세요.")
        print("\n".join(miss))
        sys.exit(1)


def main():
    check_files()
    print("하드웨어 준비...")
    try:
        bins = Bins()
    except Exception as e:
        print(f"[경고] {e}\n       → 하드웨어 없이 진행합니다 (HW_FAKE)")
        globals()["FAKE"] = True
        bins = Bins()
    bins.close_all()
    print("TTS 로딩...");  tts = load_tts()
    print("STT 로딩...");  rec = load_stt()
    print("LLM 로딩...");  llm = LLM()
    say(tts, "분리수거 도우미가 준비됐어요.")
    print("\n준비 완료. [엔터] 말하기 · 문장 입력 후 [엔터] 글로 테스트 · q 종료")

    wav = "/tmp/in.wav"
    try:
        while True:
            try:
                typed = input("\n▶ ").strip()
            except EOFError:
                break
            if typed.lower() in ("q", "quit", "exit"):
                break
            if typed:
                text, t_stt = typed, 0.0
                print(f"  입력: {text}")
            else:
                print(f"  듣는 중... ({REC_SEC}초)")
                dash(type="processing", message="듣는 중입니다…")
                record(wav)
                t0 = time.time(); text = stt(rec, wav); t_stt = time.time() - t0
                if not text:
                    print("  인식된 말이 없어요. 다시 말해 주세요.")
                    continue
                print(f"  STT : {text}  ({t_stt:.2f}s)")
            dash(type="processing", question=text, stt_time=round(t_stt, 3), message="기능을 고르는 중입니다…")
            t0 = time.time(); out = llm.ask(text); t_llm = time.time() - t0
            func, args = parse(out)
            print(f"  LLM : {out}  ({t_llm:.2f}s) → 응답까지 {t_stt + t_llm:.2f}s")
            b = args.get("material") or args.get("bin") or ""
            opened = [b] if func in ("sort", "open") and b in BINS else []
            dash(type="tts_started", question=text, raw_output=out, function=func,
                 function_label=FUNC_KO.get(func, func), open_bins=opened,
                 action=(f"{KO[b]} 칸 부저 {BEEP_COUNT}번 → 뚜껑 열림" if opened else "칸 열지 않음"),
                 stt_time=round(t_stt, 3), llm_time=round(t_llm, 3), speaker_status="안내 중")
            msg = act(func, args, bins, tts)
            print(f"  안내: {msg}")
            dash(type="completed", question=text, raw_output=out, function=func,
                 function_label=FUNC_KO.get(func, func), answer=msg, open_bins=opened,
                 action=(f"{KO[b]} 칸 열림 → {OPEN_SEC}초 뒤 닫힘" if opened else "칸 열지 않음"),
                 stt_time=round(t_stt, 3), llm_time=round(t_llm, 3), speaker_status="완료")
    except KeyboardInterrupt:
        print("\n종료합니다.")
    finally:
        bins.close_all()
        bins.shutdown()
        llm.close()


def hw_cli(args):
    """하드웨어만 테스트: open [칸] | servo [칸] | angle 칸 각도 | beep [칸]"""
    cmd = args[0]
    names = [a for a in args[1:] if a in BINS] or BINS
    try:
        bins = Bins()
    except RuntimeError as e:
        print(f"[오류] {e}"); return 1
    try:
        if cmd == "open":
            for n in names:
                print(f"{n}: 부저 {BEEP_COUNT}번 → {OPEN_DEG}° → {OPEN_SEC}초 → {CLOSE_DEG}°"); bins.open(n)
        elif cmd == "servo":
            for n in names:
                ch = SERVO_CH[n]
                print(f"{n} (CH{ch}): {CLOSE_DEG}° → {OPEN_DEG}° → {OPEN_SEC}초 → {CLOSE_DEG}°  (부저 없음)")
                bins.p.angle(ch, CLOSE_DEG); time.sleep(MOVE_SEC)
                bins.p.angle(ch, OPEN_DEG); print("  열림"); time.sleep(OPEN_SEC)
                bins.p.angle(ch, CLOSE_DEG); print("  닫힘"); time.sleep(MOVE_SEC)
                bins.p.off(ch)
        elif cmd == "angle" and len(args) >= 3:
            print(f"{args[1]} 서보 → {args[2]}°"); bins.p.angle(SERVO_CH[args[1]], int(args[2])); time.sleep(1)
        elif cmd == "beep":
            for n in names:
                print(f"{n} 부저"); bins.beep(n); time.sleep(0.5)
        else:
            print("사용법: demo.py [open|servo|beep] [칸]  /  demo.py angle 칸 각도   (칸: " + ", ".join(BINS) + ")")
    except KeyboardInterrupt:
        print("\n중단됨")
    finally:
        bins.shutdown()
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1:
        sys.exit(hw_cli(sys.argv[1:]))
    main()
