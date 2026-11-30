#!/usr/bin/env bash
# Probe: does `set -m` inside a non-interactive bash script change the script's
# own process group, or stop it when it runs in the background of a terminal?
# Prints the script's pid, pgid and the pgid of a background child started
# with and without job control.
echo "script pid=$$ pgid=$(ps -o pgid= -p $$ | tr -d ' ') tty_fg=$(ps -o tpgid= -p $$ | tr -d ' ')"
set -m
sleep 5 & a=$!
set +m
echo "after set -m: script pgid=$(ps -o pgid= -p $$ | tr -d ' ') child-with-m pgid=$(ps -o pgid= -p $a | tr -d ' ')"
sleep 5 & b=$!
echo "child-without-m pgid=$(ps -o pgid= -p $b | tr -d ' ')"
kill $a $b; wait 2>/dev/null
echo "probe done"
