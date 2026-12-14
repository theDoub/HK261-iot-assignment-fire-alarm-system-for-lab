#include <cert_time.h>

int64_t daysFromCivil(int year, unsigned month, unsigned day) {
  // Shift the year so March starts the year, then count 400-year eras: 146097 days each.
  const int y = year - (month <= 2 ? 1 : 0);
  const int era = (y >= 0 ? y : y - 399) / 400;
  const unsigned yoe = static_cast<unsigned>(y - era * 400);                          // [0, 399]
  const unsigned doy = (153u * (month + (month > 2 ? -3 : 9)) + 2u) / 5u + day - 1u;  // [0, 365]
  const unsigned doe = yoe * 365u + yoe / 4u - yoe / 100u + doy;                      // [0, 146096]
  return static_cast<int64_t>(era) * 146097 + static_cast<int64_t>(doe) - 719468;
}

bool calendarToEpoch(const CalendarTime& time, int64_t* epoch) {
  if (time.year < 1970 || time.year > 9999 || time.month < 1 || time.month > 12 ||
      time.day < 1 || time.day > 31 || time.hour < 0 || time.hour > 23 || time.minute < 0 ||
      time.minute > 59 || time.second < 0 || time.second > 59) {
    return false;
  }
  const int64_t days =
      daysFromCivil(time.year, static_cast<unsigned>(time.month), static_cast<unsigned>(time.day));
  *epoch = days * 86400 + time.hour * 3600 + time.minute * 60 + time.second;
  return true;
}

bool certificateTimeValid(int64_t nowEpoch, const CalendarTime& notBefore,
                          const CalendarTime& notAfter) {
  int64_t from = 0;
  int64_t to = 0;
  if (!calendarToEpoch(notBefore, &from) || !calendarToEpoch(notAfter, &to)) {
    return false;
  }
  return nowEpoch >= from && nowEpoch <= to;
}
