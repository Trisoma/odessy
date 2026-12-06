import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

const desktopTutorial = 'https://trisoma.github.io/odessy/GOLDEN_PATH.html';
const desktopDocumentation = 'https://trisoma.github.io/odessy/';
const desktopIssues = 'https://github.com/Trisoma/odessy/issues';

class DesktopMenuBar extends StatefulWidget {
  const DesktopMenuBar({
    super.key,
    required this.onSidebar,
    required this.sidebarLabel,
    required this.onNavigate,
    this.openLink,
    this.handoffsAvailable = true,
  });

  final bool handoffsAvailable;
  final VoidCallback? onSidebar;
  final String sidebarLabel;
  final ValueChanged<String> onNavigate;
  final Future<bool> Function(Uri)? openLink;

  @override
  State<DesktopMenuBar> createState() => _DesktopMenuBarState();
}

class _DesktopMenuBarState extends State<DesktopMenuBar> {
  Future<void> _open(String address) async {
    final uri = Uri.parse(address);
    try {
      if (await (widget.openLink?.call(uri) ??
          launchUrl(uri, mode: LaunchMode.externalApplication))) {
        return;
      }
    } on Exception {
      // The desktop may not have a browser registered for HTTPS.
    }
    if (!mounted) return;
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text('Could not open $address')));
  }

  MenuItemButton _item(String label, VoidCallback? run, {IconData? icon}) =>
      MenuItemButton(
        key: ValueKey('menu-$label'),
        onPressed: run,
        leadingIcon: icon == null ? null : Icon(icon, size: 17),
        child: Text(label),
      );

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return MenuBar(
      style: MenuStyle(
        elevation: const WidgetStatePropertyAll(0),
        padding: const WidgetStatePropertyAll(EdgeInsets.zero),
        backgroundColor: const WidgetStatePropertyAll(Colors.transparent),
        shape: const WidgetStatePropertyAll(RoundedRectangleBorder()),
      ),
      children: [
        for (final menu in <(String, List<Widget>)>[
          (
            'View',
            [
              _item(
                widget.sidebarLabel,
                widget.onSidebar,
                icon: Icons.view_sidebar_outlined,
              ),
              _item(
                'Activity & usage',
                () => widget.onNavigate('Activity & usage'),
                icon: Icons.insights_outlined,
              ),
              _item(
                'Jobs',
                () => widget.onNavigate('Jobs'),
                icon: Icons.work_outline,
              ),
              if (widget.handoffsAvailable)
                _item(
                  'Handoffs',
                  () => widget.onNavigate('Handoffs'),
                  icon: Icons.swap_horiz,
                ),
            ],
          ),
          (
            'Help',
            [
              _item(
                'Tutorial',
                () => _open(desktopTutorial),
                icon: Icons.school_outlined,
              ),
              _item(
                'Online documentation',
                () => _open(desktopDocumentation),
                icon: Icons.menu_book_outlined,
              ),
              _item(
                'GitHub issues',
                () => _open(desktopIssues),
                icon: Icons.bug_report_outlined,
              ),
            ],
          ),
        ])
          SubmenuButton(
            style: ButtonStyle(
              minimumSize: const WidgetStatePropertyAll(Size(0, 36)),
              padding: const WidgetStatePropertyAll(
                EdgeInsets.symmetric(horizontal: 11),
              ),
              foregroundColor: WidgetStatePropertyAll(
                theme.colorScheme.onSurfaceVariant,
              ),
              textStyle: WidgetStatePropertyAll(theme.textTheme.labelLarge),
            ),
            menuChildren: menu.$2,
            child: Text(menu.$1),
          ),
      ],
    );
  }
}
