// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
package common

import (
	"context"
	"fmt"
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

// JobAdmission shares one physical-container limit, CPU pool and memory budget across nested job matrices.
type JobAdmission struct {
	ctx     context.Context
	cancel  context.CancelFunc
	lock    sync.Mutex
	failure error
	limit   int
	running int
	pool    map[int]bool
	busy    map[int]bool
	span    int
	memory  int
	used    int
	classes map[string]JobClass
	mapping map[string]string
	waiting []*admissionRequest
}

type admissionRequest struct {
	class JobClass
	grant chan JobPlacement
}

// NewJobAdmission admits at most `limit` jobs at once; a pool gate adds CPUs and memory.
func NewJobAdmission(ctx context.Context, limit int) *JobAdmission {
	if limit < 1 {
		limit = 1
	}
	child, cancel := context.WithCancel(ctx)
	return &JobAdmission{ctx: child, cancel: cancel, limit: limit, busy: map[int]bool{}}
}

func (gate *JobAdmission) Close() { gate.cancel() }

func (gate *JobAdmission) stopped() error {
	if gate.failure != nil {
		return gate.failure
	}
	return gate.ctx.Err()
}

// place reserves what `class` needs if all of it is free now. The caller holds the lock.
func (gate *JobAdmission) place(class JobClass) (JobPlacement, bool) {
	placement := JobPlacement{JobClass: class, First: -1}
	if gate.running >= gate.limit || (gate.pool != nil && gate.used+class.MemoryGiB > gate.memory) {
		return placement, false
	}
	if class.CPUs > 0 {
		if placement.First = gate.carve(class.CPUs); placement.First < 0 {
			return placement, false
		}
		for cpu := placement.First; cpu < placement.First+class.CPUs; cpu++ {
			gate.busy[cpu] = true
		}
	}
	gate.running++
	gate.used += class.MemoryGiB
	return placement, true
}

// release returns a placement and admits the waiting jobs that now fit. The caller holds the lock.
func (gate *JobAdmission) release(placement JobPlacement) {
	for cpu := placement.First; placement.First >= 0 && cpu < placement.First+placement.CPUs; cpu++ {
		delete(gate.busy, cpu)
	}
	gate.running--
	gate.used -= placement.MemoryGiB
	gate.dispatch()
}

// dispatch admits, in arrival order, every waiting job whose class fits now; one that does not fit
// never holds back a later one that does. A job admitted after a failure runs nothing: WrapJob
// re-checks the gate before its executor. The caller holds the lock.
func (gate *JobAdmission) dispatch() {
	kept := gate.waiting[:0]
	for _, request := range gate.waiting {
		if placement, placed := gate.place(request.class); placed {
			request.grant <- placement
		} else {
			kept = append(kept, request)
		}
	}
	gate.waiting = kept
}

// withdraw removes a request that was not admitted; false if it already holds a placement.
// The caller holds the lock.
func (gate *JobAdmission) withdraw(request *admissionRequest) bool {
	for index, each := range gate.waiting {
		if each == request {
			gate.waiting = append(gate.waiting[:index], gate.waiting[index+1:]...)
			return true
		}
	}
	return false
}

// Wrap admits a leg that needs only an admission token: no CPUs and no memory.
func (gate *JobAdmission) Wrap(executor Executor) Executor {
	return gate.WrapJob(JobClass{}, executor)
}

// WrapJob reserves a container placement of `class` only for an actual matrix leg, never its group.
// `class` is one this gate's Class returned, or the empty class of a token-only leg; any other is refused.
// The placement is returned only after the leg, including its container cleanup, has ended.
func (gate *JobAdmission) WrapJob(class JobClass, executor Executor) Executor {
	return func(parent context.Context) error {
		ctx, cancel := context.WithCancel(parent)
		stop := context.AfterFunc(gate.ctx, cancel)
		defer stop()
		defer cancel()
		request := &admissionRequest{class: class, grant: make(chan JobPlacement, 1)}
		if class != (JobClass{}) && gate.classes[class.Name] != class {
			return fmt.Errorf("job class %+v is not one of this admission's classes", class)
		}
		gate.lock.Lock()
		if err := gate.stopped(); err != nil {
			gate.lock.Unlock()
			return err
		}
		gate.waiting = append(gate.waiting, request)
		gate.dispatch()
		gate.lock.Unlock()
		var placement JobPlacement
		select {
		case <-ctx.Done():
			gate.lock.Lock()
			defer gate.lock.Unlock()
			if !gate.withdraw(request) {
				gate.release(<-request.grant)
			}
			if err := gate.stopped(); err != nil {
				return err
			}
			return ctx.Err()
		case placement = <-request.grant:
		}
		defer func() {
			gate.lock.Lock()
			defer gate.lock.Unlock()
			gate.release(placement)
		}()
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
		err := executor(context.WithValue(ctx, jobCPUKey{}, placement))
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
