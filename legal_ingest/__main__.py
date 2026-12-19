"""Extract, structure, and verify legal PDFs without generative AI."""
import argparse
from collections import Counter
from copy import copy
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile

import pymupdf as fitz

VERSION = "16"
SECTION = re.compile(r"^\s*(?:\d+\s*\[\s*|\[\s*)*(?:((?:section|rule|regulation)\s+))?(\d{1,4}(?:-?[A-Z]){0,4})(?:\.(?!\d)|(?=\s+[A-Z]))\s*(.*)", re.I)
GROUP = re.compile(r"^(CHAPTER|PART|SCHEDULE|ORDER)\s+([IVXLCDM]+|\d+[A-Z]*|[A-Z])(?:\b|$)", re.I)
CHILD = re.compile(r"^\s*\(([0-9]+[a-zA-Z]*|[a-z]{1,4})\)\s*")
NOTE = re.compile(r"^(?:Provided (?:also|further|that)|Explanation\b|Illustrations?\b|Exception\b)", re.I)
ENACT = re.compile(r"\benacted\b.*\bfollows?\b", re.I)
TOC = re.compile(r"ARRANGEMENT OF (?:SECTIONS|RULES|REGULATIONS)|TABLE OF CONTENTS", re.I)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
        temp = Path(out.name)
    temp.replace(path)


def native_lines(page):
    lines = []
    for block in page.get_text("dict", sort=True)["blocks"]:
        for line in block.get("lines", []):
            spans = line["spans"]
            text = "".join(s["text"] for s in spans)
            if not text.strip():
                continue
            lines.append(dict(text=text, bbox=list(line["bbox"]),
                              size=max(s["size"] for s in spans),
                              bold=bool(spans[0]["flags"] & 16),
                              method="native", confidence=None))
    return lines


def ocr_lines(page, lang, dpi, tessdata):
    import pytesseract
    from PIL import Image
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB, alpha=False)
    image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    config = "--oem 1 --psm 3"
    if tessdata:
        config += ' --tessdata-dir "' + str(tessdata) + '"'
    data = pytesseract.image_to_data(image, lang=lang, config=config,
                                    output_type=pytesseract.Output.DICT, timeout=180)
    groups = {}
    for i, word in enumerate(data["text"]):
        if word.strip():
            key = tuple(data[k][i] for k in ("block_num", "par_num", "line_num"))
            groups.setdefault(key, []).append(i)
    output = []
    for indices in groups.values():
        x = min(data["left"][i] for i in indices)
        y = min(data["top"][i] for i in indices)
        right = max(data["left"][i]+data["width"][i] for i in indices)
        bottom = max(data["top"][i]+data["height"][i] for i in indices)
        output.append(dict(text=" ".join(data["text"][i] for i in indices),
                           bbox=list(fitz.Rect(*[v*72/dpi for v in (x,y,right,bottom)]) * page.derotation_matrix), size=(bottom-y)*72/dpi,
                           bold=False, method="ocr", confidence=min(float(data["conf"][i]) for i in indices)))
    return output


def extract_page(page, args):
    native = native_lines(page)
    content = "".join(line["text"] for line in native if line["text"].strip() != "IndiaCode")
    needs_ocr = getattr(args,"force_ocr",False) or sum(c.isalpha() for c in content) < 80 or "\ufffd" in content
    lines = ocr_lines(page, args.lang, args.dpi, args.tessdata) if needs_ocr and args.ocr else native
    warnings = []
    if needs_ocr:
        warnings.append("ocr_used" if args.ocr else "sparse_or_corrupt_native_text")
    if any(l["method"] == "ocr" and l["confidence"] < 80 for l in lines):
        warnings.append("low_ocr_confidence")
    if not lines:
        warnings.append("empty_page")
    # Retain every extracted line; classify ancillary material without deleting it.
    sizes = Counter(round(l["size"], 1) for l in lines if len(l["text"]) > 35)
    body_size = sizes.most_common(1)[0][0] if sizes else 0
    footnote = False
    for i, line in enumerate(lines):
        t = line["text"].strip()
        x0,y0,x1,y1 = line["bbox"]
        line.update(id=f"{page.number+1}:{i}", page=page.number+1, role="body")
        if t == "IndiaCode" or (t.isdigit() and (y0 < page.rect.height*.10 or y1 > page.rect.height*.92)):
            line["role"] = "margin"
        elif line["method"] == "native" and body_size and line["size"] < body_size*.88 and y0 > page.rect.height*.55:
            line["role"] = "possible_footnote"
            footnote = True
    if footnote:
        warnings.append("possible_footnotes")
    return dict(page=page.number+1, width=page.rect.width, height=page.rect.height,
                lines=lines, warnings=warnings, native_reference=native if needs_ocr and args.ocr else None)


