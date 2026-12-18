"""Speech languages: Portugal Portuguese commands, numbers, grammar, model."""
import json

import pytest

import grammar
import languages
import model_manager as mm
import power_point_voice_controller as engine
import settings as settings_store
import user_aliases
from ui import commands_logic, settings_logic


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("PPVC_DATA_DIR", str(tmp_path))
    yield
    engine.set_language(languages.DEFAULT)


@pytest.fixture
def pt():
    return engine.set_language("pt-PT")


def name(text):
    match = engine.match_command(text)
    return match[0] if match else None


# ---------------- registry ----------------

def test_registry_and_default():
    assert languages.DEFAULT == "en-US"
    assert languages.CODES == ("en-US", "pt-PT")
    assert languages.get("xx-XX") is languages.ENGLISH
    assert dict(languages.names())["pt-PT"] == "Português (Portugal)"


def test_every_command_name_has_an_action_in_each_language():
    english = {n for _p, n, _a in languages.ENGLISH.commands}
    for language in languages.LANGUAGES:
        assert {n for _p, n, _a in language.commands} == english


def test_set_language_rebinds_engine_tables(pt):
    assert engine.current_language().code == "pt-PT"
    assert engine.command_choices()[0] == "próximo diapositivo"
    assert "slide" in engine.current_language().slide_words
    engine.set_language("en-US")
    assert engine.command_choices()[0] == "next slide"
    assert name("next slide") == "Next slide"


def test_unknown_language_falls_back_to_english():
    assert engine.set_language("klingon").code == "en-US"


# ---------------- text helpers ----------------

def test_words_keep_accents_and_drop_punctuation():
    assert languages.words("Próximo, diapositivo!") == ["próximo", "diapositivo"]
    assert languages.words("ECRÃ preto") == ["ecrã", "preto"]
    assert languages.words("beginning's") == ["beginning's"]


def test_fold_removes_accents():
    assert languages.fold("Próximo") == "proximo"
    assert languages.fold("ecrã") == "ecra"
    assert languages.fold("apresentação") == "apresentacao"


# ---------------- Portuguese commands ----------------

@pytest.mark.parametrize("text, expected", [
    ("próximo diapositivo", "Next slide"),
    ("diapositivo seguinte", "Next slide"),
    ("próximo slide", "Next slide"),
    ("seguinte", "Next slide"),
    ("avançar", "Next slide"),
    ("diapositivo anterior", "Previous slide"),
    ("anterior", "Previous slide"),
    ("recuar", "Previous slide"),
    ("primeiro diapositivo", "First slide"),
    ("último slide", "Last slide"),
    ("voltar ao início", "Go to beginning"),
    ("ir para o início", "Go to beginning"),
    ("ecrã preto", "Black screen"),
    ("ecrã branco", "White screen"),
    ("continuar", "Resume"),
    ("retomar", "Resume"),
    ("voltar atrás", "Go back"),
    ("iniciar apresentação", "Start presentation"),
    ("começar apresentação", "Start presentation"),
    ("terminar apresentação", "End presentation"),
    ("parar apresentação", "End presentation"),
    ("sair da apresentação", "End presentation"),
])
def test_portuguese_commands(pt, text, expected):
    assert name(text) == expected


def test_fillers_and_politeness_are_ignored(pt):
    assert name("próximo diapositivo por favor") == "Next slide"
    assert name("o diapositivo seguinte se faz favor") == "Next slide"
    assert name("ok agora ecrã preto") == "Black screen"


def test_accents_are_optional(pt):
    assert name("proximo diapositivo") == "Next slide"
    assert name("ecra preto") == "Black screen"
    assert name("terminar apresentacao") == "End presentation"


def test_known_variants(pt):
    assert name("próxima diapositivo") == "Next slide"
    assert name("última diapositivo") == "Last slide"


def test_ordinary_speech_is_ignored(pt):
    assert name("hoje vamos falar sobre os resultados do trimestre") is None
    assert name("no diapositivo anterior vimos as vendas de março") is None
    assert name("obrigado a todos pela presença") is None


