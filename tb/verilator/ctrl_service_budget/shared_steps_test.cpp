// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// A toy simulation behind shared_steps.hpp, for shared_steps_test.py. Its state takes in
// every step and prints after each, so a log shows any step missed, added or taken from
// another script. Each step also leaves the process's number in the file TRACE, which
// shows how many processes simulate at one time.
#include "shared_steps.hpp"
#include <csignal>
#include <cstdint>
#include <cstdlib>

int main(int argc, char** argv) {
    SharedSteps script;
    int status = 0;
    try {
        if (argc == 4 && std::string(argv[1]) == "--shared") script.open_list(argv[2], std::stoi(argv[3]));
        else script.open(argv[argc - 1]);
        const int trace = ::open(std::getenv("TRACE"), O_WRONLY | O_APPEND | O_CREAT, 0644);
        std::uint64_t state = 1;
        for (std::size_t at = 0; at < script.steps().size(); ++at) {
            for (int poll = 0; poll < 3; ++poll) script.part(at);   // a bench asks again while a step waits
            const Step& step = script.steps()[at];
            if (step.op == "die") std::raise(SIGKILL);
            if (step.op == "throw") throw std::runtime_error("thrown");
            if (step.op == "sleep") usleep(1000 * std::stoi(step.args.at(0)));
            for (const char c : step.op + (step.args.empty() ? "" : step.args[0])) state = state * 1099511628211ULL + c;
            std::printf("%zu %s %llu\n", at, step.op.c_str(), static_cast<unsigned long long>(state));
            const std::string mark = std::to_string(getpid()) + "\n";
            if (write(trace, mark.data(), mark.size()) < 0) return 1;
        }
    } catch (const std::exception& error) {
        std::printf("FAIL %s\n", error.what());
        status = 1;
    }
    script.finish(status);
}
