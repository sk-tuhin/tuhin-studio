# Resource library

Fonts (and later music, sound effects and icons) that every video can use.
Part of Tuhin Studio by SK Tuhin Islam.

## Layout

```
library/
  core/                       a pack: shipped with the plugin, free to use
    pack.yaml                 id, name, version, license
    fonts/
      montserrat/             one folder per resource; folder name = id
        resource.yaml         what it is, when to use it, its files, its license
        Montserrat-Regular.ttf
        Montserrat-Bold.ttf
        OFL.txt
```

A workspace can add its own resources in `resources/fonts/<id>/` with the
same `resource.yaml`. A workspace resource with the same id as a pack's
replaces it. The workspace chooses its packs in `sk.project.yaml`
(`packs: [core]`).

## resource.yaml for a font

```yaml
schema_version: 1
id: montserrat                # lowercase words joined by '-', same as the folder
type: font
name: Montserrat
description: Wide geometric sans with strong bold and black weights.
family: Montserrat            # the family name inside the font files
category: sans-serif          # sans-serif | serif | monospace | display | handwriting
files:                        # one file per weight and style
  - {file: Montserrat-Regular.ttf, weight: 400, style: normal}
  - {file: Montserrat-Bold.ttf, weight: 700, style: normal}
mood: [confident, modern, bold]
best_for: [titles, headings, thumbnails]
avoid_for: [long paragraphs at small sizes]
features: []                  # equal-width-digits: numbers line up and do not jitter when counting
languages: [english]
license:
  id: OFL-1.1                 # packs need an open license; a workspace may use any
  file: OFL.txt
  source: https://fonts.google.com/specimen/Montserrat
```

## Rules for fonts

- **One file per weight**, never the variable kind (one file for all
  weights): it changes letter spacing with size on its own, and other tools
  (3D text, captions) often get only its default weight.
- **Size is never a file.** Every file draws sharp text at any size; sizes
  come from the text roles in the workspace style (`theme.text`).
- Weights useful in video: 400, 500/600, 700, 900. One italic for text and
  serif fonts. No thin or light weights: they break up on screen.
- When a video asks for a weight a font does not have, the nearest one is
  used (heavier for bold requests).

## Checking

`tuhin library check` opens every file and proves the config is right:
family name and weight match the file, it is not the variable kind, it draws
every English letter, digit and common sign, equal-width digits where
claimed, and the license file exists. `tuhin library preview` draws a sample
sheet of every font and weight.