def test_english_phrases_do_nothing_in_portuguese(pt):
    assert name("next slide") is None
    assert name("black screen") is None


def test_go_to_builtin_after_prefix(pt):
    assert name("ir para o último diapositivo") == "Last slide"
    assert name("vai para o primeiro slide") == "First slide"


# ---------------- slide numbers ----------------

@pytest.mark.parametrize("text, number", [
    ("ir para o diapositivo cinco", 5),
    ("ir para o slide doze", 12),
    ("diapositivo vinte e um", 21),
    ("diapositivo vinte um", 21),
    ("slide dezasseis", 16),
    ("slide dezesseis", 16),
    ("vamos para o diapositivo catorze", 14),
    ("diapositivo quatorze", 14),
    ("ir para o diapositivo cem", 100),
    ("ir para o diapositivo cento e vinte e três", 123),
    ("diapositivo duzentos", 200),
    ("diapositivo trezentos e cinco", 305),
    ("diapositivo novecentos e noventa e nove", 999),
    ("diapositivo uma", 1),
    ("diapositivo duas", 2),
    ("diapositivo tres", 3),
    ("ir para o diapositivo 42", 42),
])
def test_portuguese_slide_numbers(pt, text, number):
    match = engine.match_command(text)
    assert match is not None
    assert match[0] == f"Go to slide {number}"
    assert match[1][0] == ("action", "goto", number)


@pytest.mark.parametrize("words", [
    [], ["cento"], ["cem", "e", "um"], ["vinte", "dez"], ["um", "vinte"],
    ["mil"], ["0"], ["1000"], ["e"],
])
def test_portuguese_number_parser_rejects(words):
    assert languages.parse_number_pt(words) is None


def test_slide_number_needs_a_number(pt):
    assert name("ir para o diapositivo") is None
    assert name("diapositivo bonito") is None


# ---------------- grammar ----------------

def test_portuguese_grammar(pt):
    entries = grammar.build_grammar()
    words = {w for e in entries for w in e.split()}
    for word in ("próximo", "diapositivo", "ecrã", "apresentação", "início",
                 "dezasseis", "dezesseis", "cento", "slide", "ir", "para"):
        assert word in words
    assert "vinte e um" in entries and "noventa e nove" in entries
    for english in ("next", "previous", "black", "screen", "twenty"):
        assert english not in words
    assert entries[-1] == "[unk]"


def test_grammar_json_keeps_real_letters(pt):
    text = grammar.grammar_json()
    assert "próximo" in text and "\\u00f3" not in text
    assert "próximo diapositivo" in json.loads(text)


def test_english_grammar_unchanged_after_switching_back(pt):
    engine.set_language("en-US")
    entries = grammar.build_grammar()
    assert "next slide" in entries
    assert "diapositivo" not in {w for e in entries for w in e.split()}


# ---------------- aliases and Commands page ----------------

def test_alias_normalisation_uses_language_fillers(pt):
    assert user_aliases.normalize("O próximo, por favor!") == "próximo"
    engine.set_language("en-US")
    assert user_aliases.normalize("The next one please") == "next one"


def test_portuguese_alias_round_trip(pt):
    user_aliases.add_alias("próximo diapo", "próximo diapositivo")
    assert name("próximo diapo") == "Next slide"


def test_alias_made_in_english_still_works_in_portuguese(pt):
    engine.set_language("en-US")
    user_aliases.add_alias("go ahead", "next slide")
    user_aliases.add_alias("back up", "previous slide")
    engine.set_language("pt-PT")
    assert name("go ahead") == "Next slide"
    assert name("back up") == "Previous slide"


def test_alias_made_in_portuguese_still_works_in_english(pt):
    user_aliases.add_alias("anda", "próximo diapositivo")
    engine.set_language("en-US")
    assert name("anda") == "Next slide"


def test_examples_are_commands_of_their_language():
    for language in languages.LANGUAGES:
        engine.set_language(language.code)
        try:
            assert engine.match_command(language.example) is not None, language.code
        finally:
            engine.set_language(languages.DEFAULT)
    assert languages.PORTUGUESE_PT.example == "próximo slide"


