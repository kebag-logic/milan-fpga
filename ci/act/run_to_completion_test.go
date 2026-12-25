// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
package runner

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/nektos/act/pkg/common"
	"github.com/nektos/act/pkg/model"
	"github.com/sirupsen/logrus"
)

// jsonLogged runs `body` with a JSON logger and a job error container, and returns the jobResult of every
// line it logged, in order.
func jsonLogged(t *testing.T, body func(ctx context.Context)) []string {
	var out bytes.Buffer
	logger := logrus.New()
	logger.SetOutput(&out)
	logger.SetFormatter(&logrus.JSONFormatter{})
	body(common.WithJobErrorContainer(common.WithLogger(context.Background(), logrus.NewEntry(logger))))
	var results []string
	for _, line := range strings.Split(out.String(), "\n") {
		if line == "" {
			continue
		}
		var entry struct{ JobResult string }
		if err := json.Unmarshal([]byte(line), &entry); err != nil {
			t.Fatal(err)
		}
		if entry.JobResult != "" {
			results = append(results, entry.JobResult)
		}
	}
	return results
}

// legResult runs setJobResult for one matrix leg of `run` and returns the jobResult its log line records.
func legResult(t *testing.T, run *model.Run, leg int, success bool) string {
	rc := &RunContext{Run: run, Matrix: map[string]interface{}{"leg": leg}}
	results := jsonLogged(t, func(ctx context.Context) { setJobResult(ctx, rc, rc, success) })
	if len(results) != 1 {
		t.Fatalf("leg %d logged results %v", leg, results)
	}
	return results[0]
}

// TestMilanLegResults: each matrix leg logs its own result, and the legs' shared job result is reduced
// without a data race; run under -race.
func TestMilanLegResults(t *testing.T) {
	newRun := func() *model.Run {
		workflow := &model.Workflow{Jobs: map[string]*model.Job{"j": {Name: "j"}}}
		workflow.Jobs["j"].If.Value = "success()"
		return &model.Run{Workflow: workflow, JobID: "j"}
	}
	run := newRun()
	if failed, passed := legResult(t, run, 1, false), legResult(t, run, 2, true); failed != "failure" ||
		passed != "success" || run.Job().Result != "failure" {
		t.Fatalf("legs logged %q and %q, job result %q", failed, passed, run.Job().Result)
	}
	run = newRun()
	if passed, failed := legResult(t, run, 1, true), legResult(t, run, 2, false); failed != "failure" ||
		passed != "success" || run.Job().Result != "failure" {
		t.Fatalf("legs logged %q then %q, job result %q", passed, failed, run.Job().Result)
	}
	run = newRun()
	var legs sync.WaitGroup
	results := make([]string, 2)
	for leg := range results {
		legs.Add(1)
		go func() {
			defer legs.Done()
			results[leg] = legResult(t, run, leg, leg == 1)
		}()
	}
	legs.Wait()
	if results[0] != "failure" || results[1] != "success" || run.Job().Result != "failure" {
		t.Fatalf("concurrent legs logged %v, job result %q", results, run.Job().Result)
	}
}

// TestMilanResultFold: a matrix job's shared result is the highest of its legs' whatever their finish order
// (failure, then success, then skipped); a job without a matrix takes its one leg's result.
func TestMilanResultFold(t *testing.T) {
	// the expected results are literal, as GitHub reports a matrix job, not derived from resultRank
	for _, legs := range [][3]string{
		{"failure", "skipped", "failure"}, {"skipped", "failure", "failure"}, {"success", "skipped", "success"},
		{"skipped", "success", "success"}, {"skipped", "skipped", "skipped"}, {"failure", "success", "failure"},
		{"success", "failure", "failure"}, {"success", "success", "success"},
	} {
		order, want := legs[:2], legs[2]
		workflow := &model.Workflow{Jobs: map[string]*model.Job{"j": {Name: "j"}}}
		run := &model.Run{Workflow: workflow, JobID: "j"}
		for leg, result := range order {
			foldJobResult(&RunContext{Run: run, Matrix: map[string]interface{}{"leg": leg}}, &RunContext{Run: run},
				result, false)
		}
		if run.Job().Result != want {
			t.Errorf("legs %v left job result %q, want %q", order, run.Job().Result, want)
		}
		single := &model.Run{Workflow: &model.Workflow{Jobs: map[string]*model.Job{"j": {Name: "j"}}}, JobID: "j"}
		for _, result := range order {
			rc := &RunContext{Run: single}
			foldJobResult(rc, rc, result, false)
		}
		if single.Job().Result != order[1] {
			t.Errorf("a job without a matrix kept %q after %v", single.Job().Result, order)
		}
	}
}

