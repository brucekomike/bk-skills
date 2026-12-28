# install and update

bk-skills publishes one rolling release named `latest`. CI builds external skill sources from the
active `manifest.tsv`, includes native skills from `.agents/skills/`, records source commits,
checksums the artifact and updates the GitHub release. The bundle contains skill payloads and the
shared loader; external skill repositories remain their source of truth.

## install the latest release

Download and unpack the release manually, then run the bundled `install.sh`:

```bash
gh release download --repo brucekomike/bk-skills \
  --pattern '*.tar.gz' --pattern '*.tar.gz.sha256'
sha256sum -c bk-skills-latest.tar.gz.sha256
tar -xzf bk-skills-latest.tar.gz
bash bk-skills-latest/install.sh
```

Or, from a `bk-skills` checkout, let `install-bundle.sh` download, verify and install directly:

```bash
bash scripts/install-bundle.sh --latest
bash scripts/install-bundle.sh ./bk-skills-latest.tar.gz
```

Both entry points share the same script and support `--list` (list bundle skills without changing
anything) and `--only name1,name2` (install only specific skills plus the shared loader).

The installer places skills in `~/.agents/skills/`, creates compatibility links in
`~/.claude/skills/` and `~/.qwen/skills/`, and installs
`~/.config/skill-config/loader.sh`. It replaces same-named installed skill directories; preserve
local customizations elsewhere before updating.

## Windows

Run `install.sh` / `install-bundle.sh` from **Git Bash** (the bash shipped with Git for Windows),
not `cmd.exe` or PowerShell.

- If `python3` is missing or resolves to the Microsoft Store alias stub, use `python` or
  `py -3`. Skill scripts that launch Python (such as the `kore-deck` wrapper) probe
  `python3`, `python`, then `py -3` and only accept an interpreter that actually runs.
- Without Developer Mode, `ln -s` may be unavailable or silently copy instead of linking.
  The installer tries a real symlink, then falls back to copying the skill into
  `~/.claude/skills/` and `~/.qwen/skills/` and reports how many entries were copied.
  Treat `~/.agents/skills/<name>` as the canonical copy when updating.
- Activate a virtual environment with `.venv\Scripts\activate`.
- `.sha256` sidecars may contain CRLF line endings when authored on Windows; the
  installer normalizes them before `sha256sum -c` (or its `shasum`/`python` fallback).
- The verify commands below work unchanged in Git Bash.

## verify the layout

After installation, check that each skill has its own `SKILL.md` and that the shared loader exists:

```bash
find ~/.agents/skills -mindepth 2 -maxdepth 2 -name SKILL.md -print | sort
ls -l ~/.claude/skills ~/.qwen/skills
test -f ~/.config/skill-config/loader.sh && echo 'shared loader: ok'
```

## build the docs locally

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   |   macOS/Linux: source .venv/bin/activate
pip install -r docs/requirements.txt
make -C docs html SPHINXOPTS="-W --keep-going"
open docs/build/html/index.html
```

The documentation build is local/CI validation; this repository does not currently deploy the
HTML to GitHub Pages.
