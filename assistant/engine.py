"""Executes a routed query and builds the answer + sources the frontend renders."""
import copy
import hashlib
import json
import re

from django.core.cache import cache
from django.db.models import Q

from ai import llm
from documents.models import Chunk, Document, RecordField
from documents.schema import DOC_TYPE_ALIASES, FIELD_LABELS, FIELD_PHRASES, FIELD_TYPES

from . import check, compare, retrieval, router

NOT_FOUND = "I couldn't find anything about that in the documents you have access to."


def _fmt_value(field):
    if field.value_date:
        return field.value_date.strftime('%d %B %Y').lstrip('0')
    return field.value_text


def doc_type_filter(term):
    term = (term or '').lower().strip()
    if not term or term in ('record', 'records', 'contract', 'contracts', 'agreement', 'agreements', 'document'):
        return Q()
    words = {term}
    for key, aliases in DOC_TYPE_ALIASES.items():
        if term == key or term in aliases or any(a in term for a in aliases) or key in term:
            words.update(aliases)
            words.add(key)
    q = Q()
    for w in words:
        q |= Q(doc_type__icontains=w) | Q(title__icontains=w)
    return q


def _source_from_hit(i, hit):
    c = hit.chunk
    doc = c.version.document
    return {
        'id': i, 'type': 'chunk', 'chunk_id': c.id, 'document_id': doc.id, 'document_title': doc.title,
        'version': c.version.number, 'page': c.page_start, 'page_end': c.page_end,
        'section': c.section_path, 'snippet': c.text[:700], 'score': hit.score,
    }


# ---------------- LOOKUP ----------------

def run_lookup(user, plan, document_ids):
    docs = retrieval.scoped_documents(user, document_ids, kinds=[Document.Kind.RECORD])
    if plan.get('doc_type'):
        docs = docs.filter(doc_type_filter(plan['doc_type']))
    if plan.get('party'):
        party = plan['party']
        with_party = RecordField.objects.filter(key='parties', value_text__icontains=party).values('version_id')
        docs = docs.filter(Q(title__icontains=party) | Q(current_version_id__in=with_party))

    field_key = plan.get('field')
    if not field_key and (plan.get('date_from') or plan.get('date_to')):
        field_key = 'expiry_date'
    fields = RecordField.objects.filter(version_id__in=docs.values('current_version_id')) \
        .select_related('version__document')

    if field_key:
        fields = fields.filter(key=field_key)
        if FIELD_TYPES.get(field_key) == 'date':
            if plan.get('date_from'):
                fields = fields.filter(value_date__gte=plan['date_from'])
            if plan.get('date_to'):
                fields = fields.filter(value_date__lte=plan['date_to'])
            fields = fields.order_by('value_date')
    else:
        fields = fields.filter(key__in=['parties', 'signed_date', 'expiry_date'])

    rows = []
    for f in fields[:50]:
        doc = f.version.document
        rows.append({
            'document_id': doc.id, 'document_title': doc.title, 'doc_type': doc.doc_type,
            'field_id': f.id, 'field': f.key, 'label': f.label, 'value': _fmt_value(f),
            'page': f.source_page, 'quote': f.source_quote, 'status': f.status,
            'verified': f.status in (RecordField.Status.VERIFIED, RecordField.Status.CORRECTED),
            'version': f.version.number,
        })
    if not rows:
        return None

    unverified = any(r['status'] == 'NEEDS_REVIEW' for r in rows)
    note = '\n\n_Some values were extracted automatically and have not been verified yet._' if unverified else ''
    if field_key and len({r['document_id'] for r in rows}) == 1 and len(rows) == 1:
        r = rows[0]
        page = f" (page {r['page']})" if r['page'] else ''
        answer = f"The {r['doc_type'] or 'record'} **{r['document_title']}** {FIELD_PHRASES[field_key]} **{r['value']}**{page}."
    else:
        label = FIELD_LABELS.get(field_key, 'key details')
        n_docs = len({r['document_id'] for r in rows})
        answer = f'I found **{n_docs}** matching record(s). {label}:'
    sources = [{'id': i + 1, 'type': 'field', 'document_id': r['document_id'], 'document_title': r['document_title'],
                'version': r['version'], 'page': r['page'], 'page_end': r['page'], 'section': r['label'],
                'snippet': r['quote']} for i, r in enumerate(rows[:10])]
    return answer + note, sources, rows


