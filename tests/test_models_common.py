from odessy.models.common import add_tokens
from odessy.runtime.types import ModelTurnDiagnostics


def test_add_tokens_rejects_bool_values():
    diagnostics = ModelTurnDiagnostics()
    add_tokens(diagnostics, "prompt_tokens", True)
    add_tokens(diagnostics, "prompt_tokens", False)
    assert diagnostics.prompt_tokens is None

    add_tokens(diagnostics, "prompt_tokens", 12)
    add_tokens(diagnostics, "prompt_tokens", True)
    add_tokens(diagnostics, "prompt_tokens", 8)
    assert diagnostics.prompt_tokens == 20
