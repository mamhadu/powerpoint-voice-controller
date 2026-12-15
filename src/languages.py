"""Speech languages: the model and the voice-command vocabulary per language.

Each :class:`Language` bundles everything the recogniser needs for one spoken
language: the Vosk model to download, the built-in command phrases, the words
ignored when matching (fillers), known mis-recognitions, the "go to slide N"
words and a number parser. Only the spoken side changes; command names
("Next slide") and the interface stay in English.

The active language is process-wide (:func:`current` / :func:`set_current`).
The engine (``power_point_voice_controller.set_language``) switches it and
re-binds its own tables, so prefer that over calling :func:`set_current`
directly.

No dependencies besides :mod:`actions`, so it is cheap to import.
"""
import re
import threading
import unicodedata
from dataclasses import dataclass

import actions

MAX_SLIDE_NUMBER = 999


# ============================================================
# TEXT HELPERS (shared by the engine, aliases and the grammar)
# ============================================================

# A word: letters (any alphabet, accents included), digits and apostrophes.
_TOKEN_RE = re.compile(r"(?:[^\W_]|')+")


def words(text):
    """Lower-case words of TEXT (accented letters kept, punctuation dropped)."""
    return _TOKEN_RE.findall(str(text).lower())


def fold(word):
    """WORD without accents, lower-case ("próximo" -> "proximo")."""
    decomposed = unicodedata.normalize("NFD", str(word).lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


# ============================================================
# MODEL AND LANGUAGE DESCRIPTIONS
# ============================================================

@dataclass(frozen=True)
class SpeechModel:
    name: str        # folder name inside the zip, e.g. vosk-model-small-pt-0.3
    url: str         # HTTPS download URL of the zip
    sha256: str      # SHA-256 of the zip the app was tested with
    size: int        # approximate zip size in bytes (progress fallback)
    license: str     # licence of the model, as published


@dataclass(frozen=True)
class Language:
    code: str                    # settings value, e.g. "pt-PT"
    name: str                    # shown in Settings, in its own language
    model: SpeechModel
    commands: tuple              # (phrase, command name, action) per phrase
    fillers: frozenset           # words ignored when matching
    word_aliases: dict           # expected word -> known mis-recognitions
    goto_prefixes: tuple         # word tuples that introduce "go to ..."
    slide_words: frozenset       # words for "slide" in "slide N"
    slide_targets: tuple         # canonical slide words for fuzzy matching
    number_words: tuple          # every word the number parser accepts
    parse_number: object         # callable(list of words) -> int | None
    example: str                 # sample command shown in the interface
    homophones: dict             # number homophones (English only)
    number_phrases: tuple = ()   # multi-word numbers listed whole in the grammar

    @property
    def phrases(self):
        """The canonical command phrases, in table order."""
        return tuple(phrase for phrase, _name, _action in self.commands)


def _model(name, sha256, size, license_name):
    return SpeechModel(
        name=name,
        url=f"https://alphacephei.com/vosk/models/{name}.zip",
        sha256=sha256,
        size=size,
        license=license_name,
    )


# Command names (shown in the interface, the same in every language).
NEXT = "Next slide"
PREVIOUS = "Previous slide"
FIRST = "First slide"
LAST = "Last slide"
BEGINNING = "Go to beginning"
BLACK = "Black screen"
WHITE = "White screen"
RESUME = "Resume"
BACK = "Go back"
START = "Start presentation"
END = "End presentation"

_ACTION_OF = {
    NEXT: actions.NEXT,
    PREVIOUS: actions.PREVIOUS,
    FIRST: actions.FIRST,
    LAST: actions.LAST,
    BEGINNING: actions.FIRST,
    BLACK: actions.BLACK,
    WHITE: actions.WHITE,
    RESUME: actions.RESUME,
    BACK: actions.BACK,
    START: actions.START,
    END: actions.END,
}


def _commands(pairs):
    return tuple((phrase, name, _ACTION_OF[name]) for phrase, name in pairs)


# ============================================================
# ENGLISH (US)
# ============================================================

_EN_UNITS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9,
}
_EN_TEENS = {
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19,
}
_EN_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
# Vosk homophones of number words, only trusted as the last number word.
_EN_HOMOPHONES = {"to": 2, "too": 2, "for": 4, "won": 1, "ate": 8}


def _digits(words_):
    if len(words_) == 1 and words_[0].isdigit():
        value = int(words_[0])
        return value if 1 <= value <= MAX_SLIDE_NUMBER else None
    return False   # not a digit string: let the word parser try


