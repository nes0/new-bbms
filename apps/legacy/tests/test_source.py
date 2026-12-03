import tempfile
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from django.test import SimpleTestCase

from apps.legacy.source import XmlDumpSource

# What `mysqldump --xml` writes (made-up rows; the format, columns and types are legacy's).
DUMP = """<?xml version="1.0"?>
<mysqldump xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<database name="bbms">
  <table_structure name="payments">
    <field Field="id" Type="int(10) unsigned" Null="NO" Key="PRI" Extra="auto_increment" Comment="" />
    <field Field="amount" Type="decimal(8,2)" Null="NO" Key="" Extra="" Comment="" />
    <field Field="fee" Type="double" Null="YES" Key="" Extra="" Comment="" />
    <field Field="reason" Type="varchar(255)" Null="NO" Key="" Extra="" Comment="" />
    <field Field="reference" Type="varchar(255)" Null="YES" Key="" Extra="" Comment="" />
    <field Field="paid" Type="tinyint(1)" Null="NO" Key="" Extra="" Comment="" />
    <field Field="created_at" Type="timestamp" Null="NO" Key="" Extra="" Comment="" />
    <field Field="paid_on" Type="date" Null="YES" Key="" Extra="" Comment="" />
    <field Field="duration" Type="time" Null="YES" Key="" Extra="" Comment="" />
  </table_structure>
  <table_data name="payments">
  <row>
    <field name="id">1</field>
    <field name="amount">25.50</field>
    <field name="fee">0.67</field>
    <field name="reason">subscription</field>
    <field name="reference" xsi:nil="true" />
    <field name="paid">1</field>
    <field name="created_at">2026-11-01 01:30:00</field>
    <field name="paid_on">2026-11-05</field>
    <field name="duration">01:02:03</field>
  </row>
  <row>
    <field name="id">2</field>
    <field name="amount">-3.00</field>
    <field name="fee" xsi:nil="true" />
    <field name="reason">box &amp; locker</field>
    <field name="reference"></field>
    <field name="paid">0</field>
    <field name="created_at">0000-00-00 00:00:00</field>
    <field name="paid_on">0000-00-00</field>
    <field name="duration">-00:00:30</field>
  </row>
  </table_data>
  <table_structure name="roles">
    <field Field="id" Type="int(10) unsigned" Null="NO" Key="PRI" Extra="auto_increment" Comment="" />
    <field Field="name" Type="varchar(255)" Null="NO" Key="" Extra="" Comment="" />
  </table_structure>
  <table_data name="roles">
  <row><field name="id">7</field><field name="name">trustees</field></row>
  <row><field name="id">3</field><field name="name">admin</field></row>
  </table_data>
  <table_structure name="empty_table">
    <field Field="id" Type="int(10)" Null="NO" Key="PRI" Extra="" Comment="" />
  </table_structure>
  <table_data name="empty_table">
  </table_data>
</database>
</mysqldump>
"""


class XmlDumpSourceTests(SimpleTestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "dump.xml"
        self.path.write_text(DUMP)
        self.source = XmlDumpSource(self.path)

    def test_values_have_the_types_the_mysql_driver_gives(self):
        first, second = self.source.rows("payments")
        self.assertEqual(
            first,
            {
                "id": 1,
                "amount": Decimal("25.50"),
                "fee": 0.67,
                "reason": "subscription",
                "reference": None,
                "paid": 1,
                "created_at": datetime(2026, 11, 1, 1, 30),
                "paid_on": date(2026, 11, 5),
                "duration": timedelta(hours=1, minutes=2, seconds=3),
            },
        )
        # NULL vs empty string, escaped text, negative numbers and times, and zero dates kept as text (as pymysql does).
        self.assertIsNone(second["fee"])
        self.assertEqual(second["reference"], "")
        self.assertEqual(second["reason"], "box & locker")
        self.assertEqual(second["amount"], Decimal("-3.00"))
        self.assertEqual(second["duration"], -timedelta(seconds=30))
        self.assertEqual(second["created_at"], "0000-00-00 00:00:00")
        self.assertEqual(second["paid_on"], "0000-00-00")

    def test_counts_and_order(self):
        self.assertEqual(self.source.count("payments"), 2)
        self.assertEqual(self.source.count("empty_table"), 0)
        self.assertEqual(list(self.source.rows("empty_table")), [])
        # Rows come in the dump's order (primary key, with --order-by-primary) unless another order is asked for.
        self.assertEqual([r["id"] for r in self.source.rows("roles")], [7, 3])
        self.assertEqual([r["name"] for r in self.source.rows("roles", order_by="name")], ["admin", "trustees"])

    def test_a_missing_table_or_a_file_that_isnt_a_dump(self):
        with self.assertRaisesMessage(KeyError, "no table 'users'"):
            list(self.source.rows("users"))
        other = self.path.with_name("other.xml")
        other.write_text("<html><body>nope</body></html>")
        with self.assertRaisesMessage(ValueError, "isn't a mysqldump --xml file"):
            XmlDumpSource(other)
        other.write_text("-- MySQL dump 10.13 (the SQL format, not --xml)")
        with self.assertRaisesMessage(ValueError, "isn't a mysqldump --xml file"):
            XmlDumpSource(other)
