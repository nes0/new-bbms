"""
Emailing the daily comparison report (spec 08 §8.3) to the build team.

The shadow site sends no other email: its EMAIL_BACKEND drops everything. This goes through its own SMTP login
(SHADOW_REPORT_EMAIL_*), only to SHADOW_REPORT_TO, and only when all of that is set. The email holds the counts and
the first differences of each section (members by legacy id) and links to the full report, which only admins can open.
A failure is logged and never stops the refresh.
"""

import logging

from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)

ROWS_PER_SECTION = 20


def configured() -> bool:
    return bool(settings.SHADOW_SITE and settings.SHADOW_REPORT_TO and settings.SHADOW_REPORT_EMAIL_HOST)


def send(report) -> bool:
    """Email the report. Returns whether it was sent."""
    if not configured():
        return False
    sections = [
        {
            **section,
            "lines": [" · ".join(f"{k}: {v}" for k, v in row.items()) for row in section["rows"]][:ROWS_PER_SECTION],
        }
        for section in report.sections
    ]
    body = render_to_string(
        "shadow/emails/report.txt", {"report": report, "sections": sections, "site_url": settings.SITE_URL}
    )
    subject = f"BBMS shadow: {report.differences} difference{'s' if report.differences != 1 else ''}, " + (
        f"{report.made_at:%a %-d %b %Y}"
    )
    try:
        connection = get_connection(
            settings.SHADOW_REPORT_EMAIL_BACKEND,
            host=settings.SHADOW_REPORT_EMAIL_HOST,
            port=settings.SHADOW_REPORT_EMAIL_PORT,
            username=settings.SHADOW_REPORT_EMAIL_USER,
            password=settings.SHADOW_REPORT_EMAIL_PASSWORD,
            use_tls=True,
            timeout=20,
        )
        EmailMessage(
            subject,
            body,
            settings.SHADOW_REPORT_FROM or settings.DEFAULT_FROM_EMAIL,
            settings.SHADOW_REPORT_TO,
            connection=connection,
        ).send()
    except Exception as error:  # noqa: BLE001 - a report that can't be emailed is still on the site
        logger.warning("Couldn't email the comparison report: %s", type(error).__name__)
        return False
    logger.info("Emailed the comparison report to %s address(es)", len(settings.SHADOW_REPORT_TO))
    return True
