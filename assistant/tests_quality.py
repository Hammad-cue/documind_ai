"""Tests for answer quality: re-ranking, whole-record context, section continuation and the answer check."""
import tempfile
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from assistant import check, engine, retrieval
from documents.models import Chunk, Document
from documents.testutils import OrgFixture, pdf_upload

NO_LLM = dict(PROCESS_INLINE=True, LLM_PROVIDER='none', VISION_PROVIDER='none', LLM_FALLBACK_PROVIDER='',
              MEDIA_ROOT=Path(tempfile.mkdtemp(prefix='docuvault-test-')))


class AnswerCheckTests(TestCase):
    def test_statements_with_citations_are_extracted(self):
        answer = ('Under the Act, an agreement without consideration is void [1]. It is valid if registered and made out '
                  'of natural love and affection [2][3].\n- The handbook repeats the rule [3].\nThis line has no citation.')
        found = check.claims(answer)
        self.assertEqual([c['sources'] for c in found], [[1], [2, 3], [3]])
        self.assertEqual(found[0]['text'], 'Under the Act, an agreement without consideration is void.')

    def test_short_list_items_keep_their_lead_in(self):
        answer = 'A party may assign the agreement without consent to:\n- Any affiliate [2].\n- A purchaser of its assets [2].'
        self.assertEqual([c['text'] for c in check.claims(answer)],
                         ['A party may assign the agreement without consent to: Any affiliate.',
                          'A party may assign the agreement without consent to: A purchaser of its assets.'])

    def test_a_citation_on_its_own_line_belongs_to_the_line_above(self):
        answer = '- The receiving party must keep the information confidential.\n  [3]\n- Information is defined broadly [5].'
        self.assertEqual([(c['text'], c['sources']) for c in check.claims(answer)],
                         [('The receiving party must keep the information confidential.', [3]),
                          ('Information is defined broadly.', [5])])

    def test_unsupported_statements_are_reported(self):
        answer = 'The notice period is 30 days [1]. Either party may also terminate immediately for breach [1].'
        texts = {1: 'Either party may terminate this Agreement by giving thirty (30) days written notice.'}
        reply = {'results': [{'id': 'S1', 'verdict': 'supported'},
                             {'id': 'S2', 'verdict': 'not_supported', 'reason': 'The passage only mentions 30 days notice.'}]}
        with mock.patch.object(check.llm, 'is_configured', return_value=True), \
             mock.patch.object(check.llm, 'chat_json', return_value=reply) as call:
            out = check.check_answer(answer, texts)
        self.assertEqual(out['checked'], 2)
        self.assertEqual([u['text'] for u in out['unsupported']], ['Either party may also terminate immediately for breach.'])
        self.assertIn('thirty (30) days', call.call_args[0][0][0]['content'])

    def test_a_list_reply_or_a_failing_check_never_breaks_the_answer(self):
        texts = {1: 'Either party may terminate this Agreement by giving thirty (30) days written notice.'}
        with mock.patch.object(check.llm, 'is_configured', return_value=True), \
             mock.patch.object(check.llm, 'chat_json', return_value=[{'id': 'S1', 'verdict': 'partly', 'reason': 'x'}]):
            self.assertEqual(len(check.check_answer('Notice is 30 days by email [1].', texts)['unsupported']), 1)
        with mock.patch.object(check.llm, 'is_configured', return_value=True), \
             mock.patch.object(check.llm, 'chat_json', side_effect=ValueError('bad reply')):
            self.assertIsNone(check.check_answer('Notice is 30 days [1].', texts))

    def test_a_citation_to_a_source_that_does_not_exist_is_reported(self):
        texts = {1: 'Coercion is the committing of any act forbidden by the Penal Code.', 2: 'Consent is free when not caused by coercion.'}
        with mock.patch.object(check.llm, 'is_configured', return_value=False):    # no model needed for this
            out = check.check_answer('Coercion is defined in the Act [1][15].', texts)
        self.assertEqual(out['checked'], 1)
        self.assertIn('[15]', out['unsupported'][0]['reason'])

    def test_full_width_citations_are_normalized(self):
        self.assertEqual(engine.normalize_citations('Fraud is defined in section 17【3】 and 【 4 】.'),
                         'Fraud is defined in section 17[3] and [4].')

    def test_citation_lines_with_section_labels_belong_to_the_statement_above(self):
        # as the model wrote it for the demo question, with narrow no-break spaces
        answer = ('- The Act also clarifies that consent freely given is not void merely because the consideration '
                  'is inadequate.  \n  [2] Explanation 2; [6] Explanation 2  \n\n'
                  '- An agreement not enforceable by law is void.  \n  [5] (g)–(h)')
        self.assertEqual([(c['text'], c['sources']) for c in check.claims(answer)],
                         [('The Act also clarifies that consent freely given is not void merely because the '
                           'consideration is inadequate.', [2, 6]),
                          ('An agreement not enforceable by law is void.', [5])])
        fixed = engine.normalize_citations(answer)
        self.assertIn('is inadequate. [2][6]\n', fixed)
        self.assertIn('is void. [5]', fixed)
        self.assertNotIn('Explanation', fixed)

    def test_a_short_statement_after_a_citation_is_not_taken_for_a_label(self):
        self.assertFalse(check.is_cite_line('[2] Void.'))
        self.assertTrue(check.is_cite_line('[2] 25; [6] 25'))
        self.assertEqual(engine.normalize_citations('Such an agreement is void.\n[2] Void.'),
                         'Such an agreement is void.\n[2] Void.')

    def test_a_table_row_is_one_statement_without_its_cell_borders(self):
        answer = ('| Basis | Provision |\n|---|---|\n'
                  '| **Consent caused by coercion** | “The agreement is a contract voidable at the option of the '
                  'party whose consent was so caused.” [8] |')
        self.assertEqual(check.claims(answer),
                         [{'text': 'Consent caused by coercion: “The agreement is a contract voidable at the option '
                                   'of the party whose consent was so caused.”', 'sources': [8]}])
        # a citation line is never merged into a table row
        self.assertEqual(engine.normalize_citations('| a | b [1] |\n[2] 25'), '| a | b [1] |\n[2] 25')

    def test_nothing_to_check_without_citations(self):
        self.assertIsNone(check.check_answer('The documents do not say.', {1: 'x'}))


