"""Run with a *synthetic* demo MCP, not live customer data."""
import argparse
import os
import statistics
import time
import httpx
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--url",default="http://127.0.0.1:8091")
    parser.add_argument("--count",type=int,default=40)
    parser.add_argument("--model",action="store_true",help="Also test natural-language model response.")
    a=parser.parse_args()
    with httpx.Client(base_url=a.url,headers={"Authorization":"Bearer "+os.environ["CHATBOT_TOKEN"]},
                      timeout=120,trust_env=False) as c:
        sid=c.post("/api/session",json={}).json()["session_id"]
        def chat(message):
            t=time.perf_counter()
            r=c.post("/api/chat",json={"session_id":sid,"message":message})
            r.raise_for_status()
            result=r.json()
            return result,round((time.perf_counter()-t)*1000,1)
        cold,wall=chat("list tasks");assert cold["kind"]=="result",cold
        timings=[];walls=[]
        for _ in range(a.count):
            r,w=chat("list tasks");assert r["kind"]=="result",r
            timings.append(r["latency_ms"]);walls.append(w)
        print({"cold_server_ms":cold["latency_ms"],"cold_wall_ms":wall,
               "warm_server_median_ms":statistics.median(timings),
               "warm_server_p95_ms":sorted(timings)[max(0,int(len(timings)*.95)-1)],
               "warm_wall_median_ms":statistics.median(walls),"warm_server_max_ms":max(timings)})
        if a.model:
            for prompt in ["Tell me in one sentence what a CRM does.","ஒரு CRM என்ன செய்யும்? ஒரு வாக்கியத்தில் சொல்லுங்கள்."]:
                r,w=chat(prompt)
                print({"model_result":r,"wall_ms":w})
if __name__=="__main__":main()
