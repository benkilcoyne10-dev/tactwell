import pytest

from basil.voice.stt import spoken_language

SPANISH = [
    "apaga las luces de la cocina",
    "Hey Basil, qué hora es en Madrid",
    "¿Qué tiempo hace hoy?",
    "pon la musica en la sala",
    "recuérdame llamar a mi mamá mañana",
    "buenos días, cómo está la casa",
    "quiero un temporizador de diez minutos",
]
ENGLISH = [
    "turn off the kitchen lights",
    "what's the weather today",
    "Hey Basil, play some music",
    "call mom",
    "hola",                                   # short
    "sí gracias",                             # short
    "play la vida loca",                      # mixed
    "what does buenos dias mean",             # mixed
    "pon the lights en la cocina",            # mixed
    "Sam Dolores Nia Minneapolis",       # names only
    "no no no",
    "",
]


@pytest.mark.parametrize("text", SPANISH)
def test_spanish(text):
    assert spoken_language(text) == "es"


@pytest.mark.parametrize("text", ENGLISH)
def test_english(text):
    assert spoken_language(text) == "en"
