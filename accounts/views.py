import uuid

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Count, Sum
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.utils.text import slugify
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from django.contrib.auth import authenticate
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from audit.models import AuditEvent
from audit.service import record

from . import twofactor
from .authentication import SUSPENDED, DocuMindTokenRefreshSerializer
from .models import AccountSecurity, Department, Membership, Organization, PlatformEvent, Role
from .permissions import IsMemberOrPlatformAdmin, IsOrgAdmin, IsOrgMember, is_platform_admin
from .security import (clear_session_cookie, delete_organization, end_sessions, session_response,
                       set_password, set_session_cookie)
from .serializers import (AdminSetPasswordSerializer, DepartmentSerializer, MemberCreateSerializer, MemberSerializer,
                          MemberUpdateSerializer, MeSerializer, OrganizationDeleteSerializer,
                          OrganizationUpdateSerializer, PasswordChangeSerializer, PasswordCheckSerializer,
                          PasswordResetConfirmSerializer, PasswordResetRequestSerializer,
                          RegisterOrganizationSerializer, check_password_rules, me_payload)

NO_MATCH = 'That username and password don’t match.'


class RegisterOrganizationView(APIView):
    """Creates a new organization and makes the person who registers its first admin."""
    permission_classes = [AllowAny]

    def post(self, request):
        s = RegisterOrganizationSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        with transaction.atomic():
            slug = f"{slugify(d['organization_name'])[:60] or 'org'}-{uuid.uuid4().hex[:6]}"
            org = Organization.objects.create(name=d['organization_name'], slug=slug)
            user = User.objects.create_user(username=d['username'], email=d['email'], password=d['password'],
                                            first_name=d.get('first_name', ''), last_name=d.get('last_name', ''))
            Membership.objects.create(user=user, organization=org, role=Role.ADMIN)
            PlatformEvent.objects.create(action=PlatformEvent.Action.ORG_CREATED, organization_id_ref=org.id,
                                         organization_name=org.name, actor_name=user.username)
        return Response({'detail': 'Organization created. You can now sign in.'}, status=status.HTTP_201_CREATED)


class LoginView(APIView):
    """Sign in with username (any letter case) and password. NIST SP 800-63B: failed attempts are limited, so after
    LOGIN_LOCKOUT_ATTEMPTS in a row the account pauses for LOGIN_LOCKOUT_SECONDS; addresses are rate-limited too."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'login'

    def post(self, request):
        typed = str(request.data.get('username', '')).strip()
        password = request.data.get('password', '')
        if not typed or not password:
            return Response({'detail': 'Enter your username and password.'}, status=400)
        fail_key = f'login-fail:{typed.lower()}'
        fails = cache.get(fail_key, 0)
        if fails >= settings.LOGIN_LOCKOUT_ATTEMPTS:
            minutes = settings.LOGIN_LOCKOUT_SECONDS // 60
            return Response({'detail': f'Too many failed attempts. Try again in {minutes} minutes, or reset your '
                                       'password.'}, status=429)
        known = User.objects.select_related('membership__organization').filter(username__iexact=typed).first()
        # authenticate() refuses wrong passwords and blocked accounts alike
        user = authenticate(request, username=known.username if known else typed, password=password)
        if user is None:
            cache.set(fail_key, fails + 1, settings.LOGIN_LOCKOUT_SECONDS)
            if known is not None:
                record(known, AuditEvent.Action.LOGIN_FAILED, request=request, label=known.username,
                       attempt=fails + 1)
            return Response({'detail': NO_MATCH}, status=401)
        membership = getattr(user, 'membership', None)
        if membership is None and not is_platform_admin(user):
            return Response({'detail': 'This account is not part of an organization.'}, status=403)
        if membership is not None and not membership.organization.is_active:
            return Response({'detail': SUSPENDED}, status=403)
        cache.delete(fail_key)
        sec = getattr(user, 'security', None)
        if sec is not None and sec.totp_enabled:
            # password is right; the session is issued only after the authenticator code (TwoFactorVerifyView)
            return Response({'two_factor_required': True, 'ticket': twofactor.make_ticket(user)})
        record(user, AuditEvent.Action.LOGIN, request=request, label=user.username)
        return session_response(user)


class SessionRefreshView(APIView):
    """Renew the session from the HttpOnly cookie (a 'refresh' field in the body is accepted for non-browser
    clients). Returns a new access token and replaces the cookie."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'session'

    def post(self, request):
        raw = request.COOKIES.get(settings.REFRESH_COOKIE_NAME) or request.data.get('refresh')
        if not raw:
            return Response({'detail': 'Not signed in.'}, status=401)
        s = DocuMindTokenRefreshSerializer(data={'refresh': raw})
        try:
            s.is_valid(raise_exception=True)
        except (AuthenticationFailed, InvalidToken, TokenError) as exc:
            detail = getattr(exc, 'detail', None)
            if isinstance(detail, dict):                     # simplejwt wraps its message: {'detail': ..., 'code': ...}
                detail = detail.get('detail')
            message = str(detail) if isinstance(detail, str) else 'Your session has ended. Sign in again.'
            response = Response({'detail': message}, status=401)
            clear_session_cookie(response)
            return response
        response = Response({'access': s.validated_data['access']})
        set_session_cookie(response, s.validated_data['refresh'])
        return response


