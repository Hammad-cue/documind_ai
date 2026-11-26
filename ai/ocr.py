"""
Printed OCR (Tesseract) and handwriting recognition (vision-language model).

Decision rule per page image:
  1. Run Tesseract and collect its signals (mean word confidence, share of low-confidence words, share of
     word-like tokens, number of words).
  2. If the uploader marked the document as handwritten, send the image to the vision model.
  3. Otherwise the routing rule learned from real pages (ai/ocr_router.json, trained by ml/train_ocr_router.py)
     estimates the chance that Tesseract's reading has more than 10% character errors; at 50% or more the page
     goes to the vision model. Without the learned rule, the fixed rule applies: confidence below
     HANDWRITING_CONFIDENCE_THRESHOLD or fewer than 5 words.
"""
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from . import llm

ROUTER_FILE = Path(__file__).with_name('ocr_router.json')
_router = None


def router():
    """The learned routing rule, or None when it has not been trained."""
    global _router
    if _router is None:
        try:
            _router = json.loads(ROUTER_FILE.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            _router = False
    return _router or None


def signals(words):
    """Tesseract's signals for one page; words = [(text, confidence)]."""
    n = len(words)
    if not n:
        return {'mean_conf': 0.0, 'low_conf_share': 1.0, 'wordlike_share': 0.0, 'log_words': 0.0}
    wordlike = sum(bool(re.fullmatch(r"[A-Za-z][a-z']+|[A-Z]{2,}|\d[\d,./-]*", w.strip('.,;:()"'))) for w, _ in words)
    return {'mean_conf': sum(c for _, c in words) / n, 'low_conf_share': sum(c < 50 for _, c in words) / n,
            'wordlike_share': wordlike / n, 'log_words': math.log1p(n)}


def needs_vision(sig):
    """(decision, explanation) for a page Tesseract has read."""
    r = router()
    if r:
        z = r['intercept'] + sum(c * (sig[f] - m) / s for f, c, m, s in zip(r['features'], r['coef'], r['mean'], r['std']))
        p = 1 / (1 + math.exp(-max(-30.0, min(30.0, z))))
        return p >= 0.5, f'learned rule: {p:.0%} chance Tesseract misread it'
    low = sig['mean_conf'] < settings.HANDWRITING_CONFIDENCE_THRESHOLD or math.expm1(sig['log_words']) < 5
    return low, f'fixed rule: confidence {sig["mean_conf"]:.0f}'


@dataclass
class OcrResult:
    text: str
    source: str            # 'OCR' or 'HANDWRITING'
    confidence: float | None
    tesseract_text: str
    tesseract_confidence: float | None
    note: str = ''


def tesseract_words(image):
    """Tesseract's text and its recognised words with their confidence."""
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = settings.TESSERACT_CMD
    gray = image.convert('L')
    data = pytesseract.image_to_data(gray, output_type=pytesseract.Output.DICT)
    words = [(str(w).strip(), float(c)) for c, w in zip(data['conf'], data['text']) if str(w).strip() and float(c) >= 0]
    return pytesseract.image_to_string(gray).strip(), words


def tesseract(image):
    text, words = tesseract_words(image)
    return text, (sum(c for _, c in words) / len(words) if words else 0.0), len(words)


def read_image(image, force_handwriting=False):
    try:
        t_text, words = tesseract_words(image)
        sig = signals(words)
        t_conf = sig['mean_conf']
    except Exception as exc:  # Tesseract missing or failed
        t_text, sig, t_conf = '', None, None
        tess_error = str(exc)
    else:
        tess_error = ''

    if force_handwriting:
        to_vision, why = True, 'marked as handwritten'
    elif sig is None:
        to_vision, why = True, 'Tesseract unavailable'
    else:
        to_vision, why = needs_vision(sig)
    if to_vision and llm.is_configured(settings.VISION_PROVIDER):
        try:
            text = llm.vision_transcribe(image)
            if not text.strip() and t_text.strip():
                # the vision model returned nothing: Gemini refuses to copy text it has seen published (its
                # "recitation" filter), which happens with statutes and standard contract wording. Keep Tesseract's.
                return OcrResult(t_text, 'OCR', t_conf, t_text, t_conf,
                                 note=f'vision model returned no text ({why}); kept Tesseract output')
            return OcrResult(text, 'HANDWRITING', None, t_text, t_conf,
                             note=f'vision model ({why})' + (f' (tesseract error: {tess_error})' if tess_error else ''))
        except llm.LLMError as exc:
            note = f'vision model failed, kept Tesseract output: {exc}'
            return OcrResult(t_text, 'OCR', t_conf, t_text, t_conf, note=note)
    return OcrResult(t_text, 'OCR', t_conf, t_text, t_conf, note=tess_error or f'Tesseract ({why})')
