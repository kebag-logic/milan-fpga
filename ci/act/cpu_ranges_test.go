// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
package common

import (
	"context"
	"fmt"
	"strings"
	"sync"
	"testing"
	"time"
)

const testClasses = "light=2:2,heavy=8:8"

func TestCPURangeRefusals(t *testing.T) {
	for _, raw := range []string{"", "1-0", "0-15,12-23", "0-15,0-15", "-1-14", "00-15", "16-0", "0-15,", "8", "0-1024"} {
		if _, err := ParseCPUPool(raw); err == nil {
			t.Fatalf("accepted pool %q", raw)
		}
	}
	for _, raw := range []string{"8-63", "8-15,16-23,24-31,32-39", "0-15,24-35"} {
		if _, err := ParseCPUPool(raw); err != nil {
			t.Fatal(err)
		}
	}
	for _, shape := range [][2]string{
		{"light=3:2", "*=light"}, {"light=2:0", "*=light"}, {"light=32:2", "*=light"}, {"light=02:2", "*=light"},
		{"light=2:2,light=4:4", "*=light"}, {"=2:2", "*=light"}, {"light=2", "*=light"},
		{testClasses, "a.yml/b=light"}, {testClasses, "*=medium"}, {testClasses, "*=light,*=heavy"},
		{testClasses, "*=light,a.yml/b"},
	} {
		if _, _, err := ParseJobClasses(shape[0], shape[1]); err == nil {
			t.Fatalf("accepted classes %q mapping %q", shape[0], shape[1])
		}
	}
	for _, args := range [][4]string{
		{"8-13", "32", testClasses, "*=heavy"},  // no aligned eight-CPU range
		{"8-63", "4", testClasses, "*=heavy"},   // heavy cap over the budget
		{"8-63", "032", testClasses, "*=heavy"}, // non-canonical budget
		{"8-63", "", testClasses, "*=heavy"},    // missing budget
	} {
		if gate, err := NewPoolJobAdmission(context.Background(), 4, args[0], args[1], args[2], args[3]); err == nil {
			gate.Close()
			t.Fatalf("accepted pool admission %q", args)
		}
	}
	if _, err := NewPoolJobAdmission(context.Background(), 0, "8-63", "32", testClasses, "*=heavy"); err == nil {
		t.Fatal("zero job limit accepted")
	}
	if _, _, err := JobCPUOptions(context.Background(), ""); err == nil {
		t.Fatal("unpinned creation accepted")
	}
	counted := NewJobAdmission(context.Background(), 1)
	defer counted.Close()
	ran := false
	err := counted.WrapJob(JobClass{Name: "heavy", CPUs: 8, MemoryGiB: 8}, func(context.Context) error {
		ran = true
		return nil
	})(context.Background())
	if err == nil || ran {
		t.Fatal("a gate with no CPU pool admitted a job that needs CPUs")
	}
}

func TestCPUJobClassLookup(t *testing.T) {
	gate, err := NewPoolJobAdmission(context.Background(), 4, "8-63", "32", testClasses, "docs.yml/docs-check=light,*=heavy")
	if err != nil {
		t.Fatal(err)
	}
	defer gate.Close()
	if gate.Class("docs.yml/docs-check") != (JobClass{"light", 2, 2}) || gate.Class("docs.yml/other") != (JobClass{"heavy", 8, 8}) {
		t.Fatalf("lookup %v %v", gate.Class("docs.yml/docs-check"), gate.Class("docs.yml/other"))
	}
}

// TestCPUCreationAndNonoverlap runs mixed classes on one pool: no CPU is ever held twice, every range is
// aligned inside the pool, the caps never exceed the budget, and more jobs run at once than wide ranges fit.
func TestCPUCreationAndNonoverlap(t *testing.T) {
	gate, err := NewPoolJobAdmission(context.Background(), 16, "8-63", "32", testClasses, "*=heavy")
	if err != nil {
		t.Fatal(err)
	}
	defer gate.Close()
	var lock sync.Mutex
	held := map[int]bool{}
	var started, running, peak, booked int
	work := []Executor{}
	for i := 0; i < 60; i++ {
		class := JobClass{"light", 2, 2}
		if i%4 == 0 {
			class = JobClass{"heavy", 8, 8}
		}
		work = append(work, gate.WrapJob(class, func(ctx context.Context) error {
			options, placement, err := JobCPUOptions(ctx, "--label=x")
			if err != nil {
				return err
			}
			cpus := placement.Range()
			want := fmt.Sprintf("--label=x --cpuset-cpus=%s --memory=%dg --memory-swap=%dg", cpus, class.MemoryGiB, class.MemoryGiB)
			if options != want || placement.JobClass != class {
				return fmt.Errorf("create options %q for %v", options, class)
			}
			for _, override := range []string{"--cpuset-cpus=0-15", "--memory=8g", "--cpus=2"} {
				if _, _, err := JobCPUOptions(ctx, override); err == nil {
					return fmt.Errorf("override %q accepted", override)
				}
			}
			if placement.First < 8 || placement.First+class.CPUs > 64 || placement.First%class.CPUs != 0 {
				return fmt.Errorf("range %s outside the pool or unaligned", cpus)
			}
			lock.Lock()
			for cpu := placement.First; cpu < placement.First+class.CPUs; cpu++ {
				if held[cpu] {
					lock.Unlock()
					return fmt.Errorf("two jobs share CPU %d", cpu)
				}
				held[cpu] = true
			}
			started++
			running++
			booked += class.MemoryGiB
			peak = max(peak, running)
			over := booked > 32
			lock.Unlock()
			if over {
				return fmt.Errorf("memory caps over the budget")
			}
			time.Sleep(time.Millisecond)
			_, later, err := JobCPUOptions(ctx, "")
			if err != nil || later != placement {
				return fmt.Errorf("job moved")
			}
			lock.Lock()
			for cpu := placement.First; cpu < placement.First+class.CPUs; cpu++ {
				delete(held, cpu)
			}
			running--
			booked -= class.MemoryGiB
			lock.Unlock()
			return nil
		}))
	}
	if err := NewFailFastParallelExecutor(60, work...)(context.Background()); err != nil {
		t.Fatal(err)
	}
	if started != 60 || peak <= 4 || len(held) != 0 || booked != 0 {
		t.Fatalf("started %d peak %d held %v booked %d", started, peak, held, booked)
	}
}

