from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import tokenize


@dataclass(frozen=True)
class Symbol:
    name: str
    kind: str
    file_path: str
    qualified_name: str
    line_number: int


@dataclass(frozen=True)
class ImportReference:
    file_path: str
    module: str
    names: tuple[str, ...]
    relative_level: int
    line_number: int


@dataclass(frozen=True)
class FileParseError:
    file_path: str
    message: str
    line_number: int | None = None


@dataclass(frozen=True)
class RepositoryAST:
    symbols: list[Symbol]
    imports: list[ImportReference]
    parse_errors: list[FileParseError]
    parsed_files: int


class _RepositoryVisitor(ast.NodeVisitor):
    def __init__(self, file_path: str) -> None:
        self.file_path = file_path
        self.symbols: list[Symbol] = []
        self.imports: list[ImportReference] = []
        self._scope: list[str] = []

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._visit_definition(node, "class")

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_definition(node, "function")

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_definition(node, "function")

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.imports.append(
                ImportReference(
                    file_path=self.file_path,
                    module=alias.name,
                    names=(),
                    relative_level=0,
                    line_number=node.lineno,
                )
            )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        self.imports.append(
            ImportReference(
                file_path=self.file_path,
                module=node.module or "",
                names=tuple(alias.name for alias in node.names),
                relative_level=node.level,
                line_number=node.lineno,
            )
        )

    def _visit_definition(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, kind: str) -> None:
        self._scope.append(node.name)
        self.symbols.append(
            Symbol(
                name=node.name,
                kind=kind,
                file_path=self.file_path,
                qualified_name=".".join(self._scope),
                line_number=node.lineno,
            )
        )
        self.generic_visit(node)
        self._scope.pop()


class ASTSymbolService:
    """Extract Python symbols and imports with per-file syntax-error isolation."""

    def extract_symbols(self, repository_path: str) -> list[Symbol]:
        return self.analyze_repository(repository_path).symbols

    def analyze_repository(self, repository_path: str) -> RepositoryAST:
        repo_path = Path(repository_path)
        symbols: list[Symbol] = []
        imports: list[ImportReference] = []
        parse_errors: list[FileParseError] = []
        parsed_files = 0

        for file_path in sorted(repo_path.rglob("*.py")):
            relative_path = file_path.relative_to(repo_path)
            if any(part in {".git", "__pycache__"} for part in relative_path.parts):
                continue
            relative_name = relative_path.as_posix()
            try:
                with tokenize.open(file_path) as source_file:
                    source = source_file.read()
                tree = ast.parse(source, filename=relative_name, type_comments=True)
            except (OSError, UnicodeError, SyntaxError) as error:
                parse_errors.append(
                    FileParseError(
                        file_path=relative_name,
                        message=str(error),
                        line_number=getattr(error, "lineno", None),
                    )
                )
                continue

            visitor = _RepositoryVisitor(relative_name)
            visitor.visit(tree)
            symbols.extend(visitor.symbols)
            imports.extend(visitor.imports)
            parsed_files += 1

        return RepositoryAST(
            symbols=symbols,
            imports=imports,
            parse_errors=parse_errors,
            parsed_files=parsed_files,
        )