// legRun is one runnable job of a one-job workflow, with `condition` as its if.
func legRun(condition string) *model.Run {
	job := &model.Job{Name: "shard", Steps: []*model.Step{{ID: "one", Run: "echo example"}}}
	job.If.Value = condition
	return &model.Run{Workflow: &model.Workflow{Name: "m", File: "m.yml", Jobs: map[string]*model.Job{"j": job}},
		JobID: "j"}
}

// TestMilanSkippedLegs: matrix legs whose job is skipped write the shared result through the same lock; run under
// -race, two legs released together at a barrier through the real executor and admission gate.
func TestMilanSkippedLegs(t *testing.T) {
	run := legRun("false")
	ctx := context.Background()
	gate, err := common.NewCPUJobAdmission(ctx, 2, "0-15,16-31", "12")
	if err != nil {
		t.Fatal(err)
	}
	defer gate.Close()
	runner := runnerImpl{config: &Config{Workdir: ".", JSONLogger: true}, eventJSON: "{}"}
	ready, start := make(chan bool, 2), make(chan struct{})
	var legs []common.Executor
	for leg := range 2 {
		rc := runner.newRunContext(ctx, run, map[string]interface{}{"leg": leg})
		legs = append(legs, gate.Wrap(func(c context.Context) error {
			executor, err := rc.Executor()
			if err != nil {
				return err
			}
			ready <- true
			<-start
			return common.RecordedJobExecutor(executor)(WithJobLogger(c, "j", "m/shard", rc.Config, &rc.Masks, rc.Matrix))
		}))
	}
	go func() { <-ready; <-ready; close(start) }()
	if err := common.NewFailFastParallelExecutor(2, legs...)(ctx); err != nil {
		t.Fatal(err)
	}
	if run.Job().Result != "skipped" {
		t.Fatalf("two skipped legs left job result %q", run.Job().Result)
	}
}

// TestMilanConditionError: a job whose if cannot be evaluated concludes failed exactly once, its result is what
// dependents read, and it is reported as a failed job (common.StepFailure), which stops no admission.
func TestMilanConditionError(t *testing.T) {
	run := legRun("always() && fromJSON('not-json')")
	runner := runnerImpl{config: &Config{Workdir: "."}, eventJSON: "{}"}
	rc := runner.newRunContext(context.Background(), run, nil)
	executor, err := rc.Executor()
	if err != nil {
		t.Fatal(err)
	}
	var returned error
	results := jsonLogged(t, func(ctx context.Context) {
		returned = common.RecordedJobExecutor(executor)(ctx)
	})
	var failed common.StepFailure
	if len(results) != 1 || results[0] != "failure" || run.Job().Result != "failure" ||
		!errors.As(returned, &failed) || !strings.Contains(returned.Error(), "Error in if-expression") {
		t.Fatalf("condition error logged %v, job result %q, returned %v", results, run.Job().Result, returned)
	}
}

// TestMilanRunToCompletionSwitch: only the exact --env pair MILAN_CI_RUN_TO_COMPLETION=1 selects the mode; the
// invoking process's environment, another value, or no value leaves act failing fast.
func TestMilanRunToCompletionSwitch(t *testing.T) {
	t.Setenv(RunToCompletionVariable, "1")
	for value, want := range map[string]bool{"": false, "0": false, "true": false, "1 ": false, "1": true} {
		env := map[string]string{}
		if value != "" {
			env[RunToCompletionVariable] = value
		}
		if got := runsToCompletion(&Config{Env: env}); got != want {
			t.Errorf("--env %s=%q selected run-to-completion %v", RunToCompletionVariable, value, got)
		}
	}
	if runsToCompletion(&Config{}) {
		t.Error("the invoking process's environment alone selected run-to-completion")
	}
}