// waitAdmitted reports the placement of the next job of `class` the gate admits, or fails after a second.
func waitAdmitted(t *testing.T, gate *JobAdmission, class JobClass, release <-chan struct{}) <-chan JobPlacement {
	admitted := make(chan JobPlacement, 1)
	go func() {
		_ = gate.WrapJob(class, func(ctx context.Context) error {
			_, placement, _ := JobCPUOptions(ctx, "")
			admitted <- placement
			<-release
			return nil
		})(context.Background())
	}()
	return admitted
}

func expectAdmission(t *testing.T, admitted <-chan JobPlacement, want string) {
	t.Helper()
	select {
	case placement := <-admitted:
		if placement.Range() != want {
			t.Fatalf("admitted on %s, want %s", placement.Range(), want)
		}
	case <-time.After(time.Second):
		t.Fatalf("not admitted, want %s", want)
	}
}

func expectWaiting(t *testing.T, admitted <-chan JobPlacement) {
	t.Helper()
	select {
	case placement := <-admitted:
		t.Fatalf("admitted on %s while its resources are held", placement.Range())
	case <-time.After(50 * time.Millisecond):
	}
}

// TestCPUWorkConserving: a waiting wide job that does not fit never holds back a later one that does,
// and it is admitted, first, once what it needs is free.
func TestCPUWorkConserving(t *testing.T) {
	gate, err := NewPoolJobAdmission(context.Background(), 8, "0-15", "12", testClasses, "*=heavy")
	if err != nil {
		t.Fatal(err)
	}
	defer gate.Close()
	heavy, light := JobClass{"heavy", 8, 8}, JobClass{"light", 2, 2}
	first, second, third := make(chan struct{}), make(chan struct{}), make(chan struct{})
	defer close(second)
	defer close(third)
	expectAdmission(t, waitAdmitted(t, gate, heavy, first), "0-7")
	blocked := waitAdmitted(t, gate, heavy, second) // 8-15 is free, but 8 + 8 GiB is over 12
	expectWaiting(t, blocked)
	expectAdmission(t, waitAdmitted(t, gate, light, third), "8-9")
	close(first)
	expectAdmission(t, blocked, "0-7")
}

// TestCPUPlacementKeepsWideBlocksWhole: narrow jobs fill the most-used wide block first.
func TestCPUPlacementKeepsWideBlocksWhole(t *testing.T) {
	gate, err := NewPoolJobAdmission(context.Background(), 16, "0-15", "32", testClasses, "*=heavy")
	if err != nil {
		t.Fatal(err)
	}
	defer gate.Close()
	gate.lock.Lock()
	defer gate.lock.Unlock()
	var ranges []string
	for _, class := range []JobClass{{"light", 2, 2}, {"light", 2, 2}, {"heavy", 8, 8}, {"light", 2, 2}, {"light", 2, 2}} {
		placement, placed := gate.place(class)
		if !placed {
			t.Fatalf("not placed after %v", ranges)
		}
		ranges = append(ranges, placement.Range())
	}
	if got := strings.Join(ranges, ","); got != "0-1,2-3,8-15,4-5,6-7" {
		t.Fatalf("placements %s", got)
	}
	if _, placed := gate.place(JobClass{"light", 2, 2}); placed {
		t.Fatal("placed on a full pool")
	}
}

// TestCPUPlacementPrefersUsedBlock: a narrow job goes to the used block even above a free one, so the
// free block still holds a wide job.
func TestCPUPlacementPrefersUsedBlock(t *testing.T) {
	gate, err := NewPoolJobAdmission(context.Background(), 16, "0-15", "32", testClasses, "*=heavy")
	if err != nil {
		t.Fatal(err)
	}
	defer gate.Close()
	gate.lock.Lock()
	defer gate.lock.Unlock()
	light := JobClass{"light", 2, 2}
	var low []JobPlacement
	for i := 0; i < 4; i++ {
		placement, _ := gate.place(light)
		low = append(low, placement)
	}
	high, _ := gate.place(light)
	for _, placement := range low {
		gate.release(placement)
	}
	next, _ := gate.place(light)
	wide, placed := gate.place(JobClass{"heavy", 8, 8})
	if high.Range() != "8-9" || next.Range() != "10-11" || !placed || wide.Range() != "0-7" {
		t.Fatalf("placed %s then %s, heavy %t on %s", high.Range(), next.Range(), placed, wide.Range())
	}
}

func TestCPUFailedCleanupStopsReuse(t *testing.T) {
	gate, err := NewPoolJobAdmission(context.Background(), 1, "0-7", "8", testClasses, "*=heavy")
	if err != nil {
		t.Fatal(err)
	}
	defer gate.Close()
	failure := fmt.Errorf("container removal failed")
	heavy := JobClass{"heavy", 8, 8}
	if err := gate.WrapJob(heavy, func(context.Context) error { return failure })(context.Background()); err != failure {
		t.Fatal(err)
	}
	ran := false
	err = gate.WrapJob(heavy, func(context.Context) error { ran = true; return nil })(context.Background())
	if ran || err != failure {
		t.Fatalf("failed cleanup reused range: %v %v", ran, err)
	}
}
