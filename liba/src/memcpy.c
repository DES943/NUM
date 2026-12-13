#include <string.h>
#include <stdint.h>

/* NUM : copie par mots de 32 bits (avant : octet par octet, ~4 fois plus
 * d'instructions ; chaque tuile vidéo, chaque ligne doublée et chaque
 * copie de LZ4 passaient par ici). Même résultat que l'ancienne boucle
 * dans tous les cas, chevauchements compris :
 * - dst après src dans la même zone (dst - src < n) : l'ancienne boucle
 *   recopiait un motif (chaque octet écrit est relu plus loin) ; ce cas
 *   garde la copie octet par octet, à l'identique ;
 * - dst avant src : chaque bloc est lu entièrement avant d'être écrit, et
 *   les écritures restent derrière les lectures, comme octet par octet.
 * Accès non alignés : le Cortex-M7 les accepte pour LDR/STR (CCR.UNALIGN_TRP
 * reste à 0, personne ne le met). Le type « aligned(1) » empêche le
 * compilateur de les fusionner en LDRD/LDM, qui exigent l'alignement. */

typedef uint32_t __attribute__((may_alias)) word_t;
typedef uint32_t __attribute__((aligned(1), may_alias)) unaligned_word_t;

/* Copie par mots, n >= 16, sans chevauchement gênant (voir memcpy). À
 * part, pour que les petites copies (les plus nombreuses) ne paient pas la
 * sauvegarde de registres de cette boucle.
 * no-tree-loop-distribute-patterns : GCC ne doit pas remplacer ces boucles
 * par un appel à memcpy (elle s'appellerait elle-même). */
static void __attribute__((noinline, optimize("no-tree-loop-distribute-patterns")))
copy_words(unsigned char * d, const unsigned char * s, size_t n) {
  // Destination alignée sur 4 (au plus 3 octets)
  while (((uintptr_t)d & 3) != 0) {
    *d++ = *s++;
    n--;
  }
  word_t * dw = (word_t *)d;
  if (((uintptr_t)s & 3) == 0) {
    const word_t * sw = (const word_t *)s;
    while (n >= 16) {
      uint32_t a = sw[0], b = sw[1], c = sw[2], e = sw[3];
      dw[0] = a; dw[1] = b; dw[2] = c; dw[3] = e;
      dw += 4; sw += 4; n -= 16;
    }
    while (n >= 4) {
      *dw++ = *sw++;
      n -= 4;
    }
    s = (const unsigned char *)sw;
  } else {
    // Source non alignée : lectures non alignées, écritures alignées
    const unaligned_word_t * sw = (const unaligned_word_t *)s;
    while (n >= 16) {
      uint32_t a = sw[0], b = sw[1], c = sw[2], e = sw[3];
      dw[0] = a; dw[1] = b; dw[2] = c; dw[3] = e;
      dw += 4; sw += 4; n -= 16;
    }
    while (n >= 4) {
      *dw++ = *sw++;
      n -= 4;
    }
    s = (const unsigned char *)sw;
  }
  d = (unsigned char *)dw;
  while (n--) {
    *d++ = *s++;
  }
}

// Work around https://gcc.gnu.org/bugzilla/show_bug.cgi?id=51205
void * memcpy(void * dst, const void * src, size_t n) __attribute__((externally_visible));

void * __attribute__((noinline, optimize("no-tree-loop-distribute-patterns")))
memcpy(void * dst, const void * src, size_t n) {
  unsigned char * d = (unsigned char *)dst;
  const unsigned char * s = (const unsigned char *)src;
  /* Petite copie, ou chevauchement avec dst après src (dst - src < n) :
   * exactement l'ancienne copie octet par octet */
  if (n < 16 || (d > s && (size_t)(d - s) < n)) {
    while (n--) {
      *d++ = *s++;
    }
    return dst;
  }
  copy_words(d, s, n);
  return dst;
}
