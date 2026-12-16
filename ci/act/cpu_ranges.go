// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
package common

import (
	"context"
	"fmt"
	"regexp"
	"sort"
	"strconv"
	"strings"
)

type jobCPUKey struct{}

// JobClass is the CPU width and memory cap a job container is created with.
type JobClass struct {
	Name      string
	CPUs      int
	MemoryGiB int
}

// JobPlacement is the class and the first CPU of the range a running job holds.
type JobPlacement struct {
	JobClass
	First int
}

// Range is the held CPUs in cpuset syntax.
func (placement JobPlacement) Range() string {
	return fmt.Sprintf("%d-%d", placement.First, placement.First+placement.CPUs-1)
}

// ParseCPUPool accepts only explicitly booked, disjoint ranges and returns their CPUs in order.
func ParseCPUPool(raw string) ([]int, error) {
	if raw == "" {
		return nil, fmt.Errorf("missing CPU pool")
	}
	held := map[int]bool{}
	for _, span := range strings.Split(raw, ",") {
		ends := strings.Split(span, "-")
		if len(ends) != 2 {
			return nil, fmt.Errorf("invalid CPU range %q", span)
		}
		first, err1 := strconv.Atoi(ends[0])
		last, err2 := strconv.Atoi(ends[1])
		if err1 != nil || err2 != nil || first < 0 || last < first || last > 1023 ||
			fmt.Sprintf("%d-%d", first, last) != span {
			return nil, fmt.Errorf("invalid CPU range %q", span)
		}
		for cpu := first; cpu <= last; cpu++ {
			if held[cpu] {
				return nil, fmt.Errorf("CPU ranges share CPU %d", cpu)
			}
			held[cpu] = true
		}
	}
	cpus := make([]int, 0, len(held))
	for cpu := range held {
		cpus = append(cpus, cpu)
	}
	sort.Ints(cpus)
	return cpus, nil
}

// ParseJobClasses reads "name=cpus:GiB,..." and the "workflow-file/job-id=name,...,*=name" mapping.
// The "*" entry is the class of every job the mapping does not name; it is required.
func ParseJobClasses(classesRaw, mappingRaw string) (map[string]JobClass, map[string]string, error) {
	classes := map[string]JobClass{}
	for _, entry := range strings.Split(classesRaw, ",") {
		name, shape, found := strings.Cut(entry, "=")
		cpusText, memoryText, sized := strings.Cut(shape, ":")
		cpus, err1 := strconv.Atoi(cpusText)
		memory, err2 := strconv.Atoi(memoryText)
		if !found || !sized || name == "" || err1 != nil || err2 != nil || classes[name].Name != "" ||
			cpus < 1 || cpus > 16 || cpus&(cpus-1) != 0 || memory < 1 || memory > 64 ||
			fmt.Sprintf("%s=%d:%d", name, cpus, memory) != entry {
			return nil, nil, fmt.Errorf("invalid job class %q", entry)
		}
		classes[name] = JobClass{Name: name, CPUs: cpus, MemoryGiB: memory}
	}
	mapping := map[string]string{}
	for _, entry := range strings.Split(mappingRaw, ",") {
		key, name, found := strings.Cut(entry, "=")
		if _, known := classes[name]; !found || !known || key == "" || mapping[key] != "" {
			return nil, nil, fmt.Errorf("invalid job class mapping %q", entry)
		}
		mapping[key] = name
	}
	if mapping["*"] == "" {
		return nil, nil, fmt.Errorf("job class mapping has no default class")
	}
	return classes, mapping, nil
}

// NewPoolJobAdmission carves each job's range from the booked pool and books its memory cap.
// A class the pool or the memory budget can never hold is refused before any job starts.
func NewPoolJobAdmission(ctx context.Context, limit int, poolRaw, memoryRaw, classesRaw, mappingRaw string) (*JobAdmission, error) {
	pool, err := ParseCPUPool(poolRaw)
	if err != nil {
		return nil, err
	}
	memory, err := strconv.Atoi(memoryRaw)
	if err != nil || memory < 1 || strconv.Itoa(memory) != memoryRaw {
		return nil, fmt.Errorf("invalid job memory budget %q", memoryRaw)
	}
	classes, mapping, err := ParseJobClasses(classesRaw, mappingRaw)
	if err != nil {
		return nil, err
	}
	if limit < 1 {
		return nil, fmt.Errorf("invalid concurrent job limit %d", limit)
	}
	gate := NewJobAdmission(ctx, limit)
	gate.pool, gate.memory, gate.classes, gate.mapping = map[int]bool{}, memory, classes, mapping
	for _, cpu := range pool {
		gate.pool[cpu] = true
	}
	for _, class := range classes {
		gate.span = max(gate.span, class.CPUs)
	}
	for _, class := range classes {
		if class.MemoryGiB > memory {
			gate.Close()
			return nil, fmt.Errorf("job class %s needs %d GiB, over the %d GiB budget", class.Name, class.MemoryGiB, memory)
		}
		if gate.carve(class.CPUs) < 0 {
			gate.Close()
			return nil, fmt.Errorf("CPU pool %s holds no aligned %d-CPU range for job class %s", poolRaw, class.CPUs, class.Name)
		}
	}
	return gate, nil
}

// Class is the class the mapping gives the job `key`, or its default class.
func (gate *JobAdmission) Class(key string) JobClass {
	if name, found := gate.mapping[key]; found {
		return gate.classes[name]
	}
	return gate.classes[gate.mapping["*"]]
}

// carve is the first CPU of a free range of `width` aligned to it, or -1. It fills the widest
// class's block that is already most used, so whole blocks stay free for wide jobs.
func (gate *JobAdmission) carve(width int) int {
	best, bestScore := -1, -1
	for first := 0; first <= 1024-width; first += width {
		free := true
		for cpu := first; cpu < first+width; cpu++ {
			free = free && gate.pool[cpu] && !gate.busy[cpu]
		}
		if !free {
			continue
		}
		score := 0
		for base, cpu := first-first%gate.span, first-first%gate.span; cpu < base+gate.span; cpu++ {
			if !gate.pool[cpu] || gate.busy[cpu] {
				score++
			}
		}
		if score > bestScore {
			best, bestScore = first, score
		}
	}
	return best
}

// ownershipLabel is the one container option a caller may pass: the runner's ownership label.
var ownershipLabel = regexp.MustCompile(`^--label=[A-Za-z0-9][A-Za-z0-9._-]*=[A-Za-z0-9._-]+$`)

// JobCPUOptions binds the initial Docker create to the admitted range and memory cap.
// Any caller option but one ownership label is refused, so nothing can drop, shadow or end
// the appended limits. No later container update is required or allowed by this scheduler.
func JobCPUOptions(ctx context.Context, options string) (string, JobPlacement, error) {
	placement, _ := ctx.Value(jobCPUKey{}).(JobPlacement)
	if placement.CPUs < 1 || placement.MemoryGiB < 1 {
		return "", placement, fmt.Errorf("job has no reserved CPU range")
	}
	if !ownershipLabel.MatchString(options) {
		return "", placement, fmt.Errorf("job options %q are not one ownership label", options)
	}
	return fmt.Sprintf("%s --cpuset-cpus=%s --memory=%dg --memory-swap=%dg", options, placement.Range(),
		placement.MemoryGiB, placement.MemoryGiB), placement, nil
}
