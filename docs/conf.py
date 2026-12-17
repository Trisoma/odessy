# SPDX-FileCopyrightText: Copyright (c) 2026 Odessy contributors
# SPDX-License-Identifier: Apache-2.0

# Configuration file for the Sphinx documentation builder.
# Modeled on the structure of NVIDIA Warp's documentation.

import os
import sys
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from docutils import nodes
from docutils.parsers.rst import Directive
from sphinx import addnodes

DOCS = Path(__file__).resolve().parent
ROOT = DOCS.parent
sys.path.insert(0, str(ROOT / "src"))

project = "Odessy"
author = "Odessy contributors"

try:
    from odessy import __version__ as version
except ImportError:
    version = os.environ.get("DOC_VERSION", "dev")

release = version

# -- General configuration ---------------------------------------------------

extensions = [
    "myst_parser",  # Parse Markdown (.md and .mdx) sources.
    "sphinxcontrib.mermaid",
    "sphinx.ext.autosectionlabel",  # Auto-anchor section headings for cross-refs.
    "sphinx.ext.githubpages",  # Emit a .nojekyll file for GitHub Pages.
]

myst_enable_extensions = [
    "colon_fence",  # ````````-style fenced blocks.
    "deflist",
    "tasklist",
]
myst_fence_as_directive = ["mermaid"]
mermaid_version = "12.3.0"
myst_heading_anchors = 3
# Frontmatter `title:` keys are promoted to the document H1 heading. Several
# existing .mdx files carry their title only in frontmatter, not as a leading
# `#` heading; this keeps those pages correctly titled in the toctree and
# silences the "headings start at H2" warnings.
myst_title_to_header = True

source_suffix = {
    ".rst": "restructuredtext",
    ".md": "markdown",
    ".mdx": "markdown",
}

exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]

master_doc = "index"

# -- Options for HTML output -------------------------------------------------

html_theme = "furo"
html_title = f"Odessy {version}"

html_static_path = ["_static"]
html_css_files = ["custom.css"]

html_theme_options = {
    "sidebar_hide_name": False,
}

html_show_sphinx = False

# Set the canonical URL when building for GitHub Pages.
html_baseurl = os.environ.get("ODESSY_DOCS_BASEURL", "")

# -- sphinx.ext.autosectionlabel --------------------------------------------

autosectionlabel_prefix_document = True


def link_to_repository(app, doctree):
    """Send links to source files and directories to GitHub."""
    source = Path(app.env.doc2path(app.env.docname)).parent
    for link in list(doctree.findall(lambda node: isinstance(
        node, (addnodes.pending_xref, addnodes.download_reference)
    ))):
        if link.get("reftype") != "myst":
            continue
        target = urlsplit(link["reftarget"])
        raw_path = link["reftarget"] if link.get("refdomain") == "doc" else unquote(target.path)
        if not raw_path:
            continue
        candidate = (source / raw_path).resolve()
        if link.get("refdomain") == "doc" and not candidate.exists():
            # MyST strips the source suffix from links to Markdown documents.
            candidate = candidate.with_name(candidate.name + ".md")
        if candidate.is_relative_to(DOCS) or not candidate.is_relative_to(ROOT) or not candidate.exists():
            continue
        route = "tree" if candidate.is_dir() else "blob"
        path = quote(candidate.relative_to(ROOT).as_posix())
        fragment = link.get("reftargetid") or target.fragment
        url = f"https://github.com/Trisoma/odessy/{route}/develop/{path}"
        if fragment:
            url += "#" + quote(fragment, safe="%")
        reference = nodes.reference("", "", refuri=url)
        reference.extend(link.children)
        link.replace_self(reference)


