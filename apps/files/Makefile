apps += Files::App
app_headers += apps/files/app.h

apps_src += $(addprefix apps/files/,\
  app.cpp \
  files_controller.cpp \
)

include apps/shared/link/Makefile

app_images += apps/files/files_icon.png
i18n_files += $(call i18n_without_universal_for,files/base)

$(eval $(call depends_on_image,apps/files/app.cpp,apps/files/files_icon.png))
