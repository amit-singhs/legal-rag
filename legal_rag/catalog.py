"""Deterministic inventory and exact provision lookup from an active release."""
import json
import re
import sqlite3
from pathlib import Path


def normalize(value):
    value = re.sub(r"__.*$", "", re.sub(r"\.pdf$", "", value, flags=re.I))
    value = re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
    return re.sub(r"^the ", "", value)


def display_title(value):
    return re.sub(r"__.*$", "", value).replace("_", " ").strip()


class Catalog:
    def __init__(self, db: Path):
        self.db = Path(db).resolve()

    def documents(self):
        with sqlite3.connect(self.db.as_uri()+"?mode=ro", uri=True) as conn:
            rows = conn.execute("""
                SELECT json_extract(data,'$.source'),json_extract(data,'$.title'),
                       json_extract(data,'$.source_url'),json_extract(data,'$.sha256'),
                       json_extract(data,'$.kind'), COUNT(*)
                FROM provisions GROUP BY 1,2,3,4,5 ORDER BY 2,1,5
            """).fetchall()
        grouped = {}
        for source,title,url,checksum,kind,count in rows:
            item = grouped.setdefault(source,dict(document_id=source,title=display_title(title),
                            source_url=url,sha256=checksum,provisions=0,kinds=[]))
            item["provisions"] += count
            item["kinds"].append(kind)
        return sorted(grouped.values(),key=lambda d:d["title"].casefold())

    def lookup(self, document, provision=None):
        query = normalize(document)
        documents = self.documents()
        exact = [d for d in documents if document.strip()==d["document_id"]]
        matches = exact or [d for d in documents if query and query in {
            normalize(d["title"]), normalize(d["document_id"])}]
        if not matches and query:
            # Allow omission of the year only when it resolves uniquely.
            matches = [d for d in documents if re.sub(r" \d{4}$","",normalize(d["title"]))==query]
        if not matches:
            return dict(status="not_in_corpus",terminal=True,message="This document is not available in the indexed collection.",provisions=[])
        if len(matches)>1:
            return dict(status="clarify",terminal=True,message="Specify the exact document ID or edition.",documents=matches,provisions=[])
        doc=matches[0]
        if provision is None:
            return dict(status="match",terminal=True,document=doc,message="This document is available in the indexed collection.",provisions=[])
        label=str(provision).strip().upper().replace("-","")
        label=re.sub(r"^(SECTION|RULE|REGULATION|ORDER)\s+","",label)
        label=re.split(r"\(",label,maxsplit=1)[0].strip()
        with sqlite3.connect(self.db.as_uri()+"?mode=ro",uri=True) as conn:
            rows=conn.execute("SELECT data FROM provisions WHERE json_extract(data,'$.source')=? AND upper(json_extract(data,'$.label'))=?",
                              (doc["document_id"],label)).fetchall()
        records=[json.loads(r[0]) for r in rows]
        if not records:
            return dict(status="not_in_corpus",terminal=True,document=doc,
                        message="This provision is not available in the indexed collection.",provisions=[])
        if len(records)>1:
            return dict(status="clarify",terminal=True,document=doc,
                        message="Several provision variants share this number; specify the hierarchy.",
                        candidates=[{"id":r["id"],"hierarchy":r["hierarchy"]} for r in records],provisions=[])
        return dict(status="match",terminal=True,document=doc,message="Retrieved the requested indexed provision.",provisions=records)

    def explicit_request(self, question):
        """Recognize direct named statute requests; never redirect to another Act."""
        match=re.search(r"\b(?:section|rule|regulation|order)\s+([0-9]+(?:-?[a-z]){0,4})\b(?:\s*\([^)]*\))*\s+(?:of|under|in)\s+(?:the\s+)?(.+?\b(?:act|code|sanhita|adhiniyam|rules|regulations|order)\b(?:\s*[, ]\s*\d{4})?)",question,re.I)
        if match:
            result=self.lookup(match[2],match[1])
            return result
        return None
