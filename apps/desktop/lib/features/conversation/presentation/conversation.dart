import 'package:odessy_client/odessy_client.dart'
    show AccessMode, DeviceJob, WorkspaceAttachmentApi;
import 'dart:async';

import 'package:flutter/material.dart';

import '../../../app/theme.dart';

import 'package:flutter/services.dart';

import '../../../app/session_controller.dart';
import '../../../app/readiness_controller.dart';
import '../../../widgets/pixel_boat.dart';
import '../controllers/voice_controller.dart';
import 'interaction_card.dart';
import 'message_content.dart';
import 'message_time.dart';
import 'composer_context_bar.dart';
import 'conversation_activity_wave.dart';
import 'device_progress.dart';
import '../controllers/device_results_controller.dart';
import '../../workspaces/controllers/workspace_inspector_controller.dart';

enum _SessionAction { details, refresh, compact }

class ConversationSessionMenu extends StatelessWidget {
  const ConversationSessionMenu({super.key, required this.controller});

  final DesktopSession controller;

  @override
  Widget build(BuildContext context) => PopupMenuButton<_SessionAction>(
        tooltip: 'Chat options',
        icon: const Icon(Icons.more_horiz, size: 20),
        itemBuilder: (_) => [
          const PopupMenuItem(
            value: _SessionAction.details,
            child: Text('Session details'),
          ),
          PopupMenuItem(
            value: _SessionAction.refresh,
            enabled: !controller.busy,
            child: const Text('Refresh session'),
          ),
          if (controller.session?.contextCompactionEnabled == true)
            PopupMenuItem(
              value: _SessionAction.compact,
              enabled: controller.canCompact,
              child:
                  Text(controller.compacting ? 'Compacting…' : 'Compact now'),
            ),
        ],
        onSelected: (action) {
          switch (action) {
            case _SessionAction.details:
              showDialog<void>(
                context: context,
                builder: (context) => AlertDialog(
                  title: const Text('Session details'),
                  content: SelectableText(
                    'Coordinator: ${controller.api.identity}',
                  ),
                  actions: [
                    TextButton(
                      onPressed: () => Navigator.pop(context),
                      child: const Text('Close'),
                    ),
                  ],
                ),
              );
            case _SessionAction.refresh:
              unawaited(controller.refresh());
            case _SessionAction.compact:
              unawaited(_compact(context));
          }
        },
      );

  Future<void> _compact(BuildContext context) async {
    String? message;
    try {
      message = switch (await controller.compactContext()) {
        'semantic-v1' => 'Older turns compacted.',
        'extractive-v1' =>
          'Model summary unavailable. Kept the extractive summary.',
        'none' => 'There are no older turns to compact yet.',
        'unavailable' =>
          'Model-written compaction is unavailable for this chat.',
        _ => null,
      };
    } catch (_) {
      message = 'Could not compact this chat.';
    }
    if (message != null && context.mounted) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
    }
  }
}

class ConversationPage extends StatefulWidget {
  const ConversationPage(
      {super.key,
      required this.controller,
      this.readiness,
      this.inspector,
      this.voice,
      this.draftController,
      this.onOpenModels,
      this.onOpenVoiceSettings,
      this.commandTarget,
      this.onOpenInspector,
      this.accessMode,
      this.accessModeDescription,
      this.supportedAccessModes = const [],
      this.onAccessModeChanged});
  final AccessMode? accessMode;
  final String? accessModeDescription;
  final List<AccessMode> supportedAccessModes;
  final ValueChanged<AccessMode>? onAccessModeChanged;
  final DesktopSession controller;
  final WorkspaceInspectorController? inspector;
  final ReadinessController? readiness;
  final VoiceController? voice;
  final TextEditingController? draftController;
  final VoidCallback? onOpenModels;
  final VoidCallback? onOpenVoiceSettings;
  final Widget? commandTarget;
  final void Function([InspectorPanel panel])? onOpenInspector;
  @override
  State<ConversationPage> createState() => _ConversationPageState();
}

class _ConversationPageState extends State<ConversationPage> {
  final deviceResults = DeviceResultsController();
  late TextEditingController input;
  final inputFocus = FocusNode(debugLabel: 'Message composer');
  final scroll = ScrollController();
  bool submitting = false, showLatest = false;
  Object? contentStamp;
  int scrollEpoch = 0;
  late VoiceController voice;
  bool _ownsVoice = false;

  void _bindVoice() {
    _ownsVoice = widget.voice == null;
    voice = widget.voice ?? VoiceController(widget.controller);
    voice.addListener(_voiceChanged);
  }

  @override
  void initState() {
    super.initState();
    input = widget.draftController ?? TextEditingController();
    input.addListener(_draftChanged);
    scroll.addListener(_scrolled);
    widget.controller.addListener(_sessionChanged);
    _bindVoice();
    contentStamp = _stamp();
    deviceResults.addListener(_deviceResultsChanged);
    deviceResults.observe(
      widget.controller.api,
      widget.controller.session,
      widget.controller.connected,
    );
  }

