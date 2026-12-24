// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
package common

import (
	"context"
	"errors"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func verifyFailure(t *testing.T, dispatch func(int, ...Executor) Executor) {
	var started atomic.Int32
	var cleaned atomic.Int32
	var ready sync.WaitGroup
	ready.Add(4)
	failure := errors.New("planted job failure")
	executors := make([]Executor, 40)
	for i := range executors {
		executors[i] = func(ctx context.Context) error {
			index := started.Add(1)
			defer cleaned.Add(1)
			if index > 4 {
				t.Error("a queued job was admitted after failure")
				return nil
			}
			ready.Done()
			ready.Wait()
			if index == 1 {
				return failure
			}
			<-ctx.Done()
			return ctx.Err()
		}
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := dispatch(4, executors...)(ctx); !errors.Is(err, failure) {
		t.Fatalf("lost first failure: %v", err)
	}
	if started.Load() != 4 || cleaned.Load() != 4 {
		t.Fatalf("started=%d cleaned=%d", started.Load(), cleaned.Load())
	}
}

func verifySuccess(t *testing.T, dispatch func(int, ...Executor) Executor) {
	var started atomic.Int32
	var running atomic.Int32
	var peak atomic.Int32
	var ready sync.WaitGroup
	ready.Add(4)
	executors := make([]Executor, 40)
	for i := range executors {
		executors[i] = func(_ context.Context) error {
			active := running.Add(1)
			defer running.Add(-1)
			for old := peak.Load(); active > old && !peak.CompareAndSwap(old, active); old = peak.Load() {
			}
			if started.Add(1) <= 4 {
				ready.Done()
				ready.Wait()
			}
			return nil
		}
	}
	if err := dispatch(4, executors...)(context.Background()); err != nil {
		t.Fatal(err)
	}
	if started.Load() != 40 || running.Load() != 0 || peak.Load() != 4 {
		t.Fatalf("started=%d running=%d peak=%d", started.Load(), running.Load(), peak.Load())
	}
}

func verifyCancelled(t *testing.T, dispatch func(int, ...Executor) Executor) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	called := false
	err := dispatch(4, func(context.Context) error { called = true; return nil })(ctx)
	if !errors.Is(err, context.Canceled) || called {
		t.Fatalf("err=%v called=%t", err, called)
	}
}

// nestedDispatch models four independent workflows, each with a four-wide matrix.
func nestedDispatch(limit int, executors ...Executor) Executor {
	return func(ctx context.Context) error {
		gate := NewJobAdmission(ctx, limit)
		defer gate.Close()
		groups := make([]Executor, 4)
		for group := range groups {
			legs := make([]Executor, 0)
			for index := group; index < len(executors); index += len(groups) {
				legs = append(legs, gate.Wrap(executors[index]))
			}
			groups[group] = NewFailFastParallelExecutor(4, legs...)
		}
		return NewFailFastParallelExecutor(4, groups...)(ctx)
	}
}

func TestBoundedDispatcher(t *testing.T) {
	for name, dispatch := range map[string]func(int, ...Executor) Executor{
		"flat": NewFailFastParallelExecutor, "nested": nestedDispatch,
	} {
		t.Run(name+"/failure", func(t *testing.T) { verifyFailure(t, dispatch) })
		t.Run(name+"/success", func(t *testing.T) { verifySuccess(t, dispatch) })
		t.Run(name+"/cancelled", func(t *testing.T) { verifyCancelled(t, dispatch) })
	}
}

func TestBoundedRecordedFailure(t *testing.T) {
	verifyFailure(t, func(limit int, executors ...Executor) Executor {
		wrapped := make([]Executor, len(executors))
		for index, executor := range executors {
			wrapped[index] = RecordedJobExecutor(func(ctx context.Context) error {
				// This is the upstream job executor's failed-step convention.
				if err := executor(ctx); err != nil {
					SetJobError(ctx, err)
				}
				return nil
			})
		}
		return nestedDispatch(limit, wrapped...)
	})
}

// verifyRunToCompletion: under WithRunToCompletion a failed job stops nothing.
// Every one of the 40 jobs is admitted and run to its end, at most four at once,
// and the planted failure is still the run's result. The failures are failed
// jobs, as RecordedJobExecutor reports them (StepFailure).
func verifyRunToCompletion(t *testing.T, dispatch func(int, ...Executor) Executor) {
	var started atomic.Int32
	var running atomic.Int32
	var peak atomic.Int32
	var cancelled atomic.Int32
	failure := StepFailure{errors.New("planted job failure")}
	executors := make([]Executor, 40)
	for i := range executors {
		executors[i] = func(ctx context.Context) error {
			active := running.Add(1)
			defer running.Add(-1)
			for old := peak.Load(); active > old && !peak.CompareAndSwap(old, active); old = peak.Load() {
			}
			index := started.Add(1)
			time.Sleep(time.Millisecond)
			if ctx.Err() != nil {
				cancelled.Add(1)
			}
			if index == 1 || index == 17 {
				return failure
			}
			return nil
		}
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := dispatch(4, executors...)(WithRunToCompletion(ctx)); !errors.Is(err, failure) {
		t.Fatalf("lost the failure: %v", err)
	}
	if started.Load() != 40 || running.Load() != 0 || peak.Load() > 4 || cancelled.Load() != 0 {
		t.Fatalf("started=%d running=%d peak=%d cancelled=%d",
			started.Load(), running.Load(), peak.Load(), cancelled.Load())
	}
}

func TestBoundedRunToCompletion(t *testing.T) {
	for name, dispatch := range map[string]func(int, ...Executor) Executor{
		"flat": NewFailFastParallelExecutor, "nested": nestedDispatch,
	} {
		t.Run(name, func(t *testing.T) { verifyRunToCompletion(t, dispatch) })
	}
	if RunsToCompletion(context.Background()) || !RunsToCompletion(WithRunToCompletion(context.Background())) {
		t.Fatal("run-to-completion marker is not carried by its context only")
	}
}
