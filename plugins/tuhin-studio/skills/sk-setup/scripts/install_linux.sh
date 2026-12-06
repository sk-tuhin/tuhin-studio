#!/usr/bin/env bash
# install_linux.sh - Tuhin Studio setup for Ubuntu (22.04 or newer)
# Part of Tuhin Studio by SK Tuhin Islam. MIT License.
#
# Usage:
#   bash install_linux.sh --mode check
#   bash install_linux.sh --mode install [--components "ffmpeg,latex"]
#
# Output contract:
#   stdout -> exactly one JSON report (see SKILL.md, Step 2)
#   stderr -> progress messages
# Idempotent: anything already installed is skipped.

set -u

MODE="check"
COMPONENTS=""
while [ $# -gt 0 ]; do
  case "$1" in
    --mode) MODE="${2:-}"; shift 2 ;;
    --components) COMPONENTS="${2:-}"; shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done
case "$MODE" in check|install) ;; *) echo "--mode must be check or install" >&2; exit 2 ;; esac

ORDER="pkgmgr git sysdeps uv ffmpeg latex blender engine"
SYSDEPS_PKGS="build-essential pkg-config libcairo2-dev libpango1.0-dev"
LATEX_PKGS="texlive texlive-latex-extra texlive-fonts-extra texlive-science texlive-xetex dvisvgm cm-super"
TEX_PROBE_FILES="standalone.cls preview.sty dsfont.sty physics.sty relsize.sty"
BLENDER_MIN="4.2"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ASKPASS=""
ATTEMPTED=""

log() { echo "[sk-setup] $*" >&2; }
json_escape() { printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/\t/ /g' | tr -d '\r\n'; }
first_version() { "$@" 2>&1 | head -n 1 | grep -Eo '[0-9]+(\.[0-9]+)+' | head -n 1; }
have() { command -v "$1" >/dev/null 2>&1; }
pkg_installed() { dpkg-query -W -f='${Status}' "$1" 2>/dev/null | grep -q "install ok installed"; }
# version_lt A B: true when version A is lower than B (compares major.minor.patch)
version_lt() {
  awk -v a="$1" -v b="$2" 'BEGIN { split(a, x, "."); split(b, y, ".");
    for (i = 1; i <= 3; i++) { if ((x[i] + 0) < (y[i] + 0)) exit 0; if ((x[i] + 0) > (y[i] + 0)) exit 1 }
    exit 1 }'
}

refresh_path() {
  for p in "$HOME/.local/bin" "$HOME/.cargo/bin" /snap/bin; do
    case ":$PATH:" in
      *":$p:"*) ;;
      *) if [ -d "$p" ]; then PATH="$PATH:$p"; fi ;;
    esac
  done
  export PATH
}

is_required() { case "$1" in blender) return 1 ;; *) return 0 ;; esac; }
needs_admin() { case "$1" in git|sysdeps|ffmpeg|latex|blender) echo true ;; *) echo false ;; esac; }

set_state() { eval "S_$1=\$2"; eval "V_$1=\$3"; eval "P_$1=\$4"; eval "N_$1=\$5"; }
get_status() { eval "printf '%s' \"\${S_$1:-}\""; }

tex_missing_files() {
  local missing="" f
  for f in $TEX_PROBE_FILES; do
    if [ -z "$(kpsewhich "$f" 2>/dev/null)" ]; then missing="$missing $f"; fi
  done
  printf '%s' "${missing# }"
}

missing_pkgs() { # list of apt packages -> the ones not installed
  local out="" p
  for p in $1; do pkg_installed "$p" || out="$out $p"; done
  printf '%s' "${out# }"
}

check() {
  local id="$1" ver exe miss
  case "$id" in
    pkgmgr)
      if have apt-get; then set_state pkgmgr ok "$(first_version apt-get --version)" "$(command -v apt-get)" "apt"
      else set_state pkgmgr missing "" "" "apt not found. Only Ubuntu is supported."; fi ;;
    git)
      if have git; then set_state git ok "$(first_version git --version)" "$(command -v git)" ""
      else set_state git missing "" "" ""; fi ;;
    sysdeps)
      miss="$(missing_pkgs "$SYSDEPS_PKGS")"
      if [ -z "$miss" ]; then set_state sysdeps ok "" "" "$SYSDEPS_PKGS"
      else set_state sysdeps missing "" "" "Missing packages: $miss"; fi ;;
    uv)
      if have uv; then set_state uv ok "$(first_version uv --version)" "$(command -v uv)" ""
      else set_state uv missing "" "" ""; fi ;;
    ffmpeg)
      if have ffmpeg; then set_state ffmpeg ok "$(first_version ffmpeg -version)" "$(command -v ffmpeg)" ""
      else set_state ffmpeg missing "" "" ""; fi ;;
    latex)
      if ! have latex; then set_state latex missing "" "" "TeX Live + Manim LaTeX packages"
      else
        ver="$(first_version latex --version)"; exe="$(command -v latex)"
        miss="$(tex_missing_files)"
        if ! have dvisvgm; then set_state latex incomplete "$ver" "$exe" "dvisvgm is missing."
        elif [ -n "$miss" ]; then set_state latex incomplete "$ver" "$exe" "Missing LaTeX files: $miss"
        else set_state latex ok "$ver" "$exe" ""; fi
      fi ;;
    blender)
      # Prefer the snap build: Ubuntu's apt Blender is often older than the minimum.
      exe=""
      if [ -x /snap/bin/blender ]; then exe=/snap/bin/blender; elif have blender; then exe="$(command -v blender)"; fi
      if [ -z "$exe" ]; then set_state blender missing "" "" "Optional. Only needed for realistic 3D shots."
      else
        ver="$(first_version "$exe" --version)"
        if version_lt "$ver" "$BLENDER_MIN"; then
          set_state blender incomplete "$ver" "$exe" "Blender $ver is too old; Tuhin Studio needs $BLENDER_MIN or newer. Installing adds the current version (snap)."
        else set_state blender ok "$ver" "$exe" ""; fi
      fi ;;
    engine)
      if have tuhin; then set_state engine ok "$(first_version tuhin --version)" "$(command -v tuhin)" ""
      else set_state engine missing "" "" "Installed by sk-setup Step 5, not by this script."; fi ;;
  esac
}

