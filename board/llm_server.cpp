// 한 줄 입력 → 한 줄 출력 LLM 서버 (파이썬에서 subprocess로 사용)
// 빌드: g++ -O2 llm_server.cpp -o llm_server -lrkllmrt
// 실행: ./llm_server 모델.rkllm   → stdin에 문장 한 줄, stdout에 "결과\t걸린ms"
#include <cstddef>
#include <cstdlib>
#include "rkllm.h"
#include <chrono>
#include <cstdio>
#include <cstring>
#include <iostream>
#include <string>

static std::string g_out;

static int callback(RKLLMResult *r, void *, LLMCallState state) {
    if (state == RKLLM_RUN_NORMAL && r && r->text) g_out += r->text;
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "usage: %s model.rkllm\n", argv[0]); return 1; }
    RKLLMParam p = rkllm_createDefaultParam();
    p.model_path = argv[1];
    p.top_k = 1;
    p.temperature = 0.8;
    p.max_new_tokens = 32;
    p.max_context_len = 512;
    p.skip_special_token = false;
    p.extend_param.base_domain_id = 0;
    p.extend_param.embed_flash = 1;
    p.extend_param.enabled_cpus_num = 4;
    p.extend_param.enabled_cpus_mask = CPU4 | CPU5 | CPU6 | CPU7;

    LLMHandle h = nullptr;
    if (rkllm_init(&h, &p, callback) != 0) { fprintf(stderr, "init failed\n"); return 1; }
    RKLLMInferParam ip;
    memset(&ip, 0, sizeof(ip));
    ip.mode = RKLLM_INFER_GENERATE;
    ip.keep_history = 0;

    printf("READY\n");
    fflush(stdout);

    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.empty()) { printf("\t0\n"); fflush(stdout); continue; }
        g_out.clear();
        RKLLMInput in;
        memset(&in, 0, sizeof(in));
        in.role = "user";
        in.input_type = RKLLM_INPUT_PROMPT;
        in.prompt_input = (char *)line.c_str();
        auto t0 = std::chrono::steady_clock::now();
        rkllm_run(h, &in, &ip, nullptr);
        double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
        for (auto &c : g_out) if (c == '\n' || c == '\t') c = ' ';
        printf("%s\t%.0f\n", g_out.c_str(), ms);
        fflush(stdout);
    }
    rkllm_destroy(h);
    return 0;
}
