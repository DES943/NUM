apps += Labo::App
app_headers += apps/labo/app.h

apps_src += $(addprefix apps/labo/,\
  app.cpp \
  labo_controller.cpp \
  labo_view.cpp \
)

include apps/shared/link/Makefile

app_images += apps/labo/labo_icon.png
i18n_files += $(call i18n_without_universal_for,labo/base)

tests_src += apps/labo/session.cpp apps/labo/test/logic.cpp

$(eval $(call depends_on_image,apps/labo/app.cpp,apps/labo/labo_icon.png))

# Diagnostic : « NUM 1.0.0 (commit) », comme Réglages > À propos
$(call object_for,apps/labo/labo_controller.cpp): SFLAGS += -DNUM_VERSION='"$(NUM_VERSION)"'
$(call object_for,apps/labo/labo_controller.cpp): $(NUM_VERSION_STAMP)
