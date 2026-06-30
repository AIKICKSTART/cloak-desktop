"""Pre-tokenization Unicode sanitizer — defense against Unicode smuggling attacks.

This module MUST run before any regex or NER-based PII detection. Without it,
zero-width characters, homoglyphs, and bidirectional overrides completely
bypass the redaction pipeline.

Attack vectors defended:
  - Zero-Width Characters (ZWC): U+200B..U+200F, U+FEFF, U+2060, etc.
  - Bidirectional overrides: U+202A..U+202E, U+2066..U+2069
  - Cyrillic/Greek homoglyphs: 'а' (U+0430) vs 'a' (U+0061)
  - Invisible separators: U+00AD, U+034F
  - Combined insertion: "J\\u200Bohn" defeating regex for "John"
  - Combining marks: "J\\u0301ohn" shattering regex for "John"
  - Case variations: "JOHN SMITH" vs "John Smith" (via detection_text casefold)

Strategy: NFKC normalization + ZWC stripping + homoglyph substitution,
with a position offset map to preserve PIIVault offset integrity.
Additionally builds a detection_text (NFKD + strip marks + casefold)
for adversarial-resistant pattern matching.
"""

from __future__ import annotations

import logging
import unicodedata
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# Maximum consecutive combining marks (Mn/Mc) allowed per base character.
# Excess marks are stripped to defend against BPE shattering via mark overflow.
MAX_COMBINING_MARKS = 2

# Control characters (Cc) that are allowed through the allowlist filter.
_ALLOWED_CONTROL_CHARS = frozenset(['\t', '\n', '\r'])

# Unicode general categories allowed through the sanitizer.
# Everything NOT in this set (and not in _ALLOWED_CONTROL_CHARS) is stripped.
_ALLOWED_CATEGORIES = frozenset([
    'Lu', 'Ll', 'Lt', 'Lo', 'Lm',        # Letters
    'Nd',                                   # Decimal digits
    'Zs',                                   # Space separator
    'Pc', 'Pd', 'Ps', 'Pe', 'Pi', 'Pf', 'Po',  # Punctuation
    'Sc', 'Sm', 'Sk',                       # Currency, math, modifier symbols
    'So',                                   # Other symbols (copyright, TM, etc.)
    'Mn', 'Mc',                             # Combining marks (capped separately)
])

# Zero-width and invisible characters to strip entirely.
_INVISIBLE_CHARS: set[int] = {
    0x200B,  # ZERO WIDTH SPACE
    0x200C,  # ZERO WIDTH NON-JOINER
    0x200D,  # ZERO WIDTH JOINER
    0x200E,  # LEFT-TO-RIGHT MARK
    0x200F,  # RIGHT-TO-LEFT MARK
    0xFEFF,  # ZERO WIDTH NO-BREAK SPACE (BOM)
    0x2060,  # WORD JOINER
    0x2061,  # FUNCTION APPLICATION
    0x2062,  # INVISIBLE TIMES
    0x2063,  # INVISIBLE SEPARATOR
    0x2064,  # INVISIBLE PLUS
    0x00AD,  # SOFT HYPHEN
    0x034F,  # COMBINING GRAPHEME JOINER
    0x061C,  # ARABIC LETTER MARK
    0x180E,  # MONGOLIAN VOWEL SEPARATOR
    # Blank/filler characters that render as space but are NOT matched by \s
    0x2800,  # BRAILLE PATTERN BLANK
    0x115F,  # HANGUL CHOSEONG FILLER
    0x1160,  # HANGUL JUNGSEONG FILLER
    0x3164,  # HANGUL FILLER
    0xFFA0,  # HALFWIDTH HANGUL FILLER
    0xFFFC,  # OBJECT REPLACEMENT CHARACTER
}

