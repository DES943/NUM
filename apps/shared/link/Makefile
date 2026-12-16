# NUM Link (docs/protocole.md) : sources communes aux applications qui
# ouvrent la liaison (Discussion, Pong). Inclus par leurs Makefile ; ne
# s'ajoute qu'une fois.
ifndef NUM_LINK_INCLUDED
NUM_LINK_INCLUDED := 1

num_link_src = $(addprefix apps/shared/link/,\
  file_service.cpp \
  frame.cpp \
  session.cpp \
)

# Simulateur macOS ou Linux : NUM Link en TCP vers pi-sim (tools/pi-sim)
ifeq ($(PLATFORM),simulator)
ifneq ($(filter macos linux,$(TARGET)),)
SFLAGS += -DNUM_LINK=1
apps_src += $(num_link_src) apps/shared/link/tcp_link.cpp
endif
endif

# Vraie calculatrice : NUM Link en USB (endpoint 0)
ifeq ($(PLATFORM),device)
SFLAGS += -DNUM_LINK=1 -DNUM_LINK_USB=1
apps_src += $(num_link_src)
endif

# Nom et heure du module (À propos, Labo), présence : toujours compilés, même sans liaison
apps_src += apps/shared/link/inbox.cpp apps/shared/link/module_info.cpp apps/shared/link/num_icons.cpp apps/shared/link/presence.cpp apps/shared/link/waiting_view.cpp apps/shared/link/notifications.cpp

tests_src += $(num_link_src) apps/shared/link/inbox.cpp apps/shared/link/module_info.cpp apps/shared/link/notifications.cpp apps/shared/link/presence.cpp $(addprefix apps/shared/link/test/,\
  link.cpp \
  drawable_text.cpp \
  files.cpp \
  fast.cpp \
  inbox.cpp \
)
endif
