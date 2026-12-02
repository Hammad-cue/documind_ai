from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import Department, Membership, Role
from .security import check_username


def password_field():
    # spaces inside a password are allowed (NIST); leading/trailing spaces are trimmed here and at sign-in alike
    return serializers.CharField(write_only=True, max_length=200, style={'input_type': 'password'})


def check_password_rules(password, user, field='password'):
    """Run the password rules (settings.AUTH_PASSWORD_VALIDATORS) for `user`, which may be unsaved."""
    try:
        validate_password(password, user)
    except DjangoValidationError as e:
        raise serializers.ValidationError({field: list(e.messages)})


def username_field():
    return serializers.CharField(max_length=30)


def clean_username(v):
    try:
        v = check_username(v)
    except DjangoValidationError as e:
        raise serializers.ValidationError(e.messages[0])
    if User.objects.filter(username__iexact=v).exists():
        raise serializers.ValidationError('This username is already taken.')
    return v


def clean_new_email(v, exclude_user=None):
    v = (v or '').strip()
    if not v:
        return v
    qs = User.objects.filter(email__iexact=v)
    if exclude_user is not None:
        qs = qs.exclude(pk=exclude_user.pk)
    if qs.exists():
        raise serializers.ValidationError('This email is already used by another account.')
    return v


class DepartmentSerializer(serializers.ModelSerializer):
    member_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Department
        fields = ('id', 'name', 'member_count')


class MemberSerializer(serializers.ModelSerializer):
    """A person in the organization (User + Membership flattened)."""
    id = serializers.IntegerField(source='user.id', read_only=True)
    username = serializers.CharField(source='user.username', read_only=True)
    email = serializers.EmailField(source='user.email', read_only=True)
    first_name = serializers.CharField(source='user.first_name', read_only=True)
    last_name = serializers.CharField(source='user.last_name', read_only=True)
    is_active = serializers.BooleanField(source='user.is_active', read_only=True)
    department_name = serializers.CharField(source='department.name', read_only=True, default=None)
    full_name = serializers.SerializerMethodField()
    avatar = serializers.SerializerMethodField()
    must_change_password = serializers.SerializerMethodField()
    two_factor = serializers.SerializerMethodField()

    class Meta:
        model = Membership
        fields = ('id', 'username', 'email', 'first_name', 'last_name', 'full_name', 'is_active',
                  'role', 'department', 'department_name', 'job_title', 'avatar', 'must_change_password', 'two_factor')

    def get_must_change_password(self, m):
        sec = getattr(m.user, 'security', None)
        return bool(sec and sec.must_change_password)

    def get_two_factor(self, m):
        sec = getattr(m.user, 'security', None)
        return bool(sec and sec.totp_enabled)

    def get_avatar(self, m):
        if not m.avatar:
            return None
        request = self.context.get('request')
        return request.build_absolute_uri(m.avatar.url) if request else m.avatar.url

    def get_full_name(self, m):
        return m.user.get_full_name() or m.user.username


class MemberCreateSerializer(serializers.Serializer):
    username = username_field()
    email = serializers.EmailField(required=False, allow_blank=True)
    first_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    last_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    password = password_field()            # temporary: the person must choose their own at first sign-in
    role = serializers.ChoiceField(choices=Role.choices, default=Role.EMPLOYEE)
    department = serializers.PrimaryKeyRelatedField(queryset=Department.objects.all(), required=False, allow_null=True)
    job_title = serializers.CharField(required=False, allow_blank=True, max_length=120)

    def validate_username(self, v):
        return clean_username(v)

    def validate_email(self, v):
        return clean_new_email(v)

    def validate(self, attrs):
        candidate = User(username=attrs['username'], email=attrs.get('email', ''),
                         first_name=attrs.get('first_name', ''), last_name=attrs.get('last_name', ''))
        check_password_rules(attrs['password'], candidate)
        return attrs


class MemberUpdateSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=Role.choices, required=False)
    department = serializers.PrimaryKeyRelatedField(queryset=Department.objects.all(), required=False, allow_null=True)
    job_title = serializers.CharField(required=False, allow_blank=True, max_length=120)
    is_active = serializers.BooleanField(required=False)


class RegisterOrganizationSerializer(serializers.Serializer):
    organization_name = serializers.CharField(max_length=200)
    username = username_field()
    email = serializers.EmailField()
    first_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    last_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    password = password_field()
    password_confirm = password_field()

    def validate_organization_name(self, v):
        v = ' '.join(v.split())
        if len(v) < 2:
            raise serializers.ValidationError('Enter the organization’s name.')
        return v

    def validate_username(self, v):
        return clean_username(v)

    def validate_email(self, v):
        v = clean_new_email(v)
        if not v:
            raise serializers.ValidationError('Enter an email address: it is used to reset your password.')
        return v

    def validate(self, attrs):
        if attrs['password'] != attrs['password_confirm']:
            raise serializers.ValidationError({'password_confirm': 'The two passwords don’t match.'})
        candidate = User(username=attrs['username'], email=attrs['email'],
                         first_name=attrs.get('first_name', ''), last_name=attrs.get('last_name', ''))
        candidate._organization_name = attrs['organization_name']
        check_password_rules(attrs['password'], candidate)
        return attrs