def parse_number_en(words_):
    """Parse spoken English digits/words (1..999) into an int, or None."""
    if not words_:
        return None

    digits = _digits(words_)
    if digits is not False:
        return digits

    value = 0
    rest = list(words_)

    # Optional hundreds: "[one|two|...] hundred" ("a" is a filler word).
    if "hundred" in rest:
        index = rest.index("hundred")

        if index == 0:
            hundreds = 1
        elif index == 1 and rest[0] in _EN_UNITS:
            hundreds = _EN_UNITS[rest[0]]
        else:
            return None

        value = hundreds * 100
        rest = rest[index + 1:]

        if not rest:
            return value

    if len(rest) == 1:
        word = rest[0]
        for table in (_EN_UNITS, _EN_TEENS, _EN_TENS, _EN_HOMOPHONES):
            if word in table:
                return value + table[word]
        return None

    if len(rest) == 2 and rest[0] in _EN_TENS:
        last = rest[1]
        if last in _EN_UNITS:
            return value + _EN_TENS[rest[0]] + _EN_UNITS[last]
        if last in _EN_HOMOPHONES:
            return value + _EN_TENS[rest[0]] + _EN_HOMOPHONES[last]

    return None


ENGLISH = Language(
    code="en-US",
    name="English (US)",
    model=_model(
        "vosk-model-small-en-us-0.15",
        "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498",
        41_000_000,
        "Apache 2.0",
    ),
    # Phrases are matched after filler words are removed, so
    # "go to the beginning" == "go to beginning". The first phrase listed
    # for a command is its canonical phrase.
    commands=_commands((
        ("next slide", NEXT),
        ("previous slide", PREVIOUS),
        ("first slide", FIRST),
        ("last slide", LAST),
        ("go to beginning", BEGINNING),
        ("black screen", BLACK),
        ("white screen", WHITE),
        ("resume", RESUME),
        ("go back", BACK),
        ("start presentation", START),
        ("end presentation", END),
        ("stop presentation", END),
    )),
    fillers=frozenset({
        "the", "a", "please", "now", "ok", "okay", "thanks", "thank",
        "you", "uh", "um", "and",
    }),
    word_aliases={
        "slide": {"life", "flight", "night", "light", "slides", "slight",
                  "side", "sled", "slice", "sly"},
        "next": {"nest", "nex"},
        "previous": {"previews", "preview", "pervious"},
        "beginning": {"beginnings", "beginning's", "begining"},
        "presentation": {"presentations", "presentation's"},
        "black": {"blank", "blacks"},
        "white": {"whites", "wight"},
        "screen": {"screens"},
        "first": {"fist"},
        "back": {"bach"},
    },
    goto_prefixes=(("go", "to"),),
    slide_words=frozenset({"slide", "slides"}),
    slide_targets=("slide",),
    number_words=tuple(_EN_UNITS) + tuple(_EN_TEENS) + tuple(_EN_TENS) + (
        "zero", "hundred"),
    parse_number=parse_number_en,
    example="next slide",
    homophones=dict(_EN_HOMOPHONES),
)


# ============================================================
# PORTUGUÊS (PORTUGAL)
# ============================================================
# Vosk has no model made for Portugal; vosk-model-small-pt-0.3 is its
# general Portuguese model (listed under "Portuguese/Brazilian Portuguese").
# The phrases use Portugal wording ("diapositivo", "ecrã") and also accept
# "slide". Number words include the Brazilian spellings the model knows
# ("dezesseis") next to the Portugal ones ("dezasseis").

_PT_UNITS = {
    "um": 1, "uma": 1, "dois": 2, "duas": 2, "três": 3, "quatro": 4,
    "cinco": 5, "seis": 6, "sete": 7, "oito": 8, "nove": 9,
}
_PT_TEENS = {
    "dez": 10, "onze": 11, "doze": 12, "treze": 13, "catorze": 14,
    "quatorze": 14, "quinze": 15, "dezasseis": 16, "dezesseis": 16,
    "dezassete": 17, "dezessete": 17, "dezoito": 18, "dezanove": 19,
    "dezenove": 19,
}
_PT_TENS = {
    "vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50,
    "sessenta": 60, "setenta": 70, "oitenta": 80, "noventa": 90,
}
_PT_HUNDREDS = {
    "cento": 100, "duzentos": 200, "duzentas": 200, "trezentos": 300,
    "trezentas": 300, "quatrocentos": 400, "quatrocentas": 400,
    "quinhentos": 500, "quinhentas": 500, "seiscentos": 600,
    "seiscentas": 600, "setecentos": 700, "setecentas": 700,
    "oitocentos": 800, "oitocentas": 800, "novecentos": 900,
    "novecentas": 900,
}
_PT_AND = "e"            # "vinte e um", "cento e cinco"
_PT_HUNDRED = "cem"      # exactly 100


def _folded(table):
    return {fold(word): value for word, value in table.items()}


# "vinte e um" ... "noventa e nove": listed whole in the grammar, otherwise the
# small model tends to drop the short "e um" ("vinte e um" heard as "vinte").
_PT_COMPOUNDS = tuple(
    f"{ten} e {unit}"
    for ten in _PT_TENS
    for unit in ("um", "dois", "três", "quatro", "cinco", "seis", "sete",
                 "oito", "nove")
)