// TestMilanJobTimeout: a job's timeout-minutes is evaluated per leg, GitHub's 360 minutes when it names none, and
// a value that is not a positive number of minutes is refused, as is an expression that cannot be evaluated or
// evaluates to nothing (act's Interpolate gives "" for both).
func TestMilanJobTimeout(t *testing.T) {
	runner := runnerImpl{config: &Config{Workdir: "."}, eventJSON: "{}"}
	for raw, want := range map[string]time.Duration{
		"": 360 * time.Minute, "45": 45 * time.Minute, "0.05": 3 * time.Second,
		"${{ matrix.shard == 26 && 60 || 45 }}": 60 * time.Minute,
	} {
		run := legRun("")
		run.Job().TimeoutMinutes = raw
		rc := runner.newRunContext(context.Background(), run, map[string]interface{}{"shard": 26})
		if got, err := jobTimeout(context.Background(), rc); err != nil || got != want {
			t.Errorf("timeout-minutes %q gave %v %v, want %v", raw, got, err, want)
		}
	}
	for _, raw := range []string{"x", "0", "-1", "${{ fromJSON('not-json') }}", "${{ '' }}"} {
		run := legRun("")
		run.Job().TimeoutMinutes = raw
		rc := runner.newRunContext(context.Background(), run, nil)
		if _, err := jobTimeout(context.Background(), rc); err == nil {
			t.Errorf("timeout-minutes %q was accepted", raw)
		}
	}
}

// deadlineLeg stands for act's job executor under a deadline: its one step runs until act's job cancellation
// (or `holds` if it ignores it, as an always() step does), then records the job error if `fails`. Its cleanup
// and result run under the leg's own context, whose error it returns; `live` reports that context's state then.
func deadlineLeg(holds, fails bool, live *error) common.Executor {
	return func(ctx context.Context) error {
		if holds {
			<-ctx.Done()
		} else {
			<-common.JobCancelContext(ctx).Done()
		}
		if fails {
			common.SetJobError(ctx, errors.New("this step has been cancelled"))
		}
		*live = ctx.Err()
		recordJobTimeout(ctx)
		return ctx.Err()
	}
}

