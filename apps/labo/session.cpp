#include "session.h"
#include "labo_config.h"
#include "logic.h"
#include <apps/global_preferences.h>
#include <ion/storage.h>

namespace Labo {

static bool s_menuRequested = false;

static Ion::Storage::Record ActivationRecord() {
  return Ion::Storage::sharedStorage()->recordBaseNamedWithExtension(k_activationRecordBaseName, k_activationRecordExtension);
}

bool IsActivated() {
  return !ActivationRecord().isNull();
}

bool Activate() {
  if (IsActivated()) {
    return false;
  }
  const char marker = 1;
  return Ion::Storage::sharedStorage()->createRecordWithExtension(k_activationRecordBaseName, k_activationRecordExtension, &marker, sizeof(marker)) == Ion::Storage::Record::ErrorStatus::None;
}

void Deactivate() {
  Ion::Storage::Record record = ActivationRecord();
  if (!record.isNull()) {
    record.destroy();
  }
  s_menuRequested = false;
}

void RequestMenuOnNextOpen() {
  s_menuRequested = true;
}

bool TakeMenuRequest() {
  bool requested = s_menuRequested;
  s_menuRequested = false;
  return requested;
}

static bool s_updateDone;   // .bss, sans constructeur

void RequestUpdateDone() {
  s_updateDone = true;
}

bool TakeUpdateDone() {
  bool requested = s_updateDone;
  s_updateDone = false;
  return requested;
}

static Visibility VisibilityOf(::App::Descriptor * descriptor) {
  switch (descriptor->homeVisibility()) {
    case ::App::Descriptor::HomeVisibility::LaboOnly:
      return Visibility::LaboOnly;
    case ::App::Descriptor::HomeVisibility::LaboEntry:
      return Visibility::LaboEntry;
    default:
      return Visibility::Always;
  }
}

bool ShownOnHome(::App::Descriptor * descriptor) {
  return Labo::ShownOnHome(VisibilityOf(descriptor), IsActivated());
}

bool OpenableByShortcut(::App::Descriptor * descriptor) {
  return Labo::OpenableByShortcut(VisibilityOf(descriptor), IsActivated());
}

static bool s_unlocked;   // .bss, sans constructeur

void SetUnlocked(bool unlocked) {
  s_unlocked = unlocked;
}

bool Unlocked() {
  return s_unlocked;
}

}
