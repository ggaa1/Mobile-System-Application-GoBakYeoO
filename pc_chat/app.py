import os
import re
import time
import threading
from typing import Any

import torch
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from transformers import AutoModelForCausalLM, AutoTokenizer
from transformers.generation.streamers import BaseStreamer

MODEL_PATH = os.getenv("MODEL_PATH", "/workspace/round6")
MAX_NEW_TOKENS = int(os.getenv("MAX_NEW_TOKENS", "128"))

app = FastAPI(title="스마트 분리수거 도우미 API", version="1.0.0")

tokenizer = None
model = None

BIN_LABELS = {
    "paper": "종이",
    "plastic": "플라스틱",
    "can": "캔",
    "vinyl": "비닐",
    "glass": "유리",
    "general": "일반쓰레기",
    "food": "음식물쓰레기",
}


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


class TimingStreamer(BaseStreamer):
    """모델이 새 토큰을 생성하는 시점을 측정한다."""

    def __init__(self):
        self.prompt_seen = False
        self.first_token_time = None
        self.generated_token_count = 0
        self.first_token_event = threading.Event()

    def put(self, value):
        # 첫 put은 입력 프롬프트이므로 생성 토큰에서 제외한다.
        if not self.prompt_seen:
            self.prompt_seen = True
            return

        token_count = value.numel()
        if token_count == 0:
            return

        now = time.perf_counter()

        if self.first_token_time is None:
            self.first_token_time = now
            self.first_token_event.set()

        self.generated_token_count += token_count

    def end(self):
        # EOS 또는 생성 종료
        self.first_token_event.set()


def parse_model_output(raw: str) -> dict[str, Any]:
    """모델 출력에서 함수명과 파라미터를 해석한다."""
    cleaned = raw.strip()
    match = re.search(r"<([a-zA-Z_][\w-]*)\s*>\s*\((.*?)\)", cleaned, re.S)
    function = match.group(1).lower() if match else "unknown"
    args_text = match.group(2).strip() if match else ""

    params: dict[str, str] = {}

    if args_text:
        for key, quote, value in re.findall(
            r"""([\w-]+)\s*=\s*(["'])(.*?)\2""",
            args_text,
        ):
            params[key] = value

        if not params:
            for key, value in re.findall(
                r"""([\w-]+)\s*=\s*([^,\s)]+)""",
                args_text,
            ):
                params[key] = value.strip('"\'')

    material = params.get("material", "").lower()
    period = params.get("period", "").lower()

    if function == "sort":
        label = BIN_LABELS.get(material, material or "분류 결과 확인 필요")
        answer = f"{label} 분리배출로 분류했습니다. 지역별 배출 기준도 확인해 주세요."
        action = f"{label} 칸 안내"
        opened = [material] if material in BIN_LABELS else []
        function_label = "sort · 품목 배출"

    elif function == "none":
        answer = "어떤 물건을 버리려는지 조금 더 구체적으로 알려 주세요."
        action = "칸을 열지 않음 · 추가 질문"
        opened = []
        function_label = "none · 되묻기"

    elif function == "stats":
        period_label = {
            "week": "이번 주",
            "month": "이번 달",
            "today": "오늘",
        }.get(period, "선택한 기간")
        answer = (
            f"{period_label} 배출 통계를 조회하는 요청으로 분류했습니다. "
            "실제 배출 기록 연동은 별도로 필요합니다."
        )
        action = "배출 기록 조회 요청"
        opened = []
        function_label = "stats · 통계 조회"

    elif function == "guide":
        answer = "왼쪽부터 종이, 플라스틱, 캔, 비닐, 유리 칸 순서입니다."
        action = "분리수거함 배치 안내"
        opened = ["paper", "plastic", "can", "vinyl", "glass"]
        function_label = "guide · 사용법 안내"

    else:
        answer = "모델 응답을 받았습니다. 출력 형식을 확인해 주세요."
        action = "모델 출력 확인 필요"
        opened = []
        function_label = "unknown · 출력 확인"

    return {
        "function": function,
        "function_label": function_label,
        "params": params,
        "raw_output": cleaned or "(빈 응답)",
        "answer": answer,
        "action": action,
        "open_bins": opened,
    }