class LogoutView(APIView):
    """Sign out: the refresh token is revoked and the cookie removed."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'session'

    def post(self, request):
        raw = request.COOKIES.get(settings.REFRESH_COOKIE_NAME) or request.data.get('refresh')
        if raw:
            try:
                RefreshToken(raw).blacklist()
            except (TokenError, Exception):
                pass        # already expired or revoked
        response = Response({'detail': 'Signed out.'})
        clear_session_cookie(response)
        return response


class TwoFactorVerifyView(APIView):
    """Second sign-in step: the ticket from the password step plus an authenticator or recovery code."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'login'

    def post(self, request):
        user = twofactor.read_ticket(str(request.data.get('ticket', '')))
        if user is None:
            return Response({'detail': 'This sign-in took too long. Enter your password again.'}, status=401)
        fail_key = f'mfa-fail:{user.pk}'
        fails = cache.get(fail_key, 0)
        if fails >= 5:
            return Response({'detail': 'Too many wrong codes. Try again in 15 minutes.'}, status=429)
        how = twofactor.verify(AccountSecurity.of(user), request.data.get('code', ''))
        if how is None:
            cache.set(fail_key, fails + 1, settings.LOGIN_LOCKOUT_SECONDS)
            record(user, AuditEvent.Action.LOGIN_FAILED, request=request, label=user.username, step='code')
            return Response({'detail': 'That code is not right. Codes change every 30 seconds.'}, status=401)
        cache.delete(fail_key)
        record(user, AuditEvent.Action.LOGIN, request=request, label=user.username, two_factor=how)
        extra = {'recovery_codes_left': len(AccountSecurity.of(user).recovery_codes)} if how == 'recovery' else {}
        return session_response(user, extra)


class TwoFactorSetupView(APIView):
    """Start setting up: a new secret to put into an authenticator app. Nothing changes until it is confirmed."""
    permission_classes = [IsMemberOrPlatformAdmin]
    allowed_before_two_factor = True

    def get(self, request):
        sec = AccountSecurity.of(request.user)
        m = getattr(request.user, 'membership', None)
        return Response({'enabled': sec.totp_enabled, 'enabled_at': sec.totp_enabled_at,
                         'recovery_codes_left': len(sec.recovery_codes or []),
                         'required': bool(m and m.organization.require_two_factor)})

    def post(self, request):
        sec = AccountSecurity.of(request.user)
        secret = twofactor.new_secret()
        sec.totp_pending = twofactor.encrypt(secret)
        sec.save(update_fields=['totp_pending'])
        uri = twofactor.setup_uri(secret, request.user.username)
        return Response({'secret': twofactor.grouped(secret), 'uri': uri, 'qr_svg': twofactor.qr_svg(uri)})


