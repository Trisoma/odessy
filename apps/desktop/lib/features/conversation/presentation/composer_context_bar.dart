import 'package:flutter/material.dart';
import 'chat_device_status.dart';

/// Connection status and workspace context beside the composer.
class ComposerContextBar extends StatelessWidget {
  const ComposerContextBar({
    super.key,
    this.deviceControl,
    this.workspacePath,
    this.onOpenWorkspace,
  });

  final Widget? deviceControl;
  final String? workspacePath;
  final VoidCallback? onOpenWorkspace;

  String get _workspaceName {
    final path = workspacePath?.trim();
    if (path == null || path.isEmpty) return 'Workspace';
    final parts = path.split(RegExp(r'[/\\]+')).where((p) => p.isNotEmpty);
    return parts.isEmpty ? path : parts.last;
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final buttonStyle = TextButton.styleFrom(
      foregroundColor: scheme.onSurfaceVariant,
      disabledForegroundColor: scheme.onSurfaceVariant,
      minimumSize: const Size(0, 32),
      tapTargetSize: MaterialTapTargetSize.shrinkWrap,
      padding: const EdgeInsets.symmetric(horizontal: 10),
      textStyle: Theme.of(context).textTheme.bodySmall,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
    );
    return Stack(
      key: const Key('composer-context-bar'),
      clipBehavior: Clip.none,
      children: [
        Positioned.fill(
          bottom: -10,
          child: DecoratedBox(
            decoration: BoxDecoration(
              color: scheme.surfaceContainerLow,
              borderRadius:
                  const BorderRadius.vertical(top: Radius.circular(14)),
              border: Border.all(color: scheme.outlineVariant),
            ),
          ),
        ),
        Container(
          width: double.infinity,
          constraints: const BoxConstraints(minHeight: 34),
          padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 2),
          child: TextButtonTheme(
            data: TextButtonThemeData(style: buttonStyle),
            child: LayoutBuilder(
                builder: (context, box) => Wrap(
                      spacing: 2,
                      runSpacing: 2,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        deviceControl ??
                            const ChatDeviceStatus(
                                devices: [], connected: false),
                        Tooltip(
                          message: workspacePath == null
                              ? 'The service has not reported a workspace.'
                              : '$workspacePath\nOpen workspace files',
                          child: TextButton(
                            key: const Key('composer-workspace'),
                            onPressed:
                                workspacePath == null ? null : onOpenWorkspace,
                            child:
                                Row(mainAxisSize: MainAxisSize.min, children: [
                              const Icon(Icons.folder_outlined, size: 16),
                              const SizedBox(width: 6),
                              Flexible(
                                  child: ConstrainedBox(
                                constraints: BoxConstraints(
                                  maxWidth: box.maxWidth < 400 ? 120 : 220,
                                ),
                                child: Text(_workspaceName,
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis),
                              )),
                              if (workspacePath != null &&
                                  onOpenWorkspace != null) ...[
                                const SizedBox(width: 4),
                                const Icon(Icons.expand_more, size: 14),
                              ],
                            ]),
                          ),
                        ),
                      ],
                    )),
          ),
        ),
      ],
    );
  }
}
