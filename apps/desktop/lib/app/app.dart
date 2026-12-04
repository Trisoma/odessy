import '../features/plugins/presentation/plugins_page.dart';
import 'voyage_backdrop.dart';
import 'window_theme.dart';
import '../features/shell/presentation/app_icon_rail.dart';
import '../features/history/controllers/basics_controller.dart';
import '../features/history/presentation/basics_page.dart';
import '../features/history/presentation/saved_chat.dart';
import 'preferences/shell_layout_store.dart';
import 'dart:async';
import 'dart:io';

import '../features/devices/controllers/device_monitoring_controller.dart';
import '../features/devices/presentation/devices.dart';
import '../features/devices/presentation/monitoring_details.dart';
import '../features/devices/presentation/monitoring_history.dart';
import '../features/shell/presentation/device_sidebar.dart';
import '../features/jobs/controllers/jobs_controller.dart';
import '../features/jobs/presentation/jobs_page.dart';
import '../features/handoff/controllers/handoff_controller.dart';
import '../features/handoff/presentation/handoff_page.dart';
import 'connections/windows_credential_store.dart';
import '../features/monitoring/controllers/monitor_controller.dart';
import '../features/devices/presentation/devices_hub.dart';
import '../features/devices/presentation/execution_hosts_page.dart';
import 'execution_hosts_controller.dart';
import 'ssh_connection_controller.dart';
import '../features/workspaces/presentation/workspace_page.dart';
import '../widgets/component_state_banner.dart';
import 'navigation.dart';
import 'readiness_controller.dart';
import '../features/conversation/controllers/voice_controller.dart';
import '../features/settings/controllers/component_settings_controller.dart';
import '../features/settings/presentation/settings_navigation.dart';
import '../features/settings/controllers/settings_form_controller.dart';
import '../features/settings/controllers/setting_field.dart';
import 'ux_copy.dart';

import 'dart:ui' show AppExitResponse;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:odessy_client/odessy_client.dart';

import '../features/conversation/presentation/conversation.dart';
import '../features/conversation/presentation/session_activity.dart';
import '../features/conversation/presentation/activity_usage_page.dart';
import '../features/conversation/presentation/usage_history_dashboard.dart';
import '../features/settings/presentation/settings.dart';
import 'session_controller.dart';
import 'theme.dart';
import 'theme_switch_button.dart';
import 'connections/connection_dialog.dart';
import '../widgets/glass_surface.dart';
import '../features/setup/controllers/setup_controller.dart';
import '../features/setup/presentation/setup_wizard.dart';
import 'setup/local_setup_backend.dart';
import '../features/setup/controllers/maintenance_controller.dart';
import '../features/setup/controllers/installed_manage_controller.dart';
import '../features/setup/presentation/maintenance_page.dart';
import '../features/setup/presentation/manage_page.dart';
import '../features/setup/presentation/get_started_page.dart';
import 'setup/installation_location.dart';
import 'setup/disconnected_api.dart';
import 'setup/native_picker.dart';
import 'setup/installed_coordinator.dart';
import 'setup/session_model_credentials.dart';
import 'preferences/desktop_preferences.dart';
import 'preferences/local_preferences_store.dart';
import 'workspaces/local_project_store.dart';
import '../features/settings/controllers/desktop_preferences_controller.dart';
import '../features/workspaces/controllers/project_catalog_controller.dart';
import '../features/workspaces/controllers/workspace_inspector_controller.dart';
import '../features/workspaces/presentation/project_catalog_page.dart';
import '../features/workspaces/presentation/workspace_inspector.dart';

class OdessyApp extends StatefulWidget {
  const OdessyApp(
      {super.key,
      this.api,
      this.installed,
      this.localDesktop = false,
      this.managementBackend,
      this.onExitApproved,
      this.onConfigured,
      this.onRestartSaved,
      this.onShutdownOwned,
      this.restoreConfiguration = false,
      this.setupBackend,
      this.coordinatorFactory,
      this.preferencesStore,
      this.projectStore,
      this.shellLayoutStore});
  final ShellLayoutStore? shellLayoutStore;
  final DesktopPreferencesStore? preferencesStore;
  final ProjectCatalogStore? projectStore;
  final InstalledCoordinatorHandle Function(Json)? coordinatorFactory;
  final bool restoreConfiguration;
  final SetupBackend? setupBackend;
  final VoidCallback? onConfigured;
  final Future<void> Function(String fingerprint)? onRestartSaved;
  final Future<void> Function()? onShutdownOwned;
  final OdessyApi? api;
  final bool localDesktop;
  final SetupBackend? managementBackend;
  final Future<void> Function()? onExitApproved;

  /// Recorded installed state when this process was started by the Windows
  /// launcher; null for the development preview.
  final Json? installed;
  @override
  State<OdessyApp> createState() => _OdessyAppState();
}

class _OdessyAppState extends State<OdessyApp> {
  late final DesktopSession controller;
  late final BasicsController basics;
  String basicsTab = 'History';
  late final DesktopPreferencesController preferences;
  ProjectCatalogController? projects;
  WorkspaceInspectorController? inspector;
  bool inspectorOpen = false, sidebarCollapsed = false;
  bool customCaption = false;

  String get _chatTitle {
    final current = controller.session;
    if (current == null) return 'New chat';
    final saved = basics.liveConversation;
    return saved != null && saved.id == current.conversationId
        ? saved.title
        : controller.sessionLabel(current.id);
  }

  Future<void> _enableCustomCaption() async {
    final enabled = await WindowCaption.enable();
    if (mounted && enabled) setState(() => customCaption = true);
  }

