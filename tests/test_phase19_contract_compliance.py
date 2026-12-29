import inspect
from importlib import import_module
from pathlib import Path
from pkgutil import walk_packages

import pytest

from chunker import languages
from chunker.contracts.grammar_manager_contract import GrammarManagerContract
from chunker.contracts.grammar_manager_stub import GrammarManagerStub
from chunker.contracts.language_plugin_contract import ExtendedLanguagePluginContract
from chunker.contracts.language_plugin_stub import ExtendedLanguagePluginStub
from chunker.contracts.template_generator_contract import TemplateGeneratorContract
from chunker.contracts.template_generator_stub import TemplateGeneratorStub
from chunker.grammar_manager import GrammarManager
from chunker.languages.haskell import HaskellPlugin

EXPECTED_PLUGINS = (
    "clojure.ClojurePlugin",
    "dart.DartPlugin",
    "dockerfile.DockerfilePlugin",
    "elixir.ElixirPlugin",
    "haskell.HaskellPlugin",
    "julia.JuliaPlugin",
    "kotlin.KotlinPlugin",
    "matlab.MATLABPlugin",
    "nasm.NASMPlugin",
    "ocaml.OCamlPlugin",
    "php.PHPPlugin",
    "r.RPlugin",
    "scala.ScalaPlugin",
    "sql.SQLPlugin",
    "svelte.SveltePlugin",
    "swift.SwiftPlugin",
    "vue.VuePlugin",
    "wasm.WASMPlugin",
    "zig.ZigPlugin",
)


@pytest.mark.parametrize(
    "implementation_class",
    [TemplateGeneratorStub],
)
def test_template_generator_contract_compliance(implementation_class):
    """Verify template generator implementation matches contract"""
    contract = TemplateGeneratorContract
    assert not inspect.isabstract(implementation_class)

    # Get all abstract methods from contract
    abstract_methods = [
        name
        for name, method in inspect.getmembers(contract)
        if hasattr(method, "__isabstractmethod__") and method.__isabstractmethod__
    ]

    # Check all abstract methods are implemented
    for method_name in abstract_methods:
        assert hasattr(
            implementation_class,
            method_name,
        ), f"Missing implementation for {method_name}"

        # Verify signatures match
        contract_method = getattr(contract, method_name)
        impl_method = getattr(implementation_class, method_name)

        contract_sig = inspect.signature(contract_method)
        impl_sig = inspect.signature(impl_method)

        # Check return type annotation (handle forward references)
        contract_return = contract_sig.return_annotation
        impl_return = impl_sig.return_annotation

        # Handle string annotations vs actual types
        if (isinstance(contract_return, str) and not isinstance(impl_return, str)) or (
            isinstance(impl_return, str) and not isinstance(contract_return, str)
        ):
            # Skip comparison when one is forward ref and other is not
            pass
        else:
            assert (
                contract_return == impl_return
            ), f"Return type mismatch for {method_name}: {contract_return} != {impl_return}"


@pytest.mark.parametrize("implementation_class", [GrammarManager, GrammarManagerStub])
def test_grammar_manager_contract_compliance(implementation_class):
    """Verify grammar manager implementation matches contract"""
    contract = GrammarManagerContract
    assert not inspect.isabstract(implementation_class)

    abstract_methods = [
        name
        for name, method in inspect.getmembers(contract)
        if hasattr(method, "__isabstractmethod__") and method.__isabstractmethod__
    ]

    for method_name in abstract_methods:
        assert hasattr(
            implementation_class,
            method_name,
        ), f"Missing implementation for {method_name}"

        contract_method = getattr(contract, method_name)
        impl_method = getattr(implementation_class, method_name)

        contract_sig = inspect.signature(contract_method)
        impl_sig = inspect.signature(impl_method)

        assert (
            contract_sig.return_annotation == impl_sig.return_annotation
        ), f"Return type mismatch for {method_name}"


@pytest.mark.parametrize(
    "implementation_class",
    [HaskellPlugin, ExtendedLanguagePluginStub],
)
def test_language_plugin_contract_compliance(implementation_class):
    """Verify language plugin implementation matches contract"""
    _assert_complies(implementation_class, ExtendedLanguagePluginContract)


