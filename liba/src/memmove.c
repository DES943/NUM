#include <string.h>

void * memmove(void * dst, const void * src, size_t n) {
  char * destination = (char *)dst;
  char * source = (char *)src;

  if (source < destination && destination < source + n) {
    /* Copy backwards to avoid overwrites */
    source += n;
    destination += n;
    while (n--) {
      *--destination = *--source;
    }
    return dst;
  }
  /* NUM : vers l'avant (dst avant src, ou zones disjointes), memcpy copie
   * par mots et reste juste quand dst précède src (voir memcpy.c). Avant :
   * octet par octet, le décodeur NUM Link (Decoder::drop) y passait 15 % de
   * la réception d'une vidéo. */
  return memcpy(dst, src, n);
}
