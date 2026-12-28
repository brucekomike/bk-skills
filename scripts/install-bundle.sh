#!/usr/bin/env bash
# install-bundle.sh (also shipped as install.sh inside each bundle archive)
#
# Usage:
#   bash install.sh                                   # inside an unpacked bundle
#   bash install-bundle.sh path/to/bk-skills-*.tar.gz # from a bundle tarball
#   bash install-bundle.sh --latest                   # fetch the newest release
#
# Options:
#   --list              list skills in the bundle without installing
#   --only A,B          install only the named skill(s) (repeatable)
#   -h, --help          show this help
#
# Installs:
#   bundle skills/<name>   -> ~/.agents/skills/<name>          (canonical)
#   compatibility symlinks -> ~/.claude/skills/<name>, ~/.qwen/skills/<name>
#   skill-config/loader.sh -> ~/.config/skill-config/loader.sh (sha256-verified)
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
DEST="${BK_SKILLS_HOME:-$HOME/.agents/skills}"
LINK_ROOTS=("$HOME/.claude/skills" "$HOME/.qwen/skills")
LOADER_DEST="$HOME/.config/skill-config/loader.sh"
REPO="brucekomike/bk-skills"
LATEST=0
LIST_ONLY=0
src=""
declare -a ONLY=()

while [ $# -gt 0 ]; do
  case "$1" in
    --latest) LATEST=1 ;;
    --list) LIST_ONLY=1 ;;
    --only)
      [ $# -ge 2 ] || { echo "install-bundle: --only needs a comma-separated skill list" >&2; exit 2; }
      IFS=',' read -r -a _parts <<<"$2"
      for _p in "${_parts[@]}"; do
        [ -n "$_p" ] && ONLY+=("$_p")
      done
      shift
      ;;
    -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
    -*) echo "install-bundle: unknown option: $1" >&2; exit 2 ;;
    *)
      [ -z "$src" ] || { echo "install-bundle: unexpected extra argument: $1" >&2; exit 2; }
      src="$1"
      ;;
  esac
  shift
done

say() { printf 'install-bundle: %s\n' "$*"; }

# proxy.sh is optional; fall back to a direct call when not installed.
fetch() { if command -v proxy.sh >/dev/null 2>&1; then proxy.sh "$@"; else "$@"; fi; }

check_sha256() {
  # A .sha256 file that was written on Windows may carry CRLF line endings;
  # sha256sum then looks for a filename ending in a literal CR and fails.
  # Verify against a normalized temp copy so Windows-authored bundles work.
  local file="$1" tmp rc
  tmp="$(mktemp)"
  tr -d '\r' < "$file" > "$tmp"
  if command -v sha256sum >/dev/null 2>&1; then
    if sha256sum -c "$tmp"; then rc=0; else rc=1; fi
  elif command -v shasum >/dev/null 2>&1; then
    if shasum -a 256 -c "$tmp"; then rc=0; else rc=1; fi
  elif command -v python >/dev/null 2>&1; then
    if python - "$tmp" <<'PY'
import hashlib, sys
ok = True
for line in open(sys.argv[1], encoding="utf-8"):
    line = line.strip()
    if not line:
        continue
    digest, name = line.split(None, 1)
    name = name.lstrip("*")
    actual = hashlib.sha256(open(name, "rb").read()).hexdigest()
    if actual != digest.lower():
        print(f"{name}: FAILED")
        ok = False
    else:
        print(f"{name}: OK")
sys.exit(0 if ok else 1)
PY
    then rc=0; else rc=1; fi
  else
    rm -f "$tmp"
    echo "install-bundle: neither sha256sum, shasum nor python found" >&2
    return 1
  fi
  rm -f "$tmp"
  return "$rc"
}

# `install` exists in Git Bash/MSYS, but fall back to cp+chmod on a minimal Windows
# shell so a missing coreutils utility does not abort the install.
install_file() { # install_file <mode> <src> <dst>
  local mode="$1" src="$2" dst="$3"
  mkdir -p "$(dirname "$dst")"
  if command -v install >/dev/null 2>&1; then
    install -m "$mode" "$src" "$dst"
  else
    cp "$src" "$dst"
    chmod "$mode" "$dst" 2>/dev/null || true
  fi
}