# ---------------- KNOWLEDGE ----------------

SYSTEM_PROMPT = """You are the research assistant of an organization's legal records system.
Answer ONLY from the numbered sources provided. After every factual statement cite its source like [1] or [2][3].
Cite only the numbers of the sources listed below; section or clause numbers inside a source are not citations.
Quote short exact wording for legal provisions when useful. Be concise and well structured (use short
paragraphs or bullet points). You provide information from documents, not legal advice.
If the sources do not contain the answer, begin your reply with exactly "The documents do not say" and then,
in one or two sentences, mention what related information they do contain (with citations). Never fill the gap
with general knowledge, and do not present a related clause as if it answered the question."""


WHOLE_RECORD_CHARS = 14000     # a record shorter than this is given to the model whole (about 3,500 tokens)
SECTION_CHARS = 3000           # a passage is extended with the rest of its section up to this length ...
CONTEXT_CHARS = 14000          # ... while all passages together stay under this (about 3,500 tokens): the free
                               # Groq tier allows 8,000 tokens a minute, and larger prompts made the next question wait


def whole_record(hits, document_ids):
    """When the question is about one short record (the only selected document, or the clear top match), return
    all its chunks in order, so the model reads the whole record instead of fragments. Otherwise None."""
    top_docs = {h.chunk.version.document_id for h in hits[:3]}
    if document_ids and len(set(document_ids)) == 1:
        target = next((h.chunk.version for h in hits if h.chunk.version.document_id == document_ids[0]), None)
    elif len(top_docs) == 1:
        target = hits[0].chunk.version
    else:
        return None
    if target is None or target.document.kind != Document.Kind.RECORD:
        return None
    chunks = list(Chunk.objects.filter(version=target).select_related('version__document').order_by('sequence'))
    if not chunks or sum(len(c.text) for c in chunks) > WHOLE_RECORD_CHARS:
        return None
    return chunks


def with_section(hits):
    """Each passage plus the rest of its own section when the section was split over several chunks, so a rule
    is not cut off from its exceptions. Returns the text to show the model for each hit."""
    wanted = {(h.chunk.version_id, h.chunk.sequence + d) for h in hits for d in (-1, 1)}
    near = {(c.version_id, c.sequence): c for c in Chunk.objects.filter(
        version_id__in={v for v, _ in wanted}, sequence__in={s for _, s in wanted})}
    texts = []
    room = CONTEXT_CHARS - sum(len(h.chunk.text) for h in hits)   # best passages are extended first
    for h in hits:
        c, text = h.chunk, h.chunk.text
        if c.section_path:
            prev, nxt = near.get((c.version_id, c.sequence - 1)), near.get((c.version_id, c.sequence + 1))
            for other, before in ((prev, True), (nxt, False)):
                if (other and other.section_path == c.section_path and len(other.text) + len(text) <= SECTION_CHARS
                        and len(other.text) <= room):
                    text = other.text + '\n' + text if before else text + '\n' + other.text
                    room -= len(other.text)
        texts.append(text)
    return texts


