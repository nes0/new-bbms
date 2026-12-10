from django.db import migrations, models

FIELDS = ("status", "subscription_expires", "payment_method")


def baseline_for_the_newest_report(apps, schema_editor):
    """On the shadow site, the copy as it is now (unchanged since the morning's import: until this release every dry
    run was rolled back) becomes the newest report's baseline, so the next refresh doesn't take the shadow's own
    overnight changes as legacy's. Elsewhere there are no reports: nothing to do."""
    report = apps.get_model("shadow", "ComparisonReport").objects.order_by("-made_at").first()
    if report is None:
        return
    members = apps.get_model("members", "Member").objects.values("pk", "legacy_id", *FIELDS)
    report.baseline = {
        str(row["legacy_id"] if row["legacy_id"] is not None else f"new-{row['pk']}"): {
            field: row[field].isoformat() if hasattr(row[field], "isoformat") else row[field] for field in FIELDS
        }
        for row in members
    }
    report.save(update_fields=["baseline"])


class Migration(migrations.Migration):
    dependencies = [
        ("shadow", "0002_comparison"),
        ("members", "0014_theme"),
    ]

    operations = [
        migrations.AddField(
            model_name="comparisonreport",
            name="baseline",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.RunPython(baseline_for_the_newest_report, migrations.RunPython.noop),
    ]
