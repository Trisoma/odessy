import 'package:flutter/material.dart';

import '../app/theme.dart';
import 'glass_surface.dart';

/// Responsive settings rail. Forms and their draft ownership remain feature-owned.
class SettingsScaffold extends StatelessWidget {
  const SettingsScaffold(
      {super.key,
      required this.title,
      required this.description,
      required this.navigation,
      required this.compactNavigation,
      required this.child,
      this.breakpoint = 760,
      this.reduceTransparency = false});
  final String title, description;
  final Widget navigation, compactNavigation, child;
  final double breakpoint;
  final bool reduceTransparency;
  @override
  Widget build(BuildContext context) => LayoutBuilder(builder: (context, box) {
        final narrow = box.maxWidth < breakpoint;
        final body = SingleChildScrollView(
            key: const Key('settings-content-scroll'),
            padding: EdgeInsets.symmetric(
                horizontal: narrow ? 20 : 48, vertical: 32),
            child: Align(
                alignment: Alignment.topCenter,
                child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 930),
                    child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          if (narrow) ...[
                            Semantics(
                                header: true, child: const Text('Preferences')),
                            const SizedBox(height: 12),
                            compactNavigation,
                            const SizedBox(height: 24)
                          ],
                          Semantics(
                              header: true,
                              child: Text(title,
                                  style: Theme.of(context)
                                      .textTheme
                                      .headlineMedium)),
                          const SizedBox(height: 12),
                          Text(description,
                              style: Theme.of(context).voyageSubtitle),
                          const SizedBox(height: 28),
                          child,
                        ]))));
        if (narrow) return body;
        return Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          GlassSurface(
            key: const Key('settings-navigation-surface'),
            satin: true,
            radius: 0,
            reduceTransparency: reduceTransparency,
            child: navigation,
          ),
          Expanded(child: body),
        ]);
      });
}
