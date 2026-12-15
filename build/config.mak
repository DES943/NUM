# You can override those settings on the command line

# NUM : réglages locaux, jamais commités (build/config.local.mak est ignoré
# par git), par exemple NUM_LABO_CODE = 4567
-include build/config.local.mak

PLATFORM ?= device
DEBUG ?= 0

HOME_DISPLAY_EXTERNALS ?= 1
EPSILON_VERSION ?= 15.5.0
OMEGA_VERSION ?= 2.0.2
OMEGA_VERSION_SHORT ?= 2.0 # 3 chars max, required for compatibility
UPSILON_VERSION ?= 1.1.2
# NUM : version affichée dans Paramètres > À propos, suivie du hash court du commit
NUM_VERSION ?= 1.0.0
# Code du Labo (4 chiffres) : 0123 par défaut ; le vôtre dans build/config.local.mak
NUM_LABO_CODE ?= 0123
ifeq ($(shell printf '%s' '$(NUM_LABO_CODE)' | grep -Ex '[0-9]{4}'),)
$(error NUM_LABO_CODE doit faire 4 chiffres)
endif
# OMEGA_USERNAME ?= N/A
EPSILON_APPS ?= calculation graph code statistics solver elements regression settings external labo chat files pong video wireless strates testbench
SUBMODULES_APPS =
EPSILON_I18N ?= fr
EPSILON_COUNTRIES ?= WW CA DE ES FR GB IT NL PT US
EPSILON_GETOPT ?= 0
ESCHER_LOG_EVENTS_BINARY ?= 0
THEME_NAME ?= epsilon_light
THEME_REPO ?= local
INCLUDE_ULAB ?= 1
# NUM : 1 = brancher un PC ouvre tout seul « calculatrice connectée » (DFU),
# comme dans Upsilon. 0 (défaut) : la calculatrice charge et continue ; le
# mode mise à jour s'ouvre par Labo > Outils > Flash.
NUM_USB_AUTO_DFU ?= 0
