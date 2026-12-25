"""The company snapshot API (owner, 25 Dec 2026). The page needs Dashboard: View; each tab then
checks its own area and the user's divisions in the service (snapshot.allowed), so a tab the
user may not see answers 403."""

from rest_framework.response import Response
from rest_framework.views import APIView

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
            return Response(snapshot.tab(request.user, tab, request.query_params))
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
