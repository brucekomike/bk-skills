<!-- start elevator-pitch -->
# bk-skills

Portable Agent Skills, a shared workspace-config loader, and one checksum-verified bundle. Read
the [skill docs](https://github.com/brucekomike/bk-skills#documentation) for install, configuration,
and each skill's safety rules.
<!-- end elevator-pitch -->

Builds and ships **one bundle containing every agent skill**, plus the shared
config loader that those skills depend on.

This repo owns the shared loader and bundle packaging, plus one native skill:

- `skill-config/loader.sh` — the single shared helper (canonical copy).
- Packaging: CI clones external skills listed in `manifest.tsv` and assembles one release artifact.
- `config-strap` — the native workspace-config setup skill under `.agents/skills/`.

External skills keep their own repositories and remain the source of truth for their code.
`manifest.tsv` lists those sources; native skills under `.agents/skills/` are bundled from this
repository commit.

## Install everything at once

From an extracted release tarball (`tar -xzf bk-skills-latest.tar.gz`):

```bash
bash bk-skills-latest/install.sh               # installs loader + all bundled skills
bash bk-skills-latest/install.sh --list        # inspect skills without installing
bash bk-skills-latest/install.sh --only deck   # install only selected skill(s) + loader
```

Or from a `bk-skills` checkout:

```bash
bash scripts/install-bundle.sh --latest                         # download, verify, install
bash scripts/install-bundle.sh dist/bk-skills-latest.tar.gz     # install a local build
```

### Windows

Run the shell commands from **Git Bash** (the MSYS2 bash that ships with Git for
Windows), not `cmd.exe` or PowerShell. Notes for this environment:

- Use `python` (or `py -3`) if `python3` is missing or points at the Microsoft
  Store alias stub; the `kore-deck` wrapper probes working interpreters itself.
- `ln -s` may be unavailable or silently copy without Developer Mode. The
  installer detects this and falls back to copying the skill into
  `~/.claude/skills/` and `~/.qwen/skills/`, and says how many compatibility
  entries were copied. Update via the canonical `~/.agents/skills/<name>` copy.
- Activate a venv with `.venv\Scripts\activate` instead of
  `source .venv/bin/activate`.
- CRLF line endings in a Windows-authored `.sha256` sidecar are tolerated; the
  installer normalizes them before verification.

## Documentation

The Furo/Sphinx documentation lives in `docs/` and covers installation, shared workspace config,
and the behavior and safety boundaries of each skill. Build it locally with:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   |   macOS/Linux: source .venv/bin/activate
pip install -r docs/requirements.txt
make -C docs html SPHINXOPTS="-W --keep-going"
```

Open `docs/build/html/index.html` after a successful build.

Or grab and unpack the newest published bundle manually:

```bash
gh release download --repo brucekomike/bk-skills --pattern '*.tar.gz' --pattern '*.tar.gz.sha256'
sha256sum -c bk-skills-latest.tar.gz.sha256
tar -xzf bk-skills-latest.tar.gz
bash bk-skills-latest/install.sh
```

That places skills in `~/.agents/skills/` (canonical), links them into
`~/.claude/skills` and `~/.qwen/skills` for compatibility, and installs the
shared loader to `~/.config/skill-config/loader.sh` after verifying it against
the checksum shipped inside the bundle.

## The shared loader

Skills that resolve a workspace config (`mission-kickoff`, and the API skills
once they are rewired) source `~/.config/skill-config/loader.sh`. It owns:

- finding `<workspace-root>/.config/.<skill>.sh` by walking up from `$PWD`,
  so a workspace selects itself by being the directory you are in;
- turning one array per site into the scalar variables the scripts read:

```bash
DECK_MAIN=("https://cloud.example" "<username>" "<app-password>")
DECK_ALT=("https://nextcloud.example" "<username>" "<app-password>" "http://127.0.0.1:7897")
#   slot 0 url · 1 username · 2 secret · 3 proxy (optional)
```

  An absent slot or the literal `nil` means **off / not set**, so a proxy-less
  site is three entries, not a trailing empty string.
- the legacy flat form (`DECK_SITE_<NAME>_URL/USER/TOKEN`) still loads, so
  existing configs keep working untouched.

Return codes: `0` ok, `1` unknown site (it names the sites that do exist),
`2` invalid site name, `3` unknown prefix or missing argument. Callers run
under `set -euo pipefail`, so every call must be `skillconf_apply … || die`.

A skill's own `install.sh` only **checks** for the loader. If it is missing it
prints how to get it and exits — it never downloads anything by itself:

```
install.sh: shared loader not found at ~/.config/skill-config/loader.sh
            install a bk-skills bundle to get it:
              gh release download --repo brucekomike/bk-skills --pattern '*.tar.gz'
              bash scripts/install-bundle.sh ./bk-skills-*.tar.gz
```

## Rolling release — no versioning

There is one release, `latest`, and it is rebuilt and re-uploaded on every push to
`main` (or a manual workflow run). Nothing to bump, no tag to cut:

```bash
git push origin main                  # CI rebuilds and re-uploads the bundle
gh workflow run bundle-skills         # or rebuild on demand, without a commit
```

The release carries the tarball, its `.sha256`, and `bundle-metadata.txt` recording
the **resolved commit of every skill**, this repo's commit and the build time.
Because the manifest tracks branches, that metadata — not a version number — is
what makes a given bundle reproducible after the fact.

The tag is never moved and the release is never deleted: assets are replaced with
`--clobber`, so a download already in flight cannot 404 and nothing needs a
force-push.

Pull requests and the nightly cron build and verify without publishing, so a broken
skill repo surfaces in CI rather than at someone's install.

## What is bundled

| Skill | Repo | Status |
| --- | --- | --- |
| deck-skill | [brucekomike/deck-skill](https://github.com/brucekomike/deck-skill) | bundled |
| mw-skills | [brucekomike/mw-skills](https://github.com/brucekomike/mw-skills) | bundled |
| mission-kickoff-skill | [brucekomike/mission-kickoff-skill](https://github.com/brucekomike/mission-kickoff-skill) | bundled |
| git-policy-skill | [brucekomike/git-policy-skill](https://github.com/brucekomike/git-policy-skill) | bundled |
| repo-sanitize-skill | [brucekomike/repo-sanitize-skill](https://github.com/brucekomike/repo-sanitize-skill) | bundled |
| workspace-clean-skill | [brucekomike/workspace-clean-skill](https://github.com/brucekomike/workspace-clean-skill) | bundled |
| memory-offload-skill | [brucekomike/memory-offload-skill](https://github.com/brucekomike/memory-offload-skill) | bundled |
| workspace-qa-skill | [brucekomike/workspace-qa-skill](https://github.com/brucekomike/workspace-qa-skill) | bundled |
| config-strap | in-tree `.agents/skills/config-strap` | native; auto-included by builder |
| spec-init | in-tree `.agents/skills/spec-init` | native; auto-included by builder |
| collective-skill | [brucekomike/collective-skill](https://github.com/brucekomike/collective-skill) | bundled |

## Layout

```
manifest.tsv                     who gets bundled, and from what ref
skill-config/loader.sh           the shared helper (canonical copy)
.agents/skills/config-strap/     native workspace-config skill, included on the next bundle build
scripts/build-bundle.sh          clones + assembles + checksums  (local == CI)
scripts/install-bundle.sh        unpack, place, link, verify
docs/                             Furo/Sphinx guide and skill reference
.github/workflows/docs.yml       strict docs build on relevant pushes and PRs
.github/workflows/bundle.yml     build on push/PR/nightly, re-upload on push to main
```

## Building locally

```bash
bash scripts/build-bundle.sh          # defaults to the rolling "latest"
```

On a machine where GitHub needs a proxy, the script prefixes its own git
commands with `proxy.sh` automatically; on runners it calls git directly.
Output lands in `dist/`, which is gitignored.
