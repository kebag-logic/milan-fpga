// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// Two hooks a bench adds when a refactoring needs evidence from it: an output
// digest and a coverage writer. Neither changes what the bench checks.
//
// WHY THIS EXISTS. A pull request that moves RTL into a new module claims
// the design behaves exactly as before. The formal proof
// (scripts/region_equiv.py, added by P0a-2) covers the moved logic and its wiring in the
// parent; the regression shows the rest, but only through what each bench
// chooses to check. The digest closes that gap cheaply: it folds every output
// of the bench's top into one hash at every clock edge, so two builds whose
// outputs differ in one bit on one cycle print different digests. Run the
// bench on the parent and on the candidate and compare the two lines.
//
// The coverage writer answers the question before a move: does the
// regression reach every arm of the region at all? Verilator never writes
// coverage on its own, and by the time `main` returns the model and its
// counters are gone, so the bench calls `write_coverage()` while its model is
// alive (scripts/region_coverage.py reads the file).
//
// WHY A SEPARATE HEADER. `verilator_harness.hpp` has byte-identical copies in
// the two processor submodules, kept in step by scripts/check_cpp_idiom.py;
// these hooks are superproject-only, so they live beside it instead.
//
// Usage, in a bench built from obj_dir/V<top>.h:
//
//     python3 scripts/output_digest.py --header obj_dir/Vtop.h --output obj_dir/Vtop_outputs.hpp
//
//     #include "proof_hooks.hpp"
//     #include "Vtop_outputs.hpp"         // fold_outputs(), generated
//     milan::tb::OutputDigest digest;
//     ... after the eval() of every clock edge, rising and falling:  fold_outputs(digest, *model);
//     ... at the end:  digest.print("top");  milan::tb::write_coverage();
//
// The digest line reads `output digest top: 0x<16 hex digits> over <n> samples`.

#ifndef MILAN_TB_PROOF_HOOKS_HPP
#define MILAN_TB_PROOF_HOOKS_HPP

#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <type_traits>

#include "verilated.h"
#if VM_COVERAGE
#include "verilated_cov.h"
#endif

namespace milan::tb {

//! A 64-bit FNV-1a hash of every value folded into it, in order.
//!
//! FNV-1a is used because it is short enough to read in full and every bit of
//! every byte reaches the result; it is not a cryptographic hash, and nothing
//! here needs one: the two runs being compared are both ours.
class OutputDigest {
 public:
    //! Fold one output: a Verilated scalar, a 64-bit word or a `VlWide` array.
    template <class Value>
    void fold(const Value& value) {
        static_assert(std::is_trivially_copyable_v<Value>, "fold the port's storage, not a handle to it");
        const auto* bytes = reinterpret_cast<const unsigned char*>(&value);
        for (std::size_t i = 0; i < sizeof(Value); ++i) {
            hash_ = (hash_ ^ bytes[i]) * kPrime;
        }
    }

    //! Mark the end of one sample (one clock edge), so a value that moves from
    //! one output to the next on the following edge cannot hash the same.
    void end_sample() {
        hash_ = (hash_ ^ kSampleMark) * kPrime;
        ++samples_;
    }

    std::uint64_t value() const noexcept { return hash_; }
    std::uint64_t samples() const noexcept { return samples_; }

    //! Print the digest line, the one shape a comparison script reads.
    void print(const char* label) const {
        std::printf("output digest %s: 0x%016llx over %llu samples\n", label,
                    static_cast<unsigned long long>(hash_), static_cast<unsigned long long>(samples_));
    }

 private:
    static constexpr std::uint64_t kOffset = 14695981039346656037ULL;
    static constexpr std::uint64_t kPrime = 1099511628211ULL;
    static constexpr unsigned char kSampleMark = 0xa5;

    std::uint64_t hash_ = kOffset;
    std::uint64_t samples_ = 0;
};

//! Write the coverage counters of every live model, when the bench was built
//! with Verilator's `--coverage-line` or `--coverage-toggle`; otherwise do
//! nothing. The file is `$MILAN_TB_COVERAGE` when set, else `coverage.dat`
//! in the working directory. Call it before the model goes out of scope.
inline void write_coverage() {
#if VM_COVERAGE
    const char* path = std::getenv("MILAN_TB_COVERAGE");
    Verilated::threadContextp()->coveragep()->write(path != nullptr ? path : "coverage.dat");
#endif
}

}  // namespace milan::tb

#endif  // MILAN_TB_PROOF_HOOKS_HPP
