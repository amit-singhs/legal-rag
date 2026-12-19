"""Expose legal retrieval to MCP clients on localhost or a trusted LAN."""
import argparse
from contextlib import asynccontextmanager
import ipaddress
import os
import json
from threading import Lock

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from .core import Retriever, answer, DATA
from .catalog import Catalog
from .mesh import resolve, models_for

BASE = os.getenv("LEGAL_API_URL", "http://127.0.0.1:8000").rstrip("/")
lock = Lock()
retriever = None
backend_ready = False


@asynccontextmanager
async def lifespan(server):
    global retriever, backend_ready
    try:
        with httpx.Client(timeout=3, trust_env=False) as http:
            response = http.get(BASE + "/health")
            response.raise_for_status()
            backend_ready = response.json().get("status") == "ready"
    except (httpx.HTTPError, ValueError):
        backend_ready = False
    if not backend_ready:
        # Embedded Qdrant permits one process at a time. Open it once for all tools.
        retriever = Retriever()
    try:
        yield {}
    finally:
        if retriever is not None:
            retriever.q.close()
            retriever = None
        backend_ready = False


mcp = FastMCP(
    "legal-statutes",
    instructions=(
        "Use list_documents for coverage; for a named Act or section use lookup_provision first. For a situation, call search_statutes once. Choose the most relevant "
        "provisions based on the returned evidence. Quote the text field verbatim, "
        "including Act name, section, PDF page and source URL. If no candidate "
        "addresses the situation, say no relevant match was found in the indexed corpus. Stop on terminal status, never repeat a failed lookup. "
        "The results are candidates and legal applicability requires assessment."
    ),
    host="127.0.0.1", port=8766, stateless_http=True, json_response=True,
    lifespan=lifespan,
)


def active_catalog():
    state=json.loads((DATA/"active.json").read_text())
    return Catalog((DATA/state["db"]).resolve())


@mcp.tool()
def list_documents() -> dict:
    """List every document/version with searchable provisions in the active database."""
    documents=active_catalog().documents()
    return {"status":"match","terminal":True,"count":len(documents),"documents":documents}


@mcp.tool()
def lookup_provision(document: str, provision: str | None = None) -> dict:
    """Exact named document or numbered provision lookup. Terminal response: never retry not_in_corpus or clarify for the same request."""
    return active_catalog().lookup(document,provision)


@mcp.tool()
def search_statutes(question: str, limit: int = 5, document: str | None = None, provision: str | None = None) -> dict:
    """Retrieve original statutory text for a described legal situation.

    Use this tool with your own chat model. The results contain complete candidate
    provisions, not a generated answer. Select relevant provisions, cite the
    source URL and page, and quote exact text. Reject irrelevant candidates.
    """
    catalog=active_catalog()
    if document:
        return catalog.lookup(document,provision)
    direct=catalog.explicit_request(question)
    if direct is not None:
        return direct
    limit = max(1, min(int(limit), 8))
    if backend_ready:
        with httpx.Client(timeout=120, trust_env=False) as http:
            response = http.post(BASE + "/api/search", json={"question": question})
            response.raise_for_status()
            results=response.json()[:limit]
    else:
        with lock:
            results=retriever.search(question, limit=limit)
    return {"status":"candidates" if results else "no_match","terminal":True,
            "message":"Select only directly relevant provisions. If none applies, stop and say no relevant match in this corpus.",
            "provisions":results}


@mcp.tool()
def inquire_statutes(question: str, node: str = "local", model: str | None = None) -> dict:
    """Optional server-generated legal answer using a selected mimOE inference node.

    For a Studio agent that already has its own LLM, prefer search_statutes.
    """
    direct=active_catalog().explicit_request(question)
    if direct is not None:
        return direct
    if backend_ready:
        with httpx.Client(timeout=240, trust_env=False) as http:
            response = http.post(BASE + "/api/ask", json={"question": question, "node": node, "model": model})
            response.raise_for_status()
            return response.json()
    target = resolve(node)
    if model and model not in {entry["id"] for entry in models_for(node)}:
        raise ValueError("The model is not registered on the selected node")
    with lock:
        result = answer(retriever, question, target["url"], model)
    result["inference_node"] = target["name"]
    return result


def lan_transport_security(host: str, port: int) -> TransportSecuritySettings:
    # Studio can send the bare IP as Host even when connecting to a non-default
    # port. Accept both forms for the bound address and loopback only.
    addresses = list(dict.fromkeys([host, "127.0.0.1", "localhost"]))
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[value for address in addresses
                       for value in (address, f"{address}:{port}")],
        allowed_origins=[f"http://{address}:{port}" for address in addresses],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.getenv("LEGAL_MCP_HOST", "127.0.0.1"),
                        help="Local IP to listen on; use your LAN IP for remote Studio")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    try:
        ip = ipaddress.ip_address(args.host)
        if ip.version != 4 or not (ip.is_private or ip.is_loopback) or ip.is_unspecified:
            raise ValueError
    except ValueError:
        parser.error("Use 127.0.0.1 or a specific private IPv4 address assigned to this machine")
    mcp.settings.host = args.host
    mcp.settings.port = args.port
    mcp.settings.transport_security = lan_transport_security(args.host, args.port)
    print(f"MCP endpoint: http://{args.host}:{args.port}/mcp", flush=True)
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