def structure(pages, doc_id, title, kind, override):
    lines = [l for p in pages for l in p["lines"] if l["role"] == "body"]
    toc = any(TOC.search(l["text"]) for l in lines[:100])
    enact = next((i for i,l in enumerate(lines)
                  if "enacted" in l["text"].casefold()
                  and ENACT.search(" ".join(x["text"] for x in lines[i:i+2]))), None)
    flags = []
    if override.get("body_start_page"):
        start = next((i for i,l in enumerate(lines) if l["page"] >= override["body_start_page"]), len(lines))
    elif enact is not None:
        start = enact
    elif toc:
        # Some consolidations replace the enacting formula with asterisks.
        # Accept a repeated section 1 only when it has strong heading typography.
        toc_index = next(i for i,l in enumerate(lines) if TOC.search(l["text"]))
        candidate = next((i for i,l in enumerate(lines[toc_index+1:],toc_index+1)
                          if l["bold"] and (m := SECTION.match(l["text"])) and m[2]=="1"
                          and re.search(r"short title",m[3],re.I) and "—" in l["text"]),None)
        start = candidate if candidate is not None else len(lines)
        flags.append("inferred_body_boundary_review" if candidate is not None else "unresolved_table_of_contents_body_boundary")
    else:
        start = 0
        flags.append("body_boundary_requires_review")
    # Preserve the objective and preamble from the start of the enactment page.
    front = [l for l in lines[:start] if start < len(lines) and l["page"] == lines[start]["page"]]
    if enact is None and start == 0 and not override.get("body_start_page"):
        front = []
    nodes, current, group = [], None, []
    seen = set()
    scope = []
    contents = {}
    toc_index = next((i for i,l in enumerate(lines) if TOC.search(l["text"])),0)
    if toc:
        for line in lines[toc_index:start]:
            m = SECTION.match(line["text"])
            if m and not m[1] and not re.fullmatch(r"\d+(ST|ND|RD|TH)",m[2],re.I) and m[3].strip():
                contents.setdefault(m[2].upper().replace("-",""), []).append(m[3])
    def words(value):
        return re.findall(r"[a-z]+", value.casefold())
    def heading_matches(text, heading):
        candidate, expected = words(text), words(heading)
        return bool(expected and candidate[:min(5,len(expected))] == expected[:5])
    def matches_contents(match, text=None):
        return any(heading_matches(text if text is not None else match[3], h)
                   for h in contents.get(match[2].upper().replace("-",""), []))
    def add(kind_, label, path, records, parent=None):
        if not records:
            return None
        node_id = f"{doc_id}:{len(nodes)+1}"
        node = dict(id=node_id, kind=kind_, label=label, hierarchy=path[:], parent_id=parent,
                    line_ids=[l["id"] for l in records], text="\n".join(l["text"] for l in records),
                    pages=sorted({l["page"] for l in records}), review_flags=[])
        nodes.append(node)
        return node
    add("preamble", "Preamble / enactment context", [], front + ([lines[enact]] if enact is not None else []))
    pending = []
    def finish():
        nonlocal current
        if current:
            records = current.pop("records")
            parent = add(current["kind"], current["label"], current["path"], records)
            parent["review_flags"].extend(current["flags"])
            first = records[0]["text"].strip()
            parent["heading"] = re.split(r"[—–]{1,2}|\(1\)", first, maxsplit=1)[0].strip()
            parent["references"] = sorted(set(re.findall(r"\b(?:section|rule|regulation)\s+\d+[A-Z]*", parent["text"], re.I)))
            # Keep the full provision; child ranges overlap their parent intentionally.
            segments = []
            active = None
            sub = None
            clause = None
            for index,line in enumerate(records):
                match = CHILD.match(line["text"])
                if index == 0 and not match:
                    inline = re.search(r"[—–]+\s*\((1)\)", line["text"])
                    if inline:
                        # The first child includes its heading line to retain exact provenance.
                        sub = "1"
                        active = ["subsection" if parent["kind"]=="section" else "subrule","(1)",["(1)"],[line]]
                        continue
                note = NOTE.match(line["text"].strip())
                if match or note:
                    if active:
                        segments.append(active)
                    if match:
                        marker = match[1]
                        if marker[0].isdigit():
                            sub, clause = marker, None
                            child_kind = "subsection" if parent["kind"] == "section" else "subrule"
                            path = [f"({sub})"]
                        else:
                            # Roman vs alphabetic markers can be ambiguous. Retain the visible label.
                            child_kind = "clause"
                            path = ([f"({sub})"] if sub else []) + [f"({marker})"]
                            clause = marker
                        label = f"({marker})"
                    else:
                        child_kind = "qualification"
                        label = note[0]
                        path = ([f"({sub})"] if sub else []) + ([f"({clause})"] if clause else []) + [label]
                    active = [child_kind,label,path,[]]
                if active:
                    active[3].append(line)
            if active:
                segments.append(active)
            for child_kind,label,path,records_ in segments:
                child = add(child_kind,label,parent["hierarchy"]+path,records_,parent["id"])
                child["review_flags"].append("child_boundary_requires_review")
            current = None
    for index,line in enumerate(lines[start:],start):
        t = line["text"].strip()
        if override.get("ocr_language","").startswith("hin"):
            hindi_group = re.match(r"^(?:अध्याय|अध्\s*याय)\s+(\d+)",t)
            if hindi_group:
                finish()
                group = [t]
                scope = []
                add("heading",t,group,[line])
                continue
        if re.match(r"^(?:STATE AMENDMENTS?|TABLE\s*[-–—]?\s*[A-Z]\b)",t,re.I) and (t.isupper() or line["bold"]):
            finish()
            scope = [t + " [page "+str(line["page"])+"]"]
            add("heading",t,group+scope,[line])
            continue
        schedule = re.match(r"^(?:THE )?(FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|SEVENTH|EIGHTH|NINTH|TENTH|ELEVENTH|TWELFTH) SCHEDULE\b",t,re.I)
        header = GROUP.match(t)
        if schedule and not header and (t.isupper() or line["bold"]) and schedule.end() == len(t):
            t = "SCHEDULE " + schedule[1].upper()
            header = re.match(r"(SCHEDULE) (.+)",t)
        if header and (t.isupper() or line["bold"]) and len(t) < 140 and (header[1].upper() != "ORDER" or re.fullmatch(r"[IVXLCDM]+|\d+[A-Z]*", header[2], re.I)):
            finish()
            if pending:
                add("context","Unassigned context",group,pending)
                pending = []
            scope = []
            group_kind = header[1].upper()
            if group_kind in {"SCHEDULE","PART"}:
                group = [t]
            elif group_kind == "CHAPTER":
                group = [x for x in group if x.startswith(("PART","SCHEDULE"))]+[t]
            else:
                group = [x for x in group if x.startswith("SCHEDULE")]+[t]
            add("heading",t,group,[line])
            continue
        match = SECTION.match(t)
        next_text = lines[index+1]["text"] if index+1 < len(lines) else ""
        heading_text = match[3].strip() if match else ""
        if match and not heading_text and not SECTION.match(next_text.strip()):
            heading_text = " ".join(l["text"].strip() for l in lines[index+1:index+8]
                                    if l["page"] == line["page"])
        corrected = None
        if match:
            printed = match[2].upper().replace("-","")
            if not match[1] and not re.search(r"\b(?:omitted|repealed|rep\.)\b",heading_text,re.I) and len(words(heading_text))>=4 and not any(g.startswith("SCHEDULE") for g in group) and not matches_contents(match, heading_text):
                candidates = [n for n in contents if n != printed and printed.endswith(n)
                              and any(heading_matches(heading_text,h) for h in contents[n])]
                if len(candidates)==1:
                    corrected = candidates[0]
        amendment_note = bool(match and "[" in t[:12] and re.search(r"\b(?:Omitted by|Rep\. by|Repealed by)\b",heading_text,re.I))
        forced = override.get("heading_overrides",{}).get(line["id"]) or line.get("native_heading_number")
        if forced:
            corrected = forced
            if not match:
                match = SECTION.match(forced+". "+t)
        # Native bold headings or explicit heading labels are stronger evidence than numbering alone.
        if match and (not match[1] or kind != "act" or forced) and (forced or not re.fullmatch(r"\d+(ST|ND|RD|TH)",match[2],re.I)) and (line["bold"] and not match[1] and bool(match[3].strip()) and bool(re.search(r"\d[A-Z]*\.",t,re.I)) or matches_contents(match,heading_text) or corrected or amendment_note or (override.get("ocr_language","").startswith("hin") and "—" in heading_text)
                      or (not match[1] and re.search(r"[.—–―]\s*[—–―-]", match[3]))
                      or (match[1] and kind != "act" and line["bold"])):
            number = corrected or match[2].upper().replace("-","")
            provision_kind = "rule" if any(g.upper().startswith("ORDER ") for g in group) else ("schedule_item" if any(g.upper().startswith("SCHEDULE ") for g in group) else ("section" if kind == "act" else kind))
            path = group+scope+[f"{provision_kind.title()} {number}"]
            key = tuple(path)
            duplicate = key in seen
            if duplicate:
                flags.append("duplicate_provision:"+"/".join(path))
                path = path + ["Repeated provision at page "+str(line["page"])+" line "+line["id"]]
                key = tuple(path)
            seen.add(key)
            finish()
            if pending:
                add("context","Unassigned context",group,pending)
                pending = []
            current = dict(kind=provision_kind,label=number,path=path,
                           records=[line],flags=[] if line["bold"] else ["weak_heading_evidence"])
            if duplicate:
                current["flags"].append("repeated_provision_scope_requires_review")
            if corrected:
                current["flags"].append("number_normalized_from_contents:"+match[2])
            if amendment_note:
                current["flags"].append("historical_or_omitted_provision")
        elif current:
            current["records"].append(line)
            if match and not match[1]:
                current["flags"].append("unresolved_numbered_line:"+line["id"])
        else:
            pending.append(line)
    finish()
    add("context","Unassigned context",group,pending)
    # Any text outside parsed structures is still available for review.
    covered = {i for n in nodes for i in n["line_ids"]}
    for p in pages:
        leftover = [l for l in p["lines"] if l["id"] not in covered]
        add("ancillary",f"Page {p['page']} unassigned / marginal text",[],leftover)
    expected = set(contents)
    actual = {n["label"] for n in nodes if n["kind"] in {"section","rule","regulation","order"}}
    missing = expected - actual - set(override.get("contents_exclusions",[]))
    omitted = {n for n in missing if any(re.search(r"^\s*\[?(?:omitted|repealed)",h,re.I) for h in contents[n])}
    if omitted:
        flags.append("omitted_contents_entries_without_body:"+",".join(sorted(omitted)))
    if missing - omitted:
        flags.append("contents_numbers_not_found:"+",".join(sorted(missing-omitted)))
    if not any(n["kind"] in {"section","rule","regulation","order"} for n in nodes):
        flags.append("no_provisions_detected")
    # Search passages have bounded size and point to the complete canonical provision.
    # All lines stay intact, including unusually long individual lines.
    lookup = {l["id"]:l for l in lines}
    for parent in list(nodes):
        if parent["kind"] not in {"section", "rule", "regulation", "order", "schedule_item"}:
            continue
        batch, size = [], 0
        for line_id in parent["line_ids"]:
            line = lookup[line_id]
            if batch and size + len(line["text"]) > 1400:
                passage = add("passage",parent["label"],parent["hierarchy"],batch,parent["id"])
                passage["review_flags"].extend(parent["review_flags"])
                batch, size = [], 0
            batch.append(line)
            size += len(line["text"]) + 1
        if batch:
            passage = add("passage",parent["label"],parent["hierarchy"],batch,parent["id"])
            passage["review_flags"].extend(parent["review_flags"])
    for node in nodes:
        if node["kind"] in {"section", "rule", "regulation", "order", "schedule_item"}:
            if any("ocr_used" in p["warnings"] or "sparse_or_corrupt_native_text" in p["warnings"]
                   for p in pages if p["page"] in node["pages"]):
                node["review_flags"].append("ocr_or_sparse_source_requires_review")
    parent_flags = {n["id"]:n["review_flags"] for n in nodes}
    for node in nodes:
        if node["parent_id"]:
            node["review_flags"] = sorted(set(node["review_flags"]+parent_flags[node["parent_id"]]))
    return nodes, flags


