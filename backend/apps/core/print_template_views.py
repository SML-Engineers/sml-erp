"""The template designer's API (owner, 13 Nov 2026). Rules live in print_templates.py: the
Admin and the Director save, reset, bring back and preview; anyone with Settings view sees
the layouts and their history."""

import mimetypes

from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from . import print_templates
from .models import PrintImage
from .permissions import AreaAccess, IsFullyAuthenticated
from .print_templates import TemplateError


def _error(error):
    return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)


class _Templates(APIView):
    permission_classes = [AreaAccess]
    access_area = "settings"
    access_write_level = "view"  # the service checks "edit_print_templates"


class PrintTemplateListView(_Templates):
    def get(self, request):
        return Response(
            {
                "documents": print_templates.documents(),
                "can_edit": print_templates.can_edit(request.user),
            }
        )


def _design_id(request):
    return request.query_params.get("design") or request.data.get("design")


class PrintTemplateView(_Templates):
    def get(self, request, document):
        try:
            return Response(print_templates.page(request.user, document, _design_id(request)))
        except TemplateError as error:
            return _error(error)

    def post(self, request, document):
        """Save the layout of a template (the default if none is named) as a new version,
        reset it, or bring back an old version."""
        data = request.data
        design = _design_id(request)
        try:
            if data.get("reset"):
                print_templates.reset(request.user, document, design)
            elif data.get("restore"):
                print_templates.restore(request.user, document, data.get("restore"), design)
            else:
                print_templates.save(
                    request.user, document, data.get("layout"), data.get("note"), design
                )
            return Response(print_templates.page(request.user, document, design))
        except TemplateError as error:
            return _error(error)


class PrintDesignListView(_Templates):
    def post(self, request, document):
        """A new named template, copied from another (or from the default)."""
        try:
            new = print_templates.copy(
                request.user, document, request.data.get("name"), request.data.get("copy_from")
            )
            return Response(print_templates.page(request.user, document, new.pk), status=201)
        except TemplateError as error:
            return _error(error)


class PrintDesignView(_Templates):
    ACTIONS = {
        "make_default": print_templates.make_default,
        "archive": print_templates.archive,
        "bring_back": print_templates.bring_back,
    }

    def post(self, request, document, pk):
        """Rename a template, make it the default, delete (archive) it or bring it back."""
        action = request.data.get("action")
        try:
            if action == "rename":
                print_templates.rename(request.user, document, pk, request.data.get("name"))
            elif action in self.ACTIONS:
                self.ACTIONS[action](request.user, document, pk)
            else:
                return _error("Unknown action.")
            show = None if action == "archive" else pk
            return Response(print_templates.page(request.user, document, show))
        except TemplateError as error:
            return _error(error)


class PrintChoicesView(APIView):
    """The templates anyone printing a document may pick from (names only)."""

    permission_classes = [IsFullyAuthenticated]

    def get(self, request, document):
        try:
            return Response({"templates": print_templates.choices(document)})
        except TemplateError as error:
            return _error(error)


class PrintTemplatePreviewView(_Templates):
    def post(self, request, document):
        try:
            pdf = print_templates.preview(request.user, document, request.data.get("layout"))
        except TemplateError as error:
            return _error(error)
        answer = HttpResponse(pdf, content_type="application/pdf")
        answer["Content-Disposition"] = f'inline; filename="{document}-preview.pdf"'
        return answer


class PrintTemplateContentsView(_Templates):
    def post(self, request, document):
        """What each block prints for the latest real document, for the designer page."""
        try:
            return Response(
                print_templates.contents(request.user, document, request.data.get("layout"))
            )
        except TemplateError as error:
            return _error(error)


class PrintImageListView(_Templates):
    parser_classes = [MultiPartParser]

    def post(self, request):
        """Upload a picture for templates (Admin and Director)."""
        try:
            image = print_templates.upload_image(
                request.user, request.FILES.get("file"), request.data.get("name", "")
            )
        except TemplateError as error:
            return _error(error)
        return Response(
            {"id": image.pk, "images": print_templates.images()}, status=status.HTTP_201_CREATED
        )


class PrintImageView(_Templates):
    def get(self, request, pk):
        """The picture itself, to show in the designer."""
        image = get_object_or_404(PrintImage, pk=pk)
        content_type = mimetypes.guess_type(image.file.name)[0] or "application/octet-stream"
        return FileResponse(image.file.open("rb"), content_type=content_type)

    def post(self, request, pk):
        """Take the picture off the list (templates using it keep printing it)."""
        try:
            print_templates.archive_image(request.user, pk)
        except TemplateError as error:
            return _error(error)
        return Response({"images": print_templates.images()})
