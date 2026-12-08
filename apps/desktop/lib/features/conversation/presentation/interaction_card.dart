import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:odessy_client/odessy_client.dart';

import '../../../app/session_controller.dart';
import '../../../app/theme.dart';
import '../controllers/voice_controller.dart';

class InteractionCard extends StatefulWidget {
  const InteractionCard({
    super.key,
    required this.entry,
    required this.controller,
    this.onInspectDiff,
    this.voice,
  });
  final VoidCallback? onInspectDiff;
  final VoiceController? voice;
  final Json entry;
  final DesktopSession controller;
  @override
  State<InteractionCard> createState() => _InteractionCardState();
}

class _InteractionCardState extends State<InteractionCard> {
  final answer = TextEditingController();
  Timer? timer;
  String? sessionId;

  @override
  void initState() {
    super.initState();
    sessionId = widget.controller.session?.id;
    timer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted) setState(() {});
    });
  }

  @override
  void didUpdateWidget(covariant InteractionCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    final nextSession = widget.controller.session?.id;
    if (sessionId != nextSession ||
        oldWidget.controller != widget.controller ||
        jsonEncode(oldWidget.entry) != jsonEncode(widget.entry)) {
      answer.clear();
    }
    sessionId = nextSession;
  }

  @override
  void dispose() {
    timer?.cancel();
    answer.dispose();
    super.dispose();
  }

  Widget _approval(
    BuildContext context,
    Json e,
    bool enabled,
    String? unavailable,
    int remaining,
  ) {
    final theme = Theme.of(context), colors = Theme.of(context).colorScheme;
    final facts = approvalFacts(e);
    final target = e['target_identity'];
    final displayFacts = [...facts.take(2)];
    if (target is Map && target['device_id'] is String) {
      displayFacts[1] = (
        'Execution target',
        '${target['alias'] ?? target['host'] ?? 'Device'} (${target['device_id']})'
      );
    }
    final arguments = e['arguments'];
    final servoMoves = arguments is Map ? arguments['moves'] : null;
    final servoSequence = servoMoves is List
        ? servoMoves
            .map((move) =>
                move is Map ? '${move['direction']} × ${move['steps']}' : '?')
            .join(', then ')
        : '';
    final gesture = arguments is Map ? arguments['gesture'] : null;
    final repeats = arguments is Map ? arguments['repeats'] : null;
    final String headline;
    if (e['operation'] == 'servo.gesture' &&
        target is Map &&
        (gesture == 'nod' || gesture == 'shake') &&
        (repeats == 1 || repeats == 2)) {
      final label = gesture == 'nod' ? 'Nod' : 'Shake';
      headline =
          '${target['alias'] ?? target['device_id']} · $label × $repeats';
    } else {
      headline = e['operation'] == 'servo.move' && target is Map
          ? '${servoSequence.isEmpty ? '' : servoSequence[0].toUpperCase() + servoSequence.substring(1)} on ${target['alias'] ?? target['device_id']}.'
          : target is Map &&
                  target['device_id'] is String &&
                  const ['device.image', 'device.status']
                      .contains(e['operation'])
              ? '${e['operation'] == 'device.image' ? 'Take one photo' : 'Read device status'} on ${target['alias'] ?? target['host'] ?? target['device_id']}.'
              : _format(e['authoritative_prompt'] ??
                  e['prompt'] ??
                  'Review this exact action.');
    }
    final amber = theme.brightness == Brightness.dark
        ? const Color(0xffe7b85b)
        : const Color(0xff795006);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 12),
      child: Material(
        clipBehavior: Clip.antiAlias,
        color: colors.surfaceContainerLow,
        shape: RoundedRectangleBorder(
          side: BorderSide(color: amber.withValues(alpha: .7)),
          borderRadius: BorderRadius.circular(14),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Container(
              color: amber.withValues(alpha: .10),
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
              child: Row(
                children: [
                  Icon(Icons.circle, size: 6, color: amber),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Semantics(
                      header: true,
                      child: Text(
                        'Waiting for approval',
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: amber,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(
                    headline,
                    style: theme.textTheme.bodyMedium,
                  ),
                  const SizedBox(height: 10),
                  Wrap(
                    spacing: 24,
                    runSpacing: 8,
                    children: [
                      for (final field in displayFacts)
                        Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(field.$1, style: theme.textTheme.bodySmall),
                            SelectableText(
                              field.$2,
                              style: theme.textTheme.bodyMedium,
                            ),
                          ],
                        ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  Text('Exact arguments', style: theme.textTheme.bodySmall),
                  ConstrainedBox(
                    constraints: const BoxConstraints(maxHeight: 160),
                    child: SingleChildScrollView(
                      child: SelectableText(
                        e.containsKey('arguments')
                            ? _format(e['arguments'])
                            : 'not reported',
                        style: theme.textTheme.bodySmall?.copyWith(
                          fontFamily: 'OdessyMono',
                          height: 1.5,
                        ),
                      ),
                    ),
                  ),
                  ExpansionTile(
                    title: const Text('Details'),
                    dense: true,
                    tilePadding: EdgeInsets.zero,
                    expandedCrossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      for (final field in facts.skip(2))
                        Text('${field.$1}: ${field.$2}'),
                      Text(
                        remaining > 0 ? 'Expires in ${remaining}s' : 'Expired',
                      ),
                      SelectableText(
                        _format(e),
                        style: theme.textTheme.bodySmall,
                      ),
                    ],
                  ),
                  if (unavailable != null)
                    Text(unavailable, style: theme.textTheme.bodySmall),
                  if (widget.voice != null) _voiceReview(context, e, enabled),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 14),
              child: Wrap(
                alignment: WrapAlignment.end,
                spacing: 8,
                runSpacing: 8,
                children: [
                  if (widget.onInspectDiff != null)
                    TextButton.icon(
                      onPressed: widget.onInspectDiff,
                      icon: const Icon(Icons.difference_outlined, size: 16),
                      label: const Text('Inspect diff'),
                    ),
                  OutlinedButton(
                    onPressed: enabled
                        ? () => widget.controller.resolve(e, approved: false)
                        : null,
                    child: const Text('Reject'),
                  ),
                  FilledButton(
                    onPressed: enabled
                        ? () => widget.controller.resolve(e, approved: true)
                        : null,
                    child: const Text('Allow once'),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _voiceReview(BuildContext context, Json e, bool enabled) {
    final voice = widget.voice!;
    return ListenableBuilder(
      listenable: voice,
      builder: (context, _) {
        final allowed = e['allowed_channels'] is List &&
            (e['allowed_channels'] as List).contains('voice');
        final active = voice.approvalId == e['id'];
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (allowed &&
                voice.approvalVoiceAvailable &&
                voice.wakeMode &&
                active)
              Text(voice.speaking
                  ? 'Reading the request…'
                  : voice.recording
                      ? 'Listening. Say “Allow once” or “Reject”.'
                      : voice.transcribing
                          ? 'Transcribing your decision…'
                          : 'Review the request or use the buttons.'),
            if (allowed && voice.approvalVoiceAvailable && !voice.wakeMode)
              TextButton.icon(
                onPressed: enabled && !voice.speaking && !voice.busy
                    ? () => voice.approvalCommand(
                          e,
                          active && voice.recording
                              ? 'finish_capture'
                              : 'start_capture',
                        )
                    : null,
                icon: Icon(
                  active && voice.recording
                      ? Icons.stop_circle_outlined
                      : Icons.mic_none,
                  size: 18,
                ),
                label: Text(
                  active && voice.recording
                      ? 'Finish voice response'
                      : 'Answer by voice',
                ),
              ),
            if (active && voice.approvalHeard.isNotEmpty)
              Text('Heard: “${voice.approvalHeard}”'),
            if (active && voice.error.isNotEmpty) Text(voice.error),
            if (active &&
                voice.error.isEmpty &&
                (voice.snapshot?.message.isNotEmpty ?? false))
              Text(voice.snapshot!.message),
            if (allowed &&
                voice.approvalVoiceAvailable &&
                voice.wakeMode &&
                !active)
              const Text('Review this request with the buttons.'),
            if (allowed && !voice.approvalVoiceAvailable)
              Text('Voice responses are unavailable. Use the buttons.',
                  style: Theme.of(context).textTheme.bodySmall),
            if (!allowed)
              Text(
                'Use the buttons for this request. Voice approval is not permitted.',
                style: Theme.of(context).textTheme.bodySmall,
              ),
          ],
        );
      },
    );
  }

  String _format(Object? value) => value is String
      ? value
      : const JsonEncoder.withIndent('  ').convert(value);

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: widget.controller,
        builder: (context, _) {
          final e = widget.entry, c = widget.controller;
          final approval = e['kind'] == 'approval',
              question = e['kind'] == 'question';
          final rawExpiry = e['expires_at'];
          final expiry = rawExpiry is num && rawExpiry.isFinite
              ? rawExpiry.toDouble()
              : 0.0;
          final remaining =
              (expiry - DateTime.now().millisecondsSinceEpoch / 1000).ceil();
          final allowed = e['allowed_channels'] is List &&
              (e['allowed_channels'] as List).contains('authenticated_ui');
          final current =
              c.session?.pending.any((entry) => identical(entry, e)) ?? false;
          final String? unavailable = !current
              ? 'This request is no longer pending.'
              : !approval && !question
                  ? 'This request type is unavailable.'
                  : remaining <= 0
                      ? 'This request has expired. Wait for a new request.'
                      : !allowed
                          ? 'This request does not permit this response channel.'
                          : !c.connected
                              ? 'Reconnect to the session service before responding.'
                              : c.stopping
                                  ? 'Stopping the current turn…'
                                  : c.busy
                                      ? 'Session is busy. Please wait.'
                                      : null;
          final enabled = unavailable == null;
          if (approval) {
            return _approval(context, e, enabled, unavailable, remaining);
          }
          return Padding(
            padding: const EdgeInsets.symmetric(vertical: 12),
            child: Card(
              color: Theme.of(context).colorScheme.surfaceContainer,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(12),
                side: BorderSide(color: Theme.of(context).dividerColor),
              ),
              child: Padding(
                padding:
                    EdgeInsets.all(approval ? 12 : OdessyTokens.spaceLarge),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Wrap(
                      spacing: 16,
                      runSpacing: 8,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(
                              approval
                                  ? Icons.shield_outlined
                                  : Icons.help_outline,
                              size: 20,
                              color: Theme.of(context).colorScheme.primary,
                            ),
                            const SizedBox(width: 8),
                            Flexible(
                              child: Semantics(
                                header: true,
                                child: Text(
                                  approval
                                      ? 'Approval required'
                                      : question
                                          ? 'One detail needed'
                                          : 'Request unavailable',
                                  style:
                                      Theme.of(context).textTheme.titleMedium,
                                ),
                              ),
                            ),
                          ],
                        ),
                        Text(
                          remaining > 0
                              ? 'Expires in ${remaining}s'
                              : 'Expired',
                          style: Theme.of(context).textTheme.bodySmall,
                        ),
                      ],
                    ),
                    SizedBox(height: approval ? 6 : 16),
                    Text(
                      approval
                          ? _format(
                              e['authoritative_prompt'] ??
                                  e['prompt'] ??
                                  'Review this exact action.',
                            )
                          : _format(
                              e['question'] ?? 'Review the service request.'),
                    ),
                    SizedBox(height: approval ? 6 : 16),
                    if (question) ...[
                      Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: [
                          for (final choice in (e['choices'] is List
                                  ? e['choices'] as List
                                  : const [])
                              .whereType<String>())
                            OutlinedButton(
                              onPressed: enabled
                                  ? () => c.resolve(e, answer: choice)
                                  : null,
                              child: Text(choice),
                            ),
                        ],
                      ),
                      if (e['allow_free_text'] == true) ...[
                        const SizedBox(height: 12),
                        TextField(
                          controller: answer,
                          enabled: enabled,
                          minLines: 1,
                          maxLines: 4,
                          onChanged: (_) => setState(() {}),
                          decoration: const InputDecoration(
                            labelText: 'Your answer',
                          ),
                        ),
                        const SizedBox(height: 12),
                        Align(
                          alignment: Alignment.centerLeft,
                          child: FilledButton(
                            onPressed: enabled && answer.text.trim().isNotEmpty
                                ? () => c.resolve(e, answer: answer.text.trim())
                                : null,
                            child: const Text('Answer'),
                          ),
                        ),
                      ],
                    ],
                    ExpansionTile(
                      title: const Text('Details'),
                      dense: true,
                      visualDensity: VisualDensity.compact,
                      tilePadding: EdgeInsets.zero,
                      expandedCrossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        if (approval)
                          for (final field in approvalFacts(e).skip(2))
                            Text('${field.$1}: ${field.$2}'),
                        SelectableText(
                          _format(e),
                          style: Theme.of(context).textTheme.bodySmall,
                        ),
                      ],
                    ),
                    if (question)
                      Text(
                        'Your answer supplies information. It does not grant permission.',
                        style: Theme.of(context).textTheme.bodySmall,
                      ),
                  ],
                ),
              ),
            ),
          );
        },
      );
}

