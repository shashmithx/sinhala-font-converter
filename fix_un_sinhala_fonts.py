#!/usr/bin/env python3
"""
fix_un_sinhala_fonts.py

Batch-inspect, convert, repair, verify, and rename Sinhala fonts:
1. Legacy ASCII-encoded Sinhala fonts (FM-*, DL-*, ISI-*, etc. -> UNI-*.ttf / UNI-*.otf):
   Remaps legacy ASCII/Win-1252 cmaps to Unicode Sinhala (U+0D80-U+0DFF),
   synthesizes missing compound vowel ccmp decompositions, builds full OpenType
   GSUB (ccmp, rphf, vatu, akhn, abvs, blws) and GDEF tables, and renames to UNI-*.
2. Legacy Sinhala Unicode fonts (UN-*.ttf / UN-*.otf -> UNI-*.ttf / UNI-*.otf):
   Repairs the common "රු / රූ" (and "ක්‍රු / ක්‍රූ") OpenType shaping and table
   issues found in Fontographer-era UN-* fonts.

Requires:
    pip install fonttools

Usage:
    python fix_un_sinhala_fonts.py <input_file_or_dir> [-o fixed_uni]
    python fix_un_sinhala_fonts.py ./un_fonts -o ./fixed_uni --dry-run
    python fix_un_sinhala_fonts.py UN-Abhaya-6-110-kern.ttf -o ./fixed_uni
    python fix_un_sinhala_fonts.py ./un_fonts -o ./fixed_uni --gdef-mode base
"""

from __future__ import annotations

import argparse
import copy
import json
import logging
import re
import shutil
import struct
import subprocess
import sys
import warnings
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

try:
    from fontTools.ttLib import TTFont, newTable
    from fontTools.ttLib.tables import otTables
except ImportError:
    sys.exit("Error: fontTools is required. Install it with: pip install fonttools")


# Suppress harmless Fontographer metadata warnings (e.g., timestamp range)
logging.getLogger("fontTools").setLevel(logging.ERROR)
warnings.filterwarnings("ignore", module="fontTools")

# Unicode Sinhala code points
CP_RA = 0x0DBB
CP_AL = 0x0DCA
CP_AE = 0x0DD0
CP_AEE = 0x0DD1
CP_I = 0x0DD2
CP_II = 0x0DD3
CP_U = 0x0DD4
CP_UU = 0x0DD6
CP_EE_FLAG = 0x0DDA
CP_ZWJ = 0x200D

# Combining mark code points that are non-spacing in Sinhala UN-* fonts
MARK_CODEPOINTS = {
    CP_AL,
    CP_I,
    CP_II,
    CP_U,
    CP_UU,
    CP_EE_FLAG,
}

# OS/2 ulUnicodeRange3 bit for Sinhala (bit 73 -> 73 - 64 = 9 -> 0x0200)
SINHALA_UNICODE_RANGE3_BIT = 1 << 9

FONT_EXTENSIONS = {".ttf", ".otf"}
UN_PREFIX_RE = re.compile(r"^(?:un|fm|dl|isi)[-_ ]", re.IGNORECASE)
LEGACY_COMPACT_PREFIX_RE = re.compile(r"^(?:fm|dl|isi)(?=[A-Z])")
UN_TOKEN_RE = re.compile(r"\b(?:un|fm|dl|isi)-", re.IGNORECASE)
INVALID_PS_CHARS_RE = re.compile(r"[^A-Za-z0-9._-]+")
SPECIAL_NON_BASE_GLYPHS = {".notdef", "NULL", "nonmarkingreturn", ".null", "CR"}
DEFAULT_TEST_TEXT = "රු රූ රැ රෑ ක්‍රු ක්‍රූ ප්‍රු ග්‍රු"

# Canonical Sinhala glyph role -> Unicode code point
SINHALA_ROLE_TO_CP: Dict[str, int] = {
    "anusa": 0x0D82,
    "visar": 0x0D83,
    "v_a": 0x0D85,
    "v_aa": 0x0D86,
    "v_ae": 0x0D87,
    "v_aee": 0x0D88,
    "v_i": 0x0D89,
    "v_ii": 0x0D8A,
    "v_u": 0x0D8B,
    "v_uu": 0x0D8C,
    "v_iru": 0x0D8D,
    "v_iruu": 0x0D8E,
    "v_ilu": 0x0D8F,
    "v_iluu": 0x0D90,
    "v_e": 0x0D91,
    "v_ee": 0x0D92,
    "v_ei": 0x0D93,
    "v_o": 0x0D94,
    "v_oo": 0x0D95,
    "v_ou": 0x0D96,
    "ka": 0x0D9A,
    "kha": 0x0D9B,
    "ga": 0x0D9C,
    "gha": 0x0D9D,
    "knaasi": 0x0D9E,
    "nga": 0x0D9F,
    "cha": 0x0DA0,
    "Ja": 0x0DA1,
    "ja": 0x0DA2,
    "kdha": 0x0DA3,
    "kna": 0x0DA4,
    "gna": 0x0DA5,
    "nja": 0x0DA6,
    "ta": 0x0DA7,
    "Ta": 0x0DA8,
    "Da": 0x0DA9,
    "Dha": 0x0DAA,
    "Na": 0x0DAB,
    "nDa": 0x0DAC,
    "tha": 0x0DAD,
    "Tha": 0x0DAE,
    "da": 0x0DAF,
    "dha": 0x0DB0,
    "na": 0x0DB1,
    "nda": 0x0DB3,
    "pa": 0x0DB4,
    "pha": 0x0DB5,
    "ba": 0x0DB6,
    "bha": 0x0DB7,
    "ma": 0x0DB8,
    "mba": 0x0DB9,
    "ya": 0x0DBA,
    "ra": 0x0DBB,
    "la": 0x0DBD,
    "va": 0x0DC0,
    "sha": 0x0DC1,
    "Sha": 0x0DC2,
    "sa": 0x0DC3,
    "ha": 0x0DC4,
    "La": 0x0DC5,
    "fa": 0x0DC6,
    "al": 0x0DCA,
    "aa": 0x0DCF,
    "ae": 0x0DD0,
    "aee": 0x0DD1,
    "i": 0x0DD2,
    "ii": 0x0DD3,
    "u": 0x0DD4,
    "uu": 0x0DD6,
    "gp": 0x0DD8,
    "e": 0x0DD9,
    "ee": 0x0DDA,
    "ei": 0x0DDB,
    "o": 0x0DDC,
    "oo": 0x0DDD,
    "ou": 0x0DDE,
    "gk": 0x0DDF,
    "dgp": 0x0DF2,
    "dgk": 0x0DF3,
    "kundaliya": 0x0DF4,
    "zwj": 0x200D,
    "dottedcircle": 0x25CC,
}

# Standard FM (FMAbhaya / Wijesekara) legacy ASCII/Win-1252 code point -> canonical role
FM_LEGACY_MAP: Dict[int, str] = {
    0x61: "al",      # a -> ්
    0x62: "v_i",     # b -> ඉ
    0x63: "ja",      # c -> ජ
    0x64: "aa",      # d -> ා
    0x65: "ae",      # e -> ැ
    0x66: "e",       # f -> ෙ
    0x67: "ta",      # g -> ට
    0x68: "ya",      # h -> ය
    0x69: "sa",      # i -> ස
    0x6A: "va",      # j -> ව
    0x6B: "na",      # k -> න
    0x6C: "ka",      # l -> ක
    0x6D: "pa",      # m -> ප
    0x6E: "ba",      # n -> බ
    0x6F: "da",      # o -> ද
    0x70: "cha",     # p -> ච
    0x71: "u",       # q -> ු
    0x72: "ra",      # r -> ර
    0x73: "i",       # s -> ි
    0x74: "v_e",     # t -> එ
    0x75: "ma",      # u -> ම
    0x76: "Da",      # v -> ඩ
    0x77: "v_a",     # w -> අ
    0x78: "anusa",   # x -> ං
    0x79: "ha",      # y -> හ
    0x41: "gk",      # A -> ෟ
    0x42: "v_ii",    # B -> ඊ
    0x43: "kdha",    # C -> ඣ
    0x44: "gp",      # D -> ෘ
    0x45: "aee",     # E -> ෑ
    0x46: "fa",      # F -> ෆ
    0x47: "Ta",      # G -> ඨ
    0x48: "yansa",   # H -> ්‍ය
    0x49: "Sha",     # I -> ෂ
    0x4A: "La.u",    # J -> ළු
    0x4B: "Na",      # K -> ණ
    0x4C: "kha",     # L -> ඛ
    0x4D: "pha",     # M -> ඵ
    0x4E: "bha",     # N -> භ
    0x4F: "dha",     # O -> ධ
    0x50: "Ja",      # P -> ඡ
    0x51: "uu",      # Q -> ූ
    0x52: "v_iru",   # R -> ඍ
    0x53: "ii",      # S -> ී
    0x54: "v_o",     # T -> ඔ
    0x55: "mba",     # U -> ඹ
    0x56: "Dha",     # V -> ඪ
    0x57: "v_u",     # W -> උ
    0x59: "sha",     # Y -> ශ
    0x2C: "la",      # , -> ල
    0x3C: "La",      # < -> ළ
    0x2E: "ga",      # . -> ග
    0x3E: "gha",     # > -> ඝ
    0x3B: "tha",     # ; -> ත
    0x3A: "Tha",     # : -> ථ
    0x5B: "kna",     # [ -> ඤ
    0x7B: "gna",     # { -> ඥ
    0x60: "rakar",   # ` -> ්‍ර
    0x7E: "reph",    # ~ -> ර් (repaya)
    0xA1: "knaasi",  # ¡ -> ඞ
    0xA2: "nga",     # ¢ -> ඟ
    0xA3: "nda",     # £ -> ඳ
    0xA4: "nDa",     # ¤ -> ඬ
    0xB0: "da.u",    # ° -> දු
    0xB1: "da.uu",   # ± -> දූ
    0xD7: "ksha",    # × -> ක්ෂ
    0xE0: "visar",   # à -> ඃ
    0xE1: "ra.ae",   # á -> රැ
    0xE2: "ra.aee",  # â -> රෑ
    0xE3: "la.u",    # ã -> ලු
    0xE4: "la.uu",   # ä -> ලූ
}

