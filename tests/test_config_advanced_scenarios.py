"""Configuration lookup, concurrent read and reload tests."""

import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from chunker.chunker_config import ChunkerConfig
from chunker.languages.base import PluginConfig
from chunker.languages.python import PythonPlugin
from chunker.plugin_manager import PluginManager


class TestPerformanceImpactOfConfigLookups:
    """Test performance impact of config lookups during parsing."""

    @staticmethod
    def test_config_lookups_preserve_real_parsing_contract(tmp_path):
        """Repeated actual lookups preserve selected fixture chunk types."""
        config_path = tmp_path / "chunker.config.json"
        config_path.write_text(
            json.dumps(
                {
                    "chunker": {
                        "enabled_languages": ["python", "rust"],
                        "default_plugin_config": {
                            "chunk_types": ["class_definition"],
                        },
                    },
                    "languages": {
                        "python": {"chunk_types": ["function_definition"]},
                    },
                }
            ),
            encoding="utf-8",
        )
        config = ChunkerConfig(config_path, use_env_vars=False)
        manager = PluginManager()
        manager.registry.register(PythonPlugin)
        fixture = (
            Path(__file__).parent / "fixtures/boundary_ir/repos/python/app/service.py"
        )
        source = fixture.read_text(encoding="utf-8")
        for _ in range(3):
            selected = config.get_plugin_config("python")
            default = config.get_plugin_config("rust")
            disabled = config.get_plugin_config("javascript")
            assert selected.enabled
            assert selected.chunk_types == {"function_definition"}
            assert default.chunk_types == {"class_definition"}
            assert not disabled.enabled
            functions = manager.chunk_file(fixture, "python", selected)
            classes = manager.chunk_file(fixture, "python", default)
            assert len(functions) == 2
            assert all(chunk.node_type == "function_definition" for chunk in functions)
            assert any("def render(" in chunk.content for chunk in functions)
            assert any("def render_report(" in chunk.content for chunk in functions)
            assert len(classes) == 1
            assert classes[0].node_type == "class_definition"
            assert "class Renderer:" in classes[0].content
            assert all(
                chunk.content and chunk.content in source
                for chunk in functions + classes
            )

    @staticmethod
    @pytest.mark.parametrize("num_threads", [1, 2, 4, 8, 16])
    def test_parallel_parsing_config_contention(tmp_path, num_threads):
        """Concurrent actual config reads preserve each parsed fixture result."""
        config_path = tmp_path / "chunker.config.json"
        config_path.write_text(
            json.dumps(
                {
                    "chunker": {
                        "enabled_languages": ["python", "rust"],
                        "default_plugin_config": {
                            "chunk_types": ["class_definition"],
                        },
                    },
                    "languages": {
                        "python": {"chunk_types": ["function_definition"]},
                    },
                }
            ),
            encoding="utf-8",
        )
        config = ChunkerConfig(config_path, use_env_vars=False)
        manager = PluginManager()
        manager.registry.register(PythonPlugin)
        fixture = (
            Path(__file__).parent / "fixtures/boundary_ir/repos/python/app/service.py"
        )
        source = fixture.read_text(encoding="utf-8")
        ready = threading.Barrier(num_threads)

        def parse_segment(segment_id):
            ready.wait(timeout=30)
            observations = []
            for _ in range(3):
                selected = config.get_plugin_config("python")
                default = config.get_plugin_config("rust")
                disabled = config.get_plugin_config("javascript")
                assert selected.enabled
                assert selected.chunk_types == {"function_definition"}
                assert default.enabled
                assert default.chunk_types == {"class_definition"}
                assert not disabled.enabled
                functions = manager.chunk_file(fixture, "python", selected)
                classes = manager.chunk_file(fixture, "python", default)
                assert len(functions) == 2
                assert all(
                    chunk.node_type == "function_definition" for chunk in functions
                )
                assert any("def render(" in chunk.content for chunk in functions)
                assert any("def render_report(" in chunk.content for chunk in functions)
                assert len(classes) == 1
                assert classes[0].node_type == "class_definition"
                assert "class Renderer:" in classes[0].content
                assert all(
                    chunk.content and chunk.content in source
                    for chunk in functions + classes
                )
                observations.append(
                    ([chunk.content for chunk in functions], classes[0].content)
                )
            return segment_id, observations

        with ThreadPoolExecutor(max_workers=num_threads) as executor:
            futures = [executor.submit(parse_segment, i) for i in range(num_threads)]
            results = [future.result(timeout=60) for future in futures]
        assert sorted(segment for segment, _ in results) == list(range(num_threads))
        expected = results[0][1][0]
        assert all(
            len(observations) == 3
            and all(observation == expected for observation in observations)
            for _, observations in results
        )


