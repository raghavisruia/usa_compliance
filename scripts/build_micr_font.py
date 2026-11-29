"""Build the MICR font of the check print from the stored GnuMICR source (SRC-BNK-18, DEC-212).

Usage: uv run --no-project --with fonttools --with pyyaml python -I scripts/build_micr_font.py

GnuMICR (GPL version 2 or any later version) is a PostScript Type 1 font; its author trusts the Type
1 outlines (README: "use the postscript font"), and the OTF of the repository has a CFF encoding
that fontTools cannot read back. So this script draws each glyph of GnuMICR.pfa into a new OpenType
(CFF) font with the same outlines and the same widths (751 units: 1/8 inch at a font size of
0.125/0.751 inch). It maps the digits, the space and the four E-13B symbols: the letters A (transit),
B (amount), C (on-us) and D (dash) of GnuMICR, and the Unicode code points U+2446 to U+2449 that the
app writes. The vertical metrics are ascent 1000, descent 0 and no line gap: with `line-height: 1em`
the baseline of the line is the bottom of its box, so the CSS `bottom` of the line is the distance
of the characters from the bottom edge. The font, its source and its licence go to
usa_compliance/public/fonts/micr/.
"""

import os
import shutil
import sys

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.t1Lib import T1Font

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from maintenance_paths import region_dir

SOURCE = os.path.join(region_dir(), "sources", "SRC-BNK-18")
OUT = os.path.join(os.path.dirname(HERE), "usa_compliance", "public", "fonts", "micr")
FONT = "GnuMICR-E13B.otf"
FAMILY = "GnuMICR E13B"
DIGITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
SYMBOLS = {"A": 0x2446, "B": 0x2447, "C": 0x2448, "D": 0x2449}


def main():
	t1 = T1Font(os.path.join(SOURCE, "gnumicr-GnuMICR.pfa"))
	glyphs = t1.getGlyphSet()
	order = [".notdef", "space", *DIGITS, *SYMBOLS]
	cmap = {0x20: "space", **{0x30 + i: name for i, name in enumerate(DIGITS)}}
	for letter, code in SYMBOLS.items():
		cmap[ord(letter)] = letter
		cmap[code] = letter
	charstrings, metrics = {}, {}
	for name in order:
		glyph = glyphs[name]
		recording = RecordingPen()
		glyph.draw(recording)  # running the Type 1 charstring sets its width
		pen = T2CharStringPen(glyph.width, glyphs)
		recording.replay(pen)
		charstrings[name] = pen.getCharString()
		metrics[name] = (glyph.width, 0)
	builder = FontBuilder(1000, isTTF=False)
	builder.setupGlyphOrder(order)
	builder.setupCharacterMap(cmap)
	builder.setupCFF(FAMILY.replace(" ", ""), {"FullName": FAMILY}, charstrings, {})
	builder.setupHorizontalMetrics(metrics)
	builder.setupHorizontalHeader(ascent=1000, descent=0)
	builder.setupNameTable(
		{
			"familyName": FAMILY,
			"styleName": "Regular",
			"copyright": "Copyright (c) 2000-2003, Eric Sandeen. GNU GPL version 2 or any later version.",
			"description": "GnuMICR with the Unicode E-13B symbols U+2446 to U+2449 added (usa_compliance)",
		}
	)
	builder.setupOS2(sTypoAscender=1000, sTypoDescender=0, sTypoLineGap=0, usWinAscent=1000, usWinDescent=0)
	builder.setupPost()
	os.makedirs(OUT, exist_ok=True)
	builder.save(os.path.join(OUT, FONT))
	for name in ("gnumicr-GnuMICR.raw", "gnumicr-COPYING", "gnumicr-README"):
		shutil.copyfile(os.path.join(SOURCE, name), os.path.join(OUT, name.replace("gnumicr-", "")))
	print(os.path.join(OUT, FONT))


if __name__ == "__main__":
	main()
