// 보드 정확도 측정: ./eval_board 모델.rkllm eval_r6.tsv [건수]
// 결과: 화면에 요약, eval_result.tsv에 건별 결과
#include <cstddef>
#include <cstdlib>
#include "rkllm.h"
#include <chrono>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <vector>

using Clock = std::chrono::steady_clock;

struct Ctx {
    std::string out;
    int tokens = 0;
    bool first = true;
    Clock::time_point t0, t_first;
};

static int callback(RKLLMResult *r, void *userdata, LLMCallState state) {
    Ctx *c = (Ctx *)userdata;
    if (state == RKLLM_RUN_NORMAL && r && r->text) {
        if (c->first) { c->t_first = Clock::now(); c->first = false; }
        c->out += r->text;
        c->tokens++;
    } else if (state == RKLLM_RUN_ERROR) {
        fprintf(stderr, "run error\n");
    }
    return 0;
}

static std::string trim(const std::string &s) {
    size_t a = s.find_first_not_of(" \t\r\n"), b = s.find_last_not_of(" \t\r\n");
    return a == std::string::npos ? "" : s.substr(a, b - a + 1);
}

// <hs_end>까지만 잘라서 비교
static std::string cut(const std::string &s) {
    std::string t = trim(s);
    size_t p = t.find("<hs_end>");
    return p == std::string::npos ? t : t.substr(0, p + 8);
}

static std::string func_of(const std::string &s) {
    size_t a = s.find('<'), b = s.find('>');
    return (a == 0 && b != std::string::npos) ? s.substr(1, b - 1) : "?";
}

int main(int argc, char **argv) {
    if (argc < 3) { printf("usage: %s model.rkllm eval_r6.tsv [N]\n", argv[0]); return 1; }
    int limit = argc > 3 ? atoi(argv[3]) : 1 << 30;

    struct Item { std::string q, label, cat; };
    std::vector<Item> items;
    std::ifstream in(argv[2]);
    std::string line;
    while (std::getline(in, line) && (int)items.size() < limit) {
        std::stringstream ss(line);
        Item it;
        std::getline(ss, it.q, '\t'); std::getline(ss, it.label, '\t'); std::getline(ss, it.cat, '\t');
        if (!it.q.empty()) items.push_back(it);
    }
    printf("items: %zu\n", items.size());

    RKLLMParam param = rkllm_createDefaultParam();
    param.model_path = argv[1];
    param.top_k = 1;              // greedy, PC 평가와 동일
    param.temperature = 0.8;
    param.max_new_tokens = 32;
    param.max_context_len = 512;
    param.skip_special_token = false;  // 기능 토큰까지 받아야 채점 가능
    param.extend_param.base_domain_id = 0;
    param.extend_param.embed_flash = 1;
    param.extend_param.enabled_cpus_num = 4;
    param.extend_param.enabled_cpus_mask = CPU4 | CPU5 | CPU6 | CPU7;

    LLMHandle h = nullptr;
    if (rkllm_init(&h, &param, callback) != 0) { printf("init failed\n"); return 1; }

    RKLLMInferParam ip;
    memset(&ip, 0, sizeof(ip));
    ip.mode = RKLLM_INFER_GENERATE;
    ip.keep_history = 0;

    std::ofstream res("eval_result.tsv");
    res << "ok\tcat\tquery\tlabel\tpred\tttft_ms\ttotal_ms\ttokens\n";

    std::map<std::string, std::pair<int, int>> per;  // func -> (correct, total)
    int correct = 0, func_correct = 0;
    double sum_ttft = 0, sum_total = 0, sum_gen_ms = 0; long sum_tok = 0;

    for (size_t i = 0; i < items.size(); i++) {
        Ctx c;
        RKLLMInput inp;
        memset(&inp, 0, sizeof(inp));
        inp.role = "user";
        inp.input_type = RKLLM_INPUT_PROMPT;
        inp.prompt_input = (char *)items[i].q.c_str();

        c.t0 = Clock::now();
        rkllm_run(h, &inp, &ip, &c);
        auto t1 = Clock::now();

        std::string pred = cut(c.out), label = trim(items[i].label);
        bool ok = pred == label;
        std::string f = func_of(label);
        double ttft = c.first ? 0 : std::chrono::duration<double, std::milli>(c.t_first - c.t0).count();
        double total = std::chrono::duration<double, std::milli>(t1 - c.t0).count();

        correct += ok;
        func_correct += func_of(pred) == f;
        per[f].first += ok; per[f].second++;
        sum_ttft += ttft; sum_total += total; sum_tok += c.tokens;
        if (c.tokens > 1) sum_gen_ms += total - ttft;

        std::string p1 = pred; for (auto &ch : p1) if (ch == '\t' || ch == '\n') ch = ' ';
        res << ok << '\t' << items[i].cat << '\t' << items[i].q << '\t' << label << '\t' << p1 << '\t'
            << (int)ttft << '\t' << (int)total << '\t' << c.tokens << '\n';

        if ((i + 1) % 100 == 0 || i + 1 == items.size())
            printf("[%zu/%zu] acc %.1f%%  avg %.0f ms\n", i + 1, items.size(), 100.0 * correct / (i + 1), sum_total / (i + 1));
        fflush(stdout);
    }

    size_t n = items.size();
    printf("\n===== 결과 (%zu건) =====\n", n);
    printf("전체 정확도   : %.1f%% (%d/%zu)\n", 100.0 * correct / n, correct, n);
    printf("기능만 정확도 : %.1f%%\n", 100.0 * func_correct / n);
    for (auto &kv : per)
        printf("  %-6s : %.1f%% (%d/%d)\n", kv.first.c_str(), 100.0 * kv.second.first / kv.second.second, kv.second.first, kv.second.second);
    printf("평균 TTFT     : %.0f ms\n", sum_ttft / n);
    printf("평균 응답시간 : %.0f ms\n", sum_total / n);
    printf("생성 속도     : %.1f tok/s\n", sum_gen_ms > 0 ? (sum_tok - (long)n) / (sum_gen_ms / 1000.0) : 0);

    rkllm_destroy(h);
    return 0;
}
