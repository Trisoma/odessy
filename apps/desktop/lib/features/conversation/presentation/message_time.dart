import 'package:flutter/material.dart';

String messageClock(BuildContext context, DateTime time) =>
    MaterialLocalizations.of(context).formatTimeOfDay(
        TimeOfDay.fromDateTime(time.toLocal()),
        alwaysUse24HourFormat: MediaQuery.alwaysUse24HourFormatOf(context));

class ConversationDateMarker extends StatelessWidget {
  const ConversationDateMarker({super.key, required this.time});
  final DateTime time;
  @override
  Widget build(BuildContext context) {
    final local = time.toLocal();
    final today = DateUtils.dateOnly(DateTime.now());
    final day = DateUtils.dateOnly(local);
    final label = day == today
        ? 'Today'
        : day == DateTime(today.year, today.month, today.day - 1)
            ? 'Yesterday'
            : MaterialLocalizations.of(context).formatMediumDate(local);
    return Padding(
        padding: const EdgeInsets.only(top: 8, bottom: 28),
        child: Center(
            child: Text('$label · ${messageClock(context, local)}',
                key: const Key('conversation-date-marker'),
                style: Theme.of(context).textTheme.labelSmall?.copyWith(
                    color: Theme.of(context).colorScheme.onSurfaceVariant))));
  }
}

class MessageFooter extends StatelessWidget {
  const MessageFooter(
      {super.key, this.time, required this.copyAction, required this.user});
  final DateTime? time;
  final Widget copyAction;
  final bool user;
  @override
  Widget build(BuildContext context) {
    final stamp = time == null
        ? null
        : Tooltip(
            message:
                '${MaterialLocalizations.of(context).formatFullDate(time!.toLocal())} · ${messageClock(context, time!)}',
            child: Text(messageClock(context, time!),
                key: const Key('message-timestamp'),
                style: Theme.of(context).textTheme.labelSmall?.copyWith(
                    color: Theme.of(context).colorScheme.onSurfaceVariant)));
    return Padding(
        padding: const EdgeInsets.only(top: 4),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          if (user && stamp != null) ...[stamp, const SizedBox(width: 4)],
          copyAction,
          if (!user && stamp != null) ...[const SizedBox(width: 4), stamp],
        ]));
  }
}