# DL (DL-Manel / DL-Paras) legacy differences on top of FM
DL_LEGACY_MAP: Dict[int, str] = {
    **FM_LEGACY_MAP,
    0x58: "visar",   # X -> ඃ
    0x2F: "rakar",   # / -> ්‍ර
}

# ISI (Isiwara) legacy differences on top of FM
ISI_LEGACY_MAP: Dict[int, str] = {
    **FM_LEGACY_MAP,
    0x58: "visar",   # X -> ඃ
}

LEGACY_ENCODING_MAPS: Dict[str, Dict[int, str]] = {
    "fm": FM_LEGACY_MAP,
    "dl": DL_LEGACY_MAP,
    "isi": ISI_LEGACY_MAP,
}

# Standard ccmp 1-to-many decompositions for compound Sinhala code points
CCMP_DECOMPOSITIONS: Dict[str, List[str]] = {
    "v_aa": ["v_a", "aa"],
    "v_ae": ["v_a", "ae"],
    "v_aee": ["v_a", "aee"],
    "v_uu": ["v_u", "gk"],
    "v_iruu": ["v_iru", "gp"],
    "v_iluu": ["v_ilu", "gk"],
    "v_ee": ["v_e", "al"],
    "v_ei": ["e", "v_e"],
    "v_oo": ["v_o", "al"],
    "v_ou": ["v_o", "gk"],
    "dgp": ["gp", "gp"],
}

# Standard Sinhala ligature definitions: (feature_tag, base_role, [component_roles], ligature_role)
STANDARD_LIGATURE_DEFS: List[Tuple[str, str, List[str], str]] = [
    # rphf & vatu
    ("rphf", "ra", ["al", "zwj"], "reph"),
    ("vatu", "al", ["zwj", "ra"], "rakar"),
    ("vatu", "al", ["zwj", "ya"], "yansa"),
    # akhn (conjuncts)
    ("akhn", "ka", ["al", "zwj", "Sha"], "ksha"),
    ("akhn", "Na", ["al", "zwj", "Da"], "nDa"),
    ("akhn", "ma", ["al", "zwj", "ba"], "mba"),
    ("akhn", "na", ["al", "zwj", "da"], "nda"),
    ("akhn", "na", ["al", "zwj", "dha"], "ndha"),
    # blws (below-base ligatures)
    ("blws", "da", ["u"], "da.u"),
    ("blws", "da", ["uu"], "da.uu"),
    ("blws", "da", ["aa"], "da.aa"),
    ("blws", "da", ["ae"], "da.ae"),
    ("blws", "da", ["aee"], "da.aee"),
    ("blws", "la", ["u"], "la.u"),
    ("blws", "la", ["uu"], "la.uu"),
    ("blws", "La", ["u"], "La.u"),
    ("blws", "ra", ["ae"], "ra.ae"),
    ("blws", "ra", ["aee"], "ra.aee"),
    # abvs (above-base ligatures)
    ("abvs", "ra", ["i"], "ra.i"),
    ("abvs", "ra", ["ii"], "ra.ii"),
    ("abvs", "ra", ["al"], "ra.al"),
    ("abvs", "da", ["i"], "da.i"),
    ("abvs", "da", ["ii"], "da.ii"),
    ("abvs", "ka", ["i"], "ka.i"),
    ("abvs", "ka", ["ii"], "ka.ii"),
    ("abvs", "ta", ["i"], "ta.i"),
    ("abvs", "ta", ["ii"], "ta.ii"),
    ("abvs", "ta", ["al"], "ta.al"),
]


def build_coverage(glyph_names: List[str], gid_map: Dict[str, int]) -> otTables.Coverage:
    """Create a Coverage table sorted strictly by GlyphID."""
    unique = sorted({g for g in glyph_names if g in gid_map}, key=lambda g: gid_map[g])
    cov = otTables.Coverage()
    cov.glyphs = unique
    return cov


def get_glyph_gid_map(tt: TTFont) -> Dict[str, int]:
    return {name: idx for idx, name in enumerate(tt.getGlyphOrder())}


def find_glyph_from_cmap(
    cmap: Dict[int, str],
    codepoint: int,
    fallback_names: Tuple[str, ...],
    glyph_set: Set[str],
) -> Optional[str]:
    if codepoint in cmap and cmap[codepoint] in glyph_set:
        return cmap[codepoint]
    for name in fallback_names:
        if name in glyph_set:
            return name
    return None


def find_rakar_glyphs(
    tt: TTFont,
    al_name: Optional[str],
    zwj_name: Optional[str],
    ra_name: str,
    exclude_names: Set[str],
    include_rakar_long: bool,
) -> List[str]:
    """Discover rakar (and optionally rakar_long) glyphs from GSUB vatu/abvs lookups or names."""
    glyph_set = set(tt.getGlyphOrder())
    rakars: List[str] = []

    if "GSUB" in tt:
        gsub = tt["GSUB"].table
        lookups = gsub.LookupList.Lookup if gsub.LookupList else []

        # 1. Detect rakar from al + zwj + ra ligature
        if al_name and zwj_name:
            for lk in lookups:
                if lk.LookupType == 4:
                    for st in lk.SubTable:
                        for lig in st.ligatures.get(al_name, []):
                            if lig.Component == [zwj_name, ra_name] and lig.LigGlyph in glyph_set:
                                if lig.LigGlyph not in rakars:
                                    rakars.append(lig.LigGlyph)

        # Fallback by glyph name
        if not rakars and "rakar" in glyph_set:
            rakars.append("rakar")

        # 2. Detect rakar_long (contextual SingleSubst targeting base rakar)
        if include_rakar_long and rakars:
            base_rakar = rakars[0]
            for lk in lookups:
                if lk.LookupType == 1:
                    for st in lk.SubTable:
                        target = st.mapping.get(base_rakar)
                        if (
                            target
                            and target in glyph_set
                            and target not in exclude_names
                            and target not in rakars
                        ):
                            rakars.append(target)

    if not rakars and "rakar" in glyph_set:
        rakars.append("rakar")
    if (
        include_rakar_long
        and "rakar_long" in glyph_set
        and "rakar_long" not in rakars
        and "rakar_long" not in exclude_names
    ):
        rakars.append("rakar_long")

    return rakars


def glyph_has_outline(tt: TTFont, glyph_name: str) -> bool:
    """Return True if glyph appears to have drawable contours/components."""
    if glyph_name not in tt.getGlyphOrder():
        return False
    if "glyf" in tt:
        return tt["glyf"][glyph_name].numberOfContours != 0
    if "CFF " in tt:
        cs = tt["CFF "].cff.topDictIndex[0].CharStrings.get(glyph_name)
        if cs is None:
            return False
        cs.decompile()
        return len(cs.program) > 2
    return True


def detect_mark_glyphs(tt: TTFont, cmap: Dict[int, str], rakars: List[str]) -> Set[str]:
    """Identify non-spacing combining marks suitable for GDEF class 3."""
    marks: Set[str] = set()
    glyph_order = tt.getGlyphOrder()
    glyph_set = set(glyph_order)
    hmtx = tt["hmtx"].metrics if "hmtx" in tt else {}

    # Known Sinhala combining code points (only if non-spacing / tiny advance)
    for cp in MARK_CODEPOINTS:
        gn = cmap.get(cp)
        if gn and gn in glyph_set:
            adv, _ = hmtx.get(gn, (0, 0))
            if adv <= 20:
                marks.add(gn)

    # Rakar variants (only if non-spacing / tiny advance)
    for r in rakars:
        if r in glyph_set:
            adv, _ = hmtx.get(r, (0, 0))
            if adv <= 20:
                marks.add(r)

    # Fontographer-style zero/2-unit advance combining marks with negative LSB
    for gn in glyph_order:
        if gn in SPECIAL_NON_BASE_GLYPHS or gn == "zwj":
            continue
        if gn in hmtx:
            adv, lsb = hmtx[gn]
            if adv <= 10 and lsb < 0:
                marks.add(gn)

    return marks


def inspect_raw_gdef(raw_gdef: bytes) -> Tuple[bool, bool, str]:
    """
    Inspect raw GDEF v1.0 header bytes.
    Returns (is_corrupt, is_truncated_10byte_header, reason).
    Legacy UN-* fonts (e.g. UN-Arundathee) sometimes omit the 2-byte
    MarkAttachClassDefOffset field, placing ClassDef directly at byte 10.
    """
    if len(raw_gdef) < 12:
        return True, False, f"GDEF too short ({len(raw_gdef)} bytes)"

    ver_maj, ver_min, gcd_off, attach_off, lig_off, mark_off = struct.unpack_from(">HHHHHH", raw_gdef, 0)
    if ver_maj == 1 and ver_min == 0 and gcd_off == 10 and attach_off == 0 and lig_off == 0 and mark_off in (1, 2):
        return (
            True,
            True,
            "truncated 10-byte GDEF v1.0 header (missing MarkAttachClassDefOffset; GlyphClassDef starts at byte 10)",
        )

    bad_offsets = []
    for label, off in (
        ("GlyphClassDef", gcd_off),
        ("AttachList", attach_off),
        ("LigCaretList", lig_off),
        ("MarkAttachClassDef", mark_off),
    ):
        if off != 0 and (off < 12 or off >= len(raw_gdef)):
            bad_offsets.append(f"{label}={off}")
    if bad_offsets:
        return True, False, "out-of-range offset(s): " + ", ".join(bad_offsets)

    return False, False, ""