# Bidirectional override characters — always strip.
_BIDI_OVERRIDES: set[int] = {
    0x202A,  # LEFT-TO-RIGHT EMBEDDING
    0x202B,  # RIGHT-TO-LEFT EMBEDDING
    0x202C,  # POP DIRECTIONAL FORMATTING
    0x202D,  # LEFT-TO-RIGHT OVERRIDE
    0x202E,  # RIGHT-TO-LEFT OVERRIDE
    0x2066,  # LEFT-TO-RIGHT ISOLATE
    0x2067,  # RIGHT-TO-LEFT ISOLATE
    0x2068,  # FIRST STRONG ISOLATE
    0x2069,  # POP DIRECTIONAL ISOLATE
}

# Variation selectors (VS1-VS16 and VS17-VS256) — alter glyph rendering without visible effect
_VARIATION_SELECTORS: set[int] = set(range(0xFE00, 0xFE10)) | set(range(0xE0100, 0xE01F0))

# Interlinear annotation anchors
_INTERLINEAR: set[int] = {0xFFF9, 0xFFFA, 0xFFFB}

# Tag characters (U+E0001 through U+E007F) — language tag sequences
_TAG_CHARS: set[int] = set(range(0xE0001, 0xE0080))

_ALL_STRIP_CHARS = (
    _INVISIBLE_CHARS | _BIDI_OVERRIDES | _VARIATION_SELECTORS
    | _INTERLINEAR | _TAG_CHARS
)

# Homoglyph substitution table: confusable -> ASCII equivalent.
# Covers the most common Cyrillic/Greek/fullwidth confusables used in attacks.
# Extended at module load with confusable-homoglyphs library if available.
_HOMOGLYPH_MAP: dict[str, str] = {
    "\u0430": "a",  # Cyrillic а
    "\u0435": "e",  # Cyrillic е
    "\u043E": "o",  # Cyrillic о
    "\u0440": "p",  # Cyrillic р
    "\u0441": "c",  # Cyrillic с
    "\u0443": "y",  # Cyrillic у (visual match)
    "\u0445": "x",  # Cyrillic х
    "\u0456": "i",  # Cyrillic і
    "\u0455": "s",  # Cyrillic ѕ
    "\u0458": "j",  # Cyrillic ј
    "\u04BB": "h",  # Cyrillic һ
    "\u0410": "A",  # Cyrillic А
    "\u0412": "B",  # Cyrillic В
    "\u0415": "E",  # Cyrillic Е
    "\u041A": "K",  # Cyrillic К
    "\u041C": "M",  # Cyrillic М
    "\u041D": "H",  # Cyrillic Н
    "\u041E": "O",  # Cyrillic О
    "\u0420": "P",  # Cyrillic Р
    "\u0421": "C",  # Cyrillic С
    "\u0422": "T",  # Cyrillic Т
    "\u0425": "X",  # Cyrillic Х
    "\u0405": "S",  # Cyrillic Ѕ
    "\u0406": "I",  # Cyrillic І
    "\u0408": "J",  # Cyrillic Ј
    # Greek confusables
    "\u03B1": "a",  # Greek α
    "\u03B5": "e",  # Greek ε
    "\u03BF": "o",  # Greek ο
    "\u03C1": "p",  # Greek ρ (visual match)
    "\u0391": "A",  # Greek Α
    "\u0392": "B",  # Greek Β
    "\u0395": "E",  # Greek Ε
    "\u0397": "H",  # Greek Η
    "\u0399": "I",  # Greek Ι
    "\u039A": "K",  # Greek Κ
    "\u039C": "M",  # Greek Μ
    "\u039D": "N",  # Greek Ν
    "\u039F": "O",  # Greek Ο
    "\u03A1": "P",  # Greek Ρ
    "\u03A4": "T",  # Greek Τ
    "\u03A7": "X",  # Greek Χ
    "\u03A5": "Y",  # Greek Υ
    "\u0396": "Z",  # Greek Ζ
    # Additional critical confusables (IPA, fullwidth, mathematical)
    "\u0261": "g",  # IPA ɡ → g
    "\u026A": "i",  # IPA ɪ → i
    "\u0270": "m",  # IPA ɰ → m (visual)
    "\u0280": "r",  # IPA ʀ → r (visual)
    "\u029C": "h",  # IPA ʜ → h (visual)
    "\u1D00": "a",  # Small Capital A
    "\u1D04": "c",  # Small Capital C
    "\u1D07": "e",  # Small Capital E
    "\u1D0F": "o",  # Small Capital O
    "\u1D18": "p",  # Small Capital P
    "\u1D1B": "t",  # Small Capital T
    "\u1D1C": "u",  # Small Capital U
    "\u2202": "d",  # Partial differential ∂ → d (visual)
    "\u0432": "b",  # Cyrillic в → b (visual in some fonts)
    "\u043D": "h",  # Cyrillic н → h (visual)
    "\u0442": "t",  # Cyrillic т → t (visual in some fonts)
    "\u043C": "m",  # Cyrillic м → m
    "\u043A": "k",  # Cyrillic к → k
    "\u043F": "n",  # Cyrillic п → n (visual)
    "\u0433": "r",  # Cyrillic г → r (visual in italic)
    "\u0434": "d",  # Cyrillic д → d (visual in some fonts)
    "\u0444": "f",  # Cyrillic ф → f (visual)
    "\u0436": "w",  # Cyrillic ж → w (visual)
}

