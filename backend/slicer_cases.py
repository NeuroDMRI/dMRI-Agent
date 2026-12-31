"""Local lookup of reviewed SLICER_CASES pages and original book illustrations."""

from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re

from backend.image_observations import case_figure, declared_image_input, image_capable
from backend.project_paths import PROJECT_ROOT
from backend.request_controls import vision_enabled
from backend.slicer_manual import extension_reference

_ROOT = PROJECT_ROOT / "protocols" / "SLICER_CASES" / "code_templates"
_ROUTES = {"ct-pair": "颅骨和血肿", "dti": "扩散处理流程", "align": "配准方法选择"}
_SUBHEAD = re.compile(r"^## ([1-4]\.\d\.\d) ", re.M)
_FIGURE = re.compile(r"[1-4]-\d-\d{1,3}")
_HEADER = "SLICER_CASES · 教材参考，示例参数须核实。执行限当前工具和权限。\n"


def _resource(name: str) -> Path:
    path = _ROOT / name
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("Invalid case resource")
    return path


@lru_cache(maxsize=1)
def _catalog():
    return json.loads(_resource("source-map.json").read_text(encoding="utf-8"))


def _index() -> str:
    return "\n".join(
        [f"{key} · {row['title']}" for key, row in _catalog()["cases"].items()]
        + [f"{key} · {title}" for key, title in _ROUTES.items()]
    )


def _read(key: str) -> str:
    if key in _ROUTES:
        return _resource(f"routes/{key}.md").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[1-4]\.\d(?:\.\d)?", key):
        raise ValueError("Unknown case")
    section = key[:3]
    entry = _catalog()["cases"].get(section)
    if not entry:
        raise ValueError("Unknown case")
    if key == "1.1":
        return "# 1.1　按需选择小节\n" + "\n".join(
            row["title"] for row in entry["subsections"]
        )
    md = _resource(f"cases/{section}.md").read_text(encoding="utf-8")
    content, checks = md.split("\n## 复核与停止条件\n")
    if key == section:
        return md.strip()
    for part in re.split(r"(?=^## )", content, flags=re.M):
        heading = _SUBHEAD.match(part)
        if heading and heading[1] == key:
            return (
                content.splitlines()[0]
                + "\n\n"
                + part.strip()
                + "\n\n## 复核与停止条件\n"
                + checks.split("**关联案例**")[0].strip()
            )
    raise ValueError("Unknown subsection")


def _normalize(value: str) -> str:
    return re.sub(r"[\s_\-，。？！、]+", "", value.casefold())


def _search(query: str) -> str:
    if query in _ROUTES or re.fullmatch(r"[1-4]\.\d(?:\.\d)?", query):
        return _read(query)
    q = _normalize(query)
    if not q:
        return _index()
    if re.search("颅骨|头骨|skull", q) and re.search("血肿|脑出血|hematoma", q):
        return _read("ct-pair")
    if re.search("dwi|扩散序列|弥散序列", q) and re.search(
        "胼胝体|全脑|流线|纤维|到fa", q
    ):
        return _read("dti")
    if q in ("配准", "图像配准", "配准怎么选", "对齐", "registration"):
        return _read("align")
    hits = []
    for key, row in _catalog()["cases"].items():
        terms = [row["title"], row["original"].split(" ", 1)[-1], *row["keywords"]]
        if key.startswith("1."):
            terms.extend(item["title"].split(" ", 1)[-1] for item in row["subsections"])
        tokens = {_normalize(term) for term in terms}
        score = max((len(t) for t in tokens if t and t in q), default=0)
        if q in tokens:
            score += 100
        if not score and len(q) >= 2 and any(q in t for t in tokens):
            score = 1
        if score:
            hits.append((score, key, row))
    hits.sort(key=lambda item: -item[0])
    if not hits:
        guide = extension_reference(query)
        if guide:
            return "教材中未找到对应案例。以下内容来自 SLICER_MANUAL 扩展手册。\n" + guide
        return "未命中，按节号选择。\n" + _index()
    if len(hits) > 1 and hits[0][0] == hits[1][0]:
        return "先按目标选择节号。\n" + "\n".join(
            f"{key} · {row['title']}" for _, key, row in hits[:5]
        )
    _, best, entry = hits[0]
    if best == "1.1":
        for subsection in entry["subsections"]:
            number, name = subsection["title"].split(" ", 1)
            terms = (name, *subsection.get("keywords", []))
            if any(_normalize(t) in q for t in terms):
                return _read(number)
    return _read(best)


def _illustration(number: str):
    if not _FIGURE.fullmatch(number):
        return "[error] Use a book figure number only, e.g. 2-4-16."
    record = _catalog()["figures"].get(number)
    if not record or record["ext"] not in (".png", ".jpeg"):
        return "[error] Figure not included. Use the corresponding case text."
    if not vision_enabled() or not image_capable(
        os.getenv("LLM_MODEL", ""),
        os.getenv("LLM_BASE_URL", ""),
        declared_image_input(),
    ):
        return "[error] Textbook figures require enabled image input. Use the text section."
    data = _resource(f"figures/{number}{record['ext']}").read_bytes()
    if hashlib.sha256(data).hexdigest() != record["sha256"]:
        return "[error] Textbook figure integrity check failed."
    return case_figure(data, number, record["label"])


def slicer_case(query: str = "", section: str = "", figure: str = ""):
    """Read the 3D Slicer casebook. No args lists cases. Choose one: search by task,
    read up to three comma-separated sections (2.4, 3.7.4, ct-pair, dti, align), or
    request one authorized original textbook figure by number (2-4-16). Text by default.
    Read-only. Examples never describe the live scene or grant permission to edit."""
    query, section, figure = (v.strip() for v in (query, section, figure))
    if (
        sum(map(bool, (query, section, figure))) > 1
        or max(map(len, (query, section, figure))) > 256
    ):
        return (
            "[error] Choose a short query, section list, or figure number separately."
        )
    try:
        if figure:
            return _illustration(figure)
        if section:
            keys = list(dict.fromkeys(s.strip() for s in re.split("[,，]", section)))
            if len(keys) > 3:
                return "[error] Read at most three sections together."
            text = "\n\n".join(_read(key) for key in keys)
        else:
            text = _search(query) if query else _index()
        return _HEADER + text
    except (ValueError, KeyError, OSError):
        return "[error] Unknown or unavailable SLICER_CASES reference. List sections with slicer_case()."
