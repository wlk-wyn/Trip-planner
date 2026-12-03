import unittest
from datetime import datetime, timedelta

from app.services.admission_status import TAIZIWAN_SOURCE, admission_status, trip_admissions
from app.services.visitor_access import CHINA
from app.models.schemas import Attraction
from test_visitor_access import palace

NOW = datetime(2026, 12, 3, 12, tzinfo=CHINA)
PLACE = dict(name="杭州西湖风景名胜区-太子湾公园", poi_id="B023B02074",
             location=dict(longitude=120.142177, latitude=30.225470))


class AdmissionStatusTests(unittest.TestCase):
    def test_free_admission_does_not_claim_no_reservation(self):
        status = admission_status("杭州市", PLACE, "2026-12-08", now=NOW)
        self.assertEqual((status["ticket"], status["reservation"]), ("free", "unverified"))
        self.assertEqual(status["source_url"], TAIZIWAN_SOURCE)
        self.assertIn("临时预约", status["note"])

    def test_namesake_gate_wrong_id_or_city_never_inherits_policy(self):
        for city, place in [
            ("苏州", PLACE), ("杭州", {**PLACE, "poi_id": "bad"}),
            ("杭州", {**PLACE, "name": "太子湾公园北门"}),
            ("杭州", {**PLACE, "location": {"longitude": 121, "latitude": 31}}),
        ]:
            result = admission_status(city, place, "2026-12-08", now=NOW)
            self.assertEqual((result["ticket"], result["reservation"]), ("unverified", "unverified"))
            self.assertIsNone(result["source_url"])

    def test_expiry_and_out_of_scope_dates_never_claim_current_policy(self):
        for today, visiting in ((NOW, "2027-03-06"), (NOW, "2026-12-01"), (NOW + timedelta(days=31), "2027-01-05"),
                                (NOW - timedelta(days=1), "2026-12-08")):
            result = admission_status("杭州", PLACE, visiting, now=today)
            self.assertEqual(result["ticket"], "unverified")
            self.assertEqual(result["reservation"], "unverified")

    def test_reviewed_free_venue_can_require_reservation(self):
        venue = dict(name="中国国家博物馆", poi_id="B000A83U0P",
                     location=dict(longitude=116.4, latitude=39.905))
        result = admission_status("北京", venue, "2026-10-27", now=datetime(2026, 10, 22, tzinfo=CHINA))
        self.assertEqual((result["ticket"], result["reservation"]), ("free", "required"))

    def test_batched_by_date_and_id_not_by_display_name(self):
        plan, place = palace()
        plan.city = "杭州"
        target = Attraction(**(place.model_dump() | PLACE))
        plan.days[0].date = "2026-12-08"
        plan.days[0].attractions = [target]
        rows = trip_admissions(plan, now=NOW)
        self.assertEqual(rows["2026-12-08"][target.item_id]["ticket"], "free")
