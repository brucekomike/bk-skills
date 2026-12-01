"""Sphinx configuration for bk-skills documentation."""

project = "bk-skills"
copyright = "2026, brucekomike"
author = "brucekomike"
release = "rolling"
language = "en"

extensions = [
    "myst_parser",
    "sphinx.ext.githubpages",
    "sphinx_copybutton",
    "sphinx_design",
    "sphinx_inline_tabs",
    "sphinxext.opengraph",
]

myst_enable_extensions = [
    "amsmath",
    "colon_fence",
    "deflist",
    "dollarmath",
    "fieldlist",
    "html_admonition",
    "html_image",
    "linkify",
    "replacements",
    "smartquotes",
    "strikethrough",
    "substitution",
    "tasklist",
]

source_suffix = {".rst": "restructuredtext", ".md": "markdown"}
templates_path = ["_templates"]
exclude_patterns = ["_build", "build", "Thumbs.db", ".DS_Store", "._*"]

html_theme = "furo"
html_title = "bk-skills"
html_last_updated_fmt = ""
html_static_path = ["_static"]
html_css_files = ["footer.css"]
html_theme_options = {
    "source_repository": "https://github.com/brucekomike/bk-skills",
    "source_branch": "main",
    "source_directory": "docs/source/",
    "navigation_with_keys": True,
}
highlight_language = "bash"
ogp_site_url = "https://github.com/brucekomike/bk-skills"
ogp_site_name = "bk-skills"
ogp_use_first_image = True
