apps += Elements::App
app_headers += apps/elements/app.h

apps_src += $(addprefix apps/elements/,\
  app.cpp \
  data_field.cpp \
  details_controller.cpp \
  display_type_controller.cpp \
  elements_data_base.cpp \
  elements_view.cpp \
  main_controller.cpp \
  table_layout.cpp \
)

# Uniquement en français (pas de fichiers pour les autres langues)
i18n_files += $(call i18n_without_universal_for,elements/base)
i18n_files += $(call i18n_without_universal_for,elements/names)


$(eval $(call depends_on_image,apps/elements/app.cpp,apps/elements/elements_icon.png))
