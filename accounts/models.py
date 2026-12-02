from django.contrib.auth.models import User
from django.db import models


class Organization(models.Model):
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=80, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # A platform admin can suspend an organization: its people cannot sign in and open sessions stop working.
    is_active = models.BooleanField(default=True)
    suspended_at = models.DateTimeField(null=True, blank=True)
    suspended_reason = models.CharField(max_length=300, blank=True)
    # When on, everyone must set up two-step sign-in (an authenticator app code after the password)
    require_two_factor = models.BooleanField(default=False)

    def __str__(self):
        return self.name


class AccountSecurity(models.Model):
    """Per-person sign-in state that Django's User does not keep."""
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='security')
    # Sessions (tokens) issued before this Unix time stop working: set when the password changes or access is
    # removed, so a stolen or old session cannot outlive it.
    sessions_valid_after = models.BigIntegerField(default=0)
    # Set when an admin chooses the password (new member, admin reset): the person must pick their own first.
    must_change_password = models.BooleanField(default=False)
    password_changed_at = models.DateTimeField(null=True, blank=True)
    # Two-step sign-in (TOTP, RFC 6238). Secrets are stored encrypted (accounts/twofactor.py).
    totp_enabled = models.BooleanField(default=False)
    totp_secret = models.TextField(blank=True)          # encrypted, in use
    totp_pending = models.TextField(blank=True)         # encrypted, being set up, not yet confirmed
    totp_last_step = models.BigIntegerField(default=0)  # a code can be used only once
    totp_enabled_at = models.DateTimeField(null=True, blank=True)
    recovery_codes = models.JSONField(default=list, blank=True)   # SHA-256 hashes of unused one-time codes

    @classmethod
    def of(cls, user):
        return cls.objects.get_or_create(user=user)[0]


class PlatformEvent(models.Model):
    """Append-only log of what happens to whole organizations. Unlike the audit log it is not tied to an
    organization, so it survives the organization being deleted."""

    class Action(models.TextChoices):
        ORG_CREATED = 'ORG_CREATED'
        ORG_SUSPENDED = 'ORG_SUSPENDED'
        ORG_REACTIVATED = 'ORG_REACTIVATED'
        ORG_DELETED = 'ORG_DELETED'

    action = models.CharField(max_length=20, choices=Action.choices)
    organization_id_ref = models.BigIntegerField()          # the id it had; the row may no longer exist
    organization_name = models.CharField(max_length=200)
    actor_name = models.CharField(max_length=150, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError('Platform events are append-only and cannot be modified.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Platform events are append-only and cannot be deleted.')


class Department(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='departments')
    name = models.CharField(max_length=120)

    class Meta:
        unique_together = ('organization', 'name')
        ordering = ['name']

    def __str__(self):
        return f'{self.name} ({self.organization})'


class Role(models.TextChoices):
    ADMIN = 'ADMIN', 'Admin'            # manages people, sees everything in the org
    MANAGER = 'MANAGER', 'Manager'      # uploads, verifies extracted records
    EMPLOYEE = 'EMPLOYEE', 'Employee'   # uploads and queries what they can access
    AUDITOR = 'AUDITOR', 'Auditor'      # read-only access to everything + audit log


class Membership(models.Model):
    """Links a Django user to exactly one organization with one role."""
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='membership')
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='memberships')
    department = models.ForeignKey(Department, on_delete=models.SET_NULL, null=True, blank=True, related_name='members')
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.EMPLOYEE)
    job_title = models.CharField(max_length=120, blank=True)
    avatar = models.ImageField(upload_to='avatars/', null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.user.username} @ {self.organization} [{self.role}]'

    # ---- capability helpers (single source of truth for RBAC) ----
    @property
    def is_admin(self):
        return self.role == Role.ADMIN

    @property
    def sees_everything(self):
        return self.role in (Role.ADMIN, Role.AUDITOR)

    @property
    def can_upload(self):
        return self.role in (Role.ADMIN, Role.MANAGER, Role.EMPLOYEE)

    @property
    def can_verify(self):
        return self.role in (Role.ADMIN, Role.MANAGER)

    @property
    def can_view_audit(self):
        return self.role in (Role.ADMIN, Role.AUDITOR)