check_all() { local id; for id in $ORDER; do check "$id"; done; }

wanted() {
  local id="$1"
  if [ -n "$COMPONENTS" ]; then
    case ",$(printf '%s' "$COMPONENTS" | tr -d ' ')," in *",$id,"*) return 0 ;; esac
    return 1
  fi
  is_required "$id" && [ "$id" != engine ]
}

MANUAL_JSON=""
MANUAL_IDS=""
add_manual() { # ids command why
  local item
  item="{\"for\":\"$1\",\"run_in\":\"Terminal\",\"command\":\"$(json_escape "$2")\",\"why\":\"$(json_escape "$3")\"}"
  if [ -n "$MANUAL_JSON" ]; then MANUAL_JSON="$MANUAL_JSON,$item"; else MANUAL_JSON="$item"; fi
  MANUAL_IDS="$MANUAL_IDS $(printf '%s' "$1" | tr ',' ' ')"
}

can_sudo() { [ "$(id -u)" -eq 0 ] || sudo -n true >/dev/null 2>&1; }
has_display() { [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; }

# Copy the dialog helper to a private temp file: sudo needs it executable,
# and git checkouts made on Windows lose the executable bit.
setup_askpass() {
  [ -n "$ASKPASS" ] && return 0
  has_display || return 1
  { have zenity || have kdialog; } || return 1
  [ -f "$SCRIPT_DIR/askpass_linux.sh" ] || return 1
  ASKPASS="$(mktemp -t tuhin_askpass.XXXXXX)" || return 1
  cp "$SCRIPT_DIR/askpass_linux.sh" "$ASKPASS" && chmod 700 "$ASKPASS"
  export SUDO_ASKPASS="$ASKPASS"
  trap 'rm -f "$ASKPASS"' EXIT
}

# How admin commands will run: direct (no password needed), a password dialog
# (sudo + askpass, or pkexec), or none (remote session without a desktop).
# Sets ADMIN_METHOD in the current shell (not a subshell), so SUDO_ASKPASS stays exported.
ADMIN_METHOD=""
detect_admin_method() {
  if can_sudo; then ADMIN_METHOD=direct
  elif setup_askpass; then ADMIN_METHOD=askpass
  elif has_display && have pkexec; then ADMIN_METHOD=pkexec
  else ADMIN_METHOD=none; fi
}

run_root() { # one shell command string, run as root with at most one password prompt
  case "$ADMIN_METHOD" in
    direct) if [ "$(id -u)" -eq 0 ]; then bash -c "$1"; else sudo -n bash -c "$1"; fi ;;
    askpass) sudo -A bash -c "$1" ;;
    pkexec) pkexec bash -c "$1" ;;
    *) return 3 ;;
  esac
}

sys_info_json() {
  local osname osver supported arch cpu ram gpu disk
  osname=""; osver=""; supported=false
  if [ -r /etc/os-release ]; then
    # shellcheck disable=SC1091
    . /etc/os-release
    osname="${ID:-}"; osver="${VERSION_ID:-}"
  fi
  if [ "$osname" = "ubuntu" ] && [ "$(printf '%s\n%s\n' "22.04" "$osver" | sort -V | head -n1)" = "22.04" ]; then
    supported=true
  fi
  arch="$(uname -m)"
  cpu="$(awk -F': ' '/model name/{print $2; exit}' /proc/cpuinfo 2>/dev/null)"
  ram=$(( $(awk '/MemTotal/{print $2}' /proc/meminfo 2>/dev/null || echo 0) / 1048576 ))
  gpu=""
  if have lspci; then gpu="$(lspci 2>/dev/null | grep -Ei 'vga|3d|display' | sed 's/^[^:]*: //' | paste -sd ';' -)"; fi
  disk="$(df -k "$HOME" 2>/dev/null | awk 'NR==2{print int($4/1048576)}')"
  printf '"os":"linux","os_version":"%s","supported":%s,"arch":"%s","cpu":"%s","ram_gb":%s,"gpu":"%s","free_disk_gb":%s' \
    "$(json_escape "${PRETTY_NAME:-$osname $osver}")" "$supported" "$(json_escape "$arch")" "$(json_escape "$cpu")" "${ram:-0}" "$(json_escape "$gpu")" "${disk:-0}"
}

