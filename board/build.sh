#!/bin/bash
# Orange Pi 5 Plus (RK3588)에서 실행
# 필요: /usr/lib/librkllmrt.so, /usr/local/include/rkllm.h (RKLLM runtime 1.2.3)
set -e
cd "$(dirname "$0")"
g++ -O2 llm_server.cpp -o llm_server -lrkllmrt
g++ -O2 ../eval/eval_board.cpp -o ../eval/eval_board -lrkllmrt
echo "빌드 완료: board/llm_server, eval/eval_board"
