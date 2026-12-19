"""Render original PDF pages with the selected node's source lines highlighted."""
import argparse
import json
from pathlib import Path

import pymupdf as fitz

from .__main__ import sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("output"))
    parser.add_argument("--id", required=True)
    args = parser.parse_args()
    for path in args.output.glob("*/document.json"):
        bundle = json.loads(path.read_text())
        node = next((n for n in bundle["nodes"] if n["id"] == args.id), None)
        if node is None:
            continue
        source = args.source / bundle["source"]
        if sha(source) != bundle["source_sha256"]:
            parser.error("Source PDF has changed")
        target = args.output / "inspection" / node["id"].replace(":", "_")
        target.mkdir(parents=True, exist_ok=True)
        ids = set(node["line_ids"])
        with fitz.open(source) as doc:
            for p in bundle["pages"]:
                if p["page"] not in node["pages"]:
                    continue
                page = doc[p["page"]-1]
                for line in p["lines"]:
                    if line["id"] in ids:
                        page.add_rect_annot(fitz.Rect(line["bbox"])).update()
                page.get_pixmap(dpi=150).save(target/f"page_{p['page']}.png")
        print(target)
        return
    parser.error("Node not found")


if __name__ == "__main__":
    main()