def repair_gdef(
    tt: TTFont,
    cmap: Dict[int, str],
    rakars: List[str],
    gdef_mode: str,
    actions: List[str],
) -> None:
    """Create or repair the OpenType GDEF v1.0 table."""
    glyph_order = tt.getGlyphOrder()
    raw_gdef: Optional[bytes] = None
    gdef_corrupt = False
    is_truncated_10b = False
    gdef_corrupt_reason = ""
    had_gdef = "GDEF" in tt

    if had_gdef:
        try:
            raw_gdef = tt.getTableData("GDEF")
        except Exception:
            raw_gdef = None

        if raw_gdef is not None:
            gdef_corrupt, is_truncated_10b, gdef_corrupt_reason = inspect_raw_gdef(raw_gdef)

        if not gdef_corrupt:
            try:
                _ = tt["GDEF"].table
            except Exception as exc:
                gdef_corrupt = True
                gdef_corrupt_reason = str(exc)

    if gdef_mode == "preserve" and had_gdef and not gdef_corrupt:
        return

    # Repair truncated 10-byte GDEF v1.0 header in-place without losing original ClassDef
    if gdef_mode == "preserve" and had_gdef and is_truncated_10b and raw_gdef is not None:
        repaired_bytes = (
            raw_gdef[:4]
            + struct.pack(">HHHH", 12, 0, 0, 0)  # Insert missing 2-byte MarkAttachClassDefOffset=0
            + raw_gdef[10:]
        )
        try:
            gdef_tbl = newTable("GDEF")
            gdef_tbl.decompile(repaired_bytes, tt)
            if gdef_tbl.table.GlyphClassDef and gdef_tbl.table.GlyphClassDef.classDefs:
                tt["GDEF"] = gdef_tbl
                actions.append(
                    "GDEF repaired truncated 10-byte header (inserted MarkAttachClassDefOffset=0, shifted GlyphClassDef to byte 12)"
                )
                return
        except Exception:
            pass  # Fall through to full rebuild

    # Repair other out-of-range offsets in preserve mode
    if gdef_mode == "preserve" and had_gdef and gdef_corrupt and raw_gdef is not None and len(raw_gdef) >= 12:
        ver_maj, ver_min, gcd_off, attach_off, lig_off, mark_off = struct.unpack_from(">HHHHHH", raw_gdef, 0)
        fixed_bytes = bytearray(raw_gdef)
        fixed_labels = []
        for idx, (label, off) in enumerate((
            ("GlyphClassDef", gcd_off),
            ("AttachList", attach_off),
            ("LigCaretList", lig_off),
            ("MarkAttachClassDef", mark_off),
        )):
            if off != 0 and (off < 12 or off >= len(raw_gdef)):
                struct.pack_into(">H", fixed_bytes, 4 + idx * 2, 0)
                fixed_labels.append(label)
        if fixed_labels and "GlyphClassDef" not in fixed_labels:
            try:
                gdef_tbl = newTable("GDEF")
                gdef_tbl.decompile(bytes(fixed_bytes), tt)
                _ = gdef_tbl.table
                tt["GDEF"] = gdef_tbl
                actions.append(f"GDEF repaired header (zeroed corrupt {', '.join(fixed_labels)})")
                return
            except Exception:
                pass  # Fall through to full rebuild

    # Build clean GDEF v1.0 table
    class_defs: Dict[str, int] = {}
    mark_glyphs = detect_mark_glyphs(tt, cmap, rakars) if gdef_mode == "marks" else set()

    for gn in glyph_order:
        if gn in SPECIAL_NON_BASE_GLYPHS:
            continue
        if gdef_mode == "marks" and gn in mark_glyphs:
            class_defs[gn] = 3  # Mark glyph
        else:
            class_defs[gn] = 1  # Base glyph

    gdef_table = newTable("GDEF")
    t = otTables.GDEF()
    t.Version = 0x00010000
    gcd = otTables.GlyphClassDef()
    gcd.Format = 2
    gcd.classDefs = class_defs
    t.GlyphClassDef = gcd
    t.AttachList = None
    t.LigCaretList = None
    t.MarkAttachClassDef = None
    gdef_table.table = t
    tt["GDEF"] = gdef_table

    base_count = sum(1 for v in class_defs.values() if v == 1)
    mark_count = sum(1 for v in class_defs.values() if v == 3)
    if not had_gdef:
        actions.append(f"GDEF created (v1.0, mode={gdef_mode}, bases={base_count}, marks={mark_count})")
    elif gdef_corrupt:
        actions.append(f"GDEF rebuilt (was corrupt: {gdef_corrupt_reason}; mode={gdef_mode}, bases={base_count}, marks={mark_count})")
    else:
        actions.append(f"GDEF normalized (v1.0, mode={gdef_mode}, bases={base_count}, marks={mark_count})")


def get_feature_records(gsub: otTables.GSUB, tag: str) -> List[Tuple[int, otTables.FeatureRecord]]:
    if not gsub.FeatureList:
        return []
    return [(i, fr) for i, fr in enumerate(gsub.FeatureList.FeatureRecord) if fr.FeatureTag == tag]


def ensure_feature(gsub: otTables.GSUB, tag: str, actions: List[str]) -> otTables.Feature:
    """Return existing FeatureRecord.Feature for tag, or create and attach it to sinh/DFLT."""
    existing = get_feature_records(gsub, tag)
    if existing:
        return existing[0][1].Feature

    fr = otTables.FeatureRecord()
    fr.FeatureTag = tag
    fr.Feature = otTables.Feature()
    fr.Feature.FeatureParams = None
    fr.Feature.LookupListIndex = []
    if not gsub.FeatureList:
        gsub.FeatureList = otTables.FeatureList()
        gsub.FeatureList.FeatureRecord = []
    new_feat_idx = len(gsub.FeatureList.FeatureRecord)
    gsub.FeatureList.FeatureRecord.append(fr)

    if gsub.ScriptList:
        for sr in gsub.ScriptList.ScriptRecord:
            if sr.ScriptTag in ("sinh", "DFLT"):
                if sr.Script.DefaultLangSys and new_feat_idx not in sr.Script.DefaultLangSys.FeatureIndex:
                    sr.Script.DefaultLangSys.FeatureIndex.append(new_feat_idx)
                for lsr in sr.Script.LangSysRecord:
                    if new_feat_idx not in lsr.LangSys.FeatureIndex:
                        lsr.LangSys.FeatureIndex.append(new_feat_idx)
    actions.append(f"GSUB created missing '{tag}' feature")
    return fr.Feature


def ensure_dflt_script(gsub: otTables.GSUB, actions: List[str]) -> None:
    """Clone 'sinh' ScriptRecord to 'DFLT' if 'DFLT' is absent."""
    if not gsub.ScriptList:
        return
    tags = [sr.ScriptTag for sr in gsub.ScriptList.ScriptRecord]
    if "DFLT" in tags or "sinh" not in tags:
        return
    sinh_rec = next(sr for sr in gsub.ScriptList.ScriptRecord if sr.ScriptTag == "sinh")
    dflt_rec = otTables.ScriptRecord()
    dflt_rec.ScriptTag = "DFLT"
    dflt_rec.Script = copy.deepcopy(sinh_rec.Script)
    gsub.ScriptList.ScriptRecord.append(dflt_rec)
    gsub.ScriptList.ScriptRecord.sort(key=lambda r: r.ScriptTag)
    actions.append("GSUB added 'DFLT' script cloned from 'sinh'")


def sort_gsub_tables(tt: TTFont, gsub: otTables.GSUB, actions: List[str]) -> None:
    """Ensure ScriptList, FeatureList, LangSys FeatureIndex, Coverage, and mappings are sorted."""
    gid_map = get_glyph_gid_map(tt)
    fixed_items: List[str] = []

    if gsub.ScriptList and gsub.ScriptList.ScriptRecord:
        tags = [sr.ScriptTag for sr in gsub.ScriptList.ScriptRecord]
        if tags != sorted(tags):
            gsub.ScriptList.ScriptRecord.sort(key=lambda sr: sr.ScriptTag)
            fixed_items.append("ScriptList")

    if gsub.FeatureList and gsub.FeatureList.FeatureRecord:
        ftags = [fr.FeatureTag for fr in gsub.FeatureList.FeatureRecord]
        if ftags != sorted(ftags):
            indexed = list(enumerate(gsub.FeatureList.FeatureRecord))
            indexed.sort(key=lambda pair: pair[1].FeatureTag)
            remap = {old_i: new_i for new_i, (old_i, _) in enumerate(indexed)}
            gsub.FeatureList.FeatureRecord = [pair[1] for pair in indexed]
            if gsub.ScriptList:
                for sr in gsub.ScriptList.ScriptRecord:
                    if sr.Script.DefaultLangSys:
                        sr.Script.DefaultLangSys.FeatureIndex = sorted(
                            remap[i] for i in sr.Script.DefaultLangSys.FeatureIndex if i in remap
                        )
                    for lsr in sr.Script.LangSysRecord:
                        lsr.LangSys.FeatureIndex = sorted(
                            remap[i] for i in lsr.LangSys.FeatureIndex if i in remap
                        )
            fixed_items.append("FeatureList")

    if gsub.ScriptList:
        for sr in gsub.ScriptList.ScriptRecord:
            if sr.Script.DefaultLangSys:
                fi = sr.Script.DefaultLangSys.FeatureIndex
                if fi != sorted(fi):
                    sr.Script.DefaultLangSys.FeatureIndex = sorted(fi)
                    fixed_items.append(f"{sr.ScriptTag}.FeatureIndex")
            for lsr in sr.Script.LangSysRecord:
                fi = lsr.LangSys.FeatureIndex
                if fi != sorted(fi):
                    lsr.LangSys.FeatureIndex = sorted(fi)
                    fixed_items.append(f"{sr.ScriptTag}.{lsr.LangSysTag}.FeatureIndex")

    if gsub.LookupList:
        cov_sorted = 0
        for lk in gsub.LookupList.Lookup:
            for st in lk.SubTable:
                if lk.LookupType == 1:
                    keys = list(st.mapping.keys())
                    skeys = sorted(keys, key=lambda g: gid_map[g])
                    if keys != skeys:
                        st.mapping = {k: st.mapping[k] for k in skeys}
                        cov_sorted += 1
                elif lk.LookupType == 4:
                    keys = list(st.ligatures.keys())
                    skeys = sorted(keys, key=lambda g: gid_map[g])
                    if keys != skeys:
                        st.ligatures = {k: st.ligatures[k] for k in skeys}
                        cov_sorted += 1
                elif lk.LookupType == 6 and getattr(st, "Format", None) == 3:
                    for cov_list in (st.BacktrackCoverage, st.InputCoverage, st.LookAheadCoverage):
                        for cov in cov_list:
                            gids = [gid_map[g] for g in cov.glyphs]
                            if gids != sorted(gids):
                                cov.glyphs = sorted(cov.glyphs, key=lambda g: gid_map[g])
                                cov_sorted += 1
        if cov_sorted:
            fixed_items.append(f"{cov_sorted} Coverage/mapping table(s)")

    if fixed_items:
        actions.append("GSUB sorted: " + ", ".join(fixed_items))


