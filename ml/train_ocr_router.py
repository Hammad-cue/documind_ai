"""
Real handwriting: test the page readers and train the rule that decides which reader a scanned page goes to.

A page without a text layer is read by Tesseract first. Today it is sent to the vision model when Tesseract's mean
word confidence is below 70 (or it finds fewer than 5 words). Here that rule is learned from real pages instead:

  pages   80 real handwritten pages (SMHD, student handwriting, with transcripts)
          40 printed pages made to look scanned (contract text from CUAD, rotated, blurred, noisy, JPEG-compressed)
  reading every page is read by Tesseract and by the vision model and scored against the true text (CER)
  label   "send to the vision model" when Tesseract's character error rate is above 10%
  model   logistic regression on four signals Tesseract gives for free: mean word confidence, share of
          low-confidence words, share of word-like tokens, number of words (log)
  test    5-fold cross-validation: average error of the text the system would keep, and how many pages go to
          the (paid, rate-limited) vision model, compared with never / always / the fixed rule

Also reads 60 real handwritten lines from IAM with both readers. Vision results are cached in ml/runs, so a re-run
does not spend the API quota again. The learned rule is written to ai/ocr_router.json, which ai/ocr.py uses.

    python ml/get_handwriting_data.py      # once
    python ml/train_ocr_router.py
"""
import argparse
import io
import json
import os
import random
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'backend.settings')
import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402

from ai import llm, ocr  # noqa: E402
from evaluation import cuad  # noqa: E402
from evaluation.common import save  # noqa: E402
from evaluation.eval_handwriting import cer, wer  # noqa: E402

DATA = ROOT / 'ml' / 'data' / 'handwriting_real'
PRINTED = ROOT / 'ml' / 'data' / 'printed_scans_synth'
CACHE = ROOT / 'ml' / 'runs' / f"ocr_router_cache_{re.sub(r'[^a-z0-9]+', '-', settings.VISION_MODEL.lower())}.json"
ROUTER = ROOT / 'ai' / 'ocr_router.json'
BAD = 0.10          # a reading with more than 10% character errors is not good enough to keep
FEATURES = ['mean_conf', 'low_conf_share', 'wordlike_share', 'log_words']


def smhd_reference(text):
    """SMHD marks crossed-out words with '#'; nobody can read them, so they are not part of the true text."""
    return ' '.join(w for w in text.split() if '#' not in w)


def make_printed(n, seed=5):
    """Printed contract pages made to look like scans (the routing rule must also learn to keep these on Tesseract)."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    PRINTED.mkdir(parents=True, exist_ok=True)
    if len(list(PRINTED.glob('*.png'))) >= n:
        return
    rng = random.Random(seed)
    fonts = [f for f in ('times.ttf', 'arial.ttf', 'cour.ttf', 'georgia.ttf', 'calibri.ttf') if Path('C:/Windows/Fonts', f).exists()]
    texts = [c['text'] for c in cuad.sample(n, seed=99)]
    for i in range(n):
        font = ImageFont.truetype(str(Path('C:/Windows/Fonts', fonts[i % len(fonts)])), rng.randint(26, 34))
        words, lines, line = re.sub(r'\s+', ' ', texts[i][rng.randint(0, 3000):]).split(' ')[:420], [], ''
        for w in words:
            if font.getlength(line + ' ' + w) > 1500:
                lines.append(line.strip())
                line = w
            else:
                line += ' ' + w
            if len(lines) >= 34:
                break
        # a third each of clean, worn and poor scans (faint ink, blur, noise, heavy compression), so the rule sees
        # printed pages that Tesseract starts to misread, not only easy ones
        level = i % 3
        img = Image.new('L', (1700, 2200), rng.randint(200, 250) if level == 2 else rng.randint(225, 250))
        draw = ImageDraw.Draw(img)
        for k, ln in enumerate(lines):
            draw.text((100, 110 + k * 58), ln, font=font, fill=rng.randint(90, 150) if level == 2 else rng.randint(10, 60))
        blur = (rng.uniform(0.4, 0.9), rng.uniform(1.0, 1.6), rng.uniform(1.6, 2.4))[level]
        img = img.rotate(rng.uniform(-1.5, 1.5) * (1 + level), expand=False, fillcolor=240).filter(ImageFilter.GaussianBlur(blur))
        img = Image.blend(img.convert('RGB'), Image.effect_noise(img.size, rng.randint(15, 35)).convert('RGB'),
                          (rng.uniform(0.04, 0.08), rng.uniform(0.08, 0.14), rng.uniform(0.14, 0.22))[level])
        buf = io.BytesIO()
        img.save(buf, 'JPEG', quality=(rng.randint(50, 70), rng.randint(30, 45), rng.randint(15, 25))[level])
        Image.open(buf).save(PRINTED / f'printed_{i + 1:02d}.png')
        (PRINTED / f'printed_{i + 1:02d}.txt').write_text('\n'.join(lines), encoding='utf-8')


def tesseract_signals(image):
    """Tesseract's text plus the signals the routing rule uses: the same code the app runs (ai/ocr.py)."""
    text, words = ocr.tesseract_words(image)
    return text, ocr.signals(words)


