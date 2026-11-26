"""
Download real handwriting for testing and for training the page-routing rule (git-ignored, ~120 MB).

  SMHD   Student Messy Handwritten Dataset, RMIT University (CC BY-NC 4.0): scanned full pages of student
         handwriting with transcriptions. https://doi.org/10.25439/rmt.24312715.v1
         Mirror used: huggingface.co/datasets/marfberg/Student-Messy-Handwritten-Dataset
  IAM    IAM Handwriting Database, line level, test split (huggingface.co/datasets/Teklia/IAM-line, MIT licence
         on the mirror; the IAM database itself is for non-commercial research).

    python ml/get_handwriting_data.py            # 80 SMHD pages + IAM test lines
    python ml/get_handwriting_data.py --pages 40
"""
import argparse
import csv
import io
from pathlib import Path

from huggingface_hub import hf_hub_download

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'ml' / 'data' / 'handwriting_real'
SMHD = 'marfberg/Student-Messy-Handwritten-Dataset'
IAM = 'Teklia/IAM-line'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pages', type=int, default=80)
    args = ap.parse_args()
    (OUT / 'smhd').mkdir(parents=True, exist_ok=True)
    (OUT / 'iam').mkdir(parents=True, exist_ok=True)
    cache = OUT / '.hf'

    meta = Path(hf_hub_download(SMHD, 'metadata.csv', repo_type='dataset', cache_dir=cache))
    rows = [r for r in csv.DictReader(io.StringIO(meta.read_text(encoding='utf-8'))) if r.get('text', '').strip()]
    print(f'SMHD: {len(rows)} pages have a transcription; taking {min(args.pages, len(rows))}')
    for n, r in enumerate(rows[:args.pages], 1):
        stem = Path(r['file_name']).stem
        img = OUT / 'smhd' / f'{stem}.jpg'
        txt = OUT / 'smhd' / f'{stem}.txt'
        if not img.exists():
            img.write_bytes(Path(hf_hub_download(SMHD, r['file_name'], repo_type='dataset', cache_dir=cache)).read_bytes())
        if not txt.exists():
            txt.write_text(Path(hf_hub_download(SMHD, r['text'], repo_type='dataset', cache_dir=cache)).read_text(encoding='utf-8', errors='replace'),
                           encoding='utf-8')
        if n % 20 == 0:
            print(f'  {n} pages')

    parquet = Path(hf_hub_download(IAM, 'data/test.parquet', repo_type='dataset', cache_dir=cache))
    (OUT / 'iam' / 'test.parquet').write_bytes(parquet.read_bytes())
    print('IAM test lines saved')
    size = sum(f.stat().st_size for f in OUT.rglob('*') if f.is_file() and '.hf' not in f.parts) / 1e6
    print(f'done: {OUT} ({size:.0f} MB, plus the download cache)')


if __name__ == '__main__':
    main()
