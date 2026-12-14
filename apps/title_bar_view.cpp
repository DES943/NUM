#include "title_bar_view.h"
#include "global_preferences.h"
extern "C" {
#include <assert.h>
}

using namespace Poincare;

TitleBarView::TitleBarView() :
  View(),
  m_titleView(KDFont::SmallFont, I18n::Message::Default, 0.5f, 0.5f, Palette::ToolbarText, Palette::Toolbar),
  m_preferenceView(KDFont::SmallFont, 1.0f, 0.5, Palette::ToolbarText, Palette::Toolbar)
{
}

void TitleBarView::drawRect(KDContext * ctx, KDRect rect) const {
  if (m_numStatusView.hasBanner()) {
    /* Bandeau qui glisse : sous lui, la barre vide (titre et préférences
     * cachés ; batterie et shift/alpha se redessinent par-dessus) */
    KDCoordinate top = m_numStatusView.bannerHeight();
    ctx->fillRect(KDRect(0, top, bounds().width(), bounds().height() - top), Palette::Toolbar);
    return;
  }
  /* As we cheated to layout the title view, we have to fill a very thin
   * rectangle at the top with the background color. */
  ctx->fillRect(KDRect(0, 0, bounds().width(), 2), Palette::Toolbar);
}

void TitleBarView::setTitle(I18n::Message title) {
  m_titleView.setMessage(title);
}

bool TitleBarView::setChargeState(Ion::Battery::Charge chargeState) {
  return m_batteryView.setChargeState(chargeState);
}

bool TitleBarView::setIsCharging(bool isCharging) {
  return m_batteryView.setIsCharging(isCharging);
}

bool TitleBarView::setIsPlugged(bool isPlugged) {
  return m_batteryView.setIsPlugged(isPlugged);
}

bool TitleBarView::setShiftAlphaLockStatus(Ion::Events::ShiftAlphaStatus status) {
  return m_shiftAlphaLockView.setStatus(status);
}

int TitleBarView::numberOfSubviews() const {
  return 5;
}

bool TitleBarView::setNumStatus(const NumStatus & status) {
  KDCoordinate banner = m_numStatusView.bannerHeight();
  KDCoordinate width = m_numStatusView.iconsWidth();
  bool changed = m_numStatusView.setStatus(status);
  if (changed && (banner != m_numStatusView.bannerHeight() || width != m_numStatusView.iconsWidth())) {
    layoutSubviews();
    markRectAsDirty(bounds());
  }
  return changed;
}

View * TitleBarView::subviewAtIndex(int index) {
  if (index == 0) {
    return &m_titleView;
  }
  if (index == 1) {
    return &m_preferenceView;
  }
  if (index == 2) {
    return &m_shiftAlphaLockView;
  }
  if (index == 4) {
    return &m_numStatusView;    // après le titre : le bandeau le recouvre
  }
  return &m_batteryView;
}

