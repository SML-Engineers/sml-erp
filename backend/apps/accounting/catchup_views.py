"""The catch-up period API (P2-30). Rules live in catchup.py: the Director opens it, moves
its end and closes it ("close period" right, checked in the service)."""

from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import AreaAccess

from . import catchup
from .services import AccountingError


class ChangeIn(serializers.Serializer):
    action = serializers.ChoiceField(choices=["open", "change_end", "close"])
    start = serializers.DateField(required=False)
    end = serializers.DateField(required=False)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


class CatchUpView(APIView):
    permission_classes = [AreaAccess]
    access_area = "accounting"
    access_also_area = "sales"
    access_write_level = "view"  # the service requires the Director's right

    def get(self, request):
        return Response({"period": catchup.as_dict(catchup.current())})

    def post(self, request):
        body = ChangeIn(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        reason = data.get("reason", "")
        try:
            if data["action"] == "open":
                catchup.open_(request.user, data.get("start"), data.get("end"))
            elif data["action"] == "change_end":
                catchup.change_end(request.user, data.get("end"), reason)
            else:
                catchup.close(request.user, reason)
        except AccountingError as error:
            return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {
                "period": catchup.as_dict(catchup.current()),
            }
        )
