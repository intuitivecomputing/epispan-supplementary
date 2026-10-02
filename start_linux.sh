#!/usr/bin/env bash
# EpiSpan on Linux (and macOS): start the local server and open the landing
# page in your browser. Press Ctrl-C in this window, or close it, to stop.
#
#     ./start_linux.sh            # http://localhost:8000/
#     ./start_linux.sh 8001       # another port (arguments go to serve.py)
#
# On macOS, double-click start_mac.command instead; it runs this same file.
cd "$(dirname "$0")" || exit 1

pause_if_window() {
  # started by double-click: keep the window open so the message can be read
  if [ -n "$EPISPAN_PAUSE" ] && [ -t 0 ]; then
    echo
    read -r -p "Press Return to close this window. " _
  fi
}

if [ ! -f serve.py ]; then
  echo
  echo "serve.py was not found next to this file."
  echo "If you opened this from inside the zip, extract the zip first and run"
  echo "the launcher from the extracted folder."
  pause_if_window
  exit 1
fi

# Double-clicked from a Linux file manager there may be no terminal at all;
# the server would then run invisibly with no window to close. Reopen inside
# a terminal when one can be found.
if [ ! -t 1 ] && [ -z "$EPISPAN_IN_TERMINAL" ] && [ "$(uname)" != "Darwin" ]; then
  export EPISPAN_IN_TERMINAL=1 EPISPAN_PAUSE=1
  self="$(pwd)/$(basename "$0")"
  for term in x-terminal-emulator gnome-terminal konsole xfce4-terminal xterm; do
    command -v "$term" >/dev/null 2>&1 || continue
    case "$term" in
      gnome-terminal) exec "$term" -- "$self" "$@" ;;
      *)              exec "$term" -e "$self" "$@" ;;
    esac
  done
fi

PY=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1 &&
     "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1
  then PY="$cand"; break; fi
done
if [ -z "$PY" ]; then
  echo
  echo "EpiSpan needs Python 3.8 or newer, and none was found."
  echo
  echo "  macOS:  install it from https://www.python.org/downloads/macos/"
  echo "          (or accept the 'command line developer tools' prompt if one"
  echo "          just appeared), then run this again."
  echo "  Linux:  install the python3 package with your package manager,"
  echo "          for example:  sudo apt install python3"
  pause_if_window
  exit 9
fi

echo "Starting EpiSpan. This can take a few seconds."
echo "Leave this window open while you work; close it (or press Ctrl-C) to stop."
echo
"$PY" serve.py --open "$@"
status=$?
# 128 and up means it was stopped from outside (window closed, Ctrl-C): not an error
if [ "$status" -ne 0 ] && [ "$status" -lt 128 ]; then
  echo
  echo "EpiSpan stopped with an error; the message is above."
  echo "If it says the port is in use, EpiSpan is probably already running:"
  echo "open http://localhost:8000/ in your browser, or pick another port,"
  echo "for example:  $0 8001"
  pause_if_window
fi
exit "$status"
