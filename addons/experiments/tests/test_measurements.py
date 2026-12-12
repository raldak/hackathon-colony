"""Metabolic measurements: the arithmetic, the corrections, and the shapes.

The statistics here are tested against values worked by hand, not against the code's own output.
A group mean on a screen is the number that ends up in a figure and then in a paper, so "it
returns something plausible" is not a test.
"""

from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model

from colony.models import Membership

from addons.experiments import measures, services
from addons.experiments.models import AssaySession, Measurement

from .test_studies import StudyTestCase


class MeasurementTestCase(StudyTestCase):
    def setUp(self):
        super().setUp()
        self.vehicle_animals = []
        self.treated_animals = []
        for i in range(3):
            self.vehicle_animals.append(
                services.assign_mouse(self.experiment, self.vehicle, self.mouse(f"SYN-V{i}")))
            self.treated_animals.append(
                services.assign_mouse(self.experiment, self.treated, self.mouse(f"SYN-T{i}")))


class RecordingTests(MeasurementTestCase):
    def test_a_reading_lands_with_its_default_units(self):
        reading = services.record_measurement(self.vehicle_animals[0], "body_weight", 24.3)
        self.assertEqual(reading.units, "g")
        self.assertEqual(reading.recorded_on, self.today)

    def test_a_measure_is_normalized_so_one_thing_has_one_key(self):
        reading = services.record_measurement(self.vehicle_animals[0], "  Body Weight ", 24.3)
        self.assertEqual(reading.measure, "body_weight")

    def test_weighing_twice_in_a_day_is_a_correction_not_a_second_point(self):
        services.record_measurement(self.vehicle_animals[0], "body_weight", 24.3)
        services.record_measurement(self.vehicle_animals[0], "body_weight", 25.1)
        readings = Measurement.objects.filter(assignment=self.vehicle_animals[0],
                                              measure="body_weight")
        self.assertEqual(readings.count(), 1)
        self.assertAlmostEqual(readings.first().value, 25.1)

    def test_a_correction_says_what_it_replaced(self):
        services.record_measurement(self.vehicle_animals[0], "body_weight", 24.3)
        services.record_measurement(self.vehicle_animals[0], "body_weight", 25.1)
        event = self.vehicle_animals[0].mouse.events.get(kind="measurement.corrected")
        self.assertAlmostEqual(event.payload["was"], 24.3)
        self.assertAlmostEqual(event.payload["now"], 25.1)

    def test_recording_the_same_value_again_changes_nothing(self):
        first = services.record_measurement(self.vehicle_animals[0], "body_weight", 24.3)
        again = services.record_measurement(self.vehicle_animals[0], "body_weight", 24.3)
        self.assertEqual(first.pk, again.pk)
        self.assertFalse(self.vehicle_animals[0].mouse.events
                         .filter(kind="measurement.corrected").exists())

    def test_a_wild_value_is_recorded_not_refused(self):
        """A glucose of 600 is a finding. An app that refuses it teaches people to use paper."""
        reading = services.record_measurement(self.vehicle_animals[0], "glucose", 600)
        self.assertAlmostEqual(reading.value, 600)

    def test_minutes_without_a_session_are_refused(self):
        with self.assertRaises(services.StudyError) as caught:
            services.record_measurement(self.vehicle_animals[0], "glucose", 120, minutes=30)
        self.assertIn("challenge session", str(caught.exception))

    def test_a_measure_needs_a_name(self):
        with self.assertRaises(services.StudyError):
            services.record_measurement(self.vehicle_animals[0], "   ", 24.3)

    def test_a_batch_is_all_or_nothing(self):
        rows = [{"assignment": self.vehicle_animals[0].pk, "measure": "body_weight",
                 "value": 24.0},
                {"assignment": 999999, "measure": "body_weight", "value": 25.0}]
        with self.assertRaises(services.StudyError):
            services.record_many(self.experiment, rows)
        self.assertEqual(Measurement.objects.count(), 0)


