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
