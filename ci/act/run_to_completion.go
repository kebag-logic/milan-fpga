// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
package runner

import (
	"context"
	"errors"
	"fmt"
	"strconv"
	"time"

	"github.com/nektos/act/pkg/common"
)

// RunToCompletionVariable is the act --env pair that selects run-to-completion:
// scripts/act_ci.py --run-to-completion passes it, and no other value or source
// (such as the invoking process's environment) selects the mode.
const RunToCompletionVariable = "MILAN_CI_RUN_TO_COMPLETION"

// defaultJobTimeout is GitHub's limit for a job that names no timeout-minutes.
const defaultJobTimeout = 360 * time.Minute

// runsToCompletion reports whether the plan's --env pairs select run-to-completion.
func runsToCompletion(config *Config) bool {
	return config.Env[RunToCompletionVariable] == "1"
}

// jobTimeout is a job leg's evaluated timeout-minutes, GitHub's default when it
// names none. Hosted runners enforce it; act 0.2.89 only logs it. Omission is
// decided on the written value: act's Interpolate returns "" both for an
// expression it cannot evaluate and for one that evaluates to nothing, and
// either is refused rather than read as no limit.
func jobTimeout(ctx context.Context, rc *RunContext) (time.Duration, error) {
	written := rc.Run.Job().TimeoutMinutes
	if written == "" {
		return defaultJobTimeout, nil
	}
	raw := rc.ExprEval.Interpolate(ctx, written)
	minutes, err := strconv.ParseFloat(raw, 64)
	if err != nil || minutes <= 0 {
		return 0, fmt.Errorf("timeout-minutes %q (evaluated %q) is not a positive number of minutes", written, raw)
	}
	return time.Duration(minutes * float64(time.Minute)), nil
}

// concludeFailed records a job that cannot run as failed, as a failed step
// would be: its job error, its result for dependents, and its one conclusion
// in the result stream. The context must come from RecordedJobExecutor.
func concludeFailed(ctx context.Context, rc *RunContext, err error) {
	common.Logger(ctx).Errorf("%v", err)
	common.SetJobError(ctx, err)
	setJobResult(ctx, rc, rc, false)
}

// jobCleanupGrace is how long a leg past its timeout-minutes still has for the
// steps act runs after a cancellation (always() steps, post steps, cleanup)
// before its whole context ends. A variable only so tests can shorten it.
var jobCleanupGrace = 10 * time.Minute

type jobDeadlineKey struct{}

// jobDeadline is one leg's timeout, carried to recordJobTimeout.
type jobDeadline struct {
	ctx   context.Context
	limit time.Duration
}

// withJobDeadline holds one leg to its timeout-minutes under run-to-completion,
// where no sibling's failure cancels a hung leg any more. The deadline starts
// after admission, ends only this leg, and goes through act's own job
// cancellation (the context Ctrl+C cancels): the running step is cancelled,
// the remaining steps run only if their `if:` admits a cancelled job, and post
// steps and container cleanup run under the leg's live context, as GitHub does
// for a timed-out job. Only a leg still running jobCleanupGrace later loses its
// whole context; the error it then returns stops admission (JobAdmission.Wrap).
// The job executor applies it only once the job's `if:` has admitted the leg,
// so a skipped job's timeout-minutes is never read. Without run-to-completion
// the leg runs exactly as before.
func withJobDeadline(rc *RunContext, executor common.Executor) common.Executor {
	return func(ctx context.Context) error {
		if !common.RunsToCompletion(ctx) {
			return executor(ctx)
		}
		limit, err := jobTimeout(ctx, rc)
		if err != nil {
			concludeFailed(ctx, rc, err)
			return nil
		}
		cancellation := common.JobCancelContext(ctx)
		if cancellation == nil {
			cancellation = context.Background()
		}
		deadline, stopDeadline := context.WithTimeout(cancellation, limit)
		defer stopDeadline()
		hard, stopHard := context.WithTimeout(ctx, limit+jobCleanupGrace)
		defer stopHard()
		job := common.WithJobCancelContext(hard, deadline)
		return executor(context.WithValue(job, jobDeadlineKey{}, jobDeadline{deadline, limit}))
	}
}

// recordJobTimeout fails a leg whose deadline passed. The job executor calls it
// just before it sets the leg's result, on the job's own goroutine, so a
// deadline that fell between two steps (act then skips the rest without any
// error) still fails the leg. An interrupt (Ctrl+C) is not a timeout.
func recordJobTimeout(ctx context.Context) {
	deadline, bounded := ctx.Value(jobDeadlineKey{}).(jobDeadline)
	if !bounded || !errors.Is(deadline.ctx.Err(), context.DeadlineExceeded) {
		return
	}
	err := fmt.Errorf("job exceeded its timeout-minutes (%v)", deadline.limit)
	common.Logger(ctx).Errorf("%v", err)
	if common.JobError(ctx) == nil {
		common.SetJobError(ctx, err)
	}
}
