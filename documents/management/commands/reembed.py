"""
Re-compute the embedding of every stored passage with the current EMBEDDING_MODEL.

Needed after switching the search model (e.g. to the fine-tuned one): questions are embedded with the new model,
so the stored passages must be too, or search would compare vectors from two different models.

    python manage.py reembed            # all passages
    python manage.py reembed --batch 128
"""
import time

from django.conf import settings
from django.core.management.base import BaseCommand

from ai.embeddings import embed_texts
from documents.models import Chunk


class Command(BaseCommand):
    help = 'Re-embed all stored passages with the current embedding model.'

    def add_arguments(self, parser):
        parser.add_argument('--batch', type=int, default=64)

    def handle(self, *args, **opts):
        ids = list(Chunk.objects.order_by('id').values_list('id', flat=True))
        self.stdout.write(f'Re-embedding {len(ids)} passages with {settings.EMBEDDING_MODEL}')
        started, done = time.perf_counter(), 0
        for i in range(0, len(ids), opts['batch']):
            chunks = list(Chunk.objects.filter(id__in=ids[i:i + opts['batch']]))
            # the same text the processing pipeline embeds: section path, then the passage
            vectors = embed_texts([f'{c.section_path}\n{c.text}' if c.section_path else c.text for c in chunks])
            for c, v in zip(chunks, vectors):
                c.embedding = v
            Chunk.objects.bulk_update(chunks, ['embedding'])
            done += len(chunks)
        self.stdout.write(self.style.SUCCESS(f'Done: {done} passages in {time.perf_counter() - started:.0f}s'))
