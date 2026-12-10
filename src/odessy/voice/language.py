"""Local turn language routing. No translation or provider calls."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import re

from .stt import SpokenTranscript

LANGUAGES = {'en': 'English', 'zh': 'Mandarin Chinese', 'es': 'Spanish'}
_HAN = re.compile(r'[\u3400-\u9fff\uf900-\ufaff]')
_WORD = re.compile(r"[^\W\d_]+(?:[’'][^\W\d_]+)?")
_ES = frozenset('hola gracias buenos buenas días tardes noches por favor dónde cómo cuál '
                'cuál es son qué quien quién cuando cuándo para con las los una unos unas del '
                'quiero puedes podría necesito tengo aquí esto esta este entre sobre revisa '
                'enciende apaga muestra dime explica responde contesta habla español hecho '
                'listo listo está están estoy soy hemos hemos puedo hacer eso bien sabes '
                'funciona funciona buscar abre abre cierra podemos hacemos vamos archivo '
                'permiso permisos computadora dispositivo ahora otra vez adelante correcto'.split())
_EN = frozenset("hello thanks good morning evening please where how which what who when can "
                "could would should this that these those and with from for the is are was "
                "were you your my our have has had i i'm we do does need want find check "
                "tell show answer reply speak explain english done ready turn start stop "
                "open close look give make just works file permissions device now again".split())
_AMBIGUOUS = frozenset({'ok', 'okay', 'yes', 'no', 'sí', 'si', 'vale', '好', '好的', '是', '嗯', '行', '可以'})


def detect_text(text: str) -> str | None:
    # Code, commands and URLs can contain a different language from the prose.
    prose = re.sub(r'```[\s\S]*?```|`[^`]*`|https?://\S+', ' ', text)
    prose = prose.strip().casefold().strip('.,!?;:。！？ ¿¡')
    if prose in _AMBIGUOUS:
        return None
    if len(_HAN.findall(prose)) >= 2:
        return 'zh'
    words = {word.replace('’', "'") for word in _WORD.findall(prose)}
    en, es = len(words & _EN), len(words & _ES)
    es += 2 * bool(re.search('[¿¡ñ]', prose))
    if es > en:
        return 'es'
    if en > es:
        return 'en'
    # Spanish morphology is useful for short imperative/device turns.
    if re.search(r'\b(enciende|apaga|abre|cierra|revisa|muestra|dime|habla|responde)\b', prose):
        return 'es'
    return None


@dataclass(frozen=True)
class TurnLanguage:
    code: str
    confident: bool


def resolve_language(text: str, previous: str | None = None) -> TurnLanguage:
    if isinstance(text, SpokenTranscript):
        stripped = text.strip().casefold().strip('.,!?;:。！？ ¿¡')
        short = len(_HAN.findall(stripped)) < 3 and len(_WORD.findall(stripped)) < 2
        if (text.language in LANGUAGES and (text.language_confidence or 0) >= 0.65
                and (not short or previous is None) and stripped not in _AMBIGUOUS):
            return TurnLanguage(text.language, True)
        if previous is not None:
            return TurnLanguage(previous, False)
    detected = detect_text(text)
    return TurnLanguage(detected or previous or 'en', detected is not None)


_current = ContextVar('odessy_turn_language', default=None)


@contextmanager
def language_scope(language: TurnLanguage):
    token = _current.set(language)
    try:
        yield
    finally:
        _current.reset(token)


def current_turn_language() -> TurnLanguage | None:
    return _current.get()


def language_instruction() -> str:
    language = current_turn_language()
    if language is None:
        return ''
    return (f'\nReply in {LANGUAGES[language.code]} unless the user explicitly requests another language. '
            'This applies only to your reply. Do not translate tool names, arguments, '
            'device names, approval text, or tool results.\n')


_REQUEST = re.compile(
    r"(?:\b(?:answer|reply|respond|speak)\s+in\s+(?:the\s+)?"
    r"(english|spanish|mandarin(?: chinese)?|chinese)\b|"
    r"\b(?:responde|contesta|habla)\s+en\s+(inglés|español|chino)\b|"
    r"(?:用|以)(英语|英文|中文|普通话|西班牙语)(?:回答|回复|作答))", re.IGNORECASE,
)
_NAMES = {'english': 'en', 'inglés': 'en', '英语': 'en', '英文': 'en',
          'spanish': 'es', 'español': 'es', '西班牙语': 'es', 'chinese': 'zh',
          'mandarin': 'zh', 'mandarin chinese': 'zh', 'chino': 'zh', '中文': 'zh', '普通话': 'zh'}


def requested_language(text: str) -> str | None:
    match = _REQUEST.search(text)
    if match:
        return _NAMES[next(name for name in match.groups() if name).casefold()]
    return None


@dataclass
class ReplyVoice:
    """One voice per response, locked from the first phrase before playback.

    Streaming cannot wait for the final message. The first speakable phrase
    supplies the response language; short/ambiguous text uses the requested or
    input language. Later phrases cannot switch an in-flight response's voice.
    """

    fallback: str = 'en'
    requested: str | None = None
    selected: str | None = None

    def language_for(self, text: str) -> str:
        if self.selected is None:
            self.selected = detect_text(text) or self.requested or self.fallback
        return self.selected


_reply = ContextVar('odessy_reply_voice', default=None)


def current_reply_voice() -> ReplyVoice | None:
    return _reply.get()


@contextmanager
def reply_voice_scope(*, fixed: str | None = None):
    route = ReplyVoice(selected=fixed)
    token = _reply.set(route)
    try:
        yield route
    finally:
        _reply.reset(token)
