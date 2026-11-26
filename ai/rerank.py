"""
Re-ranking: a second, more careful look at the best search candidates.

Hybrid search compares the question and a passage as two separate summaries (an embedding each, or matching
words). A cross-encoder reads the question and the passage TOGETHER, word against word, so it is much better at
telling the passage that answers the question from one that merely talks about the same topic. It is too slow
to run over a whole library, so it re-orders only the top candidates (about 30). Runs locally on the CPU.
"""
import threading

from django.conf import settings

_model = None
_lock = threading.Lock()


def enabled():
    return bool(getattr(settings, 'RERANK_MODEL', ''))


def _get_model():
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                from sentence_transformers import CrossEncoder
                _model = CrossEncoder(settings.RERANK_MODEL, max_length=512, device='cpu')
    return _model


def scores(query, passages, batch_size=16):
    """Relevance score of each passage for the query (higher is better)."""
    if not passages:
        return []
    return [float(s) for s in _get_model().predict([(query, p) for p in passages], batch_size=batch_size,
                                                   show_progress_bar=False)]
