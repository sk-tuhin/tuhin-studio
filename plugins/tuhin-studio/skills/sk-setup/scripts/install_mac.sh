#!/usr/bin/env bash
# install_mac.sh - Tuhin Studio setup for macOS
# Part of Tuhin Studio by SK Tuhin Islam. MIT License.
#
# Usage:
#   bash install_mac.sh --mode check
#   bash install_mac.sh --mode install [--components "ffmpeg,latex"]
#
# Output contract:
#   stdout -> exactly one JSON report (see SKILL.md, Step 2)
#   stderr -> progress messages
# Compatible with the bash 3.2 that ships with macOS. Idempotent.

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
# Packages Manim needs on a minimal TeX installation (from the Manim docs)
TEX_PKGS="amsmath babel-english cbfonts-fd cm-super count1to ctex doublestroke dvisvgm everysel fontspec frcursive fundus-calligra gnu-freefont jknapltx latex-bin mathastext microtype multitoc physics preview prelim2e ragged2e relsize rsfs setspace standalone tipa wasy wasysym xcolor xetex xkeyval"
TEX_PROBE_FILES="standalone.cls preview.sty dsfont.sty physics.sty relsize.sty"
BLENDER_APP="/Applications/Blender.app/Contents/MacOS/Blender"
BLENDER_MIN="4.2"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ASKPASS=""
ATTEMPTED=""

log() { echo "[sk-setup] $*" >&2; }
json_escape() { printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/	/ /g' | tr -d '\r\n'; }
first_version() { "$@" 2>&1 | head -n 1 | grep -Eo '[0-9]+(\.[0-9]+)+' | head -n 1; }
have() { command -v "$1" >/dev/null 2>&1; }
# version_lt A B: true when version A is lower than B (compares major.minor.patch)
version_lt() {
  awk -v a="$1" -v b="$2" 'BEGIN { split(a, x, "."); split(b, y, ".");
    for (i = 1; i <= 3; i++) { if ((x[i] + 0) < (y[i] + 0)) exit 0; if ((x[i] + 0) > (y[i] + 0)) exit 1 }
    exit 1 }'
}

refresh_path() {
  for p in /opt/homebrew/bin /usr/local/bin /Library/TeX/texbin "$HOME/.local/bin"; do
    case ":$PATH:" in
      *":$p:"*) ;;
      *) if [ -d "$p" ]; then PATH="$PATH:$p"; fi ;;
    esac
  done
  export PATH
}

is_required() { case "$1" in blender) return 1 ;; *) return 0 ;; esac; }
needs_admin() { case "$1" in pkgmgr|latex) echo true ;; *) echo false ;; esac; }

# State per component is kept in variables S_<id>, V_<id>, P_<id>, N_<id>
set_state() { # id status version path note
  eval "S_$1=\$2"; eval "V_$1=\$3"; eval "P_$1=\$4"; eval "N_$1=\$5"
}
get_status() { eval "printf '%s' \"\${S_$1:-}\""; }

tex_missing_files() {
  local missing="" f
  for f in $TEX_PROBE_FILES; do
    if [ -z "$(kpsewhich "$f" 2>/dev/null)" ]; then missing="$missing $f"; fi
  done
  printf '%s' "${missing# }"
}

