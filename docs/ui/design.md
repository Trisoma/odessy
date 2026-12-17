# Desktop visual foundation

Odessy uses restrained Flutter frosted material inspired by Apple's material hierarchy, not native Liquid Glass. Glass belongs to navigation and control chrome: sidebar, header and composer frame. Transcripts, approval details and settings fields retain readable opaque surfaces. Avoid stacked filters and per-card blur. GlassSurface clips its modest 10px filter to its own rounded bounds.

Use the shared spacing and radius tokens in `apps/desktop/lib/app/theme.dart`. For concentric corners, subtract the inset from the outer radius. Preserve visible focus, selectable text and text scaling; status must also have text or icons.

GlassSurface accepts an explicit reduceTransparency preference and automatically becomes opaque for high contrast or disabled animations. These signals do not detect every OS transparency preference; callers supply that preference where available. The opaque mode removes the filter entirely. Inspect both themes, large text, keyboard traversal and fallback modes in composed screens.

Use the [desktop guide](README.md) and [screen gallery](../view/README.md) for layout. Widgets consume typed client and controller state; shared widgets live in `apps/desktop/lib/widgets`. OpenClaw and DeepSeek Harness informed the separation of presentation from execution; they are not required by the visual foundation.

References: [Apple materials](https://developer.apple.com/design/human-interface-guidelines/materials), [Adopting Liquid Glass](https://developer.apple.com/documentation/technologyoverviews/adopting-liquid-glass). These are portable visual interpretations, not native API equivalence claims.

Tests in design_glass_test.dart cover light/dark clipping and opaque fallbacks for preference, high contrast and disabled animations.
