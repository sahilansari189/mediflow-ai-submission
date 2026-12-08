import argparse
import json
import os
from time import perf_counter

import httpx
import numpy as np


def benchmark(url, count):
    with httpx.Client(base_url=url, timeout=60.) as client:
        response = client.post("/auth/login", json={
            "email": os.getenv("BENCHMARK_EMAIL", "admin@mediflow.demo"),
            "password": os.getenv("DEMO_PASSWORD", "MediFlowDemo!42"),
        })
        response.raise_for_status()
        client.headers["Authorization"] = "Bearer " + response.json()["access_token"]
        results = {}
        for endpoint in ("/dashboard/overview", "/inventory?limit=25",
                         "/predictions/stockouts?facility_id=1&medicine_id=1",
                         "/forecasts?facility_id=1&medicine_id=1&horizon=30"):
            client.get(endpoint).raise_for_status()
            timings = []
            for _ in range(count):
                start = perf_counter()
                client.get(endpoint).raise_for_status()
                timings.append((perf_counter() - start) * 1000)
            results[endpoint] = dict(zip(("p50_ms", "p95_ms", "p99_ms"), map(lambda v: round(v, 2), np.percentile(timings, [50, 95, 99]))))
        return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000/api/v1")
    parser.add_argument("--requests", type=int, default=35, choices=range(1, 121), metavar="1–120")
    args = parser.parse_args()
    print(json.dumps(benchmark(args.url, args.requests), indent=2))
