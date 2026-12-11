"""Benchmark an already configured server with a representative Android session."""
import argparse
import json
import math
import time
from pathlib import Path
from urllib.request import Request, urlopen

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("session", type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:8765/recommend")
    parser.add_argument("--warm-runs", type=int, default=40)
    args = parser.parse_args()
    if args.warm_runs < 1:
        parser.error("--warm-runs must be positive")
    payload = args.session.read_bytes()
    warm = []
    for i in range(args.warm_runs + 1):
        req = Request(args.url, data=payload, headers={"Content-Type":"application/json"})
        start = time.perf_counter()
        with urlopen(req, timeout=25) as response:
            body = json.load(response)
        elapsed = (time.perf_counter() - start) * 1000
        print(json.dumps({"run":i, "http_ms":round(elapsed,2), "stages_ms":body["timings_ms"],
                          "calls":body["calls"], "warnings":body["warnings"]}))
        if body.get("degraded") or not body["offers"]:
            raise SystemExit("Successful live recommendations required for this benchmark")
        if max(body["timings_ms"].get(k,0) for k in ("location","preference","menu","set","ranking","validator")) >= 5000:
            raise SystemExit("Node exceeded 5 seconds")
        if i == 0:
            first = elapsed
        else:
            warm.append(elapsed)
    p95 = sorted(warm)[math.ceil(.95*len(warm))-1]
    print(f"First request {first:.2f} ms, warm p95 {p95:.2f} ms")
    if first >= 25000 or p95 >= 10000:
        raise SystemExit("Latency budget exceeded")

if __name__ == "__main__":
    main()
