#!/usr/bin/env bash
# build-bundle.sh — assemble every skill in manifest.tsv into one release tarball.
#
# Runs identically locally and in CI; CI is a thin wrapper around this file so a
# release can never be built by a path that was not tested.
#
#   bash scripts/build-bundle.sh [--version vX.Y.Z] [--outdir DIR] [--keep]
#
# Output: <outdir>/bk-skills-<version>.tar.gz  plus .sha256, and it prints the
# staged tree layout. Nothing is uploaded here; that is the workflow's job.
#
# External skills are cloned fresh from their public repos. Native bk-skills
# skills live under .agents/skills/. The bundle contains copies of both; the
# resolved source commit is recorded in bundle-metadata.txt.
set -euo pipefail

# The script lives in scripts/, but everything it reads is at the repo root.
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"
MANIFEST="$ROOT/manifest.tsv"
LOADER="$ROOT/skill-config/loader.sh"
INSTALLER="$ROOT/scripts/install-bundle.sh"
VERSION="${BK_SKILLS_VERSION:-}"
OUTDIR="$ROOT/dist"
keep=0

while [ $# -gt 0 ]; do
  case "$1" in
    --version) VERSION="$2"; shift ;;
    --outdir)  OUTDIR="$2"; shift ;;
    --keep)    keep=1 ;;
    *) echo "build-bundle: unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

[ -f "$MANIFEST" ]  || { echo "build-bundle: no manifest at $MANIFEST" >&2; exit 1; }
[ -f "$LOADER" ]    || { echo "build-bundle: missing shared loader $LOADER" >&2; exit 1; }
[ -f "$INSTALLER" ] || { echo "build-bundle: missing bundle installer $INSTALLER" >&2; exit 1; }

if [ -z "$VERSION" ]; then
  # Rolling channel: the bundle is always "latest", rebuilt and re-uploaded on
  # demand. Traceability comes from bundle-metadata.txt (resolved commit per
  # skill, plus this repo's commit and the build time), not from a version number.
  VERSION="latest"
fi

STAGE="$(mktemp -d)"
trap '[ "$keep" = 1 ] || rm -rf "$STAGE"' EXIT
TREE="$STAGE/bk-skills-$VERSION"
mkdir -p "$TREE/skills" "$TREE/skill-config"

say() { printf 'build-bundle: %s\n' "$*"; }

# `install` and GNU find/tar extensions are not guaranteed on every host that
# runs Git Bash or a minimal shell; keep the portable fallbacks explicit.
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


# proxy.sh is this machine's per-command proxy prefix (see AGENTS.md); GitHub
# clones fail here without it. GitHub-hosted runners have no proxy.sh, so the
# same script works in both places by falling back to a direct call.
gitx() { if command -v proxy.sh >/dev/null 2>&1; then proxy.sh git "$@"; else git "$@"; fi; }

# Clone at a branch, tag, or commit. A bare SHA cannot use --branch, and
# --depth 1 --branch is the only cheap way to take a tag or branch, so the two
# cases are handled separately rather than hoping one command fits both.
fetch_one() { # fetch_one <url> <ref> <dest>
  local url="$1" ref="$2" dest="$3"
  if [[ "$ref" =~ ^[0-9a-fA-F]{40}$ ]]; then
    gitx -C "$dest" -c advice.detachedHead=false fetch --quiet origin "$ref"
    git -C "$dest" -c advice.detachedHead=false checkout --quiet FETCH_HEAD
  else
    gitx clone --quiet --depth 1 --branch "$ref" "$url" "$dest"
  fi
}

source_count=0
skill_count=0
: >"$TREE/bundle-metadata.txt"
while IFS=$'\t' read -r name url ref; do
  case "$name" in ''|\#*) continue ;; esac
  [ -n "$url" ] && [ -n "$ref" ] || { echo "build-bundle: malformed manifest line: $name" >&2; exit 1; }
  work="$STAGE/src/$name"
  mkdir -p "$work"
  if [[ "$ref" =~ ^[0-9a-fA-F]{40}$ ]]; then
    git -C "$work" init -q
    git -C "$work" remote add origin "$url"
  fi
  say "fetching $name ($ref)"
  fetch_one "$url" "$ref" "$work"

  sha="$(git -C "$work" rev-parse HEAD)"
  subject="$(git -C "$work" log -1 --format=%s)"

  # Payload: the skill directories, whatever they are named inside the repo.
  src="$work/.agents/skills"
  [ -d "$src" ] || { echo "build-bundle: $name has no .agents/skills directory" >&2; exit 1; }
  found=0
  for d in "$src"/*/; do
    [ -d "$d" ] || continue
    n="$(basename "$d")"
    [ ! -e "$TREE/skills/$n" ] || { echo "build-bundle: duplicate skill id: $n" >&2; exit 1; }
    mkdir -p "$TREE/skills/$n"
    # copy the CONTENTS, not the wrapper dir: the install layout is
    # ~/.agents/skills/<name>/SKILL.md
    cp -R "$d." "$TREE/skills/$n/"
    found=$((found+1))
    skill_count=$((skill_count+1))
  done
  [ "$found" -gt 0 ] || { echo "build-bundle: $name declares no skill under .agents/skills" >&2; exit 1; }

  _skill_names=()
  for _sd in "$src"/*/; do
    [ -d "$_sd" ] && _skill_names+=("$(basename "$_sd")")
  done
  {
    printf 'skill\t%s\n' "$name"
    printf 'url\t%s\n' "$url"
    printf 'ref\t%s\n' "$ref"
    printf 'commit\t%s\n' "$sha"
    printf 'subject\t%s\n' "$subject"
    printf 'skills\t%s\n' "${_skill_names[*]}"
    printf '\n'
  } >>"$TREE/bundle-metadata.txt"
  source_count=$((source_count+1))
