"""Observed import graph of a working tree.

Resolver computes the graph delta itself, from the files on disk before and
after the patch. Nothing here reads a plan's ``expected_*`` fields: the delta
is an observation that is later compared with the plan, never a copy of it.

Edges are ``(importer_module, imported_module)`` pairs taken from Python
``ast`` imports. A package boundary is a top-level package name.
Contract identities are not analysed here.
"""

from __future__ import annotations

import ast
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


class GraphAnalysisError(ValueError):
    """The tree could not be analysed; the delta is unknown, not empty."""


@dataclass(frozen=True)
class ImportGraph:
    """Import edges whose importer is one of ``paths``."""

    paths: tuple[str, ...]
    edges: frozenset[tuple[str, str]]


def module_name(path: str) -> str | None:
    """Return the dotted module for a repository-relative ``.py`` path.

    A leading ``src/`` directory is a layout prefix, not a package.
    """
    pure = PurePosixPath(path)
    if pure.suffix != ".py":
        return None
    parts = list(pure.with_suffix("").parts)
    if parts and parts[0] == "src":
        parts = parts[1:]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    if not parts:
        return None
    return ".".join(parts)


def _is_package(path: str) -> bool:
    return PurePosixPath(path).name == "__init__.py"


def _resolve_relative(
    importer: str,
    *,
    is_package: bool,
    level: int,
    module: str | None,
) -> str:
    package = importer.split(".") if is_package else importer.split(".")[:-1]
    if level - 1 > len(package):
        raise GraphAnalysisError(
            f"relative import beyond top-level package in {importer}"
        )
    base = package[: len(package) - (level - 1)]
    if module:
        base = [*base, *module.split(".")]
    if not base:
        raise GraphAnalysisError(f"relative import resolves to nothing in {importer}")
    return ".".join(base)


def file_import_edges(
    path: str,
    source: str,
    module_exists: Callable[[str], bool] | None = None,
) -> frozenset[tuple[str, str]]:
    """Return the import edges of one Python source file.

    ``from X import name`` always yields an edge to ``X``. When
    ``module_exists`` reports ``X.name`` as a module of the observed tree, it
    also yields an edge to ``X.name``: importing a further submodule of the
    same package is a new dependency even though ``X`` is already imported.
    """
    importer = module_name(path)
    if importer is None:
        return frozenset()
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as error:
        raise GraphAnalysisError(f"cannot parse {path}: {error.msg}") from error
    edges: set[tuple[str, str]] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                edges.add((importer, alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                imported = _resolve_relative(
                    importer,
                    is_package=_is_package(path),
                    level=node.level,
                    module=node.module,
                )
            elif node.module:
                imported = node.module
            else:  # pragma: no cover - ast never yields this
                continue
            edges.add((importer, imported))
            if module_exists is None:
                continue
            for alias in node.names:
                candidate = f"{imported}.{alias.name}"
                if alias.name != "*" and module_exists(candidate):
                    edges.add((importer, candidate))
    return frozenset(edges)


def observe_import_graph(root: Path, paths: Iterable[str]) -> ImportGraph:
    """Read ``paths`` under ``root`` as they are now and return their edges.

    A path that does not exist contributes no edges. A Python file that cannot
    be decoded or parsed raises ``GraphAnalysisError``.
    """
    resolved_root = root.resolve()
    selected = tuple(sorted(set(paths)))
    edges: set[tuple[str, str]] = set()
    for path in selected:
        if module_name(path) is None:
            continue
        target = (resolved_root / path).resolve()
        try:
            target.relative_to(resolved_root)
        except ValueError as error:
            raise GraphAnalysisError(f"path escapes workspace: {path}") from error
        if not target.is_file():
            continue
        try:
            source = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise GraphAnalysisError(f"cannot read {path}: {error}") from error
        edges.update(
            file_import_edges(path, source, _tree_module_lookup(resolved_root))
        )
    return ImportGraph(paths=selected, edges=frozenset(edges))


def _tree_module_lookup(root: Path) -> Callable[[str], bool]:
    """Report whether a dotted module is a file of the tree under ``root``."""

    def exists(module: str) -> bool:
        parts = module.split(".")
        for base in (root, root / "src"):
            stem = base.joinpath(*parts)
            if stem.with_suffix(".py").is_file() or (stem / "__init__.py").is_file():
                return True
        return False

    return exists


def format_edge(sign: str, edge: tuple[str, str]) -> str:
    """Render one changed edge as ``+importer->imported`` or ``-...``."""
    return f"{sign}{edge[0]}->{edge[1]}"


def dependency_edge_delta(before: ImportGraph, after: ImportGraph) -> tuple[str, ...]:
    """Added (``+``) and removed (``-``) edges, sorted."""
    added = after.edges - before.edges
    removed = before.edges - after.edges
    return tuple(
        sorted(
            [format_edge("+", edge) for edge in added]
            + [format_edge("-", edge) for edge in removed]
        )
    )


def _top_level(module: str) -> str:
    return module.split(".", 1)[0]


def package_boundary_delta(before: ImportGraph, after: ImportGraph) -> tuple[str, ...]:
    """Top-level packages newly crossed into, or no longer crossed into.

    An added or removed edge whose importer and imported module sit in
    different top-level packages changes that boundary; the imported
    top-level package name is reported.
    """
    changed = (after.edges - before.edges) | (before.edges - after.edges)
    return tuple(
        sorted(
            {
                _top_level(imported)
                for importer, imported in changed
                if _top_level(importer) != _top_level(imported)
            }
        )
    )
