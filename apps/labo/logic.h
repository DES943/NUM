#ifndef LABO_LOGIC_H
#define LABO_LOGIC_H

#include <stdint.h>
#include "labo_config.h"

/* Logique du Labo, sans escher ni stockage (testée dans test/logic.cpp).
 * Le temps est passé en paramètre (Ion::Timing::millis() dans l'app).
 * Constructeurs constexpr : aucun constructeur statique sur la calculatrice. */

namespace Labo {

/* Activation : k_activationTaps appuis en moins de k_activationWindowMs.
 * tap() renvoie vrai à l'appui qui complète la série (puis repart à zéro). */
class TripleTap {
public:
  constexpr TripleTap() : m_times{}, m_count(0) {}
  bool tap(uint64_t now) {
    if (m_count == k_activationTaps) {
      m_count = 0;
    }
    // On ne garde que les appuis encore dans la fenêtre
    int kept = 0;
    for (int i = 0; i < m_count; i++) {
      if (now - m_times[i] < k_activationWindowMs) {
        m_times[kept++] = m_times[i];
      }
    }
    m_times[kept++] = now;
    m_count = kept;
    if (m_count == k_activationTaps) {
      m_count = 0;
      return true;
    }
    return false;
  }
  void reset() { m_count = 0; }
private:
  uint64_t m_times[k_activationTaps];
  int m_count;
};

/* Saisie du code : 4 chiffres, le dernier visible k_digitVisibleMs. */
/* FNV-1a 32 bits salé : empreinte du code du Labo, calculée à la
 * compilation (labo_code.h) et à chaque essai. 4 chiffres se retrouvent vite
 * par essais : c'est de la discrétion, comme le code lui-même. */
constexpr uint32_t Fnv1a(const char * p, uint32_t h) {
  return *p == 0 ? h : Fnv1a(p + 1, (h ^ static_cast<uint8_t>(*p)) * 16777619u);
}
constexpr uint32_t CodeHash(const char * code) {
  return Fnv1a(code, Fnv1a("NUM-Labo", 2166136261u));
}

class CodePad {
public:
  constexpr CodePad() : m_digits{}, m_length(0), m_lastAt(0) {}
  // Faux si déjà complet ou si ce n'est pas un chiffre
  bool add(char digit, uint64_t now) {
    if (m_length >= k_codeLength || digit < '0' || digit > '9') {
      return false;
    }
    m_digits[m_length++] = digit;
    m_lastAt = now;
    return true;
  }
  bool backspace() {
    if (m_length == 0) {
      return false;
    }
    m_length--;
    m_lastAt = 0;      // le chiffre d'avant reste masqué
    return true;
  }
  void clear() { m_length = 0; m_lastAt = 0; }
  int length() const { return m_length; }
  bool complete() const { return m_length == k_codeLength; }
  /* Empreinte des chiffres tapés (CodeHash) : le firmware ne garde que
   * celle du code, jamais ses chiffres */
  uint32_t hash() const {
    char typed[k_codeLength + 1];
    for (int i = 0; i < k_codeLength; i++) {
      typed[i] = i < m_length ? m_digits[i] : 0;
    }
    typed[k_codeLength] = 0;
    return complete() ? CodeHash(typed) : 0;
  }
  bool matches(const char * code) const {
    for (int i = 0; i < k_codeLength; i++) {
      if (i >= m_length || code[i] != m_digits[i]) {
        return false;
      }
    }
    return code[k_codeLength] == 0;
  }
  /* Ce qu'affiche la case i : 0 si vide, '*' si masquée, sinon le chiffre
   * (le dernier tapé, pendant k_digitVisibleMs) */
  char shown(int i, uint64_t now) const {
    if (i >= m_length) {
      return 0;
    }
    if (i == m_length - 1 && m_lastAt != 0 && now - m_lastAt < k_digitVisibleMs) {
      return m_digits[i];
    }
    return '*';
  }
  // Un chiffre est encore visible : l'écran devra être redessiné quand il se masque
  bool revealing(uint64_t now) const {
    return m_length > 0 && m_lastAt != 0 && now - m_lastAt < k_digitVisibleMs;
  }
private:
  char m_digits[k_codeLength];
  int m_length;
  uint64_t m_lastAt;
};

/* Blocage après des codes faux : k_attemptsPerSeries erreurs → bloqué
 * k_firstLockMs, puis le double à chaque nouvelle série, k_maxLockMs au
 * plus. Le bon code remet tout à zéro. Gardé dans le snapshot du Labo :
 * quitter et rouvrir le Labo ne lève pas le blocage. */
class Lockout {
public:
  constexpr Lockout() : m_failures(0), m_series(0), m_until(0) {}
  bool locked(uint64_t now) const { return now < m_until; }
  uint64_t remainingMs(uint64_t now) const { return locked(now) ? m_until - now : 0; }
  // Secondes restantes, arrondies au-dessus (« 30 s » dès le début)
  int remainingSeconds(uint64_t now) const { return static_cast<int>((remainingMs(now) + 999) / 1000); }
  int attemptsLeft() const { return k_attemptsPerSeries - m_failures; }
  // Code faux ; vrai si cette erreur déclenche un blocage
  bool fail(uint64_t now) {
    m_failures++;
    if (m_failures < k_attemptsPerSeries) {
      return false;
    }
    m_failures = 0;
    uint64_t duration = k_firstLockMs;
    for (int i = 0; i < m_series && duration < k_maxLockMs; i++) {
      duration *= 2;
    }
    if (duration > k_maxLockMs) {
      duration = k_maxLockMs;
    }
    m_series++;
    m_until = now + duration;
    return true;
  }
  void succeed() { m_failures = 0; m_series = 0; m_until = 0; }
  int series() const { return m_series; }
private:
  int m_failures;
  int m_series;
  uint64_t m_until;
};

/* Menu à onglets : ◄ ► change d'onglet, ▲ ▼ choisit une entrée.
 * Les entrées « prévues » (Internet, ChatGPT, YouTube) sont dans la
 * table mais pas encore visibles : il suffira de passer visible à vrai. */
enum class Entry : uint8_t {
  Chat, Files, Pong, Strates, Video, Diagnostic, Hide,
  Flash, Internet, ChatGPT, YouTube,
  WirelessNetworks, WirelessModules, WirelessBluetooth, WirelessPiState, WirelessAudio,
  Notices, Testbench,
  Update        // Mise à jour de NUM par le module (update.h)
};

enum class Tab : uint8_t { Link, Games, Media, Wireless, Tools };

struct MenuItem {
  Tab tab;
  Entry entry;
  bool visible;
};

constexpr MenuItem k_menuItems[] = {
  {Tab::Link, Entry::Chat, true},
  {Tab::Link, Entry::Files, true},
  {Tab::Link, Entry::Internet, false},
  {Tab::Link, Entry::ChatGPT, false},
  {Tab::Games, Entry::Pong, true},
  {Tab::Games, Entry::Strates, true},
  {Tab::Media, Entry::Video, true},
  // Son : casques Bluetooth du module (ajouter, choisir, calibrer)
  {Tab::Media, Entry::WirelessAudio, true},
  {Tab::Media, Entry::YouTube, false},
  /* Connexions : un seul écran pour l'état et les actions (Wi-Fi, modules,
   * Bluetooth), puis le module lui-même ; Modules et Bluetooth sont dans
   * Connexions et Module (le son est dans Médias) */
  {Tab::Wireless, Entry::WirelessNetworks, true},
  {Tab::Wireless, Entry::WirelessPiState, true},
  {Tab::Wireless, Entry::WirelessModules, false},
  {Tab::Wireless, Entry::WirelessBluetooth, false},
  {Tab::Tools, Entry::Diagnostic, true},
  {Tab::Tools, Entry::Notices, true},
  {Tab::Tools, Entry::Testbench, true},
  {Tab::Tools, Entry::Update, true},
  {Tab::Tools, Entry::Flash, true},
  {Tab::Tools, Entry::Hide, true},
};
constexpr int k_numberOfMenuItems = sizeof(k_menuItems) / sizeof(k_menuItems[0]);
constexpr int k_numberOfTabs = 5;
constexpr int k_maxEntriesPerTab = k_numberOfMenuItems;

/* Sans module NUM branché (pas de câble USB), le Labo ne propose que ce
 * qui n'a pas besoin du Pi, dans cet ordre */
constexpr Entry k_entriesWithoutModule[] = {Entry::Flash, Entry::Diagnostic};
// Notifications : le module est branché, sinon il n'y en a pas de nouvelles
constexpr int k_numberOfEntriesWithoutModule = sizeof(k_entriesWithoutModule) / sizeof(k_entriesWithoutModule[0]);
inline bool NeedsModule(Entry entry) {
  for (Entry e : k_entriesWithoutModule) {
    if (e == entry) {
      return false;
    }
  }
  return true;
}

class Menu {
public:
  constexpr Menu() : m_tab(0), m_row(0) {}
  int tab() const { return m_tab; }
  int row() const { return m_row; }
  static int NumberOfEntries(int tab) {
    int count = 0;
    for (int i = 0; i < k_numberOfMenuItems; i++) {
      if (k_menuItems[i].visible && static_cast<int>(k_menuItems[i].tab) == tab) {
        count++;
      }
    }
    return count;
  }
  static Entry EntryAt(int tab, int row) {
    int count = 0;
    for (int i = 0; i < k_numberOfMenuItems; i++) {
      if (k_menuItems[i].visible && static_cast<int>(k_menuItems[i].tab) == tab) {
        if (count == row) {
          return k_menuItems[i].entry;
        }
        count++;
      }
    }
    return Entry::Diagnostic;
  }
  Entry selected() const { return EntryAt(m_tab, m_row); }
  // Onglet suivant ou précédent (en boucle) ; la sélection revient en haut
  void nextTab(int direction) {
    m_tab = (m_tab + direction + k_numberOfTabs) % k_numberOfTabs;
    m_row = 0;
  }
  // Vrai si la sélection a bougé (bornée : pas de boucle verticale)
  bool moveRow(int direction) {
    int row = m_row + direction;
    if (row < 0 || row >= NumberOfEntries(m_tab)) {
      return false;
    }
    m_row = row;
    return true;
  }
  void reset() { m_tab = 0; m_row = 0; }
private:
  int m_tab;
  int m_row;
};

/* Accueil : l'application est-elle sur la grille ? */
enum class Visibility : uint8_t { Always, LaboOnly, LaboEntry };
inline bool ShownOnHome(Visibility visibility, bool laboActivated) {
  switch (visibility) {
    case Visibility::Always:
      return true;
    case Visibility::LaboOnly:
      return false;                        // seulement depuis le menu du Labo
    case Visibility::LaboEntry:
      return laboActivated;
  }
  return false;
}
/* Raccourcis du conteneur (Maj + chiffre, EE, Maj + Ans) : jamais vers une
 * app du Labo (le code serait contourné), le Labo lui-même comme l'Accueil */
inline bool OpenableByShortcut(Visibility visibility, bool laboActivated) {
  return ShownOnHome(visibility, laboActivated);
}

}

#endif
