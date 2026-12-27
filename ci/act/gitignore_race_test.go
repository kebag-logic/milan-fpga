// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0

package runner

import (
	"archive/tar"
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sync"
	"testing"
	"time"

	"github.com/go-git/go-billy/v5/osfs"
	gogit "github.com/go-git/go-git/v5"
	"github.com/go-git/go-git/v5/plumbing/format/gitignore"
	"github.com/go-git/go-git/v5/plumbing/object"

	"github.com/nektos/act/pkg/common"
	"github.com/nektos/act/pkg/common/git"
	"github.com/nektos/act/pkg/container"
	"github.com/nektos/act/pkg/filecollector"
	"github.com/nektos/act/pkg/model"
)

// Every job that uses one remote action shares one action directory. Before
// each step, a job checks the action out there, and then copies the directory
// into its container. Upstream removes the action's .gitignore before the copy,
// so the next checkout finds the file missing or changed and writes it again.
// A removal between that checkout's own steps fails it with ENOENT ("Unable to
// checkout ...: remove .../.gitignore"), and the job with it.
const (
	milanSharedActionJobs   = 8
	milanSharedActionRounds = 25
	milanSharedActionRef    = "v4"
)

// The action's files. Its .gitignore names a tracked one, as many actions commit
// their build output.
var milanSharedActionFiles = map[string]string{
	".gitignore":     "lib/\n",
	"action.yml":     "name: shared\nruns:\n  using: node20\n  main: lib/index.js\n",
	"lib/index.js":   "console.log('shared')\n",
	"sub/.gitignore": "*.log\n",
}

// milanTarCopy is a job container that takes a copy as the Docker one does: act
// walks the directory into a tar archive, here unpacked into a host directory.
// The archive fails the copy when a file changes its size while it is read.
type milanTarCopy struct {
	container.ExecutionsEnvironment
}

func (milanTarCopy) CopyDir(destination string, source string, useGitIgnore bool) common.Executor {
	return func(ctx context.Context) error {
		var ignorer gitignore.Matcher
		if useGitIgnore {
			patterns, err := gitignore.ReadPatterns(osfs.New(source), nil)
			if err != nil {
				return err
			}
			ignorer = gitignore.NewMatcher(patterns)
		}
		archive := &bytes.Buffer{}
		writer := tar.NewWriter(archive)
		collector := &filecollector.FileCollector{
			Fs: &filecollector.DefaultFs{}, Ignorer: ignorer, SrcPath: source, SrcPrefix: source,
			Handler: &filecollector.TarCollector{TarWriter: writer, DstDir: "."},
		}
		if err := filepath.Walk(source, collector.CollectFiles(ctx, []string{})); err != nil {
			return err
		}
		if err := writer.Close(); err != nil {
			return err
		}
		return milanUnpack(archive, destination)
	}
}

func milanUnpack(archive io.Reader, destination string) error {
	reader := tar.NewReader(archive)
	for {
		header, err := reader.Next()
		if errors.Is(err, io.EOF) {
			return nil
		}
		if err != nil {
			return err
		}
		content, err := io.ReadAll(reader)
		if err != nil {
			return err
		}
		file := filepath.Join(destination, header.Name)
		if err := os.MkdirAll(filepath.Dir(file), 0o755); err != nil {
			return err
		}
		if err := os.WriteFile(file, content, 0o600); err != nil {
			return err
		}
	}
}

