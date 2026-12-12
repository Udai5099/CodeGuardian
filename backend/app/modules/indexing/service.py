from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from backend.app.modules.parser.ast_service import ASTSymbolService, FileParseError, ImportReference, Symbol


@dataclass(frozen=True)
class IndexingResult:
    repository_name: str
    symbol_count: int
    indexed_files: int
    symbols: list[dict[str, object]]
    imports: list[ImportReference]
    parse_errors: list[FileParseError]
    parsed_files: int


class IndexingService:
    """Simple repository indexing service that builds a symbol index from Python files."""

    def __init__(self, symbol_service: ASTSymbolService | None = None) -> None:
        self._symbol_service = symbol_service or ASTSymbolService()

    def build_index(self, repository_path: str) -> IndexingResult:
        repo_path = Path(repository_path)
        analysis = self._symbol_service.analyze_repository(repository_path)
        symbols = analysis.symbols
        indexed_files = len({symbol.file_path for symbol in symbols})
        return IndexingResult(
            repository_name=repo_path.name,
            symbol_count=len(symbols),
            indexed_files=indexed_files,
            symbols=[self._symbol_dict(symbol) for symbol in symbols],
            imports=analysis.imports,
            parse_errors=analysis.parse_errors,
            parsed_files=analysis.parsed_files,
        )

    @staticmethod
    def _symbol_dict(symbol: Symbol) -> dict[str, object]:
        return {
            "name": symbol.name,
            "kind": symbol.kind,
            "file_path": symbol.file_path,
            "qualified_name": symbol.qualified_name,
            "line_number": symbol.line_number,
        }
