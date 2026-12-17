"""
Tools: scripts you run from the Tools section, one tab each. No Dash here.

Adding a tool
-------------
1. A script in scripts/ that takes its inputs as command-line arguments and
   prints ``== finished ok`` or ``== finished failed`` as its last line
   (core.background reads that to know when it is done).
2. A Tool entry below. Its tab appears in Tools in list order.
3. An entry for the tab in help/tools.md (## <label>); tests/test_help.py
   fails without one.

A tool with ``page=None`` gets the standard tab: a form built from its
fields, a Run button and the live log. A tool that needs its own results
view (YouTube transcript: copy, download, a saved list) names a module in
pages/ with a ``render()``. A tool quick enough to run inside the page
(Portfolio brief) has a page and no script.

Field kinds and how they reach the script
-----------------------------------------
    text / number / choice   --name value     (skipped when empty)
    flag                     --name           (only when ticked)
    lines                    one value per line or space; positional=True
                             passes them as plain arguments, otherwise each
                             as --name value
Underscores in a name become dashes in the flag: keep_days -> --keep-days.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KINDS = ("text", "number", "choice", "flag", "lines")


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    kind: str = "text"
    default: object = None
    options: tuple = ()
    positional: bool = False
    hint: str = ""


@dataclass(frozen=True)
class Tool:
    id: str                       # also the background job / log name
    label: str                    # the tab label
    summary: str                  # one line under the title
    script: str | None            # path from the repo root; None for a
                                  # tool whose page does its own work
    fields: tuple = field(default_factory=tuple)
    page: str | None = None       # module in pages/ with its own render()


TOOLS: list[Tool] = [
    Tool(
        id="portfolio_brief",
        label="Portfolio brief",
        summary="Your portfolio as compact text, ready to paste into "
                "Claude.",
        script=None,
        page="tools_brief",
    ),
    Tool(
        id="youtube_transcript",
        label="YouTube transcript",
        summary="Fetch the spoken text of YouTube videos, ready to paste "
                "into Claude.",
        script="scripts/youtube_transcript.py",
        fields=(
            Field("links", "YouTube links", "lines", positional=True),
            Field("languages", "Languages", "text", "en, tr"),
        ),
        page="tools_youtube",
    ),
    Tool(
        id="pdf_to_text",
        label="PDF to text",
        summary="Turn PDFs - factsheets, reports - into text for Claude, "
                "tables kept as tables.",
        script="scripts/pdf_to_text.py",
        fields=(
            Field("items", "PDFs", "lines", positional=True),
            Field("pages", "Pages", "text", hint="e.g. 1-3, 7"),
        ),
        page="tools_pdf",
    ),
]


def labels() -> list[str]:
    return [t.label for t in TOOLS]


def by_id(tool_id: str | None) -> Tool | None:
    return next((t for t in TOOLS if t.id == tool_id), None)


def by_label(label: str | None) -> Tool | None:
    return next((t for t in TOOLS if t.label == label), None)


def argv(tool: Tool, values: dict) -> list[str]:
    """The script and its arguments for ``core.background.start``, from the
    form's values (missing names take the field's default)."""
    args = [tool.script]
    for f in tool.fields:
        v = values.get(f.name, f.default)
        flag = "--" + f.name.replace("_", "-")
        if f.kind == "flag":
            if v:                              # True, or a ticked Checklist
                args.append(flag)
            continue
        if v is None or str(v).strip() == "":
            continue
        if f.kind == "lines":
            items = [x for x in re.split(r"[\s,]+", str(v)) if x]
        else:
            items = [str(v).strip()]
        if f.positional:
            args += items
        else:
            for item in items:
                args += [flag, item]
    return args


def problems() -> list[str]:
    """What is wrong with the list: repeated ids or labels, a missing script
    or page module, an unknown field kind. The test suite calls this."""
    out = []
    for attr in ("id", "label"):
        seen = [getattr(t, attr) for t in TOOLS]
        out += [f"repeated {attr}: {v}" for v in sorted(set(seen))
                if seen.count(v) > 1]
    for t in TOOLS:
        if t.script is None and t.page is None:
            out.append(f"{t.id}: needs a script or a page")
        if t.script and not (ROOT / t.script).exists():
            out.append(f"{t.id}: script not found: {t.script}")
        if t.page and not (ROOT / "pages" / f"{t.page}.py").exists():
            out.append(f"{t.id}: page not found: pages/{t.page}.py")
        for f in t.fields:
            if f.kind not in KINDS:
                out.append(f"{t.id}.{f.name}: unknown kind {f.kind}")
            if f.kind == "choice" and not f.options:
                out.append(f"{t.id}.{f.name}: choice with no options")
    return out