_PT_UNITS_F = _folded(_PT_UNITS)
_PT_TEENS_F = _folded(_PT_TEENS)
_PT_TENS_F = _folded(_PT_TENS)
_PT_HUNDREDS_F = _folded(_PT_HUNDREDS)


def parse_number_pt(words_):
    """Parse spoken Portuguese digits/words (1..999) into an int, or None.

    Accepts "cem", "cento e vinte e três", "duzentos e dois", "vinte e um",
    "dezasseis" (or "dezesseis") and so on; accents are optional and the
    connecting "e" may be missing.
    """
    if not words_:
        return None

    digits = _digits(words_)
    if digits is not False:
        return digits

    rest = [fold(w) for w in words_ if fold(w) != _PT_AND]
    if not rest:
        return None

    if rest == [_PT_HUNDRED]:
        return 100

    value = 0
    if rest[0] in _PT_HUNDREDS_F:
        value = _PT_HUNDREDS_F[rest.pop(0)]
        if not rest:
            # "cento" alone is not a number; "duzentos" is.
            return None if value == 100 else value

    if len(rest) == 1:
        word = rest[0]
        for table in (_PT_UNITS_F, _PT_TEENS_F, _PT_TENS_F):
            if word in table:
                return value + table[word]
        return None

    if len(rest) == 2 and rest[0] in _PT_TENS_F and rest[1] in _PT_UNITS_F:
        return value + _PT_TENS_F[rest[0]] + _PT_UNITS_F[rest[1]]

    return None


PORTUGUESE_PT = Language(
    code="pt-PT",
    name="Português (Portugal)",
    model=_model(
        "vosk-model-small-pt-0.3",
        "6e1ce909032e1afa7a88e68a3d628ecafff302bdf195befab308826c395e93b7",
        32_500_000,
        "Apache 2.0",
    ),
    commands=_commands((
        ("próximo diapositivo", NEXT),
        ("diapositivo seguinte", NEXT),
        ("próximo slide", NEXT),
        ("slide seguinte", NEXT),
        ("seguinte", NEXT),
        ("avançar", NEXT),
        ("diapositivo anterior", PREVIOUS),
        ("slide anterior", PREVIOUS),
        ("anterior", PREVIOUS),
        ("recuar", PREVIOUS),
        ("primeiro diapositivo", FIRST),
        ("primeiro slide", FIRST),
        ("último diapositivo", LAST),
        ("último slide", LAST),
        ("voltar ao início", BEGINNING),
        ("ir para o início", BEGINNING),
        ("ecrã preto", BLACK),
        ("ecrã branco", WHITE),
        ("continuar", RESUME),
        ("retomar", RESUME),
        ("voltar atrás", BACK),
        ("iniciar apresentação", START),
        ("começar apresentação", START),
        ("terminar apresentação", END),
        ("parar apresentação", END),
        ("sair da apresentação", END),
    )),
    fillers=frozenset({
        "o", "a", "os", "as", "ao", "aos", "à", "às", "da", "do",
        "por", "favor", "se", "faz", "agora", "ok", "okay",
        "obrigado", "obrigada", "hum", "ah", "eh",
    }),
    word_aliases={
        "diapositivo": {"diapositivos"},
        "slide": {"slides"},
        "próximo": {"próxima"},
        "primeiro": {"primeira"},
        "último": {"última"},
        "apresentação": {"apresentações"},
    },
    goto_prefixes=(("ir", "para"), ("vai", "para"), ("vamos", "para")),
    slide_words=frozenset({"diapositivo", "diapositivos", "slide", "slides"}),
    slide_targets=("diapositivo", "slide"),
    number_words=tuple(_PT_UNITS) + tuple(_PT_TEENS) + tuple(_PT_TENS)
    + tuple(_PT_HUNDREDS) + (_PT_HUNDRED, _PT_AND),
    parse_number=parse_number_pt,
    example="próximo diapositivo",
    homophones={},
    number_phrases=_PT_COMPOUNDS,
)


# ============================================================
# REGISTRY AND ACTIVE LANGUAGE
# ============================================================

LANGUAGES = (ENGLISH, PORTUGUESE_PT)
DEFAULT = ENGLISH.code
CODES = tuple(language.code for language in LANGUAGES)

_by_code = {language.code: language for language in LANGUAGES}
_current = ENGLISH
_lock = threading.Lock()


def get(code):
    """The Language for CODE; English when CODE is unknown."""
    return _by_code.get(code, ENGLISH)


def current():
    return _current


def set_current(code):
    """Make CODE the active language and return it (unknown -> English)."""
    global _current
    with _lock:
        _current = get(code)
        return _current


def names():
    """(code, display name) pairs, in menu order."""
    return tuple((language.code, language.name) for language in LANGUAGES)
