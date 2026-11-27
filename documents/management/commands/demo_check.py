"""
Demo-day check: is everything the demo needs working, and are the demo answers ready?

    python manage.py demo_check            # checks only (two tiny LLM calls)
    python manage.py demo_check --warm     # also asks the demo questions once, so answers come from the cache
    python manage.py demo_check --vision   # also tests the handwriting (vision) model with one small image
    python manage.py demo_check --clear-cache --warm   # after a code change: forget old answers, then warm

Warming does not add anything to anyone's question history. Lookups and comparisons are never cached (a reviewer
can correct a value at any time) but are fast; written answers and searches are cached for six hours, so warm the
cache on the morning of the demo, and ask each demo question as a new question (the cache is per conversation).
"""
import tempfile
import time
from pathlib import Path

import numpy as np
from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from accounts.models import Organization
from ai import clauses, llm
from ai.embeddings import embed_texts
from documents.models import Chunk, Document, DocumentVersion

# the demo path (docs/DEMO.md): (user, question)
DEMO_QUESTIONS = [
    ('demo_manager', 'When was the NDA with Acme signed?'),
    ('demo_manager', 'Which contracts expire in 2027?'),
    ('demo_manager', 'What does the Contract Act say about agreements without consideration?'),
    ('demo_manager', 'When is a contract voidable under the Contract Act?'),
    ('demo_manager', 'Compare the termination notice in all our NDAs'),
    ('demo_manager', 'How do our contracts differ on governing law and expiry?'),
    ('demo_manager', 'Find the lease for the Lahore office'),
    ('demo_manager', 'How much security deposit did Imran Qureshi receive?'),
    ('demo_admin', 'What does the Contract Act say about agreements without consideration?'),
    ('demo_admin', 'Compare the termination notice in all our NDAs'),
    ('demo_employee', 'What is the salary in the employment contract with Hira Ahmed?'),   # access control: not visible
]


