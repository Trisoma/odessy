from pathlib import Path
import runpy


def test_lists_real_core_and_optional_routes_without_host_configuration(monkeypatch):
    monkeypatch.setenv('ODESSY_HARNESS_PROFILE', 'invalid/host/profile')
    monkeypatch.setenv('ODESSY_NODE_TOOLS_DIR', 'relative-host-tools')
    script = Path(__file__).resolve().parents[1] / 'scripts' / 'list_desktop_routes.py'
    routes = runpy.run_path(str(script))['routes']()

    assert routes == sorted(set(routes))
    assert {
        ('/v1/sessions', 'GET'),
        ('/v1/sessions', 'POST'),
        ('/v1/settings/consultation-limit', 'PUT'),
        ('/v1/monitoring/events', 'GET'),
        ('/v1/conversations/{cid}/bind-workspace', 'POST'),
        ('/v1/sessions/{sid}/device-jobs', 'GET'),
        ('/v1/ssh/hardware/{device_id}', 'PATCH'),
    } <= set(routes)
    assert all(path.startswith('/v1/') for path, _ in routes)
    assert not any('/terminals' in path for path, _ in routes)
