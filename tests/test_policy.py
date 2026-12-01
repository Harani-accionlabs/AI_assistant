import copy
import datetime
import pathlib
import unittest

from leave_assistant import policy as P

ROOT = pathlib.Path(__file__).resolve().parent.parent
D = datetime.date
TODAY = D(2026, 11, 18)                       # a Wednesday
POLICY = P.load_policy(ROOT / "config" / "policy.yaml")


def check(type_raw, start, end=None, join=None, records=(), policy=POLICY, today=TODAY):
    return P.validate(policy, join, list(records), type_raw, start, end or start, today)


def rec(leave_type, start, end, status="approved", days=1):
    ys = P.year_start(D.fromisoformat(start), POLICY).isoformat()
    return {"leave_type": leave_type, "start_date": start, "end_date": end, "status": status,
            "days_by_year": {ys: days}}


class RulesTests(unittest.TestCase):
    def test_simple_allowed_request(self):
        r = check("wellness", D(2026, 11, 27))
        self.assertTrue(r.allowed, r.reasons)
        self.assertEqual(len(r.counted_days), 1)
        self.assertEqual(r.balances[0]["remaining_after"], 11)

    def test_unknown_type(self):
        r = check("vacation", D(2026, 11, 27))
        self.assertFalse(r.allowed)
        self.assertIn("Unknown leave type", r.reasons[0])

    def test_names_codes_and_unity_wording_all_resolve(self):
        for raw in ("Wellness Leave", "WL", "wl", "cl/wl", "Casual leave/Wellness leaves (CL/WL)", "casual"):
            self.assertEqual(P.resolve_type(raw, POLICY), "wellness", raw)
        self.assertEqual(P.resolve_type("PL", POLICY), "privilege")
        self.assertEqual(P.resolve_type("Earned Leave", POLICY), "privilege")

    def test_weekend_only_is_refused(self):
        r = check("wellness", D(2026, 11, 21), D(2026, 11, 22))
        self.assertFalse(r.allowed)
        self.assertIn("weekends or holidays", r.reasons[0])

    def test_past_date_is_refused(self):
        self.assertFalse(check("wellness", D(2026, 11, 16)).allowed)

    def test_backdate_allowed_when_policy_says_so(self):
        pol = copy.deepcopy(POLICY)
        pol["leave_types"]["wellness"]["backdate_days"] = 3
        self.assertTrue(check("wellness", D(2026, 11, 16), policy=pol).allowed)
        self.assertFalse(check("wellness", D(2026, 11, 13), policy=pol).allowed)

    def test_notice_period(self):
        pol = copy.deepcopy(POLICY)
        pol["leave_types"]["wellness"]["notice_days"] = 2
        self.assertFalse(check("wellness", D(2026, 11, 19), policy=pol).allowed)    # tomorrow
        self.assertTrue(check("wellness", D(2026, 11, 20), policy=pol).allowed)     # in 2 days

    def test_public_holiday_and_weekend_are_not_counted(self):
        r = check("wellness", D(2026, 12, 24), D(2026, 12, 28))   # Thu, Fri (holiday), Sat, Sun, Mon
        self.assertTrue(r.allowed, r.reasons)
        self.assertEqual([d.day for d in r.counted_days], [24, 28])
        self.assertTrue(any("Christmas Day" in w for w in r.warnings))

    def test_yearly_quota_is_enforced(self):
        r = check("wellness", D(2026, 11, 30), D(2026, 12, 23))   # far more than 12 working days
        self.assertFalse(r.allowed)
        self.assertTrue(any("Not enough Wellness Leave" in x for x in r.reasons))

    def test_used_and_pending_days_reduce_the_balance(self):
        records = [rec("wellness", "2026-03-02", "2026-03-06", "approved", 5),
                   rec("wellness", "2026-04-01", "2026-04-03", "applied", 3)]
        r = check("wellness", D(2026, 11, 27), records=records)
        self.assertEqual(r.balances[0]["already_used_or_pending"], 8)
        self.assertEqual(r.balances[0]["remaining_after"], 3)

    def test_rejected_and_cancelled_leaves_give_days_back(self):
        records = [rec("wellness", "2026-03-02", "2026-03-06", "rejected", 5),
                   rec("wellness", "2026-04-01", "2026-04-03", "cancelled", 3)]
        self.assertEqual(check("wellness", D(2026, 11, 27), records=records).balances[0]["remaining_after"], 11)

    def test_overlap_with_any_active_leave_is_refused(self):
        records = [rec("privilege", "2026-11-26", "2026-11-27", "applied", 2)]
        r = check("wellness", D(2026, 11, 27), records=records)
        self.assertFalse(r.allowed)
        self.assertTrue(any("overlaps" in x for x in r.reasons))
        self.assertTrue(check("wellness", D(2026, 11, 30), records=records).allowed)

    def test_cancelled_leave_does_not_block_dates(self):
        records = [rec("wellness", "2026-11-27", "2026-11-27", "cancelled")]
        self.assertTrue(check("wellness", D(2026, 11, 27), records=records).allowed)

    def test_leave_across_two_leave_years_is_split(self):
        r = check("wellness", D(2026, 12, 30), D(2027, 1, 5))     # Jan 1 is a holiday, Jan 2-3 weekend
        self.assertTrue(r.allowed, r.reasons)
        self.assertEqual(r.days_by_year, {"2026-01-01": 2, "2027-01-01": 2})

    def test_april_leave_year(self):
        pol = copy.deepcopy(POLICY)
        pol["leave_year_start"] = (4, 1)
        self.assertEqual(P.year_start(D(2026, 3, 31), pol), D(2025, 4, 1))
        self.assertEqual(P.year_start(D(2026, 4, 1), pol), D(2026, 4, 1))
        self.assertEqual(P.year_label(D(2026, 4, 1), pol), "2026-27")


