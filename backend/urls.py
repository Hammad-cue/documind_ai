from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve
from rest_framework.routers import DefaultRouter

from backend.health import health
from accounts.platform import PlatformEventListView, PlatformOrganizationListView, PlatformOrganizationView
from accounts.views import (DepartmentViewSet, LoginView, LogoutView, MemberViewSet, SessionRefreshView, MeView, OrganizationView, PasswordChangeView,
                            PasswordCheckView, PasswordResetConfirmView, PasswordResetRequestView, RecoveryCodesView,
                            RegisterOrganizationView, TwoFactorDisableView, TwoFactorEnableView, TwoFactorSetupView,
                            TwoFactorVerifyView)
from assistant.views import AskStreamView, AskView, ConversationDetailView, ConversationListView
from audit.views import AuditListView
from notifications.views import NotificationListView, NotificationReadView
from documents.views import (DocumentViewSet, FieldCreateView, FieldHistoryView, FieldView, RecordListView,
                             ReviewQueueView)

router = DefaultRouter()
router.register('documents', DocumentViewSet, basename='document')
router.register('org/departments', DepartmentViewSet, basename='department')
router.register('org/members', MemberViewSet, basename='member')

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/health/', health),
    # auth
    path('api/auth/register-organization/', RegisterOrganizationView.as_view()),
    path('api/auth/token/', LoginView.as_view()),
    path('api/auth/token/refresh/', SessionRefreshView.as_view()),
    path('api/auth/logout/', LogoutView.as_view()),
    path('api/auth/me/', MeView.as_view()),
    path('api/auth/password/change/', PasswordChangeView.as_view()),
    path('api/auth/password/check/', PasswordCheckView.as_view()),
    path('api/auth/password/reset/', PasswordResetRequestView.as_view()),
    path('api/auth/password/reset/confirm/', PasswordResetConfirmView.as_view()),
    path('api/auth/two-factor/', TwoFactorSetupView.as_view()),
    path('api/auth/two-factor/enable/', TwoFactorEnableView.as_view()),
    path('api/auth/two-factor/disable/', TwoFactorDisableView.as_view()),
    path('api/auth/two-factor/recovery-codes/', RecoveryCodesView.as_view()),
    path('api/auth/two-factor/verify/', TwoFactorVerifyView.as_view()),
    # the organization (its admins) and the platform (DocuMind staff)
    path('api/org/', OrganizationView.as_view()),
    path('api/platform/organizations/', PlatformOrganizationListView.as_view()),
    path('api/platform/organizations/<int:pk>/', PlatformOrganizationView.as_view()),
    path('api/platform/organizations/<int:pk>/<str:op>/', PlatformOrganizationView.as_view()),
    path('api/platform/events/', PlatformEventListView.as_view()),
    # records
    path('api/records/', RecordListView.as_view()),
    path('api/records/review-queue/', ReviewQueueView.as_view()),
    path('api/records/fields/', FieldCreateView.as_view()),
    path('api/records/fields/<int:pk>/', FieldView.as_view()),
    path('api/records/fields/<int:pk>/history/', FieldHistoryView.as_view()),
    # assistant
    path('api/assistant/ask/', AskView.as_view()),
    path('api/assistant/ask/stream/', AskStreamView.as_view()),
    path('api/assistant/conversations/', ConversationListView.as_view()),
    path('api/assistant/conversations/<int:pk>/', ConversationDetailView.as_view()),
    # audit
    path('api/audit/', AuditListView.as_view()),
    # notifications
    path('api/notifications/', NotificationListView.as_view()),
    path('api/notifications/read/', NotificationReadView.as_view()),
    path('api/', include(router.urls)),
]

# Only avatars are public. Documents are served through /api/documents/<id>/file/ with permission checks.
# Served by Django in production too (small files, few users); nginx forwards /media/avatars/ here.
urlpatterns += [re_path(r'^media/avatars/(?P<path>.+)$', serve, {'document_root': settings.MEDIA_ROOT / 'avatars'})]