class SessionTests(MeasurementTestCase):
    def setUp(self):
        super().setUp()
        self.session = AssaySession.objects.create(
            experiment=self.experiment, kind=AssaySession.Kind.GTT, performed_on=self.today,
            fast_hours=6, challenge_dose=2, challenge_units="g/kg", route="ip")

    def test_a_curve_reading_takes_the_sessions_date(self):
        reading = services.record_measurement(
            self.vehicle_animals[0], "glucose", 110, session=self.session, minutes=0,
            recorded_on=self.today - timedelta(days=3))
        self.assertEqual(reading.recorded_on, self.session.performed_on)

    def test_a_curve_reading_needs_its_timepoint(self):
        with self.assertRaises(services.StudyError) as caught:
            services.record_measurement(self.vehicle_animals[0], "glucose", 110,
                                        session=self.session)
        self.assertIn("timepoint in minutes", str(caught.exception))

    def test_a_session_from_another_study_is_refused(self):
        from addons.experiments.models import Experiment
        other = Experiment.objects.create(lab=self.lab, code="SYN-2", title="Other",
                                          starts_on=self.today)
        stray = AssaySession.objects.create(experiment=other, performed_on=self.today)
        with self.assertRaises(services.StudyError) as caught:
            services.record_measurement(self.vehicle_animals[0], "glucose", 110,
                                        session=stray, minutes=0)
        self.assertIn("another study", str(caught.exception))

    def test_the_same_timepoint_twice_corrects_rather_than_duplicates(self):
        services.record_measurement(self.vehicle_animals[0], "glucose", 110,
                                    session=self.session, minutes=30)
        services.record_measurement(self.vehicle_animals[0], "glucose", 115,
                                    session=self.session, minutes=30)
        self.assertEqual(self.session.measurements.count(), 1)


class AreaUnderCurveTests(StudyTestCase):
    def test_a_rectangle(self):
        """Two points 60 minutes apart, both at 100: area 6000."""
        self.assertAlmostEqual(services.area_under_curve([(0, 100), (60, 100)]), 6000)

    def test_a_triangle(self):
        """0 to 100 over 60 minutes is half the rectangle."""
        self.assertAlmostEqual(services.area_under_curve([(0, 0), (60, 100)]), 3000)

    def test_a_worked_glucose_curve(self):
        """Trapezoids by hand: 0->15 1650, 15->30 3375, 30->60 6750, 60->120 13500 = 25275."""
        points = [(0, 100), (15, 120), (30, 330), (60, 120), (120, 330)]
        self.assertAlmostEqual(services.area_under_curve(points), 25275)

    def test_order_does_not_matter(self):
        shuffled = [(60, 120), (0, 100), (30, 330), (15, 120), (120, 330)]
        self.assertAlmostEqual(services.area_under_curve(shuffled), 25275)

    def test_one_point_has_no_area(self):
        self.assertIsNone(services.area_under_curve([(0, 100)]))

    def test_missing_values_are_skipped_rather_than_read_as_zero(self):
        """A missing timepoint must not pull the curve to the floor and shrink the area."""
        self.assertAlmostEqual(
            services.area_under_curve([(0, 100), (30, None), (60, 100)]), 6000)


class SummaryTests(MeasurementTestCase):
    def test_mean_sd_and_sem_against_hand_worked_values(self):
        """2, 4, 6: mean 4, SD 2, SEM 2/sqrt(3) = 1.1547."""
        for animal, value in zip(self.vehicle_animals, (2, 4, 6)):
            services.record_measurement(animal, "alt", value)
        result = services.series(self.experiment, "alt")
        vehicle = next(g for g in result["groups"] if g["label"] == "Vehicle")
        point = vehicle["points"][0]
        self.assertEqual(point["n"], 3)
        self.assertAlmostEqual(point["mean"], 4)
        self.assertAlmostEqual(point["sd"], 2)
        self.assertAlmostEqual(point["sem"], 1.1547, places=4)

    def test_one_animal_has_a_mean_but_no_spread(self):
        """SD of a single value is not zero — it is undefined, and a zero error bar lies."""
        services.record_measurement(self.vehicle_animals[0], "alt", 42)
        result = services.series(self.experiment, "alt")
        point = result["groups"][0]["points"][0]
        self.assertEqual(point["n"], 1)
        self.assertAlmostEqual(point["mean"], 42)
        self.assertIsNone(point["sd"])
        self.assertIsNone(point["sem"])


