"""Sign-in security: password and username rules, sessions, and removing an organization.

Passwords follow NIST SP 800-63B (revision 4): a minimum length and a check against common and context-specific
passwords, but NO composition rules (no forced upper case, digits or symbols), no expiry, spaces and any characters
allowed, and paste allowed. Revision 4 asks for at least 15 characters when a password is the only factor, which it
is here; the minimum is a setting (PASSWORD_MIN_LENGTH).
"""
import re
import time
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework_simplejwt.tokens import RefreshToken

USERNAME_RE = re.compile(r'^[A-Za-z][A-Za-z0-9._]{2,29}$')
USERNAME_HELP = ('3 to 30 characters: start with a letter, then letters, digits, dots or underscores '
                 '(no spaces).')


def check_username(value):
    """Return the cleaned username or raise ValidationError."""
    value = (value or '').strip()
    if not USERNAME_RE.match(value):
        raise ValidationError(f'Usernames are {USERNAME_HELP}')
    if '..' in value or value.endswith('.'):
        raise ValidationError('A username cannot end with a dot or contain two dots in a row.')
    return value


class MaximumLengthValidator:
    """NIST: allow at least 64 characters. A cap still stops someone sending megabytes to the password hasher."""

    def __init__(self, max_length=128):
        self.max_length = max_length

    def validate(self, password, user=None):
        if len(password) > self.max_length:
            raise ValidationError(f'Use at most {self.max_length} characters.', code='password_too_long')

    def get_help_text(self):
        return f'At most {self.max_length} characters.'


class ContextWordsValidator:
    """NIST: reject passwords built from context-specific words: the service's name, the username and the
    organization name (set as user._organization_name by the sign-up form)."""

    def validate(self, password, user=None):
        low = password.lower().replace(' ', '')
        words = ['documind']
        if user is not None:
            words += [getattr(user, 'username', ''), getattr(user, '_organization_name', '')]
        for w in words:
            w = (w or '').lower().replace(' ', '')
            if len(w) >= 4 and w in low and len(low) - len(w) < 8:
                raise ValidationError('Don’t build your password around the app’s, your organization’s or your '
                                      'own name.', code='password_context')

    def get_help_text(self):
        return 'Not built around the app’s, your organization’s or your own name.'


# ---- sessions ----------------------------------------------------------------------------------------------

def end_sessions(user):
    """Every session issued until now stops working (password changed, access removed, admin reset)."""
    from .models import AccountSecurity
    sec = AccountSecurity.of(user)
    sec.sessions_valid_after = int(time.time())
    sec.save(update_fields=['sessions_valid_after'])


def new_tokens(user):
    """A new session. `auth_time` (when the person signed in) travels with every renewed refresh token, so the session
    can be capped at SESSION_MAX_HOURS however active it is."""
    refresh = RefreshToken.for_user(user)
    refresh['auth_time'] = int(time.time())
    return {'access': str(refresh.access_token), 'refresh': str(refresh)}


def session_response(user, data=None, status=200, tokens=None):
    """Answer with the access token in the body and the refresh token in an HttpOnly, same-site cookie."""
    from rest_framework.response import Response
    tokens = tokens or new_tokens(user)
    response = Response({**(data or {}), 'access': tokens['access']}, status=status)
    set_session_cookie(response, tokens['refresh'])
    return response


def set_session_cookie(response, refresh):
    response.set_cookie(settings.REFRESH_COOKIE_NAME, refresh, max_age=settings.SESSION_IDLE_MINUTES * 60,
                        httponly=True, secure=settings.REFRESH_COOKIE_SECURE, samesite='Strict',
                        path=settings.REFRESH_COOKIE_PATH)


def clear_session_cookie(response):
    response.delete_cookie(settings.REFRESH_COOKIE_NAME, path=settings.REFRESH_COOKIE_PATH, samesite='Strict')


def set_password(user, password, *, chosen_by_admin=False):
    """Store a new password, end the old sessions and record whether the person still has to choose their own."""
    from .models import AccountSecurity
    user.set_password(password)
    user.save(update_fields=['password'])
    sec = AccountSecurity.of(user)
    sec.must_change_password = chosen_by_admin
    sec.password_changed_at = timezone.now()
    sec.sessions_valid_after = int(time.time())
    sec.save()


# ---- removing an organization ------------------------------------------------------------------------------

def delete_organization(org, *, actor_name, by_platform, reason=''):
    """Permanently remove an organization: its people, documents, files, questions, notifications and audit log.
    A platform event records that it existed and who removed it."""
    from documents.models import DocumentVersion
    from .models import Membership, PlatformEvent

    files = [v.file.name for v in DocumentVersion.objects.filter(document__organization=org) if v.file]
    files += [m.avatar.name for m in Membership.objects.filter(organization=org) if m.avatar]
    user_ids = list(Membership.objects.filter(organization=org, user__is_superuser=False).values_list('user_id', flat=True))
    stats = {'members': len(user_ids), 'documents': org.documents.count(), 'files': len(files)}
    with transaction.atomic():
        PlatformEvent.objects.create(action=PlatformEvent.Action.ORG_DELETED, organization_id_ref=org.id,
                                     organization_name=org.name, actor_name=actor_name,
                                     metadata={**stats, 'by_platform': by_platform, 'reason': reason})
        org.delete()                                   # cascades to documents, members, questions, audit, ...
        User.objects.filter(id__in=user_ids).delete()  # the people had no other organization

    def remove_files():
        root = Path(settings.MEDIA_ROOT)
        for name in files:
            try:
                (root / name).unlink(missing_ok=True)
            except OSError:
                pass
    transaction.on_commit(remove_files)
    return stats