def count_lookup_refs(gsub: otTables.GSUB, target_idx: int) -> int:
    """Count how many ChainContextSubst records reference target_idx."""
    refs = 0
    for lk in gsub.LookupList.Lookup:
        if lk.LookupType == 6:
            for st in lk.SubTable:
                if getattr(st, "Format", None) == 3:
                    for rec in st.SubstLookupRecord:
                        if rec.LookupListIndex == target_idx:
                            refs += 1
    return refs


def make_single_subst_lookup(mapping: Dict[str, str]) -> otTables.Lookup:
    lk = otTables.Lookup()
    lk.LookupType = 1
    lk.LookupFlag = 0
    st = otTables.SingleSubst()
    st.mapping = dict(mapping)
    lk.SubTable = [st]
    return lk


def make_chain_ctx3_lookup(
    bt_glyphs: List[str],
    in_glyphs: List[str],
    target_lookup_idx: int,
    gid_map: Dict[str, int],
) -> otTables.Lookup:
    lk = otTables.Lookup()
    lk.LookupType = 6
    lk.LookupFlag = 0
    st = otTables.ChainContextSubst()
    st.Format = 3
    st.BacktrackCoverage = [build_coverage(bt_glyphs, gid_map)]
    st.InputCoverage = [build_coverage(in_glyphs, gid_map)]
    st.LookAheadCoverage = []
    rec = otTables.SubstLookupRecord()
    rec.SequenceIndex = 0
    rec.LookupListIndex = target_lookup_idx
    st.SubstLookupRecord = [rec]
    lk.SubTable = [st]
    return lk


def is_ru_context_subtable(
    st: otTables.ChainContextSubst,
    lookups: List[otTables.Lookup],
    ra_name: str,
    u_name: str,
    uu_name: str,
    ae_name: str,
    aee_name: str,
) -> bool:
    """Return True if a ChainContextSubst Format 3 subtable handles ra/rakar + u/uu -> ae/aee."""
    if getattr(st, "Format", None) != 3:
        return False
    if len(st.BacktrackCoverage) != 1 or len(st.InputCoverage) != 1 or len(st.LookAheadCoverage) != 0:
        return False
    bt = set(st.BacktrackCoverage[0].glyphs)
    inp = set(st.InputCoverage[0].glyphs)
    if not (inp & {u_name, uu_name}):
        return False
    if ra_name not in bt and not any("rakar" in g for g in bt):
        return False

    for rec in st.SubstLookupRecord:
        if 0 <= rec.LookupListIndex < len(lookups):
            tlk = lookups[rec.LookupListIndex]
            if tlk.LookupType == 1 and tlk.SubTable:
                mp = tlk.SubTable[0].mapping
                if mp.get(u_name) == ae_name or mp.get(uu_name) == aee_name:
                    return True

    if bt and all(g == ra_name or "rakar" in g for g in bt) and inp <= {u_name, uu_name}:
        return True
    return False


def has_working_precomposed_ru(
    tt: TTFont,
    gsub: otTables.GSUB,
    ra_name: str,
    u_name: str,
    uu_name: str,
    ae_name: str,
    aee_name: str,
) -> bool:
    """Detect whether a font uses genuine, non-empty precomposed ra.u and ra.uu ligatures."""
    ra_ae_targets = {ae_name, aee_name}
    for lk in gsub.LookupList.Lookup:
        if lk.LookupType == 4:
            for st in lk.SubTable:
                for lig in st.ligatures.get(ra_name, []):
                    if lig.Component in ([ae_name], [aee_name]):
                        ra_ae_targets.add(lig.LigGlyph)

    found_u = False
    found_uu = False
    for lk in gsub.LookupList.Lookup:
        if lk.LookupType == 4:
            for st in lk.SubTable:
                for lig in st.ligatures.get(ra_name, []):
                    if lig.Component == [u_name] and lig.LigGlyph not in ra_ae_targets and glyph_has_outline(tt, lig.LigGlyph):
                        found_u = True
                    if lig.Component == [uu_name] and lig.LigGlyph not in ra_ae_targets and glyph_has_outline(tt, lig.LigGlyph):
                        found_uu = True
    return found_u and found_uu


def repair_gsub_ru(
    tt: TTFont,
    cmap: Dict[int, str],
    rakars: List[str],
    force_context_rule: bool,
    add_dflt: bool,
    actions: List[str],
    warnings_out: List[str],
) -> None:
    """Verify and repair the Sinhala GSUB table for රු / රූ (and ක්‍රු / ක්‍රූ)."""
    glyph_set = set(tt.getGlyphOrder())
    gid_map = get_glyph_gid_map(tt)

    ra = find_glyph_from_cmap(cmap, CP_RA, ("ra",), glyph_set)
    u = find_glyph_from_cmap(cmap, CP_U, ("u",), glyph_set)
    uu = find_glyph_from_cmap(cmap, CP_UU, ("uu",), glyph_set)
    ae = find_glyph_from_cmap(cmap, CP_AE, ("ae",), glyph_set)
    aee = find_glyph_from_cmap(cmap, CP_AEE, ("aee",), glyph_set)

    missing = [
        label
        for label, val in (
            ("ra (U+0DBB)", ra),
            ("u (U+0DD4)", u),
            ("uu (U+0DD6)", uu),
            ("ae (U+0DD0)", ae),
            ("aee (U+0DD1)", aee),
        )
        if not val
    ]
    if missing:
        warnings_out.append(f"Missing required Sinhala glyph(s) in cmap/font: {', '.join(missing)}; skipped GSUB ru rule repair.")
        return

    if "GSUB" not in tt:
        warnings_out.append("Font has no GSUB table at all; cannot patch Sinhala OpenType shaping automatically.")
        return

    gsub = tt["GSUB"].table
    if not gsub.LookupList:
        gsub.LookupList = otTables.LookupList()
        gsub.LookupList.Lookup = []
    lookups = gsub.LookupList.Lookup

    if not force_context_rule and has_working_precomposed_ru(tt, gsub, ra, u, uu, ae, aee):
        actions.append("GSUB uses working precomposed ra.u / ra.uu ligatures (preserved)")
        if add_dflt:
            ensure_dflt_script(gsub, actions)
        sort_gsub_tables(tt, gsub, actions)
        return

    # 1. Remove broken ra + u/uu ligatures (pointing to ae/aee/ra.ae/ra.aee or empty outlines)
    ra_ae_targets = {ae, aee}
    for lk in lookups:
        if lk.LookupType == 4:
            for st in lk.SubTable:
                for lig in st.ligatures.get(ra, []):
                    if lig.Component in ([ae], [aee]):
                        ra_ae_targets.add(lig.LigGlyph)

    for i, lk in enumerate(lookups):
        if lk.LookupType == 4:
            for st in lk.SubTable:
                if ra in st.ligatures:
                    kept = []
                    for lig in st.ligatures[ra]:
                        if lig.Component in ([u], [uu]):
                            is_wrong = lig.LigGlyph in ra_ae_targets
                            is_empty = not glyph_has_outline(tt, lig.LigGlyph)
                            if is_wrong or is_empty:
                                reason = "points to ae/ra.ae/ra.aee" if is_wrong else "empty glyph outline"
                                actions.append(f"GSUB Lookup {i}: removed broken ligature {ra} + {lig.Component} -> {lig.LigGlyph} ({reason})")
                                continue
                            warnings_out.append(
                                f"GSUB Lookup {i} has ligature {ra} + {lig.Component} -> {lig.LigGlyph}; kept (use --force-context-rule if broken)."
                            )
                        kept.append(lig)
                    if kept:
                        st.ligatures[ra] = kept
                    else:
                        del st.ligatures[ra]

    # 2. Target backtrack, input, and SingleSubst mapping
    desired_bt = [ra] + [g for g in rakars if g in glyph_set and g != ra]
    desired_in = [u, uu]
    desired_map = {u: ae, uu: aee}

    abvs_feats = get_feature_records(gsub, "abvs")
    blws_feat = ensure_feature(gsub, "blws", actions)

    # 3. Move any ru-context lookup erroneously placed inside abvs into blws
    for _, fr in abvs_feats:
        new_abvs_indices = []
        for lidx in fr.Feature.LookupListIndex:
            if 0 <= lidx < len(lookups):
                lk = lookups[lidx]
                if lk.LookupType == 6 and lk.SubTable and all(
                    is_ru_context_subtable(st, lookups, ra, u, uu, ae, aee) for st in lk.SubTable
                ):
                    if lidx not in blws_feat.LookupListIndex:
                        blws_feat.LookupListIndex.append(lidx)
                    actions.append(f"GSUB moved Lookup {lidx} (ru/ruu u->ae rule) from 'abvs' to 'blws'")
                    continue
            new_abvs_indices.append(lidx)
        fr.Feature.LookupListIndex = new_abvs_indices

    # 4. Find or create ru context lookup inside blws
    matched_ref: Optional[Tuple[int, otTables.ChainContextSubst]] = None
    for lidx in blws_feat.LookupListIndex:
        if 0 <= lidx < len(lookups):
            lk = lookups[lidx]
            if lk.LookupType == 6:
                for st in lk.SubTable:
                    if is_ru_context_subtable(st, lookups, ra, u, uu, ae, aee):
                        matched_ref = (lidx, st)
                        break
        if matched_ref:
            break

    if matched_ref is None:
        single_idx = len(lookups)
        lookups.append(make_single_subst_lookup(desired_map))
        ctx_idx = len(lookups)
        lookups.append(make_chain_ctx3_lookup(desired_bt, desired_in, single_idx, gid_map))
        blws_feat.LookupListIndex.append(ctx_idx)
        actions.append(
            f"GSUB added missing 'blws' ru/ruu rule: Lookup {ctx_idx} BT={desired_bt} IN={desired_in} -> Lookup {single_idx} {desired_map}"
        )
    else:
        ctx_idx, st = matched_ref
        changed_parts: List[str] = []

        cur_bt = list(st.BacktrackCoverage[0].glyphs)
        missing_bt = [g for g in desired_bt if g not in cur_bt]
        if missing_bt:
            st.BacktrackCoverage[0] = build_coverage(cur_bt + missing_bt, gid_map)
            changed_parts.append(f"added {missing_bt} to BT")

        cur_in = list(st.InputCoverage[0].glyphs)
        missing_in = [g for g in desired_in if g not in cur_in]
        if missing_in:
            st.InputCoverage[0] = build_coverage(cur_in + missing_in, gid_map)
            changed_parts.append(f"added {missing_in} to IN")

        rec_ok = False
        if len(st.SubstLookupRecord) == 1:
            rec = st.SubstLookupRecord[0]
            if rec.SequenceIndex == 0 and 0 <= rec.LookupListIndex < len(lookups):
                tlk = lookups[rec.LookupListIndex]
                if tlk.LookupType == 1 and tlk.SubTable:
                    mp = tlk.SubTable[0].mapping
                    if mp.get(u) == ae and mp.get(uu) == aee:
                        rec_ok = True
                    elif count_lookup_refs(gsub, rec.LookupListIndex) == 1:
                        mp[u] = ae
                        mp[uu] = aee
                        rec_ok = True
                        changed_parts.append(f"fixed Lookup {rec.LookupListIndex} mapping to {desired_map}")

        if not rec_ok:
            single_idx = len(lookups)
            lookups.append(make_single_subst_lookup(desired_map))
            rec = otTables.SubstLookupRecord()
            rec.SequenceIndex = 0
            rec.LookupListIndex = single_idx
            st.SubstLookupRecord = [rec]
            changed_parts.append(f"re-linked SubstLookupRecord to new Lookup {single_idx} {desired_map}")

        if lookups[ctx_idx].LookupFlag != 0:
            lookups[ctx_idx].LookupFlag = 0
            changed_parts.append("reset LookupFlag to 0x0000")

        # Ensure ru/ruu rule runs after any ra+ae ligature inside blws
        blws_order = blws_feat.LookupListIndex
        last_ra_lig_pos = -1
        for pos, lidx in enumerate(blws_order):
            if 0 <= lidx < len(lookups) and lookups[lidx].LookupType == 4:
                for l_st in lookups[lidx].SubTable:
                    if any(lig.Component in ([ae], [aee]) for lig in l_st.ligatures.get(ra, [])):
                        last_ra_lig_pos = pos
        if last_ra_lig_pos >= 0 and blws_order.index(ctx_idx) < last_ra_lig_pos:
            blws_order.remove(ctx_idx)
            blws_order.append(ctx_idx)
            changed_parts.append("moved ru/ruu lookup after ra.ae ligature in blws")

        if changed_parts:
            actions.append(f"GSUB updated Lookup {ctx_idx}: " + "; ".join(changed_parts))
        else:
            actions.append(f"GSUB Lookup {ctx_idx} ru/ruu rule already valid")

    if add_dflt:
        ensure_dflt_script(gsub, actions)

    sort_gsub_tables(tt, gsub, actions)


