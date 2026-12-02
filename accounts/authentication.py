"""JWT checks on top of simplejwt: a session stops working when its password was changed or access was removed
after it was issued, or when the person's organization is suspended. The refresh endpoint applies the same
checks, so an old refresh token cannot mint new sessions."""
from django.contrib.auth.models import User
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed, InvalidToken
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken

SUSPENDED = 'Your organization has been suspended. Contact the DocuMind platform team.'
ENDED = 'This session has ended. Sign in again.'


def session_problem(user, issued_at):
    """A reason this user's token, issued at `issued_at` (Unix time), may not be used; None if it may."""
    if user is None or not user.is_active:
        return ENDED
    sec = getattr(user, 'security', None)
    if sec is not None and issued_at is not None and int(issued_at) < sec.sessions_valid_after:
        return ENDED
    m = getattr(user, 'membership', None)
    if m is not None and not m.organization.is_active:
        return SUSPENDED
    return None


class DocuMindJWTAuthentication(JWTAuthentication):
    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        problem = session_problem(user, validated_token.get('iat'))
        if problem:
            raise AuthenticationFailed(problem, code='session_ended')
        return user


class DocuMindTokenRefreshSerializer(TokenRefreshSerializer):
    """Renews a session: checks the person, the password change time and the 12-hour cap, then (simplejwt) issues a
    new access token, replaces the refresh token and revokes the old one."""

    def validate(self, attrs):
        import time
        from django.conf import settings
        try:
            token = RefreshToken(attrs['refresh'])       # also refuses revoked tokens
        except Exception as exc:
            raise InvalidToken(str(exc))
        user = User.objects.select_related('security', 'membership__organization') \
            .filter(pk=token.get('user_id')).first()
        problem = session_problem(user, token.get('iat'))
        if problem:
            raise AuthenticationFailed(problem, code='session_ended')
        if time.time() - int(token.get('auth_time', token.get('iat', 0))) > settings.SESSION_MAX_HOURS * 3600:
            raise AuthenticationFailed(f'For security, sessions last at most {settings.SESSION_MAX_HOURS} hours. '
                                       'Sign in again.', code='session_ended')
        return super().validate(attrs)
