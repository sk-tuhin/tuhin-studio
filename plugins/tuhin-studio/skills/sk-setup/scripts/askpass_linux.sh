#!/bin/bash
# askpass_linux.sh - password dialog for sudo (SUDO_ASKPASS helper) on Ubuntu
# Part of Tuhin Studio by SK Tuhin Islam. MIT License.
#
# Shows a desktop password dialog (zenity on GNOME, kdialog on KDE).
# The password goes straight to sudo; it is never printed to the console,
# logged, or seen by Claude. Exit code is non-zero on Cancel or if no
# dialog tool is available.
TEXT="Tuhin Studio setup needs your password to install system packages."
if command -v zenity >/dev/null 2>&1; then
  exec zenity --password --title="Tuhin Studio" 2>/dev/null
elif command -v kdialog >/dev/null 2>&1; then
  exec kdialog --title "Tuhin Studio" --password "$TEXT" 2>/dev/null
fi
exit 1