check() {
  local id="$1" exe ver miss
  case "$id" in
    pkgmgr)
      if have brew; then exe="$(command -v brew)"; set_state pkgmgr ok "$(first_version brew --version)" "$exe" "Homebrew"
      else set_state pkgmgr missing "" "" "Homebrew"; fi ;;
    git)
      # Do not call /usr/bin/git before the Command Line Tools exist: it opens a dialog.
      if xcode-select -p >/dev/null 2>&1 && have git; then
        set_state git ok "$(first_version git --version)" "$(command -v git)" "Xcode Command Line Tools"
      else set_state git missing "" "" "Xcode Command Line Tools"; fi ;;
    sysdeps)
      if have brew && [ -n "$(brew list --versions cairo 2>/dev/null)" ] && have pkg-config; then
        set_state sysdeps ok "$(brew list --versions cairo | awk '{print $2}')" "" "cairo, pkg-config"
      else set_state sysdeps missing "" "" "cairo, pkg-config (via Homebrew)"; fi ;;
    uv)
      if have uv; then set_state uv ok "$(first_version uv --version)" "$(command -v uv)" ""
      else set_state uv missing "" "" ""; fi ;;
    ffmpeg)
      if have ffmpeg; then set_state ffmpeg ok "$(first_version ffmpeg -version)" "$(command -v ffmpeg)" ""
      else set_state ffmpeg missing "" "" ""; fi ;;
    latex)
      if ! have latex; then set_state latex missing "" "" "BasicTeX + Manim LaTeX packages"
      else
        ver="$(first_version latex --version)"; exe="$(command -v latex)"
        miss="$(tex_missing_files)"
        if ! have dvisvgm; then set_state latex incomplete "$ver" "$exe" "dvisvgm is missing."
        elif [ -n "$miss" ]; then set_state latex incomplete "$ver" "$exe" "Missing LaTeX files: $miss"
        else set_state latex ok "$ver" "$exe" ""; fi
      fi ;;
    blender)
      exe=""
      if [ -x "$BLENDER_APP" ]; then exe="$BLENDER_APP"; elif have blender; then exe="$(command -v blender)"; fi
      if [ -z "$exe" ]; then set_state blender missing "" "" "Optional. Only needed for realistic 3D shots."
      else
        ver="$(first_version "$exe" --version)"
        if version_lt "$ver" "$BLENDER_MIN"; then
          set_state blender incomplete "$ver" "$exe" "Blender $ver is too old; Tuhin Studio needs $BLENDER_MIN or newer. Installing upgrades it."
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
add_manual() { # id command why
  local item
  item="{\"for\":\"$1\",\"run_in\":\"Terminal\",\"command\":\"$(json_escape "$2")\",\"why\":\"$(json_escape "$3")\"}"
  if [ -n "$MANUAL_JSON" ]; then MANUAL_JSON="$MANUAL_JSON,$item"; else MANUAL_JSON="$item"; fi
  MANUAL_IDS="$MANUAL_IDS $1"
}

can_sudo() { sudo -n true >/dev/null 2>&1; }

# A password dialog can be shown only in a normal desktop login (not over SSH).
gui_session() { [ "$(launchctl managername 2>/dev/null)" = "Aqua" ]; }

# Copy the dialog helper to a private temp file: sudo needs it executable,
# and git checkouts made on Windows lose the executable bit.
setup_askpass() {
  [ -n "$ASKPASS" ] && return 0
  gui_session || return 1
  [ -f "$SCRIPT_DIR/askpass_mac.sh" ] || return 1
  ASKPASS="$(mktemp -t tuhin_askpass)" || return 1
  cp "$SCRIPT_DIR/askpass_mac.sh" "$ASKPASS" && chmod 700 "$ASKPASS"
  export SUDO_ASKPASS="$ASKPASS"
  trap 'rm -f "$ASKPASS"' EXIT
}

# Admin rights are available if sudo needs no password, or a dialog can ask for it.
admin_available() { can_sudo || setup_askpass; }
sudo_cmd() { if can_sudo; then echo "sudo -n"; else echo "sudo -A"; fi; }

brew_install() { log "brew install $*"; brew install "$@" 1>&2; }

add_brew_to_profile() {
  local brew_bin line profile
  brew_bin="$(command -v brew)" || return 0
  line="eval \"\$($brew_bin shellenv)\""
  profile="$HOME/.zprofile"
  case "${SHELL:-}" in */bash) profile="$HOME/.bash_profile" ;; esac
  if ! grep -qF "$brew_bin shellenv" "$profile" 2>/dev/null; then
    printf '\n%s\n' "$line" >> "$profile"
    log "Added Homebrew to $profile"
  fi
}