def fix_os2_sinhala_bit(tt: TTFont, actions: List[str]) -> None:
    if "OS/2" not in tt:
        return
    os2 = tt["OS/2"]
    if not (os2.ulUnicodeRange3 & SINHALA_UNICODE_RANGE3_BIT):
        os2.ulUnicodeRange3 |= SINHALA_UNICODE_RANGE3_BIT
        actions.append("OS/2 set Sinhala UnicodeRange3 bit (bit 73 / 0x200)")


def extract_legacy_cmap(tt: TTFont) -> Dict[int, str]:
    """Extract legacy code point -> glyph name mapping from Unicode, Symbol (3,0), or MacRoman (1,0) cmap."""
    best = tt.getBestCmap() or {}
    if len(best) >= 10:
        return dict(best)

    merged: Dict[int, str] = dict(best)
    if "cmap" in tt:
        for st in tt["cmap"].tables:
            if st.platformID == 3 and st.platEncID == 0:
                for cp, gn in st.cmap.items():
                    norm_cp = cp - 0xF000 if 0xF020 <= cp <= 0xF0FF else cp
                    merged.setdefault(norm_cp, gn)
            elif st.platformID == 1 and st.platEncID == 0:
                for cp, gn in st.cmap.items():
                    merged.setdefault(cp, gn)
    return merged


def detect_font_mode(tt: TTFont, requested_mode: str) -> str:
    """Return 'unicode' for UN-* Unicode fonts or 'legacy' for ASCII-encoded Sinhala fonts."""
    if requested_mode in ("unicode", "legacy"):
        return requested_mode
    best = tt.getBestCmap() or {}
    sinh_count = sum(1 for cp in best if 0x0D80 <= cp <= 0x0DFF)
    return "unicode" if sinh_count >= 15 else "legacy"


def detect_legacy_encoding(tt: TTFont, in_path: Path, requested_enc: str) -> str:
    """Infer legacy encoding profile ('fm', 'dl', or 'isi') from CLI flag, filename, or name table."""
    if requested_enc in LEGACY_ENCODING_MAPS:
        return requested_enc
    hints = [in_path.stem.lower()]
    if "name" in tt:
        for nid in (1, 4, 6):
            val = tt["name"].getDebugName(nid)
            if val:
                hints.append(val.lower())
    joined = " ".join(hints)
    if re.search(r"\bdl[-_ ]?|\bdl(?=[a-z])", joined):
        return "dl"
    if re.search(r"\bisi[-_ ]?|\bisi(?=[a-z])", joined):
        return "isi"
    return "fm"


def load_legacy_map(encoding: str, custom_map_path: Optional[Path]) -> Dict[int, str]:
    """Load built-in legacy encoding map and apply optional JSON overrides."""
    mapping = dict(LEGACY_ENCODING_MAPS[encoding])
    if custom_map_path:
        raw = json.loads(custom_map_path.read_text(encoding="utf-8"))
        for k, role in raw.items():
            if isinstance(k, str) and k.lower().startswith("0x"):
                cp = int(k, 16)
            elif isinstance(k, str) and len(k) == 1:
                cp = ord(k)
            else:
                cp = int(k)
            mapping[cp] = str(role)
    return mapping


def ensure_empty_glyph(tt: TTFont, glyph_name: str) -> str:
    """Ensure a zero-width invisible/placeholder glyph exists in the font and return its name."""
    order = tt.getGlyphOrder()
    if glyph_name in order:
        return glyph_name

    if "glyf" in tt:
        from fontTools.ttLib.tables._g_l_y_f import Glyph
        tt["glyf"].glyphs[glyph_name] = Glyph()
    elif "CFF " in tt:
        from fontTools.misc.psCharStrings import T2CharString
        top = tt["CFF "].cff.topDictIndex[0]
        cs = T2CharString()
        cs.program = ["endchar"]
        cs.private = top.Private
        top.CharStrings[glyph_name] = cs

    if "hmtx" in tt:
        tt["hmtx"].metrics[glyph_name] = (0, 0)
    tt.setGlyphOrder(order + [glyph_name])
    return glyph_name


def build_new_unicode_cmap(tt: TTFont, unicode_map: Dict[int, str]) -> None:
    """Replace the font's cmap table with clean Unicode BMP (3,1) and Unicode (0,3) subtables."""
    from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
    cmap_table = newTable("cmap")
    cmap_table.tableVersion = 0
    subtables = []
    for plat_id, enc_id in ((0, 3), (3, 1)):
        st = CmapSubtable.newSubtable(4)
        st.platformID = plat_id
        st.platEncID = enc_id
        st.language = 0
        st.cmap = dict(unicode_map)
        subtables.append(st)
    cmap_table.tables = subtables
    tt["cmap"] = cmap_table


def add_gsub_ligature_lookup(
    gsub: otTables.GSUB,
    feature_tag: str,
    ligs_by_first: Dict[str, List[Tuple[List[str], str]]],
    gid_map: Dict[str, int],
) -> Optional[int]:
    """Create a Type 4 LigatureSubst lookup and attach it to feature_tag."""
    if not ligs_by_first:
        return None
    lk = otTables.Lookup()
    lk.LookupType = 4
    lk.LookupFlag = 0
    st = otTables.LigatureSubst()
    st.Format = 1
    st.ligatures = {}
    for first_g in sorted(ligs_by_first.keys(), key=lambda g: gid_map[g]):
        lig_objs = []
        # Sort longer component sequences first so HarfBuzz matches greedily
        for comps, target in sorted(ligs_by_first[first_g], key=lambda item: -len(item[0])):
            lig = otTables.Ligature()
            lig.Component = comps
            lig.LigGlyph = target
            lig_objs.append(lig)
        st.ligatures[first_g] = lig_objs
    lk.SubTable = [st]
    idx = len(gsub.LookupList.Lookup)
    gsub.LookupList.Lookup.append(lk)
    feat = ensure_feature(gsub, feature_tag, [])
    feat.LookupListIndex.append(idx)
    return idx


