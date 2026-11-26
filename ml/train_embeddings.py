"""
Fine-tune the search (embedding) model on contracts.

The system searches with all-MiniLM-L6-v2, a general-purpose model. Here it is trained further on CUAD so that a
question about a clause lands closer to the passage that answers it.

Training data, from CUAD contracts that are NOT used by any evaluation (the 60 retrieval-test contracts and the
answer-test contracts are held out):
  query     CUAD's own description of a clause type, e.g. "Which state/country's law governs the interpretation
            of the contract?"  (the retrieval test asks its own, differently worded questions)
  positive  the chunk of the contract that contains the lawyers' marked text, chunked exactly as the app does
  negative  the most similar chunk of the same contract that does NOT contain it (a "hard negative", mined with
            the base model), so the model learns fine distinctions inside one contract
Loss: multiple-negatives ranking (every other passage in the batch also counts as a negative).
The model keeps 384 dimensions, so the database column does not change; after training, the stored chunks are
re-embedded with `python manage.py reembed`.

    python ml/train_embeddings.py                 # trains on CPU, ~40-90 min
    python ml/train_embeddings.py --max-pairs 2000 --epochs 1   # quick check
"""
import argparse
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

from evaluation import cuad  # noqa: E402
from evaluation.common import overlap  # noqa: E402
from documents.pipeline.chunking import chunk_pages  # noqa: E402

OUT = ROOT / 'ml' / 'models' / 'embed-cuad-minilm'
RUNS = ROOT / 'ml' / 'runs'


def held_out_titles():
    """Contracts used by the retrieval (EV-2) and answer (EV-6) evaluations never appear in training."""
    return {c['title'] for c in cuad.sample(60, 11)} | {c['title'] for c in cuad.sample(30, 21)}


def descriptions():
    """category -> CUAD's natural-language description, e.g. 'Governing Law' -> 'Which state/country's law ...'"""
    data = json.loads(cuad.ensure_downloaded().read_text(encoding='utf-8'))['data']
    out = {}
    for q in data[0]['paragraphs'][0]['qas']:
        cat = q['id'].split('__')[-1]
        m = re.search(r'Details:\s*(.+)$', q['question'])
        out[cat] = m.group(1).strip() if m else cat
    return out


def chunk_texts(text):
    return [f'{c.section_path}\n{c.text}' if c.section_path else c.text for c in chunk_pages(cuad.pages(text))]


def build_triplets(model, max_pairs, seed, max_contracts=None):
    cache = RUNS / f'embed_triplets_seed{seed}.json'
    if cache.exists() and not max_contracts:
        saved = json.loads(cache.read_text(encoding='utf-8'))
        print(f'reusing {len(saved["triplets"])} mined triplets from {cache.name}')
        return [tuple(t) for t in saved['triplets']][:max_pairs], saved['contracts']
    held = held_out_titles()
    desc = descriptions()
    rng = random.Random(seed)
    contracts, seen = [], set()
    for c in cuad.load():
        if c['title'] in held or c['title'] in seen:
            continue
        seen.add(c['title'])
        contracts.append(c)
    rng.shuffle(contracts)
    contracts = contracts[:max_contracts] if max_contracts else contracts
    print(f'{len(contracts)} training contracts ({len(held)} held out for evaluation)')

    triplets = []
    started = time.perf_counter()
    for n, c in enumerate(contracts, 1):
        chunks = chunk_texts(c['text'])
        if len(chunks) < 3:
            continue
        cvecs = model.encode(chunks, batch_size=64, normalize_embeddings=True, show_progress_bar=False)
        for cat, spans in c['gold'].items():
            if not spans or cat not in desc or cat in ('Document Name', 'Parties'):   # these are not clause questions
                continue
            pos = [i for i, t in enumerate(chunks) if any(overlap(s, t) >= 0.6 for s in spans)]
            if not pos:
                continue
            query = desc[cat]
            qv = model.encode(query, normalize_embeddings=True, show_progress_bar=False)
            sims = cvecs @ qv
            # hardest negative: the most similar chunk that does not contain the answer
            negs = [i for i in sims.argsort()[::-1] if i not in pos]
            if not negs:
                continue
            for p in pos[:2]:
                triplets.append((query, chunks[p], chunks[int(negs[0])]))
        if n % 50 == 0:
            print(f'  mined {n}/{len(contracts)} contracts, {len(triplets)} triplets, {time.perf_counter() - started:.0f}s')
    rng.shuffle(triplets)
    if not max_contracts:
        RUNS.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({'contracts': len(contracts), 'triplets': triplets}), encoding='utf-8')
    return triplets[:max_pairs], len(contracts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default='sentence-transformers/all-MiniLM-L6-v2')
    ap.add_argument('--epochs', type=int, default=1)
    ap.add_argument('--batch', type=int, default=32)
    ap.add_argument('--lr', type=float, default=3e-5)
    ap.add_argument('--max-pairs', type=int, default=9000)
    ap.add_argument('--max-len', type=int, default=256)
    ap.add_argument('--seed', type=int, default=13)
    ap.add_argument('--max-contracts', type=int, default=None, help='mine from only this many contracts (quick checks)')
    ap.add_argument('--out', default=str(OUT))
    args = ap.parse_args()

    import torch
    from datasets import Dataset
    from sentence_transformers import SentenceTransformer, SentenceTransformerTrainer, SentenceTransformerTrainingArguments
    from sentence_transformers.losses import MultipleNegativesRankingLoss
    from sentence_transformers.training_args import BatchSamplers

    torch.manual_seed(args.seed)
    model = SentenceTransformer(args.base, device='cpu')
    model.max_seq_length = args.max_len

    t0 = time.perf_counter()
    triplets, n_contracts = build_triplets(model, args.max_pairs, args.seed, args.max_contracts)
    print(f'{len(triplets)} training triplets, mined in {time.perf_counter() - t0:.0f}s')
    ds = Dataset.from_dict({'anchor': [t[0] for t in triplets], 'positive': [t[1] for t in triplets],
                            'negative': [t[2] for t in triplets]})

    targs = SentenceTransformerTrainingArguments(
        output_dir=str(RUNS / 'embed-checkpoints'), num_train_epochs=args.epochs, per_device_train_batch_size=args.batch,
        learning_rate=args.lr, warmup_steps=max(1, int(0.1 * len(triplets) / args.batch)), seed=args.seed,
        batch_sampler=BatchSamplers.NO_DUPLICATES,      # the same clause type twice in a batch would be a false negative
        logging_steps=20, save_strategy='no', report_to=[], use_cpu=True, dataloader_num_workers=0)
    trainer = SentenceTransformerTrainer(model=model, args=targs, train_dataset=ds,
                                         loss=MultipleNegativesRankingLoss(model))
    t1 = time.perf_counter()
    trainer.train()
    secs = time.perf_counter() - t1
    model.save(args.out)
    RUNS.mkdir(parents=True, exist_ok=True)
    info = {'base': args.base, 'out': args.out, 'training_contracts': n_contracts, 'triplets': len(triplets),
            'epochs': args.epochs, 'batch': args.batch, 'lr': args.lr, 'max_len': args.max_len,
            'train_seconds': round(secs), 'created': time.strftime('%Y-%m-%d %H:%M')}
    (RUNS / 'embed_cuad_train.json').write_text(json.dumps(info, indent=2), encoding='utf-8')
    print(f'saved {args.out} after {secs / 60:.1f} min')


if __name__ == '__main__':
    main()
