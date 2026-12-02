"""Two-step sign-in with an authenticator app (TOTP, RFC 6238: a 6-digit code that changes every 30 seconds).

Works with Google Authenticator, Microsoft Authenticator, Authy and others. The shared secret is stored encrypted
with a key derived from the server's SECRET_KEY; a code is accepted once (replays are refused); ten single-use
recovery codes, stored only as hashes, let someone in if they lose their phone.
"""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core import signing
from django.utils import timezone

STEP = 30
DIGITS = 6
ISSUER = 'DocuMind'
TICKET_SALT = 'documind.two-factor-ticket'
TICKET_SECONDS = 300            # the code must be entered within 5 minutes of the password


def _fernet():
    key = hashlib.sha256(f'{settings.SECRET_KEY}|documind-totp'.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(secret):
    return _fernet().encrypt(secret.encode()).decode()


def decrypt(token):
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return ''


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=')


def code_at(secret, step):
    key = base64.b32decode(secret + '=' * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack('>Q', step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10 ** DIGITS).zfill(DIGITS)


def matching_step(secret, code, last_step=0, now=None):
    """The time step the code belongs to (allowing one step of clock drift either way), or None. A step at or before
    `last_step` was already used and is refused."""
    code = ''.join(ch for ch in str(code) if ch.isdigit())
    if len(code) != DIGITS or not secret:
        return None
    current = int((now or time.time()) // STEP)
    for step in (current - 1, current, current + 1):
        if step > last_step and hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def setup_uri(secret, username):
    label = quote(f'{ISSUER}:{username}')
    return f'otpauth://totp/{label}?secret={secret}&issuer={ISSUER}&digits={DIGITS}&period={STEP}'


def grouped(secret):
    return ' '.join(secret[i:i + 4] for i in range(0, len(secret), 4))


def qr_svg(uri):
    """The setup link as an inline SVG QR code to scan with the authenticator app (segno, pure Python)."""
    import segno
    return segno.make(uri, error='m').svg_inline(scale=5, border=2, dark='#0E1424', light='#FFFFFF')


# ---- recovery codes ----

def _hash(code):
    return hashlib.sha256(code.replace('-', '').replace(' ', '').lower().encode()).hexdigest()


def new_recovery_codes(n=10):
    """Plain codes to show once, and their hashes to store."""
    alphabet = 'abcdefghjkmnpqrstuvwxyz23456789'
    codes = ['-'.join(''.join(secrets.choice(alphabet) for _ in range(4)) for _ in range(2)) for _ in range(n)]
    return codes, [_hash(c) for c in codes]


# ---- checking a code for a person ----

def verify(sec, code):
    """Accept an authenticator code or an unused recovery code; record its use. Returns 'totp', 'recovery' or None."""
    step = matching_step(decrypt(sec.totp_secret), code, sec.totp_last_step)
    if step is not None:
        sec.totp_last_step = step
        sec.save(update_fields=['totp_last_step'])
        return 'totp'
    h = _hash(str(code))
    if h in (sec.recovery_codes or []):
        sec.recovery_codes = [c for c in sec.recovery_codes if c != h]
        sec.save(update_fields=['recovery_codes'])
        return 'recovery'
    return None


def enable(sec):
    """Confirm the pending secret. Returns the recovery codes to show once."""
    codes, hashes = new_recovery_codes()
    sec.totp_secret, sec.totp_pending = sec.totp_pending, ''
    sec.totp_enabled, sec.totp_enabled_at, sec.recovery_codes = True, timezone.now(), hashes
    sec.save()
    return codes


def disable(sec):
    sec.totp_enabled, sec.totp_secret, sec.totp_pending = False, '', ''
    sec.totp_enabled_at, sec.recovery_codes, sec.totp_last_step = None, [], 0
    sec.save()


# ---- the ticket between the password step and the code step ----

def make_ticket(user):
    return signing.dumps({'u': user.pk, 'p': user.password[-12:]}, salt=TICKET_SALT)


def read_ticket(ticket):
    """The user id in a valid, recent ticket, or None. A password change invalidates outstanding tickets."""
    from django.contrib.auth.models import User
    try:
        data = signing.loads(ticket, salt=TICKET_SALT, max_age=TICKET_SECONDS)
    except signing.BadSignature:
        return None
    user = User.objects.filter(pk=data.get('u'), is_active=True).first()
    return user if user is not None and user.password[-12:] == data.get('p') else None