class SeriesShapeTests(MeasurementTestCase):
    def test_a_longitudinal_measure_is_keyed_by_day(self):
        for offset in range(3):
            day = self.today - timedelta(days=offset)
            for animal in self.vehicle_animals:
                services.record_measurement(animal, "body_weight", 24 + offset,
                                            recorded_on=day)
        result = services.series(self.experiment, "body_weight")
        self.assertEqual(result["shape"], "longitudinal")
        points = result["groups"][0]["points"]
        self.assertEqual(len(points), 3)
        # Sorted oldest first, so the line runs left to right.
        self.assertEqual(points[0]["x"], (self.today - timedelta(days=2)).isoformat())

    def test_an_endpoint_measure_is_one_bucket_per_group(self):
        for animal in self.vehicle_animals:
            services.record_measurement(animal, "ast", 50)
        result = services.series(self.experiment, "ast")
        self.assertEqual(result["shape"], "endpoint")
        self.assertEqual(len(result["groups"][0]["points"]), 1)
        self.assertIsNone(result["groups"][0]["points"][0]["x"])
        # Every animal is still listed, because an endpoint is drawn as dots, not a bar.
        self.assertEqual(len(result["groups"][0]["animals"]), 3)

    def test_a_curve_is_keyed_by_minutes_and_carries_its_area(self):
        session = AssaySession.objects.create(experiment=self.experiment,
                                              performed_on=self.today)
        for animal in self.vehicle_animals:
            for minutes, value in ((0, 100), (60, 100)):
                services.record_measurement(animal, "glucose", value, session=session,
                                            minutes=minutes)
        result = services.series(self.experiment, "glucose", session=session)
        self.assertEqual(result["shape"], "curve")
        self.assertEqual([p["x"] for p in result["groups"][0]["points"]], [0, 60])
        self.assertAlmostEqual(result["groups"][0]["auc"], 6000)
        self.assertEqual(result["auc_basis"], "raw, trapezoidal")

    def test_groups_come_back_in_the_studys_own_order(self):
        for animal in self.treated_animals + self.vehicle_animals:
            services.record_measurement(animal, "alt", 10)
        result = services.series(self.experiment, "alt")
        # Vehicle is position 1, treated position 2: the control reads first, as on the bench.
        self.assertEqual([g["label"] for g in result["groups"]], ["Vehicle", "10 mg/kg"])

    def test_an_excluded_animal_leaves_the_chart(self):
        """Its readings stay in the record; they just stop counting toward a group mean."""
        for animal in self.vehicle_animals:
            services.record_measurement(animal, "alt", 10)
        services.exclude_mouse(self.vehicle_animals[0], "lost the cannula")
        result = services.series(self.experiment, "alt")
        self.assertEqual(result["groups"][0]["points"][0]["n"], 2)
        self.assertEqual(Measurement.objects.filter(measure="alt").count(), 3)

    def test_a_measure_nobody_has_recorded_gives_no_groups(self):
        self.assertEqual(services.series(self.experiment, "hba1c")["groups"], [])

    def test_the_study_lists_what_it_holds(self):
        services.record_measurement(self.vehicle_animals[0], "body_weight", 24)
        services.record_measurement(self.vehicle_animals[0], "alt", 40)
        held = {m["measure"] for m in services.measured_in(self.experiment)}
        self.assertEqual(held, {"body_weight", "alt"})


class CatalogueTests(StudyTestCase):
    def test_every_measure_has_a_shape_the_charts_know(self):
        for entry in measures.BY_KEY.values():
            self.assertIn(entry["shape"], measures.SHAPES)

    def test_keys_are_unique_and_lower_case(self):
        keys = [k for _, items in measures.CATALOGUE for k, _, _, _ in items]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertTrue(all(k == k.lower() for k in keys))

    def test_an_unknown_measure_is_drawn_as_dots(self):
        """One dot per animal invents no structure that is not in the data."""
        self.assertEqual(measures.shape_of("something_nobody_predicted"), "endpoint")


