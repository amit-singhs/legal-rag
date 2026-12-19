"""Local browser review of candidate chunks and highlighted source pages."""
import argparse
import hashlib
import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
import webbrowser
from threading import Lock

import pymupdf as fitz
from .__main__ import sha, write_json

KINDS = {"section", "rule", "regulation", "schedule_item", "subsection", "subrule",
         "clause", "qualification", "passage", "preamble", "ancillary", "heading", "context"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("output"))
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="Print the local URL without opening it")
    parser.add_argument("--metadata",type=Path,default=Path("metadata.json"))
    args = parser.parse_args()
    root = args.source.resolve()
    bundles = {p.parent.name: json.loads(p.read_text()) for p in args.output.glob("*/document.json")}
    metadata = json.loads(args.metadata.read_text()) if args.metadata.exists() else {}
    bundles = {k:b for k,b in bundles.items() if not metadata.get(b["source"],{}).get("exclude")}
    if not bundles:
        parser.error("Ingest documents first")
    reviews = args.output / "reviews.json"
    decisions = json.loads(reviews.read_text()) if reviews.exists() else {}
    esc = html.escape
    review_lock = Lock()

    def fingerprint(bundle, node):
        ids = set(node["line_ids"])
        coordinates = [(line["id"],line["bbox"],line["method"]) for page in bundle["pages"]
                       for line in page["lines"] if line["id"] in ids]
        payload = [bundle["source_sha256"],node["kind"],node["hierarchy"],node["line_ids"],node["text"],coordinates]
        return hashlib.sha256(json.dumps(payload,ensure_ascii=False).encode()).hexdigest()

    def link(doc, node="", page=""):
        return "/?" + urlencode(dict(doc=doc,node=node,page=page))

    class Handler(BaseHTTPRequestHandler):
        def send_content(self, content, mime="text/html; charset=utf-8"):
            if isinstance(content,str):
                content = content.encode()
            self.send_response(200)
            self.send_header("Content-Type",mime)
            self.send_header("Content-Length",str(len(content)))
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            self.wfile.write(content)

        def get_selection(self, query):
            doc = query.get("doc",[""])[0]
            bundle = bundles[doc]
            node_id = query.get("node",[""])[0]
            node = next((n for n in bundle["nodes"] if n["id"]==node_id),None)
            return doc,bundle,node

        def do_POST(self):
            if self.headers.get("Origin") != f"http://127.0.0.1:{args.port}":
                self.send_error(403)
                return
            try:
                form = parse_qs(self.rfile.read(min(int(self.headers["Content-Length"]),16000)).decode())
                doc,bundle,node = self.get_selection(form)
                status = form["status"][0]
                if status not in {"accepted","needs_correction"} or not node:
                    raise ValueError("Invalid review")
                source = (root/bundle["source"]).resolve()
                if root not in source.parents or sha(source)!=bundle["source_sha256"]:
                    raise ValueError("Source changed")
                with review_lock:
                    decisions[fingerprint(bundle,node)] = dict(status=status,note=form.get("note",[""])[0],source=bundle["source"],node=node["id"])
                    write_json(reviews,decisions)
                self.send_response(303)
                self.send_header("Location",link(doc,node["id"]))
                self.end_headers()
            except Exception as e:
                self.send_error(400,str(e))

        def do_GET(self):
            parsed = urlsplit(self.path)
            query = parse_qs(parsed.query)
            if parsed.path == "/image":
                try:
                    doc,bundle,node = self.get_selection(query)
                    number = int(query["page"][0])
                    if not node or number not in node["pages"]:
                        raise ValueError("Invalid page")
                    source = (root/bundle["source"]).resolve()
                    if root not in source.parents or sha(source)!=bundle["source_sha256"]:
                        raise ValueError("Source changed")
                    with fitz.open(source) as pdf:
                        page = pdf[number-1]
                        ids = set(node["line_ids"])
                        for line in bundle["pages"][number-1]["lines"]:
                            if line["id"] in ids:
                                annotation = page.add_rect_annot(fitz.Rect(line["bbox"]))
                                annotation.set_colors(stroke=(0.8,0.1,0.1))
                                annotation.update()
                        self.send_content(page.get_pixmap(dpi=150).tobytes("png"),"image/png")
                except Exception as e:
                    self.send_error(400,str(e))
                return
            if parsed.path != "/":
                self.send_error(404)
                return
            doc = query.get("doc",[next(iter(bundles))])[0]
            if doc not in bundles:
                self.send_error(404)
                return
            bundle = bundles[doc]
            selected = query.get("node",[""])[0]
            term = query.get("q",[""])[0]
            kind = query.get("kind",["provisions"])[0]
            only_flags = query.get("flagged",[""])[0] == "1"
            nodes = [n for n in bundle["nodes"] if
                     (n["kind"] in {"section","rule","regulation","schedule_item"} if kind=="provisions" else n["kind"]==kind)
                     and (not only_flags or n["review_flags"])
                     and term.casefold() in (n["label"]+" "+n.get("heading","")+" "+n["text"]).casefold()]
            node = next((n for n in bundle["nodes"] if n["id"]==selected),nodes[0] if nodes else None)
            select = "".join(f'<option value="{esc(k)}" {"selected" if k==doc else ""}>{esc(b["title"])}</option>' for k,b in sorted(bundles.items(),key=lambda item:item[1]["title"]))
            options = "".join(f'<option {"selected" if k==kind else ""}>{k}</option>' for k in ["provisions",*sorted(KINDS)])
            listing = "".join(f'<a class="item" href="{esc(link(doc,n["id"]))}">{esc(" / ".join(n["hierarchy"]) or n["label"])} · p. {n["pages"][0]} {("⚑" if n["review_flags"] else "")}<small>{esc(n.get("heading",n["text"][:90]))}</small></a>' for n in nodes)
            detail = "<p>No matches. Try another filter.</p>"
            if node:
                page = int(query.get("page",[str(node["pages"][0])])[0])
                if page not in node["pages"]:
                    page = node["pages"][0]
                source_url = bundle.get("source_url") or ""
                url = f'<a href="{esc(source_url)}" target="_blank" rel="noopener">India Code source</a>' if urlsplit(source_url).scheme=="https" else ""
                pages = " ".join(f'<a href="{esc(link(doc,node["id"],p))}">Page {p}</a>' for p in node["pages"])
                state = decisions.get(fingerprint(bundle,node),{})
                parent_link = f'<a href="{esc(link(doc,node["parent_id"]))}">Open full parent provision</a>' if node["parent_id"] else ""
                detail = f'<div class="head"><h2>{esc(" / ".join(node["hierarchy"]) or node["label"])}</h2><p>{esc(bundle["source"])} · {url}</p><p>{esc(", ".join(node["review_flags"]) or "No node-specific flags")} · {esc(state.get("status","unreviewed"))}</p>{pages} {parent_link}</div><div class="compare"><section><h3>Extracted text</h3><pre>{esc(node["text"])}</pre><form method="post"><input type="hidden" name="doc" value="{esc(doc)}"><input type="hidden" name="node" value="{esc(node["id"])}"><textarea name="note" placeholder="Review notes">{esc(state.get("note",""))}</textarea><button name="status" value="accepted">Accept this chunk</button><button name="status" value="needs_correction">Needs correction</button></form></section><section><h3>Original PDF · Page {page}</h3><img src="{esc("/image?"+urlencode(dict(doc=doc,node=node["id"],page=page)))}"></section></div>'
            self.send_content(f'''<!doctype html><html><head><meta charset="utf-8"><title>Legal corpus review</title><style>
            *{{box-sizing:border-box}}body{{margin:0;background:#f5f6f8;color:#172331;font:15px system-ui}}header{{background:#183345;color:white;padding:18px 25px}}h1{{font-size:22px;margin:0}}form.filter{{display:flex;gap:10px;padding:16px;align-items:center;flex-wrap:wrap}}select,input,button,textarea{{font:inherit;padding:9px;border:1px solid #aebbc6;border-radius:5px}}select[name=doc]{{max-width:42vw}}button{{cursor:pointer;background:#e0edf1}}main{{display:grid;grid-template-columns:290px 1fr;gap:14px;padding:0 16px 16px}}aside{{height:82vh;overflow:auto;background:white;border:1px solid #dce2e7;padding:10px}}.item{{display:block;padding:10px;border-bottom:1px solid #eee;text-decoration:none;color:#174b65}}small{{display:block;color:#546a76;margin-top:4px}}.detail{{min-width:0}}.head{{background:white;padding:12px}}.head h2{{margin:0;font-size:20px}}.compare{{display:grid;grid-template-columns:1fr 1fr;gap:12px}}section{{min-width:0;background:white;padding:12px}}pre{{white-space:pre-wrap;font:15px/1.55 Georgia,serif;overflow-wrap:anywhere}}img{{width:100%;height:auto}}textarea{{display:block;width:100%;min-height:75px}}a{{color:#25637c}}@media(max-width:1000px){{main{{grid-template-columns:220px 1fr}}.compare{{grid-template-columns:1fr}}}}</style></head><body>
            <header><h1>Legal corpus review</h1><div>{len(bundles)} documents · {len(decisions)} saved review decisions</div></header>
            <form class="filter"><select name="doc">{select}</select><select name="kind">{options}</select><input name="q" placeholder="Search section or text" value="{esc(term)}"><label><input type="checkbox" name="flagged" value="1" {"checked" if only_flags else ""}> Flagged only</label><button>Search</button></form>
            <main><aside><strong>{len(nodes)} matches</strong><p>{esc(", ".join(bundle["review_flags"]) or "No document-level flags")}</p>{listing}</aside><div class="detail">{detail}</div></main></body></html>''')

    server = ThreadingHTTPServer(("127.0.0.1",args.port),Handler)
    url = f"http://127.0.0.1:{args.port}"
    print("Review interface:",url,flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
