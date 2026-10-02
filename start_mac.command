#!/usr/bin/env bash
# EpiSpan on macOS: double-click this file in Finder. A Terminal window opens
# (that is the server; leave it open) and your browser opens the landing page.
# Close the Terminal window to stop.
#
# The first time, macOS may refuse because the file was downloaded: right-click
# it and choose Open, or see "macOS" in START_HERE.txt for the other ways in.
export EPISPAN_PAUSE=1
exec /bin/bash "$(dirname "$0")/start_linux.sh" "$@"
