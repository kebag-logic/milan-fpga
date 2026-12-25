// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
package common

import (
	"context"
	"errors"
	"sync"
)

// StepFailure is a job that failed and then finished its cleanup, as
// RecordedJobExecutor reports it. Any other executor error, such as a failed
// container setup or removal, may leave the job's CPU range in use.
type StepFailure struct{ Err error }

func (failure StepFailure) Error() string { return failure.Err.Error() }

func (failure StepFailure) Unwrap() error { return failure.Err }

// RecordedJobExecutor exposes failed steps after the job's cleanup has finished.
// The upstream job executor records step failures in its context and returns nil.
func RecordedJobExecutor(executor Executor) Executor {
	return func(ctx context.Context) error {
		jobContext := WithJobErrorContainer(ctx)
		if err := executor(jobContext); err != nil {
			return err
		}
		if err := JobError(jobContext); err != nil {
			return StepFailure{err}
		}
		return nil
	}
}

// RecordJobError fails the job running under ctx with err, unless it has
// already failed. Outside a job (no RecordedJobExecutor context) it does
// nothing, where SetJobError would panic.
func RecordJobError(ctx context.Context, err error) {
	if container, ok := ctx.Value(jobErrorContextKeyVal).(map[string]error); ok && container["error"] == nil {
		container["error"] = err
	}
}

type runToCompletionKey struct{}

// WithRunToCompletion marks a plan whose job failures stop nothing else: every
// job is still admitted and run, and the first failure is still returned at the
// end. A failed cleanup still stops admission (JobAdmission.Wrap). Batched full
// runs use it so one red job does not hide every other red job.
func WithRunToCompletion(ctx context.Context) context.Context {
	return context.WithValue(ctx, runToCompletionKey{}, true)
}

// RunsToCompletion reports whether ctx carries WithRunToCompletion.
func RunsToCompletion(ctx context.Context) bool {
	complete, _ := ctx.Value(runToCompletionKey{}).(bool)
	return complete
}

// JobAdmission shares one physical-container limit across nested job matrices.
type JobAdmission struct {
	ctx      context.Context
	cancel   context.CancelFunc
	slots    chan string
	lock     sync.Mutex
	failure  error
	complete bool
}

func NewJobAdmission(ctx context.Context, limit int) *JobAdmission {
	if limit < 1 {
		limit = 1
	}
	child, cancel := context.WithCancel(ctx)
	gate := &JobAdmission{ctx: child, cancel: cancel, slots: make(chan string, limit),
		complete: RunsToCompletion(ctx)}
	for i := 0; i < limit; i++ {
		gate.slots <- ""
	}
	return gate
}

func (gate *JobAdmission) Close() { gate.cancel() }

func (gate *JobAdmission) stopped() error {
	if gate.failure != nil {
		return gate.failure
	}
	return gate.ctx.Err()
}

// Wrap reserves a container slot only for an actual matrix leg, never its group.
func (gate *JobAdmission) Wrap(executor Executor) Executor {
	return func(parent context.Context) error {
		ctx, cancel := context.WithCancel(parent)
		stop := context.AfterFunc(gate.ctx, cancel)
		defer stop()
		defer cancel()
		var cpus string
		select {
		case <-ctx.Done():
			gate.lock.Lock()
			defer gate.lock.Unlock()
			if err := gate.stopped(); err != nil {
				return err
			}
			return ctx.Err()
		case cpus = <-gate.slots:
		}
		defer func() { gate.slots <- cpus }()
		gate.lock.Lock()
		if err := gate.stopped(); err != nil {
			gate.lock.Unlock()
			return err
		}
		if err := ctx.Err(); err != nil {
			gate.lock.Unlock()
			return err
		}
		gate.lock.Unlock()
		err := executor(context.WithValue(ctx, jobCPUKey{}, cpus))
		gate.lock.Lock()
		defer gate.lock.Unlock()
		if gate.complete {
			// A failed job ends only itself, and the next leg takes its freed
			// range. Any other error may leave that range in use, so nothing more
			// is admitted, while the jobs already running finish.
			var failed StepFailure
			if err != nil && !errors.As(err, &failed) && gate.failure == nil {
				gate.failure = err
			}
			return err
		}
		if err != nil && gate.failure == nil {
			gate.failure = err
			gate.cancel()
		}
		if gate.failure != nil {
			return gate.failure
		}
		return err
	}
}