def read_pages(pause):
    from PIL import Image
    cache = json.loads(CACHE.read_text(encoding='utf-8')) if CACHE.exists() else {}
    pages = [(p, 'handwritten', smhd_reference(p.with_suffix('.txt').read_text(encoding='utf-8', errors='replace')))
             for p in sorted((DATA / 'smhd').glob('*.jpg'))]
    pages += [(p, 'printed', p.with_suffix('.txt').read_text(encoding='utf-8')) for p in sorted(PRINTED.glob('*.png'))]
    rows = []
    for n, (path, kind, ref) in enumerate(pages, 1):
        image = Image.open(path)
        t0 = time.perf_counter()
        t_text, sig = tesseract_signals(image)
        t_ms = (time.perf_counter() - t0) * 1000
        key = f'{kind}/{path.name}'
        if cache.get(key) is None:          # not read yet, or the vision call failed last time
            try:
                t1 = time.perf_counter()
                cache[key] = {'text': llm.vision_transcribe(image), 'ms': round((time.perf_counter() - t1) * 1000)}
            except llm.LLMError as exc:
                print(f'  vision failed on {path.name}: {str(exc)[:120]}')
                cache[key] = None
            CACHE.parent.mkdir(parents=True, exist_ok=True)
            CACHE.write_text(json.dumps(cache), encoding='utf-8')
            time.sleep(pause)
        v = cache.get(key)
        blocked = bool(v) and not v['text'].strip()
        # what the app keeps when the vision model is asked: its text, or Tesseract's when it returned nothing
        kept = (t_text if blocked else v['text']) if v else None
        row = {'file': path.name, 'kind': kind, **{k: round(v_, 4) for k, v_ in sig.items()},
               'tesseract_cer': round(cer(ref, t_text), 4), 'tesseract_wer': round(wer(ref, t_text), 4), 'tesseract_ms': round(t_ms),
               'vision_cer': round(cer(ref, kept), 4) if v else None, 'vision_wer': round(wer(ref, kept), 4) if v else None,
               'vision_blocked': blocked, 'vision_ms': v['ms'] if v else None}
        rows.append(row)
        print(f"{n:3d}/{len(pages)} {kind:11s} {path.name:16s} tesseract CER {row['tesseract_cer']:.3f} (conf {sig['mean_conf']:.0f}) "
              f"| vision CER {row['vision_cer'] if row['vision_cer'] is not None else 'n/a'}", flush=True)
    return rows


def read_iam_lines(n, pause):
    import pandas as pd
    from PIL import Image
    cache = json.loads(CACHE.read_text(encoding='utf-8')) if CACHE.exists() else {}
    df = pd.read_parquet(DATA / 'iam' / 'test.parquet').sample(n=n, random_state=3)
    rows = []
    for i, (_, r) in enumerate(df.iterrows(), 1):
        image = Image.open(io.BytesIO(r['image']['bytes'])).convert('RGB')
        ref = r['text']
        t_text, _ = tesseract_signals(image)
        key = f'iam/{r.name}'
        if cache.get(key) is None:          # not read yet, or the vision call failed last time
            try:
                cache[key] = {'text': llm.vision_transcribe(image), 'ms': 0}
            except llm.LLMError as exc:
                print(f'  vision failed on IAM line {r.name}: {str(exc)[:120]}')
                cache[key] = None
            CACHE.write_text(json.dumps(cache), encoding='utf-8')
            time.sleep(pause)
        v = cache.get(key)
        rows.append({'line': int(r.name), 'tesseract_cer': round(cer(ref, t_text), 4), 'tesseract_wer': round(wer(ref, t_text), 4),
                     'vision_cer': round(cer(ref, v['text']), 4) if v else None, 'vision_wer': round(wer(ref, v['text']), 4) if v else None})
        if i % 10 == 0:
            print(f'  IAM lines {i}/{n}', flush=True)
    return rows


