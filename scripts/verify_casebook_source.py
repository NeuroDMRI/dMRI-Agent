"""Audit the supplied DOCX against the packaged SLICER_CASES. No network or extraction."""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import posixpath
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1] / "protocols" / "SLICER_CASES"
NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "v": "urn:schemas-microsoft-com:vml",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def text(block):
    return "".join(n.text or "" for n in block.findall(".//w:t", NS)).strip()


def verify(book: Path, package: Path = ROOT):
    templates = package / "code_templates"
    manifest = json.loads((templates / "source-map.json").read_text(encoding="utf-8"))
    require(
        sha256(book.read_bytes()).hexdigest() == manifest["sha256"],
        "Source document differs",
    )
    with ZipFile(book) as archive:

        def read(name):
            return ET.fromstring(archive.read(name))

        rels = {
            node.get("Id"): posixpath.normpath(
                posixpath.join("word", node.get("Target"))
            )
            for node in read("word/_rels/document.xml.rels")
            if node.get("TargetMode") != "External"
        }
        styles = {
            n.get("{%(w)s}styleId" % NS): n.find("w:name", NS).get("{%(w)s}val" % NS)
            for n in read("word/styles.xml").findall("w:style", NS)
            if n.find("w:name", NS) is not None
        }
        body = read("word/document.xml").find("w:body", NS)
        blocks = [n for n in body if n.tag in ("{%(w)s}p" % NS, "{%(w)s}tbl" % NS)]
        require(len(blocks) == manifest["blocks"], "Block count")
        headings = {1: [], 2: [], 3: []}
        for i, block in enumerate(blocks):
            style = block.find("w:pPr/w:pStyle", NS)
            if style is None:
                continue
            label = styles.get(style.get("{%(w)s}val" % NS), "")
            if label in {"heading 1", "heading 2", "heading 3"}:
                headings[int(label[-1])].append((i, text(block)))
        require([t for _, t in headings[1]] == manifest["chapters"], "Chapter names")
        entries = list(manifest["cases"].values())
        require(
            [(e["blocks"][0], e["original"]) for e in entries] == headings[2],
            "Section order",
        )
        children = [child for entry in entries for child in entry["subsections"]]
        require(
            [(child["blocks"][0], child["title"]) for child in children] == headings[3],
            "Subsections",
        )
        index = (package / "PROTOCOL.md").read_text(encoding="utf-8")
        for code, row in manifest["cases"].items():
            name = f"cases/{code}.md"
            require(f"(code_templates/{name})" in index, name)
            document = (templates / name).read_text(encoding="utf-8")
            require(row["original"] in document, code)
            actual = re.findall(r"^## (\d+\.\d+\.\d+ .*)$", document, re.M)
            require(actual == [child["title"] for child in row["subsections"]], name)
        for number, item in manifest["figures"].items():
            block = blocks[item["block"]]
            ids = [n.get("{%(r)s}embed" % NS) for n in block.findall(".//a:blip", NS)]
            ids += [
                n.get("{%(r)s}id" % NS) for n in block.findall(".//v:imagedata", NS)
            ]
            member = item["member"]
            require(
                member.startswith("word/media/")
                and member in [rels.get(k) for k in ids],
                number,
            )
            caption = text(blocks[item["caption_block"]])
            require(
                caption == item["caption"] and number in caption.replace("－", "-"),
                number,
            )
            raw = archive.read(member)
            require(sha256(raw).hexdigest() == item["sha256"], number)
            installed = templates / "figures" / (number + item["ext"])
            require(raw == installed.read_bytes(), number)
    return {
        "chapters": len(headings[1]),
        "sections": len(entries),
        "subsections": len(children),
        "original_figures": len(manifest["figures"]),
        "blocks": len(blocks),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("book", type=Path)
    parser.add_argument("--package", type=Path, default=ROOT)
    args = parser.parse_args()
    print(json.dumps(verify(args.book, args.package)))