def convert_legacy_to_unicode(
    tt: TTFont,
    encoding: str,
    custom_map_path: Optional[Path],
    keep_ascii: bool,
    actions: List[str],
    warnings_out: List[str],
) -> None:
    """
    Convert an ASCII/Win-1252 legacy Sinhala font (FM-*, DL-*, ISI-*) into a
    Unicode Sinhala font with U+0D80-U+0DFF cmap and OpenType GSUB tables.
    """
    legacy_cmap = extract_legacy_cmap(tt)
    if not legacy_cmap:
        raise RuntimeError("Font has no readable cmap entries for legacy conversion.")

    enc_map = load_legacy_map(encoding, custom_map_path)
    role_to_glyph: Dict[str, str] = {}
    mapped_legacy_cps: Set[int] = set()

    for cp, role in enc_map.items():
        gn = legacy_cmap.get(cp)
        if gn and gn != ".notdef":
            role_to_glyph.setdefault(role, gn)
            mapped_legacy_cps.add(cp)

    core_check = sum(1 for r in ("ka", "ra", "ma", "na", "v_a", "aa", "u", "al") if r in role_to_glyph)
    if core_check < 4:
        warnings_out.append(
            f"Only {core_check}/8 core Sinhala glyphs matched '{encoding}' legacy map; verify --encoding or --legacy-map."
        )

    # Ensure ZWJ (U+200D) exists for rphf/vatu/akhn shaping
    if "zwj" not in role_to_glyph:
        role_to_glyph["zwj"] = ensure_empty_glyph(tt, "zwj")

    # Synthesize ccmp decompositions for compound vowels missing dedicated glyphs
    ccmp_rules: Dict[str, List[str]] = {}
    for target_role, comp_roles in CCMP_DECOMPOSITIONS.items():
        if target_role not in role_to_glyph and all(c in role_to_glyph for c in comp_roles):
            ph_glyph = ensure_empty_glyph(tt, target_role)
            role_to_glyph[target_role] = ph_glyph
            ccmp_rules[ph_glyph] = [role_to_glyph[c] for c in comp_roles]

    # Build new Unicode cmap
    unicode_cmap: Dict[int, str] = {}
    for role, cp in SINHALA_ROLE_TO_CP.items():
        if role in role_to_glyph:
            unicode_cmap[cp] = role_to_glyph[role]

    # Preserve safe basic characters (space, NBSP, digits 0-9) and optionally other ASCII
    for cp in (0x0020, 0x00A0, *range(0x0030, 0x003A)):
        if cp in legacy_cmap and cp not in mapped_legacy_cps:
            unicode_cmap[cp] = legacy_cmap[cp]

    if keep_ascii:
        for cp, gn in legacy_cmap.items():
            if 0x0020 <= cp <= 0x00FF and cp not in unicode_cmap:
                unicode_cmap[cp] = gn

    build_new_unicode_cmap(tt, unicode_cmap)
    sinh_mapped = sum(1 for cp in unicode_cmap if 0x0D80 <= cp <= 0x0DFF)
    actions.append(
        f"Legacy ({encoding.upper()}) -> Unicode cmap rebuilt ({sinh_mapped} Sinhala code points, {len(ccmp_rules)} ccmp decompositions)"
    )

    # Build fresh OpenType GSUB table with sinh + DFLT scripts
    gsub_table = newTable("GSUB")
    gsub = otTables.GSUB()
    gsub.Version = 0x00010000
    gsub.ScriptList = otTables.ScriptList()
    sinh_sr = otTables.ScriptRecord()
    sinh_sr.ScriptTag = "sinh"
    sinh_sr.Script = otTables.Script()
    sinh_sr.Script.DefaultLangSys = otTables.LangSys()
    sinh_sr.Script.DefaultLangSys.LookupOrder = None
    sinh_sr.Script.DefaultLangSys.ReqFeatureIndex = 0xFFFF
    sinh_sr.Script.DefaultLangSys.FeatureIndex = []
    sinh_sr.Script.LangSysRecord = []
    gsub.ScriptList.ScriptRecord = [sinh_sr]
    gsub.FeatureList = otTables.FeatureList()
    gsub.FeatureList.FeatureRecord = []
    gsub.LookupList = otTables.LookupList()
    gsub.LookupList.Lookup = []
    gsub_table.table = gsub
    tt["GSUB"] = gsub_table

    gid_map = get_glyph_gid_map(tt)

    # 1. ccmp (MultipleSubst)
    if ccmp_rules:
        lk = otTables.Lookup()
        lk.LookupType = 2
        lk.LookupFlag = 0
        st = otTables.MultipleSubst()
        st.mapping = {
            k: ccmp_rules[k] for k in sorted(ccmp_rules.keys(), key=lambda g: gid_map[g])
        }
        lk.SubTable = [st]
        idx = len(gsub.LookupList.Lookup)
        gsub.LookupList.Lookup.append(lk)
        ccmp_feat = ensure_feature(gsub, "ccmp", [])
        ccmp_feat.LookupListIndex.append(idx)

    # 2. Standard ligatures grouped by feature tag (rphf, vatu, akhn, blws, abvs)
    by_feature: Dict[str, Dict[str, List[Tuple[List[str], str]]]] = {}
    for feat_tag, first_role, comp_roles, lig_role in STANDARD_LIGATURE_DEFS:
        if first_role in role_to_glyph and lig_role in role_to_glyph and all(c in role_to_glyph for c in comp_roles):
            first_g = role_to_glyph[first_role]
            comp_gs = [role_to_glyph[c] for c in comp_roles]
            lig_g = role_to_glyph[lig_role]
            by_feature.setdefault(feat_tag, {}).setdefault(first_g, []).append((comp_gs, lig_g))

    for feat_tag in ("rphf", "vatu", "akhn", "abvs", "blws"):
        if feat_tag in by_feature:
            add_gsub_ligature_lookup(gsub, feat_tag, by_feature[feat_tag], gid_map)

    lig_total = sum(len(v) for feat_d in by_feature.values() for v in feat_d.values())
    actions.append(f"GSUB generated from legacy glyphs ({lig_total} ligature rule(s))")


def rename_un_to_uni(value: str, prefix: str, is_ps_name: bool = False, is_unique_id: bool = False) -> str:
    """Replace leading UN-/FM-/DL-/ISI- prefix with UNI- (idempotent on already-renamed fonts)."""
    tag = prefix.rstrip("-_ ")
    if UN_PREFIX_RE.match(value):
        new_val = UN_PREFIX_RE.sub(prefix, value, count=1)
    elif LEGACY_COMPACT_PREFIX_RE.match(value):
        new_val = LEGACY_COMPACT_PREFIX_RE.sub(prefix, value, count=1)
    elif is_unique_id:
        if UN_TOKEN_RE.search(value):
            new_val = UN_TOKEN_RE.sub(prefix, value, count=1)
        elif not re.search(rf"\b{re.escape(tag)}\b", value, re.IGNORECASE):
            # Ensure Windows/Word/CorelDRAW font caches don't collide with original font
            new_val = f"{value} {tag}"
        else:
            new_val = value
    else:
        new_val = value

    if is_ps_name:
        new_val = INVALID_PS_CHARS_RE.sub("", new_val)[:63]
    return new_val


def update_name_table(
    tt: TTFont,
    prefix: str,
    actions: List[str],
    warnings_out: List[str],
    force_prefix: bool = False,
) -> Dict[str, str]:
    """Update font name records from UN-/FM-/DL-/ISI- to UNI-* across Mac & Windows platforms."""
    if "name" not in tt:
        warnings_out.append("Font has no 'name' table; skipped internal rename.")
        return {}

    name_table = tt["name"]
    target_ids = {1, 3, 4, 6, 16}
    changes: Dict[str, str] = {}

    for rec in name_table.names:
        if rec.nameID not in target_ids:
            continue
        try:
            old_val = rec.toUnicode()
        except Exception:
            warnings_out.append(f"Skipped unreadable name record ID={rec.nameID} plat={rec.platformID}")
            continue

        new_val = rename_un_to_uni(
            old_val,
            prefix=prefix,
            is_ps_name=(rec.nameID == 6),
            is_unique_id=(rec.nameID == 3),
        )
        if force_prefix and rec.nameID in (1, 4, 6, 16) and not new_val.lower().startswith(prefix.lower()):
            new_val = prefix + new_val
            if rec.nameID == 6:
                new_val = INVALID_PS_CHARS_RE.sub("", new_val)[:63]
        if new_val != old_val:
            if rec.platformID == 1 and rec.platEncID == 0:
                try:
                    new_val.encode("mac_roman")
                except UnicodeEncodeError:
                    new_val = new_val.encode("ascii", "ignore").decode("ascii")
            rec.string = new_val
            if rec.nameID in (1, 3, 4, 6):
                changes.setdefault(f"nameID_{rec.nameID}", f"{old_val!r} -> {new_val!r}")

    if changes:
        summary = ", ".join(f"ID{k.split('_')[1]}: {v}" for k, v in sorted(changes.items()))
        actions.append(f"Renamed internal metadata ({summary})")
    return changes


def build_output_filename(in_path: Path, out_dir: Path, prefix: str, force_prefix: bool) -> Path:
    stem = in_path.stem
    if UN_PREFIX_RE.match(stem):
        new_stem = UN_PREFIX_RE.sub(prefix, stem, count=1)
    elif LEGACY_COMPACT_PREFIX_RE.match(stem):
        new_stem = LEGACY_COMPACT_PREFIX_RE.sub(prefix, stem, count=1)
    elif force_prefix and not stem.lower().startswith(prefix.lower()):
        new_stem = prefix + stem
    else:
        new_stem = stem
    return out_dir / f"{new_stem}{in_path.suffix}"