def evaluate_rules(rows):
    """Compare routing rules with 5-fold cross-validation. Returns the summary and the final fitted rule."""
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import StratifiedKFold

    rows = [r for r in rows if r['vision_cer'] is not None]
    X = np.array([[r[f] for f in FEATURES] for r in rows])
    y = np.array([r['tesseract_cer'] > BAD for r in rows])
    t_cer = np.array([r['tesseract_cer'] for r in rows])
    v_cer = np.array([r['vision_cer'] for r in rows])
    words = np.expm1(X[:, 3])

    def score(route):
        kept = np.where(route, v_cer, t_cer)
        return {'mean_cer': round(float(kept.mean()), 4), 'pages_over_10pct': int((kept > BAD).sum()),
                'vision_calls': int(route.sum()), 'vision_share': round(float(route.mean()), 3),
                'wrong_routes': int((route != y).sum())}

    learned = np.zeros(len(rows), dtype=bool)
    for train, test in StratifiedKFold(5, shuffle=True, random_state=0).split(X, y):
        model = LogisticRegression(max_iter=1000, class_weight='balanced').fit(_scale(X[train], X[train]), y[train])
        learned[test] = model.predict(_scale(X[test], X[train]))
    rules = {
        'never (Tesseract only)': np.zeros(len(rows), dtype=bool),
        'always (vision model only)': np.ones(len(rows), dtype=bool),
        'fixed rule (confidence < 70 or < 5 words)': (X[:, 0] < 70) | (words < 5),
        'learned rule (cross-validated)': learned,
        'best possible (knows the errors)': y,
    }
    summary = {name: score(route) for name, route in rules.items()}
    final = LogisticRegression(max_iter=1000, class_weight='balanced').fit(_scale(X, X), y)
    mean, std = X.mean(axis=0), X.std(axis=0) + 1e-9
    router = {'features': FEATURES, 'mean': mean.round(6).tolist(), 'std': std.round(6).tolist(),
              'coef': final.coef_[0].round(6).tolist(), 'intercept': round(float(final.intercept_[0]), 6),
              'trained_on': f"{int((~y).sum())} pages Tesseract reads well, {int(y.sum())} it does not",
              'created': time.strftime('%Y-%m-%d')}
    return summary, router


def _scale(X, ref):
    mean, std = ref.mean(axis=0), ref.std(axis=0) + 1e-9
    return (X - mean) / std


def mean_of(rows, key):
    vals = [r[key] for r in rows if r.get(key) is not None]
    return round(sum(vals) / len(vals), 4) if vals else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--printed', type=int, default=40)
    ap.add_argument('--iam', type=int, default=60)
    ap.add_argument('--pause', type=float, default=6.5, help='seconds between vision calls (free-tier rate limit)')
    args = ap.parse_args()
    if not llm.is_configured(settings.VISION_PROVIDER):
        raise SystemExit('No vision model configured')
    make_printed(args.printed)
    rows = read_pages(args.pause)
    iam = read_iam_lines(args.iam, args.pause)
    summary, router = evaluate_rules(rows)
    for name, s in summary.items():
        print(f'{name:45s} mean CER {s["mean_cer"]:.3f}  pages >10% {s["pages_over_10pct"]:3d}  vision calls {s["vision_calls"]:3d}')
    # the app only switches to the learned rule if it beats the fixed rule on unseen pages: lower error, no more calls
    learned, fixed = summary['learned rule (cross-validated)'], summary['fixed rule (confidence < 70 or < 5 words)']
    router['adopted'] = learned['mean_cer'] < fixed['mean_cer'] and learned['vision_calls'] <= fixed['vision_calls']
    if router['adopted']:
        ROUTER.write_text(json.dumps(router, indent=2), encoding='utf-8')
        print(f'learned rule adopted: written to {ROUTER.relative_to(ROOT)}')
    else:
        ROUTER.unlink(missing_ok=True)
        (ROOT / 'ml' / 'runs' / 'ocr_router_candidate.json').write_text(json.dumps(router, indent=2), encoding='utf-8')
        print('learned rule NOT adopted: it does not beat the fixed rule; the app keeps the fixed rule')
    hand = [r for r in rows if r['kind'] == 'handwritten']
    printed = [r for r in rows if r['kind'] == 'printed']
    readers = {
        'smhd_pages': {'pages': len(hand), 'tesseract_cer': mean_of(hand, 'tesseract_cer'), 'tesseract_wer': mean_of(hand, 'tesseract_wer'),
                       'vision_cer': mean_of(hand, 'vision_cer'), 'vision_wer': mean_of(hand, 'vision_wer'),
                       'vision_ms': mean_of(hand, 'vision_ms'), 'tesseract_ms': mean_of(hand, 'tesseract_ms'),
                       'vision_failures': sum(r['vision_cer'] is None for r in hand), 'vision_returned_nothing': sum(r['vision_blocked'] for r in hand)},
        'iam_lines': {'lines': len(iam), 'tesseract_cer': mean_of(iam, 'tesseract_cer'), 'tesseract_wer': mean_of(iam, 'tesseract_wer'),
                      'vision_cer': mean_of(iam, 'vision_cer'), 'vision_wer': mean_of(iam, 'vision_wer'),
                      'vision_failures': sum(r['vision_cer'] is None for r in iam)},
        'printed_scans': {'pages': len(printed), 'tesseract_cer': mean_of(printed, 'tesseract_cer'), 'vision_cer': mean_of(printed, 'vision_cer'),
                          'vision_returned_nothing': sum(r['vision_blocked'] for r in printed)},
    }
    print(json.dumps(readers, indent=1))
    save('handwriting_real', {'vision_model': f'{settings.VISION_PROVIDER}/{settings.VISION_MODEL}', 'readers': readers,
                              'routing': summary, 'router': router, 'pages': rows, 'iam_lines': iam})


if __name__ == '__main__':
    main()
