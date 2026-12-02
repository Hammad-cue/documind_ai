"""Removing every copy of a permanently deleted document's text.

Deleting the Document row removes its versions, pages, passages, facts and files. Its words can still sit in three
other places, which this module clears:
  1. saved answers in people's question history (the answer text, its cited passages and record rows);
  2. cached answers (up to 6 hours) that quoted it;
  3. cached "what changed" summaries between its versions (up to 30 days).
The question someone typed is theirs and stays; the activity log keeps only the title, by design.
"""
from django.core.cache import cache
from django.db import connection
from django.db.models import Q
from django.utils import timezone

from assistant.models import Query


def _mentions(items, document_id):
    return any(isinstance(i, dict) and i.get('document_id') == document_id for i in items or [])


def redact_history(organization_id, document_id, title):
    """Blank out saved answers that quoted the document. Returns how many answers were changed."""
    note = (f'_This answer quoted “{title}”, which was permanently deleted on '
            f'{timezone.localdate():%d %b %Y}, so it has been removed. Ask again for an answer from the documents '
            f'that remain._')
    hits = Query.objects.filter(conversation__organization_id=organization_id).filter(
        Q(sources__contains=[{'document_id': document_id}]) | Q(results__contains=[{'document_id': document_id}])
        | Q(scope_document_ids__contains=[document_id]))
    changed = 0
    for q in hits:
        q.answer = note
        q.sources = [s for s in q.sources or [] if not (isinstance(s, dict) and s.get('document_id') == document_id)]
        q.results = [r for r in q.results or [] if not (isinstance(r, dict) and r.get('document_id') == document_id)]
        plan = dict(q.plan or {})
        plan.pop('check', None)                 # the answer check quotes statements from the answer
        plan['redacted'] = True
        q.plan = plan
        q.save(update_fields=['answer', 'sources', 'results', 'plan'])
        changed += 1
    return changed


def _cache_keys(prefix):
    """Keys (as the app uses them) in the database cache that start with `prefix`."""
    table = cache._table if hasattr(cache, '_table') else None
    if not table:
        return []
    with connection.cursor() as c:
        c.execute(f'SELECT cache_key FROM {connection.ops.quote_name(table)} WHERE cache_key LIKE %s',
                  [f'%:{prefix}%'])
        stored = [r[0] for r in c.fetchall()]
    return [k.split(':', 2)[2] for k in stored if k.count(':') >= 2]     # ':1:answer:...' -> 'answer:...'


def purge_caches(document_id, version_ids):
    removed = 0
    for key in _cache_keys('answer:'):
        out = cache.get(key)
        if isinstance(out, dict) and (_mentions(out.get('sources'), document_id)
                                      or _mentions(out.get('results'), document_id)):
            cache.delete(key)
            removed += 1
    ids = {str(v) for v in version_ids}
    for key in _cache_keys('change-summary:'):
        parts = key.split(':')
        if len(parts) == 3 and (parts[1] in ids or parts[2] in ids):
            cache.delete(key)
            removed += 1
    return removed


def forget_document(document):
    """Call before deleting the Document row."""
    version_ids = list(document.versions.values_list('id', flat=True))
    answers = redact_history(document.organization_id, document.pk, document.title)
    cached = purge_caches(document.pk, version_ids)
    return {'answers_removed': answers, 'cache_entries_removed': cached}
