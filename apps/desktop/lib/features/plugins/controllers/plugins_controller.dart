import 'package:flutter/foundation.dart';
import 'package:odessy_client/odessy_client.dart';

class PluginsController extends ChangeNotifier {
  PluginsController(this.api);
  final PluginsApi? api;
  bool loading = false, busy = false, disposed = false;
  String error = '', notice = '', sourceLabel = '';
  List<Json> items = const [];
  Json inventory = const {}, detail = const {};
  int _generation = 0;

  Future<void> search(String query) async {
    final service = api;
    if (service == null || busy) return;
    final generation = ++_generation;
    loading = true;
    error = '';
    notifyListeners();
    try {
      final values = await Future.wait(
          [service.pluginCatalog(query), service.pluginInventory()]);
      if (disposed || generation != _generation) return;
      items = (values[0]['items'] as List).cast<Json>();
      inventory = values[1];
      sourceLabel = values[0]['source_label'] as String? ?? '';
    } catch (e) {
      if (!disposed && generation == _generation) error = '$e';
    } finally {
      if (!disposed && generation == _generation) {
        loading = false;
        notifyListeners();
      }
    }
  }

  Future<void> select(String name, String version) async {
    if (api == null || busy) return;
    final generation = ++_generation;
    loading = true;
    detail = const {};
    error = '';
    notifyListeners();
    try {
      final value = await api!.pluginDetails(name, version);
      if (!disposed && generation == _generation) detail = value;
    } catch (e) {
      if (!disposed && generation == _generation) error = '$e';
    } finally {
      if (!disposed && generation == _generation) {
        loading = false;
        notifyListeners();
      }
    }
  }

  Future<void> mutate(String name, String version, String action) async {
    if (api == null || busy || loading) return;
    busy = true;
    error = '';
    notice = '';
    notifyListeners();
    try {
      final value = await api!.mutatePlugin(name, version, action);
      if (disposed) return;
      inventory = value;
      notice =
          'Profile updated. Open a new Harness chat to use the changed plugin list.';
    } catch (e) {
      if (!disposed) error = '$e';
    } finally {
      if (!disposed) {
        busy = false;
        notifyListeners();
      }
    }
  }

  @override
  void dispose() {
    disposed = true;
    _generation++;
    super.dispose();
  }
}