class Command(BaseCommand):
    help = 'Check that the demo is ready (and optionally warm the answer cache).'

    def add_arguments(self, parser):
        parser.add_argument('--warm', action='store_true', help='ask the demo questions once to fill the answer cache')
        parser.add_argument('--vision', action='store_true', help='also test the vision (handwriting) model: one API call')
        parser.add_argument('--clear-cache', action='store_true', help='forget cached answers first (e.g. after a code change)')

    def line(self, status, text):
        style = {'ok': self.style.SUCCESS, 'warn': self.style.WARNING, 'FAIL': self.style.ERROR}[status]
        self.stdout.write(style(f'[{status:>4}] ') + text)
        self.failures += status == 'FAIL'

    def handle(self, *args, **opts):
        self.failures = 0
        self.stdout.write('DocuMind demo check\n')

        # database and migrations
        try:
            connection.ensure_connection()
            pending = MigrationExecutor(connection).migration_plan(MigrationExecutor(connection).loader.graph.leaf_nodes())
            self.line('FAIL' if pending else 'ok', f'database reachable; {len(pending)} migrations not applied' if pending
                      else 'database reachable, all migrations applied')
        except Exception as exc:
            self.line('FAIL', f'database not reachable ({str(exc)[:120]}). Is the Postgres container running?')
            return

        # demo organization and its documents
        org = Organization.objects.filter(name__startswith='Khan & Associates').first()
        if not org:
            self.line('FAIL', 'demo organization missing: run  python manage.py seed_demo')
            return
        docs = Document.objects.filter(organization=org, is_archived=False)
        ready = docs.filter(current_version__status=DocumentVersion.Status.READY).count()
        stuck = DocumentVersion.objects.filter(document__in=docs).exclude(status=DocumentVersion.Status.READY)
        self.line('ok' if ready == docs.count() else 'warn', f'{ready} of {docs.count()} demo documents processed')
        for v in stuck:
            self.line('warn', f'  {v.document.title} v{v.number}: {v.status}' + (f' ({v.error[:80]})' if getattr(v, 'error', '') else ''))

        # worker (only needed for uploads during the demo)
        beat = Path(tempfile.gettempdir()) / 'documind-worker.heartbeat'
        age = time.time() - beat.stat().st_mtime if beat.exists() else None
        if age is None and Path('/.dockerenv').exists():
            self.line('ok', 'worker runs in its own container: its health shows in  docker compose ps')
        else:
            self.line('ok' if age is not None and age < 120 else 'warn',
                  f'worker running (heartbeat {age:.0f} s ago)' if age is not None and age < 120 else
                  'worker not running: uploads will wait. Start it with  python manage.py run_worker')

        # search model: are the stored vectors from the model in use?
        sample = list(Chunk.objects.filter(version__document__in=docs).order_by('id')[:3])
        if sample:
            new = np.array(embed_texts([f'{c.section_path}\n{c.text}' if c.section_path else c.text for c in sample]))
            old = np.array([list(c.embedding) for c in sample])
            sim = float((new * old).sum(axis=1).min())
            self.line('ok' if sim > 0.98 else 'FAIL',
                      f'search model {Path(str(settings.EMBEDDING_MODEL)).name}: stored vectors match' if sim > 0.98 else
                      f'stored vectors were made with another search model (similarity {sim:.2f}): run  python manage.py reembed')
        self.line('ok' if clauses.is_available() else 'warn',
                  'clause model loaded' if clauses.is_available() else 'clause model missing (ml/models/clause-classifier): clause labels off')

        # language models: one tiny call to each provider
        for label, provider, model in (('main', settings.LLM_PROVIDER, settings.LLM_MODEL),
                                       ('fallback', settings.LLM_FALLBACK_PROVIDER, settings.LLM_FALLBACK_MODEL)):
            if not provider or not llm.is_configured(provider):
                self.line('warn' if label == 'fallback' else 'FAIL', f'{label} language model not configured')
                continue
            t = time.perf_counter()
            try:
                llm.chat([{'role': 'user', 'content': 'Reply with the single word OK.'}], provider=provider, model=model,
                         max_tokens=64, retries=2, deadline=25)
                self.line('ok', f'{label} language model {provider}/{model} answers ({time.perf_counter() - t:.1f} s)')
            except llm.LLMError as exc:
                self.line('FAIL' if label == 'main' else 'warn', f'{label} language model {provider}/{model}: {str(exc)[:140]}')

        if opts['vision']:
            from PIL import Image, ImageDraw
            img = Image.new('RGB', (420, 90), 'white')
            ImageDraw.Draw(img).text((20, 30), 'Receipt of Security Deposit', fill='black')
            try:
                text = llm.vision_transcribe(img)
                self.line('ok' if 'deposit' in text.lower() else 'warn', f'vision model {settings.VISION_MODEL} read: {text.strip()[:60]!r}')
            except llm.LLMError as exc:
                self.line('FAIL', f'vision model {settings.VISION_MODEL}: {str(exc)[:140]}')

        if opts['clear_cache']:
            from django.core.cache import cache
            cache.clear()
            self.line('ok', 'answer cache cleared')

        if opts['warm']:
            from assistant import engine
            self.stdout.write('\nWarming the demo answers (nothing is saved to history):')
            for username, question in DEMO_QUESTIONS:
                user = User.objects.filter(username=username).first()
                if not user:
                    self.line('warn', f'user {username} missing')
                    continue
                t = time.perf_counter()
                try:
                    out = engine.answer(user, question)
                    unavailable = out['answer'].startswith('The language model is unavailable')
                    self.line('warn' if unavailable else 'ok',
                              f'{username:13s} {out["intent"]:9s} {time.perf_counter() - t:5.1f} s  {question}')
                except Exception as exc:
                    self.line('FAIL', f'{username} {question}: {str(exc)[:120]}')
                time.sleep(2)   # stay under the free-tier rate limits

        self.stdout.write('\n' + (self.style.SUCCESS('Ready for the demo.') if not self.failures else
                                  self.style.ERROR(f'{self.failures} problem(s) to fix before the demo.')))