def _assert_complies(implementation_class, contract):
    abstract_methods = [
        name
        for name, method in inspect.getmembers(contract)
        if hasattr(method, "__isabstractmethod__") and method.__isabstractmethod__
    ]

    for method_name in abstract_methods:
        assert hasattr(
            implementation_class,
            method_name,
        ), f"Missing implementation for {method_name}"

        contract_method = getattr(contract, method_name)
        impl_method = getattr(implementation_class, method_name)
        is_abstract = getattr(impl_method, "__isabstractmethod__", False)
        assert not is_abstract, f"Missing implementation for {method_name}"

        contract_sig = inspect.signature(contract_method)
        impl_sig = inspect.signature(impl_method)

        # Compare parameters, handling static vs instance methods
        contract_params = list(contract_sig.parameters.values())
        impl_params = list(impl_sig.parameters.values())

        # If impl method has 'self' but contract doesn't, skip 'self' in impl
        if impl_params and impl_params[0].name == "self":
            # Check if this looks like a static method in contract (no 'self')
            if not contract_params or contract_params[0].name != "self":
                impl_params = impl_params[1:]

        assert len(contract_params) == len(
            impl_params,
        ), f"Parameter count mismatch for {method_name}: contract has {len(contract_params)}, impl has {len(impl_params)}"

        # Check return type annotation (handle forward references)
        contract_return = contract_sig.return_annotation
        impl_return = impl_sig.return_annotation

        # Handle string annotations vs actual types
        if (isinstance(contract_return, str) and not isinstance(impl_return, str)) or (
            isinstance(impl_return, str) and not isinstance(contract_return, str)
        ):
            # Skip comparison when one is forward ref and other is not
            pass
        else:
            assert (
                contract_return == impl_return
            ), f"Return type mismatch for {method_name}: {contract_return} != {impl_return}"


def test_stub_results():
    """Verify stub results have the types and content the contracts promise"""
    generator = TemplateGeneratorStub()
    success, path = generator.generate_plugin("css", {})
    assert isinstance(success, bool)
    assert isinstance(path, Path)
    assert path.name == "css.py"
    valid, issues = generator.validate_plugin(path)
    assert isinstance(valid, bool)
    assert isinstance(issues, list)
    assert all(isinstance(issue, str) for issue in issues)

    manager = GrammarManagerStub()
    assert isinstance(manager.add_grammar_source("css", "https://example.com"), bool)
    assert isinstance(manager.get_available_languages(), set)
    assert isinstance(manager.fetch_grammars(["css"]), dict)
    assert isinstance(manager.compile_grammars(["css"]), dict)

    plugin = ExtendedLanguagePluginStub()
    node_types = plugin.get_chunk_node_types()
    assert isinstance(node_types, set)
    assert node_types, "The contract requires a non-empty set"
    assert isinstance(plugin.get_semantic_chunks(None, b""), list)
    assert isinstance(plugin.get_node_context(None, b""), str | None)
    assert isinstance(plugin.should_chunk_node(None), bool)


def test_extended_language_plugin_set():
    """Keep the compliance cases in sync with all extended language plugins."""
    prefix = f"{languages.__name__}."
    discovered = set()
    for info in walk_packages(languages.__path__, prefix):
        module = import_module(info.name)
        for _, cls in inspect.getmembers(module, inspect.isclass):
            if cls.__module__ == info.name and issubclass(
                cls, ExtendedLanguagePluginContract
            ):
                discovered.add(f"{info.name.removeprefix(prefix)}.{cls.__name__}")

    assert discovered, "No extended language plugins found"
    expected = set(EXPECTED_PLUGINS)
    assert discovered == expected, (
        f"Missing plugins: {sorted(expected - discovered)}, "
        f"unexpected plugins: {sorted(discovered - expected)}"
    )


@pytest.mark.parametrize("plugin", EXPECTED_PLUGINS)
def test_all_language_plugins_comply(plugin):
    """Check each extended plugin's method signatures without loading a grammar."""
    module_name, class_name = plugin.rsplit(".", 1)
    module = import_module(f"chunker.languages.{module_name}")
    _assert_complies(getattr(module, class_name), ExtendedLanguagePluginContract)


def test_language_plugin_rejects_wrong_parameter_count():
    class IncompatiblePlugin(ExtendedLanguagePluginStub):
        @staticmethod
        def get_chunk_node_types(node_type: str) -> set[str]:
            return {node_type}

    with pytest.raises(
        AssertionError,
        match="Parameter count mismatch for get_chunk_node_types",
    ):
        _assert_complies(IncompatiblePlugin, ExtendedLanguagePluginContract)
