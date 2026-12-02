"""Accounts: sign-up rules (NIST passwords, usernames), sign-in limits, sessions, passwords, organization settings and
deletion, and the platform admin."""
import re
import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.core import mail
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from audit.models import AuditEvent
from documents.models import Document, DocumentVersion
from documents.testutils import OrgFixture

from .models import AccountSecurity, Organization, PlatformEvent

MEDIA = Path(tempfile.mkdtemp(prefix='documind-accounts-test-'))
GOOD = 'blue river quiet morning'          # 24 characters, no capitals, digits or symbols: fine under NIST
OTHER = 'seven ships sail at dawn'


def sign_up(client, **over):
    data = {'organization_name': 'Riverstone Partners', 'username': 'sara.k', 'email': 'sara@example.com',
            'password': GOOD, 'password_confirm': GOOD, **over}
    return client.post('/api/auth/register-organization/', data, format='json')


def login(client, username, password):
    return client.post('/api/auth/token/', {'username': username, 'password': password}, format='json')


def bearer(client, access):
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {access}')
    return client


class SignUpRuleTests(TestCase):
    def setUp(self):
        self.c = APIClient()

    def test_a_long_passphrase_without_a_character_mix_is_accepted(self):
        self.assertEqual(sign_up(self.c).status_code, 201)

    def test_short_mismatched_or_context_passwords_are_rejected(self):
        r = sign_up(self.c, password='short pass 12', password_confirm='short pass 12')
        self.assertEqual(r.status_code, 400)
        self.assertIn('15', str(r.data['password']))
        r = sign_up(self.c, password_confirm=OTHER)
        self.assertEqual(r.status_code, 400)
        self.assertIn('password_confirm', r.data)
        r = sign_up(self.c, password='riverstonepartners1', password_confirm='riverstonepartners1')
        self.assertEqual(r.status_code, 400)       # built around the organization's name

    def test_usernames_must_start_with_a_letter_and_have_no_spaces_or_symbols(self):
        for bad in ('12345', 'ali khan', 'a/b<>x', 'ab', 'x' * 31, 'ali..khan'):
            self.assertEqual(sign_up(self.c, username=bad).status_code, 400, bad)
        self.assertEqual(sign_up(self.c, username='ali.khan_2').status_code, 201)

    def test_usernames_and_emails_are_unique_ignoring_case(self):
        sign_up(self.c)
        self.assertEqual(sign_up(self.c, username='SARA.K', email='new@example.com').status_code, 400)
        self.assertEqual(sign_up(self.c, username='other1', email='SARA@example.com').status_code, 400)

    def test_sign_up_is_logged_for_the_platform(self):
        sign_up(self.c)
        self.assertTrue(PlatformEvent.objects.filter(action='ORG_CREATED', organization_name='Riverstone Partners').exists())


class SignInTests(TestCase):
    def setUp(self):
        self.c = APIClient()
        sign_up(self.c)

    def test_username_letter_case_does_not_matter(self):
        self.assertEqual(login(self.c, 'SARA.K', GOOD).status_code, 200)

    @override_settings(LOGIN_LOCKOUT_ATTEMPTS=3)
    def test_repeated_failures_pause_the_account_and_are_logged(self):
        for _ in range(3):
            self.assertEqual(login(self.c, 'sara.k', 'wrong password here').status_code, 401)
        self.assertEqual(login(self.c, 'sara.k', GOOD).status_code, 429)    # paused even with the right password
        self.assertEqual(AuditEvent.objects.filter(action='LOGIN_FAILED').count(), 3)

    def test_a_suspended_organization_cannot_sign_in(self):
        Organization.objects.update(is_active=False)
        r = login(self.c, 'sara.k', GOOD)
        self.assertEqual(r.status_code, 403)
        self.assertIn('suspended', r.data['detail'])


COOKIE = 'documind_session'


