import argparse
import json
from .core import index, Retriever, answer

def main():
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=["index","search","ask"])
    p.add_argument("question",nargs="?")
    a=p.parse_args()
    if a.action=="index":
        index()
    else:
        if not a.question:p.error("Provide a question")
        r=Retriever()
        try:
            result=r.search(a.question) if a.action=="search" else answer(r,a.question)
            print(json.dumps(result,ensure_ascii=False,indent=2))
        finally:r.q.close()

if __name__=="__main__":main()
