"""Build a read-only preview with the active ABSA pipeline."""
import logging

from app.ml_paths import create_absa_pipeline

SAMPLE_LIMIT = 6
logger = logging.getLogger(__name__)


def preprocess_samples(reviews, *, demo=False):
    if not reviews:
        return []

    try:
        # shortcut: use the pipeline's private splitter until ML exports it publicly.
        pipeline = create_absa_pipeline()
        split_clauses = pipeline._split_into_clauses
    except (ImportError, AttributeError):
        logger.warning("ABSA clause splitter is unavailable", exc_info=True)
        split_clauses = None

    return [
        {
            "cafe_name": review.cafe_name,
            "input_text": review.input_text,
            "is_processed": review.is_processed,
            "clauses": split_clauses(review.input_text) if split_clauses else None,
            "aspects": [
                (result.aspect, result.sentiment)
                for result in pipeline.extract_aspects(review.input_text)
            ] if demo and review.is_processed and split_clauses else [],
        }
        for review in reviews
    ]