  @override
  void didUpdateWidget(covariant ConversationPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.draftController != widget.draftController) {
      input.removeListener(_draftChanged);
      if (oldWidget.draftController == null) input.dispose();
      input = widget.draftController ?? TextEditingController();
      input.addListener(_draftChanged);
    }
    if (oldWidget.controller != widget.controller ||
        oldWidget.voice != widget.voice) {
      voice.removeListener(_voiceChanged);
      if (_ownsVoice) voice.dispose();
      _bindVoice();
      oldWidget.controller.removeListener(_sessionChanged);
      widget.controller.addListener(_sessionChanged);
      contentStamp = _stamp();
      deviceResults.observe(
        widget.controller.api,
        widget.controller.session,
        widget.controller.connected,
      );
    }
  }

  Object _stamp() {
    final s = widget.controller.session;
    return (
      s?.id,
      s?.messages.length,
      s?.messages.lastOrNull?.text,
      s?.pending.length,
      s?.events.lastOrNull?.id,
    );
  }

  void _draftChanged() => setState(() {});
  void _voiceChanged() {
    if (mounted) setState(() {});
  }

  void _scrolled() {
    final next = scroll.hasClients && scroll.position.extentAfter > 80;
    if (next != showLatest) setState(() => showLatest = next);
  }

  void _deviceResultsChanged() {
    if (!mounted) return;
    final follow = scroll.hasClients && scroll.position.extentAfter < 80;
    setState(() {});
    if (follow) _latest();
  }

  void _sessionChanged() {
    deviceResults.observe(
      widget.controller.api,
      widget.controller.session,
      widget.controller.connected,
    );
    final next = _stamp();
    final follow = scroll.hasClients && scroll.position.extentAfter < 80;
    final changed = next != contentStamp;
    contentStamp = next;
    setState(() {});
    if (changed && follow) _latest();
  }

  void _latest() {
    final epoch = ++scrollEpoch;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      unawaited(_settleAtLatest(epoch));
    });
  }

  Future<void> _settleAtLatest(int epoch) async {
    // Lazy message layouts can revise the end position during the animation.
    for (var attempt = 0; attempt < 4; attempt++) {
      if (!mounted || !scroll.hasClients || epoch != scrollEpoch) return;
      if (MediaQuery.disableAnimationsOf(context)) {
        scroll.jumpTo(scroll.position.maxScrollExtent);
        await WidgetsBinding.instance.endOfFrame;
      } else {
        await scroll.animateTo(
          scroll.position.maxScrollExtent,
          duration: const Duration(milliseconds: 180),
          curve: Curves.easeOut,
        );
      }
      if (!mounted ||
          !scroll.hasClients ||
          epoch != scrollEpoch ||
          (scroll.position.extentAfter <= 1 &&
              !scroll.position.isScrollingNotifier.value)) {
        return;
      }
      await WidgetsBinding.instance.endOfFrame;
    }
  }

  bool get canSend {
    final c = widget.controller;
    return c.connected &&
        c.session != null &&
        !c.busy &&
        !c.stopping &&
        !c.promptBlocked &&
        !submitting &&
        c.session?.running != true &&
        input.text.trim().isNotEmpty;
  }

  Future<void> send() async {
    if (!canSend ||
        (input.value.composing.isValid && !input.value.composing.isCollapsed)) {
      return;
    }
    final text = input.text, c = widget.controller;
    setState(() => submitting = true);
    try {
      final owner = widget.inspector, sid = c.session?.id, api = c.api;
      final attachments = owner?.attachments.toList() ?? [];
      final contextText =
          attachments.isEmpty ? '' : await owner!.reviewedAttachmentText();
      if (!mounted ||
          !identical(c.api, api) ||
          c.session?.id != sid ||
          input.text != text ||
          !c.connected) {
        return;
      }
      final accepted = attachments.isNotEmpty && api is WorkspaceAttachmentApi
          ? await c.sendAttachments(
              text,
              attachments.map((a) => a.file).toList(),
            )
          : await c.send(contextText.isEmpty ? text : '$text\n\n$contextText');
      if (accepted) {
        for (final attachment in attachments) {
          if (owner!.attachments.any(
            (current) => identical(current, attachment),
          )) {
            owner.removeAttachment(attachment.file.path);
          }
        }
        if (!mounted) return;
        if (input.text == text) input.clear();
        _latest();
      }
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Attachment changed or is unavailable. Review it again; your draft is kept.',
            ),
          ),
        );
      }
    } finally {
      if (mounted) setState(() => submitting = false);
    }
  }

  @override
  void dispose() {
    widget.controller.removeListener(_sessionChanged);
    voice.removeListener(_voiceChanged);
    if (_ownsVoice) voice.dispose();
    input.removeListener(_draftChanged);
    scroll.removeListener(_scrolled);
    if (widget.draftController == null) input.dispose();
    deviceResults.dispose();
    inputFocus.dispose();
    scroll.dispose();
    super.dispose();
  }

  @override
  Widget build(
    BuildContext context,
  ) =>
      NotificationListener<ScrollStartNotification>(
        onNotification: (notification) {
          if (notification.dragDetails != null) scrollEpoch++;
          return false;
        },
        child: LayoutBuilder(
          builder: (context, box) {
            final inset = box.maxWidth < 600 ? 16.0 : 32.0;
            final compact = box.maxHeight < 600 ||
                (box.maxWidth < 600 &&
                    MediaQuery.textScalerOf(context).scale(14) > 20);
            final composer = Padding(
              padding: EdgeInsets.fromLTRB(inset, 8, inset, 16),
              child: _content(_composer(context, narrow: box.maxWidth < 600)),
            );
            if (compact) {
              return Column(
                children: [
                  Expanded(
                    child:
                        _transcript(EdgeInsets.fromLTRB(inset, 12, inset, 12)),
                  ),
                  ConstrainedBox(
                    constraints:
                        BoxConstraints(maxHeight: box.maxHeight * 0.68),
                    child: SingleChildScrollView(child: composer),
                  ),
                ],
              );
            }
            return Column(
              children: [
                Expanded(
                  child: Stack(
                    children: [
                      _transcript(EdgeInsets.fromLTRB(inset, 20, inset, 24)),
                      if (showLatest)
                        Positioned(
                          bottom: 12,
                          right: inset,
                          child: FilledButton.tonalIcon(
                            onPressed: _latest,
                            icon: const Icon(Icons.arrow_downward, size: 16),
                            label: const Text('Latest messages'),
                          ),
                        ),
                    ],
                  ),
                ),
                composer,
              ],
            );
          },
        ),
      );

  bool get _showWelcome {
    final c = widget.controller, s = c.session;
    return c.connected &&
        c.error.isEmpty &&
        (s?.messages.isEmpty ?? true) &&
        (s?.pending.isEmpty ?? true) &&
        s?.running != true &&
        !(c.busy && s == null);
  }

  Widget _transcript(EdgeInsets padding) => LayoutBuilder(
        builder: (context, bounds) => SelectionArea(
          child: ListView(
            key: const Key('conversation-transcript'),
            controller: scroll,
            padding: padding,
            children: _entries(
              context,
              (bounds.maxHeight - padding.vertical).clamp(0.0, double.infinity),
            ),
          ),
        ),
      );

  List<Widget> _entries(BuildContext context, double height) {
    final c = widget.controller, s = c.session;
    return [
      if (c.busy && s == null)
        const Padding(
          padding: EdgeInsets.all(24),
          child: Center(
            child: CircularProgressIndicator(
              semanticsLabel: 'Connecting to session service',
            ),
          ),
        )
      else if (!c.connected)
        _connectionNotice(context),
      if (_showWelcome) _welcome(context, height),
      ..._messageEntries(context),
      if (deviceResults.error != null) _content(Text(deviceResults.error!)),
      for (final entry in s?.pending ?? [])
        _content(
          InteractionCard(
            key: ValueKey(entry['id']),
            entry: entry,
            voice: voice,
            controller: c,
            onInspectDiff: entry['proposed_change'] is Map &&
                    widget.onOpenInspector != null
                ? () => widget.onOpenInspector!(InspectorPanel.changes)
                : null,
          ),
        ),
      if (s?.running == true && s!.pending.isEmpty)
        _content(
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 16),
            child: Row(
              children: [
                const ConversationActivityWave(),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    'Working on your request…',
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                ),
              ],
            ),
          ),
        ),
    ];
  }

  List<Widget> _messageEntries(BuildContext context) {
    final entries = <Widget>[];
    final session = widget.controller.session;
    final events = session?.events ?? const [];
    final messages = session?.messages ?? [];
    final byMessage = <int, List<DeviceJob>>{};
    final unlinked = <DeviceJob>[];
    final remaining = <DeviceJob>[];
    final userByTurn = <String, int>{};
    final userByEvent = <int, int>{};
    for (final (index, message) in messages.indexed) {
      if (message.role != 'user') continue;
      if (message.turnId case final id?) userByTurn[id] = index;
      if (message.eventId case final id?) userByEvent[id] = index;
    }
    // Older services identify the job in progress events, but do not save its turn.
    // Use only the preceding prompt in the same session, never a later reply.
    final legacyUserByJob = <String, int>{};
    int? lastUser;
    for (final event in events) {
      if (event.type == 'transcript' && event.data['role'] == 'user') {
        lastUser = event.id;
      } else if (event.data['device_job_id'] case final String id) {
        final userEvent = lastUser;
        if (userEvent != null) legacyUserByJob.putIfAbsent(id, () => userEvent);
      }
    }
    for (final job in deviceResults.jobs) {
      final turnId = job.turnId;
      final index = turnId != null
          ? userByTurn[turnId]
          : job.sessionId == session?.id
              ? userByEvent[legacyUserByJob[job.id]]
              : null;
      if (index != null) {
        (byMessage[index] ??= []).add(job);
      } else if (job.artifact != null) {
        unlinked.add(job);
      } else {
        remaining.add(job);
      }
    }
    if (unlinked.isNotEmpty) {
      entries.add(_content(
          EarlierDevicePhotos(jobs: unlinked, images: deviceResults.images)));
    }
    DateTime? previous;
    for (final (index, message) in messages.indexed) {
      final time = message.sentAt?.toLocal();
      if (time != null &&
          (previous == null ||
              !DateUtils.isSameDay(time, previous) ||
              time.difference(previous) >= const Duration(minutes: 30))) {
        entries.add(_content(ConversationDateMarker(time: time)));
      }
      entries
          .add(_content(_message(context, message.role, message.text, time)));
      for (final job in byMessage[index] ?? const <DeviceJob>[]) {
        entries.add(_content(
            DeviceResultCard(job: job, image: deviceResults.images[job.id])));
      }
      if (time != null) previous = time;
    }
    for (final job in remaining) {
      entries.add(_content(
          DeviceResultCard(job: job, image: deviceResults.images[job.id])));
    }
    return entries;
  }

  void _newLine() {
    if (input.value.composing.isValid && !input.value.composing.isCollapsed) {
      return;
    }
    final value = input.value;
    final start =
        value.selection.isValid ? value.selection.start : value.text.length;
    final end =
        value.selection.isValid ? value.selection.end : value.text.length;
    input.value = TextEditingValue(
      text: value.text.replaceRange(start, end, '\n'),
      selection: TextSelection.collapsed(offset: start + 1),
    );
  }

  Widget _content(Widget child) => Align(
        alignment: Alignment.topCenter,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 760),
          child: SizedBox(width: double.infinity, child: child),
        ),
      );

  Widget _modelPicker(BuildContext context) {
    final c = widget.controller, s = c.session;
    final model = DropdownButtonFormField<String>(
      key: ValueKey((c.api, s?.selectedProfile)),
      initialValue:
          c.profiles.contains(s?.selectedProfile) ? s?.selectedProfile : null,
      isExpanded: true,
      style: Theme.of(context).textTheme.labelMedium,
      decoration: const InputDecoration(
        isDense: true,
        contentPadding: EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      ),
      items: c.profiles
          .map(
            (p) => DropdownMenuItem(
              value: p,
              child: Tooltip(
                message: c.profileLabel(p),
                child: Text(c.profileLabel(p), overflow: TextOverflow.ellipsis),
              ),
            ),
          )
          .toList(),
      onChanged: c.busy || c.stopping || !c.connected
          ? null
          : (value) {
              if (value != null) unawaited(c.select(value));
            },
    );
    return Tooltip(
      message: 'Choose model for the next message',
      child: Semantics(label: 'Message model', child: model),
    );
  }

  Widget _message(
    BuildContext context,
    String role,
    String text,
    DateTime? time,
  ) {
    final user = role == 'user';
    final label = switch (role) {
      'user' => 'You',
      'assistant' => 'Odessy',
      'tool' => 'Tool output',
      'system' => 'System',
      _ => role,
    };
    final copy = IconButton(
      tooltip: 'Copy message',
      visualDensity: VisualDensity.compact,
      icon: const Icon(Icons.copy_outlined, size: 16),
      onPressed: () async {
        await Clipboard.setData(ClipboardData(text: text));
        if (context.mounted) {
          ScaffoldMessenger.of(context)
              .showSnackBar(const SnackBar(content: Text('Message copied')));
        }
      },
    );
    final footer = MessageFooter(time: time, copyAction: copy, user: user);
    final theme = Theme.of(context);
    final color = switch (role) {
      'user' => theme.colorScheme.primary,
      'assistant' => theme.colorScheme.onSurfaceVariant,
      'tool' => theme.voyageHighlight,
      _ => theme.colorScheme.onSurfaceVariant,
    };
    final labelStyle = theme.textTheme.labelLarge?.copyWith(color: color);

    if (user) {
      return LayoutBuilder(
        builder: (context, bounds) {
          return Padding(
            padding: const EdgeInsets.only(bottom: 24),
            child: Align(
              alignment: Alignment.centerRight,
              child: ConstrainedBox(
                constraints: BoxConstraints(maxWidth: bounds.maxWidth * .78),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    Container(
                      key: const Key('user-message-bubble'),
                      padding: const EdgeInsets.symmetric(
                        horizontal: 16,
                        vertical: 12,
                      ),
                      decoration: BoxDecoration(
                        color: theme.colorScheme.surfaceContainerHighest,
                        borderRadius: BorderRadius.circular(18),
                      ),
                      child: Text(
                        text,
                        style: const TextStyle(
                          fontSize: 16,
                          height: 1.7,
                          letterSpacing: .2,
                        ),
                      ),
                    ),
                    footer,
                  ],
                ),
              ),
            ),
          );
        },
      );
    }

    return Padding(
      padding: const EdgeInsets.only(bottom: 24),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.only(top: 10),
            child: role == 'tool'
                ? Icon(
                    Icons.terminal,
                    size: 20,
                    color: Theme.of(context).colorScheme.primary,
                  )
                : const PixelBoat(size: 22),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(label, style: labelStyle),
                const SizedBox(height: 8),
                if (role == 'assistant')
                  MessageContent(text: text)
                else
                  Text(
                    text,
                    style: const TextStyle(
                      fontSize: 16,
                      height: 1.7,
                      letterSpacing: .2,
                    ),
                  ),
                footer,
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _composer(BuildContext context, {required bool narrow}) {
    final c = widget.controller, running = c.session?.running == true;
    final canStopWake = voice.supported && voice.snapshot?.mode == 'wake';
    final canStopPlayback =
        voice.supported && voice.snapshot?.state == 'speaking';
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final action = theme.extension<VoyageActions>();
    const prompt = 'What would you like Odessy to do?';

    final inputStyle = theme.textTheme.bodyLarge;
    final metrics = TextPainter(
      text: TextSpan(style: inputStyle),
      textDirection: Directionality.of(context),
      textScaler: MediaQuery.textScalerOf(context),
    );
    final inputPadding = EdgeInsets.symmetric(
      horizontal: 14,
      vertical: 12 + metrics.preferredLineHeight / 2,
    );
    metrics.dispose();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (c.connected && c.error.isNotEmpty) _connectionNotice(context),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 12),
          child: ComposerContextBar(
            deviceControl: widget.commandTarget,
            workspacePath: widget.readiness?.current?.configuration?.workspace,
            onOpenWorkspace: widget.onOpenInspector == null
                ? null
                : () => widget.onOpenInspector!(InspectorPanel.files),
          ),
        ),
        _ComposerSurface(
          focus: inputFocus,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (widget.inspector != null)
                ListenableBuilder(
                  listenable: widget.inspector!,
                  builder: (context, _) => Wrap(
                    spacing: 6,
                    children: [
                      for (final a in widget.inspector!.attachments)
                        InputChip(
                          label: Text(a.file.path),
                          onDeleted: () =>
                              widget.inspector!.removeAttachment(a.file.path),
                        ),
                    ],
                  ),
                ),
              CallbackShortcuts(
                bindings: {
                  const SingleActivator(LogicalKeyboardKey.enter, shift: true):
                      _newLine,
                  const SingleActivator(
                    LogicalKeyboardKey.numpadEnter,
                    shift: true,
                  ): _newLine,
                  const SingleActivator(LogicalKeyboardKey.enter): () =>
                      unawaited(send()),
                  const SingleActivator(LogicalKeyboardKey.numpadEnter): () =>
                      unawaited(send()),
                },
                child: TextField(
                  key: const Key('composer'),
                  controller: input,
                  focusNode: inputFocus,
                  style: inputStyle,
                  minLines: 1,
                  maxLines: narrow ? 3 : 5,
                  textAlignVertical: TextAlignVertical.center,
                  textInputAction: TextInputAction.newline,
                  decoration: InputDecoration(
                    hintText: prompt,
                    hintMaxLines: 1,
                    hintStyle: inputStyle?.copyWith(
                      color: scheme.onSurfaceVariant,
                    ),
                    maintainHintSize: false,
                    hintFadeDuration: Duration.zero,
                    isDense: true,
                    contentPadding: inputPadding,
                    filled: false,
                    border: InputBorder.none,
                    enabledBorder: InputBorder.none,
                    disabledBorder: InputBorder.none,
                    focusedBorder: InputBorder.none,
                    errorBorder: InputBorder.none,
                    focusedErrorBorder: InputBorder.none,
                  ),
                ),
              ),
              Container(
                key: const Key('composer-toolbar'),
                constraints: const BoxConstraints(minHeight: 40),
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                child: IconButtonTheme(
                  data: IconButtonThemeData(
                    style: IconButton.styleFrom(
                      minimumSize: const Size(32, 32),
                      tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                    ),
                  ),
                  child: LayoutBuilder(
                    builder: (context, box) {
                      final actions = Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          PopupMenuButton<String>(
                            padding: const EdgeInsets.all(4),
                            constraints: const BoxConstraints(
                              minWidth: 32,
                              minHeight: 32,
                            ),
                            tooltip: 'Voice options',
                            onSelected: (action) {
                              if (action == 'settings') {
                                widget.onOpenVoiceSettings?.call();
                              } else if (action == 'refresh') {
                                unawaited(voice.refresh());
                              } else {
                                unawaited(voice.command(action));
                              }
                            },
                            itemBuilder: (context) => [
                              const PopupMenuItem(
                                value: 'refresh',
                                child: Text('Check voice availability'),
                              ),
                              if (widget.onOpenVoiceSettings != null)
                                const PopupMenuItem(
                                  value: 'settings',
                                  child: Text('Open Voice settings'),
                                ),
                              if (voice.snapshot?.message.isNotEmpty == true)
                                PopupMenuItem(
                                  enabled: false,
                                  child: Text(voice.snapshot!.message),
                                ),
                              if (voice.supported) ...[
                                PopupMenuItem(
                                  value: voice.snapshot?.mode == 'wake'
                                      ? 'disable_wake'
                                      : 'enable_wake',
                                  enabled: !voice.busy ||
                                      voice.snapshot?.mode == 'wake',
                                  child: Text(
                                    voice.snapshot?.mode == 'wake'
                                        ? 'Stop wake listening'
                                        : 'Enable wake listening on coordinator',
                                  ),
                                ),
                                if (voice.snapshot?.mode != 'wake' &&
                                    !voice.busy &&
                                    !voice.recording) ...[
                                  const PopupMenuItem(
                                    value: 'test_input',
                                    child: Text(
                                      'Test speech input · no model call',
                                    ),
                                  ),
                                  const PopupMenuItem(
                                    value: 'test_output',
                                    child: Text('Test speech output'),
                                  ),
                                ],
                                const PopupMenuItem(
                                  value: 'stop_playback',
                                  child: Text('Stop playback'),
                                ),
                              ],
                            ],
                            icon: const Icon(
                              Icons.keyboard_arrow_down,
                              size: 18,
                            ),
                          ),
                          IconButton(
                            padding: const EdgeInsets.all(4),
                            constraints: const BoxConstraints(
                              minWidth: 32,
                              minHeight: 32,
                            ),
                            visualDensity: VisualDensity.compact,
                            tooltip: voice.recording
                                ? 'Finish recording and submit speech'
                                : !voice.supported && voice.message.isNotEmpty
                                    ? voice.message
                                    : 'Record on the coordinator computer',
                            onPressed: voice.canFinishCapture
                                ? () => voice.command('finish_capture')
                                : voice.canStartCapture
                                    ? () => voice.command('start_capture')
                                    : null,
                            icon: Icon(
                              voice.recording
                                  ? Icons.stop_circle_outlined
                                  : Icons.mic_none,
                              size: 20,
                            ),
                          ),
                          if (voice.snapshot?.captureId != null)
                            IconButton(
                              padding: const EdgeInsets.all(4),
                              constraints: const BoxConstraints(
                                minWidth: 32,
                                minHeight: 32,
                              ),
                              visualDensity: VisualDensity.compact,
                              tooltip: 'Cancel recording without submitting',
                              onPressed: () => voice.command('cancel_capture'),
                              icon: const Icon(Icons.close),
                            ),
                          IconButton.filled(
                            padding: const EdgeInsets.all(4),
                            constraints: const BoxConstraints(
                              minWidth: 32,
                              minHeight: 32,
                            ),
                            visualDensity: VisualDensity.compact,
                            key: const Key('send-or-stop'),
                            style: running
                                ? null
                                : action?.filled(
                                    scheme,
                                    reduceMotion:
                                        MediaQuery.disableAnimationsOf(context),
                                  ),
                            tooltip:
                                running ? 'Stop current turn' : 'Send message',
                            onPressed: !c.connected || c.stopping
                                ? null
                                : running
                                    ? c.stop
                                    : canSend
                                        ? send
                                        : null,
                            icon: Icon(
                              running
                                  ? Icons.stop_rounded
                                  : Icons.arrow_upward_rounded,
                              size: 20,
                            ),
                          ),
                        ],
                      );
                      final contextControls = Wrap(
                        spacing: 6,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          if (widget.onOpenInspector != null)
                            IconButton(
                              padding: const EdgeInsets.all(4),
                              constraints: const BoxConstraints(
                                minWidth: 32,
                                minHeight: 32,
                              ),
                              visualDensity: VisualDensity.compact,
                              tooltip: 'Files · Output · Changes',
                              onPressed: () => widget.onOpenInspector!(),
                              icon: const Icon(Icons.attach_file, size: 20),
                            ),
                          PopupMenuButton<AccessMode>(
                            tooltip: widget.accessModeDescription ??
                                'Service permissions',
                            onSelected: widget.onAccessModeChanged,
                            itemBuilder: (context) => [
                              for (final mode in AccessMode.values)
                                PopupMenuItem(
                                  value: mode,
                                  enabled: widget.onAccessModeChanged != null &&
                                      (widget.supportedAccessModes.isEmpty ||
                                          widget.supportedAccessModes.contains(
                                            mode,
                                          )),
                                  child: Text(_accessLabel(mode)),
                                ),
                              if (widget.onAccessModeChanged == null)
                                const PopupMenuItem(
                                  enabled: false,
                                  child: Text(
                                    'Service mode control is not available yet.',
                                  ),
                                ),
                              if (widget.accessModeDescription != null)
                                PopupMenuItem(
                                  enabled: false,
                                  child: Text(widget.accessModeDescription!),
                                ),
                            ],
                            child: Padding(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 8,
                                vertical: 6,
                              ),
                              child: Row(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  const Icon(Icons.shield_outlined, size: 16),
                                  const SizedBox(width: 6),
                                  Flexible(
                                    child: Text(
                                      widget.accessMode == null
                                          ? 'Service permissions'
                                          : _accessLabel(widget.accessMode!),
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: const TextStyle(fontSize: 11),
                                    ),
                                  ),
                                  const Icon(Icons.expand_more, size: 16),
                                ],
                              ),
                            ),
                          ),
                        ],
                      );
                      final model = SizedBox(
                        width: 180,
                        child: _modelPicker(context),
                      );
                      if (box.maxWidth < 500 ||
                          MediaQuery.textScalerOf(context).scale(14) > 20) {
                        return Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            contextControls,
                            const SizedBox(height: 6),
                            Row(
                              children: [
                                Expanded(child: _modelPicker(context)),
                                actions,
                              ],
                            ),
                          ],
                        );
                      }
                      return Row(
                        children: [
                          Expanded(child: contextControls),
                          model,
                          const SizedBox(width: 8),
                          actions,
                        ],
                      );
                    },
                  ),
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 8),
        if (c.route.isNotEmpty && !narrow)
          Text(c.route, style: Theme.of(context).textTheme.bodySmall),
        Wrap(
          key: const Key('composer-status'),
          spacing: 14,
          runSpacing: 4,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(
              c.status,
              style: theme.textTheme.bodySmall?.copyWith(
                color: switch (c.status) {
                  'Ready' ||
                  'Reconnected' when c.connected && c.error.isEmpty =>
                    theme.voyageSuccess,
                  'Working' => theme.voyagePrimaryText,
                  'Waiting for you' => theme.voyageHighlight,
                  'Failed' || 'Offline' => scheme.error,
                  _ => scheme.onSurfaceVariant,
                },
                fontWeight: FontWeight.w600,
                fontVariations: const [FontVariation.weight(600)],
              ),
            ),
            if (c.session?.activeProfile case final String profile when running)
              Text(
                'Active model: $profile',
                style: Theme.of(context).textTheme.bodySmall,
              ),
            if (!narrow)
              Text(
                running
                    ? 'Stop does not undo completed actions.'
                    : 'Enter to send · Shift+Enter for a new line',
                style: Theme.of(context).textTheme.bodySmall,
              ),
            if (c.api.isDemo)
              Text(
                'Demo · no model or tool executes',
                style: Theme.of(context).textTheme.bodySmall,
              ),
            if (!canStopWake && voice.snapshot?.mode == 'wake')
              Semantics(
                liveRegion: true,
                child: Text(
                  'Wake listening',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
              ),
            if (!canStopPlayback &&
                const {
                  'preparing',
                  'recording',
                  'transcribing',
                  'speaking',
                  'cancelling',
                }.contains(voice.snapshot?.state))
              Semantics(
                liveRegion: true,
                child: Text(
                  'Audio: ${voice.snapshot!.state}',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
              ),
            if (canStopWake || canStopPlayback)
              Row(
                key: const Key('composer-voice-actions'),
                mainAxisSize: MainAxisSize.min,
                children: [
                  if (canStopWake)
                    _voiceStopAction(
                      context,
                      status: 'Wake listening',
                      caption: 'Stop wake',
                      tooltip: 'Stop wake listening',
                      icon: Icons.hearing_outlined,
                      onPressed: () => voice.command('disable_wake'),
                    ),
                  if (canStopWake && canStopPlayback) const SizedBox(width: 4),
                  if (canStopPlayback)
                    _voiceStopAction(
                      context,
                      status: 'Audio: speaking',
                      caption: 'Stop playback',
                      tooltip: 'Stop playback',
                      icon: Icons.stop,
                      onPressed: () => voice.command('stop_playback'),
                    ),
                ],
              ),
          ],
        ),
        if (voice.error.isNotEmpty)
          Semantics(liveRegion: true, child: Text(voice.error)),
      ],
    );
  }

  Widget _voiceStopAction(
    BuildContext context, {
    required String status,
    required String caption,
    required String tooltip,
    required IconData icon,
    required VoidCallback onPressed,
  }) =>
      Semantics(
        liveRegion: true,
        label: status,
        child: Tooltip(
          message: tooltip,
          excludeFromSemantics: true,
          child: OutlinedButton(
            style: OutlinedButton.styleFrom(
              textStyle: Theme.of(context).textTheme.bodySmall,
              padding: const EdgeInsets.symmetric(horizontal: 6),
              minimumSize: const Size(0, 28),
              visualDensity: VisualDensity.standard,
              tapTargetSize: MaterialTapTargetSize.padded,
            ),
            onPressed: onPressed,
            child: Semantics(
              label: tooltip,
              excludeSemantics: true,
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(icon, size: 12),
                  const SizedBox(width: 4),
                  Text(caption),
                ],
              ),
            ),
          ),
        ),
      );

  String _accessLabel(AccessMode mode) => switch (mode) {
        AccessMode.ask => 'Ask every time',
        AccessMode.auto => 'Approve for me',
        AccessMode.full => 'Full control',
      };

  Widget _welcome(BuildContext context, double height) => _content(
        ConstrainedBox(
          constraints: BoxConstraints(minHeight: height),
          child: Center(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Image.asset(
                  'assets/welcome-odysseus.png',
                  key: const Key('welcome-portrait'),
                  height: (height * .30).clamp(64.0, 156.0) * .9,
                  fit: BoxFit.contain,
                  excludeFromSemantics: true,
                ),
                const SizedBox(height: 16),
                Text(
                  'What would you like to work on?',
                  textAlign: TextAlign.center,
                  style: Theme.of(context).textTheme.headlineMedium?.copyWith(
                        fontSize: (Theme.of(context)
                                    .textTheme
                                    .headlineMedium
                                    ?.fontSize ??
                                28) *
                            .9,
                      ),
                ),
              ],
            ),
          ),
        ),
      );

  Widget _connectionNotice(BuildContext context) {
    final c = widget.controller;
    final guidance = modelErrorGuidance(c.error);
    return _content(
      Padding(
        padding: const EdgeInsets.only(bottom: 16),
        child: Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  c.error.isNotEmpty
                      ? 'Session needs attention'
                      : 'Service offline',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: 8),
                Semantics(
                  liveRegion: true,
                  child: Text(
                    c.error.isNotEmpty
                        ? guidance ?? c.error
                        : 'Connect to your local service to continue.',
                  ),
                ),
                const SizedBox(height: 12),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    OutlinedButton.icon(
                      onPressed: c.busy || c.stopping
                          ? null
                          : () async {
                              if (c.session == null) {
                                await c.start();
                              } else {
                                await c.refresh();
                              }
                            },
                      icon: const Icon(Icons.refresh, size: 16),
                      label: const Text('Refresh session'),
                    ),
                    if (guidance != null && widget.onOpenModels != null)
                      TextButton(
                        onPressed: widget.onOpenModels,
                        child: const Text('Open model settings'),
                      ),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _ComposerSurface extends StatelessWidget {
  const _ComposerSurface({required this.focus, required this.child});

  final FocusNode focus;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final reduceMotion = MediaQuery.disableAnimationsOf(context);
    final highContrast = MediaQuery.highContrastOf(context);
    return ListenableBuilder(
      listenable: focus,
      child: child,
      builder: (context, child) => AnimatedContainer(
        key: const Key('composer-surface'),
        duration: reduceMotion || highContrast
            ? Duration.zero
            : const Duration(milliseconds: 140),
        curve: Curves.easeOutCubic,
        decoration: BoxDecoration(
          color: scheme.surfaceContainer,
          borderRadius: BorderRadius.circular(20),
          border: Border.all(
            color: focus.hasFocus
                ? (highContrast ? scheme.onSurface : scheme.primary)
                : scheme.outlineVariant,
          ),
          // Keep the border thickness constant to avoid moving the editor.
          boxShadow: [
            BoxShadow(
              color: scheme.primary.withValues(
                alpha: focus.hasFocus && !highContrast ? .16 : 0,
              ),
              spreadRadius: 2,
            ),
          ],
        ),
        child: child,
      ),
    );
  }
}

/// Provides actionable copy for recognized model failures without changing
/// the service error retained by the session controller.
String? modelErrorGuidance(String error) {
  final lower = error.toLowerCase();
  if (!lower.contains('ollama')) return null;
  if (lower.contains('10061') || lower.contains('connection refused')) {
    return 'Cannot connect to Ollama. Start the model service or choose another model in Settings.';
  }
  if (lower.contains('usage limit') ||
      lower.contains('quota') ||
      lower.contains('429')) {
    return 'The model service reported a usage limit. Check the provider account or choose another model.';
  }
  if (lower.contains('model') &&
      (lower.contains('not found') || lower.contains('not-configured'))) {
    return 'The selected model is unavailable. Check the model name and configure an available model in Settings.';
  }
  return null;
}
