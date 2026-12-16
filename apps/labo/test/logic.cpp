#include <quiz.h>
#include "../labo_code.h"

static constexpr char k_laboCode[] = NUM_LABO_CODE;   // test seulement
#include "../logic.h"
#include "../session.h"
#include <string.h>

using namespace Labo;

// Activation : 3 appuis en moins de 3 s
QUIZ_CASE(labo_activation_triple_tap) {
  TripleTap taps;
  quiz_assert(!taps.tap(1000));
  quiz_assert(!taps.tap(1500));
  quiz_assert(taps.tap(2000));
  // Trop lents : le premier appui sort de la fenêtre
  TripleTap slow;
  quiz_assert(!slow.tap(1000));
  quiz_assert(!slow.tap(2500));
  quiz_assert(!slow.tap(4000));     // 1000 → 4000 : 3 s, trop tard
  quiz_assert(slow.tap(4500));      // 2500, 4000, 4500 : en moins de 3 s
  // Un appui ailleurs remet à zéro
  TripleTap other;
  other.tap(0);
  other.tap(100);
  other.reset();
  quiz_assert(!other.tap(200));
}

// L'état « activé » vit dans le stockage (en RAM : un reset l'efface)
QUIZ_CASE(labo_activation_storage) {
  Deactivate();
  quiz_assert(!IsActivated());
  quiz_assert(Activate());           // « Labo ajouté à l'Accueil »
  quiz_assert(IsActivated());
  quiz_assert(!Activate());          // « Labo déjà activé »
  Deactivate();                      // Masquer Labo
  quiz_assert(!IsActivated());
}

QUIZ_CASE(labo_code_right_and_wrong) {
  CodePad pad;
  const char * digits = k_laboCode;     // code du build, quel qu'il soit
  for (int i = 0; i < 4; i++) {
    quiz_assert(pad.add(digits[i], 100 * i + 1));
  }
  quiz_assert(pad.complete());
  quiz_assert(pad.matches(k_laboCode) && pad.hash() == k_laboCodeHash);
  quiz_assert(!pad.add('4', 1000));  // déjà complet
  CodePad wrong;                       // dernier chiffre changé
  wrong.add(digits[0], 1);
  wrong.add(digits[1], 2);
  wrong.add(digits[2], 3);
  wrong.add(digits[3] == '9' ? '0' : digits[3] + 1, 4);
  quiz_assert(wrong.complete() && !wrong.matches(k_laboCode) && wrong.hash() != k_laboCodeHash);
  // Incomplet : jamais bon
  CodePad partial;
  partial.add('0', 1);
  quiz_assert(!partial.matches(k_laboCode));
  quiz_assert(!partial.add('x', 2));
}

// Chiffres masqués, le dernier visible une demi-seconde ; effacer
QUIZ_CASE(labo_code_masking) {
  CodePad pad;
  pad.add('5', 1000);
  quiz_assert(pad.shown(0, 1000) == '5');
  quiz_assert(pad.shown(0, 1499) == '5');
  quiz_assert(pad.revealing(1499));
  quiz_assert(pad.shown(0, 1500) == '*');
  quiz_assert(!pad.revealing(1500));
  pad.add('6', 2000);
  quiz_assert(pad.shown(0, 2000) == '*' && pad.shown(1, 2000) == '6');
  quiz_assert(pad.shown(2, 2000) == 0);
  quiz_assert(pad.backspace());
  quiz_assert(pad.length() == 1 && pad.shown(0, 2001) == '*');
  quiz_assert(pad.backspace() && !pad.backspace());
}

// 3 codes faux : 30 s, puis doublé à chaque série, 5 min au plus
QUIZ_CASE(labo_lockout) {
  Lockout lock;
  quiz_assert(!lock.locked(0) && lock.attemptsLeft() == 3);
  quiz_assert(!lock.fail(1000));
  quiz_assert(lock.attemptsLeft() == 2);
  quiz_assert(!lock.fail(2000));
  quiz_assert(lock.fail(3000));
  quiz_assert(lock.locked(3000) && lock.remainingSeconds(3000) == 30);
  quiz_assert(lock.remainingSeconds(3001) == 30 && lock.remainingSeconds(32001) == 1);
  quiz_assert(!lock.locked(33000));
  quiz_assert(lock.attemptsLeft() == 3);
  uint64_t t = 40000;
  const int expected[] = {60, 120, 240, 300, 300};
  for (int series = 0; series < 5; series++) {
    lock.fail(t);
    lock.fail(t);
    quiz_assert(lock.fail(t));
    quiz_assert(lock.remainingSeconds(t) == expected[series]);
    t += 1000000;
  }
  // Le bon code remet tout à zéro : la série suivante repart à 30 s
  lock.succeed();
  lock.fail(t);
  lock.fail(t);
  lock.fail(t);
  quiz_assert(lock.remainingSeconds(t) == 30);
}

