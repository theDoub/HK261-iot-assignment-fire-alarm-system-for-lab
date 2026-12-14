#pragma once

#include <stdint.h>

// Calendar arithmetic for the explicit peer-certificate validity check, kept identical to the
// approved production Arduino policy (hw/firmware/lib/cert_time). Arduino-free so host tests can
// exercise the boundaries.

struct CalendarTime {
  int year;
  int month;   // 1-12
  int day;     // 1-31
  int hour;    // 0-23
  int minute;  // 0-59
  int second;  // 0-59
};

// Days from 1970-01-01 to the given proleptic Gregorian date (Howard Hinnant's civil_from_days,
// inverted). UTC, no time zone or DST.
int64_t daysFromCivil(int year, unsigned month, unsigned day);

// Seconds since the Unix epoch, or false when a field is outside the calendar ranges above.
bool calendarToEpoch(const CalendarTime& time, int64_t* epoch);

// True when now is inside [notBefore, notAfter], both ends inclusive, as RFC 5280 defines validity.
// False for an unrepresentable date, so the caller can fail closed.
bool certificateTimeValid(int64_t nowEpoch, const CalendarTime& notBefore,
                          const CalendarTime& notAfter);