# Symlinks are not always available on Windows: Git Bash/MSYS without native
# symlink support makes `ln -s` silently copy, and plain Windows lacks ln. Try a
# real symlink, then fall back to an explicit directory copy. Returns 0 for a
# symlink and 1 for a copy. Always clears the old target first without following
# a symlink into the source tree.
link_or_copy() { # link_or_copy <src-dir> <dst-path>
  local src="$1" dst="$2"
  if [ -L "$dst" ]; then
    rm -f "$dst"
  elif [ -e "$dst" ]; then
    rm -rf "$dst"
  fi
  if ln -s "$src" "$dst" 2>/dev/null && [ -L "$dst" ]; then
    return 0
  fi
  if [ -e "$dst" ]; then
    rm -rf "$dst"
  fi
  cp -R "$src" "$dst"
  return 1
}

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

if [ "$LATEST" = 1 ]; then
  [ -z "$src" ] || { echo "install-bundle: --latest cannot be combined with a tarball path" >&2; exit 2; }
  command -v gh >/dev/null 2>&1 || {
    echo "install-bundle: --latest needs the gh CLI (and gh auth login). Or fetch the" >&2
    echo "                  asset yourself and pass its path:" >&2
    echo "                    gh release download --repo $REPO --pattern '*.tar.gz' --pattern '*.tar.gz.sha256'" >&2
    exit 1
  }
  say "downloading the latest release of $REPO"
  fetch gh release download --repo "$REPO" --pattern '*.tar.gz' \
                           --pattern '*.tar.gz.sha256' --dir "$TMP" \
    || { echo "install-bundle: could not fetch a release asset from $REPO" >&2; exit 1; }
  src="$(ls "$TMP"/*.tar.gz 2>/dev/null | head -1)"
  digest="$(ls "$TMP"/*.tar.gz.sha256 2>/dev/null | head -1)"
  [ -n "$src" ] || { echo "install-bundle: the release carried no tarball" >&2; exit 1; }
  if [ -n "$digest" ]; then
    ( cd "$TMP" && check_sha256 "$(basename "$digest")" ) \
      || { echo "install-bundle: download does not match its published digest — refusing" >&2; exit 1; }
    say "downloaded bundle matches the published digest"
  else
    say "WARNING: release carried no .sha256 asset; installing this download unverified"
  fi
fi

tree=""
if [ -n "$src" ]; then
  [ -f "$src" ] || { echo "install-bundle: no such file: $src" >&2; exit 1; }
  root="$(basename "$src" .tar.gz)"
  tar -xzf "$src" -C "$TMP"
  if [ -d "$TMP/$root" ]; then
    tree="$TMP/$root"
  else
    for candidate in "$TMP"/*/; do
      [ -d "$candidate/skills" ] && { tree="${candidate%/}"; break; }
    done
  fi
  [ -n "$tree" ] && [ -d "$tree" ] || { echo "install-bundle: unexpected bundle layout (no skills root in archive)" >&2; exit 1; }
elif [ -d "$SCRIPT_DIR/skills" ] && [ -f "$SCRIPT_DIR/skill-config/loader.sh" ]; then
  # Running directly from inside an unpacked bundle (install.sh).
  tree="$SCRIPT_DIR"
else
  echo "install-bundle: give a bundle path, --latest, or run install.sh from an unpacked bundle" >&2
  exit 2
fi

[ -d "$tree/skills" ] || { echo "install-bundle: bundle has no skills/ directory" >&2; exit 1; }

echo "=== bundle contents ==="
if [ -f "$tree/bundle-metadata.txt" ]; then
  awk -F'\t' '/^skill/{s=$2} /^ref/{r=$2} /^commit/{printf "  %-22s %-8s %s\n", s, r, substr($2,1,8)}' \
    "$tree/bundle-metadata.txt"
fi

declare -a AVAILABLE=()
for skill in "$tree/skills"/*/; do
  [ -d "$skill" ] || continue
  name="$(basename "$skill")"
  [ -f "$skill/SKILL.md" ] && AVAILABLE+=("$name")
