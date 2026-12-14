// Native tests for the explicit peer-certificate validity check: leap years and both boundaries.

#include <cert_time.h>

#include <unity.h>

namespace {

CalendarTime at(int year, int month, int day, int hour = 0, int minute = 0, int second = 0) {
  return CalendarTime{year, month, day, hour, minute, second};
}

int64_t epochOrFail(const CalendarTime& time) {
  int64_t epoch = -1;
  TEST_ASSERT_TRUE(calendarToEpoch(time, &epoch));
  return epoch;
}

}  // namespace

void test_unix_epoch_is_zero() { TEST_ASSERT_TRUE(epochOrFail(at(1970, 1, 1)) == 0); }

void test_known_epoch_seconds() {
  TEST_ASSERT_TRUE(epochOrFail(at(2024, 2, 29)) == 1709164800);
  TEST_ASSERT_TRUE(epochOrFail(at(2000, 3, 1)) == 951868800);
  TEST_ASSERT_TRUE(epochOrFail(at(2024, 1, 1, 0, 0, 1)) == 1704067201);
}

void test_leap_day_rules() {
  // 2000 is a leap year (divisible by 400); 2100 is not (divisible by 100, not 400).
  TEST_ASSERT_TRUE(daysFromCivil(2000, 3, 1) - daysFromCivil(2000, 2, 28) == 2);
  TEST_ASSERT_TRUE(daysFromCivil(2100, 3, 1) - daysFromCivil(2100, 2, 28) == 1);
  TEST_ASSERT_TRUE(daysFromCivil(2023, 3, 1) - daysFromCivil(2023, 2, 28) == 1);
}

void test_rejects_unrepresentable_dates() {
  int64_t epoch = 0;
  TEST_ASSERT_FALSE(calendarToEpoch(at(1969, 12, 31), &epoch));
  TEST_ASSERT_FALSE(calendarToEpoch(at(2024, 13, 1), &epoch));
  TEST_ASSERT_FALSE(calendarToEpoch(at(2024, 1, 0), &epoch));
  TEST_ASSERT_FALSE(calendarToEpoch(at(2024, 1, 1, 24), &epoch));
}

void test_validity_window_includes_both_ends() {
  const CalendarTime from = at(2024, 2, 29);
  const CalendarTime to = at(2024, 2, 29, 0, 0, 5);
  const int64_t fromEpoch = epochOrFail(from);
  const int64_t toEpoch = epochOrFail(to);
  TEST_ASSERT_TRUE(fromEpoch + 5 == toEpoch);

  TEST_ASSERT_FALSE(certificateTimeValid(fromEpoch - 1, from, to));
  TEST_ASSERT_TRUE(certificateTimeValid(fromEpoch, from, to));
  TEST_ASSERT_TRUE(certificateTimeValid(fromEpoch + 3, from, to));
  TEST_ASSERT_TRUE(certificateTimeValid(toEpoch, from, to));
  TEST_ASSERT_FALSE(certificateTimeValid(toEpoch + 1, from, to));
}

void test_inverted_window_never_valid() {
  const CalendarTime from = at(2024, 3, 1);
  const CalendarTime to = at(2024, 2, 29);
  TEST_ASSERT_FALSE(certificateTimeValid(epochOrFail(at(2024, 2, 29, 12)), from, to));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_unix_epoch_is_zero);
  RUN_TEST(test_known_epoch_seconds);
  RUN_TEST(test_leap_day_rules);
  RUN_TEST(test_rejects_unrepresentable_dates);
  RUN_TEST(test_validity_window_includes_both_ends);
  RUN_TEST(test_inverted_window_never_valid);
  return UNITY_END();
}