# Extend _HOMOGLYPH_MAP with confusable-homoglyphs library if available.
# This adds 6,000+ Unicode confusable mappings from the official confusables.txt.
try:
    from confusable_homoglyphs import confusables as _ch_confusables

    def _build_extended_homoglyph_map() -> None:
        """Load confusables that map non-Latin to Latin script."""
        _latin_ranges = set(range(0x0000, 0x0250))  # Basic Latin + Latin Extended
        added = 0
        # Only add mappings for chars NOT already in the manual map
        # and NOT already Latin (Latin chars like Å, é are legitimate, not attacks)
        for cp in range(0x0250, 0x10000):  # Skip ASCII + Latin Extended
            ch = chr(cp)
            if ch in _HOMOGLYPH_MAP:
                continue
            try:
                greedy = _ch_confusables.is_confusable(ch, greedy=True)
            except Exception:
                continue
            if not greedy:
                continue
            for entry in greedy:
                for hom in entry.get("homoglyphs", []):
                    target = hom.get("c", "")
                    if len(target) == 1 and ord(target) in _latin_ranges:
                        # Only add if target is NFKC-stable (won't decompose)
                        if unicodedata.normalize("NFKC", target) == target:
                            _HOMOGLYPH_MAP[ch] = target
                            added += 1
                            break
                if ch in _HOMOGLYPH_MAP:
                    break
        if added > 0:
            logger.info("Extended homoglyph map with %d confusable entries (total: %d)",
                        added, len(_HOMOGLYPH_MAP))

    _build_extended_homoglyph_map()
except ImportError:
    logger.info("confusable-homoglyphs not installed; using manual map (%d entries)",
                len(_HOMOGLYPH_MAP))


@dataclass
class SanitizationResult:
    """Result of Unicode sanitization with offset mapping."""

    sanitized_text: str
    original_text: str
    chars_stripped: int
    homoglyphs_replaced: int
    offset_map: list[int] = field(default_factory=list)
    """Maps each position in sanitized_text to the corresponding position
    in original_text. offset_map[sanitized_pos] = original_pos."""
    detection_text: str = ""
    """Aggressively normalized copy for pattern matching only:
    NFKD → strip combining marks → casefold. Used by L1 regex + L1.5 gazetteer."""
    detection_offset_map: list[int] = field(default_factory=list)
    """Maps each position in detection_text to the corresponding position
    in sanitized_text. detection_offset_map[detection_pos] = sanitized_pos."""


