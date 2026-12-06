#ifndef PONG_PADDLE_TRACK_H
#define PONG_PADDLE_TRACK_H

#include <stdint.h>

namespace Pong {

/* Raquette du Pi, rejouée en douceur.
 *
 * Chaque RAQUETTE porte l'heure du Pi. L'USB livre les messages par
 * paquets (deux à 1 ms d'écart, puis rien pendant 60 ms) : interpoler sur
 * l'heure d'arrivée faisait sauter la raquette, puis l'arrêtait. Ici, on
 * rejoue les positions selon l'heure du Pi, avec un petit retard, comme
 * dans les jeux en réseau : entre deux positions connues, la raquette
 * glisse ; au-delà de la dernière, elle l'attend.
 *
 * Décalage des horloges : le plus petit (arrivée - heure du Pi) des
 * derniers messages, celui qui a le moins attendu en route. Retard : il
 * faut avoir reçu la position suivante, donc au moins la gigue (écart
 * entre le plus et le moins retardé) plus l'intervalle entre deux
 * messages. Il est mesuré sur les derniers messages et suit sa cible
 * d'1 ms toutes les 20 ms au plus : le temps rejoué avance à 95-105 % de
 * la vitesse normale, sans jamais sauter. */
class PaddleTrack {
public:
  static constexpr int k_samples = 16;
  static constexpr int64_t k_initialDelayMs = 80;
  static constexpr int64_t k_minDelayMs = 30;
  static constexpr int64_t k_maxDelayMs = 150;
  static constexpr int64_t k_marginMs = 4;
  static constexpr int64_t k_slewEveryMs = 20;   // 1 ms de retard en plus ou en moins

  PaddleTrack() : m_count(0), m_next(0), m_fallback(0), m_target(k_initialDelayMs),
                  m_delay(k_initialDelayMs), m_adjustedAt(0) {}

  void reset(int y) {
    m_count = 0;
    m_next = 0;
    m_fallback = y;
    m_target = m_delay = k_initialDelayMs;
    m_adjustedAt = 0;
  }
  int64_t delay() const { return m_delay; }

  void add(uint32_t piTime, int y, uint64_t now) {
    if (m_count > 0) {
      const Sample & newest = sample(m_count - 1);
      int32_t step = static_cast<int32_t>(piTime - newest.piTime);
      if (step < -5000 || step > 60000) {
        reset(y);                // le Pi a redémarré : on repart de zéro
      } else if (step <= 0) {
        return;                  // en double, ou en retard
      }
    }
    Sample & s = m_samples[m_next];
    s.piTime = piTime;
    s.y = y;
    s.offset = static_cast<int64_t>(now) - piTime;
    m_next = (m_next + 1) % k_samples;
    if (m_count < k_samples) {
      m_count++;
    }
    m_fallback = y;
    // Retard visé : gigue + plus grand intervalle, puis on s'en approche
    int64_t minOffset = minimumOffset();
    int64_t maxOffset = minOffset;
    int64_t interval = 0;
    for (int i = 0; i < m_count; i++) {
      if (sample(i).offset > maxOffset) {
        maxOffset = sample(i).offset;
      }
      if (i > 0) {
        int64_t gap = static_cast<int32_t>(sample(i).piTime - sample(i - 1).piTime);
        if (gap > interval) {
          interval = gap;
        }
      }
    }
    if (m_count >= 4) {
      int64_t target = maxOffset - minOffset + interval + k_marginMs;
      m_target = target < k_minDelayMs ? k_minDelayMs : (target > k_maxDelayMs ? k_maxDelayMs : target);
    }
  }

  int position(uint64_t now) const {
    if (m_count == 0) {
      return m_fallback;
    }
    // Le retard s'approche de sa cible, lentement
    if (m_adjustedAt == 0) {
      m_adjustedAt = now;
    }
    while (now - m_adjustedAt >= static_cast<uint64_t>(k_slewEveryMs)) {
      m_adjustedAt += k_slewEveryMs;
      if (m_delay < m_target) {
        m_delay++;
      } else if (m_delay > m_target) {
        m_delay--;
      }
    }
    int64_t offset = minimumOffset();
    // Instant rejoué, en heure du Pi (64 bits, à partir de la plus ancienne)
    const Sample & oldest = sample(0);
    int64_t render = static_cast<int64_t>(now) - offset - m_delay;
    int64_t base = static_cast<int64_t>(oldest.piTime);
    if (render <= base) {
      return oldest.y;
    }
    int64_t previousTime = base;
    int previousY = oldest.y;
    for (int i = 1; i < m_count; i++) {
      const Sample & s = sample(i);
      int64_t time = base + static_cast<int32_t>(s.piTime - oldest.piTime);
      if (render <= time) {
        int64_t span = time - previousTime;
        return previousY + static_cast<int>((s.y - previousY) * (render - previousTime) / span);
      }
      previousTime = time;
      previousY = s.y;
    }
    return previousY;          // plus récente que tout : la dernière position
  }

private:
  struct Sample {
    uint32_t piTime;
    int y;
    int64_t offset;            // arrivée (heure calculatrice) - heure du Pi
  };
  int64_t minimumOffset() const {
    int64_t offset = sample(0).offset;
    for (int i = 1; i < m_count; i++) {
      if (sample(i).offset < offset) {
        offset = sample(i).offset;
      }
    }
    return offset;
  }
  // i-ème plus ancien (0 : le plus ancien)
  const Sample & sample(int i) const {
    int first = m_count < k_samples ? 0 : m_next;
    return m_samples[(first + i) % k_samples];
  }

  Sample m_samples[k_samples];
  int m_count;
  int m_next;
  int m_fallback;
  int64_t m_target;            // retard visé
  mutable int64_t m_delay;     // retard appliqué, qui suit m_target
  mutable uint64_t m_adjustedAt;
};

}

#endif
