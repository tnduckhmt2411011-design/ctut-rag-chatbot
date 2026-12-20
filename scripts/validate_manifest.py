import argparse
import sys
from pathlib import Path
from urllib.parse import urlparse

from ctut_rag.ingest.manifest import ManifestError, load_manifest
from ctut_rag.ingest.models import VALID_DOC_TIERS, Document

REQUIRED_DOC_TYPES: tuple[str, ...] = (
    "quy_che_dao_tao",
    "hoc_phi",
    "thu_tuc_hoc_vu",
    "ctdt",
)
_VALID_URL_SCHEMES = frozenset({"http", "https"})


def _is_valid_http_url(url: str) -> bool:
    if not url or any(ch.isspace() for ch in url):
        return False
    parsed = urlparse(url)
    return parsed.scheme.lower() in _VALID_URL_SCHEMES and bool(parsed.hostname)


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Expected integer >= 1, got {value!r}.") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError(f"Expected integer >= 1, got {parsed}.")
    return parsed


def _validate_document(
    doc: Document,
    seen_ids: set[str],
    seen_paths: set[str],
    base_dir: Path | None,
) -> list[str]:
    errors: list[str] = []
    if doc.doc_id in seen_ids:
        errors.append(f"[{doc.doc_id}] Duplicate doc_id '{doc.doc_id}'.")
    seen_ids.add(doc.doc_id)

    raw_path = Path(doc.path)
    if raw_path.is_absolute() or bool(raw_path.drive):
        errors.append(f"[{doc.doc_id}] Path must be relative: '{doc.path}'.")
    else:
        root = (base_dir or Path.cwd()).resolve()
        resolved_path = (root / raw_path).resolve()
        if not resolved_path.is_relative_to(root):
            errors.append(f"[{doc.doc_id}] Path escapes workspace root: '{doc.path}'.")
        elif not resolved_path.is_file():
            errors.append(f"[{doc.doc_id}] Missing file on disk: '{doc.path}'.")
        elif resolved_path.stat().st_size == 0:
            errors.append(f"[{doc.doc_id}] File on disk is empty (0 bytes): '{doc.path}'.")
        else:
            rel_key = resolved_path.relative_to(root).as_posix()
            if rel_key in seen_paths:
                errors.append(f"[{doc.doc_id}] Duplicate document path '{doc.path}'.")
            seen_paths.add(rel_key)

    if doc.effective and doc.issued_date is None:
        errors.append(f"[{doc.doc_id}] Effective document must have issued_date.")

    if (
        doc.cohort_from is not None
        and doc.cohort_to is not None
        and doc.cohort_from > doc.cohort_to
    ):
        errors.append(
            f"[{doc.doc_id}] Invalid cohort range: "
            f"cohort_from ({doc.cohort_from}) > cohort_to ({doc.cohort_to})."
        )

    if not _is_valid_http_url(doc.source_url):
        errors.append(
            f"[{doc.doc_id}] Invalid source_url '{doc.source_url}' (expected http/https URL)."
        )

    if doc.doc_tier not in VALID_DOC_TIERS:
        allowed = ", ".join(sorted(VALID_DOC_TIERS))
        errors.append(
            f"[{doc.doc_id}] Invalid doc_tier '{doc.doc_tier}' (expected one of: {allowed})."
        )

    return errors


def _validate_supersession(docs: list[Document], docs_by_id: dict[str, Document]) -> list[str]:
    errors: list[str] = []
    valid_edges: dict[str, str] = {}

    for doc in docs:
        target_id = doc.superseded_by
        if target_id is None:
            continue
        if (
            not isinstance(target_id, str)
            or not target_id.strip()
            or target_id != target_id.strip()
        ):
            errors.append(
                f"[{doc.doc_id}] Invalid superseded_by {target_id!r}: "
                "must be a non-empty trimmed doc_id."
            )
            continue
        if target_id == doc.doc_id:
            errors.append(f"[{doc.doc_id}] Document cannot supersede itself ('{target_id}').")
            continue
        target = docs_by_id.get(target_id)
        if target is None:
            errors.append(
                f"[{doc.doc_id}] superseded_by target '{target_id}' not found in manifest."
            )
            continue
        if doc.effective and not target.effective:
            errors.append(
                f"[{doc.doc_id}] Effective document cannot point to ineffective "
                f"superseded_by target '{target_id}'."
            )
        if doc.doc_id not in valid_edges:
            valid_edges[doc.doc_id] = target_id

    # 3-color DFS (0=unvisited, 1=visiting, 2=done) detects cycles without flagging shared sinks.
    color: dict[str, int] = {}
    for start in valid_edges:
        if color.get(start, 0) != 0:
            continue
        path: list[str] = []
        path_index: dict[str, int] = {}
        current: str | None = start
        while current is not None and color.get(current, 0) == 0:
            color[current] = 1
            path_index[current] = len(path)
            path.append(current)
            nxt = valid_edges.get(current)
            if nxt is not None and color.get(nxt, 0) == 1:
                cycle = " -> ".join([*path[path_index[nxt] :], nxt])
                errors.append(f"[{nxt}] Circular superseded_by chain detected: {cycle}.")
                break
            current = nxt
        for node in path:
            color[node] = 2

    return errors


def validate_manifest(
    docs: list[Document],
    min_docs: int = 40,
    required_types: tuple[str, ...] = REQUIRED_DOC_TYPES,
    base_dir: Path | None = None,
) -> list[str]:
    """Validate corpus completeness, file existence, dates, cohort ranges, and source URLs."""
    errors: list[str] = []

    if len(docs) < min_docs:
        errors.append(f"Too few documents: found {len(docs)}, expected at least {min_docs}.")

    effective_types = {doc.doc_type for doc in docs if doc.effective}
    for req_type in required_types:
        if req_type not in effective_types:
            errors.append(f"Missing effective document for required doc_type '{req_type}'.")

    seen_ids: set[str] = set()
    seen_paths: set[str] = set()
    docs_by_id: dict[str, Document] = {}
    for doc in docs:
        errors.extend(_validate_document(doc, seen_ids, seen_paths, base_dir))
        if doc.doc_id not in docs_by_id:
            docs_by_id[doc.doc_id] = doc

    errors.extend(_validate_supersession(docs, docs_by_id))
    return errors


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate CTUT corpus manifest metadata and referenced raw files."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("data/manifest.csv"),
        help="Path to manifest CSV file (default: data/manifest.csv).",
    )
    parser.add_argument(
        "--min-docs",
        type=_positive_int,
        default=40,
        help="Minimum required number of documents >= 1 (default: 40).",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Optional base directory to resolve relative document paths.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for validating data/manifest.csv."""
    args = _build_parser().parse_args(argv)

    try:
        docs = load_manifest(args.manifest)
    except ManifestError as exc:
        print(f"Manifest error: {exc}", file=sys.stderr)
        return 1

    errors = validate_manifest(docs, min_docs=args.min_docs, base_dir=args.root)

    if not any(doc.effective and doc.doc_type == "hoc_bong" for doc in docs):
        print(
            "[WARN] Chưa có tài liệu hiệu lực cho nhóm 'hoc_bong' — ghi nhận vào "
            "docs/report.md để đánh dấu \"chưa có trong tài liệu\" ở Task 11–12.",
            file=sys.stderr,
        )

    if errors:
        for err in errors:
            print(f"- {err}", file=sys.stderr)
        print(f"Validation failed with {len(errors)} error(s).", file=sys.stderr)
        return 1

    effective_count = sum(1 for doc in docs if doc.effective)
    print(f"Manifest OK: {len(docs)} documents validated ({effective_count} effective).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
