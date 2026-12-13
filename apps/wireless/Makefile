apps += Wireless::App
app_headers += apps/wireless/app.h

apps_src += $(addprefix apps/wireless/,\
  app.cpp \
  wireless_controller.cpp \
)

include apps/shared/link/Makefile

app_images += apps/wireless/wireless_icon.png
i18n_files += $(call i18n_without_universal_for,wireless/base)

tests_src += apps/wireless/test/protocol.cpp

$(eval $(call depends_on_image,apps/wireless/app.cpp,apps/wireless/wireless_icon.png))
