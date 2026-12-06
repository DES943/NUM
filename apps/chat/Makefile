apps += Chat::App
app_headers += apps/chat/app.h

apps_src += $(addprefix apps/chat/,\
  app.cpp \
  chat_controller.cpp \
  chat_view.cpp \
)

# Protocole NUM Link (docs/protocole.md) : canaux 0 à 2, service fichiers
link_src = $(addprefix apps/shared/link/,\
  file_service.cpp \
  frame.cpp \
  session.cpp \
)

# Sur le simulateur macOS ou Linux : NUM Link en TCP vers pi-sim (tools/pi-sim)
ifeq ($(PLATFORM),simulator)
ifneq ($(filter macos linux,$(TARGET)),)
SFLAGS += -DCHAT_USE_LINK=1
apps_src += $(link_src) apps/shared/link/tcp_link.cpp
endif
endif

# Sur la vraie calculatrice : NUM Link en USB (endpoint 0)
ifeq ($(PLATFORM),device)
SFLAGS += -DCHAT_USE_LINK=1 -DCHAT_LINK_USB=1
apps_src += $(link_src)
endif

app_images += apps/chat/chat_icon.png
i18n_files += $(call i18n_without_universal_for,chat/base)

tests_src += $(link_src) apps/shared/link/test/link.cpp apps/shared/link/test/files.cpp

$(eval $(call depends_on_image,apps/chat/app.cpp,apps/chat/chat_icon.png))
