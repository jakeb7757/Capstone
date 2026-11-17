"""Independent numeric contract vectors, not weather eligibility findings."""

from unittest import TestCase

from gridforecast.ingestion.temperature import parse_temperature_tenths


class TemperatureParsingTests(TestCase):
    def test_exact_celsius_vectors_include_signed_zero_and_extra_zero_precision(self):
        for token, expected in (
            ("27.8", 278), ("-4.0", -40), ("0.0", 0), ("-0.000", 0),
            ("+0", 0), ("21", 210), ("21.7", 217), ("21.70", 217),
            ("21.700", 217), ("+0021.7000", 217), ("-0.1", -1), ("-12.30", -123),
        ):
            with self.subTest(token=token):
                self.assertEqual(parse_temperature_tenths(token), (expected, "valid"))

    def test_surrounding_ascii_whitespace_is_allowed(self):
        self.assertEqual(parse_temperature_tenths(" \t\n\r\v\f+27.80 \t"), (278, "valid"))

    def test_missing_is_distinct_from_observed_zero(self):
        for token in (None, "", " \t\n\r\v\f"):
            with self.subTest(token=token):
                self.assertEqual(parse_temperature_tenths(token), (None, "missing"))
        self.assertEqual(parse_temperature_tenths("0"), (0, "valid"))

    def test_invalid_syntax_is_not_coerced(self):
        for token in (
            "NaN", "nan", "inf", "-Infinity", "1e1", "1E+1", "1_000", "1,000",
            ".5", "21.", "+", "--1", "1 2", "21..7", "1\x00", "1\n2",
        ):
            with self.subTest(token=token):
                self.assertEqual(parse_temperature_tenths(token), (None, "invalid_numeric"))

    def test_unicode_digits_signs_and_whitespace_are_not_ascii_source_syntax(self):
        for token in ("\uff12\uff11.7", "\u0662\u0661.7", "\u22124.0", "\u00a021.7", "21.7\u2003"):
            with self.subTest(token=token):
                self.assertEqual(parse_temperature_tenths(token), (None, "invalid_numeric"))

    def test_nontext_inputs_are_not_fabricated_source_text(self):
        for token in (0, 27.8, True, False, b"27.8", [], {}):
            with self.subTest(token=token):
                self.assertEqual(parse_temperature_tenths(token), (None, "invalid_numeric"))

    def test_nonzero_extra_precision_is_retained_without_rounding(self):
        for token in ("21.71", "21.7001", "-0.01", "-4.09", "0.0000001"):
            with self.subTest(token=token):
                self.assertEqual(parse_temperature_tenths(token), (None, "unsupported_precision"))

    def test_signed_64_bit_limits_are_checked_after_encoding(self):
        for token, expected in (
            ("922337203685477580.7", 9223372036854775807),
            ("-922337203685477580.8", -9223372036854775808),
            ("+922337203685477580.7000", 9223372036854775807),
            ("-922337203685477580.8000", -9223372036854775808),
            ("922337203685477580", 9223372036854775800),
        ):
            with self.subTest(token=token):
                self.assertEqual(parse_temperature_tenths(token), (expected, "valid"))
        for token in ("922337203685477580.8", "-922337203685477580.9", "922337203685477581"):
            with self.subTest(token=token):
                self.assertEqual(parse_temperature_tenths(token), (None, "out_of_range"))

    def test_enormous_inputs_do_not_depend_on_python_integer_digit_limits(self):
        for token, expected in (
            ("0" * 10000, (0, "valid")),
            ("-" + "0" * 10000 + "27.8000", (-278, "valid")),
            ("1" + "0" * 10000, (None, "out_of_range")),
            ("0." + "0" * 10000, (0, "valid")),
        ):
            with self.subTest(length=len(token)):
                self.assertEqual(parse_temperature_tenths(token), expected)

    def test_diagnostic_precedence_is_syntax_then_precision_then_bounds(self):
        huge = "9" * 10000
        self.assertEqual(parse_temperature_tenths(huge + ".001x"), (None, "invalid_numeric"))
        self.assertEqual(parse_temperature_tenths(huge + ".001"), (None, "unsupported_precision"))
        self.assertEqual(parse_temperature_tenths(huge + ".000"), (None, "out_of_range"))

    def test_physical_qc_range_does_not_control_numeric_encoding(self):
        self.assertEqual(parse_temperature_tenths("-99.9"), (-999, "valid"))
        self.assertEqual(parse_temperature_tenths("99.9"), (999, "valid"))
