"""Small, offline retrieval evaluation helpers for PlantPulse's local RAG baseline."""
from types import SimpleNamespace

from app.rag_service import rank_local_chunks


def evaluate_local_retrieval(cases: list[dict], corpus: list[dict], top_k: int = 5) -> dict:
    """Evaluate retrieval against labelled fixture document IDs, not industrial accuracy."""
    if top_k < 1:
        raise ValueError("top_k must be at least 1")
    if not cases:
        raise ValueError("At least one evaluation case is required")
    rows = [
        (SimpleNamespace(content=item["content"]), SimpleNamespace(id=item["document_id"]))
        for item in corpus
    ]
    precision_total = recall_total = reciprocal_rank_total = 0.0
    evaluated = 0
    for case in cases:
        relevant = set(case.get("relevant_document_ids", []))
        if not relevant:
            continue
        ranked = rank_local_chunks(case["question"], rows, top_k=top_k)
        retrieved = [document.id for _score, _chunk, document in ranked]
        hits = sum(1 for document_id in retrieved if document_id in relevant)
        precision_total += hits / top_k
        recall_total += hits / len(relevant)
        reciprocal_rank_total += next(
            (1.0 / rank for rank, document_id in enumerate(retrieved, start=1) if document_id in relevant),
            0.0,
        )
        evaluated += 1
    if not evaluated:
        raise ValueError("Evaluation cases must include relevant_document_ids")
    return {
        "evaluated_queries": evaluated,
        "precision_at_k": round(precision_total / evaluated, 4),
        "recall_at_k": round(recall_total / evaluated, 4),
        "mean_reciprocal_rank": round(reciprocal_rank_total / evaluated, 4),
        "k": top_k,
        "note": "Fixture benchmark only; not validated industrial performance.",
    }
