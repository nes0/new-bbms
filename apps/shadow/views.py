"""The daily comparison reports, for admins (spec 08 §8.3). Only on the shadow site."""

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.http import Http404
from django.shortcuts import get_object_or_404, render

from .models import ComparisonReport


def _shadow_only():
    if not settings.SHADOW_SITE:
        raise Http404


@staff_member_required
def reports(request):
    _shadow_only()
    return render(request, "shadow/reports.html", {"reports": ComparisonReport.objects.all()[:120]})


@staff_member_required
def report(request, pk):
    _shadow_only()
    found = get_object_or_404(ComparisonReport, pk=pk)
    sections = []
    for section in found.sections:
        columns = list(section["rows"][0]) if section["rows"] else []
        rows = [[row.get(c) for c in columns] for row in section["rows"]]
        sections.append({"explained": 0, **section, "columns": columns, "table": rows})
    return render(request, "shadow/report.html", {"report": found, "sections": sections})