class TestChunkerConfigReload:
    @pytest.fixture(autouse=True)
    def clean_config_env(self, monkeypatch):
        for key in list(os.environ):
            if key.startswith("CHUNKER_"):
                monkeypatch.delenv(key)

    @staticmethod
    @pytest.mark.parametrize("use_env_vars", [False, True])
    def test_reload_replaces_language_settings(tmp_path, monkeypatch, use_env_vars):
        path = tmp_path / "config.json"
        path.write_text(
            '{"chunker": {"enabled_languages": ["python"]},'
            ' "languages": {"python": {"min_chunk_size": 8}}}',
            encoding="utf-8",
        )
        monkeypatch.setenv("CHUNKER_LANGUAGES_PYTHON_MAX_CHUNK_SIZE", "20")
        config = ChunkerConfig(path, use_env_vars=use_env_vars)
        assert config.get_plugin_config("python").min_chunk_size == 8
        assert not config.get_plugin_config("rust").enabled

        replacement = tmp_path / "replacement.json"
        replacement.write_text("{}", encoding="utf-8")
        monkeypatch.delenv("CHUNKER_LANGUAGES_PYTHON_MAX_CHUNK_SIZE")
        monkeypatch.setenv("CHUNKER_LANGUAGES_RUST_MIN_CHUNK_SIZE", "12")
        config.load(replacement)
        fresh = ChunkerConfig(replacement, use_env_vars=use_env_vars)

        assert config.config_path == replacement
        assert config.enabled_languages is fresh.enabled_languages is None
        assert config.plugin_configs == fresh.plugin_configs
        assert config.get_plugin_config("python") == PluginConfig()
        assert config.get_plugin_config("rust") == PluginConfig(
            min_chunk_size=12 if use_env_vars else 1
        )

    @staticmethod
    @pytest.mark.parametrize("invalid_env", [False, True], ids=["file", "env"])
    def test_failed_reload_preserves_loaded_config(tmp_path, monkeypatch, invalid_env):
        original = tmp_path / "original.json"
        old_data = {
            "chunker": {
                "enabled_languages": ["python"],
                "plugin_dirs": ["plugins"],
                "default_plugin_config": {"min_chunk_size": 3},
            },
            "languages": {"python": {"max_chunk_size": 17}},
        }
        original.write_text(json.dumps(old_data), encoding="utf-8")
        config = ChunkerConfig(original, use_env_vars=invalid_env)
        replacement = tmp_path / "replacement.json"
        if invalid_env:
            replacement.write_text("{}", encoding="utf-8")
            monkeypatch.setenv("CHUNKER_LANGUAGES_RUST_MIN_CHUNK_SIZE", "bad")
            error = ValueError
        else:
            replacement.write_text('{"languages": {"rust": null}}', encoding="utf-8")
            error = AttributeError

        with pytest.raises(error):
            config.load(replacement)

        assert config.config_path == original
        assert config.data == old_data
        assert config.plugin_dirs == [tmp_path / "plugins"]
        assert config.enabled_languages == {"python"}
        assert config.default_plugin_config == PluginConfig(min_chunk_size=3)
        assert config.plugin_configs == {"python": PluginConfig(max_chunk_size=17)}


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
