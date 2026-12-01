"""
Answer check: after a written answer is finished, every statement that cites a source is compared with the
passage it cites, the same idea as the second check on extracted record fields.

The answering model is asked to cite each statement, but a citation alone does not prove the passage says it: a
model can attach [2] to a sentence that adds a number, a condition or a conclusion the passage does not contain.
Here a separate call reads each cited statement next to its passages and says whether they support it. Statements
that are not supported are shown under the answer, so a reader knows exactly which part to verify.
"""
import re

from ai import llm

MAX_CLAIMS = 10
CITE = re.compile(r'\[(\d{1,2})\]')
BULLET = re.compile(r'^\s*(?:[-*•]|\d+[.)])\s+')


def plain_spaces(text):
    """Models sometimes write narrow or non-breaking spaces (U+202F, U+00A0); treat them as ordinary spaces."""
    return (text or '').replace(' ', ' ').replace(' ', ' ')


def is_cite_line(line):
    """True for a line holding only citations, each possibly followed by a short label such as a section number:
    "[3]", "[2][6]", "[2] 25; [6] 25", "[2] Explanation 2; [6] Explanation 2", "[5] (g)–(h)". Such a line
    belongs to the statement above it; it is not a statement itself."""
    s = BULLET.sub('', plain_spaces(line)).strip()
    if not CITE.match(s):
        return False
    labels = [p.strip(' .,;:') for p in CITE.split(s)[2::2]]
    # a label is a reference (it has a number or a bracketed letter), never a short statement such as "Void."
    return all(not p or (len(p) <= 32 and len(p.split()) <= 4 and re.search(r'[\d(]', p)) for p in labels)


def table_cells(line):
    """The cells of a markdown table row, or None if the line is not a table row. A separator row gives []."""
    s = line.strip()
    if not s.startswith('|'):
        return None
    cells = [c.strip() for c in s.strip('|').split('|')]
    return [] if all(re.fullmatch(r':?-{2,}:?', c) or not c for c in cells) else cells


def claims(answer):
    """Statements that cite a source: each sentence or bullet with its [n] markers removed, plus the cited ids.
    A table row is one statement, its cells joined with ': ' (the row's label and what it says)."""
    out, lead, uncited = [], '', ''
    for raw in plain_spaces(answer).splitlines():
        cells = table_cells(raw)
        if cells is not None:
            ids = sorted({int(n) for n in CITE.findall(raw)})
            text = ': '.join(t for t in (CITE.sub('', c).replace('**', '').strip(' ,;') for c in cells) if t)
            if ids and len(text) > 12:
                out.append({'text': re.sub(r'\s{2,}', ' ', text), 'sources': ids})
            lead = uncited = ''
            continue
        bullet = bool(BULLET.match(raw))
        line = re.sub(r'^\s*(?:[-*•]|\d+[.)])\s*', '', raw).strip()
        if not line:
            continue
        if is_cite_line(line):
            # citations on a line of their own belong to the statement just above them
            if uncited:
                out.append({'text': uncited, 'sources': sorted({int(n) for n in CITE.findall(line)})})
                uncited = ''
            continue
        if not CITE.search(line):
            uncited = line.replace('**', '').strip(' ,;') if len(line) > 12 else ''
        else:
            uncited = ''
        if not bullet:
            # a lead-in such as "The agreement may be assigned without consent to:" gives short list items meaning
            lead = re.sub(r'\s*\[\d{1,2}\]', '', line).replace('**', '').strip() if line.rstrip().endswith(':') else ''
        elif lead and len(CITE.sub('', line).split()) < 8:
            line = f'{lead} {line}'
        # split a line into sentences, keeping each sentence's trailing citations with it
        for part in re.split(r'(?<=[.!?])\s+(?=[A-Z“"(])', line):
            ids = sorted({int(n) for n in CITE.findall(part)})
            text = re.sub(r'\s*\[\d{1,2}\]', '', part).replace('**', '').strip(' ,;')
            if ids and len(text) > 12:
                out.append({'text': text, 'sources': ids})
    return out[:MAX_CLAIMS]


def check_answer(answer, texts):
    """texts: {source id: the passage text the model saw}. Returns {'checked', 'unsupported': [...]}, or None
    when there is nothing to check or the check could not run (the answer is shown either way)."""
    every = claims(answer)
    # a citation to a source that was never given (e.g. a section number written as [15]) is wrong by itself
    wrong_ids = [{'text': c['text'][:400], 'sources': c['sources'], 'verdict': 'not_supported',
                  'reason': f"Cites source {', '.join(f'[{i}]' for i in c['sources'] if i not in texts)}, which is not one "
                            f"of the {len(texts)} sources given."} for c in every if any(i not in texts for i in c['sources'])]
    found = [c for c in every if all(i in texts for i in c['sources'])]
    if not found or not llm.is_configured():
        return {'checked': len(wrong_ids), 'unsupported': wrong_ids} if wrong_ids else None
    used = sorted({i for c in found for i in c['sources']})
    passages = '\n\n'.join(f'[{i}] {texts[i][:2500]}' for i in used)
    statements = '\n'.join(f"[S{n}] {c['text']}  (cites {', '.join(f'[{i}]' for i in c['sources'])})"
                           for n, c in enumerate(found, 1))
    prompt = f"""You check an answer written from legal documents. For each statement, read ONLY the passages it
cites and decide:
  "supported"      the cited passages state it (a faithful paraphrase is fine)
  "partly"         the main point is there, but the statement adds something the passages do not say
                   (a number, a time limit, a condition, a party, a conclusion)
  "not_supported"  the cited passages do not say it, or say something different
Do not use general knowledge: a statement that is true in law but not in the cited passages is "not_supported".

PASSAGES:
{passages}

STATEMENTS:
{statements}

Return JSON: {{"results": [{{"id": "S1", "verdict": "supported|partly|not_supported",
"reason": "for partly/not_supported: what the passage actually says, in one short sentence"}}]}}"""
    # The check runs on the second provider when one is configured: a different model checks the answer (more
    # independent), and the answering model's per-minute token quota is left for the next question.
    from django.conf import settings
    fb = settings.LLM_FALLBACK_PROVIDER
    route = ({'provider': fb, 'model': settings.LLM_FALLBACK_MODEL}
             if fb and fb != settings.LLM_PROVIDER and llm.is_configured(fb) else {})
    try:
        out = llm.chat_json([{'role': 'user', 'content': prompt}], max_tokens=900, temperature=0.0, deadline=25, **route)
    except Exception:          # the check is an extra: if it cannot run, the answer is still shown
        return {'checked': len(wrong_ids), 'unsupported': wrong_ids} if wrong_ids else None
    results = out if isinstance(out, list) else (out.get('results') or []) if isinstance(out, dict) else []
    verdicts = {}
    for r in results:
        if not isinstance(r, dict):
            continue
        try:
            verdicts[int(str(r.get('id', '')).upper().lstrip('S'))] = r
        except ValueError:
            continue
    unsupported = []
    for n, c in enumerate(found, 1):
        r = verdicts.get(n) or {}
        verdict = str(r.get('verdict', '')).lower()
        if verdict in ('partly', 'not_supported'):
            unsupported.append({'text': c['text'][:400], 'sources': c['sources'], 'verdict': verdict,
                                'reason': str(r.get('reason') or '')[:300]})
    return {'checked': len(found) + len(wrong_ids), 'unsupported': wrong_ids + unsupported}
