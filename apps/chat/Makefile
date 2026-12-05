apps += Chat::App
app_headers += apps/chat/app.h

apps_src += $(addprefix apps/chat/,\
  app.cpp \
  chat_controller.cpp \
  chat_view.cpp \
)

# Sur le simulateur PC (Linux), on utilise le transport TCP
ifeq ($(PLATFORM),simulator)
ifeq ($(TARGET),linux)
SFLAGS += -DCHAT_USE_TCP=1
apps_src += apps/chat/tcp_transport.cpp
endif
endif

# Sur la vraie calculatrice, on utilise le transport USB
ifeq ($(PLATFORM),device)
SFLAGS += -DCHAT_USE_USB=1
endif

app_images += apps/chat/chat_icon.png
i18n_files += $(call i18n_without_universal_for,chat/base)

$(eval $(call depends_on_image,apps/chat/app.cpp,apps/chat/chat_icon.png))
