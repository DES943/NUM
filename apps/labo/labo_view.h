#ifndef LABO_LABO_VIEW_H
#define LABO_LABO_VIEW_H

#include <escher.h>
#include "logic.h"
#include "update.h"

namespace Labo {

/* Ce que montre l'écran : rempli par LaboController, lu par LaboView. */
struct Screen {
  enum class Mode : uint8_t { Code, Menu, ConfirmHide, Diagnostic, FlashCable, NoModule, Notices, Update };
  enum class Info : uint8_t { None, Wrong, Locked, Unlocked };
  static constexpr int k_diagnosticLines = 6;
  static constexpr int k_lineLength = 64;

  Mode mode;
  Info info;
  int attemptsLeft;
  int lockSeconds;
  uint64_t now;
  const CodePad * pad;
  const Menu * menu;
  int noModuleRow;   // NoModule : Flash ou Diagnostic (k_entriesWithoutModule)
  int phase;         // animation des écrans d'attente (0 à 11)
  int noticeRow;     // Notices : notification choisie (0 : la plus récente)
  char diagnostic[k_diagnosticLines][k_lineLength];
  // Mise à jour : modèle (update.h), version installée et son commit
  const Update::Model * update;
  const char * installedVersion;
  const char * installedPatch;
};

/* Un seul View, mais chaque changement ne salit que sa zone (cases du code,
 * ligne d'information, onglets, rangées) et chaque pixel est peint une
 * seule fois : pas de fond effacé puis repeint, donc pas de clignotement. */
class LaboView : public View {
public:
  LaboView(const Screen * screen) : View(), m_screen(screen), m_firstRow(0) {}
  void drawRect(KDContext * ctx, KDRect rect) const override;

  void reloadAll() { followSelection(); markRectAsDirty(bounds()); }
  void reloadCode() { markRectAsDirty(boxesRect()); }
  void reloadInfo() { markRectAsDirty(infoRect()); }
  void reloadTabs() { followSelection(); markRectAsDirty(KDRect(0, 0, bounds().width(), bounds().height())); }
  void reloadRows(int first, int last);
  void reloadDiagnosticLine(int line) { markRectAsDirty(diagnosticLineRect(line)); }
  void reloadScene() { markRectAsDirty(sceneRect()); }
  void reloadNotices() { markRectAsDirty(bounds()); }
  void reloadUpdate() { markRectAsDirty(bounds()); }
  void reloadNoModuleRows() { markRectAsDirty(noModuleRowRect(0).unionedWith(noModuleRowRect(k_numberOfEntriesWithoutModule - 1))); }

private:
  static constexpr KDCoordinate k_tabHeight = 26;
  static constexpr KDCoordinate k_rowHeight = 44;
  static constexpr KDCoordinate k_listTop = k_tabHeight + 4;
  static constexpr KDCoordinate k_boxWidth = 40;
  static constexpr KDCoordinate k_boxHeight = 48;
  static constexpr KDCoordinate k_boxGap = 12;
  static constexpr KDCoordinate k_boxesTop = 56;
  static constexpr KDCoordinate k_lineHeight = 22;

  KDRect boxesRect() const;
  KDRect boxRect(int i) const;
  KDRect infoRect() const;
  KDRect rowRect(int row) const;
  KDRect listRect() const;
  /* Défilement de la liste (comme le menu d'accueil) : la rangée choisie est
   * toujours entière à l'écran. Vrai si la liste a bougé. */
  bool followSelection();
  int visibleRows() const;
  KDRect diagnosticLineRect(int line) const;
  KDRect sceneRect() const { return KDRect(0, 36, bounds().width(), 50); }
  KDRect noModuleRowRect(int row) const;

  void drawCode(KDContext * ctx, KDRect rect) const;
  void drawMenu(KDContext * ctx, KDRect rect) const;
  void drawConfirm(KDContext * ctx, KDRect rect) const;
  void drawDiagnostic(KDContext * ctx, KDRect rect) const;
  void drawNoModule(KDContext * ctx, KDRect rect) const;
  void drawNotices(KDContext * ctx, KDRect rect) const;
  void drawUpdate(KDContext * ctx, KDRect rect) const;
  // Rangée d'entrée (icône, nom, explication), comme dans le menu
  static void DrawEntryRow(KDContext * ctx, KDRect r, Entry entry, bool selected);
  void drawBox(KDContext * ctx, int i) const;
  /* Texte dans une bande : le fond autour du texte et le texte (avec son
   * fond) couvrent la bande exactement une fois */
  static void DrawLine(KDContext * ctx, KDRect line, const char * text, const KDFont * font,
                       KDColor text_color, KDColor background, bool centered, KDCoordinate left = 12);
  static void FillExcept(KDContext * ctx, KDRect area, KDRect hole, KDColor color);

  const Screen * m_screen;
  int m_firstRow;   // première rangée affichée
};

}

#endif
