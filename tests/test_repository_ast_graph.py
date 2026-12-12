from pathlib import Path

from backend.app.modules.indexing.service import IndexingService
from backend.app.modules.knowledge.service import KnowledgeGraphService
from backend.app.modules.parser.ast_service import ASTSymbolService


def _repository(tmp_path: Path) -> Path:
    repository = tmp_path / "sample"
    (repository / "pkg").mkdir(parents=True)
    (repository / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (repository / "pkg" / "api.py").write_text(
        "from .models import User\n"
        "class Router:\n"
        "    async def get_user(self, user_id):\n"
        "        return User(user_id)\n",
        encoding="utf-8",
    )
    (repository / "pkg" / "models.py").write_text(
        "class User:\n"
        "    pass\n",
        encoding="utf-8",
    )
    (repository / "pkg" / "broken.py").write_text(
        "def valid_before_error():\n"
        "    return True\n"
        "def broken(:\n",
        encoding="utf-8",
    )
    (repository / "pkg" / "text.py").write_text(
        "# def not_a_function():\n"
        "example = 'class NotAClass:'\n",
        encoding="utf-8",
    )
    return repository


def test_ast_extraction_reports_symbols_imports_and_per_file_errors(tmp_path: Path) -> None:
    repository = _repository(tmp_path)

    analysis = ASTSymbolService().analyze_repository(str(repository))

    symbols = {(symbol.file_path, symbol.qualified_name, symbol.kind) for symbol in analysis.symbols}
    assert ("pkg/api.py", "Router", "class") in symbols
    assert ("pkg/api.py", "Router.get_user", "function") in symbols
    assert ("pkg/models.py", "User", "class") in symbols
    assert not any(name == "NotAClass" for _, name, _ in symbols)
    assert [(item.file_path, item.module, item.names) for item in analysis.imports] == [
        ("pkg/api.py", "models", ("User",))
    ]
    assert [error.file_path for error in analysis.parse_errors] == ["pkg/broken.py"]
    assert analysis.parse_errors[0].line_number == 3
    assert analysis.parsed_files == 4


def test_indexing_and_graph_include_import_and_symbol_relationships(tmp_path: Path) -> None:
    repository = _repository(tmp_path)

    index = IndexingService().build_index(str(repository))
    graph_service = KnowledgeGraphService()
    graph = graph_service.build(str(repository))

    assert index.parsed_files == 4
    assert index.parse_errors[0].file_path == "pkg/broken.py"
    assert any(item["qualified_name"] == "Router.get_user" for item in index.symbols)

    api_module = "module:pkg/api.py"
    models_module = "module:pkg/models.py"
    method_symbol = "symbol:pkg/api.py:Router.get_user"
    assert any(
        edge.source_id == api_module
        and edge.target_id == models_module
        and edge.relation == "imports"
        for edge in graph.edges
    )
    assert any(
        edge.source_id == "symbol:pkg/api.py:Router"
        and edge.target_id == method_symbol
        and edge.relation == "defines"
        for edge in graph.edges
    )

    query = graph_service.query(str(repository), method_symbol)
    assert query.node.node_id == method_symbol
    assert [node.node_id for node in query.related_nodes] == ["symbol:pkg/api.py:Router"]