class MeasurementApiTests(MeasurementTestCase):
    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_user("metabolic", password="pw-for-tests")
        Membership.objects.create(lab=self.lab, user=self.user, role="member")
        self.client.force_login(self.user)
        self.url = f"/api/experiments/{self.experiment.pk}/"

    def post(self, path, body=None):
        return self.client.post(path, body or {}, content_type="application/json")

    def test_the_measure_catalogue_comes_back_grouped(self):
        response = self.client.get(f"/api/experiments/measures/?lab={self.lab.pk}")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        names = [g["name"] for g in body["groups"]]
        self.assertIn("Glucose homeostasis", names)
        self.assertEqual(list(body["curve_minutes"]), [0, 15, 30, 60, 90, 120])

    def test_recording_a_round_of_weights(self):
        rows = [{"assignment": a.pk, "measure": "body_weight", "value": 24 + i}
                for i, a in enumerate(self.vehicle_animals)]
        response = self.post(self.url + "measurements/", {"lab": self.lab.pk, "rows": rows})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["recorded"], 3)

    def test_an_animal_from_another_study_is_refused_and_nothing_lands(self):
        rows = [{"assignment": self.vehicle_animals[0].pk, "measure": "body_weight",
                 "value": 24},
                {"assignment": 999999, "measure": "body_weight", "value": 25}]
        response = self.post(self.url + "measurements/", {"lab": self.lab.pk, "rows": rows})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Measurement.objects.count(), 0)

    def test_an_empty_round_is_refused(self):
        response = self.post(self.url + "measurements/", {"lab": self.lab.pk, "rows": []})
        self.assertEqual(response.status_code, 400)

    def test_series_needs_to_know_which_measure(self):
        response = self.client.get(self.url + f"series/?lab={self.lab.pk}")
        self.assertEqual(response.status_code, 400)

    def test_series_comes_back_ready_to_draw(self):
        for animal in self.vehicle_animals:
            services.record_measurement(animal, "alt", 50)
        response = self.client.get(self.url + f"series/?lab={self.lab.pk}&measure=alt")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["shape"], "endpoint")
        self.assertEqual(body["units"], "U/L")
        self.assertAlmostEqual(body["groups"][0]["points"][0]["mean"], 50)

    def test_a_session_round_trip(self):
        created = self.post("/api/assay-sessions/", {
            "lab": self.lab.pk, "experiment": self.experiment.pk, "kind": "gtt",
            "performed_on": str(self.today), "fast_hours": 6, "challenge_dose": 2,
            "challenge_units": "g/kg", "route": "ip"})
        self.assertEqual(created.status_code, 201)
        session_id = created.json()["id"]

        rows = [{"assignment": self.vehicle_animals[0].pk, "measure": "glucose",
                 "value": 100, "minutes": 0},
                {"assignment": self.vehicle_animals[0].pk, "measure": "glucose",
                 "value": 100, "minutes": 60}]
        recorded = self.post(self.url + "measurements/",
                             {"lab": self.lab.pk, "session": session_id, "rows": rows})
        self.assertEqual(recorded.status_code, 201)

        series = self.client.get(
            f"/api/assay-sessions/{session_id}/series/?lab={self.lab.pk}&measure=glucose")
        self.assertEqual(series.status_code, 200)
        self.assertAlmostEqual(series.json()["groups"][0]["auc"], 6000)

    def test_a_session_holding_readings_cannot_be_deleted(self):
        session = AssaySession.objects.create(experiment=self.experiment,
                                              performed_on=self.today)
        services.record_measurement(self.vehicle_animals[0], "glucose", 100,
                                    session=session, minutes=0)
        response = self.client.delete(f"/api/assay-sessions/{session.pk}/?lab={self.lab.pk}")
        self.assertEqual(response.status_code, 400)
        self.assertIn("holds readings", response.json()["detail"])

    def test_an_empty_session_can_be_deleted(self):
        session = AssaySession.objects.create(experiment=self.experiment,
                                              performed_on=self.today)
        response = self.client.delete(f"/api/assay-sessions/{session.pk}/?lab={self.lab.pk}")
        self.assertEqual(response.status_code, 204)

    def test_another_lab_cannot_record_into_this_study(self):
        outsider = get_user_model().objects.create_user("elsewhere2", password="pw-for-tests")
        from colony.models import Lab
        other = Lab.objects.create(name="Another lab")
        Membership.objects.create(lab=other, user=outsider, role="member")
        self.client.force_login(outsider)
        response = self.post(self.url + "measurements/", {
            "lab": other.pk,
            "rows": [{"assignment": self.vehicle_animals[0].pk, "measure": "body_weight",
                      "value": 24}]})
        self.assertIn(response.status_code, (403, 404))
        self.assertEqual(Measurement.objects.count(), 0)