def collect_diagnostics(tt: TTFont, cmap: Dict[int, str]) -> List[str]:
    """Collect non-mutating visual/metrics notes that may affect rendering of රු."""
    notes: List[str] = []
    glyph_set = set(tt.getGlyphOrder())
    ra = cmap.get(CP_RA)
    ae = cmap.get(CP_AE)
    u = cmap.get(CP_U)
    uu = cmap.get(CP_UU)

    if "hmtx" in tt and "glyf" in tt:
        if ra in glyph_set and ae in glyph_set:
            ra_adv = tt["hmtx"][ra][0]
            ae_xmin = getattr(tt["glyf"][ae], "xMin", 0)
            if ae_xmin < -20:
                notes.append(
                    f"Metric note: '{ae}' has negative lsb ({ae_xmin}); after '{ra}' (adv={ra_adv}) it starts at x={ra_adv + ae_xmin} (may sit tightly against '{ra}')."
                )
        if "OS/2" in tt:
            win_desc = tt["OS/2"].usWinDescent
            for gn in (u, uu):
                if gn and gn in glyph_set:
                    ymin = getattr(tt["glyf"][gn], "yMin", 0)
                    if ymin < -win_desc:
                        notes.append(
                            f"Metric note: '{gn}' yMin={ymin} exceeds OS/2.usWinDescent={win_desc} (slight bottom clipping risk in Windows apps)."
                        )
    return notes


