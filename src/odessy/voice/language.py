"""Local turn language routing. No translation or provider calls."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import re

from .stt import SpokenTranscript

LANGUAGES = {'en': 'English', 'zh': 'Mandarin Chinese', 'es': 'Spanish',
             'ja': 'Japanese', 'ko': 'Korean'}
_HAN = re.compile(r'[\u3400-\u9fff\uf900-\ufaff]')
_KANA = re.compile(r'[\u3041-\u3096\u30a1-\u30fa\uff66-\uff9d]')
_HANGUL = re.compile(r'[\u1100-\u11ff\u3131-\u318e\uac00-\ud7a3]')
_WORD = re.compile(r"[^\W\d_]+(?:[’'][^\W\d_]+)?")
_PROSE_STRIP_RE = re.compile(r'```[\s\S]*?```|`[^`]*`|https?://\S+')
_SPANISH_MARK_RE = re.compile('[¿¡ñ]')
_ES = frozenset('hola gracias buenos buenas días tardes noches por favor dónde cómo cuál '
                'cuál es son qué quien quién cuando cuándo para con las los una unos unas del '
                'quiero puedes podría necesito tengo aquí esto esta este entre sobre revisa '
                'enciende apaga muestra dime explica responde contesta habla español hecho '
                'listo listo está están estoy soy hemos hemos puedo hacer eso bien sabes '
                'funciona funciona buscar abre abre cierra podemos hacemos vamos archivo '
                'permiso permisos computadora dispositivo ahora otra vez adelante correcto'.split())
_EN = frozenset("hi hello goodbye bye thanks good morning evening please where how which what who when can "
                "could would should this that these those and with from for the is are was "
                "were you your my our have has had i i'm we do does need want find check "
                "tell show answer reply speak explain english done ready turn start stop "
                "open close look give make just works file permissions device now again take there".split())
_SHORT_ES = frozenset('hola gracias adiós enciende apaga abre cierra revisa muestra dime habla responde'.split())
_SHORT_EN = frozenset('hi hello thanks goodbye bye'.split())
_AMBIGUOUS = frozenset({'ok', 'okay', 'yes', 'no', 'sí', 'si', 'vale', '好', '好的', '是', '嗯', '行', '可以'})


def _prose(text: str) -> str:
    # Code, commands and URLs can contain a different language from the prose.
    prose = _PROSE_STRIP_RE.sub(' ', text)
    return prose.strip().casefold()


def _is_ambiguous(prose: str) -> bool:
    return prose.strip('.,!?;:。！？ ¿¡') in _AMBIGUOUS


def detect_text(text: str) -> str | None:
    prose = _prose(text)
    if _is_ambiguous(prose):
        return None
    if _KANA.search(prose):
        return 'ja'
    if _HANGUL.search(prose):
        return 'ko'
    if len(_HAN.findall(prose)) >= 2:
        return 'zh'
    words = {word.replace('’', "'") for word in _WORD.findall(prose)}
    if len(words) == 1:
        if words & _SHORT_ES:
            return 'es'
        if words & _SHORT_EN:
            return 'en'
    en, es = len(words & _EN), len(words & _ES)
    if es and _SPANISH_MARK_RE.search(prose):
        es += 2
    # Shared words such as German "es" are not enough to force a reply language.
    if es >= 2 and es > en:
        return 'es'
    if en >= 2 and en > es:
        return 'en'
    return None


@dataclass(frozen=True)
class TurnLanguage:
    code: str
    confident: bool


def resolve_language(text: str, previous: str | None = None) -> TurnLanguage:
    prose = _prose(text)
    if not any(ch.isalpha() for ch in prose) or _is_ambiguous(prose):
        return TurnLanguage(previous or 'und', False)
    if isinstance(text, SpokenTranscript):
        if text.language and (text.language_confidence or 0) >= 0.65:
            return TurnLanguage(text.language, True)
    detected = detect_text(text)
    return TurnLanguage(detected or 'und', detected is not None)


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
    name = LANGUAGES.get(language.code)
    if name:
        rule = (f'Reply in {name} unless the user explicitly requests another language. '
                'If the current user message is clearly in a different language, follow that message rather than earlier turns.')
    else:
        rule = ('Reply in the language of the current user message, not the language of earlier turns. '
                'If the current message has no clear language, continue in the conversation language. '
                'Follow any explicit request to reply in a different language.')
    return (f'\n{rule} This applies only to your reply. Do not translate tool names, arguments, '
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
