"""Shared source, runner and index locations for the external ML checkout."""
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
ML_DIR = BACKEND_ROOT.parent / "cafind-machine-learning"

ML_SCRIPT = ML_DIR / "scripts" / "run_absa_and_sbert.py"
ML_DATA_DIR = ML_DIR / "data" / "processed"


def _use_ml_checkout():
    source = str(ML_DIR)
    if source not in sys.path:
        sys.path.insert(0, source)


def create_absa_pipeline():
    """Load the same ABSA implementation used by the selected runner."""
    _use_ml_checkout()
    from src.absa_pipeline import ABSAPipeline

    return ABSAPipeline()


def create_semantic_engine():
    """Load SBERT lazily from the selected checkout and use its own index."""
    _use_ml_checkout()
    from src.sbert_embedder import SemanticVibeEngine

    return SemanticVibeEngine(
        embeddings_path=ML_DATA_DIR / "cafe_embeddings.npy",
        id_map_path=ML_DATA_DIR / "cafe_id_map.json",
    )
