apps += Chat::App
app_headers += apps/chat/app.h

apps_src += $(addprefix apps/chat/,\
  app.cpp \
  chat_controller.cpp \
  chat_view.cpp \
  conversations.cpp \
)

tests_src += apps/chat/conversations.cpp apps/chat/test/conversations.cpp

include apps/shared/link/Makefile

app_images += apps/chat/chat_icon.png
i18n_files += $(call i18n_without_universal_for,chat/base)


$(eval $(call depends_on_image,apps/chat/app.cpp,apps/chat/chat_icon.png))
