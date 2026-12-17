// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
package runner

import (
	"bytes"
	"context"
	"encoding/json"
	"sync"
	"testing"

	"github.com/nektos/act/pkg/common"
	"github.com/nektos/act/pkg/model"
	"github.com/sirupsen/logrus"
)

// legResult runs setJobResult for one matrix leg of `run` and returns the jobResult its log line records.
func legResult(t *testing.T, run *model.Run, leg int, success bool) string {
	var out bytes.Buffer
	logger := logrus.New()
	logger.SetOutput(&out)
	logger.SetFormatter(&logrus.JSONFormatter{})
	rc := &RunContext{Run: run, Matrix: map[string]interface{}{"leg": leg}}
	setJobResult(common.WithLogger(context.Background(), logrus.NewEntry(logger)), rc, rc, success)
	var line struct{ JobResult string }
	if err := json.Unmarshal(out.Bytes(), &line); err != nil {
		t.Error(err)
	}
	return line.JobResult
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

// TestMilanSkippedLegs: matrix legs whose job is skipped write the shared result through the same lock; run under
// -race, two legs released together at a barrier through the real executor and admission gate.
func TestMilanSkippedLegs(t *testing.T) {
	job := &model.Job{Name: "shard", Steps: []*model.Step{{ID: "one", Run: "echo example"}}}
	job.If.Value = "false"
	run := &model.Run{Workflow: &model.Workflow{Name: "m", File: "m.yml", Jobs: map[string]*model.Job{"j": job}},
		JobID: "j"}
	ctx := context.Background()
	gate, err := common.NewPoolJobAdmission(ctx, 2, "8-23", "32", "heavy=8:8", "*=heavy")
	if err != nil {
		t.Fatal(err)
	}
	defer gate.Close()
	runner := runnerImpl{config: &Config{Workdir: ".", JSONLogger: true}, eventJSON: "{}"}
	ready, start := make(chan bool, 2), make(chan struct{})
	var legs []common.Executor
	for leg := range 2 {
		rc := runner.newRunContext(ctx, run, map[string]interface{}{"leg": leg})
		legs = append(legs, gate.WrapJob(gate.Class("m.yml/j"), func(c context.Context) error {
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