class TwoFactorEnableView(APIView):
    permission_classes = [IsMemberOrPlatformAdmin]
    allowed_before_two_factor = True

    def post(self, request):
        sec = AccountSecurity.of(request.user)
        step = twofactor.matching_step(twofactor.decrypt(sec.totp_pending), request.data.get('code', ''))
        if step is None:
            return Response({'code': 'That code doesn’t match. Check the app shows DocuMind and try the current code.'},
                            status=400)
        codes = twofactor.enable(sec)
        sec.totp_last_step = step
        sec.save(update_fields=['totp_last_step'])
        record(request.user, AuditEvent.Action.TWO_FACTOR, request=request, label=request.user.username, change='on')
        return Response({'recovery_codes': codes})


class TwoFactorDisableView(APIView):
    permission_classes = [IsMemberOrPlatformAdmin]

    def post(self, request):
        sec = AccountSecurity.of(request.user)
        m = getattr(request.user, 'membership', None)
        if m is not None and m.organization.require_two_factor:
            return Response({'detail': 'Your organization requires two-step sign-in, so it can’t be turned off.'},
                            status=400)
        if not request.user.check_password(request.data.get('password', '')):
            return Response({'password': 'Your password is not right.'}, status=400)
        if sec.totp_enabled and twofactor.verify(sec, request.data.get('code', '')) is None:
            return Response({'code': 'That code is not right.'}, status=400)
        twofactor.disable(sec)
        record(request.user, AuditEvent.Action.TWO_FACTOR, request=request, label=request.user.username, change='off')
        return Response({'detail': 'Two-step sign-in is off.'})


class RecoveryCodesView(APIView):
    """Replace the recovery codes (the old ones stop working)."""
    permission_classes = [IsMemberOrPlatformAdmin]

    def post(self, request):
        sec = AccountSecurity.of(request.user)
        if not sec.totp_enabled:
            return Response({'detail': 'Two-step sign-in is not on.'}, status=400)
        if not request.user.check_password(request.data.get('password', '')):
            return Response({'password': 'Your password is not right.'}, status=400)
        codes, hashes = twofactor.new_recovery_codes()
        sec.recovery_codes = hashes
        sec.save(update_fields=['recovery_codes'])
        record(request.user, AuditEvent.Action.TWO_FACTOR, request=request, label=request.user.username,
               change='new recovery codes')
        return Response({'recovery_codes': codes})


def last_active_admin(m):
    return m.role == Role.ADMIN and not Membership.objects.filter(
        organization=m.organization, role=Role.ADMIN, user__is_active=True).exclude(pk=m.pk).exists()


def remove_person(user):
    """Delete an account. Documents they uploaded stay with the organization; their questions and notifications go;
    the activity log keeps their name."""
    from pathlib import Path
    m = getattr(user, 'membership', None)
    avatar = m.avatar.name if m is not None and m.avatar else None
    user.delete()
    if avatar:
        (Path(settings.MEDIA_ROOT) / avatar).unlink(missing_ok=True)


class MeView(APIView):
    permission_classes = [IsMemberOrPlatformAdmin]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    allowed_before_password_change = True
    allowed_before_two_factor = True

    def delete(self, request):
        """Delete your own account, after re-entering your password."""
        user = request.user
        if not user.check_password(str(request.data.get('password', ''))):
            return Response({'password': 'Your password is not right.'}, status=400)
        m = getattr(user, 'membership', None)
        if m is None:
            return Response({'detail': 'Platform accounts are removed by another platform admin.'}, status=400)
        if last_active_admin(m):
            return Response({'detail': 'You are the only admin. Make someone else an admin first, or delete the '
                                       'whole organization from the Organization page.'}, status=400)
        record(user, AuditEvent.Action.ACCOUNT_DELETE, request=request, label=user.username)
        remove_person(user)
        return Response({'detail': 'Your account has been deleted.'})

    def get(self, request):
        return Response(me_payload(request.user, request))

    def patch(self, request):
        s = MeSerializer(data=request.data, partial=True, context={'user': request.user})
        s.is_valid(raise_exception=True)
        user = request.user
        m = getattr(user, 'membership', None)
        for f in ('first_name', 'last_name', 'email'):
            if f in s.validated_data:
                setattr(user, f, s.validated_data[f])
        user.save()
        if m is not None:
            if 'job_title' in s.validated_data:
                m.job_title = s.validated_data['job_title']
            if 'avatar' in s.validated_data:
                m.avatar = s.validated_data['avatar']
            m.save()
        return Response(me_payload(user, request))


