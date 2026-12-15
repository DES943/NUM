#include <quiz.h>
#include <string.h>
#include "../orders.h"

using namespace Testbench;

QUIZ_CASE(testbench_parse_order) {
  const uint8_t data[] = {k_order, 0x34, 0x12, 2, 'a', 'b'};
  Order order;
  quiz_assert(ParseOrder(data, sizeof(data), &order));
  quiz_assert(order.id == 0x1234 && order.op == Op::Ping && order.argsLength == 2 && order.args[1] == 'b');
  quiz_assert(!ParseOrder(data, 3, &order));
  const uint8_t other[] = {0x02, 0, 0, 1};
  quiz_assert(!ParseOrder(other, sizeof(other), &order));
}

QUIZ_CASE(testbench_result_text) {
  Result r;
  r.add("batterie_mv", static_cast<int64_t>(3987));
  r.add("module", "NUM-5B12;x=y");
  quiz_assert(strcmp(r.text(), "batterie_mv=3987;module=NUM-5B12,x,y") == 0);
  uint8_t out[255];
  size_t n = r.encode(7, Status::Ok, out, sizeof(out));
  quiz_assert(n == 4 + strlen(r.text()) && out[0] == k_result && out[1] == 7 && out[3] == 0);
}

QUIZ_CASE(testbench_result_is_cut_not_overflowed) {
  Result r;
  char value[100];
  memset(value, 'x', sizeof(value) - 1);
  value[sizeof(value) - 1] = 0;
  for (int i = 0; i < 5; i++) {
    r.add("long", value);
  }
  quiz_assert(strlen(r.text()) <= Result::k_textSize);
  const char * end = r.text() + strlen(r.text()) - 8;
  quiz_assert(strcmp(end, ";coupe=1") == 0);
}

QUIZ_CASE(testbench_only_test_files) {
  quiz_assert(TestFileName("banc_test.py"));
  quiz_assert(TestFileName("numbench.py"));
  quiz_assert(!TestFileName("banc_.py"));
  quiz_assert(!TestFileName("mon_script.py"));
  quiz_assert(!TestFileName("banc_test.txt"));
}
