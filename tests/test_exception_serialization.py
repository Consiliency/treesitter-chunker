"""Round-trip production errors used by the process pool."""

import inspect
import pickle
from pathlib import Path

import pytest

from chunker import exceptions


CONSTRUCTOR_ARGS = {
    exceptions.BamlExtraRequiredError: ("0.0.1",),
    exceptions.ChunkerError: ("Chunker failed", {"key": "value"}),
    exceptions.ConfigurationError: ("Invalid config", "config.toml"),
    exceptions.LanguageError: ("Unsupported language", {"key": "value"}),
    exceptions.LanguageLoadError: ("python", "missing symbol"),
    exceptions.LanguageNotFoundError: ("ruby", ["python", "go"], "no approved pin"),
    exceptions.LibraryError: ("Missing library", {"key": "value"}),
    exceptions.LibraryLoadError: (Path("grammar.so"), "missing dependency"),
    exceptions.LibraryNotFoundError: (Path("grammar.so"),),
    exceptions.NonRegularFileError: (Path("source.py"), "FIFO"),
    exceptions.ParserConfigError: ("mode", {"strict": True}, "invalid mode"),
    exceptions.ParserError: ("Parser failed", {"key": "value"}),
    exceptions.ParserInitError: ("python", "parser unavailable"),
    exceptions.ParsingError: ("python", "syntax error", "def broken("),
    exceptions.TrustedArtifactsError: (Path("trusted-artifacts.json"), "invalid JSON"),
}


@pytest.mark.parametrize(
    "error_class",
    [
        cls
        for _, cls in inspect.getmembers(exceptions, inspect.isclass)
        if cls.__module__ == exceptions.__name__
        and issubclass(cls, exceptions.ChunkerError)
    ],
    ids=lambda cls: cls.__name__,
)
def test_production_exception_roundtrip(error_class):
    original = error_class(*CONSTRUCTOR_ARGS[error_class])
    restored = pickle.loads(pickle.dumps(original))

    assert type(restored) is error_class
    assert str(restored) == str(original)
    assert restored.args == original.args
    assert vars(restored) == vars(original)