def verify(bundle, source, reextract=True):
    errors = []
    if sha(source) != bundle["source_sha256"]:
        errors.append("source PDF SHA256 differs")
    lines = {l["id"]:l for p in bundle["pages"] for l in p["lines"]}
    nodes = {n["id"]:n for n in bundle["nodes"]}
    if len(nodes) != len(bundle["nodes"]):
        errors.append("duplicate node IDs")
    # Re-read native text from original pages, independent of saved extraction JSON.
    if reextract:
        with fitz.open(source) as pdf:
            if len(pdf) != len(bundle["pages"]):
                errors.append("page count differs")
            for saved in bundle["pages"]:
                if "ocr_used" not in saved["warnings"] and all(l["method"] == "native" for l in saved["lines"]):
                    actual = native_lines(pdf[saved["page"]-1])
                    expected = [(l["text"],l["bbox"]) for l in saved["lines"]]
                    if expected != [(l["text"],l["bbox"]) for l in actual]:
                        errors.append(f"page {saved['page']}: native extraction differs")
    covered = set()
    for n in nodes.values():
        try:
            selected = [lines[i] for i in n["line_ids"]]
            if n["text"] != "\n".join(l["text"] for l in selected):
                errors.append(n["id"]+": text mismatch")
            if n["pages"] != sorted({l["page"] for l in selected}):
                errors.append(n["id"]+": page mismatch")
            if n["parent_id"] and not set(n["line_ids"]) <= set(nodes[n["parent_id"]]["line_ids"]):
                errors.append(n["id"]+": parent mismatch")
            covered.update(n["line_ids"])
        except KeyError:
            errors.append(n["id"]+": missing source line or parent")
    if covered != set(lines):
        errors.append("unaccounted source lines")
    return errors