done
[ "${#AVAILABLE[@]}" -gt 0 ] || { echo "install-bundle: bundle contains no valid skills" >&2; exit 1; }

if [ "$LIST_ONLY" = 1 ]; then
  echo
  echo "=== skills ==="
  printf '  %s\n' "${AVAILABLE[@]}"
  exit 0
fi

declare -a SELECTED=()
if [ "${#ONLY[@]}" -gt 0 ]; then
  for want in "${ONLY[@]}"; do
    [ -f "$tree/skills/$want/SKILL.md" ] || {
      echo "install-bundle: unknown skill '$want' (available: ${AVAILABLE[*]})" >&2
      exit 2
    }
    SELECTED+=("$want")
  done
else
  SELECTED=("${AVAILABLE[@]}")
fi

# --- the shared loader, verified before it is placed -------------------------
if [ -f "$tree/skill-config/loader.sh" ]; then
  if [ -f "$tree/skill-config/loader.sha256" ]; then
    ( cd "$tree" && check_sha256 skill-config/loader.sha256 ) \
      || { echo "install-bundle: loader checksum mismatch — refusing to install" >&2; exit 1; }
    say "loader checksum verified"
  else
    say "WARNING: bundle carries no loader.sha256; installing unverified"
  fi
  mkdir -p "$(dirname "$LOADER_DEST")"
  if [ -f "$LOADER_DEST" ]; then
    if cmp -s "$tree/skill-config/loader.sh" "$LOADER_DEST"; then
      say "loader already current: $LOADER_DEST"
    else
      cp -p "$LOADER_DEST" "$LOADER_DEST.bak-$(date +%Y%m%d-%H%M%S)"
      say "kept the previous loader as $LOADER_DEST.bak-*"
      install_file 644 "$tree/skill-config/loader.sh" "$LOADER_DEST"
      say "updated loader"
    fi
  else
    install_file 644 "$tree/skill-config/loader.sh" "$LOADER_DEST"
    say "installed loader -> $LOADER_DEST"
  fi
else
  say "WARNING: this bundle contains no skill-config/loader.sh"
  say "         skills that resolve profiles through the shared loader will not work"
fi

# --- skills ------------------------------------------------------------------
mkdir -p "$DEST"
copied_links=0
for name in "${SELECTED[@]}"; do
  skill="$tree/skills/$name"
  # Copy directory contents into an explicit destination directory so GNU and
  # BSD/macOS `cp -R` produce the exact same ~/.agents/skills/<name>/ layout.
  rm -rf "${DEST:?}/$name"
  mkdir -p "$DEST/$name"
  cp -R "$skill/." "$DEST/$name/"
  chmod 755 "$DEST/$name/scripts/"*.sh "$DEST/$name/scripts/"*.py 2>/dev/null || true
  for lr in "${LINK_ROOTS[@]}"; do
    mkdir -p "$lr"
    if ! link_or_copy "$DEST/$name" "$lr/$name"; then
      copied_links=$((copied_links+1))
    fi
  done
  say "installed $name"
done
if [ "$copied_links" -gt 0 ]; then
  say "NOTE: $copied_links compatibility link(s) were copied instead of symlinked (no symlink support on this host); update via the canonical ~/.agents/skills copy."
fi

echo
echo "=== verify ==="
for name in "${SELECTED[@]}"; do
  printf '  %-28s canonical:%s claude:%s qwen:%s\n' "$name" \
    "$( [ -f "$DEST/$name/SKILL.md" ] && echo ok || echo MISSING )" \
    "$( [ -f "$HOME/.claude/skills/$name/SKILL.md" ] && echo ok || echo MISSING )" \
    "$( [ -f "$HOME/.qwen/skills/$name/SKILL.md" ] && echo ok || echo MISSING )"
done
printf '  %-28s %s\n' "shared loader" "$( [ -f "$LOADER_DEST" ] && echo ok || echo MISSING )"
echo
say "done. Each skill's own install.sh only checks for the loader; this script is what installs it."
