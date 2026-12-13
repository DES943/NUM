#include <quiz.h>
#include <stdio.h>
#include "../game.h"

static void check(bool condition, int line) {
  if (!condition) {
    fprintf(stderr, "pong : échec ligne %d\n", line);
  }
  quiz_assert(condition);
}
#define CHECK(c) check((c), __LINE__)

using Pong::Game;

QUIZ_CASE(pong_serve_and_walls) {
  Game game;
  int x = game.ballX();
  for (int i = 0; i < 9; i++) { game.step(100, 0); }
  CHECK(game.serving() && game.ballX() == x);       // attend 1 s avant de servir
  game.step(100, 0);
  CHECK(!game.serving());
  // La balle reste toujours dans le terrain en hauteur
  for (int i = 0; i < 200; i++) {
    game.setRightPaddle(game.ballY() - Game::k_paddleHeight / 2);   // le Pi renvoie tout
    game.step(16, 0);
    CHECK(game.ballY() >= 0 && game.ballY() <= Game::k_height - Game::k_ballSize);
  }
}

QUIZ_CASE(pong_paddles_and_score) {
  Game game;
  // La raquette ne sort pas du terrain
  for (int i = 0; i < 100; i++) { game.step(20, -1); }
  CHECK(game.leftPaddle() == 0);
  for (int i = 0; i < 100; i++) { game.step(20, 1); }
  CHECK(game.leftPaddle() == Game::k_height - Game::k_paddleHeight);
  game.setRightPaddle(-50);
  CHECK(game.rightPaddle() == 0);

  // Le Pi suit la balle : elle revient toujours vers la gauche ; la
  // calculatrice ne bouge pas (en bas) et finit par perdre le point
  game.reset();
  for (int i = 0; i < 2000 && game.rightScore() == 0; i++) {
    game.setRightPaddle(game.ballY() - Game::k_paddleHeight / 2);
    game.step(16, 1);
  }
  CHECK(game.rightScore() == 1 && game.leftScore() == 0);
  CHECK(game.serving());

  // Le Pi ne bouge plus (en haut) : la calculatrice, qui suit la balle, marque
  game.reset();
  game.setRightPaddle(0);
  for (int i = 0; i < 4000 && game.leftScore() == 0; i++) {
    int center = game.leftPaddle() + Game::k_paddleHeight / 2;
    int ball = game.ballY() + Game::k_ballSize / 2;
    game.step(16, ball > center + 2 ? 1 : (ball < center - 2 ? -1 : 0));
  }
  CHECK(game.leftScore() == 1);
}

QUIZ_CASE(pong_big_pause_does_not_tunnel) {
  Game game;
  for (int i = 0; i < 10; i++) { game.step(100, 0); }
  CHECK(!game.serving());
  // Une pause de 5 s est ramenée à 100 ms : la balle ne traverse pas tout
  int x = game.ballX();
  game.step(5000, 0);
  CHECK(game.ballX() - x <= Game::k_ballMaxSpeed / 10 + 1);
}

// Invitée (deux calculatrices) : l'état vient de l'hôte, seule la raquette de droite bouge
QUIZ_CASE(pong_guest_applies_host_state) {
  Pong::Game game;
  game.applyRemote(100, 50, 20, 3, 120);
  quiz_assert(game.ballX() == 100 && game.ballY() == 50 && game.leftPaddle() == 20);
  quiz_assert(game.leftScore() == 3 && game.rightScore() == Pong::Game::k_maxScore);
  quiz_assert(!game.serving());
  int right = game.rightPaddle();
  game.moveRight(100, 1);
  quiz_assert(game.rightPaddle() == right + 22);
  game.moveRight(5000, -1);    // borné à 100 ms par pas, et au terrain
  quiz_assert(game.rightPaddle() == right);
  for (int i = 0; i < 20; i++) { game.moveRight(100, -1); }
  quiz_assert(game.rightPaddle() == 0);
  quiz_assert(game.ballX() == 100);   // la balle ne bouge pas toute seule
}