class PasswordChangeSerializer(serializers.Serializer):
    current_password = password_field()
    new_password = password_field()
    new_password_confirm = password_field()

    def validate(self, attrs):
        user = self.context['user']
        if not user.check_password(attrs['current_password']):
            raise serializers.ValidationError({'current_password': 'Your current password is not right.'})
        if attrs['new_password'] != attrs['new_password_confirm']:
            raise serializers.ValidationError({'new_password_confirm': 'The two passwords don’t match.'})
        if attrs['new_password'] == attrs['current_password']:
            raise serializers.ValidationError({'new_password': 'Choose a password different from the current one.'})
        check_password_rules(attrs['new_password'], user, 'new_password')
        return attrs


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField(max_length=64)
    token = serializers.CharField(max_length=128)
    new_password = password_field()
    new_password_confirm = password_field()

    def validate(self, attrs):
        if attrs['new_password'] != attrs['new_password_confirm']:
            raise serializers.ValidationError({'new_password_confirm': 'The two passwords don’t match.'})
        return attrs


class AdminSetPasswordSerializer(serializers.Serializer):
    password = password_field()


class PasswordCheckSerializer(serializers.Serializer):
    """For the live checklist under password fields: the same rules the server applies on save."""
    password = serializers.CharField(max_length=200)
    username = serializers.CharField(required=False, allow_blank=True, max_length=150)
    email = serializers.CharField(required=False, allow_blank=True, max_length=254)
    first_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    last_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    organization_name = serializers.CharField(required=False, allow_blank=True, max_length=200)


class OrganizationUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200, required=False)
    require_two_factor = serializers.BooleanField(required=False)

    def validate_name(self, v):
        v = ' '.join(v.split())
        if len(v) < 2:
            raise serializers.ValidationError('Enter the organization’s name.')
        return v


class OrganizationDeleteSerializer(serializers.Serializer):
    confirm_name = serializers.CharField(max_length=200)
    password = password_field()


class MeSerializer(serializers.Serializer):
    first_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    last_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    email = serializers.EmailField(required=False)
    job_title = serializers.CharField(required=False, allow_blank=True, max_length=120)
    avatar = serializers.ImageField(required=False, allow_null=True)

    def validate_email(self, v):
        v = clean_new_email(v, exclude_user=self.context.get('user'))
        if not v:
            raise serializers.ValidationError('Enter an email address: it is used to reset your password.')
        return v

    def validate_avatar(self, f):
        if f and f.size > 2 * 1024 * 1024:
            raise serializers.ValidationError('Avatar must be 2 MB or smaller.')
        return f


def me_payload(user, request=None):
    sec = getattr(user, 'security', None)
    base = {
        'id': user.id, 'username': user.username, 'email': user.email,
        'first_name': user.first_name, 'last_name': user.last_name,
        'full_name': user.get_full_name() or user.username,
        'must_change_password': bool(sec and sec.must_change_password),
        'password_changed_at': sec.password_changed_at if sec else None,
        'two_factor': bool(sec and sec.totp_enabled),
    }
    m = getattr(user, 'membership', None)
    base['must_set_up_two_factor'] = bool(m and m.organization.require_two_factor and not base['two_factor'])
    if m is None:   # platform staff: no organization, only the platform pages
        return {**base, 'job_title': '', 'avatar': None, 'role': 'PLATFORM', 'role_label': 'Platform admin',
                'platform': True, 'organization': None, 'department': None,
                'can': {'upload': False, 'verify': False, 'view_audit': False, 'manage_team': False,
                        'manage_org': False, 'see_everything': False, 'platform': True}}
    avatar = m.avatar.url if m.avatar else None
    if avatar and request is not None:
        avatar = request.build_absolute_uri(avatar)
    return {
        **base,
        'job_title': m.job_title, 'avatar': avatar,
        'role': m.role, 'role_label': m.get_role_display(), 'platform': False,
        'organization': {'id': m.organization_id, 'name': m.organization.name,
                         'require_two_factor': m.organization.require_two_factor},
        'department': {'id': m.department_id, 'name': m.department.name} if m.department_id else None,
        'can': {
            'upload': m.can_upload, 'verify': m.can_verify, 'view_audit': m.can_view_audit,
            'manage_team': m.is_admin, 'manage_org': m.is_admin, 'see_everything': m.sees_everything,
            'platform': False,
        },
    }