@override_settings(**NO_LLM)
class ContextTests(TestCase):
    def setUp(self):
        self.f = OrgFixture()
        c = APIClient()
        c.force_authenticate(self.f.manager)
        nda = ['MUTUAL NDA between Khan & Associates and Acme Corp.\n1. Purpose\nA software partnership.',
               '2. Obligations\nThe receiving party shall keep information confidential.\n3. Term\nThis Agreement lasts two years.']
        r = c.post('/api/documents/', {'file': pdf_upload('nda.pdf', nda), 'title': 'NDA - Acme', 'kind': 'RECORD'},
                   format='multipart').json()
        self.nda = Document.objects.get(pk=r['id'])

    @override_settings(RERANK_MODEL='cross-encoder/ms-marco-MiniLM-L-6-v2')
    def test_rerank_reorders_candidates(self):
        from ai.embeddings import embed_texts
        v = self.nda.current_version
        texts = ['The agreement lasts two years.', 'Payment is due within thirty days.', 'Notices must be in writing.']
        for i, (t, e) in enumerate(zip(texts, embed_texts(texts)), 200):
            Chunk.objects.create(version=v, sequence=i, text=t, page_start=1, page_end=1, embedding=e)
        pool = retrieval.hybrid_search(self.f.manager, 'how long does the agreement last', k=30)
        self.assertGreater(len(pool), 2)
        # pretend the cross-encoder prefers the candidate that came last
        with mock.patch.object(retrieval, 'rerank_scores', side_effect=lambda q, ps: list(range(len(ps)))):
            ranked = retrieval.hybrid_search(self.f.manager, 'how long does the agreement last', k=3, rerank=True)
        self.assertEqual(ranked[0].chunk.id, pool[-1].chunk.id)
        self.assertEqual(len(ranked), 3)

    def test_short_record_is_given_whole(self):
        plan = {'keywords': 'what are the obligations'}
        with mock.patch.object(engine.llm, 'is_configured', return_value=True):
            sources, messages, ready, texts = engine.prepare_knowledge(self.f.manager, plan, 'What are the obligations?', [self.nda.id])
        n = Chunk.objects.filter(version=self.nda.current_version).count()
        self.assertEqual(len(sources), n)
        self.assertTrue(plan['context'].startswith('whole record'))
        self.assertIn('two years', messages[1]['content'])
        self.assertEqual(set(texts), {s['id'] for s in sources})

    def test_a_split_section_comes_with_its_continuation(self):
        v = self.nda.current_version
        a = Chunk.objects.create(version=v, sequence=100, section_path='Chapter II > 25. Agreement without consideration',
                                 text='An agreement made without consideration is void, unless', page_start=3, page_end=3)
        Chunk.objects.create(version=v, sequence=101, section_path='Chapter II > 25. Agreement without consideration',
                             text='it is expressed in writing and registered.', page_start=3, page_end=3)
        Chunk.objects.create(version=v, sequence=102, section_path='Chapter II > 26. Restraint of marriage',
                             text='Every agreement in restraint of marriage is void.', page_start=3, page_end=3)
        text = engine.with_section([retrieval.Hit(a, 1.0, 1, 1)])[0]
        self.assertIn('registered', text)
        self.assertNotIn('marriage', text)