void TitleBarView::layoutSubviews(bool force) {
  /* We here cheat to layout the main title. The application title is written
   * with upper cases. But, as upper letters are on the same baseline as lower
   * letters, they seem to be slightly above when they are perfectly centered
   * (because their glyph never cross the baseline). To avoid this effect, we
   * translate the frame of the title downwards.*/
  KDCoordinate width = bounds().width();
  KDCoordinate height = bounds().height();
  KDCoordinate prefWidth = m_preferenceView.minimalSizeForOptimalDisplay().width();
  m_preferenceView.setFrame(KDRect(Metric::TitleBarExternHorizontalMargin, 0, prefWidth, height), force);
  KDSize batterySize = m_batteryView.minimalSizeForOptimalDisplay();
  KDCoordinate batteryLeft = width - batterySize.width() - Metric::TitleBarExternHorizontalMargin;
  m_batteryView.setFrame(KDRect(batteryLeft, (height - batterySize.height())/2, batterySize), force);
  /* NUM : petites icônes du module collées en haut, contre la batterie ;
   * shift/alpha passe à leur gauche */
  KDCoordinate iconsWidth = m_numStatusView.iconsWidth();
  KDCoordinate iconsRight = batteryLeft - (iconsWidth > 0 ? 3 : 0);
  KDCoordinate iconsLeft = iconsRight - iconsWidth;
  KDSize shiftAlphaLockSize = m_shiftAlphaLockView.minimalSizeForOptimalDisplay();
  KDCoordinate alphaRight = iconsWidth > 0 ? iconsLeft - 2 : batteryLeft - k_alphaRightMargin;
  KDCoordinate alphaLeft = alphaRight - shiftAlphaLockSize.width();
  m_shiftAlphaLockView.setFrame(KDRect(alphaLeft, (height - shiftAlphaLockSize.height())/2, shiftAlphaLockSize), force);
  if (m_numStatusView.hasBanner()) {
    // Bandeau sur toute la largeur, de la hauteur déjà descendue
    m_titleView.setFrame(KDRectZero, force);
    m_preferenceView.setFrame(KDRectZero, force);
    m_numStatusView.setFrame(KDRect(0, 0, width, m_numStatusView.bannerHeight()), force);
    return;
  }
  m_numStatusView.setFrame(KDRect(iconsLeft, 0, iconsWidth, height), force);
  /* Titre centré sur l'écran s'il tient entre les préférences et ce qui est
   * à droite (shift/alpha, icônes) ; sinon centré dans la place libre, et
   * jamais recouvert. (Il est descendu de 2 pixels : les majuscules ne
   * descendent jamais sous la ligne de base et paraîtraient trop hautes.) */
  KDCoordinate freeLeft = Metric::TitleBarExternHorizontalMargin + prefWidth + 4;
  KDCoordinate freeRight = (iconsWidth > 0 ? alphaLeft : batteryLeft) - 4;
  KDCoordinate titleWidth = m_titleView.minimalSizeForOptimalDisplay().width();
  KDCoordinate titleLeft = (width - titleWidth) / 2;
  if (titleLeft < freeLeft || titleLeft + titleWidth > freeRight) {
    titleLeft = freeLeft + (freeRight - freeLeft - titleWidth) / 2;
    if (titleLeft < freeLeft) {
      titleLeft = freeLeft;
    }
  }
  /* Le cadre reste toute la largeur (son fond comble les vides entre les
   * vues) : seul le texte se déplace */
  KDCoordinate room = width - titleWidth;
  float align = room > 0 ? titleLeft / static_cast<float>(room) : 0.5f;
  m_titleView.setAlignment(align < 0.0f ? 0.0f : (align > 1.0f ? 1.0f : align), 0.5f);
  m_titleView.setFrame(KDRect(0, 2, width, height - 2), force);
}

void TitleBarView::refreshPreferences() {
  constexpr size_t bufferSize = 13;
  char buffer[bufferSize];
  int numberOfChar = 0;
  Preferences * preferences = Preferences::sharedPreferences();
  {
    // « sym/ » : calcul symbolique (toujours permis : NUM n'a pas de mode examen)
    numberOfChar += strlcpy(buffer+numberOfChar, I18n::translate(I18n::Message::Sym), bufferSize - numberOfChar);
    assert(numberOfChar < bufferSize-1);
    assert(UTF8Decoder::CharSizeOfCodePoint('/') == 1);
    buffer[numberOfChar++] = '/';
  }
  assert(numberOfChar <= bufferSize);
  {
    // Display Sci/ or Eng/ if the print float mode is not decimal
    const Preferences::PrintFloatMode printFloatMode = preferences->displayMode();
    if (printFloatMode != Preferences::PrintFloatMode::Decimal) {
      // Check that there is no new print float mode, otherwise add its message
      assert(printFloatMode == Preferences::PrintFloatMode::Scientific
          || printFloatMode == Preferences::PrintFloatMode::Engineering);
      I18n::Message printMessage = printFloatMode == Preferences::PrintFloatMode::Scientific ? I18n::Message::Sci : I18n::Message::Eng;
      numberOfChar += strlcpy(buffer+numberOfChar, I18n::translate(printMessage), bufferSize - numberOfChar);
      assert(numberOfChar < bufferSize-1);
      assert(UTF8Decoder::CharSizeOfCodePoint('/') == 1);
      buffer[numberOfChar++] = '/';
    }
  }
  assert(numberOfChar <= bufferSize);
  {
    // Display the angle unit
    const Preferences::AngleUnit angleUnit = preferences->angleUnit();
    I18n::Message angleMessage = angleUnit == Preferences::AngleUnit::Degree ?
        I18n::Message::Deg :
        (angleUnit == Preferences::AngleUnit::Radian ? I18n::Message::Rad : I18n::Message::Gon);
    numberOfChar += strlcpy(buffer+numberOfChar, I18n::translate(angleMessage), bufferSize - numberOfChar);
    assert(numberOfChar < bufferSize-1);
  }
  
  m_preferenceView.setText(buffer);
  layoutSubviews();
}

void TitleBarView::reload() {
  refreshPreferences();
  markRectAsDirty(bounds());
}