# ---------------- main ----------------
refresh_path
check_all

if [ "$MODE" = "install" ]; then
  APT_PKGS=""
  APT_IDS=""
  SNAP_BLENDER=""
  for id in $ORDER; do
    wanted "$id" || continue
    [ "$id" = engine ] && continue
    check "$id"
    if [ "$(get_status "$id")" = ok ]; then log "$id already installed, skipping."; continue; fi
    ATTEMPTED="$ATTEMPTED $id"
    case "$id" in
      pkgmgr) log "apt is not available; this system is not supported." ;;
      git) APT_PKGS="$APT_PKGS git"; APT_IDS="$APT_IDS,git" ;;
      sysdeps) APT_PKGS="$APT_PKGS $(missing_pkgs "$SYSDEPS_PKGS")"; APT_IDS="$APT_IDS,sysdeps" ;;
      ffmpeg) APT_PKGS="$APT_PKGS ffmpeg"; APT_IDS="$APT_IDS,ffmpeg" ;;
      latex) APT_PKGS="$APT_PKGS $(missing_pkgs "$LATEX_PKGS")"; APT_IDS="$APT_IDS,latex" ;;
      blender) SNAP_BLENDER=1 ;;
      uv)
        log "Installing uv with the official installer (no admin needed)..."
        if have curl; then curl -LsSf https://astral.sh/uv/install.sh | sh 1>&2
        elif have wget; then wget -qO- https://astral.sh/uv/install.sh | sh 1>&2
        else log "Neither curl nor wget is available to download uv."; fi ;;
    esac
  done

  # All admin work is combined into one command, so the user sees one password prompt.
  APT_PKGS="$(printf '%s' "$APT_PKGS" | tr -s ' ' | sed 's/^ //;s/ $//')"
  APT_IDS="${APT_IDS#,}"
  ROOT_CMD=""
  ROOT_IDS=""
  if [ -n "$APT_PKGS" ]; then
    ROOT_CMD="apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y $APT_PKGS"
    ROOT_IDS="$APT_IDS"
  fi
  if [ -n "$SNAP_BLENDER" ]; then
    if [ -n "$ROOT_CMD" ]; then ROOT_CMD="$ROOT_CMD && "; ROOT_IDS="$ROOT_IDS,"; fi
    ROOT_CMD="${ROOT_CMD}(snap install blender --classic || snap refresh blender)"
    ROOT_IDS="${ROOT_IDS}blender"
  fi
  if [ -n "$ROOT_CMD" ]; then
    detect_admin_method
    if [ "$ADMIN_METHOD" = none ]; then
      add_manual "$ROOT_IDS" "sudo bash -c '$ROOT_CMD'" \
        "No password dialog can be shown in this session (remote/SSH without a desktop). Run this in a terminal on the computer. The LaTeX part is a large download (about 2 GB)."
    else
      if [ "$ADMIN_METHOD" != direct ]; then log "Installing system packages. A password dialog will appear."; fi
      log "Running as administrator: $ROOT_CMD"
      run_root "$ROOT_CMD" 1>&2
    fi
  fi

  refresh_path
  check_all
  for id in $MANUAL_IDS; do
    if [ "$(get_status "$id")" != ok ]; then eval "S_$id=manual"; fi
  done
  for id in $ATTEMPTED; do
    case "$(get_status "$id")" in
      ok|manual|pending) ;;
      *) eval "N_$id=\"Install did not finish: the password dialog was cancelled or the install failed. See the log.\"" ;;
    esac
  done
fi

COMP_JSON=""
for id in $ORDER; do
  eval "st=\${S_$id}; ve=\${V_$id}; pa=\${P_$id}; no=\${N_$id}"
  if is_required "$id"; then req=true; else req=false; fi
  item="{\"id\":\"$id\",\"required\":$req,\"status\":\"$st\",\"version\":\"$(json_escape "$ve")\",\"path\":\"$(json_escape "$pa")\",\"needs_admin\":$(needs_admin "$id"),\"note\":\"$(json_escape "$no")\"}"
  if [ -n "$COMP_JSON" ]; then COMP_JSON="$COMP_JSON,$item"; else COMP_JSON="$item"; fi
done

printf '{%s,"mode":"%s","components":[%s],"manual_commands":[%s]}\n' "$(sys_info_json)" "$MODE" "$COMP_JSON" "$MANUAL_JSON"
exit 0
