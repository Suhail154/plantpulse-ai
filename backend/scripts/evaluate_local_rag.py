"""Run the local PlantPulse retrieval fixture benchmark (no network or paid APIs)."""
import json
from pathlib import Path

from app.rag_evaluation import evaluate_local_retrieval


def main():
    fixture = Path(__file__).resolve().parents[1] / "evaluation" / "rag_benchmark.json"
    benchmark = json.loads(fixture.read_text(encoding="utf-8"))
    result = evaluate_local_retrieval(benchmark["cases"], benchmark["corpus"], top_k=3)
    print(json.dumps({"benchmark": benchmark["description"], **result}, indent=2))


if __name__ == "__main__":
    main()
