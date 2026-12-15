apps += Testbench::App
app_headers += apps/testbench/app.h
apps_src += $(addprefix apps/testbench/,\
  app.cpp \
  orders.cpp \
)
tests_src += apps/testbench/orders.cpp apps/testbench/test/orders.cpp
include apps/shared/link/Makefile
i18n_files += $(call i18n_without_universal_for,testbench/base)
$(call object_for,apps/testbench/app.cpp): SFLAGS += -DNUM_VERSION='"$(NUM_VERSION)"'
$(call object_for,apps/testbench/app.cpp): $(NUM_VERSION_STAMP)
