from rest_framework.permissions import BasePermission


def membership_of(user):
    return getattr(user, 'membership', None) if user and user.is_authenticated else None


def is_platform_admin(user):
    """Platform staff: a Django superuser who belongs to no organization."""
    return bool(user and user.is_authenticated and user.is_active and user.is_superuser
                and getattr(user, 'membership', None) is None)


def must_change_password(user):
    sec = getattr(user, 'security', None)
    return bool(sec and sec.must_change_password)


def must_set_up_two_factor(user):
    """The organization requires two-step sign-in and this person has not set it up yet."""
    m = getattr(user, 'membership', None)
    if m is None or not m.organization.require_two_factor:
        return False
    sec = getattr(user, 'security', None)
    return not (sec and sec.totp_enabled)


class IsOrgMember(BasePermission):
    """A member of an organization. While a temporary password is pending, only views that set
    `allowed_before_password_change = True` (the profile and the password change) can be used; while required
    two-step sign-in is not set up, only views that set `allowed_before_two_factor = True`."""
    message = 'You are not a member of any organization.'

    def has_permission(self, request, view):
        if membership_of(request.user) is None:
            return False
        if must_change_password(request.user) and not getattr(view, 'allowed_before_password_change', False):
            self.message = 'Choose your own password first: your current one was set by an admin.'
            return False
        if must_set_up_two_factor(request.user) and not getattr(view, 'allowed_before_two_factor', False):
            self.message = 'Your organization requires two-step sign-in. Set it up first.'
            return False
        return True


class IsPlatformAdmin(BasePermission):
    message = 'Only the DocuMind platform team can do this.'

    def has_permission(self, request, view):
        return is_platform_admin(request.user)


class IsMemberOrPlatformAdmin(BasePermission):
    message = 'You are not a member of any organization.'

    def has_permission(self, request, view):
        return is_platform_admin(request.user) or IsOrgMember().has_permission(request, view)


class IsOrgAdmin(IsOrgMember):
    message = 'Only organization admins can do this.'

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        self.message = IsOrgAdmin.message
        return membership_of(request.user).is_admin


class CanUpload(IsOrgMember):
    message = 'Your role cannot upload documents.'

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        self.message = CanUpload.message
        return request.method in ('GET', 'HEAD', 'OPTIONS') or membership_of(request.user).can_upload


class CanVerify(IsOrgMember):
    message = 'Only managers and admins can verify records.'

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        self.message = CanVerify.message
        return request.method in ('GET', 'HEAD', 'OPTIONS') or membership_of(request.user).can_verify


class CanViewAudit(IsOrgMember):
    message = 'Only admins and auditors can view the audit log.'

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        self.message = CanViewAudit.message
        return membership_of(request.user).can_view_audit