def prepare_knowledge(user, plan, text, document_ids):
    """Retrieve the passages and build the prompt. Returns (sources, messages, ready_answer, texts):
    ready_answer is set when no LLM call is needed (nothing found, or no LLM configured); texts maps each source
    id to the passage text the model saw (used by the answer check)."""
    hits = retrieval.hybrid_search(user, plan.get('keywords') or text, document_ids, k=8, rerank=True)
    if not hits:
        return [], None, NOT_FOUND, {}
    record = whole_record(hits, document_ids) if llm.is_configured() else None
    if record:
        # the whole short record, in reading order; every chunk is a numbered source
        hits = [retrieval.Hit(c, 0.0, None, None) for c in record]
        texts = [c.text for c in record]
        plan['context'] = f'whole record ({len(record)} passages)'
    else:
        texts = with_section(hits)
    sources = [_source_from_hit(i + 1, h) for i, h in enumerate(hits)]
    if not llm.is_configured():
        top = sources[0]
        return sources, None, f"Most relevant passage, from **{top['document_title']}** (page {top['page']}) [1]:\n\n> {top['snippet'][:500]}", {}
    context = '\n\n'.join(
        f"[{s['id']}] {s['document_title']} — {s['section'] or 'text'} (page {s['page']})\n{t}"
        for s, t in zip(sources, texts))
    messages = [{'role': 'system', 'content': SYSTEM_PROMPT},
                {'role': 'user', 'content': f'SOURCES:\n{context}\n\nQUESTION: {text}'}]
    return sources, messages, None, {s['id']: t for s, t in zip(sources, texts)}


def llm_unavailable(exc):
    return f'The language model is unavailable right now ({exc}). The most relevant passages are listed as sources.'


def run_knowledge(user, plan, text, document_ids):
    sources, messages, ready, texts = prepare_knowledge(user, plan, text, document_ids)
    if ready is not None:
        return ready, sources, []
    try:
        answer = normalize_citations(llm.chat(messages, max_tokens=1000, temperature=0.1, deadline=35))
    except llm.LLMError as exc:
        return llm_unavailable(exc), sources, []
    plan['check'] = check.check_answer(answer, texts)
    return answer, sources, []


def normalize_citations(text):
    """Put citations in the form the app and the answer check expect.

    - Full-width brackets, 【3】, become [3]; narrow and non-breaking spaces become ordinary spaces.
    - A line holding only citations with short labels, such as "[2] Explanation 2; [6] Explanation 2", is moved to
      the end of the statement above it as plain markers, "[2][6]": the source list already names each section,
      and a label line shown on its own reads like a statement (the answer check used to judge it as one)."""
    text = check.plain_spaces(re.sub(r'【\s*(\d{1,2})\s*】', r'[\1]', text or ''))
    out = []
    for line in text.split('\n'):
        prev = next((j for j in range(len(out) - 1, -1, -1) if out[j].strip()), None)
        if prev is not None and check.is_cite_line(line) and not check.table_cells(out[prev]):
            ids = dict.fromkeys(re.findall(r'\[(\d{1,2})\]', line))
            out[prev] = out[prev].rstrip() + ' ' + ''.join(f'[{i}]' for i in ids)
            continue
        out.append(line)
    return '\n'.join(out)


# ---------------- SEARCH ----------------