class SessionCookieTests(TestCase):
    def setUp(self):
        self.c = APIClient()
        sign_up(self.c)
        self.r = login(self.c, 'sara.k', GOOD)

    def test_the_refresh_token_is_an_httponly_same_site_cookie_not_in_the_body(self):
        self.assertNotIn('refresh', self.r.data)
        cookie = self.r.cookies[COOKIE]
        self.assertTrue(cookie['httponly'])
        self.assertEqual(cookie['samesite'], 'Strict')
        self.assertEqual(cookie['path'], '/api/auth/')

    def test_renewing_replaces_the_token_and_revokes_the_old_one(self):
        old = self.r.cookies[COOKIE].value
        renewed = self.c.post('/api/auth/token/refresh/')          # the client sends the cookie
        self.assertEqual(renewed.status_code, 200)
        self.assertIn('access', renewed.data)
        self.assertNotEqual(renewed.cookies[COOKIE].value, old)
        replay = APIClient().post('/api/auth/token/refresh/', {'refresh': old}, format='json')
        self.assertEqual(replay.status_code, 401)

    def test_signing_out_revokes_the_session(self):
        token = self.r.cookies[COOKIE].value
        self.assertEqual(self.c.post('/api/auth/logout/').status_code, 200)
        r = APIClient().post('/api/auth/token/refresh/', {'refresh': token}, format='json')
        self.assertEqual(r.status_code, 401)

    @override_settings(SESSION_MAX_HOURS=0)
    def test_sessions_have_a_hard_time_limit(self):
        import time
        time.sleep(1.1)
        r = self.c.post('/api/auth/token/refresh/')
        self.assertEqual(r.status_code, 401)
        self.assertIn('at most', str(r.data['detail']))


