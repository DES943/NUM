#include <quiz.h>
#include <string.h>
#include <assert.h>

QUIZ_CASE(liba_strlcpy) {
  char * t = "Hello";
  char buffer[16];
  size_t result = strlcpy(buffer, t, 2);
  quiz_assert(result == strlen(t));
  quiz_assert(buffer[0] == 'H');
  quiz_assert(buffer[1] == NULL);
}

QUIZ_CASE(liba_strlcat_truncates_after_prefix) {
  char guarded[12] = "Test: \0xxxx";
  const size_t capacity = 8;
  quiz_assert(strlcat(guarded, "abcdefghij", capacity) == 16);
  quiz_assert(strcmp(guarded, "Test: a") == 0);
  quiz_assert(guarded[8] == 'x' && guarded[9] == 'x' && guarded[10] == 'x');
}

QUIZ_CASE(liba_strlcat_unterminated_destination) {
  char buffer[] = {'T', 'e', 's', 't'};
  quiz_assert(strlcat(buffer, "abc", sizeof(buffer)) == 7);
  quiz_assert(memcmp(buffer, "Test", sizeof(buffer)) == 0);
}
