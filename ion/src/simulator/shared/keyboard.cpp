#include "keyboard.h"
#include "layout.h"
#include "window.h"

#include <ion/keyboard.h>
#include <SDL.h>
#include <stdlib.h>

using namespace Ion::Keyboard;

static State sKeyboardState;

class KeySDLKeyPair {
public:
  constexpr KeySDLKeyPair(Key key, SDL_Scancode SDLKey) :
    m_key(key),
    m_SDLKey(SDLKey)
  {}
  Key key() const { return m_key; }
  SDL_Scancode SDLKey() const { return m_SDLKey; }
private:
  Key m_key;
  SDL_Scancode m_SDLKey;
};

constexpr static KeySDLKeyPair sKeyPairs[] = {
  KeySDLKeyPair(Key::Down,      SDL_SCANCODE_DOWN),
  KeySDLKeyPair(Key::Up,        SDL_SCANCODE_UP),
  KeySDLKeyPair(Key::Left,      SDL_SCANCODE_LEFT),
  KeySDLKeyPair(Key::Right,     SDL_SCANCODE_RIGHT),
  KeySDLKeyPair(Key::Shift,     SDL_SCANCODE_LSHIFT),
  KeySDLKeyPair(Key::Shift,     SDL_SCANCODE_RSHIFT),
  KeySDLKeyPair(Key::EXE,       SDL_SCANCODE_RETURN),
  KeySDLKeyPair(Key::Back,      SDL_SCANCODE_ESCAPE),
  KeySDLKeyPair(Key::Toolbox,   SDL_SCANCODE_TAB),
  KeySDLKeyPair(Key::Backspace, SDL_SCANCODE_BACKSPACE)
};

constexpr int sNumberOfKeyPairs = sizeof(sKeyPairs)/sizeof(KeySDLKeyPair);

namespace Ion {
namespace Keyboard {

State scan() {
  State state = sKeyboardState;

  if (Simulator::Window::isHeadless()) {
    return state;
  }
  // We need to tell SDL to get new state from the host OS
  SDL_PumpEvents();

  // Notify callbacks in case we need to do something
  Simulator::Keyboard::didScan();

  // Grab this opportunity to refresh the display if needed
  Simulator::Window::refresh();

#if !EPSILON_SDL_SCREEN_ONLY
  // Register a key for the mouse, if any
  Key k = Simulator::Layout::getHighlightedKey();
  if (SDL_GetMouseState(nullptr, nullptr) && SDL_BUTTON(SDL_BUTTON_LEFT)) {
    state.setKey(k);
  }
#endif

  // Catch the physical keyboard events
  const uint8_t * SDLstate = SDL_GetKeyboardState(NULL);
  if (getenv("STRATES_KEYS")) {
    if (SDLstate[SDL_SCANCODE_W]) state.setKey(Key::Eight);
    if (SDLstate[SDL_SCANCODE_A]) state.setKey(Key::Four);
    if (SDLstate[SDL_SCANCODE_S]) state.setKey(Key::Five);
    if (SDLstate[SDL_SCANCODE_D]) state.setKey(Key::Six);
    if (SDLstate[SDL_SCANCODE_SPACE]) state.setKey(Key::OK);
    if (SDLstate[SDL_SCANCODE_E]) state.setKey(Key::Zero);
    if (SDLstate[SDL_SCANCODE_I]) state.setKey(Key::One);
    if (SDLstate[SDL_SCANCODE_C]) state.setKey(Key::Two);
    if (SDLstate[SDL_SCANCODE_H]) state.setKey(Key::Three);
    if (SDLstate[SDL_SCANCODE_M]) state.setKey(Key::Ans);
    if (SDLstate[SDL_SCANCODE_LCTRL]) state.setKey(Key::Dot);
    if (SDLstate[SDL_SCANCODE_Q]) state.setKey(Key::LeftParenthesis);
    if (SDLstate[SDL_SCANCODE_R]) state.setKey(Key::RightParenthesis);
    if (SDLstate[SDL_SCANCODE_MINUS]) state.setKey(Key::Minus);
    if (SDLstate[SDL_SCANCODE_EQUALS]) state.setKey(Key::Plus);
    if (SDLstate[SDL_SCANCODE_V]) state.setKey(Key::Var);
    if (SDLstate[SDL_SCANCODE_T]) state.setKey(Key::Toolbox);
    if (SDLstate[SDL_SCANCODE_X]) state.setKey(Key::XNT);
    if (SDLstate[SDL_SCANCODE_F]) state.setKey(Key::Multiplication);
    if (SDLstate[SDL_SCANCODE_G]) state.setKey(Key::Division);
    if (SDLstate[SDL_SCANCODE_F1]) state.setKey(Key::Sine);
    if (SDLstate[SDL_SCANCODE_F2]) state.setKey(Key::Cosine);
    if (SDLstate[SDL_SCANCODE_F3]) state.setKey(Key::Tangent);
    if (SDLstate[SDL_SCANCODE_PAGEUP]) state.setKey(Key::Seven);
    if (SDLstate[SDL_SCANCODE_PAGEDOWN]) state.setKey(Key::Nine);
    if (SDLstate[SDL_SCANCODE_0]) state.setKey(Key::Zero);
    if (SDLstate[SDL_SCANCODE_1]) state.setKey(Key::One);
    if (SDLstate[SDL_SCANCODE_2]) state.setKey(Key::Two);
    if (SDLstate[SDL_SCANCODE_3]) state.setKey(Key::Three);
    if (SDLstate[SDL_SCANCODE_4]) state.setKey(Key::Four);
    if (SDLstate[SDL_SCANCODE_5]) state.setKey(Key::Five);
    if (SDLstate[SDL_SCANCODE_6]) state.setKey(Key::Six);
    if (SDLstate[SDL_SCANCODE_7]) state.setKey(Key::Seven);
    if (SDLstate[SDL_SCANCODE_8]) state.setKey(Key::Eight);
    if (SDLstate[SDL_SCANCODE_9]) state.setKey(Key::Nine);
  }
  for (int i = 0; i < sNumberOfKeyPairs; i++) {
    KeySDLKeyPair pair = sKeyPairs[i];
    if (SDLstate[pair.SDLKey()]) {
      state.setKey(pair.key());
    }
  }

  return state;
}

}
}

namespace Ion {
namespace Simulator {
namespace Keyboard {

void keyDown(Ion::Keyboard::Key k) {
  sKeyboardState.setKey(k);
}

void keyUp(Ion::Keyboard::Key k) {
  sKeyboardState.clearKey(k);
}

bool scanHandlesSDLKey(SDL_Scancode key) {
  for (int i = 0; i < sNumberOfKeyPairs; i++) {
    if (key == sKeyPairs[i].SDLKey()) {
      return true;
    }
  }
  return false;
}

}
}
}
