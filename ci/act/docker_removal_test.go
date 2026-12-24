// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
package container

import (
	"context"
	"errors"
	"strings"
	"testing"

	"github.com/moby/moby/client"
	"github.com/nektos/act/pkg/common"
)

// removalRefused is a Docker client whose ContainerRemove fails, as a daemon
// that cannot remove a container does. No other call is expected.
type removalRefused struct{ client.APIClient }

func (removalRefused) ContainerRemove(context.Context, string, client.ContainerRemoveOptions) (
	client.ContainerRemoveResult, error) {
	return client.ContainerRemoveResult{}, errors.New("daemon refused removal")
}

// TestMilanRemovalFailureStopsAdmission: a container act could not remove may
// still hold its job's CPU range. Act's own Remove then fails with the client's
// error and keeps the container's ID, and the admission gate starts no other job
// on that range, with and without run-to-completion. The failure is injected at
// the Docker client, below act's container code, with no daemon.
func TestMilanRemovalFailureStopsAdmission(t *testing.T) {
	for _, complete := range []bool{false, true} {
		ctx := context.Background()
		if complete {
			ctx = common.WithRunToCompletion(ctx)
		}
		gate, err := common.NewCPUJobAdmission(ctx, 1, "64-79", "8")
		if err != nil {
			t.Fatal(err)
		}
		job := &containerReference{cli: removalRefused{}, id: "still-running"}
		first := gate.Wrap(common.RecordedJobExecutor(func(ctx context.Context) error {
			common.SetJobError(ctx, errors.New("step failed"))
			return job.Remove()(ctx)
		}))(ctx)
		var failed common.StepFailure
		if first == nil || errors.As(first, &failed) || !strings.Contains(first.Error(), "daemon refused removal") ||
			job.id != "still-running" {
			t.Fatalf("run-to-completion %v: a refused removal returned %v and left ID %q", complete, first, job.id)
		}
		admitted := false
		second := gate.Wrap(func(context.Context) error {
			admitted = true
			return nil
		})(ctx)
		gate.Close()
		if admitted || second == nil {
			t.Fatalf("run-to-completion %v: a job was admitted (%v, %v) after a refused removal",
				complete, admitted, second)
		}
	}
}