def run_hb_shape(font_path: Path, text: str) -> Optional[str]:
    hb = shutil.which("hb-shape")
    if not hb:
        return None
    try:
        proc = subprocess.run(
            [hb, str(font_path), text],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except Exception:
        pass
    return None


def verify_font_file(font_path: Path, expected_prefix: str, rakar_long_expected: bool) -> Tuple[bool, List[str]]:
    """Reload a saved font from disk and confirm tables & ru/ruu rule parse cleanly."""
    issues: List[str] = []
    try:
        tt = TTFont(font_path)
    except Exception as exc:
        return False, [f"Failed to reload font: {exc}"]

    try:
        cmap = tt.getBestCmap() or {}
        if "GDEF" not in tt:
            issues.append("GDEF table missing")
        else:
            raw_gdef = tt.getTableData("GDEF")
            corrupt, _, reason = inspect_raw_gdef(raw_gdef)
            if corrupt:
                issues.append(f"GDEF header corrupt: {reason}")
            else:
                try:
                    gdef = tt["GDEF"].table
                    if not gdef.GlyphClassDef or not gdef.GlyphClassDef.classDefs:
                        issues.append("GDEF GlyphClassDef empty")
                except Exception as exc:
                    issues.append(f"GDEF parse error: {exc}")

        if "GSUB" not in tt:
            issues.append("GSUB table missing")
        else:
            gsub = tt["GSUB"].table
            ftags = [fr.FeatureTag for fr in gsub.FeatureList.FeatureRecord]
            if ftags != sorted(ftags):
                issues.append("GSUB FeatureList not sorted")
            stags = [sr.ScriptTag for sr in gsub.ScriptList.ScriptRecord]
            if stags != sorted(stags):
                issues.append("GSUB ScriptList not sorted")

            ra = cmap.get(CP_RA)
            u = cmap.get(CP_U)
            uu = cmap.get(CP_UU)
            ae = cmap.get(CP_AE)
            aee = cmap.get(CP_AEE)
            if all((ra, u, uu, ae, aee)) and not has_working_precomposed_ru(tt, gsub, ra, u, uu, ae, aee):
                blws = [fr.Feature for fr in gsub.FeatureList.FeatureRecord if fr.FeatureTag == "blws"]
                found_valid = False
                if blws:
                    for lidx in blws[0].LookupListIndex:
                        lk = gsub.LookupList.Lookup[lidx]
                        if lk.LookupType == 6:
                            for st in lk.SubTable:
                                if is_ru_context_subtable(st, gsub.LookupList.Lookup, ra, u, uu, ae, aee):
                                    bt = set(st.BacktrackCoverage[0].glyphs)
                                    inp = set(st.InputCoverage[0].glyphs)
                                    rec = st.SubstLookupRecord[0]
                                    mp = gsub.LookupList.Lookup[rec.LookupListIndex].SubTable[0].mapping
                                    if ra in bt and {u, uu} <= inp and mp.get(u) == ae and mp.get(uu) == aee:
                                        if not rakar_long_expected or "rakar_long" not in set(tt.getGlyphOrder()) or "rakar_long" in bt:
                                            found_valid = True
                if not found_valid:
                    issues.append("Valid blws ra/rakar + u/uu -> ae/aee rule not found on reload")

        if "name" in tt:
            fam = tt["name"].getDebugName(1) or ""
            if not fam.lower().startswith(expected_prefix.lower()):
                issues.append(f"nameID 1 ({fam!r}) does not start with {expected_prefix!r}")
    finally:
        tt.close()

    return (len(issues) == 0), issues


def inspect_font_status(in_path: Path) -> Dict[str, object]:
    """Inspect an input font without modifying it and return detailed status metadata for preview."""
    info: Dict[str, object] = {
        "file": in_path.name,
        "path": str(in_path),
        "family": "",
        "full_name": "",
        "mode": "unknown",
        "encoding": "",
        "glyph_count": 0,
        "sinhala_cps": 0,
        "legacy_cps": 0,
        "has_gsub": False,
        "has_gdef": False,
        "gdef_status": "missing",
        "ru_status": "missing",
        "status_label": "Unreadable",
        "issues": [],
    }
    issues: List[str] = info["issues"]  # type: ignore[assignment]

    try:
        tt = TTFont(in_path, recalcBBoxes=False, recalcTimestamp=False)
    except Exception as exc:
        issues.append(f"Failed to open font: {exc}")
        return info

    try:
        if "name" in tt:
            info["family"] = tt["name"].getDebugName(1) or ""
            info["full_name"] = tt["name"].getDebugName(4) or ""

        info["glyph_count"] = len(tt.getGlyphOrder())
        best_cmap = tt.getBestCmap() or {}
        legacy_cmap = extract_legacy_cmap(tt)
        sinh_cps = sum(1 for cp in best_cmap if 0x0D80 <= cp <= 0x0DFF)
        legacy_cps = sum(1 for cp in legacy_cmap if 0x0020 <= cp <= 0x00FF)
        info["sinhala_cps"] = sinh_cps
        info["legacy_cps"] = legacy_cps

        mode = detect_font_mode(tt, "auto")
        info["mode"] = mode
        if mode == "legacy":
            enc = detect_legacy_encoding(tt, in_path, "auto")
            info["encoding"] = enc
            issues.append(f"Legacy ASCII/Win-1252 encoding ({enc.upper()}); no Sinhala Unicode cmap")
        else:
            info["encoding"] = "unicode"

        has_gdef = "GDEF" in tt
        info["has_gdef"] = has_gdef
        if not has_gdef:
            info["gdef_status"] = "missing"
            issues.append("GDEF table missing")
        else:
            try:
                raw_gdef = tt.getTableData("GDEF")
                corrupt, _, reason = inspect_raw_gdef(raw_gdef)
                if corrupt:
                    info["gdef_status"] = f"corrupt ({reason})"
                    issues.append(f"GDEF corrupt: {reason}")
                else:
                    _ = tt["GDEF"].table
                    info["gdef_status"] = "valid"
            except Exception as exc:
                info["gdef_status"] = f"error ({exc})"
                issues.append(f"GDEF parse error: {exc}")

        has_gsub = "GSUB" in tt
        info["has_gsub"] = has_gsub
        if not has_gsub:
            info["ru_status"] = "missing (no GSUB)"
            issues.append("GSUB table missing")
        else:
            gsub = tt["GSUB"].table
            stags = [sr.ScriptTag for sr in gsub.ScriptList.ScriptRecord] if gsub.ScriptList else []
            if "DFLT" not in stags:
                issues.append("GSUB missing 'DFLT' script")

            ra = best_cmap.get(CP_RA)
            u = best_cmap.get(CP_U)
            uu = best_cmap.get(CP_UU)
            ae = best_cmap.get(CP_AE)
            aee = best_cmap.get(CP_AEE)
            if all((ra, u, uu, ae, aee)):
                if has_working_precomposed_ru(tt, gsub, ra, u, uu, ae, aee):
                    info["ru_status"] = "precomposed ra.u/ra.uu"
                else:
                    blws = [fr.Feature for fr in gsub.FeatureList.FeatureRecord if fr.FeatureTag == "blws"] if gsub.FeatureList else []
                    found_ru = False
                    if blws and gsub.LookupList:
                        for lidx in blws[0].LookupListIndex:
                            if 0 <= lidx < len(gsub.LookupList.Lookup):
                                lk = gsub.LookupList.Lookup[lidx]
                                if lk.LookupType == 6:
                                    for st in lk.SubTable:
                                        if is_ru_context_subtable(st, gsub.LookupList.Lookup, ra, u, uu, ae, aee):
                                            found_ru = True
                                            break
                    if found_ru:
                        info["ru_status"] = "blws context rule present"
                    else:
                        info["ru_status"] = "broken/missing ru rule"
                        issues.append("Missing or misplaced blws රු/රූ shaping rule")
            else:
                info["ru_status"] = "n/a (legacy cmap)"

        if mode == "legacy":
            info["status_label"] = f"Legacy ({str(info['encoding']).upper()}) → Ready for UNI-* conversion"
        elif issues:
            info["status_label"] = f"UN-* Unicode → Needs repair ({len(issues)} issue(s))"
        else:
            info["status_label"] = "Unicode → Valid"
    finally:
        tt.close()

    return info


def process_font(
    in_path: Path,
    out_dir: Path,
    prefix: str,
    gdef_mode: str,
    include_rakar_long: bool,
    force_context_rule: bool,
    add_dflt: bool,
    force_prefix: bool,
    dry_run: bool,
    verify_only: bool,
    mode: str = "auto",
    encoding: str = "auto",
    custom_map_path: Optional[Path] = None,
    keep_ascii: bool = False,
) -> Dict[str, object]:
    result: Dict[str, object] = {
        "input": str(in_path),
        "output": None,
        "status": "ok",
        "actions": [],
        "warnings": [],
        "notes": [],
        "verify_issues": [],
    }
    actions: List[str] = result["actions"]  # type: ignore[assignment]
    warnings_out: List[str] = result["warnings"]  # type: ignore[assignment]
    notes: List[str] = result["notes"]  # type: ignore[assignment]

    if verify_only:
        ok, issues = verify_font_file(in_path, prefix, include_rakar_long)
        result["status"] = "ok" if ok else "failed"
        result["verify_issues"] = issues
        hb_out = run_hb_shape(in_path, DEFAULT_TEST_TEXT)
        if hb_out:
            result["hb_after"] = hb_out
        return result

    hb_before = run_hb_shape(in_path, DEFAULT_TEST_TEXT)
    if hb_before:
        result["hb_before"] = hb_before

    try:
        tt = TTFont(in_path, recalcBBoxes=False, recalcTimestamp=False)
    except Exception as exc:
        result["status"] = "error"
        warnings_out.append(f"Failed to open font: {exc}")
        return result

    try:
        detected_mode = detect_font_mode(tt, mode)
        if detected_mode == "legacy":
            enc = detect_legacy_encoding(tt, in_path, encoding)
            actions.append(f"Detected legacy ASCII Sinhala font (encoding={enc})")
            convert_legacy_to_unicode(
                tt=tt,
                encoding=enc,
                custom_map_path=custom_map_path,
                keep_ascii=keep_ascii,
                actions=actions,
                warnings_out=warnings_out,
            )

        cmap = tt.getBestCmap() or {}
        glyph_set = set(tt.getGlyphOrder())
        al = find_glyph_from_cmap(cmap, CP_AL, ("al",), glyph_set)
        zwj = find_glyph_from_cmap(cmap, CP_ZWJ, ("zwj",), glyph_set)
        ra = find_glyph_from_cmap(cmap, CP_RA, ("ra",), glyph_set)
        u = find_glyph_from_cmap(cmap, CP_U, ("u",), glyph_set)
        uu = find_glyph_from_cmap(cmap, CP_UU, ("uu",), glyph_set)
        ae = find_glyph_from_cmap(cmap, CP_AE, ("ae",), glyph_set)
        aee = find_glyph_from_cmap(cmap, CP_AEE, ("aee",), glyph_set)
        exclude_from_rakar = {g for g in (ra, u, uu, ae, aee, al, zwj) if g}
        rakars = find_rakar_glyphs(tt, al, zwj, ra, exclude_from_rakar, include_rakar_long) if ra else []

        notes.extend(collect_diagnostics(tt, cmap))

        repair_gdef(tt, cmap, rakars, gdef_mode, actions)
        repair_gsub_ru(
            tt=tt,
            cmap=cmap,
            rakars=rakars,
            force_context_rule=force_context_rule,
            add_dflt=add_dflt,
            actions=actions,
            warnings_out=warnings_out,
        )
        fix_os2_sinhala_bit(tt, actions)
        effective_force_prefix = force_prefix or (detected_mode == "legacy")
        update_name_table(tt, prefix, actions, warnings_out, force_prefix=effective_force_prefix)

        out_path = build_output_filename(in_path, out_dir, prefix, effective_force_prefix)
        result["output"] = str(out_path)

        if not dry_run:
            out_dir.mkdir(parents=True, exist_ok=True)
            if out_path.resolve() == in_path.resolve():
                raise RuntimeError("Output path matches input path; choose a different --output folder.")
            tt.save(out_path)
            ok, issues = verify_font_file(out_path, prefix, include_rakar_long)
            result["verify_issues"] = issues
            if not ok:
                result["status"] = "warn"
            hb_after = run_hb_shape(out_path, DEFAULT_TEST_TEXT)
            if hb_after:
                result["hb_after"] = hb_after
        else:
            result["status"] = "dry-run"
    except Exception as exc:
        result["status"] = "error"
        warnings_out.append(f"Processing failed: {exc}")
    finally:
        tt.close()

    return result


def discover_fonts(target: Path, recursive: bool) -> List[Path]:
    if target.is_file():
        return [target] if target.suffix.lower() in FONT_EXTENSIONS else []
    iterator = target.rglob("*") if recursive else target.iterdir()
    return sorted(p for p in iterator if p.is_file() and p.suffix.lower() in FONT_EXTENSIONS)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Convert legacy ASCII Sinhala fonts (FM-*, DL-*, ISI-*) to Unicode UNI-* fonts, "
            "and fix රු/රූ (and ක්‍රු/ක්‍රූ) OpenType issues in UN-* fonts."
        )
    )
    parser.add_argument("input", help="Path to a .ttf/.otf font file or folder of fonts.")
    parser.add_argument("-o", "--output", default="fixed_uni", help="Output directory (default: ./fixed_uni).")
    parser.add_argument("--prefix", default="UNI-", help="Replacement prefix for UN-/FM-/DL-/ISI- (default: UNI-).")
    parser.add_argument(
        "--mode",
        choices=("auto", "unicode", "legacy"),
        default="auto",
        help="Conversion mode: 'auto' (detect from cmap), 'legacy' (FM/DL/ISI ASCII -> Unicode), or 'unicode' (UN-* repair).",
    )
    parser.add_argument(
        "--encoding",
        choices=("auto", "fm", "dl", "isi"),
        default="auto",
        help="Legacy ASCII encoding profile when converting legacy fonts (default: auto).",
    )
    parser.add_argument(
        "--legacy-map",
        help="Optional JSON file mapping legacy code points (e.g. '0x6C' or 'l') to canonical Sinhala roles (e.g. 'ka').",
    )
    parser.add_argument(
        "--keep-ascii",
        action="store_true",
        help="When converting legacy fonts, keep unmapped ASCII code points in the output cmap.",
    )
    parser.add_argument(
        "--force-prefix",
        action="store_true",
        help="Also prepend --prefix to filenames/names that do not already start with UN-/FM-/DL-/ISI-.",
    )
    parser.add_argument(
        "--gdef-mode",
        choices=("marks", "base", "preserve"),
        default="marks",
        help=(
            "GDEF repair mode: 'marks' (default, OpenType standard: combining marks=class 3, bases=class 1), "
            "'base' (mirrors UN-Arundathee: all glyphs=class 1, clean 12-byte header), "
            "or 'preserve' (keep valid GDEF, fix truncated 10-byte header / corrupt offsets in place)."
        ),
    )
    parser.add_argument(
        "--no-rakar-long",
        action="store_true",
        help="Do not add 'rakar_long' to the blws BacktrackCoverage (fixes ක්‍රු/ත්‍රු/ස්‍රු when omitted).",
    )
    parser.add_argument(
        "--force-context-rule",
        action="store_true",
        help="Apply the blws ra/rakar + u/uu -> ae/aee rule even if precomposed ra.u/ra.uu ligatures exist.",
    )
    parser.add_argument(
        "--no-dflt",
        action="store_true",
        help="Do not clone the 'sinh' GSUB ScriptRecord onto 'DFLT'.",
    )
    parser.add_argument("-r", "--recursive", action="store_true", help="Scan subdirectories recursively.")
    parser.add_argument("--dry-run", action="store_true", help="Analyze and print planned changes without saving.")
    parser.add_argument("--verify-only", action="store_true", help="Only validate already-fixed font files.")
    parser.add_argument("--report-json", help="Optional path to save a JSON report of all results.")
    args = parser.parse_args()

    in_target = Path(args.input)
    if not in_target.exists():
        print(f"Error: Input path not found: {in_target}", file=sys.stderr)
        return 1

    fonts = discover_fonts(in_target, args.recursive)
    if not fonts:
        print(f"No .ttf/.otf font files found in: {in_target}", file=sys.stderr)
        return 1

    out_dir = Path(args.output)
    results = []
    ok_count = 0
    warn_count = 0
    err_count = 0

    if shutil.which("hb-shape"):
        print("HarfBuzz (hb-shape) detected: live shaping checks enabled.")
    else:
        print("Note: hb-shape not found on PATH (install HarfBuzz for live shaping output).")
    print(f"Found {len(fonts)} font(s). Mode: {'verify-only' if args.verify_only else ('dry-run' if args.dry_run else 'fix + rename')}\n")

    custom_map_path = Path(args.legacy_map) if args.legacy_map else None
    if custom_map_path and not custom_map_path.exists():
        print(f"Error: Legacy map file not found: {custom_map_path}", file=sys.stderr)
        return 1

    for font_path in fonts:
        res = process_font(
            in_path=font_path,
            out_dir=out_dir,
            prefix=args.prefix,
            gdef_mode=args.gdef_mode,
            include_rakar_long=not args.no_rakar_long,
            force_context_rule=args.force_context_rule,
            add_dflt=not args.no_dflt,
            force_prefix=args.force_prefix,
            dry_run=args.dry_run,
            verify_only=args.verify_only,
            mode=args.mode,
            encoding=args.encoding,
            custom_map_path=custom_map_path,
            keep_ascii=args.keep_ascii,
        )
        results.append(res)

        status = str(res["status"]).upper()
        if res["status"] in ("ok", "dry-run"):
            ok_count += 1
        elif res["status"] == "warn":
            warn_count += 1
        else:
            err_count += 1

        print(f"[{status}] {font_path.name}" + (f" -> {Path(str(res['output'])).name}" if res["output"] else ""))
        for act in res["actions"]:  # type: ignore[union-attr]
            print(f"  + {act}")
        for w in res["warnings"]:  # type: ignore[union-attr]
            print(f"  ! WARNING: {w}")
        for iss in res["verify_issues"]:  # type: ignore[union-attr]
            print(f"  ! VERIFY: {iss}")
        for note in res["notes"]:  # type: ignore[union-attr]
            print(f"  * {note}")
        if "hb_before" in res:
            print(f"  hb before: {res['hb_before']}")
        if "hb_after" in res:
            print(f"  hb after : {res['hb_after']}")
        print()

    print(f"Summary: {ok_count} succeeded, {warn_count} warnings, {err_count} failed.")

    if args.report_json:
        report_path = Path(args.report_json)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"JSON report written to: {report_path}")

    return 1 if err_count > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