// TestMilanJobDeadline: under run-to-completion a leg's timeout-minutes cancels that leg alone through act's job
// cancellation, its cleanup runs on a live context, and it fails even if no step was running; an interrupt is no
// timeout, and only a leg that outlives the cleanup grace loses its context. Without the mode there is no deadline.
func TestMilanJobDeadline(t *testing.T) {
	runner := runnerImpl{config: &Config{Workdir: "."}, eventJSON: "{}"}
	run := legRun("")
	run.Job().TimeoutMinutes = "0.001"
	rc := runner.newRunContext(context.Background(), run, nil)
	parent, cancel := context.WithCancel(common.WithRunToCompletion(context.Background()))
	defer cancel()
	var failed common.StepFailure
	for _, recorded := range []bool{true, false} {
		var live error
		started := time.Now()
		err := common.RecordedJobExecutor(withJobDeadline(rc, deadlineLeg(false, recorded, &live)))(parent)
		if !errors.As(err, &failed) || live != nil || time.Since(started) > time.Second || parent.Err() != nil {
			t.Fatalf("a leg past its deadline (step error recorded %v) returned %v after %v; cleanup context %v",
				recorded, err, time.Since(started), live)
		}
		if !recorded && !strings.Contains(err.Error(), "job exceeded its timeout-minutes (60ms)") {
			t.Fatalf("a leg that timed out between steps failed with %v", err)
		}
	}
	interrupt, stop := context.WithCancel(context.Background())
	run.Job().TimeoutMinutes = "1"
	time.AfterFunc(10*time.Millisecond, stop)
	var live error
	if err := common.RecordedJobExecutor(withJobDeadline(rc, deadlineLeg(false, false, &live)))(
		common.WithJobCancelContext(parent, interrupt)); err != nil {
		t.Fatalf("an interrupted leg was failed as timed out: %v", err)
	}
	run.Job().TimeoutMinutes = "0.001"
	defer func(grace time.Duration) { jobCleanupGrace = grace }(jobCleanupGrace)
	jobCleanupGrace = 50 * time.Millisecond
	if err := common.RecordedJobExecutor(withJobDeadline(rc, deadlineLeg(true, true, &live)))(parent); errors.As(err, &failed) ||
		!errors.Is(err, context.DeadlineExceeded) || parent.Err() != nil {
		t.Fatalf("a leg past its cleanup grace returned %v, not the error that stops admission", err)
	}
	unbounded := func(ctx context.Context) error {
		if common.JobCancelContext(ctx) != nil || ctx.Value(jobDeadlineKey{}) != nil {
			return errors.New("deadline set")
		}
		return nil
	}
	if err := withJobDeadline(rc, unbounded)(context.Background()); err != nil {
		t.Fatalf("a fail-fast leg was given a deadline: %v", err)
	}
	for _, raw := range []string{"x", "${{ fromJSON('not-json') }}"} {
		run.Job().TimeoutMinutes = raw
		var returned error
		results := jsonLogged(t, func(ctx context.Context) {
			returned = common.RecordedJobExecutor(withJobDeadline(rc, unbounded))(common.WithRunToCompletion(ctx))
		})
		if len(results) != 1 || results[0] != "failure" || !errors.As(returned, &failed) {
			t.Fatalf("invalid timeout %q logged %v and returned %v", raw, results, returned)
		}
	}
}

// TestMilanSkippedTimeout: the job's if is decided before its timeout-minutes is read, so a job that does not run
// is skipped whatever its timeout says, under run-to-completion as without it.
func TestMilanSkippedTimeout(t *testing.T) {
	run := legRun("false")
	run.Job().TimeoutMinutes = "${{ fromJSON('0') }}"
	runner := runnerImpl{config: &Config{Workdir: "."}, eventJSON: "{}"}
	rc := runner.newRunContext(context.Background(), run, nil)
	executor, err := rc.Executor()
	if err != nil {
		t.Fatal(err)
	}
	var returned error
	results := jsonLogged(t, func(ctx context.Context) {
		returned = common.RecordedJobExecutor(executor)(common.WithRunToCompletion(ctx))
	})
	if len(results) != 0 || run.Job().Result != "skipped" || returned != nil {
		t.Fatalf("a skipped job with an invalid timeout logged %v, job result %q, returned %v",
			results, run.Job().Result, returned)
	}
}

// TestMilanInterpolationError: an expression act cannot evaluate fails the job it belongs to, in any field (a run
// script, an output, a step timeout), instead of reading as empty text; a valid expression that evaluates to
// empty text does not, and outside a job nothing is recorded (and nothing panics).
func TestMilanInterpolationError(t *testing.T) {
	runner := runnerImpl{config: &Config{Workdir: "."}, eventJSON: "{}"}
	rc := runner.newRunContext(context.Background(), legRun(""), nil)
	for expression, fails := range map[string]bool{"${{ fromJSON('not-json') }}": true, "[${{ '' }}]": false} {
		var recorded error
		err := common.RecordedJobExecutor(func(ctx context.Context) error {
			rc.ExprEval.Interpolate(ctx, expression)
			recorded = common.JobError(ctx)
			return nil
		})(context.Background())
		var failed common.StepFailure
		if fails != (recorded != nil) || fails != errors.As(err, &failed) {
			t.Errorf("interpolating %q recorded %v and returned %v", expression, recorded, err)
		}
	}
	if got := rc.ExprEval.Interpolate(context.Background(), "${{ fromJSON('not-json') }}"); got != "" {
		t.Errorf("outside a job an unevaluable expression gave %q", got)
	}
}