def _build_detection_text(sanitized: str) -> tuple[str, list[int]]:
    """Build an aggressively normalized copy for adversarial-resistant pattern matching.

    Pipeline:
        1. NFKD decomposition (separates base chars from combining marks)
        2. Strip ALL combining marks (Mn, Mc, Me) — defeats combining mark attacks
        3. casefold (aggressive Unicode-aware lowercasing) — defeats case variation

    Returns:
        (detection_text, offset_map) where offset_map[det_pos] = sanitized_pos
    """
    # Step 1: NFKD decompose — this separates accents/marks from base characters
    # Track offsets: each sanitized char may decompose into multiple NFKD chars
    nfkd_chars: list[str] = []
    nfkd_to_sanitized: list[int] = []
    for i, ch in enumerate(sanitized):
        decomposed = unicodedata.normalize("NFKD", ch)
        for dc in decomposed:
            nfkd_chars.append(dc)
            nfkd_to_sanitized.append(i)

    # Step 2: Strip ALL combining marks (Mn=nonspacing, Mc=spacing combining, Me=enclosing)
    stripped_chars: list[str] = []
    stripped_offsets: list[int] = []
    for j, ch in enumerate(nfkd_chars):
        cat = unicodedata.category(ch)
        if cat in ('Mn', 'Mc', 'Me'):
            continue  # Drop combining marks entirely
        stripped_chars.append(ch)
        stripped_offsets.append(nfkd_to_sanitized[j])

    # Step 3: casefold (Unicode-aware aggressive lowercasing)
    # casefold can expand chars (e.g., 'ß' → 'ss'), so track offsets
    detection_chars: list[str] = []
    detection_offsets: list[int] = []
    for k, ch in enumerate(stripped_chars):
        folded = ch.casefold()
        for fc in folded:
            detection_chars.append(fc)
            detection_offsets.append(stripped_offsets[k])

    return "".join(detection_chars), detection_offsets