done < "$MANIFEST"

# Native skills are owned by this repository and don't need a second source repo
# or a manifest URL. Their source commit is this repo's HEAD, recorded per skill.
LOCAL_SKILLS="$ROOT/.agents/skills"
if [ -d "$LOCAL_SKILLS" ]; then
  local_commit="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo not-a-checkout)"
  local_subject="$(git -C "$ROOT" log -1 --format=%s 2>/dev/null || echo not-a-checkout)"
  local_ref="$(git -C "$ROOT" symbolic-ref --quiet --short HEAD 2>/dev/null || echo detached)"
  for d in "$LOCAL_SKILLS"/*/; do
    [ -d "$d" ] || continue
    n="$(basename "$d")"
    [ -f "$d/SKILL.md" ] || { echo "build-bundle: native skill $n has no SKILL.md" >&2; exit 1; }
    [ ! -e "$TREE/skills/$n" ] || { echo "build-bundle: duplicate skill id: $n" >&2; exit 1; }
    mkdir -p "$TREE/skills/$n"
    cp -R "$d." "$TREE/skills/$n/"
    {
      printf 'skill\t%s\n' "$n"
      printf 'url\tin-tree:%s\n' "${d#"$ROOT"/}"
      printf 'ref\t%s\n' "$local_ref"
      printf 'commit\t%s\n' "$local_commit"
      printf 'subject\t%s\n' "$local_subject"
      printf 'skills\t%s\n' "$n"
      printf '\n'
    } >>"$TREE/bundle-metadata.txt"
    source_count=$((source_count+1))
    skill_count=$((skill_count+1))
    say "included native skill $n ($local_ref, ${local_commit:0:8})"
  done
fi

[ "$source_count" -gt 0 ] || { echo "build-bundle: no external or native skills selected" >&2; exit 1; }

sha256_write() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" > "$2"
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" > "$2"
  else
    echo "build-bundle: neither sha256sum nor shasum found" >&2
    return 1
  fi
}

# The shared helper the skills require. Ship it beside them, plus its checksum:
# install.sh only checks for existence, so a truncated file must be catchable.
cp -p "$LOADER" "$TREE/skill-config/loader.sh"
( cd "$TREE" && sha256_write skill-config/loader.sh skill-config/loader.sha256 )
# Ship the installer inside the bundle root so users who download and unpack
# the tarball manually can run `bash bk-skills-latest/install.sh` directly.
install_file 755 "$INSTALLER" "$TREE/install.sh"

{
  printf 'bundle\tbk-skills-%s\n' "$VERSION"
  printf 'built\t%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  printf 'sources_included\t%s\n' "$source_count"
  printf 'skills_included\t%s\n' "$skill_count"
  printf 'build_commit\t%s\n' "$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo not-a-checkout)"
  printf '\n'
} >>"$TREE/bundle-metadata.txt"

mkdir -p "$OUTDIR"
tarball="$OUTDIR/bk-skills-$VERSION.tar.gz"
# Metadata is also copied OUTSIDE the tarball so CI and users can check what a
# release actually contains without extracting it first.
cp "$TREE/bundle-metadata.txt" "$OUTDIR/bundle-metadata.txt"
# Deterministic ordering + no owner/mtime noise when GNU tar is available, so
# re-running the same input gives the same bytes and a mismatch can only mean
# a real change; fall back to standard tar (Windows bsdtar, BSD tar on macOS).
if command -v gtar >/dev/null 2>&1; then
  gtar --sort=name --owner=0 --group=0 --numeric-owner \
      --mtime="$(git -C "$ROOT" log -1 --format=%cI 2>/dev/null || echo '1970-01-01 00:00:00Z')" \
      -czf "$tarball" -C "$STAGE" "bk-skills-$VERSION"
elif tar --version 2>/dev/null | grep -q 'GNU tar'; then
  tar --sort=name --owner=0 --group=0 --numeric-owner \
      --mtime="$(git -C "$ROOT" log -1 --format=%cI 2>/dev/null || echo '1970-01-01 00:00:00Z')" \
      -czf "$tarball" -C "$STAGE" "bk-skills-$VERSION"
else
  tar -czf "$tarball" -C "$STAGE" "bk-skills-$VERSION"
fi
( cd "$OUTDIR" && sha256_write "$(basename "$tarball")" "$(basename "$tarball").sha256" )

say "built $tarball"
say "contents ($skill_count skills from $source_count sources):"
tar -tzf "$tarball" | sed -n '1,40p' | sed 's/^/  /'
printf '%s\n' "$tarball"
