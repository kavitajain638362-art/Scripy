# Scripy typography

The original Scripy copy is restored. The artwork reference supplies the lettering treatment, not replacement wording.

- Heading asset: `assets/scripy-wordmark.png`, generated with the built-in image generation tool from the supplied pink start-menu reference. This is a reference-style wordmark, not an identification of the unknown title typeface in the JPG.
- Pixel menu font: [Press Start 2P, official Google Fonts source](https://github.com/google/fonts/tree/main/ofl/pressstart2p). Bundled as `assets/fonts/PressStart2P-Regular.ttf` with `pressstart2p-OFL.txt`.
- Techno section font: [Audiowide, official Google Fonts source](https://github.com/google/fonts/tree/main/ofl/audiowide). Bundled as `assets/fonts/Audiowide-Regular.ttf` with `audiowide-OFL.txt`.
- Windows loads the bundled faces only into this application process. Normal result text retains a readable UI font.

## Final generation prompt

```text
Use case: logo-brand.
Asset type: transparent typographic wordmark for an existing desktop app.
Image 1 is a typography style reference only. Closely study the large pink WELCOME lettering, not its content.
Create ONLY the word "SCRIPY" (S C R I P Y), in one centered horizontal line, matching the reference's actual letter styling: extremely wide chunky rounded rectangular techno glyphs, a mild forward slant, flat squared geometric cuts, horizontal inset grooves / fine scanline stripes across the pink front faces, pale bubblegum-pink top bevel highlights, stacked darker rose-pink extrusion extending downwards, subtle analog grain. The reference looks like a 1990s/early-2000s arcade start-menu title, NOT ordinary Arial bold italic, NOT thin neon outlines, NOT script lettering, NOT shiny metallic chrome.
The text must read SCRIPY exactly. Preserve the recognizable S, C, R, I, P, Y shapes in this same rounded block display style. Strong legibility. Small dark gaps / horizontal cuts within each letter as in WELCOME. Letter proportions and shallow 3D depth should feel like the same typeface and surface finish as the provided WELCOME word.
Genuinely transparent background, no background color, no checkerboard baked into pixels, no landscape, no stars, no icons, no extra text, no borders, no watermark. Full word fully visible with modest transparent margins. Wide banner composition, word fills most width, front-facing with only the reference's slight slant and extrusion. This asset is placed over an existing dark burgundy UI, so keep shadows compact and do not add a large glow.
```
