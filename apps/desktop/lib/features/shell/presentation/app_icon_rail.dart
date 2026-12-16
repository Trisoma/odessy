import 'package:flutter/material.dart';

import '../../../app/theme.dart';
import '../../../widgets/pixel_boat.dart';
import 'device_sidebar.dart';

/// The five labeled entry points beside the chat and workspace sidebar.
class AppIconRail extends StatelessWidget {
  const AppIconRail({
    super.key,
    required this.destinations,
    required this.onSettings,
    this.settingsSelected = false,
    this.navigationFocus,
    this.sidebarButton,
  });
  final Widget? sidebarButton;
  final List<SidebarDestination> destinations;
  final VoidCallback onSettings;
  final bool settingsSelected;
  final Map<String, FocusNode>? navigationFocus;

  Widget _button(BuildContext context, SidebarDestination item) {
    final focus = navigationFocus?.putIfAbsent(
      item.label,
      () => FocusNode(debugLabel: 'Navigation: ${item.label}'),
    );
    final label = item.label == 'Assistant' ? 'Chat' : item.label;
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final mutedSelection =
        theme.extension<OdessySurfaceStyle>()?.texture.isRacingGreen == true &&
            !MediaQuery.highContrastOf(context);
    final actions = mutedSelection
        ? const VoyageActions(Color(0xff29463a), Color(0xff335347),
            Color(0xff233c31), Color(0xffd3e8da))
        : theme.extension<VoyageActions>();
    final selectedStyle = item.selected
        ? actions?.filled(
            scheme,
            reduceMotion: MediaQuery.disableAnimationsOf(context),
          )
        : null;
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 2),
      child: Semantics(
        selected: item.selected,
        child: TextButton(
          key: ValueKey('nav-${item.label}'),
          focusNode: focus,
          style: (selectedStyle ??
                  TextButton.styleFrom(
                    foregroundColor: item.selected
                        ? scheme.onSecondaryContainer
                        : scheme.onSurfaceVariant,
                    backgroundColor:
                        item.selected ? scheme.secondaryContainer : null,
                  ))
              .copyWith(
            shape: WidgetStatePropertyAll(
              RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(10),
              ),
            ),
            padding: const WidgetStatePropertyAll(
              EdgeInsets.symmetric(vertical: 6, horizontal: 1),
            ),
            minimumSize: const WidgetStatePropertyAll(
              Size(double.infinity, 52),
            ),
          ),
          onPressed: item.onTap == null
              ? null
              : () {
                  focus?.requestFocus();
                  FocusManager.instance.applyFocusChangesIfNeeded();
                  item.onTap!();
                },
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (item.label == 'Assistant')
                Builder(
                  builder: (context) => ExcludeSemantics(
                    child: PixelBoat(
                      size: 20,
                      color: IconTheme.of(context).color,
                    ),
                  ),
                )
              else
                Icon(item.icon, size: 20),
              const SizedBox(height: 3),
              Text(
                label,
                textAlign: TextAlign.center,
                style: const TextStyle(fontSize: 10, height: 1.05),
              ),
            ],
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) => SizedBox(
        key: const Key('app-icon-rail'),
        width: 80,
        child: Material(
          color: Theme.of(context).colorScheme.surfaceContainerLow,
          child: SafeArea(
            child: Column(
              children: [
                if (sidebarButton != null) sidebarButton!,
                const SizedBox(height: 6),
                Expanded(
                  child: SingleChildScrollView(
                    child: Column(
                      children: [
                        for (final item in destinations) _button(context, item),
                      ],
                    ),
                  ),
                ),
                _button(
                  context,
                  SidebarDestination(
                    label: 'Settings',
                    icon: Icons.settings_outlined,
                    selected: settingsSelected,
                    onTap: onSettings,
                  ),
                ),
                const SizedBox(height: 8),
              ],
            ),
          ),
        ),
      );
}
