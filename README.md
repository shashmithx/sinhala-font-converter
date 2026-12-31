# Sinhala Font Converter

Batch-inspect, convert, repair, verify, and rename Sinhala fonts to `UNI-*` Unicode OpenType fonts:

1. **Legacy ASCII Sinhala fonts (`FM-*`, `DL-*`, `ISI-*` → `UNI-*`)**:
   - Remaps legacy ASCII / Windows-1252 / Symbol `(3,0)` / MacRoman `(1,0)` `cmap` tables to Unicode Sinhala (`U+0D80–U+0DFF`, `U+200D`).
   - Synthesizes `ccmp` decompositions for compound Sinhala vowels (`ආ`, `ඇ`, `ඈ`, `ඌ`, `ඎ`, `ඐ`, `ඒ`, `ඓ`, `ඕ`, `ඖ`, etc.).
   - Builds OpenType `GSUB` (`ccmp`, `rphf`, `vatu`, `akhn`, `abvs`, `blws`) and `GDEF` v1.0 tables, including the `රු / රූ / ක්‍රු / ක්‍රූ` (`blws`) contextual rule.
2. **Legacy Sinhala Unicode fonts (`UN-*` → `UNI-*`)**:
   - Repairs `රු / රූ / ක්‍රු / ක්‍රූ` OpenType shaping, truncated 10-byte `GDEF` headers, missing `DFLT` script records, and `OS/2` Sinhala UnicodeRange bits.
3. **Web UI & Standalone macOS App**:
   - `sinhala_font_converter_gui.py` provides a local browser UI with native macOS Finder file/folder pickers and **Old Font Status Preview** (encoding, `cmap`, `GDEF`, `GSUB / රු` status, and live `@font-face` rendering).

## Quick Start

```bash
pip install -r requirements.txt

# CLI: auto-detect and convert legacy (FM/DL/ISI) or UN-* fonts
python3 fix_un_sinhala_fonts.py /path/to/fonts -o ./fixed_uni

# Launch GUI
python3 sinhala_font_converter_gui.py
```

## Build Standalone macOS `.app`

```bash
pip install pyinstaller
pyinstaller --noconfirm --clean --windowed --onedir \
  --name "Sinhala Font Converter" \
  --add-data "fix_un_sinhala_fonts.py:." \
  --hidden-import "fix_un_sinhala_fonts" \
  sinhala_font_converter_gui.py
```
