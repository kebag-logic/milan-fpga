// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
package common

import (
	"context"
	"sync"
)

// RecordedJobExecutor exposes failed steps after the job's cleanup has finished.
// The upstream job executor records step failures in its context and returns nil.
func RecordedJobExecutor(executor Executor) Executor {
	return func(ctx context.Context) error {
		jobContext := WithJobErrorContainer(ctx)
		if err := executor(jobContext); err != nil {
			return err
		}
		return JobError(jobContext)
	}
}

type runToCompletionKey struct{}

// WithRunToCompletion marks a plan whose failures stop nothing else: every job
// is still admitted and run, and the first failure is still returned at the end.
// Batched full runs use it so one red job does not hide every other red job.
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
		if gate.complete {
			// A failed leg ends only itself; the next leg takes the freed slot.
			return err
		}
		gate.lock.Lock()
		defer gate.lock.Unlock()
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
