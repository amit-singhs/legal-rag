"""Add PDFs to the existing corpus without requiring the old source PDFs."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from .core import ROOT, OUTPUT, index
from .release import checksum


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",required=True,type=Path,help="Folder containing new PDFs only")
    p.add_argument("--metadata",required=True,type=Path,help="JSON mapping new relative filenames to title, kind and source_url")
    p.add_argument("--tessdata",type=Path)
    args=p.parse_args()
    root=args.source.resolve()
    metadata=json.loads(args.metadata.read_text())
    if not root.is_dir():
        p.error("Source folder does not exist")
    existing=json.loads((ROOT/"metadata.json").read_text())
    old_sources={}
    for path in OUTPUT.glob("*/document.json"):
        doc=json.loads(path.read_text())
        old_sources[doc["source"]]=doc["source_sha256"]
    active=ROOT/"data/active.json"
    if active.exists():
        from .catalog import Catalog
        state=json.loads(active.read_text())
        for doc in Catalog(ROOT/"data"/state["db"]).documents():
            if old_sources.get(doc["document_id"])!=doc["sha256"]:
                p.error("Missing or changed extraction bundle for "+doc["document_id"]+
                        "; restore the extraction output from the matching release before updating")
    pdfs=sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower()==".pdf")
    if not pdfs:
        p.error("No PDFs found")
    for pdf in pdfs:
        name=pdf.relative_to(root).as_posix()
        item=metadata.get(name,{})
        if not item.get("title") or not item.get("source_url") or item.get("kind") not in {"act","rule","regulation","order"}:
            p.error(f"Missing metadata for {name}: title, kind and verified source_url required")
        if name in old_sources and old_sources[name]!=checksum(pdf):
            p.error(f"Filename collides with an earlier document: {name}; use a distinct edition filename")
        if item.get("source_sha256") and item["source_sha256"]!=checksum(pdf):
            p.error(f"Source checksum mismatch: {name}")
        item["source_sha256"]=checksum(pdf)
        existing[name]=item
    # Write metadata only after checking all input files.
    metadata_path=ROOT/"metadata.json"
    temp=metadata_path.with_suffix(".tmp")
    temp.write_text(json.dumps(existing,indent=2,ensure_ascii=False))
    temp.replace(metadata_path)
    command=[sys.executable,"-m","legal_ingest","ingest","--source",str(root),
             "--metadata",str(metadata_path),"--output",str(OUTPUT),"--ocr"]
    if args.tessdata:
        command.extend(["--tessdata",str(args.tessdata)])
    subprocess.run(command,cwd=ROOT,check=True)
    report=json.loads((OUTPUT/"ingest_report.json").read_text())
    missing=[r["source"] for r in report if not r.get("provisions")]
    if missing:
        raise RuntimeError("No provisions parsed for "+", ".join(missing)+"; review extraction before indexing")
    # Validate the new PDFs against their extracted bundles; old documents remain immutable.
    from legal_ingest.__main__ import verify
    for path in OUTPUT.glob("*/document.json"):
        doc=json.loads(path.read_text())
        if doc["source"] in metadata and (root/doc["source"]).is_file():
            errors=verify(doc,root/doc["source"])
            if errors:
                raise RuntimeError(str(errors))
    index(required_sources=[pdf.relative_to(root).as_posix() for pdf in pdfs])
    print("New corpus activated. Restart the MCP or web service to load it.")


if __name__=="__main__":
    main()
