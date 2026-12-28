// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// Stimulus scripts that start with the same steps, simulated as one run. The run
// simulates the steps they share once and forks where they part, so each script's
// log is, byte for byte, the one its own run prints. shared_steps_test.py holds that.
//
// The simulation must be deterministic and single-threaded: a forked process keeps
// only the thread that called fork.
#pragma once
#include <algorithm>
#include <cstdio>
#include <fcntl.h>
#include <fstream>
#include <map>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <sys/prctl.h>
#include <sys/wait.h>
#include <tuple>
#include <unistd.h>
#include <utility>
#include <vector>

struct Step {
    std::string op;
    std::vector<std::string> args;
    bool operator<(const Step& other) const { return std::tie(op, args) < std::tie(other.op, other.args); }
};

inline std::vector<Step> read_steps(const std::string& path) {
    std::ifstream input(path);
    if (!input) throw std::runtime_error("cannot open stimulus script " + path);
    std::vector<Step> steps;
    for (std::string line; std::getline(input, line);) {
        if (line.empty() || line[0] == '#') continue;
        std::istringstream words(line);
        Step step;
        words >> step.op;
        for (std::string word; words >> word;) step.args.push_back(word);
        steps.push_back(step);
    }
    if (steps.empty() || steps.back().op != "end") throw std::runtime_error("script must end with end");
    return steps;
}

class SharedSteps {
public:
    // One script, its output left where it goes.
    void open(const std::string& script) { mine_ = {{read_steps(script), ""}}; }

    // Every script of a list, a script's path, a tab and its log's path a line; at most `jobs` processes simulate at
    // one time.
    void open_list(const std::string& list, int jobs) {
        std::ifstream lines(list);
        std::set<std::vector<Step>> all;
        for (std::string script, log; std::getline(lines, script, '\t') && std::getline(lines, log);)
            if (all.insert(read_steps(script)).second) mine_.push_back({read_steps(script), log});
            else throw std::runtime_error(script + " is another script of the run");
        if (mine_.empty() || jobs < 1) throw std::runtime_error("a shared run needs a script and a job");
        // An orphan of a process that died comes to this one, which waits for it (finish).
        if (pipe(jobs_) != 0 || prctl(PR_SET_CHILD_SUBREAPER, 1) != 0) throw std::runtime_error("cannot share a run");
        for (int spare = 1; spare < jobs; ++spare) give_job();
        write_to(mine_.front().log);
    }

    const std::vector<Step>& steps() const { return mine_.front().steps; }

    // Before step `at`: fork a process for every other step a script takes there. In a forked process steps() are
    // another script's.
    void part(std::size_t at) {
        if (mine_.size() == 1 || at < parted_) return;
        parted_ = at + 1;
        std::map<Step, std::vector<Script>> ways;
        for (const Script& script : mine_) ways[script.steps.at(at)].push_back(script);
        const Step own = steps().at(at);
        const std::string shared_log = mine_.front().log;
        std::fflush(stdout);
        const off_t shared = lseek(STDOUT_FILENO, 0, SEEK_CUR);
        for (const auto& [step, scripts] : ways) {
            if (step < own || own < step) {
                const pid_t child = fork();
                if (child < 0) throw std::runtime_error("cannot fork");
                if (child > 0) continue;
                mine_ = scripts;
                write_to(mine_.front().log);
                copy(shared_log, shared);
                take_job();
                return;
            }
        }
        mine_ = ways.at(own);
    }

    // End this process, once every process it forked has ended.
    [[noreturn]] void finish(int status) {
        std::fflush(stdout);
        if (jobs_[1] >= 0) give_job();
        for (int ended = 0; waitpid(-1, &ended, 0) > 0;) {
            if (WIFSIGNALED(ended)) give_job();   // it died with its job
            if (ended != 0) status = 1;
        }
        // Not exit: a forked process has the model's thread pool without its threads, and exit would wait for them.
        _exit(status);
    }

private:
    struct Script { std::vector<Step> steps; std::string log; };

    static void write_to(const std::string& log) {
        const int file = ::open(log.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0644);
        if (file < 0 || dup2(file, STDOUT_FILENO) < 0 || dup2(file, STDERR_FILENO) < 0)
            throw std::runtime_error("cannot write " + log);
        close(file);
    }
    static void copy(const std::string& log, off_t bytes) {
        std::ifstream from(log, std::ios::binary);
        std::vector<char> block(1 << 20);
        for (off_t left = bytes; left > 0;) {
            const auto size = std::min<off_t>(left, block.size());
            if (!from.read(block.data(), size) || write(STDOUT_FILENO, block.data(), size) != size)
                throw std::runtime_error("cannot copy " + log);
            left -= size;
        }
    }
    void give_job() { if (write(jobs_[1], "j", 1) != 1) throw std::runtime_error("cannot give a job back"); }
    void take_job() { char job; if (read(jobs_[0], &job, 1) != 1) throw std::runtime_error("cannot take a job"); }

    std::vector<Script> mine_;   // the scripts this process still stands for; its own is the first
    std::size_t parted_ = 0;     // the steps before this one are the same in all of them
    int jobs_[2] = {-1, -1};     // a pipe that holds a byte for each job no process has
};
