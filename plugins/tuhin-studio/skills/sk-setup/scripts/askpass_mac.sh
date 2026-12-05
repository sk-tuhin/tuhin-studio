#!/bin/bash
# askpass_mac.sh - password dialog for sudo (SUDO_ASKPASS helper) on macOS
# Part of Tuhin Studio by SK Tuhin Islam. MIT License.
#
# Shows the native macOS password dialog. The password goes straight to sudo;
# it is never printed to the console, logged, or seen by Claude.
# Exit code is non-zero if the user clicks Cancel.
/usr/bin/osascript \
  -e 'text returned of (display dialog "Tuhin Studio setup needs your Mac password to install system tools (Homebrew, LaTeX)." default answer "" with hidden answer with title "Tuhin Studio" with icon caution buttons {"Cancel", "OK"} default button "OK")' \
  2>/dev/null
