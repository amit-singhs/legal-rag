"""Small retrieval smoke benchmark. Extend this with expert-labeled examples."""
import argparse
import json
from .core import Retriever, answer, OUTPUT

CASES=[
("I have to pay for damage after driving dangerously on a public road","motor vehicles", "184"),
("A person takes another person's movable property dishonestly without consent","bharatiya nyaya","303"),
("Someone has intentionally caused the death of another person","bharatiya nyaya","103"),
("An agreement made by coercion is voidable by the affected party","indian contract","19"),
("How can I request information from a public authority under RTI?","right to information","6"),
("A cheque is returned unpaid for insufficient funds","negotiable instruments","138"),
]
NEGATIVES=["How do I bake a chocolate cake?","What is the weather on Mars today?","How does photosynthesis work in a leaf?"]

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--agent",action="store_true",help="Also run mimOE response and no-match checks")
    args=parser.parse_args()
    retriever=Retriever()
    reports=[]
    try:
        for question,title,section in CASES:
            hits=retriever.search(question)
            match=next((i+1 for i,c in enumerate(hits) if title in c["title"].lower().replace("_"," ") and c["label"]==section),None)
            row=dict(question=question,expected=[title,section],rank=match,top=[(c["title"],c["label"],c["rerank_score"]) for c in hits])
            if args.agent: row["answer"]=answer(retriever,question)
            reports.append(row);print(section,match,flush=True)
        if args.agent:
            for question in NEGATIVES:
                result=answer(retriever,question)
                reports.append(dict(question=question,expected_status="no_match",answer=result))
                print(question,result["status"],flush=True)
    finally:retriever.q.close()
    (OUTPUT/"retrieval-evaluation.json").write_text(json.dumps(reports,ensure_ascii=False,indent=2))
    print("Recall@8:",sum(r.get("rank") is not None for r in reports[:len(CASES)]),"/",len(CASES))
if __name__=="__main__":main()
