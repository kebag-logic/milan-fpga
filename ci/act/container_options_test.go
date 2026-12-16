// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0

//go:build !(WITHOUT_DOCKER || !(linux || darwin || windows || netbsd))

package container

import (
	"context"
	"errors"
	"fmt"
	"testing"

	cerrdefs "github.com/containerd/errdefs"
	"github.com/moby/moby/api/types/container"
	"github.com/moby/moby/client"
	"github.com/nektos/act/pkg/common"
)

// TestMilanJobOptionsReachDocker parses the dispatcher's create options with act's own container option
// parser: Docker receives the admitted range and the class cap as memory and swap, and options that would
// end or shadow them never reach the parser.
func TestMilanJobOptionsReachDocker(t *testing.T) {
	gate, err := common.NewPoolJobAdmission(context.Background(), 1, "8-63", "32", "light=2:2,medium=4:4,heavy=8:8",
		"a.yml/m=medium,*=heavy")
	if err != nil {
		t.Fatal(err)
	}
	defer gate.Close()
	err = gate.WrapJob(gate.Class("a.yml/m"), func(ctx context.Context) error {
		for _, options := range []string{"--label=x=y --", "-m 1g --", "--label=x=y -m 1g"} {
			if _, _, err := common.JobCPUOptions(ctx, options); err == nil {
				return fmt.Errorf("options %q reached the parser", options)
			}
		}
		options, placement, err := common.JobCPUOptions(ctx, "--label=org.example.owner=0123abcd")
		if err != nil {
			return err
		}
		reference := &containerReference{input: &NewContainerInput{Options: options, NetworkMode: "host"}}
		config, host, err := reference.mergeContainerConfigs(ctx, &container.Config{}, &container.HostConfig{})
		if err != nil {
			return err
		}
		if host.CpusetCpus != placement.Range() || host.Memory != 4<<30 || host.MemorySwap != 4<<30 ||
			config.Labels["org.example.owner"] != "0123abcd" {
			return fmt.Errorf("Docker gets cpuset %q, memory %d, swap %d, labels %v from %q",
				host.CpusetCpus, host.Memory, host.MemorySwap, config.Labels, options)
		}
		return nil
	})(context.Background())
	if err != nil {
		t.Fatal(err)
	}
}

// removeClient is a Docker client whose container removal returns `err`.
type removeClient struct {
	client.APIClient
	err error
}

func (c *removeClient) ContainerRemove(context.Context, string, client.ContainerRemoveOptions) (
	client.ContainerRemoveResult, error) {
	return client.ContainerRemoveResult{}, c.err
}

// TestMilanRemoveFailureHoldsRange: a job whose container removal fails keeps the container's ID and fails its
// cleanup, so the admission never hands the range to another job; a container already gone, or removed, is
// released and the range is reused.
func TestMilanRemoveFailureHoldsRange(t *testing.T) {
	for _, removal := range []struct {
		err   error
		holds bool
	}{
		{errors.New("device or resource busy"), true},
		{fmt.Errorf("container gone: %w", cerrdefs.ErrNotFound), false},
		{nil, false},
	} {
		ctx := context.Background()
		gate, err := common.NewPoolJobAdmission(ctx, 1, "8-15", "32", "heavy=8:8", "*=heavy")
		if err != nil {
			t.Fatal(err)
		}
		reference := &containerReference{cli: &removeClient{err: removal.err}, id: "0123abcd"}
		first := gate.WrapJob(gate.Class("a.yml/j"), func(ctx context.Context) error {
			return reference.remove()(ctx)
		})(ctx)
		reused := false
		second := gate.WrapJob(gate.Class("a.yml/j"), func(context.Context) error {
			reused = true
			return nil
		})(ctx)
		gate.Close()
		if removal.holds && (first == nil || reference.id != "0123abcd" || reused || second == nil) {
			t.Errorf("failed removal %v: cleanup %v, ID %q, range reused %v", removal.err, first, reference.id, reused)
		}
		if !removal.holds && (first != nil || reference.id != "" || !reused || second != nil) {
			t.Errorf("removal %v: cleanup %v, ID %q, range reused %v", removal.err, first, reference.id, reused)
		}
	}
}