install_one() {
  local id="$1" tlmgr
  ATTEMPTED="$ATTEMPTED $id"
  case "$id" in
    pkgmgr)
      if admin_available; then
        log "Installing Homebrew. A password dialog will appear (it may appear more than once)."
        NONINTERACTIVE=1 /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" 1>&2
        refresh_path
        add_brew_to_profile
      else
        add_manual pkgmgr '/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"' \
          "No password dialog can be shown in this session (remote/SSH). Run this in Terminal on the Mac, follow its 'Next steps', then run /sk-setup again."
      fi ;;
    git)
      log "Opening the Xcode Command Line Tools installer dialog..."
      xcode-select --install >/dev/null 2>&1 || true
      N_git="A dialog opened. Click Install, wait for it to finish, then continue."
      S_git="pending" ;;
    sysdeps) brew_install cairo pkg-config ;;
    uv) brew_install uv ;;
    ffmpeg) brew_install ffmpeg ;;
    latex)
      if admin_available; then
        if ! have latex; then
          log "Installing BasicTeX. A password dialog will appear."
          brew install --cask basictex 1>&2
          refresh_path
        fi
        tlmgr="$(command -v tlmgr || echo /Library/TeX/texbin/tlmgr)"
        log "Installing Manim's LaTeX packages. A password dialog will appear."
        $(sudo_cmd) /bin/bash -c "'$tlmgr' update --self && '$tlmgr' install $TEX_PKGS" 1>&2
      else
        local cmd
        if have latex; then cmd="sudo tlmgr update --self && sudo tlmgr install $TEX_PKGS"
        else cmd="brew install --cask basictex && eval \"\$(/usr/libexec/path_helper)\" && sudo tlmgr update --self && sudo tlmgr install $TEX_PKGS"; fi
        add_manual latex "$cmd" "No password dialog can be shown in this session (remote/SSH). Run this in Terminal on the Mac."
      fi ;;
    blender) brew_install --cask blender ;;
    engine) ;;
  esac
  refresh_path
}

sys_info_json() {
  local osv major supported arch cpu ram gpu disk
  osv="$(sw_vers -productVersion 2>/dev/null)"
  major="${osv%%.*}"
  supported=false
  if [ -n "$major" ] && [ "$major" -ge 13 ] 2>/dev/null; then supported=true; fi
  arch="$(uname -m)"
  cpu="$(sysctl -n machdep.cpu.brand_string 2>/dev/null)"
  ram=$(( $(sysctl -n hw.memsize 2>/dev/null || echo 0) / 1073741824 ))
  gpu="$(system_profiler SPDisplaysDataType 2>/dev/null | awk -F': ' '/Chipset Model/{print $2}' | paste -sd ';' -)"
  disk="$(df -k "$HOME" 2>/dev/null | awk 'NR==2{print int($4/1048576)}')"
  printf '"os":"macos","os_version":"%s","supported":%s,"arch":"%s","cpu":"%s","ram_gb":%s,"gpu":"%s","free_disk_gb":%s' \
    "$(json_escape "macOS $osv")" "$supported" "$(json_escape "$arch")" "$(json_escape "$cpu")" "${ram:-0}" "$(json_escape "$gpu")" "${disk:-0}"
}

# ---------------- main ----------------
refresh_path
check_all

if [ "$MODE" = "install" ]; then
  for id in $ORDER; do
    wanted "$id" || continue
    [ "$id" = engine ] && continue
    check "$id"   # an earlier step (e.g. Homebrew) may have installed it
    if [ "$(get_status "$id")" = ok ]; then log "$id already installed, skipping."; continue; fi
    case "$id" in
      sysdeps|uv|ffmpeg|blender)
        if ! have brew; then log "Skipping $id until Homebrew is installed."; continue; fi ;;
      latex)
        if ! have latex && ! have brew; then log "Skipping latex until Homebrew is installed."; continue; fi ;;
    esac
    install_one "$id"
  done
  pending_git="$(get_status git)"; pending_note="${N_git:-}"
  check_all
  if [ "$pending_git" = pending ] && [ "$(get_status git)" != ok ]; then S_git=pending; N_git="$pending_note"; fi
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
