// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0

package runner

import (
	"context"
	"os"
	"path/filepath"
	"sync"
	"testing"
)

// Every job that uses one remote action shares one action directory, and each
// job's git clone restores the action's .gitignore before removeGitIgnore runs.
// Parallel jobs therefore remove the same file at the same time. Upstream
// checks for the file and then removes it, so a job that loses the race fails
// its setup with ENOENT although the file is gone, which is what it wanted.
const (
	milanGitIgnoreJobs   = 16
	milanGitIgnoreRounds = 200
)

func TestMilanGitIgnoreRemovalParallel(t *testing.T) {
	for round := 0; round < milanGitIgnoreRounds; round++ {
		directory := t.TempDir()
		gitIgnore := filepath.Join(directory, ".gitignore")
		if err := os.WriteFile(gitIgnore, []byte("node_modules\n"), 0o600); err != nil {
			t.Fatal(err)
		}
		start := make(chan struct{})
		errs := make(chan error, milanGitIgnoreJobs)
		var jobs sync.WaitGroup
		for job := 0; job < milanGitIgnoreJobs; job++ {
			jobs.Add(1)
			go func() {
				defer jobs.Done()
				<-start
				errs <- removeGitIgnore(context.Background(), directory)
			}()
		}
		close(start)
		jobs.Wait()
		close(errs)
		for err := range errs {
			if err != nil {
				t.Fatalf("round %d: a parallel job's .gitignore removal failed: %v", round, err)
			}
		}
		if _, err := os.Stat(gitIgnore); !os.IsNotExist(err) {
			t.Fatalf("round %d: .gitignore survived every job's removal (%v)", round, err)
		}
	}
}

func TestMilanGitIgnoreRemovalAbsent(t *testing.T) {
	if err := removeGitIgnore(context.Background(), t.TempDir()); err != nil {
		t.Fatalf("a directory without .gitignore failed: %v", err)
	}
}

// A directory named .gitignore is not the file the step removes. Removing it
// with os.Remove would rmdir an empty one silently, so both an empty and a
// non-empty directory must fail the step and survive it.
func TestMilanGitIgnoreRemovalDirectory(t *testing.T) {
	for _, entries := range []int{0, 1} {
		directory := t.TempDir()
		gitIgnore := filepath.Join(directory, ".gitignore")
		if err := os.Mkdir(gitIgnore, 0o700); err != nil {
			t.Fatal(err)
		}
		if entries > 0 {
			if err := os.WriteFile(filepath.Join(gitIgnore, "keep"), nil, 0o600); err != nil {
				t.Fatal(err)
			}
		}
		if err := removeGitIgnore(context.Background(), directory); err == nil {
			t.Errorf("a .gitignore directory with %d entries was reported as removed", entries)
		}
		if info, err := os.Lstat(gitIgnore); err != nil || !info.IsDir() {
			t.Errorf("a .gitignore directory with %d entries did not survive (%v)", entries, err)
		}
	}
}
