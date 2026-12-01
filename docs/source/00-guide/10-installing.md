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

## verify the layout

After installation, check that each skill has its own `SKILL.md` and that the shared loader exists:

```bash
find ~/.agents/skills -mindepth 2 -maxdepth 2 -name SKILL.md -print | sort
ls -l ~/.claude/skills ~/.qwen/skills
test -f ~/.config/skill-config/loader.sh && echo 'shared loader: ok'
```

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
