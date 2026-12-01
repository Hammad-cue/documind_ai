"""Tests for the rule that sends a scanned page to Tesseract or to the vision model."""
from unittest import mock

from django.test import SimpleTestCase, override_settings

from ai import ocr

ROUTER = {'features': ['mean_conf', 'low_conf_share', 'wordlike_share', 'log_words'],
          'mean': [70.0, 0.3, 0.8, 5.0], 'std': [20.0, 0.25, 0.1, 1.0],
          'coef': [-3.0, 2.0, -1.0, 0.0], 'intercept': 0.0}


class RoutingTests(SimpleTestCase):
    def test_signals_from_tesseract_words(self):
        sig = ocr.signals([('Receipt', 92.0), ('of', 90.0), ('PKR', 40.0), ('1,050,000', 88.0), ('#@!', 10.0)])
        self.assertAlmostEqual(sig['mean_conf'], 64.0)
        self.assertAlmostEqual(sig['low_conf_share'], 0.4)
        self.assertAlmostEqual(sig['wordlike_share'], 0.8)
        self.assertEqual(ocr.signals([])['mean_conf'], 0.0)

    def test_learned_rule_decides_when_present(self):
        clean = ocr.signals([(w, 95.0) for w in 'This Agreement is governed by the laws of Pakistan'.split()])
        messy = ocr.signals([(w, c) for w, c in [('Bomboy', 30.0), ('Phenatype', 25.0), ('~', 10.0), ('fhat', 45.0)]])
        with mock.patch.object(ocr, 'router', return_value=ROUTER):
            self.assertFalse(ocr.needs_vision(clean)[0])
            decision, why = ocr.needs_vision(messy)
        self.assertTrue(decision)
        self.assertIn('learned rule', why)

    @override_settings(HANDWRITING_CONFIDENCE_THRESHOLD=70)
    def test_fixed_rule_without_a_learned_one(self):
        with mock.patch.object(ocr, 'router', return_value=None):
            self.assertTrue(ocr.needs_vision(ocr.signals([('word', 60.0)] * 20))[0])        # low confidence
            self.assertTrue(ocr.needs_vision(ocr.signals([('word', 95.0)] * 3))[0])         # too few words
            self.assertFalse(ocr.needs_vision(ocr.signals([('word', 95.0)] * 20))[0])

    def test_an_empty_vision_reply_is_asked_again(self):
        from PIL import Image
        with mock.patch.object(ocr.llm, 'chat', side_effect=['', 'Receipt of Security Deposit']) as chat:
            self.assertEqual(ocr.llm.vision_transcribe(Image.new('RGB', (40, 40), 'white')), 'Receipt of Security Deposit')
        self.assertEqual(chat.call_count, 2)
        self.assertGreater(chat.call_args.kwargs['max_tokens'], 4000)

    def test_a_slow_vision_page_has_a_time_limit(self):
        from PIL import Image
        with mock.patch.object(ocr.llm, 'chat', return_value='text') as chat:
            ocr.llm.vision_transcribe(Image.new('RGB', (40, 40), 'white'))
        kwargs = chat.call_args.kwargs
        self.assertLessEqual(kwargs['timeout'], 30)       # a stuck request is cut and retried quickly
        self.assertLessEqual(kwargs['deadline'], 90)      # the page gives up in time; Tesseract's text is kept

    def test_gemini_2_5_thinking_is_turned_off_for_transcription(self):
        sent = {}

        class Reply:
            status_code = 200
            headers = {}

            def json(self):
                return {'choices': [{'message': {'content': 'text'}}]}

        def post(url, json=None, headers=None, timeout=None):
            sent.update(json)
            return Reply()
        with mock.patch.object(ocr.llm, '_endpoint', return_value=('https://example.test', 'k')), \
             mock.patch.object(ocr.llm.httpx, 'post', side_effect=post):
            ocr.llm._chat_once([{'role': 'user', 'content': 'x'}], 'gemini', 'gemini-2.5-flash', False, 0.0, 4000, 30, 1, None)
        self.assertEqual(sent.get('reasoning_effort'), 'none')

    def test_pages_marked_handwritten_always_go_to_the_vision_model(self):
        with mock.patch.object(ocr, 'tesseract_words', return_value=('Clean text', [('Clean', 99.0)] * 30)), \
             mock.patch.object(ocr.llm, 'is_configured', return_value=True), \
             mock.patch.object(ocr.llm, 'vision_transcribe', return_value='Receipt of Security Deposit'):
            r = ocr.read_image(object(), force_handwriting=True)
        self.assertEqual((r.source, r.text), ('HANDWRITING', 'Receipt of Security Deposit'))
        self.assertIn('marked as handwritten', r.note)
