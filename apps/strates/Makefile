apps += Strates::App
app_headers += apps/strates/app.h
apps_src += apps/strates/app.cpp
include apps/shared/link/Makefile
i18n_files += $(call i18n_without_universal_for,strates/base)
$(call object_for,apps/strates/app.cpp): SFLAGS += -O2
