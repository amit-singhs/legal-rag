"""Create and install portable, checksummed embedded-Qdrant releases."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import tempfile
import zipfile

from .core import DATA, ROOT, OUTPUT, corpus_signature


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def backup(source,destination):
    destination.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True) as src, sqlite3.connect(destination) as dst:
        src.backup(dst)


def export_release(destination):
    state=json.loads((DATA/"active.json").read_text())
    if state.get("backend","embedded")!="embedded":
        raise ValueError("Portable export requires an embedded Qdrant active release")
    if corpus_signature()!=state["signature"]:
        raise ValueError("Extraction outputs differ from the active index; finish indexing before exporting")
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        root=Path(scratch)
        qmeta=json.loads((DATA/"qdrant/meta.json").read_text())
        name=state["collection"]
        qmeta["collections"]={name:qmeta["collections"][name]}
        qmeta["aliases"]={}
        qmeta["text_indexes"]={k:v for k,v in qmeta.get("text_indexes",{}).items() if k==name}
        (root/"data/qdrant").mkdir(parents=True)
        (root/"data/qdrant/meta.json").write_text(json.dumps(qmeta))
        backup(DATA/"qdrant/collection"/name/"storage.sqlite",root/"data/qdrant/collection"/name/"storage.sqlite")
        backup(DATA/state["db"],root/"data"/state["db"])
        state["backend"]="embedded"
        (root/"data/active.json").write_text(json.dumps(state,indent=2))
        # These bundles enable subsequent updates without the original PDFs.
        # Only include extracted documents represented by the active release.
        with sqlite3.connect(root/"data"/state["db"]) as db:
            sources={r[0]:r[1] for r in db.execute("SELECT DISTINCT json_extract(data,'$.source'),json_extract(data,'$.sha256') FROM provisions")}
        for path in OUTPUT.glob("*/document.json"):
            doc=json.loads(path.read_text())
            if sources.get(doc["source"])==doc["source_sha256"]:
                target=root/"output"/path.parent.name/path.name
                target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(path,target)
        shutil.copyfile(ROOT/"metadata.json",root/"metadata.json")
        if len(list((root/"output").glob("*/document.json"))) != len(sources):
            raise ValueError("Missing active extraction bundles; cannot export an appendable release")
        from qdrant_client import QdrantClient
        q=QdrantClient(path=str(root/"data/qdrant"))
        try:
            if q.count(name,exact=True).count != state["count"]:
                raise ValueError("Export count mismatch; stop indexing and retry")
        finally:
            q.close()
        files={p.relative_to(root).as_posix():checksum(p) for p in root.rglob("*") if p.is_file() and p.name!=".lock"}
        manifest={"format":1,"state":state,"documents":len(sources),"files":files}
        with zipfile.ZipFile(destination,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for relative in sorted(files):
                z.write(root/relative,relative)
            z.writestr("release.json",json.dumps(manifest,indent=2))
    print(f"Release: {destination} | {destination.stat().st_size/1024**2:.1f} MiB | {len(sources)} documents")
    print("SHA256:",checksum(destination))


def install_release(archive, destination):
    if (destination/"data/active.json").exists():
        raise ValueError("Destination already contains an active release; install in a fresh clone")
    with tempfile.TemporaryDirectory(dir=destination) as scratch:
        root=Path(scratch)
        with zipfile.ZipFile(archive) as z:
            manifest=json.loads(z.read("release.json"))
            if manifest["format"]!=1:
                raise ValueError("Unsupported release format")
            for name,expected in manifest["files"].items():
                path=PurePosixPath(name)
                if path.is_absolute() or ".." in path.parts or path.parts[0] not in {"data","output","metadata.json"}:
                    raise ValueError("Unsafe archive member")
                target=root/name
                target.parent.mkdir(parents=True,exist_ok=True)
                with z.open(name) as src,target.open("wb") as dst:
                    shutil.copyfileobj(src,dst)
                if checksum(target)!=expected:
                    raise ValueError("Invalid release checksum: "+name)
        for name in ("data","output","metadata.json"):
            target=destination/name
            if target.exists() and name!="metadata.json":
                raise ValueError(f"Destination {target} already exists; use a clean project clone")
        # Verify the native Qdrant data before activating it.
        from qdrant_client import QdrantClient
        state=manifest["state"]
        q=QdrantClient(path=str(root/"data/qdrant"))
        try:
            if q.count(state["collection"],exact=True).count!=state["count"]:
                raise ValueError("Invalid Qdrant point count")
        finally:
            q.close()
        for name in ("output","metadata.json","data"):
            (root/name).replace(destination/name)
    print(f"Installed {manifest['documents']} documents, {state['count']} vectors in {destination}")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=["export","install"])
    p.add_argument("archive",type=Path)
    args=p.parse_args()
    if args.action=="export":
        export_release(args.archive.resolve())
    else:
        install_release(args.archive.resolve(),ROOT)


if __name__=="__main__":
    main()
