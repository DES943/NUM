#!/bin/sh
# Installe, sans sudo, les deux outils qui reproduisent le bootloader publié
# par la CI d'Upsilon (Ubuntu 24.04), dans ~/opt. La chaîne ARM utilisée pour
# NUM (celle du PATH) n'est pas touchée.
#
#   ./tools/bootloader-num/preparer-chaine.sh
#
#   - Arm GNU Toolchain 13.2.Rel1 (arm-none-eabi-gcc 13.2.1), binaire d'Arm
#     pour macOS arm64 : même code produit que le gcc-arm-none-eabi d'Ubuntu ;
#   - FreeType 2.13.2, compilé ici : c'est lui qui dessine les polices du
#     bootloader (kandinsky/fonts/rasterizer), et une autre version donne
#     d'autres glyphes, donc un binaire différent (724 octets avec la 2.15).
#
# Les archives sont contrôlées par leur empreinte SHA-256 avant d'être
# ouvertes. construire.sh refuse de construire avec d'autres versions.

set -eu

OPT="$HOME/opt"
CHAINE_URL=https://developer.arm.com/-/media/Files/downloads/gnu/13.2.rel1/binrel/arm-gnu-toolchain-13.2.rel1-darwin-arm64-arm-none-eabi.tar.xz
CHAINE_SHA=39c44f8af42695b7b871df42e346c09fee670ea8dfc11f17083e296ea2b0d279
CHAINE_DIR="$OPT/arm-gnu-toolchain-13.2.Rel1-darwin-arm64-arm-none-eabi"
FREETYPE_URL=https://download.savannah.gnu.org/releases/freetype/freetype-2.13.2.tar.xz
FREETYPE_SHA=12991c4e55c506dd7f9b765933e62fd2be2e06d421505d7950a132e4f1bb484d
FREETYPE_DIR="$OPT/freetype-2.13.2"

[ "$(uname -s)-$(uname -m)" = Darwin-arm64 ] || { echo "Prévu pour macOS arm64 (ailleurs : même versions, à installer à la main)." >&2; exit 1; }

telecharger() {     # telecharger URL SHA FICHIER
    mkdir -p "$(dirname "$3")"
    [ -f "$3" ] || curl -fsSL -A curl -o "$3" "$1"
    [ "$(shasum -a 256 "$3" | cut -d' ' -f1)" = "$2" ] || { echo "Empreinte inattendue : $3 (le supprimer et relancer)" >&2; exit 1; }
}

if [ ! -x "$CHAINE_DIR/bin/arm-none-eabi-gcc" ]; then
    echo "==> Arm GNU Toolchain 13.2.Rel1"
    telecharger "$CHAINE_URL" "$CHAINE_SHA" "$OPT/telechargements/arm-13.2/toolchain.tar.xz"
    tar -xJf "$OPT/telechargements/arm-13.2/toolchain.tar.xz" -C "$OPT"
fi
if [ ! -f "$FREETYPE_DIR/lib/pkgconfig/freetype2.pc" ]; then
    echo "==> FreeType 2.13.2"
    telecharger "$FREETYPE_URL" "$FREETYPE_SHA" "$OPT/telechargements/freetype-2.13.2/a.tar.xz"
    mkdir -p "$OPT/src"
    rm -rf "$OPT/src/freetype-2.13.2"
    tar -xJf "$OPT/telechargements/freetype-2.13.2/a.tar.xz" -C "$OPT/src"
    (cd "$OPT/src/freetype-2.13.2" \
        && ./configure --prefix="$FREETYPE_DIR" --enable-static --disable-shared \
               --without-harfbuzz --without-brotli --without-png --without-bzip2 --without-zlib >/dev/null \
        && make -j"$(getconf _NPROCESSORS_ONLN)" >/dev/null && make install >/dev/null)
fi
"$CHAINE_DIR/bin/arm-none-eabi-gcc" --version | head -1
echo "FreeType $(PKG_CONFIG_PATH="$FREETYPE_DIR/lib/pkgconfig" pkg-config freetype2 --modversion) (26.1.20 = 2.13.2)"
echo "Prêt : ./tools/bootloader-num/construire.sh"