# ---- passwords ---------------------------------------------------------------------------------------------

class PasswordChangeView(APIView):
    """Change your own password. Every other session ends; this one gets fresh tokens."""
    permission_classes = [IsMemberOrPlatformAdmin]
    allowed_before_password_change = True
    allowed_before_two_factor = True

    def post(self, request):
        s = PasswordChangeSerializer(data=request.data, context={'user': request.user})
        s.is_valid(raise_exception=True)
        set_password(request.user, s.validated_data['new_password'])
        record(request.user, AuditEvent.Action.PASSWORD_CHANGE, request=request, label=request.user.username)
        return session_response(request.user, {'detail': 'Password changed. You were signed out everywhere else.'})


class PasswordResetRequestView(APIView):
    """Email a one-hour reset link. Always answers the same way, so it cannot be used to find out who has an account."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'password_reset'

    def post(self, request):
        s = PasswordResetRequestSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        for user in User.objects.filter(email__iexact=s.validated_data['email'], is_active=True):
            m = getattr(user, 'membership', None)
            if m is None and not is_platform_admin(user):
                continue
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            link = f"{settings.APP_URL.rstrip('/')}/reset-password/{uid}/{default_token_generator.make_token(user)}"
            send_mail(
                'Reset your DocuMind password',
                f'Hello {user.get_full_name() or user.username},\n\n'
                f'Someone asked to reset the password of the DocuMind account "{user.username}". '
                f'To choose a new password, open this link within one hour:\n\n{link}\n\n'
                'If this wasn’t you, ignore this email: your password stays the same.\n',
                settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=True)
            record(user, AuditEvent.Action.PASSWORD_RESET, request=request, label=user.username, step='link sent')
        return Response({'detail': 'If an account uses that email, a reset link is on its way. It works for one hour.'})


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'password_reset'

    def post(self, request):
        s = PasswordResetConfirmSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        try:
            user = User.objects.get(pk=force_str(urlsafe_base64_decode(d['uid'])), is_active=True)
        except (User.DoesNotExist, ValueError, TypeError, OverflowError):
            user = None
        # the token is tied to the current password and last sign-in, so it works once and expires after an hour
        if user is None or not default_token_generator.check_token(user, d['token']):
            return Response({'detail': 'This reset link is invalid or has expired. Ask for a new one.'}, status=400)
        check_password_rules(d['new_password'], user, 'new_password')
        set_password(user, d['new_password'])
        record(user, AuditEvent.Action.PASSWORD_RESET, request=request, label=user.username, step='password reset')
        return Response({'detail': 'Your password has been reset. Sign in with the new one.'})


class PasswordCheckView(APIView):
    """The live checklist under password fields asks here; nothing is stored."""
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'password_check'

    def post(self, request):
        s = PasswordCheckSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        if request.user and request.user.is_authenticated:
            candidate = request.user
        else:
            candidate = User(username=d.get('username', ''), email=d.get('email', ''),
                             first_name=d.get('first_name', ''), last_name=d.get('last_name', ''))
            candidate._organization_name = d.get('organization_name', '')
        try:
            validate_password(d['password'], candidate)
            return Response({'ok': True, 'problems': []})
        except DjangoValidationError as e:
            return Response({'ok': False, 'problems': list(e.messages)})


# ---- the organization ----------------------------------------------------------------------------------------

def org_summary(org):
    from documents.models import Document, DocumentVersion
    members = Membership.objects.filter(organization=org)
    return {
        'id': org.id, 'name': org.name, 'created_at': org.created_at, 'is_active': org.is_active,
        'require_two_factor': org.require_two_factor,
        'two_factor_members': members.filter(user__is_active=True, user__security__totp_enabled=True).count(),
        'members': members.filter(user__is_active=True).count(),
        'admins': list(members.filter(role=Role.ADMIN, user__is_active=True)
                       .values_list('user__username', flat=True)),
        'documents': Document.objects.filter(organization=org, is_archived=False).count(),
        'storage_bytes': DocumentVersion.objects.filter(document__organization=org)
        .aggregate(s=Sum('file_size'))['s'] or 0,
    }


class OrganizationView(APIView):
    """Everyone sees the organization's summary; its admins rename it or delete it."""

    def get_permissions(self):
        return [IsOrgMember()] if self.request.method == 'GET' else [IsOrgAdmin()]

    def get(self, request):
        return Response(org_summary(request.user.membership.organization))

    def patch(self, request):
        org = request.user.membership.organization
        s = OrganizationUpdateSerializer(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        before = {'name': org.name, 'require_two_factor': org.require_two_factor}
        if 'name' in d:
            org.name = d['name']
        if 'require_two_factor' in d:
            org.require_two_factor = d['require_two_factor']
        org.save(update_fields=['name', 'require_two_factor'])
        record(request.user, AuditEvent.Action.ORG_UPDATE, request=request, label=org.name, before=before,
               after={'name': org.name, 'require_two_factor': org.require_two_factor})
        return Response(org_summary(org))

    def delete(self, request):
        org = request.user.membership.organization
        s = OrganizationDeleteSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        if ' '.join(s.validated_data['confirm_name'].split()).lower() != org.name.lower():
            return Response({'confirm_name': 'Type the organization’s name exactly as shown.'}, status=400)
        if not request.user.check_password(s.validated_data['password']):
            return Response({'password': 'Your password is not right.'}, status=400)
        stats = delete_organization(org, actor_name=request.user.username, by_platform=False)
        return Response({'detail': 'The organization and everything in it has been deleted.', **stats})


# ---- departments and people --------------------------------------------------------------------------------

class DepartmentViewSet(viewsets.ModelViewSet):
    serializer_class = DepartmentSerializer

    def get_permissions(self):
        return [IsOrgMember()] if self.action in ('list', 'retrieve') else [IsOrgAdmin()]

    def get_queryset(self):
        org = self.request.user.membership.organization_id
        return Department.objects.filter(organization_id=org).annotate(member_count=Count('members'))

    def perform_create(self, serializer):
        dept = serializer.save(organization=self.request.user.membership.organization)
        record(self.request.user, AuditEvent.Action.DEPARTMENT_CHANGE, dept, self.request, change='created')

    def perform_update(self, serializer):
        dept = serializer.save()
        record(self.request.user, AuditEvent.Action.DEPARTMENT_CHANGE, dept, self.request, change='renamed')

    def perform_destroy(self, instance):
        record(self.request.user, AuditEvent.Action.DEPARTMENT_CHANGE, instance, self.request, change='deleted')
        instance.delete()


class MemberViewSet(viewsets.ViewSet):
    """People in the organization. Everyone can list (needed for sharing); only admins change."""

    def get_permissions(self):
        return [IsOrgMember()] if self.action == 'list' else [IsOrgAdmin()]

    def _org(self):
        return self.request.user.membership.organization

    def _member(self, pk):
        return Membership.objects.filter(organization=self._org(), user_id=pk).select_related('user').first()

    def list(self, request):
        qs = Membership.objects.filter(organization=self._org()).select_related('user', 'department', 'user__security') \
            .order_by('user__username')
        return Response(MemberSerializer(qs, many=True, context={'request': request}).data)

    def create(self, request):
        s = MemberCreateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        dept = d.get('department')
        if dept is not None and dept.organization_id != self._org().id:
            return Response({'department': 'Unknown department.'}, status=400)
        with transaction.atomic():
            user = User.objects.create_user(username=d['username'], email=d.get('email', ''), password=d['password'],
                                            first_name=d.get('first_name', ''), last_name=d.get('last_name', ''))
            m = Membership.objects.create(user=user, organization=self._org(), role=d['role'], department=dept,
                                          job_title=d.get('job_title', ''))
            AccountSecurity.objects.create(user=user, must_change_password=True)
        record(request.user, AuditEvent.Action.MEMBER_ADD, user, request, label=user.username, role=m.role)
        return Response(MemberSerializer(m, context={'request': request}).data, status=201)

    def partial_update(self, request, pk=None):
        m = self._member(pk)
        if m is None:
            return Response(status=404)
        s = MemberUpdateSerializer(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        removing_admin = m.role == Role.ADMIN and (d.get('role', Role.ADMIN) != Role.ADMIN or d.get('is_active') is False)
        if removing_admin and Membership.objects.filter(organization=m.organization, role=Role.ADMIN,
                                                        user__is_active=True).count() <= 1:
            return Response({'detail': 'The organization must keep at least one active admin.'}, status=400)
        if 'department' in d and d['department'] is not None and d['department'].organization_id != m.organization_id:
            return Response({'department': 'Unknown department.'}, status=400)
        before = {'role': m.role, 'department': m.department_id, 'is_active': m.user.is_active}
        for f in ('role', 'department', 'job_title'):
            if f in d:
                setattr(m, f, d[f])
        m.save()
        if 'is_active' in d:
            m.user.is_active = d['is_active']
            m.user.save(update_fields=['is_active'])
            if not d['is_active']:
                end_sessions(m.user)       # blocked people are signed out at once, not when their session expires
        after = {'role': m.role, 'department': m.department_id, 'is_active': m.user.is_active}
        record(request.user, AuditEvent.Action.MEMBER_UPDATE, m.user, request, label=m.user.username,
               before=before, after=after)
        return Response(MemberSerializer(m, context={'request': request}).data)

    def destroy(self, request, pk=None):
        """Remove a person from the organization: their account is deleted."""
        m = self._member(pk)
        if m is None:
            return Response(status=404)
        if m.user_id == request.user.id:
            return Response({'detail': 'To leave, delete your own account from your profile.'}, status=400)
        if last_active_admin(m):
            return Response({'detail': 'The organization must keep at least one active admin.'}, status=400)
        record(request.user, AuditEvent.Action.MEMBER_REMOVE, m.user, request, label=m.user.username, role=m.role)
        remove_person(m.user)
        return Response(status=204)

    @action(detail=True, methods=['post'], url_path='reset-two-factor')
    def reset_two_factor(self, request, pk=None):
        """For someone who lost their phone and recovery codes: turn their two-step sign-in off and sign them out.
        If the organization requires it, they set it up again at their next sign-in."""
        m = self._member(pk)
        if m is None:
            return Response(status=404)
        if m.user_id == request.user.id:
            return Response({'detail': 'Manage your own two-step sign-in from your profile.'}, status=400)
        twofactor.disable(AccountSecurity.of(m.user))
        end_sessions(m.user)
        record(request.user, AuditEvent.Action.TWO_FACTOR, m.user, request, label=m.user.username,
               change='reset by admin')
        return Response({'detail': f'Two-step sign-in reset for {m.user.username}.'})

    @action(detail=True, methods=['post'], url_path='reset-password')
    def reset_password(self, request, pk=None):
        """An admin sets a temporary password; the person must choose their own at their next sign-in."""
        m = self._member(pk)
        if m is None:
            return Response(status=404)
        if m.user_id == request.user.id:
            return Response({'detail': 'Change your own password from your profile.'}, status=400)
        s = AdminSetPasswordSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        check_password_rules(s.validated_data['password'], m.user)
        set_password(m.user, s.validated_data['password'], chosen_by_admin=True)
        record(request.user, AuditEvent.Action.MEMBER_UPDATE, m.user, request, label=m.user.username,
               change='password reset by admin')
        return Response({'detail': f'Temporary password set. {m.user.username} must choose a new one at sign-in.'})
