import 'package:flutter/material.dart';
import 'package:odessy_client/odessy_client.dart';
import '../controllers/plugins_controller.dart';

class PluginsPage extends StatefulWidget {
  const PluginsPage({super.key, required this.api});
  final OdessyApi api;
  @override
  State<PluginsPage> createState() => _PluginsPageState();
}

class _PluginsPageState extends State<PluginsPage> {
  late PluginsController controller;
  final query = TextEditingController();
  bool discover = true;

  PluginsController _create() {
    final api = widget.api;
    return PluginsController(api is PluginsApi ? api as PluginsApi : null)
      ..search('');
  }

  @override
  void initState() {
    super.initState();
    controller = _create();
  }

  @override
  void didUpdateWidget(PluginsPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.api, widget.api)) {
      controller.dispose();
      controller = _create();
    }
  }

  @override
  void dispose() {
    controller.dispose();
    query.dispose();
    super.dispose();
  }

  List<Json> get installed =>
      (controller.inventory['items'] as List? ?? const []).cast<Json>();

  String _title(Json plugin) {
    final title = plugin['title'];
    if (title is String && title.isNotEmpty) return title;
    final name = '${plugin['name']}'.split('/').last;
    final words = name.replaceFirst(RegExp(r'^dsh-(plugin-)?'), '').split('-');
    return words
        .map((word) => word.isEmpty
            ? word
            : '${word[0].toUpperCase()}${word.substring(1)}')
        .join(' ');
  }

  Future<void> _confirm(Json plugin, String action) async {
    final verb = action == 'install'
        ? 'Install'
        : action == 'enable'
            ? 'Enable'
            : 'Disable';
    final accepted = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
              title: Text('$verb ${_title(plugin)}?'),
              content: Text(action == 'install'
                  ? 'Download ${plugin['name']} ${plugin['version']} from npm. Its native code runs with Harness permissions. Only install plugins you trust.\n\nChanges apply to new Harness chats. Existing chats keep their loaded plugins.'
                  : 'Changes apply to new Harness chats. Close and reopen existing chats to use the updated plugin list. Package files are retained.'),
              actions: [
                TextButton(
                    onPressed: () => Navigator.pop(context, false),
                    child: const Text('Cancel')),
                FilledButton(
                    onPressed: () => Navigator.pop(context, true),
                    child: const Text('Confirm')),
              ],
            ));
    if (accepted == true && mounted) {
      await controller.mutate(
          '${plugin['name']}', '${plugin['version']}', action);
    }
  }

  Future<void> _details(Json plugin) async {
    final c = controller;
    final request = c.select('${plugin['name']}', '${plugin['version']}');
    await showDialog<void>(
        context: context,
        builder: (dialogContext) => AnimatedBuilder(
              animation: c,
              builder: (context, _) {
                final detail = c.detail;
                final matches =
                    installed.where((p) => p['name'] == plugin['name']);
                final record = matches.isEmpty ? null : matches.first;
                final action = record == null
                    ? 'install'
                    : record['enabled'] == true
                        ? 'disable'
                        : 'enable';
                final label = record == null
                    ? 'Install plugin'
                    : record['enabled'] == true
                        ? 'Disable'
                        : 'Enable';
                return AlertDialog(
                  title: Row(children: [
                    Expanded(child: Text(_title(plugin))),
                    IconButton(
                        tooltip: 'Close details',
                        onPressed: () => Navigator.pop(dialogContext),
                        icon: const Icon(Icons.close, size: 20))
                  ]),
                  content: SizedBox(
                      width: 520,
                      child: SingleChildScrollView(
                          child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              mainAxisSize: MainAxisSize.min,
                              children: [
                            SelectableText(
                                '${plugin['name']} · ${plugin['version']}',
                                style: Theme.of(context).textTheme.bodySmall),
                            const SizedBox(height: 20),
                            if (c.loading)
                              const LinearProgressIndicator()
                            else ...[
                              SelectableText(
                                  '${detail['description'] ?? plugin['description'] ?? ''}'),
                              const SizedBox(height: 24),
                              Text('Compatibility',
                                  style:
                                      Theme.of(context).textTheme.titleSmall),
                              const SizedBox(height: 8),
                              Text(
                                  '${detail['compatibility'] ?? 'Details unavailable.'}'),
                              const SizedBox(height: 16),
                              Text(
                                  'Odessy runtime: DSH ${c.inventory['runtime'] ?? 'unknown'}'),
                              Text(
                                  'Required runtime: ${detail['required_runtime'] ?? 'Not declared'}'),
                              Text(
                                  'License: ${detail['license'] ?? 'Not declared'}'),
                              const SizedBox(height: 16),
                              const Text(
                                  'Profile changes apply to new Harness chats. Close and reopen existing chats after enabling or disabling a plugin.'),
                              if (record != null)
                                Padding(
                                    padding: const EdgeInsets.only(top: 12),
                                    child: Text(record['enabled'] == true
                                        ? 'Enabled for new Harness chats'
                                        : 'Disabled for new Harness chats')),
                            ],
                            if (c.error.isNotEmpty)
                              Padding(
                                  padding: const EdgeInsets.only(top: 16),
                                  child: Text(c.error,
                                      style: TextStyle(
                                          color: Theme.of(context)
                                              .colorScheme
                                              .error))),
                          ]))),
                  actions: [
                    if (c.busy)
                      const Padding(
                          padding: EdgeInsets.all(12),
                          child: SizedBox.square(
                              dimension: 20,
                              child:
                                  CircularProgressIndicator(strokeWidth: 2))),
                    FilledButton(
                        onPressed: !c.busy &&
                                !c.loading &&
                                (record != null ||
                                    detail['installable'] == true)
                            ? () => _confirm(record ?? detail, action)
                            : null,
                        child: Text(label)),
                  ],
                );
              },
            ));
    await request;
  }

  Widget _entry(Json plugin) {
    final theme = Theme.of(context);
    final matches = installed.where((p) => p['name'] == plugin['name']);
    final record = matches.isEmpty ? null : matches.first;
    return Material(
        color: Colors.transparent,
        borderRadius: BorderRadius.circular(12),
        child: InkWell(
          borderRadius: BorderRadius.circular(12),
          onTap: controller.busy ? null : () => _details(plugin),
          child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 18, horizontal: 12),
              child:
                  Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Container(
                    width: 44,
                    height: 44,
                    decoration: BoxDecoration(
                        color: theme.colorScheme.surfaceContainerHigh,
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(
                            color: theme.colorScheme.outlineVariant
                                .withValues(alpha: .5))),
                    child: Icon(Icons.extension_outlined,
                        size: 22, color: theme.colorScheme.onSurfaceVariant)),
                const SizedBox(width: 14),
                Expanded(
                    child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                      Text(_title(plugin),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.titleSmall),
                      const SizedBox(height: 5),
                      Text('${plugin['description'] ?? plugin['name']}',
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.bodySmall?.copyWith(
                              color: theme.colorScheme.onSurfaceVariant,
                              height: 1.5)),
                      if (record != null)
                        Padding(
                            padding: const EdgeInsets.only(top: 6),
                            child: Text(
                                record['enabled'] == true
                                    ? 'Enabled'
                                    : 'Disabled',
                                style: theme.textTheme.labelSmall?.copyWith(
                                    color:
                                        theme.colorScheme.onSurfaceVariant))),
                    ])),
                const SizedBox(width: 8),
                Padding(
                    padding: const EdgeInsets.only(top: 10),
                    child: Icon(Icons.chevron_right,
                        size: 18, color: theme.colorScheme.onSurfaceVariant)),
              ])),
        ));
  }

  Widget _message(IconData icon, String title, String description) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 64, horizontal: 24),
        child: Column(children: [
          Icon(icon,
              size: 32, color: Theme.of(context).colorScheme.onSurfaceVariant),
          const SizedBox(height: 16),
          Text(title, style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 8),
          Text(description,
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.bodySmall)
        ]),
      );

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
      animation: controller,
      builder: (context, _) {
        final c = controller;
        final theme = Theme.of(context);
        final rows = discover ? c.items : installed;
        return LayoutBuilder(builder: (context, constraints) {
          final gutter = constraints.maxWidth < 600 ? 20.0 : 40.0;
          return Align(
              alignment: Alignment.topCenter,
              child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 1080),
                  child: CustomScrollView(slivers: [
                    SliverPadding(
                        padding: EdgeInsets.fromLTRB(gutter, 30, gutter, 0),
                        sliver: SliverToBoxAdapter(
                            child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                              Row(children: [
                                Expanded(
                                    child: Text('Add tools to your chats',
                                        style: theme.textTheme.titleLarge)),
                                IconButton(
                                    tooltip: 'Runtime and profile',
                                    icon: const Icon(Icons.info_outline,
                                        size: 20),
                                    onPressed: () => showDialog<void>(
                                        context: context,
                                        builder: (context) =>
                                            AlertDialog(
                                                title: const Text(
                                                    'Plugin runtime'),
                                                content: Text(
                                                    'Runtime: DSH ${c.inventory['runtime'] ?? 'unknown'}\nProfile: ${c.inventory['profile'] ?? 'unknown'}\n\nBrowsing reads npm catalog metadata. Installing downloads native code only after confirmation. Changes apply to new Harness chats; close and reopen existing chats after changes.'),
                                                actions: [
                                                  TextButton(
                                                      onPressed: () =>
                                                          Navigator.pop(
                                                              context),
                                                      child: const Text('Done'))
                                                ])))
                              ]),
                              const SizedBox(height: 8),
                              Text('Extend Odessy with third-party plugins.',
                                  style: theme.textTheme.bodyMedium?.copyWith(
                                      color:
                                          theme.colorScheme.onSurfaceVariant)),
                              const SizedBox(height: 24),
                              Row(children: [
                                Expanded(
                                    child: Align(
                                        alignment: Alignment.centerLeft,
                                        child: SegmentedButton<bool>(
                                            showSelectedIcon: false,
                                            segments: const [
                                              ButtonSegment(
                                                  value: false,
                                                  label: Text('Installed')),
                                              ButtonSegment(
                                                  value: true,
                                                  label: Text('Discover'))
                                            ],
                                            selected: {discover},
                                            onSelectionChanged: c.busy
                                                ? null
                                                : (value) => setState(() =>
                                                    discover = value.first)))),
                                IconButton(
                                    tooltip: 'Refresh plugins',
                                    onPressed:
                                        c.busy || c.loading || c.api == null
                                            ? null
                                            : () => c.search(query.text),
                                    icon: const Icon(Icons.refresh, size: 21)),
                              ]),
                              if (discover) ...[
                                const SizedBox(height: 24),
                                ConstrainedBox(
                                    constraints:
                                        const BoxConstraints(maxWidth: 640),
                                    child: TextField(
                                        controller: query,
                                        enabled: !c.busy && c.api != null,
                                        decoration: InputDecoration(
                                            hintText: 'Search plugins',
                                            prefixIcon: const Icon(Icons.search,
                                                size: 20),
                                            isDense: true,
                                            border: OutlineInputBorder(
                                                borderRadius:
                                                    BorderRadius.circular(12)),
                                            suffixIcon: IconButton(
                                                tooltip: 'Submit plugin search',
                                                onPressed: c.busy ||
                                                        c.loading ||
                                                        c.api == null
                                                    ? null
                                                    : () =>
                                                        c.search(query.text),
                                                icon: const Icon(
                                                    Icons.arrow_forward,
                                                    size: 18))),
                                        onSubmitted: c.search)),
                              ],
                              const SizedBox(height: 28),
                              if (c.notice.isNotEmpty)
                                Padding(
                                    padding: const EdgeInsets.only(bottom: 16),
                                    child: Text(c.notice,
                                        style: theme.textTheme.bodySmall)),
                              if (c.error.isNotEmpty)
                                Padding(
                                    padding: const EdgeInsets.only(bottom: 16),
                                    child: Text(c.error,
                                        style: TextStyle(
                                            color: theme.colorScheme.error))),
                              if (c.loading)
                                const LinearProgressIndicator(minHeight: 2),
                              if (rows.isNotEmpty)
                                Text(
                                    discover
                                        ? (c.sourceLabel.isEmpty
                                            ? 'Community catalog'
                                            : c.sourceLabel)
                                        : 'Your plugins',
                                    style: theme.textTheme.titleSmall),
                              const SizedBox(height: 8),
                            ]))),
                    if (c.api == null)
                      SliverToBoxAdapter(
                          child: _message(
                              Icons.cloud_off_outlined,
                              'Connect to browse plugins',
                              'Connect to a live local Odessy service to browse plugins. Demo mode never installs plugins.'))
                    else if (rows.isEmpty && !c.loading)
                      SliverToBoxAdapter(
                          child: _message(
                              Icons.extension_outlined,
                              discover
                                  ? 'No plugins found'
                                  : 'No plugins installed',
                              discover
                                  ? 'Try another search or an exact npm package name.'
                                  : 'Open Discover to find tools for your next chat.'))
                    else
                      SliverPadding(
                          padding: EdgeInsets.fromLTRB(
                              gutter - 12, 0, gutter - 12, 40),
                          sliver: SliverLayoutBuilder(
                              builder: (context, constraints) {
                            final columns =
                                constraints.crossAxisExtent >= 760 ? 2 : 1;
                            final count = (rows.length / columns).ceil();
                            return SliverList.builder(
                                itemCount: count,
                                itemBuilder: (context, index) => columns == 1
                                    ? _entry(rows[index])
                                    : Row(
                                        crossAxisAlignment:
                                            CrossAxisAlignment.start,
                                        children: [
                                            Expanded(
                                                child: _entry(rows[index * 2])),
                                            const SizedBox(width: 28),
                                            Expanded(
                                                child: index * 2 + 1 <
                                                        rows.length
                                                    ? _entry(
                                                        rows[index * 2 + 1])
                                                    : const SizedBox.shrink())
                                          ]));
                          })),
                  ])));
        });
      });
}