  double inspectorWidth = 390;
  late ShellLayoutStore shellLayoutStore;
  int shellLayoutRevision = 0;
  Future<void> shellSave = Future.value();
  late Future<void> shellLoad;
  int shellEditEpoch = 0;
  bool desiredInspectorOpen = false, restoringInspector = false;
  void _restoreInspectorIfReady() {
    if (!mounted ||
        !desiredInspectorOpen ||
        inspectorOpen ||
        restoringInspector ||
        inspector == null ||
        controller.session == null ||
        readiness.current == null) {
      return;
    }
    restoringInspector = true;
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (mounted && desiredInspectorOpen) {
        await _openInspector();
      }
      restoringInspector = false;
    });
  }

  String? shellLayoutError;
  Future<void> _loadShellLayout() async {
    final epoch = shellEditEpoch;
    try {
      final saved = await shellLayoutStore.load();
      if (!mounted) return;
      setState(() {
        shellLayoutRevision = saved.revision;
        if (epoch == shellEditEpoch) {
          sidebarCollapsed = saved.layout.sidebarCollapsed;
          inspectorWidth = saved.layout.inspectorWidth;
          desiredInspectorOpen = saved.layout.inspectorOpen;
        }
      });
      _restoreInspectorIfReady();
    } catch (_) {
      if (mounted) {
        setState(
            () => shellLayoutError = 'Layout preferences could not be loaded.');
      }
    }
  }

  void _saveShellLayout() {
    shellEditEpoch++;
    final value = ShellLayout(
        sidebarCollapsed: sidebarCollapsed,
        inspectorWidth: inspectorWidth,
        inspectorOpen: desiredInspectorOpen);
    shellSave = shellSave.then((_) async {
      await shellLoad;
      try {
        final saved =
            await shellLayoutStore.save(value, revision: shellLayoutRevision);
        shellLayoutRevision = saved.revision;
      } catch (_) {
        if (mounted) {
          setState(() =>
              shellLayoutError = 'Layout preferences could not be saved.');
        }
      }
    });
  }

  void _closeInspector() {
    setState(() {
      inspectorOpen = false;
      desiredInspectorOpen = false;
    });
    _saveShellLayout();
  }

  void _toggleSidebar() {
    setState(() => sidebarCollapsed = !sidebarCollapsed);
    _saveShellLayout();
  }

  final sessionDrafts = <String, String>{};

  ThemeMode get preferenceMode => switch (preferences.value.theme) {
        DesktopTheme.system => ThemeMode.system,
        DesktopTheme.light => ThemeMode.light,
        DesktopTheme.dark || DesktopTheme.trojan => ThemeMode.dark,
      };
  void _toggleTheme() {
    unawaited(preferences.saveTheme(
      preferences.value.theme.alternateVoyage,
    ));
  }

  void _bindWorkspaceOwners() {
    final api = controller.api;
    projects?.dispose();
    inspector?.dispose();
    projects = null;
    inspector = null;
    inspectorOpen = false;
    if (api is SessionDirectoryApi && api is RuntimeConfigurationApi) {
      projects = ProjectCatalogController(
        store: widget.projectStore ?? LocalProjectStore.forUser(),
        directory: api as SessionDirectoryApi,
        runtime: api as RuntimeConfigurationApi,
        api: api,
        serviceOrigin: api.identity,
      );
      unawaited(projects!.refresh());
    }
    if (api is WorkspaceInspectorApi) {
      inspector = WorkspaceInspectorController(
        api: api as WorkspaceInspectorApi,
        sessionApi: api,
        serviceIdentity: api.identity,
        validateProposal: (proposal) async {
          if (!identical(api, controller.api) ||
              controller.session?.id != proposal.sessionId) {
            return false;
          }
          final fresh = await api.snapshot(proposal.sessionId);
          final requests = fresh.pending.where(
            (p) => p['id'] == proposal.requestId,
          );
          if (requests.length != 1 ||
              requests.single['proposed_change'] is! Json) {
            return false;
          }
          final current = ProposedChange.fromJson({
            ...requests.single['proposed_change'] as Json,
            'request_id': proposal.requestId,
          });
          final file = await (api as WorkspaceInspectorApi).readWorkspaceFile(
            proposal.sessionId,
            proposal.path,
          );
          return identical(api, controller.api) &&
              controller.session?.id == proposal.sessionId &&
              current.path == proposal.path &&
              current.beforeSha256 == proposal.beforeSha256 &&
              current.afterSha256 == proposal.afterSha256 &&
              current.beforeText == proposal.beforeText &&
              current.afterText == proposal.afterText &&
              file.sha256 == proposal.beforeSha256;
        },
        resolveApproval: (sid, request, approved) async {
          if (!identical(api, controller.api) ||
              controller.session?.id != sid) {
            throw StateError('Session changed');
          }
          await api.approve(sid, request, approved);
          await controller.refresh();
        },
      );
    }
  }

  Future<void> _openSession(String sid, {bool takeOwnership = false}) async {
    if (!await _mayNavigate() ||
        !mounted ||
        controller.busy ||
        basics.busy ||
        controller.session?.running == true) {
      return;
    }
    await voice.release();
    final old = controller.session?.id;
    if (old != null) sessionDrafts[old] = conversationDraft.text;
    if (await controller.resumeSession(sid, takeOwnership: takeOwnership)) {
      conversationDraft.text = sessionDrafts[sid] ?? '';
      inspector?.invalidate();
      inspectorOpen = false;
      setState(() => page = 'Conversation');
      _restoreInspectorIfReady();
    }
  }

  Future<void> _openBasics([String tab = 'History']) async {
    if (!await _mayNavigate() || !mounted) return;
    // Existing navigation releases active audio deliberately; no audio resumes
    // when returning. The external draft controller retains unsent text.
    await voice.release();
    if (!mounted) return;
    scaffoldKey.currentState?.closeDrawer();
    setState(() {
      basicsTab = tab;
      page = 'History & tools';
    });
    await basics.refresh();
  }

  Future<void> _openSavedConversation(String id) async {
    if (basics.busy ||
        controller.busy ||
        controller.session?.running == true ||
        !await _mayNavigate() ||
        !mounted) {
      return;
    }
    await voice.release();
    await basics.open(id);
    if (!mounted || basics.selected?.id != id || basics.error != null) return;
    scaffoldKey.currentState?.closeDrawer();
    inspector?.invalidate();
    setState(() {
      page = 'Saved conversation';
      inspectorOpen = false;
    });
    if (controller.connected && controller.session?.conversationId == id) {
      await _openSession(controller.session!.id);
    } else if (basics.selected!.continuable && basics.live) {
      await _resumeSavedConversation();
    }
  }

  Future<void> _resumeSavedConversation() async {
    if (!await _mayNavigate() ||
        !mounted ||
        controller.busy ||
        controller.session?.running == true) {
      return;
    }
    await voice.release();
    final receipt = await basics.resumeSelected();
    if (receipt == null || !mounted) return;
    await _openSession(receipt.sessionId, takeOwnership: true);
  }

  Future<void> _openInspector([
    InspectorPanel panel = InspectorPanel.files,
  ]) async {
    final owner = inspector, sid = controller.session?.id;
    final instance = readiness.current?.serviceInstance;
    if (!mounted) return;
    if (owner == null || sid == null || instance == null) return;
    owner.show(panel);
    setState(() {
      inspectorOpen = true;
      desiredInspectorOpen = true;
    });
    _saveShellLayout();
    await owner.bind(sessionId: sid, serviceInstanceId: instance);
    if (!mounted ||
        !identical(owner, inspector) ||
        controller.session?.id != sid) {
      return;
    }
    if (controller.session case final snapshot?) {
      owner.acceptSnapshot(snapshot, serviceInstanceId: instance);
    }
  }

  ExecutionHostsController? executionHosts;
  SshConnectionController? sshConnections;
  late final VoiceController voice;
  final monitoring = MonitorController();
  final deviceInventory = DeviceMonitoringController();
  late final JobsController jobs;
  late final HandoffController handoffs;
  late final SetupController setup;
  late final ComponentSettingsController componentSettings;
  final readiness = ReadinessController();
  OdessyApi? observedApi;
  bool restarting = false;
  ExecutionHostsController _executionHostController() {
    final api = controller.api;
    if (executionHosts == null ||
        !identical(
          executionHosts!.api,
          api is ExecutionHostsApi ? api : null,
        )) {
      executionHosts?.dispose();
      executionHosts = ExecutionHostsController(
        api is ExecutionHostsApi ? api as ExecutionHostsApi : null,
        onConnected: controller.reloadExecutionTarget,
      );
    }
    return executionHosts!;
  }

  SshConnectionController _sshConnectionController() {
    final api = controller.api;
    final sshApi = api is SshConnectionApi ? api as SshConnectionApi : null;
    if (sshConnections == null || !identical(sshConnections!.api, sshApi)) {
      sshConnections?.dispose();
      sshConnections =
          SshConnectionController(sshApi, beforeExecutionChange: (enabled) {
        if (controller.busy ||
            controller.session?.running == true ||
            controller.session?.pending.isNotEmpty == true) {
          throw StateError(
              'Stop the active turn before changing SSH execution.');
        }
        final engine = controller.session?.engine?.name ??
            controller.newSessionRuntime ??
            controller.engineDefault;
        if (enabled &&
            controller.session?.sshCommandTargets == null &&
            engine != 'custom' &&
            engine != 'legacy') {
          throw StateError(
              'Select Custom for new chats before enabling SSH commands.');
        }
      }, onExecutionChanged: () async {
        if (controller.session?.sshCommandTargets != null) {
          await controller.refresh();
        } else {
          await controller.reloadExecutionTarget();
        }
        if (!controller.connected) throw StateError(controller.error);
      });
    }
    return sshConnections!;
  }

  bool _chatTargetFailed = false;

  bool get _canSwitchCommandTarget =>
      controller.connected &&
      !controller.busy &&
      !controller.stopping &&
      !controller.switchingSshTarget &&
      controller.session?.running == false &&
      controller.session?.pending.isEmpty == true &&
      !voice.busy &&
      !voice.hasCapture &&
      !voice.preparing &&
      !voice.transcribing &&
      !voice.wakeMode;

  Widget? _chatCommandTarget(BuildContext context) {
    final api = controller.api;
    if (api is! TemporarySshConnectionApi ||
        api is! SshExecutionApi ||
        api is! SessionDirectoryApi ||
        controller.session?.reportsSshCommandTarget != true) {
      return null;
    }
    final ssh = _sshConnectionController();
    return ListenableBuilder(
      listenable: ssh,
      builder: (context, _) {
        final attached = controller.session?.sshCommandTarget;
        final target = attached?['name'] ?? attached?['target'];
        final fleet = controller.session?.sshCommandTargets;
        final label = fleet != null
            ? (fleet.isEmpty ? 'This computer' : '${fleet.length} SSH devices')
            : controller.switchingSshTarget
                ? 'Switching target…'
                : controller.promptBlocked
                    ? 'Chat target changed'
                    : target?.toString() ?? 'This laptop';
        return TextButton.icon(
          onPressed: _canSwitchCommandTarget && !ssh.busy
              ? () => _chooseChatTarget(context, ssh)
              : null,
          icon: const Icon(Icons.computer_outlined, size: 16),
          label: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 140),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              Flexible(
                  child: Text(label,
                      maxLines: 1, overflow: TextOverflow.ellipsis)),
              const SizedBox(width: 4),
              const Icon(Icons.expand_more, size: 14),
            ]),
          ),
        );
      },
    );
  }

  Future<void> _chooseChatTarget(
      BuildContext context, SshConnectionController ssh) async {
    if (controller.session?.sshCommandTargets != null) {
      await _manageChatDevices(context, ssh);
      return;
    }
    final api = controller.api;
    await ssh.refreshAliases();
    if (!context.mounted ||
        !identical(api, controller.api) ||
        !_canSwitchCommandTarget) {
      return;
    }
    final grant = ssh.execution;
    final choice = await showDialog<({String? alias, bool start})>(
      context: context,
      builder: (context) => SimpleDialog(
        title: const Text('Chat command target'),
        children: [
          if (controller.promptBlocked &&
              !_chatTargetFailed &&
              ssh.error.isEmpty)
            SimpleDialogOption(
              onPressed: () =>
                  Navigator.pop(context, (alias: null, start: true)),
              child: Text(grant == null
                  ? 'Start a new chat on this laptop'
                  : 'Start a new chat on ${grant['name'] ?? grant['target']}'),
            ),
          SimpleDialogOption(
            onPressed: () =>
                Navigator.pop(context, (alias: null, start: false)),
            child: const Text('This laptop · disconnect SSH commands'),
          ),
          for (final alias in ssh.aliases)
            SimpleDialogOption(
              onPressed: () =>
                  Navigator.pop(context, (alias: alias, start: false)),
              child: Text('Connect to $alias'),
            ),
          if (ssh.aliases.isEmpty)
            const Padding(
              padding: EdgeInsets.symmetric(horizontal: 24, vertical: 8),
              child: Text(
                  'No OpenSSH aliases found. Use Devices to connect by address.'),
            ),
        ],
      ),
    );
    if (choice == null ||
        !context.mounted ||
        !identical(api, controller.api) ||
        !_canSwitchCommandTarget ||
        ssh.busy) {
      return;
    }
    if (!choice.start) {
      _chatTargetFailed = true;
      controller.beginSshTargetChange();
      try {
        if (choice.alias != null) {
          await ssh.connect(choice.alias!, reloadSession: false);
          if (ssh.error.isEmpty && identical(api, controller.api)) {
            {
              await ssh.setExecution(true, reloadSession: false);
            }
          }
        } else {
          await ssh.setExecution(false, reloadSession: false);
        }
      } finally {
        controller.endSshTargetChange();
      }
      if (!context.mounted || !identical(api, controller.api)) return;
      if (ssh.error.isNotEmpty ||
          (choice.alias != null &&
              (ssh.execution?['execution'] != true ||
                  ssh.execution?['target'] != choice.alias)) ||
          (choice.alias == null && ssh.execution != null)) {
        final message = ssh.execution == null
            ? 'SSH command access could not be confirmed. Reconnect before continuing.'
            : 'The requested target could not be selected.';
        await showDialog<void>(
          context: context,
          builder: (context) => AlertDialog(
            title: const Text('Target switch failed'),
            content: Text('$message\n\n${ssh.error}'),
            actions: [
              TextButton(
                  onPressed: () => Navigator.pop(context),
                  child: const Text('Close'))
            ],
          ),
        );
        return;
      }
    }
    _chatTargetFailed = false;
    if (!context.mounted) return;
    final target = ssh.execution?['name'] ?? ssh.execution?['target'];
    final start = choice.start ||
        await showDialog<bool>(
              context: context,
              builder: (context) => AlertDialog(
                title: Text(target == null
                    ? 'Start a new chat on this laptop?'
                    : 'Start a new chat on $target?'),
                content: const Text('The current chat stays in history.'),
                actions: [
                  TextButton(
                      onPressed: () => Navigator.pop(context, false),
                      child: const Text('Later')),
                  FilledButton(
                      onPressed: () => Navigator.pop(context, true),
                      child: const Text('Start new chat')),
                ],
              ),
            ) ==
            true;
    if (start &&
        context.mounted &&
        identical(api, controller.api) &&
        _canSwitchCommandTarget) {
      final expected = ssh.execution?['connection_id'];
      await _startNewChat(retainCurrent: true);
      final attached = controller.session?.sshCommandTarget;
      if (attached?['connection_id'] != expected ||
          (target != null &&
              (expected == null || attached?['execution'] != true))) {
        controller.beginSshTargetChange();
        controller.endSshTargetChange();
        _chatTargetFailed = true;
      }
    }
  }

  Future<void> _manageChatDevices(
      BuildContext context, SshConnectionController ssh) async {
    final api = controller.api;
    await ssh.load();
    if (!context.mounted ||
        !identical(api, controller.api) ||
        !_canSwitchCommandTarget) {
      return;
    }
    final choice = await showDialog<({String? alias, String? disconnect})>(
      context: context,
      builder: (context) => SimpleDialog(
        title: const Text('Devices available in this chat'),
        children: [
          const Padding(
              padding: EdgeInsets.fromLTRB(24, 8, 24, 16),
              child: Text(
                  'Name a device in your message or voice request. This laptop is also available. Each SSH command needs approval.')),
          for (final device in ssh.connections)
            ListTile(
                title: Text('${device['name'] ?? device['target']}'),
                subtitle: Text('${device['target']} · Commands enabled'),
                trailing: TextButton(
                    onPressed: () => Navigator.pop(context, (
                          alias: null,
                          disconnect: device['connection_id'] as String
                        )),
                    child: const Text('Disconnect'))),
          for (final alias in ssh.aliases.where(
              (alias) => !ssh.connections.any((c) => c['target'] == alias)))
            SimpleDialogOption(
                onPressed: () =>
                    Navigator.pop(context, (alias: alias, disconnect: null)),
                child: Text('Connect $alias')),
          const Padding(
              padding: EdgeInsets.symmetric(horizontal: 24, vertical: 8),
              child: Text(
                  'To connect by address or verify a new host, open Devices.')),
        ],
      ),
    );
    if (choice == null ||
        !context.mounted ||
        !identical(api, controller.api) ||
        !_canSwitchCommandTarget) {
      return;
    }
    controller.beginSshTargetChange();
    try {
      if (choice.disconnect != null) {
        await ssh.disconnectDevice(choice.disconnect!);
      } else if (choice.alias != null) {
        await ssh.connect(choice.alias!, reloadSession: false);
        if (ssh.error.isEmpty && identical(api, controller.api)) {
          await ssh.setExecution(true, reloadSession: false);
        }
      }
      if (identical(api, controller.api)) await controller.refresh();
    } finally {
      controller.endSshTargetChange();
    }
    if (context.mounted &&
        ssh.error.isNotEmpty &&
        identical(api, controller.api)) {
      await showDialog<void>(
          context: context,
          builder: (context) => AlertDialog(
                  title: const Text('SSH device unavailable'),
                  content: Text(ssh.error),
                  actions: [
                    TextButton(
                        onPressed: () => Navigator.pop(context),
                        child: const Text('Close'))
                  ]));
    }
  }

  void _observeConnection() {
    if (!identical(observedApi, controller.api)) {
      observedApi = controller.api;
      readiness.bind(controller.api);
      deviceInventory.bind(controller.api);
      _bindWorkspaceOwners();
    }
    _restoreInspectorIfReady();
    final owner = inspector,
        snapshot = controller.session,
        instance = readiness.current?.serviceInstance;
    if (owner?.descriptor != null) {
      if (!controller.connected ||
          snapshot == null ||
          snapshot.id != owner!.descriptor!.sessionId) {
        owner!.invalidate();
      } else if (instance != null) {
        owner.acceptSnapshot(snapshot, serviceInstanceId: instance);
      }
    }
  }

  Future<void> _restartSaved() async {
    if (restarting ||
        basics.busy ||
        _settingsBusy ||
        controller.busy ||
        controller.session?.running == true) {
      return;
    }
    if (!await _mayNavigate(deferDiscard: true) || !mounted) return;
    restarting = true;
    final original = controller.api;
    String? ticket;
    try {
      if (original is! RuntimeConfigurationApi ||
          (configuredCoordinator == null && widget.onRestartSaved == null)) {
        throw StateError(
          'This service is not owned by this desktop. Restart it through its owner.',
        );
      }
      await componentSettings.load();
      await readiness.bind(original);
      final saved = RuntimeConfiguration.fromJson(
        componentSettings.snapshot['configuration'] as Json,
      );
      final observed = readiness.current;
      if (observed?.configuration?.owner != saved.owner) {
        throw StateError(
          'Running and saved configuration ownership could not be matched.',
        );
      }
      final revision = componentSettings.snapshot['revision'];
      if (!mounted) return;
      final accepted = await showDialog<bool>(
        context: navigatorKey.currentContext!,
        builder: (context) => AlertDialog(
          title: const Text('Restart with saved configuration?'),
          content: Text(
            'Startup model: ${observed!.configuration!.modelName}\nSaved model: ${saved.modelName}\nWorkspace: ${saved.workspace}\nThe idle conversation closes. Completed tools remain completed. No inference test or model download is run.',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('Cancel'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('Restart now'),
            ),
          ],
        ),
      );
      if (accepted != true ||
          !mounted ||
          !identical(original, controller.api)) {
        return;
      }
      if (!await _discardApprovedSettings() || !mounted) return;
      await componentSettings.load();
      if (componentSettings.error.isNotEmpty ||
          componentSettings.snapshot['revision'] != revision) {
        throw StateError('Saved settings changed. Review the restart again.');
      }
      ticket = await (original as RuntimeConfigurationApi).prepareRestart(
        observed!.serviceInstance,
      );
      if (widget.installed != null) {
        await widget.onRestartSaved!(saved.fingerprint);
      } else {
        final reply = await setup.backend.execute(
          SetupRequest(
            id: 'restart-${DateTime.now().microsecondsSinceEpoch}',
            operation: 'resume',
            selection: const {},
          ),
        );
        if (!reply.ok) throw StateError(reply.reason);
        await _connectConfigured({
          ...reply.result,
          'expected_fingerprint': saved.fingerprint,
        });
      }
      ticket = null;
    } catch (e) {
      if (mounted) {
        setState(
          () => connectionNotice = e is StateError
              ? e.message.toString()
              : 'Restart failed. Inspect the saved configuration and local service before retrying.',
        );
      }
    } finally {
      if (ticket != null && original is RuntimeConfigurationApi) {
        try {
          await (original as RuntimeConfigurationApi).resumeAdmission(ticket);
        } catch (_) {
          /* Owned process may already be stopped. */
        }
      }
      restarting = false;
    }
  }

  final navigatorKey = GlobalKey<NavigatorState>();
  final scaffoldKey = GlobalKey<ScaffoldState>();
  final navigationFocus = <String, FocusNode>{};
  final drawerNavigationFocus = <String, FocusNode>{};
  final conversationDraft = TextEditingController();
  bool _navigating = false;

  final collaborationForms = <OdessyApi, SettingsFormController<int>>{};
  SettingsFormController<int> _collaborationForm() =>
      collaborationForms.putIfAbsent(controller.api, () {
        final owner = controller.api;
        return SettingsFormController<int>(
          field: SettingField<int>(
            source: 'service collaboration settings',
            applyTiming: 'new sessions',
            parse: int.tryParse,
            validate: (v) =>
                v < 0 || v > 32 ? 'Enter a whole number from 0 to 32.' : null,
          ),
          read: () async {
            final result = await controller.loadSettings();
            if (!identical(owner, controller.api)) {
              throw StateError('Connection changed');
            }
            return (result['settings'] as Map)['max_consultations'] as int;
          },
          write: (value) async {
            if (!identical(owner, controller.api)) {
              throw StateError('Connection changed');
            }
            await controller.updateConsultationLimit(value);
          },
        );
      });
  bool get _settingsBusy =>
      componentSettings.busy || collaborationForms.values.any((f) => f.loading);
  InstalledCoordinatorHandle? configuredCoordinator;
  int configuredEpoch = 0;
  late final MaintenanceController maintenance, pairing, installerEngine;
  InstalledManageController? installManagement;
  final CredentialStore credentials = MemoryCredentialStore();
  final CredentialStore? credentialVault =
      Platform.isWindows ? WindowsCredentialStore() : null;
  late final AppLifecycleListener lifecycle;
  ThemeMode get mode => preferenceMode;
  String page = 'Conversation';
  int setupStep = 0;
  String settingsSection = SettingsSections.general;
  String connectionNotice = '';
  Future<void> _activateSaved() async {
    if (restarting) return;
    if (configuredCoordinator != null || controller.connected) {
      await _restartSaved();
      return;
    }
    if (setup.busy ||
        _settingsBusy ||
        setup.completing ||
        controller.busy ||
        controller.session?.running == true) {
      return;
    }
    setState(() => connectionNotice = '');
    if (widget.installed != null) {
      widget.onConfigured?.call();
      return;
    }
    await setup.restore();
    if (!mounted) return;
    setState(
      () => connectionNotice = setup.error.isNotEmpty
          ? setup.error
          : controller.connected
              ? ''
              : 'No saved model is available. Choose a model in Settings first.',
    );
  }

  Future<void> _openSettings([
    String section = SettingsSections.general,
  ]) async {
    if (page == 'Settings' && settingsSection == section) {
      scaffoldKey.currentState?.closeDrawer();
      return;
    }
    if (!await _mayNavigate() || !mounted) return;
    await voice.release();
    if (!mounted) return;
    setState(() {
      page = 'Settings';
      settingsSection = section;
    });
    scaffoldKey.currentState?.closeDrawer();
  }

  Future<void> _navigate(String route) async {
    if (route == page) {
      scaffoldKey.currentState?.closeDrawer();
      return;
    }
    if (!await _mayNavigate() || !mounted) return;
    if (page == 'Conversation' && route != page) await voice.release();
    if (!mounted) return;
    setState(() => page = route);
    scaffoldKey.currentState?.closeDrawer();
  }

  Future<bool> _discardApprovedSettings() async {
    await preferences.discard();
    final form = collaborationForms[controller.api];
    if (form != null && form.dirty) {
      await form.load();
      if (form.error != null || form.dirty) return false;
    }
    final section = componentSettings.activeSection;
    if (section != null && componentSettings.dirty) {
      componentSettings.discard(section);
    }
    return true;
  }

  Future<bool> _mayNavigate({bool deferDiscard = false}) async {
    if (_navigating || _settingsBusy || preferences.saving) {
      return false;
    }
    final context = navigatorKey.currentContext;
    if (context == null) return true;
    _navigating = true;
    try {
      if (!await confirmSettingsNavigation(
        context,
        componentSettings,
        deferDiscard: true,
      )) {
        return false;
      }
      if (!mounted || !context.mounted) return false;
      if (preferences.dirty) {
        final discard = await showDialog<bool>(
          context: context,
          builder: (context) => AlertDialog(
            title: const Text('Unsaved appearance changes'),
            content: const Text(
              'Discard the appearance draft or keep editing.',
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(context, false),
                child: const Text('Keep editing'),
              ),
              FilledButton(
                onPressed: () => Navigator.pop(context, true),
                child: const Text('Discard changes'),
              ),
            ],
          ),
        );
        if (discard != true || !mounted || !context.mounted) return false;
      }
      if (!await confirmFormNavigation(
        context,
        collaborationForms[controller.api],
        deferDiscard: true,
      )) {
        return false;
      }
      return deferDiscard || await _discardApprovedSettings();
    } finally {
      _navigating = false;
    }
  }

  @override
  void initState() {
    super.initState();
    controller = DesktopSession(widget.api ?? DisconnectedApi());
    if (Platform.isWindows) unawaited(_enableCustomCaption());
    basics = BasicsController(controller);
    shellLayoutStore = widget.shellLayoutStore ??
        (controller.api.isDemo
            ? MemoryShellLayoutStore()
            : LocalShellLayoutStore.forUser());
    shellLoad = _loadShellLayout();
    unawaited(shellLoad);
    preferences = DesktopPreferencesController(widget.preferencesStore ??
        (controller.api.isDemo
            ? _DemoPreferencesStore()
            : LocalPreferencesStore.forUser()));
    unawaited(preferences.load());
    jobs = JobsController(controller);
    handoffs = HandoffController(controller);
    voice = VoiceController(controller);
    readiness.addListener(_restoreInspectorIfReady);
    controller.addListener(_observeConnection);
    _observeConnection();
    setup = SetupController(
      widget.setupBackend ?? LocalSetupBackend(),
      onConnect: _connectConfigured,
      onCancelConnect: () async {
        ++configuredEpoch;
        await configuredCoordinator?.stop();
      },
    )..output = LocalSetupBackend.defaultOutput();
    componentSettings = ComponentSettingsController(
      setup.backend,
      root: widget.installed?['root'] as String? ?? '',
      applyVoice: (fingerprint) async {
        final api = controller.api;
        if (api is! LiveVoiceConfigurationApi) {
          return 'Saved. Restart the coordinator to apply audio settings.';
        }
        final reply = await (api as LiveVoiceConfigurationApi)
            .applyVoiceConfiguration(fingerprint);
        if (!identical(api, controller.api)) {
          throw StateError('Connection changed while applying audio settings.');
        }
        await readiness.bind(api);
        await voice.refresh();
        if (reply['status'] != 'applied' && reply['status'] != 'deferred') {
          throw StateError('Invalid audio configuration acknowledgment.');
        }
        return reply['message'] as String;
      },
    );
    maintenance = MaintenanceController(LocalSetupBackend());
    installerEngine = MaintenanceController(LocalSetupBackend());
    pairing = MaintenanceController(LocalSetupBackend());
    if (widget.localDesktop) {
      const root = String.fromEnvironment('ODESSY_DESKTOP_ROOT');
      final link = '$root/build/odessy-link/odessy-link.exe';
      if (root.isNotEmpty && File(link).existsSync()) {
        pairing.update({'link': link});
      }
    }
    final installed = widget.installed;
    if (installed != null) {
      installManagement = InstalledManageController(
        widget.managementBackend ?? LocalSetupBackend(),
        progressBackend: widget.managementBackend ?? LocalSetupBackend(),
        spec: {...installed, 'root': installed['root']},
      )..load();
    }
    lifecycle = AppLifecycleListener(
      onExitRequested: () async {
        if (!await _mayNavigate()) return AppExitResponse.cancel;
        await voice.release();
        await componentSettings.shutdown();
        for (final form in collaborationForms.values) {
          await form.shutdown();
        }
        await controller.shutdown();
        await setup.shutdown();
        await configuredCoordinator?.stop();
        await widget.onShutdownOwned?.call();
        await widget.onExitApproved?.call();
        await deviceInventory.shutdown();
        await maintenance.shutdown();
        await installerEngine.shutdown();
        await pairing.shutdown();
        installManagement?.dispose();
        installManagement = null;
        return AppExitResponse.exit;
      },
    );
    if (widget.restoreConfiguration && widget.installed == null) {
      _restoreConfiguration();
    } else {
      controller.start();
    }
  }

  Future<void> _restoreConfiguration() async {
    await controller.start();
    if (!mounted) return;
    await setup.restore();
    if (mounted && setup.error.isNotEmpty) setState(() => page = 'Settings');
  }

  @override
  void dispose() {
    unawaited(sessionModelCredentials.clear().catchError((Object _) {}));
    for (final node in [
      ...navigationFocus.values,
      ...drawerNavigationFocus.values
    ]) {
      node.dispose();
    }
    lifecycle.dispose();
    basics.dispose();
    conversationDraft.dispose();
    monitoring.dispose();
    preferences.dispose();
    projects?.dispose();
    inspector?.dispose();
    deviceInventory.dispose();
    jobs.dispose();
    handoffs.dispose();
    controller.removeListener(_observeConnection);
    executionHosts?.dispose();
    sshConnections?.dispose();
    voice.dispose();
    readiness.dispose();
    componentSettings.dispose();
    for (final form in collaborationForms.values) {
      form.dispose();
    }
    controller.dispose();
    setup.dispose();
    configuredCoordinator?.stop();
    maintenance.dispose();
    installerEngine.dispose();
    pairing.dispose();
    installManagement?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
      listenable: preferences,
      builder: (context, _) => MaterialApp(
          navigatorKey: navigatorKey,
          title: 'Odessy',
          debugShowCheckedModeBanner: false,
          theme: odessyTheme(Brightness.light),
          darkTheme: odessyTheme(Brightness.dark,
              trojan: preferences.value.theme == DesktopTheme.trojan),
          themeAnimationStyle:
              MediaQuery.maybeDisableAnimationsOf(context) == true
                  ? AnimationStyle.noAnimation
                  : const AnimationStyle(
                      duration: Duration(milliseconds: 180),
                      curve: Curves.easeOutCubic),
          themeMode: preferenceMode,
          builder: (context, child) {
            final media = MediaQuery.of(context),
                scale = preferences.value.textScale;
            return MediaQuery(
              data: media.copyWith(
                textScaler: _PreferenceTextScaler(media.textScaler, scale),
              ),
              child: WindowTheme(
                opaqueSurfaces: preferences.value.reduceTransparency,
                child: child!,
              ),
            );
          },
          home: ListenableBuilder(
              listenable: Listenable.merge([
                controller,
                basics,
                setup,
                componentSettings,
                readiness,
                voice,
                deviceInventory
              ]),
              builder: (context, _) =>
                  LayoutBuilder(builder: (context, constraints) {
                    final narrow = constraints.maxWidth < 900 ||
                        (inspectorOpen && constraints.maxWidth < 1100);
                    final inSettings =
                        DesktopNavigation.parent(page) == 'Settings';
                    final showSidebar =
                        !inSettings && !narrow && !sidebarCollapsed;
                    final showDrawer = !inSettings && narrow;
                    final sidebarButton = inSettings
                        ? null
                        : IconButton(
                            key: const Key('sidebar-toggle'),
                            tooltip: narrow
                                ? 'Open navigation menu'
                                : sidebarCollapsed
                                    ? 'Expand sidebar'
                                    : 'Collapse sidebar',
                            onPressed: narrow
                                ? () => scaffoldKey.currentState?.openDrawer()
                                : _toggleSidebar,
                            icon: Icon(
                                showSidebar
                                    ? Icons.view_sidebar
                                    : Icons.view_sidebar_outlined,
                                size: 18));

                    return Scaffold(
                        key: scaffoldKey,
                        drawer: showDrawer
                            ? Drawer(
                                child: Row(children: [
                                _iconRail(context,
                                    drawer: true,
                                    sidebarButton: IconButton(
                                      tooltip: 'Close navigation menu',
                                      onPressed: () => scaffoldKey.currentState
                                          ?.closeDrawer(),
                                      icon: const Icon(Icons.view_sidebar,
                                          size: 18),
                                    )),
                                Expanded(child: _sidebar(context))
                              ]))
                            : null,
                        appBar: customCaption
                            ? WindowCaption(sidebarButton: sidebarButton)
                            : null,
                        body: Row(children: [
                          _iconRail(context,
                              sidebarButton:
                                  customCaption ? null : sidebarButton,
                              showBrand: !customCaption),
                          const VerticalDivider(width: 1),
                          if (showSidebar)
                            SizedBox(
                                key: const Key('project-chat-sidebar'),
                                width: constraints.maxWidth >= 1280 ? 296 : 256,
                                child: GlassSurface(
                                    radius: 0,
                                    reduceTransparency:
                                        preferences.value.reduceTransparency,
                                    child: _sidebar(context))),
                          if (showSidebar) const VerticalDivider(width: 1),
                          Expanded(
                              child: Column(children: [
                            Padding(
                                padding: const EdgeInsets.symmetric(
                                    horizontal: 16, vertical: 10),
                                child: Row(children: [
                                  if (DesktopNavigation.parent(page) != page)
                                    IconButton(
                                        tooltip:
                                            'Back to ${DesktopNavigation.title(DesktopNavigation.parent(page))}',
                                        onPressed: () => _navigate(
                                            DesktopNavigation.parent(page)),
                                        icon: const Icon(Icons.arrow_back,
                                            size: 20)),
                                  Expanded(
                                      child: Semantics(
                                          header: true,
                                          child: Text(
                                              page == 'Conversation'
                                                  ? _chatTitle
                                                  : DesktopNavigation.title(
                                                      page),
                                              key: const Key('workspace-title'),
                                              maxLines: 1,
                                              overflow: TextOverflow.ellipsis,
                                              style: Theme.of(context)
                                                  .textTheme
                                                  .titleMedium))),
                                  if (constraints.maxWidth >= 600)
                                    _badge(
                                        context,
                                        controller.api is DisconnectedApi
                                            ? (setup.saved ||
                                                    setup.activeSelection !=
                                                        null
                                                ? 'OFFLINE'
                                                : 'NOT CONFIGURED')
                                            : controller.api.isDemo
                                                ? 'DEMO'
                                                : controller.connected
                                                    ? 'CONNECTED'
                                                    : 'DISCONNECTED',
                                        controller.api.isDemo
                                            ? Theme.of(context).voyageHighlight
                                            : controller.connected
                                                ? Theme.of(context)
                                                    .voyageSuccess
                                                : Theme.of(context)
                                                    .voyageCaution),
                                  const SizedBox(width: 10),
                                  if (constraints.maxWidth >= 600 &&
                                      (widget.localDesktop ||
                                          controller.api
                                              is SessionDirectoryApi))
                                    IconButton(
                                      tooltip: 'Start new session',
                                      icon: const Icon(
                                        Icons.add_comment_outlined,
                                        size: 20,
                                      ),
                                      onPressed: controller.busy ||
                                              controller.session?.running ==
                                                  true
                                          ? null
                                          : () => _newSession(context),
                                    ),
                                  IconButton(
                                    tooltip: 'Connect local service',
                                    icon: const Icon(
                                      Icons.cable_outlined,
                                      size: 20,
                                    ),
                                    onPressed:
                                        controller.session?.running == true
                                            ? null
                                            : () => _connect(context),
                                  ),
                                  if (constraints.maxWidth >= 600)
                                    ThemeSwitchButton(
                                        theme: preferences.value.theme,
                                        onPressed: _toggleTheme),
                                  if (page == 'Conversation')
                                    ConversationSessionMenu(
                                        controller: controller),
                                  if (page == 'Conversation')
                                    IconButton(
                                        tooltip: inspectorOpen
                                            ? 'Close workspace inspector'
                                            : 'Open workspace inspector',
                                        onPressed: inspector == null
                                            ? null
                                            : () {
                                                if (inspectorOpen) {
                                                  _closeInspector();
                                                } else {
                                                  unawaited(_openInspector());
                                                }
                                              },
                                        icon: Icon(
                                            inspectorOpen
                                                ? Icons.vertical_split
                                                : Icons.vertical_split_outlined,
                                            size: 20)),
                                ])),
                            const VoyageHeaderTrim(),
                            if (shellLayoutError != null)
                              Text(shellLayoutError!,
                                  style: TextStyle(
                                      color:
                                          Theme.of(context).colorScheme.error)),
                            if (page == 'Conversation' && basics.error != null)
                              ComponentStateBanner(
                                  message: basics.error!,
                                  tone: BannerTone.error),
                            if ([
                              'preparing',
                              'recording',
                              'transcribing',
                              'speaking',
                              'cancelling',
                            ].contains(voice.snapshot?.state))
                              ComponentStateBanner(
                                message:
                                    'Audio ${voice.snapshot!.state} on ${voice.snapshot!.host}. Cancel stops audio; completed actions remain completed.',
                                actions: [
                                  TextButton(
                                    onPressed: () => voice.command(
                                      voice.snapshot?.captureId == null
                                          ? 'stop_playback'
                                          : 'cancel_capture',
                                    ),
                                    child: const Text('Cancel audio'),
                                  ),
                                ],
                              ),
                            if (controller.api is DisconnectedApi)
                              ComponentStateBanner(
                                message: connectionNotice.isNotEmpty
                                    ? connectionNotice
                                    : setup.saved ||
                                            setup.activeSelection != null
                                        ? DesktopCopy.offline
                                        : DesktopCopy.unconfigured,
                                actions: [
                                  TextButton(
                                    onPressed: () =>
                                        _openSettings(SettingsSections.models),
                                    child: const Text('Configure model'),
                                  ),
                                  TextButton(
                                    onPressed: setup.busy ||
                                            setup.completing ||
                                            controller.session?.running ==
                                                true ||
                                            (widget.installed != null &&
                                                widget.onConfigured == null)
                                        ? null
                                        : _activateSaved,
                                    child: const Text(
                                      'Connect saved configuration',
                                    ),
                                  ),
                                ],
                              ),
                            if (controller.error.isNotEmpty &&
                                page != 'Conversation')
                              ComponentStateBanner(
                                message: modelErrorGuidance(controller.error) ??
                                    controller.error,
                                tone: BannerTone.error,
                                actions: [
                                  TextButton(
                                    onPressed: controller.refresh,
                                    child: const Text('Refresh'),
                                  ),
                                ],
                              ),
                            if (connectionNotice.isNotEmpty &&
                                controller.api is! DisconnectedApi)
                              ComponentStateBanner(
                                message: connectionNotice,
                                tone: BannerTone.error,
                              ),
                            Expanded(
                                child: switch (page) {
                              'Device details' => _devicePage(),
                              'Plugins' => PluginsPage(api: controller.api),
                              'Jobs' => JobsPage(controller: jobs),
                              'Handoffs' => HandoffPage(controller: handoffs),
                              'Saved conversation' => SavedChatView(
                                  controller: basics,
                                  onManage: () => _openBasics()),
                              'History & tools' => BasicsPage(
                                  onOpenConversation: _openSavedConversation,
                                  controller: basics,
                                  initialTab: basicsTab,
                                  workspaceLabel: readiness
                                      .current?.configuration?.workspace,
                                  onResume: _resumeSavedConversation),
                              'Activity & usage' =>
                                controller.api is UsageHistoryApi
                                    ? UsageHistoryDashboard(session: controller)
                                    : ActivityUsagePage(
                                        events: controller.session?.events ??
                                            const [],
                                        connected: controller.connected,
                                      ),
                              'Monitor' || 'Devices' => DevicesHub(
                                  session: controller,
                                  monitoring: monitoring,
                                  devices: deviceInventory,
                                  onManagePairing: () =>
                                      _navigate('Local pairing'),
                                  initialPerformance: page == 'Monitor',
                                  onConnect: () => _navigate('Pairing'),
                                ),
                              'Workspaces' when projects != null =>
                                ProjectCatalogPage(
                                  controller: projects!,
                                  onOpenSession: (sid) =>
                                      unawaited(_openSession(sid)),
                                  onConfigureWorkspace: () =>
                                      _navigate('Workspace configuration'),
                                ),
                              'Workspaces' ||
                              'Workspace configuration' =>
                                WorkspacePage(
                                  readiness: readiness,
                                  connected: controller.connected,
                                  componentController: componentSettings,
                                  backend: setup.backend,
                                  root: widget.installed?['root'] as String? ??
                                      '',
                                  picker: const FileSelectorPicker(),
                                ),
                              'Setup' => SetupWizardPage(
                                  key: ValueKey(setupStep),
                                  controller: setup,
                                  initialStep: setupStep,
                                  picker: const FileSelectorPicker(),
                                ),
                              'Manage installation' => ManagePage(
                                  controller: installManagement!,
                                  external: runningOutsideInstallation(
                                      widget.installed?['root'] as String? ??
                                          ''),
                                  onOpenMaintenance: () =>
                                      installManagement!.openMaintenance()),
                              'Get started' => GetStartedPage(
                                  controller: installManagement!,
                                  picker: const FileSelectorPicker(),
                                  onStart: widget.onConfigured ??
                                      () =>
                                          setState(() => page = 'Conversation'),
                                  onClose: () =>
                                      setState(() => page = 'Conversation')),
                              'Voice setup' => GetStartedPage(
                                  controller: installManagement!,
                                  picker: const FileSelectorPicker(),
                                  initialVoice: true,
                                  onStart: widget.onConfigured ?? () {},
                                  onClose: () =>
                                      setState(() => page = 'Conversation')),
                              'Installer' => MaintenancePage(
                                  key: const ValueKey('installer-engine'),
                                  controller: installerEngine,
                                  installer: true),
                              'Maintenance' =>
                                MaintenancePage(controller: maintenance),
                              'Pairing' => ExecutionHostsPage(
                                  key: const ValueKey('execution-hosts'),
                                  controller: _executionHostController(),
                                  ssh: _sshConnectionController()),
                              'Local pairing' => MaintenancePage(
                                  key: const ValueKey('pairing'),
                                  controller: pairing,
                                  pairing: true),
                              'Settings' => SettingsPage(
                                  onStartNewSession: () => _newSession(context),
                                  preferencesController: preferences,
                                  readiness: readiness,
                                  onRestartSaved: ((configuredCoordinator != null ||
                                              widget.onRestartSaved != null) &&
                                          readiness.current?.configuration !=
                                              null)
                                      ? _restartSaved
                                      : null,
                                  key: ValueKey(
                                      (controller.api, settingsSection)),
                                  initialSection: settingsSection,
                                  controller: controller,
                                  componentController: componentSettings,
                                  configurationBackend: setup.backend,
                                  formController: _collaborationForm(),
                                  installationRoot:
                                      widget.installed?['root'] as String? ??
                                          '',
                                  installed: widget.installed != null,
                                  modelConfigured:
                                      (widget.installed?['model_configured'] == true ||
                                          (setup.activeSelection ??
                                                  (setup.saved
                                                      ? setup.selection
                                                      : const {}))['model'] !=
                                              null),
                                  voiceEnabled: (widget.installed?['voice_enabled'] == true ||
                                      ((setup.activeSelection ?? (setup.saved ? setup.selection : const {}))['voice'] as Map?)?['enabled'] == true),
                                  theme: preferences.value.theme,
                                  onToggleTheme: _toggleTheme,
                                  onOpenDevices: () => _navigate('Devices'),
                                  onOpenPairingTools: () => _navigate('Local pairing'),
                                  onOpenConversation: () => _navigate('Conversation'),
                                  onConnectSaved: setup.busy || setup.completing || controller.session?.running == true || (widget.installed != null && widget.onConfigured == null) ? null : _activateSaved,
                                  onOpenInstaller: () => _navigate('Installer'),
                                  onOpenMaintenance: () => _navigate('Maintenance'),
                                  maintenanceBlocked: controller.session?.running == true,
                                  onOpenGetStarted: () => setState(() {
                                        page = 'Settings';
                                      }),
                                  onOpenVoice: () => setState(() {
                                        page = 'Settings';
                                      }),
                                  onOpenManagement: widget.installed == null ? null : () => setState(() => page = 'Manage installation')),
                              _ => LayoutBuilder(builder: (context, box) {
                                  // Keep the inspector on the right. Reserve a usable chat
                                  // width; very small windows use a dismissible sheet.
                                  final sideBySide = box.maxWidth >= 608;
                                  final panelWidth = sideBySide
                                      ? inspectorWidth.clamp(
                                          280.0,
                                          (box.maxWidth - 328)
                                              .clamp(280.0, 480.0))
                                      : (box.maxWidth - 48).clamp(0.0, 390.0);
                                  final conversation = ConversationPage(
                                      accessMode: basics.mode?.mode,
                                      accessModeDescription:
                                          basics.modeDescription,
                                      supportedAccessModes:
                                          basics.mode?.supported ?? const [],
                                      onAccessModeChanged: basics.canAct &&
                                              basics.mode?.supported
                                                      .isNotEmpty ==
                                                  true &&
                                              !controller.busy &&
                                              controller.session?.running !=
                                                  true
                                          ? (value) =>
                                              unawaited(basics.setMode(value))
                                          : null,
                                      draftController: conversationDraft,
                                      commandTarget:
                                          _chatCommandTarget(context),
                                      voice: voice,
                                      inspector: inspector,
                                      controller: controller,
                                      readiness: readiness,
                                      onOpenInspector: inspector == null
                                          ? null
                                          : _openInspector,
                                      onOpenModels: () => _openSettings(
                                          SettingsSections.models));
                                  final panel = inspectorOpen &&
                                          inspector != null
                                      ? WorkspaceInspector(
                                          controller: inspector!,
                                          activity: controller.session?.events
                                                      .isNotEmpty ==
                                                  true
                                              ? SessionActivity(
                                                  events: controller
                                                      .session!.events)
                                              : null,
                                          onOpenHistory: controller.session
                                                      ?.conversationId !=
                                                  null
                                              ? () => unawaited(
                                                  _openBasics('History'))
                                              : null,
                                          onOpenTerminal: () => unawaited(
                                              _openBasics('Terminal')),
                                          onClose: _closeInspector)
                                      : null;
                                  return CallbackShortcuts(
                                      bindings: {
                                        if (panel != null)
                                          const SingleActivator(
                                                  LogicalKeyboardKey.escape):
                                              _closeInspector,
                                      },
                                      child: Stack(children: [
                                        Positioned.fill(
                                          right: panel != null && sideBySide
                                              ? panelWidth + 8
                                              : 0,
                                          bottom: 0,
                                          child: conversation,
                                        ),
                                        if (panel != null && !sideBySide)
                                          Positioned.fill(
                                            child: ModalBarrier(
                                              color: Colors.black26,
                                              dismissible: true,
                                              onDismiss: _closeInspector,
                                              semanticsLabel:
                                                  'Close workspace inspector',
                                            ),
                                          ),
                                        if (panel != null && sideBySide)
                                          Positioned(
                                            top: 0,
                                            bottom: 0,
                                            right: panelWidth,
                                            width: 8,
                                            child: Semantics(
                                              label:
                                                  'Resize workspace inspector',
                                              child: MouseRegion(
                                                cursor: SystemMouseCursors
                                                    .resizeColumn,
                                                child: GestureDetector(
                                                  key: const Key(
                                                      'inspector-resize-handle'),
                                                  behavior:
                                                      HitTestBehavior.opaque,
                                                  onHorizontalDragUpdate:
                                                      (event) => setState(() =>
                                                          inspectorWidth =
                                                              (inspectorWidth -
                                                                      event
                                                                          .delta
                                                                          .dx)
                                                                  .clamp(320.0,
                                                                      480.0)),
                                                  onHorizontalDragEnd: (_) =>
                                                      _saveShellLayout(),
                                                  child: Center(
                                                      child: Container(
                                                          width: 1,
                                                          color: Theme.of(
                                                                  context)
                                                              .dividerColor)),
                                                ),
                                              ),
                                            ),
                                          ),
                                        if (panel != null)
                                          Positioned(
                                            top: 0,
                                            bottom: 0,
                                            right: 0,
                                            width: panelWidth,
                                            child: panel,
                                          ),
                                      ]));
                                }),
                            }),
                          ])),
                        ]));
                  }))));
  Future<void> _inspectDevice(String id) async {
    if (!await _mayNavigate() || !mounted) return;
    await voice.release();
    if (!mounted) return;
    deviceInventory.select(id);
    setState(() => page = 'Device details');
    scaffoldKey.currentState?.closeDrawer();
  }

  Widget _iconRail(BuildContext context,
          {bool drawer = false,
          Widget? sidebarButton,
          bool showBrand = true}) =>
      AppIconRail(
          sidebarButton: sidebarButton,
          showBrand: showBrand,
          navigationFocus: drawer ? drawerNavigationFocus : navigationFocus,
          settingsSelected: page == 'Settings',
          onSettings: _openSettings,
          destinations: [
            SidebarDestination(
                label: 'Assistant',
                icon: Icons.chat_bubble_outline,
                selected: page == 'Conversation',
                onTap: () => _navigate('Conversation')),
            SidebarDestination(
                label: 'Activity & usage',
                icon: Icons.insights_outlined,
                selected: page == 'Activity & usage',
                onTap: () => _navigate('Activity & usage')),
            SidebarDestination(
                label: 'Devices',
                icon: Icons.devices_outlined,
                selected:
                    ['Devices', 'Monitor', 'Device details'].contains(page),
                onTap: () => _navigate('Devices')),
            SidebarDestination(
                label: 'Plugins',
                icon: Icons.extension_outlined,
                selected: page == 'Plugins',
                onTap: () => _navigate('Plugins')),
            SidebarDestination(
                label: 'Jobs',
                icon: Icons.work_outline,
                selected: page == 'Jobs',
                onTap: () => _navigate('Jobs')),
            SidebarDestination(
                label: 'Handoffs',
                icon: Icons.swap_horiz,
                selected: page == 'Handoffs',
                onTap: () => _navigate('Handoffs')),
            SidebarDestination(
                label: 'Workspaces',
                icon: Icons.folder_open_outlined,
                selected: page == 'Workspaces',
                onTap: () => _navigate('Workspaces')),
          ]);

  Widget _sidebar(BuildContext context) => DeviceSidebar(
          projectOnly: true,
          onNewSession: controller.busy || controller.session?.running == true
              ? null
              : () => _newSession(context),
          hosts: deviceInventory.hosts,
          projectNavigation: projects == null
              ? Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                      _projectSectionHeading(context, 'Projects'),
                      _projectSectionHeading(context, 'Recent'),
                    ])
              : _projectNavigation(),
          onSearch: () => _openBasics(),
          conversationLabel: 'Assistant',
          navigationFocus: navigationFocus,
          selectedHostId:
              page == 'Device details' ? deviceInventory.selectedId : null,
          conversationSelected: page == 'Conversation',
          settingsSelected: page == 'Settings',
          loading: deviceInventory.loadingInventory,
          retained: deviceInventory.inventoryRetained,
          error: deviceInventory.inventoryError,
          demo: deviceInventory.demo,
          connectionLabel: controller.api.isDemo
              ? 'Demo · no tools execute'
              : controller.api.identity,
          onConversation: () => _navigate('Conversation'),
          onSettings: _openSettings,
          onInspect: _inspectDevice,
          onRefresh: () => unawaited(deviceInventory.refresh()),
          onPair: () => _navigate('Pairing'),
          primaryDestinations: [
            SidebarDestination(
                label: 'Workspaces',
                icon: Icons.folder_open_outlined,
                selected: page == 'Workspaces',
                onTap: () => _navigate('Workspaces')),
            SidebarDestination(
                label: 'Devices',
                icon: Icons.devices_outlined,
                selected: page == 'Devices' || page == 'Monitor',
                onTap: () => _navigate('Devices')),
            SidebarDestination(
                label: 'Activity & usage',
                icon: Icons.insights_outlined,
                selected: page == 'Activity & usage',
                onTap: () => _navigate('Activity & usage')),
            SidebarDestination(
                label: 'Plugins',
                icon: Icons.extension_outlined,
                selected: page == 'Plugins',
                onTap: () => _navigate('Plugins')),
            SidebarDestination(
                label: 'Jobs',
                icon: Icons.work_outline,
                selected: page == 'Jobs',
                onTap: () => _navigate('Jobs')),
            SidebarDestination(
                label: 'Handoffs',
                icon: Icons.swap_horiz,
                selected: page == 'Handoffs',
                onTap: () => _navigate('Handoffs')),
          ]);

  Widget _projectSectionHeading(BuildContext context, String label,
          {Widget? action}) =>
      Padding(
          padding: EdgeInsets.fromLTRB(12, label == 'Projects' ? 0 : 16, 4, 4),
          child: SizedBox(
              height: 32,
              child: Row(children: [
                Expanded(
                    child: Semantics(
                        header: true,
                        child: Text(label,
                            style: Theme.of(context).voyageEyebrow))),
                if (action != null)
                  SizedBox(width: 32, height: 32, child: action),
              ])));

  Widget _projectNavigation() => ListenableBuilder(
      listenable: projects!,
      builder: (context, _) {
        final c = projects!;
        Widget heading(String label, {Widget? action}) =>
            _projectSectionHeading(context, label, action: action);
        Widget sessionLink(SessionSummary row) => ListTile(
            dense: true,
            contentPadding: const EdgeInsets.symmetric(horizontal: 12),
            visualDensity: const VisualDensity(vertical: -1),
            selected: controller.session?.id == row.id,
            key: ValueKey('live-chat-${row.id}'),
            title: Text(controller.sessionLabel(row.id),
                maxLines: 1, overflow: TextOverflow.ellipsis),
            subtitle: Text(row.selectedProfile,
                maxLines: 1, overflow: TextOverflow.ellipsis),
            trailing: row.running ? const Icon(Icons.circle, size: 8) : null,
            onTap: row.running ||
                    controller.busy ||
                    controller.session?.running == true
                ? null
                : () => _openSession(row.id));
        Widget
            savedLink(SavedConversation chat, {bool nested = true}) =>
                SavedChatMenu(
                    controller: basics,
                    chat: chat,
                    child:
                        ListTile(
                            dense: true,
                            contentPadding: EdgeInsets.only(
                                left: nested ? 32 : 12, right: 12),
                            visualDensity: const VisualDensity(vertical: -1),
                            selected: page == 'Conversation'
                                ? controller.session?.conversationId == chat.id
                                : basics.selected?.id == chat.id,
                            shape: RoundedRectangleBorder(
                                borderRadius: BorderRadius.circular(10)),
                            title: Text(chat.title,
                                maxLines: 1, overflow: TextOverflow.ellipsis),
                            trailing:
                                chat.pinned
                                    ? const Icon(Icons.push_pin_outlined,
                                        size: 14)
                                    : null,
                            onTap: basics.busy
                                ? null
                                : () => _openSavedConversation(chat.id)));
        final saved = basics.conversations.where((r) => !r.archived).toList();
        final savedIds = basics.conversations.map((chat) => chat.id).toSet();
        final live = c.filteredSessions
            .where((row) =>
                !savedIds.contains(controller.savedConversationFor(row.id)))
            .toList();
        return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              heading('Projects',
                  action: PopupMenuButton<String>(
                      tooltip: 'Project actions',
                      constraints:
                          const BoxConstraints(minWidth: 32, minHeight: 32),
                      padding: const EdgeInsets.all(6),
                      icon: const Icon(Icons.more_horiz, size: 18),
                      onSelected: (value) {
                        if (value == 'refresh') {
                          unawaited(c.refresh());
                          unawaited(basics.refresh());
                        }
                        if (value == 'manage') _navigate('Workspaces');
                        if (value == 'history') _openBasics();
                      },
                      itemBuilder: (_) => const [
                            PopupMenuItem(
                                value: 'refresh',
                                child: Text('Refresh sessions')),
                            PopupMenuItem(
                                value: 'manage',
                                child: Text('Manage workspaces')),
                            PopupMenuItem(
                                value: 'history',
                                child: Text('History & tools')),
                          ])),
              if (basics.supports('conversations'))
                for (final project in basics.projects)
                  ExpansionTile(
                      key: PageStorageKey('saved-project-${project.id}'),
                      dense: true,
                      visualDensity: const VisualDensity(vertical: -2),
                      tilePadding: const EdgeInsets.symmetric(horizontal: 12),
                      leading: const Icon(Icons.folder_outlined, size: 18),
                      title: Text(project.label,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(fontSize: 14)),
                      children: [
                        for (final chat
                            in saved.where((r) => r.projectId == project.id))
                          savedLink(chat)
                      ]),
              for (final project in c.records)
                ExpansionTile(
                    key: PageStorageKey('live-project-${project.id}'),
                    dense: true,
                    visualDensity: const VisualDensity(vertical: -2),
                    tilePadding: const EdgeInsets.symmetric(horizontal: 12),
                    leading: const Icon(Icons.folder_outlined, size: 18),
                    title: Text(project.label,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(fontSize: 14)),
                    children: [
                      Align(
                          alignment: Alignment.centerRight,
                          child: PopupMenuButton<String>(
                              tooltip: 'Live project actions',
                              onSelected: (_) async {
                                final confirmed = await showDialog<bool>(
                                    context: context,
                                    builder: (ctx) => AlertDialog(
                                            title: const Text(
                                                'Create a durable project?'),
                                            content: Text(
                                                'Copy the label "${project.label}" into a saved project. Messages, workspace bindings and permissions stay with their existing owners.'),
                                            actions: [
                                              TextButton(
                                                  onPressed: () =>
                                                      Navigator.pop(ctx, false),
                                                  child: const Text('Cancel')),
                                              FilledButton(
                                                  onPressed: () =>
                                                      Navigator.pop(ctx, true),
                                                  child: const Text(
                                                      'Create project'))
                                            ]));
                                if (confirmed == true) {
                                  await basics.createProject(project.label);
                                }
                              },
                              itemBuilder: (_) => [
                                    PopupMenuItem(
                                        value: 'copy',
                                        enabled: !basics.busy &&
                                            basics.supports('conversations'),
                                        child: const Text(
                                            'Copy label to saved project'))
                                  ])),
                      for (final row in live.where((r) =>
                          c.matches(project) &&
                          project.sessionIds.contains(r.id)))
                        sessionLink(row),
                    ]),
              if (c.error != null)
                Padding(
                    padding: const EdgeInsets.all(12), child: Text(c.error!)),
              heading('Recent'),
              for (final chat in saved.take(12)) savedLink(chat, nested: false),
              for (final row in live.where((r) => !c.records
                  .any((p) => c.matches(p) && p.sessionIds.contains(r.id))))
                sessionLink(row),
              if (saved.isEmpty && live.isEmpty)
                const Padding(
                    padding: EdgeInsets.all(12),
                    child:
                        Text('No chats yet', style: TextStyle(fontSize: 13))),
            ]);
      });

  Widget _devicePage() => DevicePage(
        key: ValueKey(deviceInventory.selectedId),
        device: deviceInventory.selectedHost?.name ?? '',
        host: deviceInventory.inspectedHost,
        controller: controller,
        onManagePairing: () => _navigate('Local pairing'),
        monitoringOverview: MonitoringDetails(
          showHeader: false,
          host: deviceInventory.inspectedHost,
          report: deviceInventory.metrics,
          loading: deviceInventory.loadingMetrics ||
              deviceInventory.loadingInventory,
          retained: deviceInventory.metricsRetained,
          error: deviceInventory.metricsError ?? deviceInventory.inventoryError,
          demo: deviceInventory.demo,
          onRefresh: () => unawaited(deviceInventory.refreshSelected()),
        ),
        monitoringHistory: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            DropdownButton<HistoryWindow>(
              key: const Key('monitoring-history-window'),
              isExpanded: true,
              value: deviceInventory.window,
              items: [
                for (final item in HistoryWindow.values)
                  DropdownMenuItem(value: item, child: Text(item.label)),
              ],
              onChanged: (value) {
                if (value != null) deviceInventory.setWindow(value);
              },
            ),
            MonitoringHistory(
              host: deviceInventory.inspectedHost,
              report: deviceInventory.history,
              loading: deviceInventory.loadingHistory,
              retained: deviceInventory.historyRetained,
              error: deviceInventory.historyError,
              degradation: deviceInventory.degradation,
              demo: deviceInventory.demo,
              onRefresh: () => unawaited(deviceInventory.refreshHistory()),
            ),
          ],
        ),
      );
  Widget _badge(BuildContext context, String text, Color color) {
    final surface = Theme.of(context).extension<OdessySurfaceStyle>();
    final bronze = text == 'DEMO' &&
            !preferences.value.reduceTransparency &&
            !MediaQuery.highContrastOf(context)
        ? surface?.weightOf(OdessyTexture.stone) ?? 0.0
        : 0.0;
    final rim = color.withValues(alpha: .62);
    final fill = color.withValues(alpha: .08);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(999),
        border: Border.all(
            color: Color.lerp(rim, const Color(0xff8a7f72), bronze)!),
        color: fill,
        gradient: bronze == 0
            ? null
            : LinearGradient(
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
                stops: const [0, .55, 1],
                colors: [
                  Color.lerp(fill, const Color(0xff4a3723), bronze)!,
                  Color.lerp(fill, const Color(0xff343027), bronze)!,
                  Color.lerp(fill, const Color(0xff5c4328), bronze)!,
                ],
              ),
      ),
      child: Text(
        text,
        style: TextStyle(
          color: Color.lerp(color, const Color(0xffe8dcc4), bronze),
          fontSize: 9,
          fontWeight: FontWeight.w600,
          letterSpacing: 1,
        ),
      ),
    );
  }

  Future<void> _newSession(BuildContext context) async {
    if (basics.busy) return;
    if (!await _mayNavigate(deferDiscard: true) || !context.mounted) return;
    final approved = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
              title: const Text('Start a new session?'),
              content: const Text(
                  'Creates an empty conversation using the latest saved configuration. Live sessions stay selectable while this service is running. No history is replayed.'),
              actions: [
                TextButton(
                    onPressed: () => Navigator.pop(context, false),
                    child: const Text('Cancel')),
                FilledButton(
                    onPressed: () => Navigator.pop(context, true),
                    child: const Text('Start new session')),
              ],
            ));
    if (approved == true &&
        mounted &&
        !basics.busy &&
        await _discardApprovedSettings()) {
      await _startNewChat(retainCurrent: controller.api is SessionDirectoryApi);
    }
  }

  Future<void> _startNewChat({required bool retainCurrent}) async {
    await voice.release();
    inspector?.invalidate();
    final old = controller.session?.id;
    if (old != null) sessionDrafts[old] = conversationDraft.text;
    await controller.newSession(retainCurrent: retainCurrent);
    if (controller.session?.id != old) conversationDraft.clear();
    await projects?.refresh();
  }

  Future<void> _connectConfigured(Json spec) async {
    if (basics.busy) {
      throw StateError(
          'Wait for the current history or tool operation before reconnecting.');
    }
    if (_settingsBusy) {
      throw StateError(
        'Wait for the current settings operation before changing connection.',
      );
    }
    await voice.release();
    inspector?.invalidate();
    final epoch = ++configuredEpoch;
    if (controller.busy || controller.session?.running == true) {
      throw StateError(
        'Stop the active conversation before changing configuration.',
      );
    }
    final previous = configuredCoordinator;
    await previous?.stop();
    if (identical(configuredCoordinator, previous)) {
      configuredCoordinator = null;
    }
    await controller.replace(DisconnectedApi());
    if (!mounted || epoch != configuredEpoch) return;
    final child = widget.coordinatorFactory?.call(spec) ??
        InstalledCoordinator(
          python: spec['python'] as String,
          root: '',
          workspace: spec['workspace'] as String,
          configuration: spec,
          expectedFingerprint: spec['expected_fingerprint'] as String?,
        );
    configuredCoordinator = child;
    try {
      final api = await child.start();
      if (!mounted || epoch != configuredEpoch) {
        api.close();
        await child.stop();
        if (identical(configuredCoordinator, child)) {
          configuredCoordinator = null;
        }
        return;
      }
      await controller.replace(api);
      if (!controller.connected) throw StateError(controller.error);
      monitoring.bind(controller.api);
      if (mounted) setState(() => page = 'Conversation');
    } catch (_) {
      await child.stop();
      if (identical(configuredCoordinator, child)) configuredCoordinator = null;
      rethrow;
    }
  }

  Future<void> _connect(BuildContext context) async {
    if (restarting || basics.busy) return;
    if (_settingsBusy) {
      await showDialog<void>(
        context: context,
        builder: (context) => AlertDialog(
          title: const Text('Settings operation in progress'),
          content: const Text(
            'Wait for the current save or inspection before changing the connection.',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('Close'),
            ),
          ],
        ),
      );
      return;
    }
    if (!await _mayNavigate(deferDiscard: true) || !context.mounted) return;
    final result = await showConnectionDialog(
      context,
      credentials,
      vault: credentialVault,
      allowDemo: controller.api.isDemo && !widget.localDesktop,
    );
    if (!mounted) {
      result?.close();
      return;
    }
    if (result != null) {
      if (!await _discardApprovedSettings() || !mounted) {
        result.close();
        return;
      }
      await controller.replace(result);
      monitoring.bind(controller.api);
    }
  }
}

class _PreferenceTextScaler extends TextScaler {
  const _PreferenceTextScaler(this.system, this.factor);
  final TextScaler system;
  final double factor;
  @override
  double scale(double fontSize) => system.scale(fontSize) * factor;
  @override
  double get textScaleFactor => system.scale(14) / 14 * factor;
}

// Explicit DemoApi composition never reads or writes the user's preferences.
class _DemoPreferencesStore implements DesktopPreferencesStore {
  PreferencesSnapshot snapshot = const PreferencesSnapshot(
    DesktopPreferences(),
    0,
  );
  @override
  Future<PreferencesSnapshot> load() async => snapshot;
  @override
  Future<PreferencesSnapshot> save(
    DesktopPreferences value, {
    required int revision,
  }) async {
    if (revision != snapshot.revision) throw const PreferencesConflict();
    return snapshot = PreferencesSnapshot(value, revision + 1);
  }
}
