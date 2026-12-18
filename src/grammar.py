"""Restricted Vosk grammar for the speech recogniser.

Vosk accepts an optional JSON list of phrases (third argument of
``KaldiRecognizer`` or ``recognizer.SetGrammar``). Restricting recognition to
the words the app can act on makes it faster and far less prone to hearing
unrelated words; anything else is reported as ``[unk]``.

The list is derived from the engine's data (command phrases, filler words,
recognition variants and slide-number words) plus every phrase registered in
:mod:`vocabulary` (aliases, custom commands). Only plain words
(letters and apostrophes) are kept, because the model's lexicon cannot contain
anything else; Vosk ignores unknown words with a warning.
"""

import json
import re

import app_log
import languages

log = app_log.get(__name__)

UNKNOWN = "[unk]"

# Number words used by "go to slide N" (the engine parses these).
NUMBER_WORDS = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
    "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen",
    "sixteen", "seventeen", "eighteen", "nineteen",
    "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty",
    "ninety", "hundred",
)

# Vosk homophones of number words, accepted by the number parser.
NUMBER_HOMOPHONES = ("to", "too", "for", "won", "ate")

# Words of newer commands ("white screen", "go back"); listed explicitly so the
# grammar has them even before the engine's command table contains them.
BASE_PHRASES = (
    "next slide", "previous slide", "first slide", "last slide",
    "go to slide", "go back", "black screen", "white screen", "resume",
    "go to beginning", "start presentation", "end presentation",
    "stop presentation",
)

# Letters of any alphabet (accents included) and apostrophes, at least one letter.
_WORD_RE = re.compile(r"^(?:[^\W\d_]|')*[^\W\d_](?:[^\W\d_]|')*$")
_SEPARATORS_RE = re.compile(r"[\s\-_/,.;:!?()\"]+")


def split_words(text):
    """Split TEXT into lower-case candidate words."""
    return [w for w in _SEPARATORS_RE.split(str(text).lower()) if w]


def is_valid_word(word):
    """True if WORD only contains letters and apostrophes (and a letter)."""
    return bool(_WORD_RE.match(word))


def _engine_phrases():
    """Phrases taken from the engine's tables, read defensively."""
    try:
        import power_point_voice_controller as engine
    except Exception:
        log.debug("_engine_phrases failed", exc_info=True)
        return []

    phrases = []

    commands = getattr(engine, "COMMANDS", ())
    try:
        entries = commands.keys() if isinstance(commands, dict) else commands
        for entry in entries:
            if isinstance(entry, str):
                phrases.append(entry)
            elif (isinstance(entry, (tuple, list)) and entry
                  and isinstance(entry[0], str)):
                phrases.append(entry[0])
    except Exception:
        log.debug("_engine_phrases failed", exc_info=True)
        pass

    try:
        phrases.extend(str(p) for p in engine.command_choices())
    except Exception:
        log.debug("_engine_phrases failed", exc_info=True)
        pass

    for attribute in ("FILLER_WORDS", "GOTO_SLIDE_WORDS", "NUMBER_WORDS"):
        try:
            phrases.extend(str(w) for w in getattr(engine, attribute, ()))
        except Exception:
            log.debug("_engine_phrases failed", exc_info=True)
            pass

    try:
        for prefix in getattr(engine, "GOTO_PREFIXES", ()):
            phrases.append(" ".join(str(w) for w in prefix))
    except Exception:
        log.debug("_engine_phrases failed", exc_info=True)
        pass

    # Only the canonical words of WORD_ALIASES belong in the grammar. Their
    # mis-hearing variants ("life", "flight", ...) exist to rescue free-form
    # recognition; adding them to a restricted grammar would let the decoder
    # pick them instead of being forced onto the real command word.
    aliases = getattr(engine, "WORD_ALIASES", {})
    try:
        phrases.extend(str(word) for word in aliases)
    except Exception:
        log.debug("_engine_phrases failed", exc_info=True)
        pass

    return phrases


def _language_phrases():
    """Phrases of the active speech language (commands, numbers, "go to")."""
    language = languages.current()
    if language.code == languages.ENGLISH.code:
        sources = list(BASE_PHRASES) + list(NUMBER_WORDS) + list(NUMBER_HOMOPHONES)
    else:
        sources = list(language.phrases) + list(language.number_words)
        sources += list(language.number_phrases)
        sources += list(language.homophones)
        for prefix in language.goto_prefixes:
            for slide in language.slide_targets:
                sources.append(" ".join((*prefix, slide)))
    return sources


def _user_alias_phrases():
    try:
        import user_aliases
        data = user_aliases.all_aliases()
    except Exception:
        log.debug("_user_alias_phrases failed", exc_info=True)
        return []

    phrases = []
    for heard, target in data.items():
        phrases.append(heard)
        phrases.append(target)
    return phrases


def _vocabulary_phrases():
    try:
        import vocabulary
        return list(vocabulary.extra_phrases())
    except Exception:
        log.debug("_vocabulary_phrases failed", exc_info=True)
        return []


def build_grammar(extra=None):
    """Return the grammar as a list of phrases (each space-separated words).

    Every valid multi-word phrase is listed whole (a strong hint for the
    decoder) and every valid word on its own; "[unk]" is always the last
    entry. EXTRA is an optional iterable of additional phrases.
    """
    sources = []
    sources.extend(_language_phrases())
    sources.extend(_engine_phrases())
    sources.extend(_user_alias_phrases())
    sources.extend(_vocabulary_phrases())
    if extra:
        sources.extend(str(p) for p in extra)

    phrases = []
    words = []
    seen_phrases = set()
    seen_words = set()

    for source in sources:
        tokens = split_words(source)
        valid = [t for t in tokens if is_valid_word(t)]

        for word in valid:
            if word not in seen_words:
                seen_words.add(word)
                words.append(word)

        if len(valid) > 1 and len(valid) == len(tokens):
            phrase = " ".join(valid)
            if phrase not in seen_phrases:
                seen_phrases.add(phrase)
                phrases.append(phrase)

    return phrases + words + [UNKNOWN]


def grammar_json(extra=None):
    """Return the grammar as the JSON string Vosk expects."""
    # Real UTF-8 letters: Vosk does not decode \\u escapes ("próximo").
    return json.dumps(build_grammar(extra), ensure_ascii=False)