def ingest(source, root, out, args, metadata):
    checksum = sha(source)
    relative = source.relative_to(root).as_posix()
    info = metadata.get(relative, {})
    args = copy(args)
    args.force_ocr = info.get("force_ocr",False)
    args.lang = info.get("ocr_language",args.lang)
    if info.get("source_sha256") and info["source_sha256"] != checksum:
        raise ValueError("Source metadata SHA256 differs; regenerate metadata")
    identity = hashlib.sha256(relative.encode()).hexdigest()[:16]
    target = out / identity
    settings = dict(version=VERSION, ocr=args.ocr, lang=args.lang, dpi=args.dpi,
                    tessdata=str(args.tessdata), force_ocr=args.force_ocr, metadata=info)
    result = target/"document.json"
    if result.exists():
        old = json.loads(result.read_text())
        if old["source_sha256"] == checksum and old["settings"] == settings and not verify(old,source,reextract=False):
            return old, "cached"
    page_settings = {k:v for k,v in settings.items() if k not in {"version","metadata"}}
    page_settings["extractor_version"] = 2 if args.ocr else 1
    pages = []
    with fitz.open(source) as pdf:
        for page in pdf:
            pagefile = target/"pages"/f"{page.number+1}.json"
            if pagefile.exists():
                cached = json.loads(pagefile.read_text())
                saved_settings = cached["settings"]
                # Versions 1–5 used identical extraction with the parser version in the cache key.
                if saved_settings.get("version") in {"1","2","3","4","5"}:
                    saved_settings = {k:v for k,v in saved_settings.items() if k not in {"version","metadata"}}
                    saved_settings["extractor_version"] = 1
                if cached["sha"] == checksum and (saved_settings == page_settings or (not args.force_ocr and saved_settings == {k:v for k,v in page_settings.items() if k!="force_ocr"}) or
                    (args.ocr and not args.force_ocr and not saved_settings.get("ocr") and "sparse_or_corrupt_native_text" not in cached["page"]["warnings"])):
                    pages.append(cached["page"])
                    continue
            if args.ocr:
                print(f"    Extracting page {page.number+1}/{len(pdf)}",flush=True)
            extracted = extract_page(page,args)
            write_json(pagefile,dict(sha=checksum,settings=page_settings,page=extracted))
            pages.append(extracted)
    title = info.get("title",source.stem)
    kind = info.get("kind","act")
    if kind not in {"act","rule","regulation","order"}:
        raise ValueError("kind must be act, rule, regulation or order")
    if args.force_ocr:
        # Recover heading numbering from the native text layer by geometry, while keeping OCR text unchanged.
        with fitz.open(source) as pdf:
            for page_data, original in zip(pages,pdf):
                native = native_lines(original)
                page_data["native_reference"] = native
                for index,native_line in enumerate(native):
                    match = SECTION.match(native_line["text"].strip().replace("\u200d"," "))
                    if not match or not native_line["bold"] or not re.search(r"[—–―-]",match[3]):
                        continue
                    box = fitz.Rect(native_line["bbox"])
                    choices = []
                    for line in page_data["lines"]:
                        if line["role"] != "body":
                            continue
                        rect = fitz.Rect(line["bbox"])
                        overlap = rect & box
                        if not overlap.is_empty:
                            score = overlap.get_area()/max(1,min(rect.get_area(),box.get_area()))
                            if score > .5:
                                choices.append((score,line))
                    if choices:
                        best = max(choices,key=lambda pair:pair[0])[1]
                        best["native_heading_number"] = match[2].upper().replace("-","")
    nodes, flags = structure(pages,identity,title,kind,info)
    preamble_ids = [n["id"] for n in nodes if n["kind"]=="preamble"]
    for node in nodes:
        node["preamble_ids"] = preamble_ids
        node["review_status"] = "unreviewed"
        node["source_sha256"] = checksum
        node["source_review_required"] = True
    bundle = dict(source=relative,source_sha256=checksum,source_url=info.get("source_url"), source_urls=info.get("source_urls", []),
                  source_link_evidence=info.get("source_link_evidence"),
                  title=title,kind=kind,settings=settings,pages=pages,nodes=nodes,
                  review_flags=flags,publication_status="unreviewed")
    if verify(bundle,source,reextract=False):
        raise ValueError("internal provenance verification failed")
    write_json(result,bundle)
    return bundle,"processed"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=["ingest","verify","show"])
    p.add_argument("--source",type=Path,required=True,help="Folder of original PDFs")
    p.add_argument("--output",type=Path,default=Path("output"))
    p.add_argument("--metadata",type=Path,help="JSON metadata keyed by source-relative filename")
    p.add_argument("--ocr",action="store_true",help="OCR sparse or damaged text pages")
    p.add_argument("--lang",default="eng")
    p.add_argument("--dpi",type=int,default=300)
    p.add_argument("--tessdata",type=Path)
    p.add_argument("--limit",type=int,default=0)
    p.add_argument("--id",help="Node ID for show")
    args = p.parse_args()
    root = args.source.resolve()
    if not root.is_dir():
        p.error("source must be an existing directory")
    metadata_path = args.metadata or Path("metadata.json")
    metadata = json.loads(metadata_path.read_text()) if metadata_path.exists() else {}
    out = args.output.resolve()
    if root == out or root in out.parents:
        p.error("output must be outside the source directory")
    if args.action == "show":
        for path in out.glob("*/document.json"):
            bundle = json.loads(path.read_text())
            if metadata.get(bundle["source"],{}).get("exclude"):
                continue
            for node in bundle["nodes"]:
                if node["id"] == args.id:
                    print(json.dumps(dict(node=node,source=bundle["source"],source_url=bundle["source_url"],
                                          lines=[l for page in bundle["pages"] for l in page["lines"] if l["id"] in node["line_ids"]]),ensure_ascii=False,indent=2))
                    return 0
        p.error("node ID not found")
    report = []
    excluded = {name for name,info in metadata.items() if info.get("exclude")}
    if args.action == "verify":
        for path in sorted(out.glob("*/document.json")):
            bundle = json.loads(path.read_text())
            if bundle["source"] in excluded:
                continue
            try:
                errors = verify(bundle,root/bundle["source"])
            except Exception as e:
                errors = [str(e)]
            report.append(dict(source=bundle["source"],errors=errors))
        if not report:
            p.error("no extracted documents found")
    else:
        sources = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower()==".pdf")
        sources = [p for p in sources if p.relative_to(root).as_posix() not in excluded]
        if args.limit:
            sources = sources[:args.limit]
        if not sources:
            p.error("no PDFs found")
        for i,source in enumerate(sources,1):
            print(f"[{i}/{len(sources)}] {source.name}",flush=True)
            try:
                bundle,status = ingest(source,root,out,args,metadata)
                report.append(dict(source=bundle["source"],status=status,nodes=len(bundle["nodes"]),
                                   provisions=sum(n["kind"] in {"section","rule","regulation","order"} for n in bundle["nodes"]),
                                   review_flags=bundle["review_flags"], flagged_nodes=sum(bool(n["review_flags"]) for n in bundle["nodes"]), source_url=bundle["source_url"],page_warnings=sum(bool(p["warnings"]) for p in bundle["pages"]),
                                   errors=[]))
            except Exception as e:
                report.append(dict(source=str(source.relative_to(root)),errors=[str(e)]))
                print("  ERROR:",e,flush=True)
            write_json(out/"ingest_report.json",report)
    write_json(out/(args.action+"_report.json"),report)
    print(f"{len(report)} documents, {sum(bool(r['errors']) for r in report)} failures. Reports: {out}")
    return 2 if any(r["errors"] for r in report) else 0


if __name__ == "__main__":
    sys.exit(main())
