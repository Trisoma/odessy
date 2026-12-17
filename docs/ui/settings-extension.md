# Settings extension contract

For the environment-setting inventory, run `python scripts/check_desktop_contracts.py` from the repository root. Use `--write` after an intentional registry change. Inventory presence does not imply edit support. Use an authenticated service API for a writable setting, not direct access to the environment.

For one editable field, start with [the typed draft controller](../../apps/desktop/lib/features/settings/controllers/settings_form_controller.dart) and [its regression tests](../../apps/desktop/test/settings_form_test.dart). Keep the draft on failed save or reload; show success only after reading back the authoritative value. Decide when the new value takes effect and label it in the UI.

The collaboration limit is a guarded example: [the service regression](../../tests/test_consultation_limit_revision.py) covers the expected instance and revision on a write. For navigation and save ownership, follow [Settings drafts and save recovery](settings-draft-lifecycle.md).