class SessionAndPasswordTests(TestCase):
    def setUp(self):
        self.c = APIClient()
        sign_up(self.c)
        r = login(self.c, 'sara.k', GOOD)
        self.tokens = {'access': r.data['access'], 'refresh': r.cookies[COOKIE].value}

    def test_changing_the_password_ends_other_sessions_and_keeps_this_one(self):
        other = bearer(APIClient(), self.tokens['access'])
        me = bearer(APIClient(), self.tokens['access'])
        r = me.post('/api/auth/password/change/', {'current_password': 'not it at all here',
                                                   'new_password': OTHER, 'new_password_confirm': OTHER}, format='json')
        self.assertEqual(r.status_code, 400)
        r = me.post('/api/auth/password/change/', {'current_password': GOOD, 'new_password': OTHER,
                                                   'new_password_confirm': OTHER}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(other.get('/api/auth/me/').status_code, 401)                       # old session ended
        self.assertEqual(bearer(APIClient(), r.data['access']).get('/api/auth/me/').status_code, 200)
        refresh = APIClient().post('/api/auth/token/refresh/', {'refresh': self.tokens['refresh']}, format='json')
        self.assertEqual(refresh.status_code, 401)                                          # old refresh too
        self.assertTrue(AuditEvent.objects.filter(action='PASSWORD_CHANGE').exists())

    def test_reset_by_email_link_works_once(self):
        anon = APIClient()
        r = anon.post('/api/auth/password/reset/', {'email': 'nobody@example.com'}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)          # same answer, nothing sent: no account discovery
        anon.post('/api/auth/password/reset/', {'email': 'SARA@example.com'}, format='json')
        self.assertEqual(len(mail.outbox), 1)
        uid, token = re.search(r'/reset-password/([^/\s]+)/([^/\s]+)', mail.outbox[0].body).groups()
        body = {'uid': uid, 'token': token, 'new_password': OTHER, 'new_password_confirm': OTHER}
        self.assertEqual(anon.post('/api/auth/password/reset/confirm/', body, format='json').status_code, 200)
        self.assertEqual(anon.post('/api/auth/password/reset/confirm/', body, format='json').status_code, 400)
        self.assertEqual(login(anon, 'sara.k', OTHER).status_code, 200)
        self.assertEqual(login(anon, 'sara.k', GOOD).status_code, 401)

    def test_the_password_checker_reports_problems_without_storing_anything(self):
        r = APIClient().post('/api/auth/password/check/', {'password': 'short'}, format='json')
        self.assertFalse(r.data['ok'])
        r = APIClient().post('/api/auth/password/check/', {'password': GOOD}, format='json')
        self.assertTrue(r.data['ok'])


class TemporaryPasswordTests(TestCase):
    def setUp(self):
        self.f = OrgFixture()
        self.admin = APIClient()
        self.admin.force_authenticate(self.f.admin)

    def test_a_new_member_must_choose_a_password_before_using_the_app(self):
        r = self.admin.post('/api/org/members/', {'username': 'new.person', 'password': GOOD, 'role': 'EMPLOYEE'},
                            format='json')
        self.assertEqual(r.status_code, 201)
        self.assertTrue(r.data['must_change_password'])
        tokens = login(APIClient(), 'new.person', GOOD).data
        c = bearer(APIClient(), tokens['access'])
        self.assertEqual(c.get('/api/auth/me/').status_code, 200)
        self.assertEqual(c.get('/api/documents/').status_code, 403)
        r = c.post('/api/auth/password/change/', {'current_password': GOOD, 'new_password': OTHER,
                                                  'new_password_confirm': OTHER}, format='json')
        self.assertEqual(bearer(APIClient(), r.data['access']).get('/api/documents/').status_code, 200)

    def test_an_admin_can_reset_someone_elses_password_but_not_their_own(self):
        r = self.admin.post(f'/api/org/members/{self.f.legal_emp.id}/reset-password/', {'password': GOOD}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(AccountSecurity.of(self.f.legal_emp).must_change_password)
        r = self.admin.post(f'/api/org/members/{self.f.admin.id}/reset-password/', {'password': GOOD}, format='json')
        self.assertEqual(r.status_code, 400)
        outsider = APIClient()
        outsider.force_authenticate(self.f.outsider)
        r = outsider.post(f'/api/org/members/{self.f.legal_emp.id}/reset-password/', {'password': GOOD}, format='json')
        self.assertEqual(r.status_code, 404)        # another organization's person

    def test_blocking_someone_ends_their_session_at_once(self):
        self.f.legal_emp.set_password(GOOD)
        self.f.legal_emp.save()
        tokens = login(APIClient(), 'legal_emp', GOOD).data
        self.admin.patch(f'/api/org/members/{self.f.legal_emp.id}/', {'is_active': False}, format='json')
        self.assertEqual(bearer(APIClient(), tokens['access']).get('/api/auth/me/').status_code, 401)

    def test_email_must_stay_unique_when_editing_a_profile(self):
        self.f.manager.email = 'taken@example.com'
        self.f.manager.save()
        c = APIClient()
        c.force_authenticate(self.f.legal_emp)
        self.assertEqual(c.patch('/api/auth/me/', {'email': 'TAKEN@example.com'}, format='json').status_code, 400)


@override_settings(MEDIA_ROOT=MEDIA)
class OrganizationTests(TestCase):
    def setUp(self):
        self.f = OrgFixture()
        self.admin = APIClient()
        self.admin.force_authenticate(self.f.admin)
        self.f.admin.set_password(GOOD)
        self.f.admin.save()

    def test_only_admins_rename_the_organization(self):
        emp = APIClient()
        emp.force_authenticate(self.f.legal_emp)
        self.assertEqual(emp.get('/api/org/').data['name'], 'Acme Legal')
        self.assertEqual(emp.patch('/api/org/', {'name': 'Hacked'}, format='json').status_code, 403)
        self.assertEqual(self.admin.patch('/api/org/', {'name': 'Acme Legal LLP'}, format='json').data['name'],
                         'Acme Legal LLP')
        self.assertTrue(AuditEvent.objects.filter(action='ORG_UPDATE').exists())

    def test_deleting_removes_people_documents_and_files_and_leaves_a_platform_record(self):
        doc = Document.objects.create(organization=self.f.org, title='NDA', uploaded_by=self.f.admin)
        v = DocumentVersion(document=doc, number=1, original_filename='nda.pdf', file_type='PDF')
        v.file.save('nda.pdf', ContentFile(b'%PDF-1.4 test'), save=True)
        path = Path(v.file.path)
        self.assertTrue(path.exists())
        bad = self.admin.delete('/api/org/', {'confirm_name': 'Acme', 'password': GOOD}, format='json')
        self.assertEqual(bad.status_code, 400)
        bad = self.admin.delete('/api/org/', {'confirm_name': 'acme legal', 'password': OTHER}, format='json')
        self.assertEqual(bad.status_code, 400)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.admin.delete('/api/org/', {'confirm_name': 'acme legal', 'password': GOOD}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Organization.objects.filter(pk=self.f.org.pk).exists())
        self.assertFalse(User.objects.filter(username__in=['admin', 'legal_emp', 'auditor']).exists())
        self.assertFalse(Document.objects.filter(pk=doc.pk).exists())
        self.assertFalse(path.exists())
        self.assertTrue(User.objects.filter(username='outsider').exists())       # other organizations untouched
        event = PlatformEvent.objects.get(action='ORG_DELETED')
        self.assertEqual((event.organization_name, event.metadata['members']), ('Acme Legal', 5))

    def test_only_an_admin_can_delete_it(self):
        mgr = APIClient()
        mgr.force_authenticate(self.f.manager)
        r = mgr.delete('/api/org/', {'confirm_name': 'Acme Legal', 'password': 'Test-pass-123'}, format='json')
        self.assertEqual(r.status_code, 403)


class TwoFactorTests(TestCase):
    def setUp(self):
        self.c = APIClient()
        sign_up(self.c)
        self.user = User.objects.get(username='sara.k')
        self.me = bearer(APIClient(), login(self.c, 'sara.k', GOOD).data['access'])

    def _turn_on(self):
        from . import twofactor
        secret = self.me.post('/api/auth/two-factor/').data['secret'].replace(' ', '')
        code = twofactor.code_at(secret, int(__import__('time').time() // 30))
        r = self.me.post('/api/auth/two-factor/enable/', {'code': code}, format='json')
        self.assertEqual(r.status_code, 200)
        return secret, r.data['recovery_codes']

    def test_the_code_is_checked_against_rfc_6238(self):
        from . import twofactor
        # RFC 6238 appendix B, SHA-1, T = 59 s: 94287082 (8 digits); the 6-digit code is its last six digits
        secret = __import__('base64').b32encode(b'12345678901234567890').decode()
        self.assertEqual(twofactor.code_at(secret, 59 // 30), '287082')

    def test_turning_it_on_makes_sign_in_ask_for_a_code(self):
        from . import twofactor
        secret, recovery = self._turn_on()
        self.assertEqual(len(recovery), 10)
        self.assertNotIn(secret, AccountSecurity.of(self.user).totp_secret)       # stored encrypted
        r = login(APIClient(), 'sara.k', GOOD)
        self.assertTrue(r.data['two_factor_required'])
        self.assertNotIn('access', r.data)                                       # no session before the code
        ticket = r.data['ticket']
        bad = APIClient().post('/api/auth/two-factor/verify/', {'ticket': ticket, 'code': '000000'}, format='json')
        self.assertEqual(bad.status_code, 401)
        code = twofactor.code_at(secret, int(__import__('time').time() // 30) + 1)    # next step: not used yet
        ok = APIClient().post('/api/auth/two-factor/verify/', {'ticket': ticket, 'code': code}, format='json')
        self.assertIn('access', ok.data)
        again = APIClient().post('/api/auth/two-factor/verify/', {'ticket': ticket, 'code': code}, format='json')
        self.assertEqual(again.status_code, 401)                                 # a code works once

    def test_a_recovery_code_works_once(self):
        _, recovery = self._turn_on()
        ticket = login(APIClient(), 'sara.k', GOOD).data['ticket']
        ok = APIClient().post('/api/auth/two-factor/verify/', {'ticket': ticket, 'code': recovery[0]}, format='json')
        self.assertEqual(ok.data['recovery_codes_left'], 9)
        ticket = login(APIClient(), 'sara.k', GOOD).data['ticket']
        bad = APIClient().post('/api/auth/two-factor/verify/', {'ticket': ticket, 'code': recovery[0]}, format='json')
        self.assertEqual(bad.status_code, 401)

    def test_an_organization_can_require_it(self):
        Organization.objects.update(require_two_factor=True)
        self.assertEqual(self.me.get('/api/documents/').status_code, 403)       # must set it up first
        self.assertTrue(self.me.get('/api/auth/me/').data['must_set_up_two_factor'])
        self._turn_on()
        self.assertEqual(self.me.get('/api/documents/').status_code, 200)
        r = self.me.post('/api/auth/two-factor/disable/', {'password': GOOD, 'code': '123456'}, format='json')
        self.assertEqual(r.status_code, 400)                                     # can't turn off while required


class RemovingPeopleTests(TestCase):
    def setUp(self):
        self.f = OrgFixture()
        self.admin = APIClient()
        self.admin.force_authenticate(self.f.admin)

    def test_an_admin_removes_someone_and_their_uploads_stay(self):
        doc = Document.objects.create(organization=self.f.org, title='Lease', uploaded_by=self.f.legal_emp)
        r = self.admin.delete(f'/api/org/members/{self.f.legal_emp.id}/')
        self.assertEqual(r.status_code, 204)
        self.assertFalse(User.objects.filter(username='legal_emp').exists())
        doc.refresh_from_db()
        self.assertIsNone(doc.uploaded_by)
        self.assertTrue(AuditEvent.objects.filter(action='MEMBER_REMOVE', target_label='legal_emp').exists())
        self.assertEqual(self.admin.delete(f'/api/org/members/{self.f.admin.id}/').status_code, 400)   # not yourself

    def test_people_can_delete_their_own_account_but_not_the_last_admin(self):
        self.f.legal_emp.set_password(GOOD)
        self.f.legal_emp.save()
        emp = APIClient()
        emp.force_authenticate(self.f.legal_emp)
        self.assertEqual(emp.delete('/api/auth/me/', {'password': OTHER}, format='json').status_code, 400)
        self.assertEqual(emp.delete('/api/auth/me/', {'password': GOOD}, format='json').status_code, 200)
        self.assertFalse(User.objects.filter(username='legal_emp').exists())
        self.f.admin.set_password(GOOD)
        self.f.admin.save()
        r = self.admin.delete('/api/auth/me/', {'password': GOOD}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('only admin', r.data['detail'])


@override_settings(MEDIA_ROOT=MEDIA)
class DocumentDeletionTests(TestCase):
    def setUp(self):
        self.f = OrgFixture()
        self.admin = APIClient()
        self.admin.force_authenticate(self.f.admin)
        self.doc = Document.objects.create(organization=self.f.org, title='Old NDA', uploaded_by=self.f.manager)
        v = DocumentVersion(document=self.doc, number=1, original_filename='old.pdf', file_type='PDF')
        v.file.save('old.pdf', ContentFile(b'%PDF-1.4 old'), save=True)
        self.path = Path(v.file.path)

    def test_archive_then_restore_or_delete_permanently(self):
        self.assertEqual(self.admin.delete(f'/api/documents/{self.doc.id}/').status_code, 204)
        archived = self.admin.get('/api/documents/archived/').data
        self.assertEqual([d['title'] for d in archived], ['Old NDA'])
        self.assertEqual(self.admin.post(f'/api/documents/{self.doc.id}/restore/').status_code, 200)
        self.assertEqual(self.admin.get('/api/documents/archived/').data, [])
        self.admin.delete(f'/api/documents/{self.doc.id}/')
        bad = self.admin.post(f'/api/documents/{self.doc.id}/delete-permanently/', {'confirm_title': 'Old'}, format='json')
        self.assertEqual(bad.status_code, 400)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.admin.post(f'/api/documents/{self.doc.id}/delete-permanently/', {'confirm_title': 'old nda'},
                                format='json')
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Document.objects.filter(pk=self.doc.pk).exists())
        self.assertFalse(self.path.exists())
        self.assertTrue(AuditEvent.objects.filter(action='DOCUMENT_DELETE', target_label='Old NDA').exists())

    def test_its_text_is_removed_from_question_history_and_the_cache(self):
        from django.core.cache import cache
        from assistant.models import Conversation, Query
        conv = Conversation.objects.create(organization=self.f.org, user=self.f.manager, title='NDA term')
        quoted = Query.objects.create(conversation=conv, text='How long is the old NDA?', intent='KNOWLEDGE',
                                      answer='The term is seven years [1].', plan={'check': {'checked': 1}},
                                      sources=[{'id': 1, 'document_id': self.doc.id, 'snippet': 'seven (7) years'}])
        other = Query.objects.create(conversation=conv, text='Unrelated', intent='KNOWLEDGE', answer='Kept [1].',
                                     sources=[{'id': 1, 'document_id': 999999, 'snippet': 'other'}])
        cache.set('answer:quoted', {'answer': 'seven years', 'sources': [{'document_id': self.doc.id}], 'results': []})
        cache.set('answer:other', {'answer': 'kept', 'sources': [{'document_id': 999999}], 'results': []})
        self.admin.delete(f'/api/documents/{self.doc.id}/')
        self.admin.post(f'/api/documents/{self.doc.id}/delete-permanently/', {'confirm_title': 'Old NDA'}, format='json')
        quoted.refresh_from_db()
        other.refresh_from_db()
        self.assertNotIn('seven', quoted.answer)
        self.assertIn('permanently deleted', quoted.answer)
        self.assertEqual(quoted.sources, [])
        self.assertNotIn('check', quoted.plan)
        self.assertEqual(quoted.text, 'How long is the old NDA?')        # the question is the person's own
        self.assertEqual(other.answer, 'Kept [1].')
        self.assertIsNone(cache.get('answer:quoted'))
        self.assertIsNotNone(cache.get('answer:other'))

    def test_only_admins_and_only_archived_documents(self):
        r = self.admin.post(f'/api/documents/{self.doc.id}/delete-permanently/', {'confirm_title': 'Old NDA'},
                            format='json')
        self.assertEqual(r.status_code, 404)                 # still active: archive it first
        self.admin.delete(f'/api/documents/{self.doc.id}/')
        mgr = APIClient()
        mgr.force_authenticate(self.f.manager)
        self.assertEqual(mgr.get('/api/documents/archived/').status_code, 403)
        r = mgr.post(f'/api/documents/{self.doc.id}/delete-permanently/', {'confirm_title': 'Old NDA'}, format='json')
        self.assertEqual(r.status_code, 403)


class PlatformTests(TestCase):
    def setUp(self):
        self.f = OrgFixture()
        self.staff = User.objects.create_user(username='platform', password=GOOD, is_staff=True, is_superuser=True)
        self.p = APIClient()
        self.p.force_authenticate(self.staff)

    def test_only_platform_staff_see_all_organizations(self):
        org_admin = APIClient()
        org_admin.force_authenticate(self.f.admin)
        self.assertEqual(org_admin.get('/api/platform/organizations/').status_code, 403)
        r = self.p.get('/api/platform/organizations/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual({o['name'] for o in r.data['organizations']}, {'Acme Legal', 'Other Co'})
        self.assertEqual(self.p.get('/api/auth/me/').data['role'], 'PLATFORM')
        self.assertEqual(self.p.get('/api/documents/').status_code, 403)      # never their documents

    def test_suspending_signs_everyone_out_and_reactivating_lets_them_back(self):
        self.f.manager.set_password(GOOD)
        self.f.manager.save()
        tokens = login(APIClient(), 'legal_manager', GOOD).data
        r = self.p.post(f'/api/platform/organizations/{self.f.org.id}/suspend/', {'reason': 'Unpaid'}, format='json')
        self.assertFalse(r.data['is_active'])
        self.assertEqual(bearer(APIClient(), tokens['access']).get('/api/auth/me/').status_code, 401)
        self.assertEqual(login(APIClient(), 'legal_manager', GOOD).status_code, 403)
        self.p.post(f'/api/platform/organizations/{self.f.org.id}/reactivate/', {}, format='json')
        self.assertEqual(login(APIClient(), 'legal_manager', GOOD).status_code, 200)
        self.assertEqual([e['action'] for e in self.p.get('/api/platform/events/').data][:2],
                         ['ORG_REACTIVATED', 'ORG_SUSPENDED'])

    def test_platform_staff_can_delete_an_organization_by_typing_its_name(self):
        r = self.p.delete(f'/api/platform/organizations/{self.f.other_org.id}/', {'confirm_name': 'Other Co',
                                                                                  'reason': 'Requested'}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Organization.objects.filter(name='Other Co').exists())
        self.assertTrue(Organization.objects.filter(name='Acme Legal').exists())
