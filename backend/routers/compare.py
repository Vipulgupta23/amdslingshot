"""Contract comparison API routes."""
import os
import json
import uuid
import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services import ai_service, vector_store

logger = logging.getLogger("pactpilot.routers.compare")

router = APIRouter()

# In-memory comparison store
comparisons = {}
DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "comparisons")
os.makedirs(DATA_DIR, exist_ok=True)


class CompareRequest(BaseModel):
    baseline_doc_id: str
    new_doc_id: str


def _load_doc(doc_id: str) -> Optional[dict]:
    """Load a document from the document store."""
    from routers.document import _load_doc_metadata
    return _load_doc_metadata(doc_id)


def _save_comparison(comp_id: str, data: dict):
    path = os.path.join(DATA_DIR, f"{comp_id}.json")
    with open(path, "w") as f:
        json.dump(data, f, default=str)


def _load_comparison(comp_id: str) -> Optional[dict]:
    if comp_id in comparisons:
        return comparisons[comp_id]
    path = os.path.join(DATA_DIR, f"{comp_id}.json")
    if os.path.exists(path):
        with open(path, "r") as f:
            data = json.load(f)
            comparisons[comp_id] = data
            return data
    return None


@router.post("/compare")
async def compare_contracts(body: CompareRequest):
    """Compare two contracts."""
    baseline = _load_doc(body.baseline_doc_id)
    new_doc = _load_doc(body.new_doc_id)

    if not baseline:
        raise HTTPException(status_code=404, detail="Baseline document not found")
    if not new_doc:
        raise HTTPException(status_code=404, detail="New document not found")

    comp_id = str(uuid.uuid4())[:8]

    # Generate comparison overview
    overview = await ai_service.compare_contracts(
        baseline["full_text"],
        new_doc["full_text"],
        baseline["pages"],
        new_doc["pages"],
    )

    # Generate comparison annotations
    annotations = await ai_service.generate_comparison_annotations(
        baseline["full_text"],
        new_doc["full_text"],
    )

    comp_data = {
        "id": comp_id,
        "baseline_doc_id": body.baseline_doc_id,
        "new_doc_id": body.new_doc_id,
        "baseline_filename": baseline["filename"],
        "new_filename": new_doc["filename"],
        "overview": overview,
        "annotations": annotations,
        "baseline_pages": baseline["pages"],
        "new_pages": new_doc["pages"],
        "created_at": datetime.now().isoformat(),
    }

    comparisons[comp_id] = comp_data
    _save_comparison(comp_id, comp_data)

    return {
        "id": comp_id,
        "overview": overview,
        "baseline_filename": baseline["filename"],
        "new_filename": new_doc["filename"],
    }


@router.get("/compare/{comp_id}/overview")
async def get_comparison_overview(comp_id: str):
    """Get comparison overview."""
    comp = _load_comparison(comp_id)
    if not comp:
        raise HTTPException(status_code=404, detail="Comparison not found")

    return {
        "id": comp_id,
        "overview": comp["overview"],
        "baseline_filename": comp["baseline_filename"],
        "new_filename": comp["new_filename"],
    }


@router.get("/compare/{comp_id}/annotations")
async def get_comparison_annotations(comp_id: str):
    """Get comparison clause-by-clause annotations."""
    comp = _load_comparison(comp_id)
    if not comp:
        raise HTTPException(status_code=404, detail="Comparison not found")

    return {
        "id": comp_id,
        "annotations": comp.get("annotations", []),
        "baseline_pages": comp.get("baseline_pages", []),
        "new_pages": comp.get("new_pages", []),
        "baseline_filename": comp["baseline_filename"],
        "new_filename": comp["new_filename"],
    }