class PolicyTableTests(unittest.TestCase):
    """The company's leave table, rule by rule."""

    def test_special_and_bereavement_cap_is_3_days(self):
        for t in ("special", "bereavement"):
            self.assertTrue(check(t, D(2026, 12, 1), D(2026, 12, 3)).allowed, t)         # Tue to Thu
            r = check(t, D(2026, 12, 1), D(2026, 12, 4))
            self.assertFalse(r.allowed, t)
            self.assertTrue(any("at most 3" in x for x in r.reasons))

    def test_medical_emergency_counts_calendar_days_up_to_30(self):
        self.assertTrue(check("medical_emergency", D(2026, 12, 1), D(2026, 12, 30)).allowed)
        self.assertFalse(check("medical_emergency", D(2026, 12, 1), D(2026, 12, 31)).allowed)

    def test_maternity_is_26_weeks(self):
        start = D(2026, 12, 1)
        self.assertTrue(check("maternity", start, start + datetime.timedelta(days=181)).allowed)
        self.assertFalse(check("maternity", start, start + datetime.timedelta(days=182)).allowed)

    def test_leave_without_pay_is_allowed_with_a_warning(self):
        r = check("leave_without_pay", D(2026, 11, 27))
        self.assertTrue(r.allowed)
        self.assertTrue(any("manager" in w for w in r.warnings))

    def test_restricted_holiday_only_on_listed_dates(self):
        self.assertTrue(check("restricted_holiday", D(2026, 12, 24)).allowed)
        r = check("restricted_holiday", D(2026, 12, 23))
        self.assertFalse(r.allowed)
        self.assertIn("Christmas Eve", r.reasons[0])

    def test_privilege_leave_is_earned_one_day_per_20_working_days(self):
        join = D(2026, 1, 5)
        worked = sum(1 for d in P.daterange(join, TODAY) if P.is_working_day(d, POLICY))
        earned = min(12, worked // 20)
        self.assertGreater(earned, 5)
        pl = POLICY["leave_types"]["privilege"]
        self.assertEqual(P.accrued_days(pl, join, TODAY, POLICY), earned)
        # asking for exactly what is earned works, one more does not
        start = D(2026, 12, 1)
        days, d = [], start
        while len(days) < earned + 1:
            if P.is_working_day(d, POLICY):
                days.append(d)
            d += datetime.timedelta(days=1)
        self.assertTrue(check("privilege", days[0], days[earned - 1], join=join).allowed)
        r = check("privilege", days[0], days[earned], join=join)
        self.assertFalse(r.allowed)
        self.assertIn("earned so far", r.reasons[0])

    def test_privilege_leave_is_capped_at_12_a_year(self):
        pl = POLICY["leave_types"]["privilege"]
        self.assertEqual(P.accrued_days(pl, D(2020, 1, 1), D(2026, 12, 31), POLICY), 12)
        # with a faster earning rate the cap is what stops it (otherwise this would be about 25)
        fast = copy.deepcopy(pl)
        fast["accrual"]["per_working_days"] = 10
        self.assertEqual(P.accrued_days(fast, D(2020, 1, 1), D(2026, 12, 31), POLICY), 12)

    def test_privilege_leave_for_someone_who_has_not_joined_yet(self):
        pl = POLICY["leave_types"]["privilege"]
        self.assertEqual(P.accrued_days(pl, D(2027, 1, 4), TODAY, POLICY), 0)

    def test_missing_joining_date_gives_a_warning(self):
        r = check("privilege", D(2026, 11, 27))
        self.assertTrue(any("joining date" in w for w in r.warnings))


class PolicyFileTests(unittest.TestCase):
    def test_mistakes_in_the_policy_file_are_reported_clearly(self):
        with self.assertRaises(P.PolicyError) as ctx:
            P.build_policy({"leave_types": {"a": {"name": "A", "annual_quota": 5, "accrual":
                            {"per_working_days": 20, "annual_cap": 12}}, "b": {}},
                            "weekend": [9]})
        msg = str(ctx.exception)
        self.assertIn("either annual_quota or accrual", msg)
        self.assertIn("'b' needs a name", msg)
        self.assertIn("weekend", msg)

    def test_two_types_cannot_share_a_name(self):
        with self.assertRaises(P.PolicyError):
            P.build_policy({"leave_types": {"a": {"name": "Same"}, "b": {"name": "Same"}}})

    def test_empty_policy(self):
        with self.assertRaises(P.PolicyError):
            P.build_policy(None)


if __name__ == "__main__":
    unittest.main()
