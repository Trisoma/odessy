from odessy.runtime import repeat_guard
from odessy.runtime.repeat_guard import GENTLE_REMINDER, RepeatGuardConfig, build_guard, wildcard_to_regex


def test_wildcard_to_regex_is_cached():
    wildcard_to_regex.cache_clear()
    cfg = RepeatGuardConfig(include=("filesystem.*",), exclude=("filesystem.write",))
    assert cfg.tracks("filesystem.read") is True
    assert cfg.tracks("filesystem.write") is False
    assert cfg.tracks("time.now") is False
    assert cfg.tracks("filesystem.list") is True
    info = wildcard_to_regex.cache_info()
    assert info.currsize == 2
    assert info.hits >= 2


def test_observe_canonicalizes_once_on_detailed_threshold(monkeypatch):
    calls = 0
    real = repeat_guard.canonicalize

    def counting(value):
        nonlocal calls
        calls += 1
        return real(value)

    monkeypatch.setattr(repeat_guard, "canonicalize", counting)
    guard = build_guard(thresholds=(2, 3))
    assert guard.observe("filesystem.read", {"b": 2, "a": 1}) is None
    assert guard.observe("filesystem.read", {"a": 1, "b": 2}) == GENTLE_REMINDER
    detailed = guard.observe("filesystem.read", {"b": 2, "a": 1})
    assert detailed is not None and "consecutive_calls: 3" in detailed
    assert calls == 3
