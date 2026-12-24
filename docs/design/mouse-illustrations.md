# Model-specific mouse illustrations — feasibility

**Status:** investigation only. No model-specific artwork or asset library is
added in this pass.

## Current state

The Overview already draws an original, model-neutral mouse in code using Cairo
(`MouseIllustration` in [ui.py](../../atk_control/ui.py)). The drawing scales
with the widget and keeps the same silhouette, wheel and button details for
every model. The disconnected screen uses the desktop's `input-mouse` theme
icon. There are no third-party mouse photographs or product renders in the
repository.

ATK Control currently names 231 mouse identities, of which seven are verified
and the rest are experimental, read-only or HUB-label entries. Several
identities share a shell or differ only in firmware or receiver pairing.

## Options

| Approach | Fit | Main cost |
| --- | --- | --- |
| Keep the current model-neutral drawing | No licensing or maintenance cost; always has a fallback | Does not show distinctive button layouts |
| Small family set of original vector silhouettes keyed by model family | Distinguishes the common verified shapes without pretending every HUB label has unique art | One-time illustration and mapping work; needs light/dark and scaling checks |
| Artwork per identity (231+) | High coverage claim, low actual value because many entries share the same shell | Asset management, mapping gaps, visual review and licensing review |
| Manufacturer renders or product photos | Looks closest to retail material | Copyright and trademark clearance is required for each image; redistributing them with an MIT-licensed app is not appropriate without explicit permission |
| Downloaded store or community artwork | Cheap to source | Unclear ownership, inconsistent quality, and the scanner's no-network-artwork rule would be broken |

Original vector drawings made for this project have the clearest license path.
Manufacturer artwork would need written permission and attribution or would
need to remain a local, user-supplied image. Game box art is likewise not
covered by the project licence.

## Technical shape

A family-based implementation would:

1. Add a small optional illustration key to the model/family data, with `generic`
   as the only required value.
2. Draw a handful of original silhouettes (for example right-handed shell,
   left/right button layout, symmetric shell, multiple side-button clusters)
   rather than one asset per CID/MID.
3. Use scalable vector or Cairo geometry, so fractional scaling stays crisp and
   packaging needs no new dependency.
4. Choose drawing colours from the current theme (or provide a light and a dark
   variant), with the existing generic drawing as the fallback for unknown,
   HUB-only and read-only identities.
5. Add asset-free unit tests for mapping and fallback, plus screenshot checks at
   light/dark themes and the minimum window size. Missing artwork must never
   blank the hero.

The packaging impact would be small for a handful of vectors, but every asset
adds an ownership record, a visual review and a download-free build step. The
current Overview skeleton should not be replaced with a bitmap or a large
artwork directory.

## Recommendation

Keep the current generic illustration for this release. If the owner wants
model-specific art, start with a small original-vector family set covering only
the verified models, review each silhouette and colour variant, and retain the
generic fallback. A per-model asset library is not justified for 0.11.0.
