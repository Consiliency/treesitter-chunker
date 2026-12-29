import inspect
from pathlib import Path

import pytest

from chunker.contracts.build_contract import (
    BuildSystemContract,
    PlatformSupportContract,
)
from chunker.contracts.build_stub import BuildSystemStub, PlatformSupportStub
from chunker.contracts.cicd_contract import CICDPipelineContract
from chunker.contracts.cicd_stub import CICDPipelineStub
from chunker.contracts.debug_contract import (
    ChunkComparisonContract,
    DebugVisualizationContract,
)
from chunker.contracts.debug_stub import ChunkComparisonStub, DebugVisualizationStub
from chunker.contracts.distribution_contract import (
    DistributionContract,
    ReleaseManagementContract,
)
from chunker.contracts.distribution_stub import DistributionStub, ReleaseManagementStub
from chunker.contracts.tooling_contract import DeveloperToolingContract
from chunker.contracts.tooling_stub import DeveloperToolingStub


def verify_contract_compliance(contract_class, implementation_class):
    """Verify implementation matches contract exactly"""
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
    for method_name in abstract_methods:
        assert hasattr(
            implementation_class,
            method_name,
        ), f"{implementation_class.__name__} missing implementation for {method_name}"
        contract_method = getattr(contract_class, method_name)
        impl_method = getattr(implementation_class, method_name)
        contract_sig = inspect.signature(contract_method)
        impl_sig = inspect.signature(impl_method)
        contract_params = list(contract_sig.parameters.values())[1:]
        impl_params = list(impl_sig.parameters.values())[1:]
        assert len(contract_params) == len(
            impl_params,
        ), f"Parameter count mismatch for {method_name}: contract has {len(contract_params)}, implementation has {len(impl_params)}"
        for c_param, i_param in zip(
            contract_params,
            impl_params,
            strict=False,
        ):
            assert (
                c_param.name == i_param.name
            ), f"Parameter name mismatch in {method_name}: {c_param.name} != {i_param.name}"
            assert (
                c_param.annotation == i_param.annotation
            ), f"Parameter type mismatch in {method_name}.{c_param.name}: {c_param.annotation} != {i_param.annotation}"
            assert (
                c_param.default == i_param.default
            ), f"Default value mismatch in {method_name}.{c_param.name}"
        assert (
            contract_sig.return_annotation == impl_sig.return_annotation
        ), f"Return type mismatch for {method_name}: {contract_sig.return_annotation} != {impl_sig.return_annotation}"


_CONTRACT_STUB_PAIRS = {
    "developer_tooling": (DeveloperToolingContract, DeveloperToolingStub),
    "cicd": (CICDPipelineContract, CICDPipelineStub),
    "debug_visualization": (DebugVisualizationContract, DebugVisualizationStub),
    "chunk_comparison": (ChunkComparisonContract, ChunkComparisonStub),
    "build_system": (BuildSystemContract, BuildSystemStub),
    "platform_support": (PlatformSupportContract, PlatformSupportStub),
    "distribution": (DistributionContract, DistributionStub),
    "release_management": (ReleaseManagementContract, ReleaseManagementStub),
}


class TestContractCompliance:
    """Test that all implementations comply with their contracts"""

    @pytest.mark.parametrize(
        ("contract_class", "stub_class"),
        list(_CONTRACT_STUB_PAIRS.values()),
        ids=list(_CONTRACT_STUB_PAIRS),
    )
    def test_stub_contract_compliance(self, contract_class, stub_class):
        """Verify each Phase 15 stub matches its contract."""
        verify_contract_compliance(contract_class, stub_class)
        stub = stub_class()
        assert isinstance(stub, contract_class)

    @classmethod
    def test_stub_return_types(cls):
        """Verify stubs return correct types"""
        tooling = DeveloperToolingStub()
        result = tooling.run_pre_commit_checks([Path("test.py")])
        assert isinstance(result, tuple)
        assert len(result) == 2
        assert isinstance(result[0], bool)
        assert isinstance(result[1], dict)
        cicd = CICDPipelineStub()
        result = cicd.validate_workflow_syntax(Path(".github/workflows/test.yml"))
        assert isinstance(result, tuple)
        assert len(result) == 2
        assert isinstance(result[0], bool)
        assert isinstance(result[1], list)
        build = BuildSystemStub()
        result = build.compile_grammars(["python"], "linux", Path("build/"))
        assert isinstance(result, tuple)
        assert len(result) == 2
        assert isinstance(result[0], bool)
        assert isinstance(result[1], dict)
        dist = DistributionStub()
        result = dist.publish_to_pypi(Path("dist/"))
        assert isinstance(result, tuple)
        assert len(result) == 2
        assert isinstance(result[0], bool)
        assert isinstance(result[1], dict)

    def test_stub_result_shapes(self):
        """Verify stub results carry the keys and types callers read"""
        cicd = CICDPipelineStub()
        matrix = cicd.run_test_matrix(["3.13", "3.14"], ["linux", "win32"])
        assert len(matrix) == 4
        for run in matrix.values():
            assert {"status", "tests_run"} <= run.keys()
        assert "wheels" in cicd.build_distribution("1.0.0", ["linux"])
        assert "uploaded_artifacts" in cicd.create_release("1.0.0", [], "Notes")

        debug = DebugVisualizationStub()
        assert isinstance(debug.visualize_ast("a.py", "python", "json"), str | bytes)
        assert {"total_time", "memory_usage"} <= debug.profile_chunking(
            "a.py", "python"
        ).keys()
        assert {
            "comparisons",
            "metrics",
        } <= ChunkComparisonStub().compare_strategies(
            "a.py", "python", ["default"]
        ).keys()

        assert "os" in PlatformSupportStub().detect_platform()
        build = BuildSystemStub()
        dist = DistributionStub()
        release = ReleaseManagementStub()
        for (success, value), value_type in (
            (build.build_wheel("linux", "cp314", Path("dist")), Path),
            (build.verify_build(Path("a.whl"), "linux"), dict),
            (dist.build_docker_image("chunker:latest"), str),
            (dist.verify_installation("pip", "linux"), dict),
            (release.prepare_release("1.0.0", "Notes"), dict),
        ):
            assert isinstance(success, bool)
            assert isinstance(value, value_type)