func milanWrite(t *testing.T, directory string, name string, content string) {
	t.Helper()
	file := filepath.Join(directory, name)
	if err := os.MkdirAll(filepath.Dir(file), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(file, []byte(content), 0o600); err != nil {
		t.Fatal(err)
	}
}

// milanSharedAction makes an action's repository with its tag and the shared
// directory that act_ci.py fetches before act starts.
func milanSharedAction(t *testing.T) (origin string, shared string) {
	t.Helper()
	origin, shared = t.TempDir(), filepath.Join(t.TempDir(), "owner-shared@"+milanSharedActionRef)
	repository, err := gogit.PlainInit(origin, false)
	if err != nil {
		t.Fatal(err)
	}
	worktree, err := repository.Worktree()
	if err != nil {
		t.Fatal(err)
	}
	for name, content := range milanSharedActionFiles {
		milanWrite(t, origin, name, content)
		if _, err := worktree.Add(name); err != nil {
			t.Fatal(err)
		}
	}
	author := &object.Signature{Name: "control", Email: "control@example.invalid", When: time.Unix(0, 0)}
	commit, err := worktree.Commit("shared action", &gogit.CommitOptions{Author: author})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := repository.CreateTag(milanSharedActionRef, commit, nil); err != nil {
		t.Fatal(err)
	}
	if _, err := gogit.PlainClone(shared, false, &gogit.CloneOptions{URL: origin}); err != nil {
		t.Fatal(err)
	}
	return origin, shared
}

// milanSharedStep is what one job does with the action before it runs it: the
// offline checkout into the shared directory, and the copy to its container.
func milanSharedStep(origin string, shared string, destination string) error {
	ctx := context.Background()
	if err := git.NewGitCloneExecutor(git.NewGitCloneExecutorInput{
		URL: origin, Ref: milanSharedActionRef, Dir: shared, OfflineMode: true,
	})(ctx); err != nil {
		return fmt.Errorf("checkout: %w", err)
	}
	step := &stepActionRemote{
		Step:       &model.Step{Uses: "owner/shared@" + milanSharedActionRef},
		RunContext: &RunContext{Config: &Config{UseGitIgnore: true}, JobContainer: milanTarCopy{}},
	}
	if err := maybeCopyToActionDir(ctx, step, shared, "", destination); err != nil {
		return fmt.Errorf("copy: %w", err)
	}
	return nil
}

// milanSame fails unless the directory holds each of the action's files, the
// ignored ones too, with its content. Its own .gitignore is not needed to run
// it, so a container may lack that one; the shared directory may not.
func milanSame(t *testing.T, directory string, what string, isContainer bool) {
	t.Helper()
	for name, content := range milanSharedActionFiles {
		if isContainer && name == ".gitignore" {
			continue
		}
		if got, err := os.ReadFile(filepath.Join(directory, name)); err != nil || string(got) != content {
			t.Fatalf("%s: %s holds %q (%v), not the action's %q", what, name, got, err, content)
		}
	}
}

func TestMilanSharedActionParallelJobs(t *testing.T) {
	origin, shared := milanSharedAction(t)
	containers := t.TempDir()
	target := func(round int, job int) string {
		return filepath.Join(containers, fmt.Sprintf("round-%d-job-%d", round, job))
	}
	for round := 0; round < milanSharedActionRounds; round++ {
		start := make(chan struct{})
		errs := make(chan error, milanSharedActionJobs)
		var jobs sync.WaitGroup
		for job := 0; job < milanSharedActionJobs; job++ {
			jobs.Add(1)
			go func() {
				defer jobs.Done()
				<-start
				errs <- milanSharedStep(origin, shared, target(round, job))
			}()
		}
		close(start)
		jobs.Wait()
		close(errs)
		for err := range errs {
			if err != nil {
				t.Errorf("round %d: a parallel job's action setup failed: %v", round, err)
			}
		}
	}
	if t.Failed() {
		return
	}
	for round := 0; round < milanSharedActionRounds; round++ {
		for job := 0; job < milanSharedActionJobs; job++ {
			milanSame(t, target(round, job), fmt.Sprintf("round %d, job %d's container", round, job), true)
		}
	}
}

// One step leaves the shared directory as it found it, file by file, so no
// later checkout has anything to write there.
func TestMilanSharedActionUnchanged(t *testing.T) {
	origin, shared := milanSharedAction(t)
	before := map[string]os.FileInfo{}
	for name := range milanSharedActionFiles {
		info, err := os.Stat(filepath.Join(shared, name))
		if err != nil {
			t.Fatal(err)
		}
		before[name] = info
	}
	for step := 0; step < 2; step++ {
		if err := milanSharedStep(origin, shared, t.TempDir()); err != nil {
			t.Fatal(err)
		}
		milanSame(t, shared, "the shared directory", false)
		for name, info := range before {
			after, err := os.Stat(filepath.Join(shared, name))
			if err != nil || !os.SameFile(info, after) || !after.ModTime().Equal(info.ModTime()) {
				t.Errorf("step %d wrote %s in the shared directory (%v)", step, name, err)
			}
		}
	}
}