def registry_table(headers, widths, rows, *, literal_columns):
    group = nodes.tgroup(cols=len(headers))
    for width in widths:
        group += nodes.colspec(colwidth=width)
    for heading, data in ((True, [headers]), (False, rows)):
        section = nodes.thead() if heading else nodes.tbody()
        group += section
        for fields in data:
            row = nodes.row()
            section += row
            for index, value in enumerate(fields):
                text = nodes.Text(value) if heading or index not in literal_columns else nodes.literal(value, value)
                row += nodes.entry("", nodes.paragraph("", "", text))
    return nodes.table("", group)


class CloudProviderTable(Directive):
    def run(self):
        from odessy import model_providers

        self.state.document.settings.env.note_dependency(model_providers.__file__)
        rows = (
            (preset.name, preset.protocol, preset.api_key_env, preset.default_model or "(none)")
            for preset in model_providers.CLOUD_PROVIDERS.values()
        )
        return [registry_table(
            ("Backend", "Protocol", "API key variable", "Default model"), (15, 15, 35, 35),
            rows, literal_columns={0, 1, 2, 3},
        )]


class HookPresetTable(Directive):
    required_arguments = 1

    def run(self):
        from odessy.runtime import hook_rules

        self.state.document.settings.env.note_dependency(hook_rules.__file__)
        preset = self.arguments[0]
        if preset not in hook_rules.PRESETS:
            raise self.error(f"Unknown hook preset: {preset}")
        rows = (
            (rule.name, rule.decision, rule.reason)
            for rule, _ in hook_rules.parse_rules(Path(hook_rules.__file__), {"presets": [preset]})
        )
        return [registry_table(("Rule", "Decision", "Reason"), (30, 15, 55), rows, literal_columns={0, 1})]


class InteractionTimingTable(Directive):
    def run(self):
        from odessy.config import interaction_timing

        self.state.document.settings.env.note_dependency(interaction_timing.__file__)
        rows = []
        for item in (*interaction_timing.INTERACTION_TIMINGS, interaction_timing.VOICE_SETTLING):
            default = f"{item.default} {item.unit}".strip()
            comparison = "greater than" if item.exclusive_minimum else "at least"
            bounds = f"{comparison} {item.minimum}, at most {item.maximum}"
            if item.kind == "int":
                bounds = "integer " + bounds
            rows.append((item.name, default, bounds, item.summary.capitalize() + "."))
        return [registry_table(
            ("Variable", "Default", "Accepted values", "Purpose"), (41, 13, 23, 23),
            rows, literal_columns={0},
        )]


class AutoRoutingTable(Directive):
    def run(self):
        from odessy import model_providers, models
        from odessy.config import schema
        from odessy.models import routed_model

        env = self.state.document.settings.env
        for source in (model_providers, models, schema, routed_model):
            env.note_dependency(source.__file__)
        defaults = routed_model.RoutingConfig.from_env({})
        values = {
            "ODESSY_AUTO_FAST_MODEL": defaults.fast_model,
            "ODESSY_AUTO_CAPABLE_BACKEND": defaults.capable_backend,
            "ODESSY_AUTO_CAPABLE_MODEL": defaults.capable_model,
            "ODESSY_AUTO_CLOUD_FALLBACK": "on" if defaults.cloud_fallback else "off",
            "ODESSY_AUTO_CLOUD_BACKEND": defaults.cloud_backend or "Unset",
        }
        rows = []
        for name, default in values.items():
            setting = schema.setting(name)
            choices = tuple(model_providers.CLOUD_PROVIDERS) if setting.kind == "cloud_backend" else setting.choices
            rows.append((name, default, ", ".join(choices) or "Model name"))
        return [registry_table(
            ("Variable", "Default", "Accepted values"), (46, 24, 30), rows, literal_columns={0, 1},
        )]


def setup(app):
    app.add_directive("auto-routing-table", AutoRoutingTable)
    app.add_directive("interaction-timing-table", InteractionTimingTable)
    app.add_directive("cloud-provider-table", CloudProviderTable)
    app.add_directive("hook-preset-table", HookPresetTable)
    app.connect("doctree-read", link_to_repository)