@app.on_event("startup")
def load_model() -> None:
    global tokenizer, model

    if not os.path.isdir(MODEL_PATH):
        raise RuntimeError(f"모델 경로를 찾을 수 없습니다: {MODEL_PATH}")

    if not torch.cuda.is_available():
        raise RuntimeError(
            "CUDA GPU를 사용할 수 없습니다. Docker의 --gpus all 설정을 확인하세요."
        )

    print(f"[model] tokenizer loading: {MODEL_PATH}", flush=True)
    tokenizer = AutoTokenizer.from_pretrained(
        MODEL_PATH,
        local_files_only=True,
    )

    print("[model] weights loading to CUDA (bfloat16)", flush=True)
    model = AutoModelForCausalLM.from_pretrained(
        MODEL_PATH,
        torch_dtype=torch.bfloat16,
        device_map="cuda",
        local_files_only=True,
        low_cpu_mem_usage=True,
    )

    model.eval()
    print("[model] Round 6 ready", flush=True)


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok" if model is not None else "loading",
        "model_path": MODEL_PATH,
        "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
    }


@app.post("/api/chat")
def chat(req: ChatRequest) -> dict[str, Any]:
    if model is None or tokenizer is None:
        raise HTTPException(
            status_code=503,
            detail="모델이 아직 준비되지 않았습니다.",
        )

    message = req.message.strip()

    if not message:
        raise HTTPException(status_code=400, detail="질문을 입력해 주세요.")

    prompt = (
        "Below is the query from the users, please choose the correct function "
        "and generate the parameters to call the function. Query: " + message
    )

    inputs = tokenizer(prompt, return_tensors="pt").to("cuda")
    streamer = TimingStreamer()

    output_holder = {}
    error_holder = {}

    def generate():
        try:
            with torch.inference_mode():
                output_holder["output"] = model.generate(
                    **inputs,
                    max_new_tokens=MAX_NEW_TOKENS,
                    do_sample=False,
                    pad_token_id=(
                        tokenizer.pad_token_id
                        if tokenizer.pad_token_id is not None
                        else tokenizer.eos_token_id
                    ),
                    eos_token_id=tokenizer.eos_token_id,
                    streamer=streamer,
                )
        except Exception as exc:
            error_holder["error"] = exc
            streamer.first_token_event.set()

    # TTFT 측정은 생성 요청 직전에 시작한다.
    started = time.perf_counter()

    generation_thread = threading.Thread(target=generate, daemon=True)
    generation_thread.start()

    # 첫 생성 토큰이 나오거나 생성 오류가 발생할 때까지 기다린다.
    streamer.first_token_event.wait()

    first_token_time = streamer.first_token_time
    ttft_ms = (
        round((first_token_time - started) * 1000, 2)
        if first_token_time is not None
        else None
    )

    generation_thread.join()
    finished = time.perf_counter()

    if "error" in error_holder:
        raise HTTPException(
            status_code=500,
            detail=f"모델 생성 오류: {error_holder['error']}",
        )

    output = output_holder["output"]

    # 모델이 실제로 생성한 토큰 수를 출력 결과에서 계산한다.
    prompt_token_count = inputs["input_ids"].shape[1]
    generated = output[0][prompt_token_count:]
    generated_tokens = generated.numel()

    elapsed_seconds = finished - started
    response_ms = round(elapsed_seconds * 1000, 2)

    tokens_per_second = (
        round(generated_tokens / elapsed_seconds, 2)
        if elapsed_seconds > 0
        else 0.0
    )

    raw = tokenizer.decode(
        generated,
        skip_special_tokens=False,
    ).strip()
    raw = raw.replace("<hs_end>", "").strip()

    parsed = parse_model_output(raw)

    print(
        f"[metrics] TTFT={ttft_ms} ms, "
        f"response={response_ms} ms, "
        f"tokens={generated_tokens}, "
        f"tokens/sec={tokens_per_second}",
        flush=True,
    )

    return {
        "query": message,
        **parsed,
        "response_ms": response_ms,
        "ttft_ms": ttft_ms,
        "tokens_per_second": tokens_per_second,
        "generated_tokens": generated_tokens,
    }


# 정적 웹 페이지 제공
web_dir = os.path.join(os.path.dirname(__file__), "web")
os.makedirs(web_dir, exist_ok=True)

app.mount(
    "/static",
    StaticFiles(directory=web_dir),
    name="static",
)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(os.path.join(web_dir, "index.html"))