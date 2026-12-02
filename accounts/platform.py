"""The DocuMind platform team's view of every organization: oversight, suspension and removal.

Platform admins are Django superusers who belong to no organization. They see each organization's size and
activity, never its documents or questions.
"""
from django.db.models import Max
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import AuditEvent

from .models import Organization, PlatformEvent
from .permissions import IsPlatformAdmin
from .security import delete_organization, end_sessions
from .views import org_summary


def platform_row(org):
    last = AuditEvent.objects.filter(organization=org).aggregate(t=Max('created_at'))['t']
    return {**org_summary(org), 'slug': org.slug, 'suspended_at': org.suspended_at,
            'suspended_reason': org.suspended_reason, 'last_activity': last}


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300)


class ConfirmNameSerializer(serializers.Serializer):
    confirm_name = serializers.CharField(max_length=200)
    reason = serializers.CharField(max_length=300, required=False, allow_blank=True)


class PlatformOrganizationListView(APIView):
    permission_classes = [IsPlatformAdmin]

    def get(self, request):
        orgs = Organization.objects.order_by('-created_at')
        rows = [platform_row(o) for o in orgs]
        return Response({
            'organizations': rows,
            'totals': {'organizations': len(rows), 'active': sum(r['is_active'] for r in rows),
                       'members': sum(r['members'] for r in rows), 'documents': sum(r['documents'] for r in rows),
                       'storage_bytes': sum(r['storage_bytes'] for r in rows)},
        })


class PlatformOrganizationView(APIView):
    permission_classes = [IsPlatformAdmin]

    def _org(self, pk):
        return Organization.objects.filter(pk=pk).first()

    def post(self, request, pk, op):
        org = self._org(pk)
        if org is None:
            return Response(status=404)
        if op == 'suspend':
            s = ReasonSerializer(data=request.data)
            s.is_valid(raise_exception=True)
            org.is_active, org.suspended_at = False, timezone.now()
            org.suspended_reason = s.validated_data['reason']
            org.save(update_fields=['is_active', 'suspended_at', 'suspended_reason'])
            for m in org.memberships.select_related('user'):
                end_sessions(m.user)                 # everyone in it is signed out now
            action, meta = PlatformEvent.Action.ORG_SUSPENDED, {'reason': org.suspended_reason}
        elif op == 'reactivate':
            org.is_active, org.suspended_at, org.suspended_reason = True, None, ''
            org.save(update_fields=['is_active', 'suspended_at', 'suspended_reason'])
            action, meta = PlatformEvent.Action.ORG_REACTIVATED, {}
        else:
            return Response(status=404)
        PlatformEvent.objects.create(action=action, organization_id_ref=org.id, organization_name=org.name,
                                     actor_name=request.user.username, metadata=meta)
        return Response(platform_row(org))

    def delete(self, request, pk):
        org = self._org(pk)
        if org is None:
            return Response(status=404)
        s = ConfirmNameSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        if ' '.join(s.validated_data['confirm_name'].split()).lower() != org.name.lower():
            return Response({'confirm_name': 'Type the organization’s name exactly as shown.'}, status=400)
        stats = delete_organization(org, actor_name=request.user.username, by_platform=True,
                                    reason=s.validated_data.get('reason', ''))
        return Response({'detail': f'{org.name} has been deleted.', **stats})


class PlatformEventListView(APIView):
    permission_classes = [IsPlatformAdmin]

    def get(self, request):
        events = PlatformEvent.objects.all()[:200]
        return Response([{'id': e.id, 'action': e.action, 'organization_id': e.organization_id_ref,
                          'organization_name': e.organization_name, 'actor': e.actor_name,
                          'metadata': e.metadata, 'created_at': e.created_at} for e in events])