/// Human-readable authorization facts, in review order. Missing values are
/// rendered as explicitly unknown rather than dropped, so an incomplete
/// request cannot look complete.
List<(String, String)> approvalFacts(Json e) {
  String text(Object? value) {
    if (value == null) return 'not reported';
    if (value is List) {
      return value.isEmpty
          ? 'none reported'
          : value.map((v) => '$v').join(', ');
    }
    if (value is Map) {
      return value.isEmpty
          ? 'none reported'
          : value.entries
              .map((entry) => '${entry.key}=${entry.value}')
              .join(', ');
    }
    final raw = '$value';
    return raw.isEmpty ? 'not reported' : raw;
  }

  final identity = e['target_identity'];
  final visibleTarget = identity is Map && identity['device_id'] is String
      ? {
          for (final key in ['alias', 'device_id', 'host', 'fingerprint'])
            if (identity[key] != null) key: identity[key]
        }
      : identity;
  return [
    ('Action', text(e['operation'] ?? e['tool_name'] ?? e['tool'])),
    (
      'Execution target',
      text(visibleTarget ?? e['execution_target'] ?? e['host']),
    ),
    ('Permission scope', text(e['permission_scopes'] ?? e['scopes'])),
    ('Risk', text(e['risk'])),
    (
      'Exact arguments',
      e.containsKey('arguments') ? text(e['arguments']) : 'not reported',
    ),
  ];
}
