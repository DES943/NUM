apps += Pong::App
app_headers += apps/pong/app.h

apps_src += $(addprefix apps/pong/,\
  app.cpp \
  game.cpp \
  pong_controller.cpp \
  pong_view.cpp \
)

include apps/shared/link/Makefile

app_images += apps/pong/pong_icon.png
i18n_files += $(call i18n_without_universal_for,pong/base)

tests_src += apps/pong/game.cpp apps/pong/test/game.cpp apps/pong/test/paddle_track.cpp

$(eval $(call depends_on_image,apps/pong/app.cpp,apps/pong/pong_icon.png))
