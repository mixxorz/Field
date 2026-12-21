# Field app icon

Original Field artwork, GPL-3.0-or-later. No fonts, stock assets or other apps’ artwork.
Run `python icons/generate.py` with an offline PySide6 environment to regenerate the
SVG and both native icon families. The optional preview it writes shows the
1024 px Mac fallback, then Mac and Windows rows at 128, 64, 32 and 16 px on
two backgrounds. View at 100% for pixel sizes. It does not simulate system effects.

- [Apple’s app icon guidance](https://developer.apple.com/design/human-interface-guidelines/app-icons/)
  and [Icon Composer](https://developer.apple.com/documentation/xcode/creating-your-app-icon-using-icon-composer):
  open Field.icon in Composer to edit the full-bleed background and material
  settings. Leave the vector foreground unmasked. With Xcode 26 selected,
  Universal 2 builds compile the catalog with actool before signing.
  The deployment target stays macOS 14. The multi-resolution
  Field.icns supplies legacy artwork with an inset, rounded-square footprint.
- Windows embeds Field.ico directly in Field.exe. Start Menu shortcuts
  inherit it from their target. The installer also uses it for Installed Apps.