def test_commands_page_groups_portuguese_help():
    groups = dict(commands_logic.group_builtins(
        __import__("gui_logic").builtin_commands("pt-PT")))
    assert "Navigation" in groups and "Screen" in groups
    assert "Slideshow" in groups and "Other" not in groups
    assert commands_logic.normalize_query("Ecrã PRETO") == ["ecrã", "preto"]


# ---------------- model manager ----------------

def test_current_model_follows_language(pt):
    assert mm.current_model().name == "vosk-model-small-pt-0.3"
    assert mm.current_model().url.startswith("https://alphacephei.com/")
    assert len(mm.current_model().sha256) == 64
    assert mm.user_model_dir().name == "vosk-model-small-pt-0.3"
    engine.set_language("en-US")
    assert mm.current_model().name == mm.MODEL_NAME


def test_flat_model_layout_is_complete(tmp_path):
    flat = tmp_path / "flat"
    flat.mkdir()
    (flat / "final.mdl").write_bytes(b"x")
    assert not mm.is_complete(flat)
    (flat / "mfcc.conf").write_text("x")
    assert mm.is_complete(flat)


def test_installed_per_language(pt, monkeypatch):
    monkeypatch.setattr(mm, "bundled_model_dir", lambda *a: None)
    monkeypatch.setattr(mm, "source_model_dir", lambda *a: None)
    folder = mm.user_model_dir()
    folder.mkdir(parents=True)
    (folder / "final.mdl").write_bytes(b"x")
    (folder / "mfcc.conf").write_text("x")
    assert mm.is_installed()
    assert not mm.is_installed(languages.ENGLISH.model)


def test_require_model_names_the_language_model(pt, monkeypatch):
    monkeypatch.setattr(mm, "bundled_model_dir", lambda *a: None)
    monkeypatch.setattr(mm, "source_model_dir", lambda *a: None)
    with pytest.raises(mm.ModelMissingError) as info:
        mm.require_model()
    assert "vosk-model-small-pt-0.3.zip" in str(info.value)


# ---------------- settings ----------------

def test_language_setting_is_validated():
    defaults = settings_store.Settings()
    assert defaults.language == "en-US"
    path = settings_store.settings_path()
    path.write_text(json.dumps({"language": "pt-PT"}), encoding="utf-8")
    assert settings_store.load().language == "pt-PT"
    path.write_text(json.dumps({"language": "fr-FR"}), encoding="utf-8")
    assert settings_store.load().language == "en-US"


def test_settings_language_labels():
    assert settings_logic.language_labels() == ["English (US)",
                                                "Português (Portugal)"]
    assert settings_logic.language_key("Português (Portugal)") == "pt-PT"
    assert settings_logic.language_label("pt-PT") == "Português (Portugal)"
    assert settings_logic.language_key("nonsense") == "en-US"


def test_language_switch_during_matching_never_mixes_tables():
    # Switch languages over and over on one thread while another matches:
    # every match sees one language's tables, so it never fails or mixes.
    import threading
    import time

    stop = threading.Event()

    def switcher():
        while not stop.is_set():
            engine.set_language("pt-PT")
            engine.set_language("en-US")
            time.sleep(0.0005)       # let the matching thread run too

    def matcher():
        for _ in range(200):
            for phrase in ("próximo slide", "next slide"):
                match = engine.match_command(phrase)
                assert match is None or match[0] == "Next slide"

    thread = threading.Thread(target=switcher, daemon=True)
    thread.start()
    try:
        matcher()
    finally:
        stop.set()
        thread.join()
        engine.set_language("en-US")


def test_a_match_keeps_the_tables_it_started_with(monkeypatch):
    # The language changes while a match is running (here: inside the
    # user-alias lookup); the match finishes with the tables it began with.
    engine.set_language("en-US")

    def lookup(_text):
        engine.set_language("pt-PT")
        return None

    monkeypatch.setattr(engine.user_aliases, "lookup", lookup)
    try:
        assert engine.match_command("next slide")[0] == "Next slide"
    finally:
        engine.set_language("en-US")
