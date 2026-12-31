"""Read only the indexed, bundled pages of SLICER_MANUAL, even in Computer Use."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import hashlib
import os
from pathlib import Path
import re
from typing import Literal

from backend.image_observations import declared_image_input, image_capable, live_frame
from backend.project_paths import PROJECT_ROOT
from backend.request_controls import vision_enabled

MANUAL_GUIDE = """
For unfamiliar Slicer workflows, use slicer_case by task or textbook section (SLICER_CASES).
Use slicer_manual for a module, effect or alternatives. Skip lookup for known steps. Prefer
available native tools and batch deterministic steps within their contracts. Use visual
interaction for spatial decisions and required checks. Reference figures are examples only,
never live views. A documented operation may be unavailable in the current mode.
"""

_ROOT = PROJECT_ROOT / "protocols" / "SLICER_MANUAL"
_MODULE = re.compile(r"^- \[([a-zA-Z][a-zA-Z0-9_]*)\]\(code_templates/modules/\1\.md\)")
_MATCH = re.compile(r"<!-- match: (.*?) -->\n*")
_FIGURES = {
    "islands": "ceed36b1d39b55bea984c78e3f4a4a7a82f5d5e07c4abfd940640aae514f03b5",
    "scissors": "929f7be3fe6f275ff9ea93eaef2d1bd96b804b987cd1e947769622996e8c1ae4",
    "threshold": "a9dae7185c71040c8570db74b53ff1c5eeab82f5b117079af777b8e22ce57e65",
    "tools": "30b5f351ddef3e626500ee83175c7a123cce2542d87f92fdb3d59c1d8aa72551",
}


def _resource(relative: str) -> Path:
    path = _ROOT / relative
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("Invalid manual resource")
    return path


def _key(value: str) -> str:
    return re.sub(r"[\s_-]+", "", value).casefold()


@dataclass(frozen=True)
class _Page:
    module: str
    section: str
    label: str
    names: tuple[str, ...]
    terms: frozenset[str]
    body: str

    @property
    def identifier(self):
        return self.module + (f" / {self.section}" if self.section else "")

    @property
    def title(self):
        return self.identifier if not self.label else f"{self.identifier} · {self.label}"


@lru_cache(maxsize=1)
def _index():
    # The Protocol's own Markdown links are the catalogue. No caller-supplied paths.
    groups, pages, group = {}, [], ""
    main = _resource("PROTOCOL.md").read_text(encoding="utf-8")
    for line in main.splitlines():
        if line.startswith("### "):
            group = line[4:]
        match = _MODULE.match(line)
        if not match:
            continue
        module = match[1]
        groups.setdefault(group, []).append(module)
        markdown = _resource(f"code_templates/modules/{module}.md").read_text(
            encoding="utf-8"
        )
        for number, part in enumerate(markdown.split("\n---\n")[0].split("\n## ")):
            title, _, content = part.lstrip("# ").partition("\n")
            left, right = title.split(" · ", 1)
            section = left if number else ""
            names = tuple(_key(s) for s in (left, right, section or module))
            aliases = _MATCH.search(content)
            terms = {_key(v) for v in aliases[1].split()} if aliases else set()
            body = _MATCH.sub("", content).strip()
            terms.update(
                _key(v) for v in re.findall(r"`([A-Za-z][A-Za-z0-9_]+)`", body)
            )
            pages.append(
                _Page(
                    module,
                    section,
                    right if number else left,
                    names,
                    frozenset(terms),
                    body,
                )
            )
    if not pages or "" in groups:
        raise ValueError("Empty manual")
    # Extension guides opt in to task search without becoming factory modules.
    for collection in _COLLECTIONS:
        for heading, _, content in _collection_sections(collection):
            aliases = _MATCH.search(content)
            if not aliases:
                continue
            terms = frozenset(_key(term) for term in aliases[1].split())
            pages.append(
                _Page(collection, heading, "", (_key(heading),), terms, _MATCH.sub("", content).strip())
            )
    return "\n".join(
        f"{group} · {', '.join(ids)}" for group, ids in groups.items()
    ), pages


def _score(page: _Page, query: str, words: set[str]) -> int:
    if query in page.names:
        return 1000
    if query in page.terms:
        return 500
    # Prefer the most specific phrase. Short fragments of English IDs like
    # Data in SampleData should not outrank the requested module.
    matches = []
    for term in (*page.names, *page.terms):
        if term in words or (term in query and (not term.isascii() or len(term) > 4)):
            matches.append(len(term))
        elif len(query) >= 2 and query in term:
            matches.append(1)
    return 10 * max(matches, default=0) + min(len(matches), 5)


def _show(page: _Page) -> str:
    return f"## {page.title}\n\n{page.body}"


_COLLECTIONS = ("diffusion", "tractography")


@lru_cache(maxsize=len(_COLLECTIONS))
def _collection_sections(collection: str):
    source = _resource(f"code_templates/modules/{collection}.md").read_text(encoding="utf-8")
    return [part.partition("\n") for part in source.split("\n## ")[1:]]


def _supplement(module: str, section: str) -> str | None:
    # Some case routes reference a collection rather than a factory module.
    # Match known aliases before reading a fixed resource, never a supplied path.
    for collection in _COLLECTIONS:
        aliases = {f"{prefix}{collection}{suffix}" for prefix in ("", "modules/", "code_templates/modules/")
                   for suffix in ("", ".md")}
        in_collection = module.casefold() in aliases
        if not in_collection and (section or not module or "/" in module):
            continue
        parts = _collection_sections(collection)
        for heading, _, body in parts:
            if _key(heading) == _key(section if in_collection else module):
                return f"## {collection} / {heading}\n\n{_MATCH.sub('', body).strip()}"
        if in_collection:
            index = ", ".join(heading for heading, _, _ in parts)
            if section:
                return "[error] Choose a section from " + index
            return f"## {collection} · Extension reference\n\nUse section to read one entry: {index}"
    return None


def _ranked(query: str, pages: list[_Page]):
    words = set(re.findall(r"[a-z0-9]+", query.casefold()))
    key = _key(query)
    scores = [(p, _score(p, key, words)) for p in pages] if key else []
    return sorted(scores, key=lambda entry: entry[1], reverse=True)


def extension_reference(query: str) -> str:
    """Offer a unique extension guide when the case book has no match."""
    try:
        ranked = _ranked(query, _index()[1])
    except (OSError, ValueError):
        return ""
    if not ranked or not ranked[0][1] or ranked[0][0].module not in _COLLECTIONS:
        return ""
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return ""
    return _show(ranked[0][0])


def _lookup(query: str, module: str, section: str) -> str:
    overview, pages = _index()
    if query:
        ranked = _ranked(query, pages)
        if not ranked:
            return overview
        hits = [p for p, score in ranked[:5] if score]
        if not hits:
            return "未命中。请按目标或下列模块名查询。\n" + overview
        lines = [f"- {p.title}" for p in hits]
        if len(hits) > 1 and ranked[0][1] == ranked[1][1]:
            return "可选操作，先区分目标和输出。\n" + "\n".join(lines)
        return "\n".join(lines) + "\n\n" + _show(hits[0])
    if not module and not section:
        return overview
    if module and "," not in module and "，" not in module:
        extra = _supplement(module, section)
        if extra is not None:
            return extra
    requested = [_key(s) for s in re.split("[,，]", module or "SegmentEditor")]
    if len(requested) > 3 or (section and len(requested) != 1):
        return "[error] Choose one to three modules, or one module with a section."
    selected = []
    for name in requested:
        top = next((p for p in pages if not p.section and name in p.names), None)
        if not top:
            return "[error] Unknown module. Use query to search the built-in manual."
        if section:
            key = _key(section)
            candidates = [p for p in pages if p.module == top.module and p.section]
            matched = [p for p in candidates if key in p.names]
            if not matched:
                matched = [p for p in candidates if key in p.terms]
            if len(matched) != 1:
                return "[error] Specify a section by name. " + ", ".join(
                    p.section for p in candidates
                )
            top = matched[0]
        if top not in selected:
            selected.append(top)
    return "\n\n".join(map(_show, selected))


def _figure(name: str):
    if name not in _FIGURES:
        return "[error] Unknown manual figure."
    if not vision_enabled() or not image_capable(
        os.getenv("LLM_MODEL", ""),
        os.getenv("LLM_BASE_URL", ""),
        declared_image_input(),
    ):
        return "[error] Manual figures require enabled image input. Use the text section instead."
    data = _resource(f"code_templates/figures/{name}.png").read_bytes()
    if hashlib.sha256(data).hexdigest() != _FIGURES[name]:
        return "[error] Manual figure integrity check failed."
    return live_frame(
        data,
        {
            "view": "manual-reference",
            "figure": name,
            "source": "SLICER_MANUAL (synthetic, not a scene)",
            "width": int.from_bytes(data[16:20], "big"),
            "height": int.from_bytes(data[20:24], "big"),
        },
    )


def slicer_manual(
    query: str = "",
    module: str = "",
    section: str = "",
    figure: Literal["tools", "islands", "scissors", "threshold"] | None = None,
):
    """Read SLICER_MANUAL without accessing the scene. No args lists built-in modules.
    Search by task (Chinese or English), OR read up to 3 comma-separated module IDs.
    For one SegmentEditor effect use section, e.g. Islands. Text only unless figure
    alone requests a synthetic illustration. Never use it to target a live action."""
    query, module, section = query.strip(), module.strip(), section.strip()
    if (figure is not None and (query or module or section)) or (
        query and (module or section)
    ):
        return "[error] Choose query, module/section, or figure separately."
    if max(map(len, (query, module, section))) > 256:
        return "[error] Use a short task or module name."
    try:
        if figure is not None:
            return _figure(figure)
        body = _lookup(query, module, section)
        if body.startswith("[error]"):
            return body
        return "SLICER_MANUAL · 5.12.3 · 参考资料，执行以当前工具为准\n" + body
    except (OSError, ValueError):
        return (
            "[error] Bundled manual unavailable. Check the SLICER_MANUAL installation."
        )
