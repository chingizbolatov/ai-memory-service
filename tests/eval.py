"""
Evaluation script for the memory service.

Reads fixtures/scenarios.json, ingests turns, runs probes, prints metrics.
Run inside the container: docker compose exec app python tests/eval.py
Or from host with the service running: python tests/eval.py
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from collections import defaultdict

import httpx

BASE_URL = "http://localhost:8080"
FIXTURES_PATH = Path(__file__).parent.parent / "fixtures" / "scenarios.json"


def load_fixtures() -> dict:
    return json.loads(FIXTURES_PATH.read_text())


def cleanup_user(client: httpx.Client, user_id: str):
    client.delete(f"{BASE_URL}/users/{user_id}")


def ingest_turns(client: httpx.Client, scenario: dict) -> list[dict]:
    results = []
    for turn in scenario["turns"]:
        start = time.monotonic()
        resp = client.post(
            f"{BASE_URL}/turns",
            json={
                "session_id": turn["session_id"],
                "user_id": scenario["user_id"],
                "messages": turn["messages"],
            },
            timeout=60.0,
        )
        elapsed_ms = round((time.monotonic() - start) * 1000)
        assert resp.status_code == 201, f"Turn ingest failed: {resp.status_code} {resp.text}"
        results.append({"turn_id": resp.json()["id"], "latency_ms": elapsed_ms})
    return results


def run_recall_probe(client: httpx.Client, user_id: str, probe: dict) -> dict:
    start = time.monotonic()
    resp = client.post(
        f"{BASE_URL}/recall",
        json={
            "session_id": probe["session_id"],
            "user_id": user_id,
            "query": probe["query"],
        },
        timeout=60.0,
    )
    elapsed_ms = round((time.monotonic() - start) * 1000)
    assert resp.status_code == 200, f"Recall failed: {resp.status_code} {resp.text}"

    data = resp.json()
    context = data["context"].lower()

    # Check expected facts present
    hits = 0
    expected = probe.get("expected_in_context", [])
    for fact in expected:
        if fact.lower() in context:
            hits += 1

    # Check unwanted facts absent (ignore supersession history like "previously ...")
    false_positives = 0
    not_expected = probe.get("expected_not_in_context", [])
    for fact in not_expected:
        fact_lower = fact.lower()
        if fact_lower in context:
            # Check if it only appears in a "previously" clause — that's expected
            # Split context into lines, check if fact appears only in history
            lines = context.split("\n")
            appears_as_primary = False
            for line in lines:
                if fact_lower in line and "previously" not in line:
                    appears_as_primary = True
                    break
            if appears_as_primary:
                false_positives += 1

    recall = hits / len(expected) if expected else 1.0
    precision = 1.0 - (false_positives / len(not_expected)) if not_expected else 1.0

    # Noise rejection: if no expected facts, context should be empty
    is_noise_probe = len(expected) == 0 and len(not_expected) == 0
    noise_rejected = context.strip() == "" if is_noise_probe else None

    return {
        "probe_id": probe["id"],
        "category": probe["category"],
        "recall": recall,
        "precision": precision,
        "noise_rejected": noise_rejected,
        "latency_ms": elapsed_ms,
        "context_snippet": context[:200],
    }


def run_memories_inspection(client: httpx.Client, user_id: str, probe: dict) -> dict:
    resp = client.get(f"{BASE_URL}/users/{user_id}/memories")
    assert resp.status_code == 200
    memories = resp.json()["memories"]

    result = {"probe_id": probe.get("id", "memories"), "category": probe["category"]}

    # Check active memories match expected
    active = [m for m in memories if m["active"]]
    inactive = [m for m in memories if not m["active"]]

    expected_active = probe.get("expected_active", {})
    expected_inactive = probe.get("expected_inactive", {})

    active_hits = 0
    for pred, val in expected_active.items():
        for m in active:
            if m["predicate"] == pred and val.lower() in m["value"].lower():
                active_hits += 1
                break

    inactive_hits = 0
    for pred, val in expected_inactive.items():
        for m in inactive:
            if m["predicate"] == pred and val.lower() in m["value"].lower():
                inactive_hits += 1
                break

    total_checks = len(expected_active) + len(expected_inactive)
    result["supersession_correct"] = (
        (active_hits + inactive_hits) / total_checks if total_checks > 0 else 1.0
    )
    result["active_count"] = len(active)
    result["inactive_count"] = len(inactive)

    return result


def main():
    fixtures = load_fixtures()
    client = httpx.Client()

    all_results = []
    category_scores = defaultdict(list)
    turn_latencies = []
    recall_latencies = []

    print("=" * 70)
    print("MEMORY SERVICE EVAL")
    print("=" * 70)

    for scenario in fixtures["scenarios"]:
        print(f"\n--- Scenario: {scenario['id']} ---")
        print(f"    {scenario['description']}")

        # Cleanup
        cleanup_user(client, scenario["user_id"])

        # Ingest
        turn_results = ingest_turns(client, scenario)
        for tr in turn_results:
            turn_latencies.append(tr["latency_ms"])
            print(f"    Turn {tr['turn_id'][:8]}... ingested ({tr['latency_ms']}ms)")

        # Run probes
        for probe in scenario["probes"]:
            if probe.get("type") == "memories_inspection":
                result = run_memories_inspection(client, scenario["user_id"], probe)
                print(
                    f"    [{probe['category']}] supersession_correct={result['supersession_correct']:.2f} "
                    f"(active={result['active_count']}, inactive={result['inactive_count']})"
                )
                category_scores[probe["category"]].append(result.get("supersession_correct", 0))
            else:
                result = run_recall_probe(client, scenario["user_id"], probe)
                recall_latencies.append(result["latency_ms"])

                status = ""
                if result["noise_rejected"] is not None:
                    status = f"noise_rejected={'YES' if result['noise_rejected'] else 'NO'}"
                else:
                    status = f"recall={result['recall']:.2f} precision={result['precision']:.2f}"

                print(f"    [{probe['category']}] {probe['id']}: {status} ({result['latency_ms']}ms)")

                if result["noise_rejected"] is not None:
                    category_scores["noise_rejection"].append(
                        1.0 if result["noise_rejected"] else 0.0
                    )
                else:
                    category_scores[probe["category"]].append(result["recall"])

            all_results.append(result)

    # Summary
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)

    for cat, scores in sorted(category_scores.items()):
        avg = sum(scores) / len(scores) if scores else 0
        print(f"  {cat:25s}: {avg:.2f}  (n={len(scores)})")

    overall_recall = []
    for cat in ["fact_evolution", "implicit_extraction", "multi_hop", "correction"]:
        if cat in category_scores:
            overall_recall.extend(category_scores[cat])
    avg_recall = sum(overall_recall) / len(overall_recall) if overall_recall else 0

    print(f"\n  {'RECALL@5 (overall)':25s}: {avg_recall:.2f}")

    if turn_latencies:
        turn_latencies.sort()
        p50 = turn_latencies[len(turn_latencies) // 2]
        p95 = turn_latencies[int(len(turn_latencies) * 0.95)]
        print(f"  {'turns p50/p95 (ms)':25s}: {p50}/{p95}")

    if recall_latencies:
        recall_latencies.sort()
        p50 = recall_latencies[len(recall_latencies) // 2]
        p95 = recall_latencies[int(len(recall_latencies) * 0.95)]
        print(f"  {'recall p50/p95 (ms)':25s}: {p50}/{p95}")

    print("=" * 70)

    # Save results for diffing between versions
    output_path = Path(__file__).parent.parent / "eval_results.json"
    output_path.write_text(
        json.dumps(
            {
                "category_scores": {k: sum(v) / len(v) for k, v in category_scores.items()},
                "overall_recall": avg_recall,
                "results": all_results,
            },
            indent=2,
            default=str,
        )
    )
    print(f"\nResults saved to {output_path}")


if __name__ == "__main__":
    main()
