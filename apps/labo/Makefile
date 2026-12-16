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

tests_src += apps/labo/session.cpp apps/labo/test/logic.cpp apps/labo/test/update.cpp

$(eval $(call depends_on_image,apps/labo/app.cpp,apps/labo/labo_icon.png))

# Diagnostic : « NUM 1.0.0 (commit) », comme Réglages > À propos
$(call object_for,apps/labo/labo_controller.cpp): SFLAGS += -DNUM_VERSION='"$(NUM_VERSION)"'
$(call object_for,apps/labo/labo_controller.cpp): $(NUM_VERSION_STAMP)

# Code du Labo : seulement ces deux fichiers le reçoivent ; ils sont
# recompilés quand il change (empreinte dans output/, jamais commitée)
NUM_LABO_CODE_STAMP := $(BUILD_DIR)/num_labo_code.stamp
$(shell mkdir -p "$(BUILD_DIR)" && (printf '%s\n' '$(NUM_LABO_CODE)' | cmp -s - "$(NUM_LABO_CODE_STAMP)" || printf '%s\n' '$(NUM_LABO_CODE)' > "$(NUM_LABO_CODE_STAMP)"))
$(call object_for,apps/labo/labo_controller.cpp apps/labo/test/logic.cpp): SFLAGS += -DNUM_LABO_CODE='"$(NUM_LABO_CODE)"'
$(call object_for,apps/labo/labo_controller.cpp apps/labo/test/logic.cpp): $(NUM_LABO_CODE_STAMP)
