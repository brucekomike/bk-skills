# install and update

bk-skills publishes one rolling release named `latest`. CI builds external skill sources from the
active `manifest.tsv`, includes native skills from `.agents/skills/`, records source commits,
checksums the artifact and updates the GitHub release. The bundle contains skill payloads and the
shared loader; external skill repositories remain their source of truth.

## install the latest release

With `gh` authenticated to GitHub:

```bash
gh release download --repo brucekomike/bk-skills \
  --pattern '*.tar.gz' --pattern '*.tar.gz.sha256'
sha256sum -c bk-skills-latest.tar.gz.sha256
bash scripts/install-bundle.sh ./bk-skills-latest.tar.gz
```

Or, from a bk-skills checkout, let the installer download and verify both assets:

```bash
bash scripts/install-bundle.sh --latest
```

The installer places skills in `~/.agents/skills/`, creates compatibility links in
`~/.claude/skills/` and `~/.qwen/skills/`, and installs
`~/.config/skill-config/loader.sh`. It replaces same-named installed skill directories; preserve
local customizations elsewhere before updating.

## verify the layout

After installation, check that each skill has its own `SKILL.md` and that the shared loader exists:

```bash
find ~/.agents/skills -mindepth 2 -maxdepth 2 -name SKILL.md -print | sort
ls -l ~/.claude/skills ~/.qwen/skills
test -f ~/.config/skill-config/loader.sh && echo 'shared loader: ok'
```

````{warning}
On macOS, verify the per-skill layout after running the current installer. A successful download
and checksum alone do not prove the copy landed correctly. For example:

```bash
test -f ~/.agents/skills/deck/SKILL.md
```
````

## build the docs locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r docs/requirements.txt
make -C docs html SPHINXOPTS="-W --keep-going"
open docs/build/html/index.html
```

The documentation build is local/CI validation; this repository does not currently deploy the
HTML to GitHub Pages.