// Onglets : ◄ ► en boucle, ▲ ▼ bornés, entrées prévues invisibles
QUIZ_CASE(labo_menu_tabs) {
  Menu menu;
  quiz_assert(menu.tab() == static_cast<int>(Tab::Link) && menu.selected() == Entry::Chat);
  quiz_assert(Menu::NumberOfEntries(static_cast<int>(Tab::Link)) == 2);
  quiz_assert(!menu.moveRow(-1));
  quiz_assert(menu.moveRow(1) && menu.selected() == Entry::Files);
  quiz_assert(!menu.moveRow(1));     // Internet, ChatGPT : pas encore visibles
  menu.nextTab(1);
  quiz_assert(menu.row() == 0 && menu.selected() == Entry::Pong);
  quiz_assert(Menu::NumberOfEntries(static_cast<int>(Tab::Games)) == 2);
  quiz_assert(menu.moveRow(1) && menu.selected() == Entry::Strates);
  quiz_assert(NeedsModule(Entry::Strates));   // Labo sans module : Jeux du Pi caché comme Pong
  quiz_assert(!menu.moveRow(1));
  menu.nextTab(1);
  quiz_assert(menu.selected() == Entry::Video);
  quiz_assert(menu.moveRow(1) && menu.selected() == Entry::WirelessAudio);    // Son
  quiz_assert(Menu::NumberOfEntries(static_cast<int>(Tab::Media)) == 2);   // YouTube caché
  menu.nextTab(1);
  quiz_assert(menu.selected() == Entry::WirelessNetworks);
  quiz_assert(menu.moveRow(1) && menu.selected() == Entry::WirelessPiState);
  quiz_assert(Menu::NumberOfEntries(static_cast<int>(Tab::Wireless)) == 2);
  menu.nextTab(1);
  quiz_assert(menu.selected() == Entry::Diagnostic);
  quiz_assert(menu.moveRow(1) && menu.selected() == Entry::Notices);
  quiz_assert(menu.moveRow(1) && menu.selected() == Entry::Testbench);
  quiz_assert(menu.moveRow(1) && menu.selected() == Entry::Update);
  quiz_assert(NeedsModule(Entry::Update));    // c'est le module qui écrit
  quiz_assert(menu.moveRow(1) && menu.selected() == Entry::Flash);
  quiz_assert(menu.moveRow(1) && menu.selected() == Entry::Hide);
  quiz_assert(Menu::NumberOfEntries(static_cast<int>(Tab::Tools)) == 6);
  menu.nextTab(1);
  quiz_assert(menu.tab() == static_cast<int>(Tab::Link));
  menu.nextTab(-1);
  quiz_assert(menu.tab() == static_cast<int>(Tab::Tools));
}

// Accueil et raccourcis : apps du Labo jamais ; Labo seulement une fois activé
QUIZ_CASE(labo_home_visibility) {
  quiz_assert(ShownOnHome(Visibility::Always, false));
  quiz_assert(ShownOnHome(Visibility::Always, true));
  quiz_assert(!ShownOnHome(Visibility::LaboOnly, true));
  quiz_assert(!ShownOnHome(Visibility::LaboEntry, false));
  quiz_assert(ShownOnHome(Visibility::LaboEntry, true));
  quiz_assert(!OpenableByShortcut(Visibility::LaboOnly, true));
  quiz_assert(OpenableByShortcut(Visibility::LaboEntry, true));
  quiz_assert(!OpenableByShortcut(Visibility::LaboEntry, false));
}

// Retour depuis une sous-app : le menu, une seule fois, sans le code
QUIZ_CASE(labo_return_from_sub_app) {
  quiz_assert(!TakeMenuRequest());
  RequestMenuOnNextOpen();
  quiz_assert(TakeMenuRequest());
  quiz_assert(!TakeMenuRequest());   // rouvert depuis l'Accueil : le code
  RequestMenuOnNextOpen();
  Deactivate();                      // masqué entre-temps : plus de retour direct
  quiz_assert(!TakeMenuRequest());
}

QUIZ_CASE(labo_without_module) {
  // Sans Pi : Flash et Diagnostic seulement
  quiz_assert(k_numberOfEntriesWithoutModule == 2);
  quiz_assert(!NeedsModule(Entry::Flash) && !NeedsModule(Entry::Diagnostic));
  quiz_assert(NeedsModule(Entry::Chat) && NeedsModule(Entry::Video) && NeedsModule(Entry::WirelessNetworks));
  quiz_assert(NeedsModule(Entry::Hide) && NeedsModule(Entry::Pong));
}
