#!/bin/sh
# Run a request through the harness unattended, and keep it going until done.
#
#   scripts/run.sh "what to build or research"   start a project
#   scripts/run.sh --resume <name>               continue an existing one
#   scripts/run.sh --help                        options, exit codes, logs
#
# The work is done by run.py next to this file. This wrapper only finds it,
# also when it is started through a symlink or from another directory.
self=$(python3 -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$0") || exit 2
exec python3 -B "$(dirname -- "$self")/run.py" "$@"
