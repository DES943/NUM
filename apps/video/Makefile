apps += Video::App
app_headers += apps/video/app.h

apps_src += $(addprefix apps/video/,\
  app.cpp \
  progress.cpp \
  stream.cpp \
  text_layout.cpp \
  video_controller.cpp \
  video_view.cpp \
)

include apps/shared/link/Makefile

app_images += apps/video/video_icon.png
i18n_files += $(call i18n_without_universal_for,video/base)

tests_src += apps/video/stream.cpp apps/video/text_layout.cpp apps/video/progress.cpp \
  apps/video/test/stream.cpp apps/video/test/text_layout.cpp apps/video/test/progress.cpp

# Chemin chaud du décodage (une ligne de tuile à la fois, par pixel) : -O2
# au lieu de -Os (le dernier -O l'emporte)
$(call object_for,apps/video/stream.cpp): SFLAGS += -O2

$(eval $(call depends_on_image,apps/video/app.cpp,apps/video/video_icon.png))
