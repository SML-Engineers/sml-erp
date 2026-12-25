"""The search box at the top of every page (apps/core/search.py)."""

from rest_framework.response import Response
from rest_framework.views import APIView

from . import search
from .permissions import IsFullyAuthenticated


class SearchView(APIView):
    """Open to every signed-in user: each kind of record checks its own area and the user's
    divisions on the server (search.kinds_for), so a user finds only what their own list pages
    would show."""

    permission_classes = [IsFullyAuthenticated]

    def get(self, request):
        return Response(
            search.search(
                request.user,
                request.query_params.get("q", "")[:100],
                request.query_params.get("kind", ""),
            )
        )
