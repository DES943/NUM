#include "module_info.h"
#include <ion/rtc.h>
#include <string.h>

namespace Link {

// Zéro au démarrage (.bss), sans constructeur
static char s_name[k_moduleNameSize];
static bool s_clockReceived;

bool ParseModuleMessage(const uint8_t * data, size_t length, ModuleClock * clock, char * name, size_t nameSize) {
  if (length < k_moduleHeaderSize || nameSize == 0) {
    return false;
  }
  clock->year = data[0] | (data[1] << 8);
  clock->month = data[2];
  clock->day = data[3];
  clock->hour = data[4];
  clock->minute = data[5];
  clock->second = data[6];
  clock->weekday = data[7];
  if (clock->year < 2020 || clock->year > 2099 || clock->month < 1 || clock->month > 12 ||
      clock->day < 1 || clock->day > 31 || clock->hour > 23 || clock->minute > 59 ||
      clock->second > 59 || clock->weekday > 6) {
    return false;
  }
  size_t start = k_moduleHeaderSize;
  size_t end = start;
  while (end < length && data[end] != 0) {
    end++;
  }
  size_t n = end - start;
  if (n > nameSize - 1) {
    n = nameSize - 1;
    while (n > 0 && (data[start + n] & 0xC0) == 0x80) {
      n--;
    }
  }
  memcpy(name, data + start, n);
  name[n] = 0;
  return true;
}

bool ApplyModuleMessage(const uint8_t * data, size_t length) {
  ModuleClock clock;
  char name[k_moduleNameSize];
  if (!ParseModuleMessage(data, length, &clock, name, sizeof(name))) {
    return false;
  }
  if (Ion::RTC::mode() == Ion::RTC::Mode::Disabled) {
    Ion::RTC::setMode(Ion::RTC::Mode::HSE);
  }
  Ion::RTC::DateTime dateTime;
  dateTime.tm_sec = clock.second;
  dateTime.tm_min = clock.minute;
  dateTime.tm_hour = clock.hour;
  dateTime.tm_mday = clock.day;
  dateTime.tm_mon = clock.month;
  dateTime.tm_year = clock.year;
  dateTime.tm_wday = clock.weekday;
  Ion::RTC::setDateTime(dateTime);
  s_clockReceived = true;
  if (name[0] != 0) {
    memcpy(s_name, name, sizeof(s_name));
  }
  return true;
}

const char * ModuleName() {
  return s_name;
}

bool ModuleClockReceived() {
  return s_clockReceived;
}

}
