"""The ecosystems the gate runner knows: for each, the adapters behind its four tool choices (0026, 0043, 0044, 0050)."""

from __future__ import annotations

from dataclasses import dataclass

from adapters.environment.interface import EnvironmentBuilder
from adapters.environment.node_npm.adapter import NodeNpm
from adapters.environment.python_pip.adapter import PythonPip
from adapters.mutation.interface import Mutator
from adapters.mutation.python_ast.adapter import PythonAstMutator
from adapters.mutation.typescript_tokens.adapter import TypeScriptTokenMutator
from adapters.static_analysis.interface import StaticAnalyzer
from adapters.static_analysis.python_ruff_mypy.adapter import PythonRuffMypy
from adapters.static_analysis.typescript_tsc_biome.adapter import TypeScriptTscBiome
from adapters.test_runner.interface import TestRunner
from adapters.test_runner.node_test.adapter import NodeTest
from adapters.test_runner.python_unittest.adapter import PythonUnittest

PYTHON, TYPESCRIPT = "python", "typescript"


@dataclass(frozen=True)
class Ecosystem:
    name: str
    analyzer: StaticAnalyzer
    runner: TestRunner
    mutator: Mutator
    builder: EnvironmentBuilder

    @property
    def tools_name(self) -> str:
        return f"tools-{self.name}"


ECOSYSTEMS = {
    PYTHON: Ecosystem(PYTHON, PythonRuffMypy(), PythonUnittest(), PythonAstMutator(), PythonPip()),
    TYPESCRIPT: Ecosystem(TYPESCRIPT, TypeScriptTscBiome(), NodeTest(), TypeScriptTokenMutator(), NodeNpm()),
}
