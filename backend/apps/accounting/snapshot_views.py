"""The company snapshot API (owner, 25 Dec 2026). The page needs Dashboard: View; each tab then
checks its own area and the user's divisions in the service (snapshot.allowed), so a tab the
user may not see answers 403."""

from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import exports
from apps.core.permissions import AreaAccess

from . import snapshot


class _Snapshot(APIView):
    permission_classes = [AreaAccess]
    access_area = "dashboard"


class SnapshotView(_Snapshot):
    """Which tabs the user may open, and their divisions."""

    def get(self, request):
        return Response(snapshot.overview(request.user))


class SnapshotTabView(_Snapshot):
    def get(self, request, tab):
        try:
            body = snapshot.tab(request.user, tab, request.query_params)
            fmt = exports.wanted(request)
            if fmt:
                # Owner, 25 Dec 2026: the tab's figures and lists, for those who may download.
                return exports.sections_response(
                    fmt,
                    request,
                    title=f"Company snapshot: {tab}",
                    subtitle=f"As at {timezone.localdate():%d/%m/%Y}",
                    sections=exports.auto_sections(body),
                    filename=f"snapshot-{tab}",
                )
            return Response(body)
        except PermissionError:
            return Response(
                {"detail": "You do not have access to this part of the snapshot."}, status=403
            )
        except snapshot.SnapshotError as error:
            return Response({"detail": str(error)}, status=400)


class SnapshotCustomersView(_Snapshot):
    """Customers to choose from on the customer tab."""

    def get(self, request):
        if not snapshot.allowed(request.user, "customer"):
            return Response({"detail": "You do not have access to customers."}, status=403)
        return Response(snapshot.find_customers(request.user, request.query_params.get("q", "")))
