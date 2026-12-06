import hashlib
import json
import math
import string
import unicodedata
from collections.abc import Sequence
from pathlib import Path

from rank_bm25 import BM25Okapi
from underthesea import word_tokenize

from ctut_rag._validation import require_int
from ctut_rag.ingest.models import Chunk
from ctut_rag.retrieval.index_io import atomic_write_text
from ctut_rag.retrieval.store import RetrievedChunk

_EDGE_PUNCT = string.punctuation + "“”‘’–—…«»•·"
_SUBTOKEN_SPLIT = str.maketrans({"/": " ", "-": " ", "–": " ", "—": " "})
_TOKENIZER_VERSION = "underthesea-vi-v2"


def strip_vietnamese_accents(text: str) -> str:
    """Fold Vietnamese diacritics (including đ/Đ) into plain ASCII letters."""
    normalized = unicodedata.normalize("NFC", text).replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", normalized)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return unicodedata.normalize("NFC", stripped)


def _append_token_variants(raw_tok: str, out: list[str], plain_folded: list[str]) -> None:
    lowered = raw_tok.lower()
    has_leading_punct = bool(lowered) and lowered[0] in _EDGE_PUNCT
    has_trailing_punct = bool(lowered) and lowered[-1] in _EDGE_PUNCT
    tok = lowered.strip(_EDGE_PUNCT)
    if not tok:
        plain_folded.clear()
        return
    if has_leading_punct:
        plain_folded.clear()

    folded = strip_vietnamese_accents(tok)
    has_sep = any(sep in folded for sep in ("/", "-", "–", "—"))
    out.append(tok)
    if "_" in tok:
        for part in tok.split("_"):
            cleaned_part = part.strip(_EDGE_PUNCT)
            if cleaned_part:
                out.append(cleaned_part)
    if folded != tok:
        out.append(folded)
        if "_" in folded:
            for part in folded.split("_"):
                cleaned_part = part.strip(_EDGE_PUNCT)
                if cleaned_part:
                    out.append(cleaned_part)
        plain_folded.clear()
    elif "_" not in tok and not has_sep:
        # Collect consecutive standalone ASCII syllables to reconstruct compound queries ("hoc_phi")
        plain_folded.append(folded)
        if len(plain_folded) >= 2:
            out.append(f"{plain_folded[-2]}_{plain_folded[-1]}")
        if has_trailing_punct:
            plain_folded.clear()
        return
    else:
        plain_folded.clear()

    # Also index code/reference parts like "336/2025", "nd-cp" -> "336", "2025", "nd", "cp".
    if has_sep:
        for piece in folded.translate(_SUBTOKEN_SPLIT).split():
            cleaned_piece = piece.strip(_EDGE_PUNCT)
            if cleaned_piece and cleaned_piece != folded:
                out.append(cleaned_piece)


def tokenize_vi(text: str) -> list[str]:
    """Tokenize Vietnamese text with underthesea compounds and accent-folded forms."""
    cleaned = unicodedata.normalize("NFC", text).strip()
    if not cleaned:
        return []
    segmented = word_tokenize(cleaned, format="text")
    tokens: list[str] = []
    plain_folded: list[str] = []
    for raw_tok in segmented.split():
        _append_token_variants(raw_tok, tokens, plain_folded)
    return tokens


def _matches_filters(chunk: Chunk, *, only_effective: bool, cohort: int | None) -> bool:
    if only_effective and not chunk.effective:
        return False
    if cohort is not None:
        if chunk.cohort_from is not None and chunk.cohort_from > cohort:
            return False
        if chunk.cohort_to is not None and chunk.cohort_to < cohort:
            return False
    return True


def _chunk_cache_key(text: str) -> str:
    payload = f"{_TOKENIZER_VERSION}\0{text}".encode()
    return hashlib.sha256(payload).hexdigest()


def _load_token_cache(cache_path: Path) -> tuple[dict[str, list[str]], bool]:
    if not cache_path.is_file():
        return {}, False
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}, True
    if not isinstance(raw, dict):
        return {}, True
    valid: dict[str, list[str]] = {}
    corrupt = False
    for key, val in raw.items():
        if (
            isinstance(key, str)
            and isinstance(val, list)
            and all(isinstance(tok, str) for tok in val)
        ):
            valid[key] = list(val)
        else:
            corrupt = True
    return valid, corrupt


class Bm25Index:
    """In-memory BM25Okapi index over chunks with Vietnamese compound & unaccented support."""

    def __init__(
        self,
        chunks: Sequence[Chunk] | None = None,
        *,
        cache_path: Path | None = None,
    ) -> None:
        self._chunks: list[Chunk] = []
        self._doc_token_sets: list[frozenset[str]] = []
        self._bm25: BM25Okapi | None = None
        if chunks is not None:
            self.build(chunks, cache_path=cache_path)

    @property
    def size(self) -> int:
        return len(self._chunks)

    def build(
        self,
        chunks: Sequence[Chunk],
        *,
        cache_path: Path | None = None,
    ) -> None:
        """Build BM25Okapi index from Chunks, optionally reusing an atomic disk token cache."""
        chunk_list = list(chunks)
        if not chunk_list:
            self._chunks = []
            self._doc_token_sets = []
            self._bm25 = None
            return

        if cache_path is None:
            tokenized = [tokenize_vi(ch.text) for ch in chunk_list]
        else:
            cache, dirty = _load_token_cache(cache_path)
            if not cache_path.is_file():
                dirty = True
            tokenized = []
            for ch in chunk_list:
                key = _chunk_cache_key(ch.text)
                cached_toks = cache.get(key)
                if cached_toks is not None:
                    tokenized.append(cached_toks)
                else:
                    toks = tokenize_vi(ch.text)
                    cache[key] = toks
                    tokenized.append(toks)
                    dirty = True
            if dirty:
                atomic_write_text(cache_path, json.dumps(cache, ensure_ascii=False))

        self._chunks = chunk_list
        self._doc_token_sets = [frozenset(toks) for toks in tokenized]
        if not any(tokenized):
            self._bm25 = None
            return
        bm25 = BM25Okapi(tokenized)
        # Keep positive IDF floor so tiny corpora (df > N/2, average_idf <= 0) never invert rank.
        eps_floor = max(bm25.epsilon * bm25.average_idf, 1e-6)
        for term, idf_val in list(bm25.idf.items()):
            if idf_val <= 0.0:
                bm25.idf[term] = eps_floor
        self._bm25 = bm25

    def search(
        self,
        query: str,
        k: int = 30,
        only_effective: bool = True,
        cohort: int | None = None,
    ) -> list[RetrievedChunk]:
        """Return top-k lexical matches filtered by effectiveness and student cohort."""
        require_int(k, name="k")
        if cohort is not None:
            require_int(cohort, name="cohort")

        cleaned = query.strip()
        if not cleaned or k < 1 or self._bm25 is None:
            return []

        query_tokens = tokenize_vi(cleaned)
        if not query_tokens:
            return []
        query_set = frozenset(query_tokens)

        scores = self._bm25.get_scores(query_tokens)
        scored: list[RetrievedChunk] = []
        for idx, chunk in enumerate(self._chunks):
            if not _matches_filters(chunk, only_effective=only_effective, cohort=cohort):
                continue
            if not (query_set & self._doc_token_sets[idx]):
                continue
            raw_score = float(scores[idx])
            if not math.isfinite(raw_score):
                continue
            scored.append(RetrievedChunk(chunk=chunk, score=raw_score))

        scored.sort(key=lambda item: (-item.score, item.chunk.id))
        return scored[:k]
