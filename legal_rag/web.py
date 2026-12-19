"""Local chat UI and read-only legal retrieval API."""
import os
from pathlib import Path
from contextlib import asynccontextmanager
from threading import Lock
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from .core import Retriever, answer
from .mesh import discover, resolve, models_for

@asynccontextmanager
async def lifespan(app):
    app.state.retriever=Retriever()
    app.state.lock=Lock()
    yield
    app.state.retriever.q.close()

app=FastAPI(title="Legal enquiry",lifespan=lifespan)

@app.middleware("http")
async def local_origin(request:Request,call_next):
    # Browser requests must originate from the same local application.
    origin=request.headers.get("origin")
    if origin and origin != str(request.base_url).rstrip("/"):
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail":"Cross-origin request denied"},status_code=403)
    return await call_next(request)

class Question(BaseModel):
    question: str=Field(min_length=3,max_length=4000)
    node: str="local"
    model: str|None=None
    api_key: str|None=None

class NodeRequest(BaseModel):
    node: str="local"
    api_key: str|None=None

@app.get("/api/nodes")
def nodes():
    try:return discover()
    except Exception as exc:raise HTTPException(503,"mimOE mesh discovery unavailable") from exc

@app.post("/api/models")
def model_list(request:NodeRequest):
    try:return models_for(request.node,request.api_key)
    except Exception as exc:raise HTTPException(503,"Cannot list models on selected node") from exc

@app.get("/",response_class=HTMLResponse)
def home():
    return (Path(__file__).parent/"index.html").read_text()

@app.get("/health")
def health():
    return {"status":"ready","index":app.state.retriever.state}

@app.post("/api/search")
def search(q:Question):
    with app.state.lock:
        return app.state.retriever.search(q.question)

@app.post("/api/ask")
def ask(q:Question):
    try:
        with app.state.lock:
            node=resolve(q.node)
            if q.model and q.model not in {m["id"] for m in models_for(q.node,q.api_key)}:
                raise ValueError("Model is not available on selected node")
            result=answer(app.state.retriever,q.question,node["url"],q.model,q.api_key)
            result["inference_node"]=node["name"]
            return result
    except Exception as exc:
        raise HTTPException(503,"Local retrieval or mimOE inference is unavailable. Check server logs.") from exc
