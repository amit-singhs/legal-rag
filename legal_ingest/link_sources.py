"""Recover exact PDF source URLs from the downloader manifest by SHA-256."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
from urllib.parse import urlsplit

from .__main__ import sha, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("metadata.json"))
    args = parser.parse_args()
    sources = sorted(p for p in args.source.rglob("*") if p.is_file() and p.suffix.lower()==".pdf")
    if not sources:
        parser.error("No PDFs found")
    hashes = defaultdict(list)
    for path in sources:
        hashes[sha(path)].append(path.relative_to(args.source).as_posix())
    matches = defaultdict(set)
    with args.manifest.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            key = row.get("sha256")
            url = row.get("url", "")
            if key in hashes and urlsplit(url).scheme == "https" and urlsplit(url).hostname == "indiacode.gov.in":
                matches[key].add(url)
    result = json.loads(args.output.read_text()) if args.output.exists() else {}
    linked = 0
    for key, names in hashes.items():
        for name in names:
            entry = result.setdefault(name, {})
            urls = sorted(matches[key])
            if urls:
                entry.update(source_url=urls[0], source_urls=urls,
                             source_link_evidence="sha256_match_downloader_manifest",
                             source_sha256=key)
                linked += 1
            else:
                print("Unmatched:", name)
    write_json(args.output,result)
    print(f"Linked {linked}/{len(sources)} PDFs. Metadata: {args.output}")


if __name__ == "__main__":
    main()