def run_search(user, plan, text, document_ids):
    query = plan.get('keywords') or text
    hits = retrieval.hybrid_search(user, query, document_ids, k=40, candidates=80)
    best = {}
    for h in hits:
        doc = h.chunk.version.document
        if doc.id not in best or h.score > best[doc.id]['score']:
            best[doc.id] = {'document_id': doc.id, 'document_title': doc.title, 'doc_type': doc.doc_type,
                            'kind': doc.kind, 'page': h.chunk.page_start, 'snippet': h.chunk.text[:300],
                            'score': h.score, 'summary': doc.summary}
    # boost documents whose title / type match the query words
    terms = retrieval.query_terms(query)
    if terms:
        tq = Q()
        for t in terms:
            tq |= Q(title__icontains=t) | Q(doc_type__icontains=t)
        if plan.get('doc_type'):
            tq |= doc_type_filter(plan['doc_type'])
        for doc in retrieval.scoped_documents(user, document_ids).filter(tq)[:20]:
            entry = best.setdefault(doc.id, {'document_id': doc.id, 'document_title': doc.title, 'doc_type': doc.doc_type,
                                             'kind': doc.kind, 'page': 1, 'snippet': doc.summary, 'score': 0,
                                             'summary': doc.summary})
            entry['score'] += 0.05
        # boost documents containing a clause the fine-tuned classifier labelled with a query word
        cq = Q()
        for t in terms:
            if len(t) >= 6:
                cq |= Q(clause_label__icontains=t.rstrip('s'))
        if cq:
            docs = retrieval.scoped_documents(user, document_ids)
            for c in (Chunk.objects.filter(cq, version_id__in=docs.values('current_version_id'))
                      .select_related('version__document')[:30]):
                doc = c.version.document
                entry = best.setdefault(doc.id, {'document_id': doc.id, 'document_title': doc.title, 'doc_type': doc.doc_type,
                                                 'kind': doc.kind, 'page': c.page_start, 'snippet': c.text[:300], 'score': 0,
                                                 'summary': doc.summary})
                if not entry.get('clause'):
                    entry.update(score=entry['score'] + 0.04, clause=c.clause_label, page=c.page_start, snippet=c.text[:300])
    results = sorted(best.values(), key=lambda r: r['score'], reverse=True)[:10]
    if not results:
        return NOT_FOUND, [], []
    answer = f'I found **{len(results)}** document(s) that match.'
    sources = [{'id': i + 1, 'type': 'document', 'document_id': r['document_id'], 'document_title': r['document_title'],
                'page': r['page'], 'page_end': r['page'],
                'section': f"{r['clause']} clause · {r['doc_type']}" if r.get('clause') else r['doc_type'], 'snippet': r['snippet']}
               for i, r in enumerate(results)]
    return answer, sources, results


# ---------------- entry point ----------------

# ---------------- answer cache ----------------
# Identical questions are answered from a cache to save LLM quota. The key includes everything that can
# change the answer: organisation, question, scope, recent turns, and the exact documents *and versions* this
# user may open - so people with different access never share an answer, and a new version invalidates it.
# Record lookups and comparisons are not cached because a reviewer can correct a field at any time.
CACHE_SECONDS = 6 * 3600


def _cache_key(user, text, document_ids, history):
    from documents.access import visible_documents
    visible = sorted(visible_documents(user).values_list('id', 'current_version_id'))
    payload = json.dumps([user.membership.organization_id, ' '.join(text.lower().split()), sorted(document_ids or []),
                          list(history or []), visible], default=str)
    return 'answer:' + hashlib.sha256(payload.encode()).hexdigest()


def _cached(key):
    out = cache.get(key)
    if out:
        out = copy.deepcopy(out)
        out['plan']['cached'] = True
    return out


def _store(key, out):
    if out['intent'] not in ('LOOKUP', 'COMPARE') and not out['answer'].startswith('The language model is unavailable'):
        cache.set(key, out, CACHE_SECONDS)


def answer(user, text, document_ids=None, history=None):
    key = _cache_key(user, text, document_ids, history)
    hit = _cached(key)
    if hit:
        return hit
    out = _answer(user, text, document_ids, history)
    _store(key, out)
    return out


def _answer(user, text, document_ids=None, history=None):
    plan = router.plan_query(text, history)
    intent = plan['intent']
    if intent == 'LOOKUP':
        out = run_lookup(user, plan, document_ids)
        if out is None:  # no stored record matches -> read the documents instead
            plan['fallback'] = 'no matching record fields; answered from document text'
            intent = 'KNOWLEDGE'
            out = run_knowledge(user, plan, text, document_ids)
    elif intent == 'COMPARE':
        out = compare.run(user, plan, text, document_ids)
        if out is None:  # no record matches -> read the documents instead
            plan['fallback'] = 'no matching records to compare; answered from document text'
            intent = 'KNOWLEDGE'
            out = run_knowledge(user, plan, text, document_ids)
    elif intent == 'SEARCH':
        out = run_search(user, plan, text, document_ids)
    else:
        out = run_knowledge(user, plan, text, document_ids)
    answer_text, sources, results = out
    return {'intent': intent, 'plan': plan, 'answer': answer_text, 'sources': sources, 'results': results}


