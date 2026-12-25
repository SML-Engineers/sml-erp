"""The relationship map of a document (apps.core.relationship_map)."""

from django.http import Http404
from rest_framework.response import Response
from rest_framework.views import APIView

from . import relationship_map
from .permissions import IsFullyAuthenticated


class RelationshipMapView(APIView):
    """Anyone signed in may ask; the service shows only the documents they may open, and
    answers 404 for a start document they may not open (rule 8)."""

    permission_classes = [IsFullyAuthenticated]

    def get(self, request, kind, pk):
        view = request.query_params.get("view", "tree")
        try:
            return Response(relationship_map.build(request.user, kind, pk, view))
        except relationship_map.MapError:
            raise Http404 from None