class PreTokenizationSanitizer:
    """Unicode normalization and attack surface reduction.

    MUST be called before Layer 1 regex detection. Produces an offset map
    so that entity positions in the sanitized text can be mapped back to
    positions in the original text for vault storage.
    """

    def sanitize(self, text: str) -> SanitizationResult:
        """Sanitize text by normalizing Unicode and stripping attack chars.

        Pipeline:
          1. NFKC normalization (fullwidth -> ASCII, compatibility decomposition)
          2. Zero-width character stripping (with offset tracking + word boundary insertion)
          3. Homoglyph substitution (Cyrillic/Greek -> Latin)
          4. Bidirectional override removal
          5. Build detection_text (NFKD → strip combining marks → casefold)

        Returns:
            SanitizationResult with sanitized text, detection_text, and offset maps.
        """
        chars_stripped = 0
        homoglyphs_replaced = 0

        # Steps 1-4: Build the NFKC-normalized character sequence and an exact
        # original-offset map in a single pass, normalizing each source
        # codepoint individually.
        #
        # Normalizing per-character is equivalent to whole-string NFKC for
        # non-combining characters (the vast majority of real content).  The
        # previous approach normalized the whole string first and then used
        # linear interpolation to rebuild the offset map, which was imprecise
        # whenever ligatures or fullwidth characters expanded to multiple
        # codepoints (e.g. "ﬁ" U+FB01 → "fi", "Ａ" U+FF21 → "A").
        # Per-character normalization gives vault-exact positions with no
        # approximation.
        normalized_chars: list[str] = []
        norm_to_orig: list[int] = []
        for i, ch in enumerate(text):
            # Homoglyph substitution BEFORE NFKC: prevents NFKC from
            # decomposing compatibility characters (e.g. U+00B4 → space +
            # combining accent) before the homoglyph map can replace them.
            if ch in _HOMOGLYPH_MAP:
                ch = _HOMOGLYPH_MAP[ch]
                homoglyphs_replaced += 1
            for nc in unicodedata.normalize("NFKC", ch):
                normalized_chars.append(nc)
                norm_to_orig.append(i)

        # --- Phase 1: Denylist strip + allowlist filter ---
        # With word-boundary insertion: when a ZWC sits between a lowercase
        # letter and an uppercase letter (e.g., "n\u200CS"), insert a space
        # to restore hidden word boundaries like "John[ZWC]Smith" → "John Smith".
        phase1_chars: list[str] = []
        phase1_offsets: list[int] = []

        prev_char: str | None = None
        for j, ch in enumerate(normalized_chars):
            cp = ord(ch)

            # Existing denylist — strip known-bad invisible/bidi chars
            if cp in _ALL_STRIP_CHARS:
                chars_stripped += 1
                # Word-boundary insertion: if stripping a ZWC between
                # lowercase→uppercase, insert a space to preserve word boundary
                if (
                    prev_char is not None
                    and prev_char.islower()
                    and j + 1 < len(normalized_chars)
                    and normalized_chars[j + 1].isupper()
                ):
                    phase1_chars.append(' ')
                    phase1_offsets.append(norm_to_orig[j])
                continue

            # Unicode category allowlist
            cat = unicodedata.category(ch)
            if cat == 'Cc':
                # Control chars: only allow tab, newline, carriage return
                if ch not in _ALLOWED_CONTROL_CHARS:
                    chars_stripped += 1
                    continue
            elif cat not in _ALLOWED_CATEGORIES:
                # Strip unassigned (Cn), private use (Co), surrogates (Cs),
                # format chars (Cf), line/paragraph separators (Zl, Zp), etc.
                chars_stripped += 1
                continue

            phase1_chars.append(ch)
            phase1_offsets.append(norm_to_orig[j])
            prev_char = ch

        # --- Phase 2: Combining mark cap (MAX_COMBINING_MARKS per base) ---
        phase2_chars: list[str] = []
        phase2_offsets: list[int] = []
        combining_count = 0

        for k, ch in enumerate(phase1_chars):
            cat = unicodedata.category(ch)
            if cat in ('Mn', 'Mc'):
                combining_count += 1
                if combining_count > MAX_COMBINING_MARKS:
                    chars_stripped += 1
                    continue
            else:
                combining_count = 0

            phase2_chars.append(ch)
            phase2_offsets.append(phase1_offsets[k])

        # --- Phase 3: Homoglyph substitution ---
        result_chars: list[str] = []
        offset_map: list[int] = []

        for k, ch in enumerate(phase2_chars):
            if ch in _HOMOGLYPH_MAP:
                result_chars.append(_HOMOGLYPH_MAP[ch])
                homoglyphs_replaced += 1
            else:
                result_chars.append(ch)
            offset_map.append(phase2_offsets[k])

        sanitized = "".join(result_chars)

        if chars_stripped > 0 or homoglyphs_replaced > 0:
            logger.warning(
                "Unicode sanitization: stripped %d invisible chars, "
                "replaced %d homoglyphs (input=%d chars, output=%d chars)",
                chars_stripped, homoglyphs_replaced, len(text), len(sanitized),
            )

        # --- Phase 4: Build detection_text ---
        detection_text, detection_offset_map = _build_detection_text(sanitized)

        return SanitizationResult(
            sanitized_text=sanitized,
            original_text=text,
            chars_stripped=chars_stripped,
            homoglyphs_replaced=homoglyphs_replaced,
            offset_map=offset_map,
            detection_text=detection_text,
            detection_offset_map=detection_offset_map,
        )

    def map_positions(
        self, start: int, end: int, offset_map: list[int]
    ) -> tuple[int, int]:
        """Map sanitized-text positions back to original-text positions.

        Args:
            start: Start position in sanitized text.
            end: End position in sanitized text.
            offset_map: The offset_map from SanitizationResult.

        Returns:
            (original_start, original_end) tuple.
        """
        if not offset_map:
            return start, end

        orig_start = offset_map[start] if start < len(offset_map) else start
        # end is exclusive, so map end-1 and add 1
        orig_end = (offset_map[end - 1] + 1) if end > 0 and (end - 1) < len(offset_map) else end

        return orig_start, orig_end
