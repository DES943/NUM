/* Le memcpy de liba (liba/src/memcpy.c) donne exactement le même résultat
 * que l'ancienne copie octet par octet : toutes tailles de 0 à 300, tous
 * décalages d'alignement, zones séparées et zones qui se chevauchent dans
 * les deux sens. Compilé sur le Mac par run.sh (memcpy renommé). */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void * num_memcpy(void * dst, const void * src, size_t n);

static void old_copy(unsigned char * d, const unsigned char * s, size_t n) {
  while (n--) {
    *d++ = *s++;
  }
}

int main(void) {
  static unsigned char a[1024], b[1024];
  unsigned long cases = 0;
  srand(1);
  for (size_t n = 0; n <= 300; n++) {
    for (int ds = 0; ds < 8; ds++) {
      for (int ss = 0; ss < 8; ss++) {
        // Zones séparées
        for (int i = 0; i < 1024; i++) {
          a[i] = b[i] = (unsigned char)rand();
        }
        old_copy(a + 300 + ds, a + ss, n);
        num_memcpy(b + 300 + ds, b + ss, n);
        if (memcmp(a, b, sizeof(a)) != 0) {
          printf("écart : n=%zu dst+%d src+%d\n", n, ds, ss);
          return 1;
        }
        cases++;
        // Chevauchements : dst avant ou après src, écart de -20 à 20
        for (int gap = -20; gap <= 20; gap++) {
          for (int i = 0; i < 1024; i++) {
            a[i] = b[i] = (unsigned char)rand();
          }
          size_t src = 400 + ss, dst = (size_t)((long)src + gap + ds);
          old_copy(a + dst, a + src, n);
          num_memcpy(b + dst, b + src, n);
          if (memcmp(a, b, sizeof(a)) != 0) {
            printf("écart : n=%zu chevauchement %d\n", n, gap + ds);
            return 1;
          }
          cases++;
        }
      }
    }
  }
  printf("memcpy identique à l'ancienne copie : %lu cas\n", cases);
  return 0;
}
