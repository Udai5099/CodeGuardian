from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from backend.app.modules.parser.ast_service import ASTSymbolService, ImportReference, Symbol


@dataclass(frozen=True)
class GraphNode:
    node_id: str
    kind: str
    name: str
    file_path: str | None = None


@dataclass(frozen=True)
class GraphEdge:
    source_id: str
    target_id: str
    relation: str
    line_number: int | None = None


@dataclass(frozen=True)
class KnowledgeGraph:
    repository_name: str
    file_count: int
    module_count: int
    files: list[str]
    nodes: list[GraphNode]
    edges: list[GraphEdge]


@dataclass(frozen=True)
class KnowledgeGraphQuery:
    node: GraphNode
    related_nodes: list[GraphNode]
    edges: list[GraphEdge]


class KnowledgeGraphService:
    """Build and query an in-memory graph of repository files and Python structure."""

    def __init__(self, symbol_service: ASTSymbolService | None = None) -> None:
        self._symbol_service = symbol_service or ASTSymbolService()

    def build(self, repository_path: str) -> KnowledgeGraph:
        repo_path = Path(repository_path)
        files: list[str] = []
        file_paths: list[Path] = []

        for file_path in sorted(repo_path.rglob("*")):
            if not file_path.is_file():
                continue
            relative_path = file_path.relative_to(repo_path)
            if any(part in {".git", "__pycache__"} for part in relative_path.parts):
                continue
            file_paths.append(relative_path)
            files.append(relative_path.as_posix())

        analysis = self._symbol_service.analyze_repository(repository_path)
        python_files = [path for path in file_paths if path.suffix == ".py"]
        module_names = {path.as_posix(): self._module_name(path) for path in python_files}
        module_ids = {
            module_name: self._module_id(path.as_posix())
            for path in python_files
            for module_name in [module_names[path.as_posix()]]
            if module_name
        }

        nodes_by_id: dict[str, GraphNode] = {}
        edges: list[GraphEdge] = []

        def add_node(node: GraphNode) -> None:
            nodes_by_id.setdefault(node.node_id, node)

        for file_path in files:
            add_node(GraphNode(f"file:{file_path}", "file", Path(file_path).name, file_path))

        for file_path in python_files:
            relative_path = file_path.as_posix()
            module_name = module_names[relative_path]
            module_id = self._module_id(relative_path)
            add_node(GraphNode(module_id, "module", module_name or relative_path, relative_path))
            edges.append(GraphEdge(f"file:{relative_path}", module_id, "defines_module"))

        symbols_by_file_and_name: dict[tuple[str, str], Symbol] = {}
        for symbol in analysis.symbols:
            symbol_id = self._symbol_id(symbol)
            add_node(GraphNode(symbol_id, symbol.kind, symbol.qualified_name, symbol.file_path))
            symbols_by_file_and_name[(symbol.file_path, symbol.qualified_name)] = symbol

        for symbol in analysis.symbols:
            module_id = self._module_id(symbol.file_path)
            parent_name = symbol.qualified_name.rpartition(".")[0]
            parent = symbols_by_file_and_name.get((symbol.file_path, parent_name))
            source_id = self._symbol_id(parent) if parent else module_id
            edges.append(
                GraphEdge(
                    source_id=source_id,
                    target_id=self._symbol_id(symbol),
                    relation="defines",
                    line_number=symbol.line_number,
                )
            )

        for import_reference in analysis.imports:
            source_module = module_names.get(import_reference.file_path)
            if source_module is None:
                continue
            source_id = self._module_id(import_reference.file_path)
            targets = self._resolve_import_targets(import_reference, source_module, module_ids)
            if targets:
                for target_module in targets:
                    edges.append(
                        GraphEdge(
                            source_id,
                            module_ids[target_module],
                            "imports",
                            import_reference.line_number,
                        )
                    )
                continue

            external_name = self._external_import_name(import_reference, source_module)
            external_id = f"external:{external_name}"
            add_node(GraphNode(external_id, "external_module", external_name))
            edges.append(
                GraphEdge(source_id, external_id, "imports", import_reference.line_number)
            )

        return KnowledgeGraph(
            repository_name=repo_path.name,
            file_count=len(files),
            module_count=len(python_files),
            files=files,
            nodes=list(nodes_by_id.values()),
            edges=edges,
        )

    def query(self, repository_path: str, node_id: str) -> KnowledgeGraphQuery:
        graph = self.build(repository_path)
        nodes_by_id = {node.node_id: node for node in graph.nodes}
        if node_id not in nodes_by_id:
            raise KeyError(node_id)

        edges = [
            edge for edge in graph.edges
            if edge.source_id == node_id or edge.target_id == node_id
        ]
        related_ids = {
            edge.target_id if edge.source_id == node_id else edge.source_id
            for edge in edges
        }
        return KnowledgeGraphQuery(
            node=nodes_by_id[node_id],
            related_nodes=[nodes_by_id[related_id] for related_id in sorted(related_ids)],
            edges=edges,
        )

    @staticmethod
    def _module_name(file_path: Path) -> str:
        parts = list(file_path.with_suffix("").parts)
        if parts and parts[-1] == "__init__":
            parts.pop()
        return ".".join(parts)

    @staticmethod
    def _module_id(file_path: str) -> str:
        return f"module:{file_path}"

    @staticmethod
    def _symbol_id(symbol: Symbol) -> str:
        return f"symbol:{symbol.file_path}:{symbol.qualified_name}"

    @classmethod
    def _resolve_import_targets(
        cls,
        reference: ImportReference,
        source_module: str,
        module_ids: dict[str, str],
    ) -> list[str]:
        if reference.relative_level:
            package = (
                source_module
                if Path(reference.file_path).name == "__init__.py"
                else source_module.rpartition(".")[0]
            )
            package_parts = package.split(".") if package else []
            keep_count = max(0, len(package_parts) - reference.relative_level + 1)
            base_parts = package_parts[:keep_count]
            if reference.module:
                base_parts.extend(reference.module.split("."))
            base_module = ".".join(base_parts)
        else:
            base_module = reference.module

        candidates: list[str] = []
        if base_module in module_ids:
            candidates.append(base_module)
        for imported_name in reference.names:
            candidate = ".".join(part for part in (base_module, imported_name) if part)
            if candidate in module_ids:
                candidates.append(candidate)
        return list(dict.fromkeys(candidates))

    @classmethod
    def _external_import_name(cls, reference: ImportReference, source_module: str) -> str:
        if reference.relative_level:
            package = (
                source_module
                if Path(reference.file_path).name == "__init__.py"
                else source_module.rpartition(".")[0]
            )
            package_parts = package.split(".") if package else []
            keep_count = max(0, len(package_parts) - reference.relative_level + 1)
            base_parts = package_parts[:keep_count]
            if reference.module:
                base_parts.extend(reference.module.split("."))
            base_module = ".".join(base_parts)
        else:
            base_module = reference.module
        return base_module or ", ".join(reference.names) or "<unknown>"
