"""Unit tests for input validation and journey matching in vy_refund.py."""

import unittest
from datetime import date, time

from vy_refund import (
    build_claim_input,
    choose_station_option_index,
    main,
    normalize_reference_code,
    parse_args,
    pick_detour_station,
    pick_matching_journey,
    validate_departure_time,
    validate_email,
    validate_journey_date,
    validate_norwegian_account_number,
)


class TestValidation(unittest.TestCase):
    def test_normalize_reference_code(self) -> None:
        self.assertEqual(normalize_reference_code("abc-123-xyz"), "ABC-123-XYZ")
        self.assertEqual(normalize_reference_code("abc123xyz"), "ABC-123-XYZ")
        with self.assertRaises(ValueError):
            normalize_reference_code("AB-123-XYZ")

    def test_validate_journey_date(self) -> None:
        ref_today = date(2026, 12, 10)
        self.assertEqual(validate_journey_date("2026-12-09", today=ref_today), date(2026, 12, 9))
        self.assertEqual(validate_journey_date("2026-12-10", today=ref_today), date(2026, 12, 10))
        with self.assertRaises(ValueError):
            validate_journey_date("2026-12-11", today=ref_today)
        with self.assertRaises(ValueError):
            validate_journey_date("2026-08-01", today=ref_today)
        with self.assertRaises(ValueError):
            validate_journey_date("09-12-2026", today=ref_today)

    def test_validate_departure_time(self) -> None:
        self.assertEqual(validate_departure_time("08:15"), time(8, 15))
        self.assertEqual(validate_departure_time("23:59"), time(23, 59))
        with self.assertRaises(ValueError):
            validate_departure_time("8:15")
        with self.assertRaises(ValueError):
            validate_departure_time("24:00")

    def test_validate_norwegian_account_number(self) -> None:
        self.assertEqual(validate_norwegian_account_number("1234 56 78903"), "12345678903")
        self.assertEqual(validate_norwegian_account_number("1234.56.78903"), "12345678903")
        with self.assertRaises(ValueError):
            validate_norwegian_account_number("12345678901")
        with self.assertRaises(ValueError):
            validate_norwegian_account_number("1234567890")

    def test_validate_email(self) -> None:
        self.assertEqual(validate_email("ola@example.no"), "ola@example.no")
        with self.assertRaises(ValueError):
            validate_email("not-an-email")

    def test_pick_matching_journey(self) -> None:
        journeys = [
            {"itineraryId": "id-1", "startTime": "2026-12-09T08:15:00+01:00"},
            {"itineraryId": "id-2", "startTime": "2026-12-09T17:15:00+01:00"},
        ]
        matched = pick_matching_journey(journeys, date(2026, 12, 9), time(17, 15))
        self.assertIsNotNone(matched)
        assert matched is not None
        self.assertEqual(matched["itineraryId"], "id-2")

        none_matched = pick_matching_journey(journeys, date(2026, 12, 8), time(17, 15))
        self.assertIsNone(none_matched)

    def test_pick_detour_station(self) -> None:
        self.assertEqual(pick_detour_station("Oslo S", "Grua stasjon"), "Halden stasjon")
        self.assertEqual(pick_detour_station("Oslo S", "Halden stasjon"), "Bergen stasjon")
        self.assertEqual(pick_detour_station("Halden", "Bergen stasjon"), "Trondheim S")

    def test_choose_station_option_index(self) -> None:
        self.assertEqual(
            choose_station_option_index(["Oslo Bussterminal\nOslo", "Oslo S\nOslo"], "Oslo S"),
            1,
        )
        self.assertEqual(
            choose_station_option_index(["Grua\nLunner", "Grua stasjon\nLunner"], "Grua"),
            0,
        )
        self.assertEqual(
            choose_station_option_index(["Other\nPlace", "Grua stasjon\nLunner"], "grua"),
            1,
        )

    def test_build_claim_input_and_cli_error(self) -> None:
        args = parse_args(
            [
                "--reference-code",
                "abc123xyz",
                "--date",
                "2026-12-09",
                "--time",
                "08:15",
                "--from-station",
                "Oslo S",
                "--to-station",
                "Drammen",
                "--name",
                "Ola Nordmann",
                "--email",
                "ola@example.no",
                "--account-number",
                "1234 56 78903",
                "--browser",
                "chrome",
            ]
        )
        self.assertEqual(args.browser, "chrome")
        claim = build_claim_input(args)
        self.assertEqual(claim.reference_code, "ABC-123-XYZ")
        self.assertEqual(claim.account_number, "12345678903")

        exit_code = main(
            [
                "--reference-code",
                "bad",
                "--date",
                "2026-12-09",
                "--time",
                "08:15",
                "--from-station",
                "Oslo S",
                "--to-station",
                "Drammen",
                "--name",
                "Ola Nordmann",
                "--email",
                "ola@example.no",
                "--account-number",
                "12345678903",
            ]
        )
        self.assertEqual(exit_code, 2)


if __name__ == "__main__":
    unittest.main()
