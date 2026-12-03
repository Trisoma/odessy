# Shared design refresh

**Developer Preview · v0.5.0-alpha — source preview, December 3, 2026**

These captures show the production Flutter shell after a pass over the shared
design system: one type ramp, one radius scale, semantic status color and a
visible keyboard focus ring. They supersede the affected states in
[SSH connections, saved chats and compact inspector](../ssh-history-inspector/README.md)
and in the `right-inspector-20261117` folder beside it.
Everything else in the gallery still shows the earlier build.

They are actual renders of production widgets with deterministic test APIs and
bundled fonts. No connected service, live device, installed package or human
acceptance is claimed. The window chrome in these captures is the DEMO fixture.

| State | Capture |
| --- | --- |
| Conversation, 1600 px | [1600](conversation-1600.png) |
| Conversation, 1182 px | [1182](conversation-1182.png) |
| Conversation, 960 px | [960](conversation-960.png) |
| Conversation, 720 px | [720](conversation-720.png) |
| Right inspector, 1600 px | [1600](right-inspector-1600.png) |
| Right inspector, 1182 px | [1182](right-inspector-1182.png) |
| Right inspector, 960 px | [960](right-inspector-960.png) |
| Right inspector, 720 px | [720](right-inspector-720.png) |
| Narrow layout, text scale 1.0 | [720 × 900](narrow-inspector-scale-1.0.png) |
| Narrow layout, text scale 1.3 | [720 × 900](narrow-inspector-scale-1.3.png) |
| Narrow layout, text scale 1.6 | [720 × 900](narrow-inspector-scale-1.6.png) |
| Saved chat opened directly | [Conversation](saved-chat.png) |
| Right-click management menu | [Conversation actions](chat-context-menu.png) |

## What the pass changed on screen

- **Status badge.** The window badge is now a shared widget
  (`apps/desktop/lib/widgets/status_badge.dart`) that resolves its own color
  from the scheme. Connected, demo and offline each keep at least 6.1:1 against
  their tint in light mode and 9.5:1 in dark, and the label is 10 px instead of
  9 px, Apple's minimum for desktop text.
- **Focus ring.** Text fields, including the ones in Settings and the SSH forms,
  draw a 2 px primary edge while focused and keep a tinted fill at rest, so
  keyboard focus is visible without boxing every in-line selector.
- **Chrome.** The desktop sidebar toggle uses the sidebar glyph instead of a
  hamburger, which stays reserved for the drawer at narrow widths. The frosted
  sidebar now takes its colors from the scheme instead of a second palette.
- **Type and shape.** `bodyLarge` (15), `titleSmall`, `headlineSmall` and
  `labelSmall` are defined so screens stop inventing sizes; titles track tighter
  and small labels wider. Chips, controls, cards and floating surfaces now share
  one radius scale (6 / 10 / 14 / 20) instead of two parallel ones.
- **Secondary text.** Hint and helper lines that used `Colors.grey` (2.8:1 on
  white) use `onSurfaceVariant` (6.6:1).
- **The brand in one place.** The pixel boat is the one memorable element this
  product has, and it was hard-coded blue (`#5b8def`) while the accent is teal.
  It now takes `ColorScheme.primary`, and the same mark — riding a slow swell —
  replaces the generic spinner in "Working on your request…". The swell stops
  under reduced motion; the boat stays.
- **One log grid.** Every entry shares a 22 px mark gutter and a 12 px channel,
  with the name and its copy action side by side. Your own turn stays on the
  trailing edge, because alignment already carries who spoke. Tool output sits
  on its own inset surface, so a recorded result never reads as the assistant
  speaking. Prose uses `OdessyTokens.readingHeight` (1.6) in every entry.

## Recreating these images

From `apps/desktop`, with a resolved Flutter cache:

```powershell
$env:ODESSY_FIX_CAPTURE_DIR = (Resolve-Path ../../docs/view/design-refresh-20261203).Path
flutter test --no-pub test/saved_chat_navigation_test.dart test/ssh_connection_test.dart test/agent_basics_layout_test.dart
```

Window widths are 1600, 1182, 960 and 720 at 900–1050 px tall, device pixel
ratio 1, dark theme. `manifest.json` records the image and source hashes, the
base commit and the exact command. The settings, devices and workspace galleries
were not re-captured by this pass; treat them as reference for the previous build.
These images show resting states: the bobbing boat only appears while a turn runs,
so no capture here proves the motion.
