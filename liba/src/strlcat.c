#include <string.h>

size_t strlcat(char * dst, const char * src, size_t dstSize) {
  const size_t srcLen = strlen(src);
  size_t dstLen = 0;
  while (dstLen < dstSize && dst[dstLen] != 0) {
    dstLen++;
  }
  if (dstLen >= dstSize) {
    return dstSize+srcLen;
  }
  const size_t available = dstSize - dstLen - 1;
  const size_t copyLength = srcLen < available ? srcLen : available;
  memcpy(dst + dstLen, src, copyLength);
  dst[dstLen + copyLength] = 0;
  return dstLen+srcLen;
}
