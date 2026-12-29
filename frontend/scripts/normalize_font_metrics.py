"""Normalize the web display fonts: center capitals in their line box, and bake in any slant.

The bundled Helvetica Neue condensed faces ship with uneven ascent/descent, so uppercase text renders
high inside plates, badges and the command art unless every call site nudges it. Rewriting the
metrics once at the font level fixes every use in every browser: the line box becomes symmetric
around the cap height (half the leftover space above the caps, half below the baseline).

The heavy oblique ships as upright outlines slanted by a skew in the CFF FontMatrix. Firefox rejects
fonts with a skewed matrix and falls back to the system sans, so the slant is applied to the
outlines themselves and the matrix is reset. Other browsers render it the same either way.

Idempotent; rerun after adding or replacing a display font:

    uv run --with fonttools python frontend/scripts/normalize_font_metrics.py
"""
import math
from pathlib import Path

from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

FONTS_DIR = Path(__file__).resolve().parent.parent / "src" / "assets" / "fonts"
FONTS = [
    "HelveticaNeueBoldCondensed.ttf",
    "HelveticaNeueExtraBlackCondensed.otf",
    "HelveticaNeueCondensedHeavyOblique.otf",
]

# Total line box, in em. Roomy enough for accents and descenders; with `leading-none` the browser
# trims the excess evenly from both sides, which keeps the caps centered.
LINE_BOX_EM = 1.2
USE_TYPO_METRICS = 1 << 7  # only defined for OS/2 v4+; unneeded when all three metric sets match


class FontMetricsNormalizer:
    def __init__(self, path: Path):
        self.path = path
        self.font = TTFont(path)
        self.units_per_em = self.font["head"].unitsPerEm

    def cap_height(self) -> int:
        glyph_set = self.font.getGlyphSet()
        pen = BoundsPen(glyph_set)
        glyph_set[self.font.getBestCmap()[ord("H")]].draw(pen)
        return round(pen.bounds[3])

    def bake_slant(self) -> None:
        top_dict = self.font["CFF "].cff.topDictIndex[0]
        matrix = top_dict.FontMatrix
        skew = matrix[2] * self.units_per_em
        if not skew:
            return

        glyph_set = self.font.getGlyphSet()
        private = top_dict.Private
        slanted, bounds = {}, []
        for name in self.font.getGlyphOrder():
            width = self.font["hmtx"][name][0]
            # A charstring stores its width relative to nominalWidthX, or omits it when it's the default.
            pen = T2CharStringPen(None if width == private.defaultWidthX else width - private.nominalWidthX, None)
            glyph_set[name].draw(TransformPen(pen, (1, 0, skew, 1, 0, 0)))
            slanted[name] = pen.getCharString(private, top_dict.GlobalSubrs)
        for name, char_string in slanted.items():
            top_dict.CharStrings[name] = char_string
        top_dict.FontMatrix = [matrix[0], 0, 0, matrix[3], 0, 0]

        for name in self.font.getGlyphOrder():
            pen = BoundsPen(None)
            top_dict.CharStrings[name].draw(pen)
            width = self.font["hmtx"][name][0]
            self.font["hmtx"][name] = (width, round(pen.bounds[0]) if pen.bounds else 0)
            if pen.bounds:
                bounds.append(pen.bounds)
        x_min, y_min = (math.floor(min(b[i] for b in bounds)) for i in (0, 1))
        x_max, y_max = (math.ceil(max(b[i] for b in bounds)) for i in (2, 3))
        top_dict.FontBBox = [x_min, y_min, x_max, y_max]  # head and hhea extents follow from this on save

    def normalize(self) -> None:
        self.bake_slant()
        cap = self.cap_height()
        line_box = round(LINE_BOX_EM * self.units_per_em)
        descent = (line_box - cap) // 2
        ascent = line_box - descent

        hhea, os2 = self.font["hhea"], self.font["OS/2"]
        hhea.ascent, hhea.descent, hhea.lineGap = ascent, -descent, 0
        os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap = ascent, -descent, 0
        # hhea, typo and win metrics are set identically, so every platform lays out the same box.
        os2.usWinAscent, os2.usWinDescent = ascent, descent
        if os2.version >= 4:
            os2.fsSelection |= USE_TYPO_METRICS
        else:
            os2.fsSelection &= ~USE_TYPO_METRICS

        self.font.save(self.path)
        print(f"{self.path.name}: cap {cap}, ascent {ascent}, descent {descent} (upm {self.units_per_em})")


if __name__ == "__main__":
    for name in FONTS:
        FontMetricsNormalizer(FONTS_DIR / name).normalize()
