#include "about_controller.h"
#include <apps/shared/link/module_info.h>
#include "poincare/division.h"
#include <assert.h>
#include <cmath>
#include <string.h>
#include <apps/settings/main_controller.h>
#include <poincare/integer.h>
#include <poincare/number.h>
#include <ion/storage.h>
#include <ion/timing.h>
#include <apps/labo/session.h>

#include <poincare/preferences.h>

#ifndef NUM_VERSION
#error This file expects NUM_VERSION to be defined
#endif


using namespace Shared;
namespace Settings {

AboutController::AboutController(Responder * parentResponder) :
  GenericSubController(parentResponder)
{
  for (int i = 0; i < k_totalNumberOfCell; i++) {
    m_cells[i].setMessageFont(KDFont::LargeFont);
    m_cells[i].setAccessoryFont(KDFont::SmallFont);
    m_cells[i].setAccessoryTextColor(Palette::SecondaryText);
  }
}

bool AboutController::handleEvent(Ion::Events::Event event) {
  I18n::Message childLabel = m_messageTreeModel->childAtIndex(selectedRow()+(!hasUsernameCell()))->label();
  /* We hide here the activation hardware test app: in the menu "about", by
   * clicking on '6' on the last row. */
  if ((event == Ion::Events::Six || event == Ion::Events::LowerT || event == Ion::Events::UpperT) && childLabel == I18n::Message::FccId) {
    Container::activeApp()->displayModalViewController(&m_hardwareTestPopUpController, 0.f, 0.f, Metric::ExamPopUpTopMargin, Metric::PopUpRightMargin, Metric::ExamPopUpBottomMargin, Metric::PopUpLeftMargin);
    return true;
  }
  /* NUM : 3 appuis sur OK sur « Numéro de série » en moins de 3 s ajoutent
   * le Labo à l'Accueil (aucun autre indice) */
  if (event == Ion::Events::OK || event == Ion::Events::EXE) {
    if (childLabel != I18n::Message::SerialNumber) {
      m_laboTaps.reset();
    } else if (m_laboTaps.tap(Ion::Timing::millis())) {
      Container::activeApp()->displayWarning(Labo::Activate() ? I18n::Message::LaboAdded : I18n::Message::LaboAlreadyActive);
      return true;
    }
  }
  if (event == Ion::Events::OK || event == Ion::Events::EXE || event == Ion::Events::Right) {
    if (!(event == Ion::Events::Right)) {
      if (childLabel == I18n::Message::MemUse) {
        MessageTableCellWithBuffer * myCell = (MessageTableCellWithBuffer *)m_selectableTableView.selectedCell();
        
        char memUseBuffer[15];
        
        if (strchr(myCell->accessoryText(), '%') == NULL) {
          int len = Poincare::Integer((int)((float)(Ion::Storage::k_storageSize - Ion::Storage::sharedStorage()->availableSize()) / (float)(Ion::Storage::k_storageSize) * 100.0f)).serialize(memUseBuffer, 4);
          memUseBuffer[len] = '%';
          memUseBuffer[len+1] = '\0';
          
          myCell->setAccessoryText(memUseBuffer);
        } else {
          int len = Poincare::Integer((int)((float) (Ion::Storage::k_storageSize - Ion::Storage::sharedStorage()->availableSize()) / 1024.f)).serialize(memUseBuffer, 4);
          memUseBuffer[len] = 'k';
          memUseBuffer[len+1] = 'B';
          memUseBuffer[len+2] = '/';
          
          len = Poincare::Integer((int)((float) Ion::Storage::k_storageSize / 1024.f)).serialize(memUseBuffer + len + 3, 4) + len + 3;
          memUseBuffer[len] = 'k';
          memUseBuffer[len+1] = 'B';
          memUseBuffer[len+2] = '\0';
          
          myCell->setAccessoryText(memUseBuffer);
        }
        
        return true;
      }
      if(childLabel == I18n::Message::Battery){
        MessageTableCellWithBuffer * myCell = (MessageTableCellWithBuffer *)m_selectableTableView.selectedCell();
        char batteryLevel[k_accessoryBufferSize];
        if(strchr(myCell->accessoryText(), '%') == NULL) {
          float voltage = (Ion::Battery::voltage() - 3.6) * 166;
          if(voltage < 0.0) {
            myCell->setAccessoryText("1%"); // We cheat...
            return true;
          } else if (voltage >= 100.0) {
            myCell->setAccessoryText("100%");
            return true;
          } else {
            int batteryLen = Poincare::Integer((int) voltage).serialize(batteryLevel, sizeof(batteryLevel) - 1);
            batteryLevel[batteryLen] = '%';
            batteryLevel[batteryLen+1] = '\0';
          }
        }
        else {
          int batteryLen = Poincare::Number::FloatNumber(Ion::Battery::voltage()).serialize(batteryLevel, sizeof(batteryLevel) - 1, Poincare::Preferences::PrintFloatMode::Decimal, 3);
          batteryLevel[batteryLen] = 'V';
          batteryLevel[batteryLen+1] = '\0';
        }

        myCell->setAccessoryText(batteryLevel);
        return true;
      }
    }
    return false;
  }
  return GenericSubController::handleEvent(event);
}

int AboutController::numberOfRows() const {
  return m_messageTreeModel->numberOfChildren() - (!hasUsernameCell());
}

HighlightCell * AboutController::reusableCell(int index, int type) {
  assert(index >= 0 && index < k_totalNumberOfCell);
  assert(type == 0);
  return &m_cells[index];
}

int AboutController::typeAtLocation(int i, int j) {
  return 0;
}

int AboutController::reusableCellCount(int type) {
  assert(type == 0);
  return k_totalNumberOfCell;
}

bool AboutController::hasUsernameCell() const {
  return (*Ion::username()) != 0;
}

void AboutController::willDisplayCellForIndex(HighlightCell * cell, int index) {
  int i = index + (!hasUsernameCell());
  GenericSubController::willDisplayCellForIndex(cell, i);
  if (m_messageTreeModel->childAtIndex(i)->label() == I18n::Message::MemUse) {
    char memUseBuffer[15];
    int len = Poincare::Integer((int)((float) (Ion::Storage::k_storageSize - Ion::Storage::sharedStorage()->availableSize()) / 1024.f)).serialize(memUseBuffer, 4);
    memUseBuffer[len] = 'k';
    memUseBuffer[len+1] = 'B';
    memUseBuffer[len+2] = '/';

    len = Poincare::Integer((int)((float) Ion::Storage::k_storageSize / 1024.f)).serialize(memUseBuffer + len + 3, 4) + len + 3;
    memUseBuffer[len] = 'k';
    memUseBuffer[len+1] = 'B';
    memUseBuffer[len+2] = '\0';

    MessageTableCellWithBuffer * myCell = (MessageTableCellWithBuffer *)cell;
    myCell->setAccessoryText(memUseBuffer);
  } else {
    /* NUM : chaque ligne calcule son texte dans un tampon local, sans
     * tableau statique partagé. L'ancien tampon de tension (5 octets)
     * recevait 6 octets pour « 3.98V » : sur la calculatrice, le zéro final
     * débordait sur la version voisine, qui s'affichait vide (le simulateur,
     * à 0 V, ne débordait pas). */
    MessageTableCellWithBuffer * myCell = (MessageTableCellWithBuffer *)cell;
    I18n::Message label = m_messageTreeModel->childAtIndex(i)->label();
    char buffer[k_accessoryBufferSize];
    buffer[0] = 0;
    if (label == I18n::Message::Username) {
      strlcpy(buffer, (const char *)Ion::username(), sizeof(buffer));
    } else if (label == I18n::Message::NumVersion) {
      // « 1.0.0 (820bd46) » : version en constante + hash court du build
      strlcpy(buffer, NUM_VERSION " (", sizeof(buffer));
      strlcat(buffer, Ion::patchLevel(), sizeof(buffer));
      strlcat(buffer, ")", sizeof(buffer));
    } else if (label == I18n::Message::NumModule) {
      // NUM-xxxx du dernier Pi vu (message MODULE), jusqu'au reset
      const char * name = Link::ModuleName();
      strlcpy(buffer, name[0] != 0 ? name : I18n::translate(I18n::Message::NumModuleNone), sizeof(buffer));
    } else if (label == I18n::Message::Battery) {
      int len = Poincare::Number::FloatNumber(Ion::Battery::voltage()).serialize(buffer, sizeof(buffer) - 1, Poincare::Preferences::PrintFloatMode::Decimal, 3);
      buffer[len] = 'V';
      buffer[len + 1] = 0;
    } else if (label == I18n::Message::SerialNumber) {
      strlcpy(buffer, Ion::serialNumber(), sizeof(buffer));
    } else if (label == I18n::Message::FccId) {
      strlcpy(buffer, Ion::fccId(), sizeof(buffer));
    }
    myCell->setAccessoryText(buffer);
  }
}

}