def answer_events(user, text, document_ids=None, history=None):
    """The same answer as answer(), as a stream of events for the UI:
       {'type': 'plan'} -> {'type': 'sources'} -> {'type': 'delta', 'text'}... -> {'type': 'final', ...}
    Written answers arrive piece by piece; lookups and searches arrive as one piece."""
    key = _cache_key(user, text, document_ids, history)
    hit = _cached(key)
    if hit:
        yield {'type': 'plan', 'intent': hit['intent'], 'plan': hit['plan']}
        yield {'type': 'sources', 'sources': hit['sources'], 'results': hit['results']}
        yield {'type': 'delta', 'text': hit['answer']}
        yield {'type': 'final', **hit}
        return
    for event in _answer_events(user, text, document_ids, history):
        if event['type'] == 'final':
            _store(key, {k: v for k, v in event.items() if k != 'type'})
        yield event


def _answer_events(user, text, document_ids=None, history=None):
    plan = router.plan_query(text, history)
    intent = plan['intent']
    yield {'type': 'plan', 'intent': intent, 'plan': plan}

    if intent == 'COMPARE':
        prepared = compare.prepare(user, plan, text, document_ids)
        if prepared is not None:
            intro, sources, rows, messages = prepared
            yield {'type': 'plan', 'intent': intent, 'plan': plan}          # now carries the table's columns
            yield {'type': 'sources', 'sources': sources, 'results': rows}  # the table appears at once
            parts = [intro]
            yield {'type': 'delta', 'text': intro}
            if messages:
                try:
                    first = True
                    for piece in llm.chat_stream(messages, max_tokens=500, temperature=0.1, deadline=30):
                        piece = ('\n\n' + piece) if first else piece
                        first = False
                        parts.append(piece)
                        yield {'type': 'delta', 'text': piece}
                except llm.LLMError:
                    pass         # the table is the answer; the summary is optional
            yield {'type': 'final', 'intent': intent, 'plan': plan, 'answer': ''.join(parts).strip(),
                   'sources': sources, 'results': rows}
            return
        plan['fallback'] = 'no matching records to compare; answered from document text'
        intent = 'KNOWLEDGE'
        yield {'type': 'plan', 'intent': intent, 'plan': plan}

    if intent in ('LOOKUP', 'SEARCH'):
        out = run_lookup(user, plan, document_ids) if intent == 'LOOKUP' else run_search(user, plan, text, document_ids)
        if out is not None:
            answer_text, sources, results = out
            yield {'type': 'sources', 'sources': sources, 'results': results}
            yield {'type': 'delta', 'text': answer_text}
            yield {'type': 'final', 'intent': intent, 'plan': plan, 'answer': answer_text, 'sources': sources, 'results': results}
            return
        plan['fallback'] = 'no matching record fields; answered from document text'
        intent = 'KNOWLEDGE'
        yield {'type': 'plan', 'intent': intent, 'plan': plan}

    sources, messages, ready, texts = prepare_knowledge(user, plan, text, document_ids)
    yield {'type': 'sources', 'sources': sources, 'results': []}
    if ready is not None:
        parts = [ready]
        yield {'type': 'delta', 'text': ready}
    else:
        parts = []
        try:
            for piece in llm.chat_stream(messages, max_tokens=1000, temperature=0.1, deadline=35):
                parts.append(piece)
                yield {'type': 'delta', 'text': piece}
        except llm.LLMError as exc:
            note = llm_unavailable(exc) if not parts else '\n\n_(The answer was cut off because the language model stopped responding.)_'
            parts.append(note)
            yield {'type': 'delta', 'text': note}
    answer_text = normalize_citations(''.join(parts).strip())
    if ready is None and parts and not answer_text.startswith('The language model is unavailable'):
        yield {'type': 'checking'}
        plan['check'] = check.check_answer(answer_text, texts)
    yield {'type': 'final', 'intent': intent, 'plan': plan, 'answer': answer_text, 'sources': sources, 'results': []}
