import datetime
import unittest

from leave_assistant.dates import DateError, parse_date

TODAY = datetime.date(2026, 11, 18)          # a Wednesday
D = datetime.date


class DateTests(unittest.TestCase):
    def check(self, text, expected):
        self.assertEqual(parse_date(text, TODAY), expected, text)

    def test_relative_words(self):
        self.check("today", D(2026, 11, 18))
        self.check("tomorrow", D(2026, 11, 19))
        self.check("day after tomorrow", D(2026, 11, 20))
        self.check("in 3 days", D(2026, 11, 21))

    def test_weekdays(self):
        self.check("friday", D(2026, 11, 20))          # the coming Friday
        self.check("this friday", D(2026, 11, 20))
        self.check("next friday", D(2026, 11, 27))     # the Friday of next week
        self.check("next monday", D(2026, 11, 23))
        self.check("wednesday", D(2026, 11, 25))       # today is Wednesday, so a week later
        self.check("this wednesday", D(2026, 11, 18))

    def test_written_dates(self):
        self.check("2026-12-15", D(2026, 12, 15))
        self.check("15 December", D(2026, 12, 15))
        self.check("December 15th", D(2026, 12, 15))
        self.check("15 dec 2027", D(2027, 12, 15))
        self.check("25/12/2026", D(2026, 12, 25))      # day first
        self.check("1st Dec", D(2026, 12, 1))

    def test_past_month_without_year_means_next_year(self):
        self.check("5 November", D(2027, 11, 5))

    def test_bad_input(self):
        for bad in ("", "blah", "31 feb 2026", "2026-13-01", "someday"):
            with self.assertRaises(DateError, msg=bad):
                parse_date(bad, TODAY)


if __name__ == "__main__":
    unittest.main()
