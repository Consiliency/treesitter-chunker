"""Verify implementations match contracts exactly."""

import inspect
import tempfile
from pathlib import Path

import pytest

from chunker.contracts.auto_contract import ZeroConfigContract
from chunker.contracts.auto_stub import ZeroConfigStub
from chunker.contracts.discovery_contract import GrammarDiscoveryContract
from chunker.contracts.discovery_stub import GrammarDiscoveryStub
from chunker.contracts.download_contract import GrammarDownloadContract
from chunker.contracts.download_stub import GrammarDownloadStub
from chunker.contracts.registry_contract import UniversalRegistryContract
from chunker.contracts.registry_stub import UniversalRegistryStub


def verify_contract_compliance(contract_class, implementation_class):
    """Generic test to verify implementation matches contract exactly"""
    abstract_methods = []
    for name, method in inspect.getmembers(contract_class):
        if (
            hasattr(
                method,
                "__isabstractmethod__",
            )
            and method.__isabstractmethod__
        ):
            abstract_methods.append(name)
    # hasattr below also accepts an inherited abstract method.
    assert not inspect.isabstract(implementation_class)
    for method_name in abstract_methods:
        assert hasattr(
            implementation_class,
            method_name,
        ), f"Missing implementation for {method_name}"
        contract_method = getattr(contract_class, method_name)
        impl_method = getattr(implementation_class, method_name)
        contract_sig = inspect.signature(contract_method)
        impl_sig = inspect.signature(impl_method)
        contract_params = list(contract_sig.parameters.values())[1:]
        impl_params = list(impl_sig.parameters.values())[1:]
        assert len(contract_params) == len(
            impl_params,
        ), f"Parameter count mismatch for {method_name}: contract has {len(contract_params)}, impl has {len(impl_params)}"
        for i, (c_param, i_param) in enumerate(
            zip(contract_params, impl_params, strict=False),
        ):
            assert (
                c_param.name == i_param.name
            ), f"Parameter name mismatch in {method_name} at position {i}: '{c_param.name}' vs '{i_param.name}'"
            if c_param.default != inspect.Parameter.empty:
                assert (
                    i_param.default == c_param.default
                ), f"Default value mismatch for {method_name}.{c_param.name}"
        assert (
            contract_sig.return_annotation == impl_sig.return_annotation
        ), f"Return type mismatch for {method_name}: {contract_sig.return_annotation} vs {impl_sig.return_annotation}"


class TestDiscoveryCompliance:

    @staticmethod
    def test_discovery_stub_compliance():
        """Verify GrammarDiscoveryStub matches GrammarDiscoveryContract"""
        verify_contract_compliance(GrammarDiscoveryContract, GrammarDiscoveryStub)


class TestDownloadCompliance:

    @staticmethod
    def test_download_stub_compliance():
        """Verify GrammarDownloadStub matches GrammarDownloadContract"""
        verify_contract_compliance(
            GrammarDownloadContract,
            GrammarDownloadStub,
        )


class TestRegistryCompliance:

    @staticmethod
    def test_registry_stub_compliance():
        """Verify UniversalRegistryStub matches UniversalRegistryContract"""
        verify_contract_compliance(UniversalRegistryContract, UniversalRegistryStub)


class TestAutoCompliance:

    @staticmethod
    def test_auto_stub_compliance():
        """Verify ZeroConfigStub matches ZeroConfigContract"""
        verify_contract_compliance(ZeroConfigContract, ZeroConfigStub)


def test_registry_and_auto_stubs_never_install_on_demand(monkeypatch):
    """``auto_download`` and preloading are inert; only an explicit install adds
    a language (M2 of treesitter-chunker#362)."""
    installed = {"python", "rust"}
    monkeypatch.setattr(UniversalRegistryStub, "_installed", set(installed))
    monkeypatch.setattr(
        UniversalRegistryStub, "_versions", dict(UniversalRegistryStub._versions)
    )
    monkeypatch.setattr(ZeroConfigStub, "_installed_languages", set(installed))
    registry = UniversalRegistryStub()
    auto = ZeroConfigStub()

    for language in ("go", "not-a-real-language"):
        assert auto.ensure_language(language) is False
        with pytest.raises(ValueError, match="not available"):
            registry.get_parser(language, auto_download=True)
    assert auto.preload_languages(["python", "go", "java"]) == {
        "python": True,
        "go": False,
        "java": False,
    }
    assert auto.auto_chunk_file("main.go").grammar_downloaded is False
    assert ZeroConfigStub._installed_languages == installed
    assert registry.list_installed_languages() == sorted(installed)

    assert registry.install_language("go") is True
    assert registry.is_language_installed("go") is True
    assert "version" in registry.get_language_metadata("go")


def test_auto_stub_results():
    """Verify the zero-config stub detects languages and returns chunks"""
    auto = ZeroConfigStub()
    assert "python" in auto.list_supported_extensions()
    from_file = auto.auto_chunk_file("main.go")
    from_text = auto.chunk_text("def hello(): pass", "python")
    assert (from_file.language, from_text.language) == ("go", "python")
    for result in (from_file, from_text):
        assert result.chunks
        assert {"content", "type"} <= result.chunks[0].keys()


def test_discovery_and_download_stub_results(monkeypatch, tmp_path):
    """Verify a discovered grammar can be downloaded and compiled"""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    discovery = GrammarDiscoveryStub()
    downloader = GrammarDownloadStub()

    grammars = discovery.list_available_grammars()
    assert "python" in [grammar.name for grammar in grammars]
    for grammar in grammars:
        assert grammar.url
        assert grammar.version
        assert grammar.official is True
    assert discovery.get_grammar_info("python").name == "python"
    assert discovery.search_grammars("java") == []

    compat = discovery.get_grammar_compatibility("python", "0.20.0")
    assert isinstance(compat.min_tree_sitter_version, str)
    assert isinstance(compat.tested_python_versions, list)
    source = downloader.download_grammar("python", "0.20.0")
    compiled = downloader.compile_grammar(source, source.parent)
    assert compiled.abi_version == compat.abi_version

    assert downloader.is_grammar_cached("rust") is False
    success, path = downloader.download_and_compile("rust")
    assert success is True
    assert isinstance(path, str)
    assert Path(path).is_relative_to(downloader.get_grammar_cache_dir())
    assert downloader.is_grammar_cached("rust") is True
    assert downloader.clean_cache(keep_recent=2) >= 0
