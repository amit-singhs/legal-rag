"""Discover mimOE inference devices and select a trusted peer."""
import os
import json
from pathlib import Path
from urllib.parse import urlsplit
import ipaddress
import httpx

INFERENCE="/mimik-ai/openai/v1"

def local_url():
    return os.getenv("MIMOE_URL","http://127.0.0.1:8083"+INFERENCE).rstrip("/")

def auth(key=None):
    return {"Authorization":"Bearer "+(key or os.getenv("MIMOE_API_KEY","1234"))}

def configured_peers():
    config=Path(__file__).resolve().parent.parent/"mesh_peers.json"
    peers=json.loads(config.read_text()) if config.exists() else []
    return [dict(id=p["id"],name=p["name"],url=p["url"].rstrip("/")+INFERENCE,local=False)
            for p in peers]

def discover():
    base=local_url().removesuffix(INFERENCE)
    result=[dict(id="local",name="This machine",url=local_url(),local=True)]
    result.extend(configured_peers())
    try:
        return discover_automatic(base,result)
    except httpx.HTTPError:
        return result

def discover_automatic(base,result):
    with httpx.Client(timeout=5,trust_env=False) as http:
        response=http.get(base+"/mimik-mesh/insight/v1/nodes",params={"type":"linkLocal"},headers=auth())
        response.raise_for_status()
        own=http.get(base+"/mimik-mesh/insight/v1/info",params={"types":"self"},headers=auth())
        own.raise_for_status()
        body=own.json()
        self_id=body.get("self",body.get("data",{}).get("self",{})).get("id")
        for node in response.json().get("data",[]):
            if node.get("id")==self_id or not node.get("id"):continue
            for addr in node.get("addresses",[]):
                endpoint=addr.get("url",{}).get("href","")
                parsed=urlsplit(endpoint)
                try:
                    ip=ipaddress.ip_address(parsed.hostname)
                except ValueError:
                    continue
                if parsed.scheme not in {"http","https"} or not (ip.is_private or ip.is_link_local) or parsed.username or parsed.password or parsed.path not in {"","/"}:
                    continue
                name=node.get("name") or next((x["value"] for x in node.get("attributes",[]) if x.get("name")=="name"),node["id"])
                if not any(p["url"]==endpoint.rstrip("/")+INFERENCE or p["id"]==node["id"] for p in result):
                    result.append(dict(id=node["id"],name=name,url=endpoint.rstrip("/")+INFERENCE,local=False))
                break
    return result

def resolve(node_id):
    if node_id=="local":
        return dict(id="local",name="This machine",url=local_url(),local=True)
    node=next((n for n in configured_peers() if n["id"]==node_id),None)
    if node:return node
    node=next((n for n in discover() if n["id"]==node_id),None)
    if not node:raise ValueError("Selected mimOE peer is no longer available")
    return node

def models_for(node_id,key=None):
    node=resolve(node_id)
    with httpx.Client(timeout=8,trust_env=False) as http:
        response=http.get(node["url"].removesuffix(INFERENCE)+"/mimik-ai/store/v1/models",headers=auth(key))
        response.raise_for_status()
        data=response.json()["data"]
    return [{"id":m["id"],"size":m.get("totalSize")} for m in data if m.get("kind") in {"llm","vlm"} and m.get("readyToUse")]
