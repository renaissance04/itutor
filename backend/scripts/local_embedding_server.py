"""Local OpenAI-compatible ``POST /v1/embeddings`` server for offline RAG testing.

Runs BAAI/bge-small-zh-v1.5 (quantized ONNX, 512 dims) on CPU. It exists so the
RAG 2.0 pipeline can be exercised end-to-end on a machine without an external
Embedding API key; production should point ``EMBEDDING_*`` at a real provider.

Usage::

    python scripts/local_embedding_server.py --port 8099

Then set in ``.env``::

    EMBEDDING_API_KEY=local-dev-key
    EMBEDDING_BASE_URL=http://127.0.0.1:8099/v1
    EMBEDDING_MODEL=bge-small-zh-v1.5
    EMBEDDING_DIMENSIONS=512
"""

from __future__ import annotations

import argparse
import json
import re
import time
import unicodedata
from pathlib import Path

import numpy as np
import onnxruntime as ort
import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

MODEL_DIR = Path(__file__).resolve().parents[1] / "local_embedding" / "model"
TOKENIZER_FILE = MODEL_DIR / "tokenizer.json"
ONNX_FILE = MODEL_DIR / "model_quantized.onnx"
MAX_LEN = 512

_CLS_ID = 101
_SEP_ID = 102
_UNK_ID = 100

# BGE v1.5 中文模型对「短查询 + 指令」与「文档 chunk（含标题）无指令」效果最好。
# 实测（bge-small-zh-v1.5 quantized）：查询加指令后，相关文档分数约 0.55~0.70，
# 无关文档降至 0.20~0.40（比不加指令区分度更高）。这里按文本形态自动判断：
# 短文本视为检索 query 加指令，长段落（> 120 字或含换行）视为文档不加指令。
QUERY_INSTRUCTION = "为这个句子生成表示以用于检索相关文章："
QUERY_MAX_CHARS = 120


def _looks_like_query(text: str) -> bool:
    t = text.strip()
    if "\n" in t:
        return False
    return 0 < len(t) <= QUERY_MAX_CHARS


class WordPieceTokenizer:
    """Minimal BERT WordPiece tokenizer driven by tokenizer.json."""

    def __init__(self, path: Path) -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        model = data["model"]
        self.vocab: dict[str, int] = model["vocab"]
        self.unk_id = self.vocab.get("[UNK]", _UNK_ID)
        self.cls_id = self.vocab.get("[CLS]", _CLS_ID)
        self.sep_id = self.vocab.get("[SEP]", _SEP_ID)
        self.continuing_prefix = model.get("continuing_subword_prefix", "##")
        self.max_input_chars_per_word = model.get("max_input_chars_per_word", 100)

    def _is_control(self, ch: str) -> bool:
        if ch in ("\t", "\n", "\r"):
            return False
        cat = unicodedata.category(ch)
        return cat.startswith("C")

    def _is_whitespace(self, ch: str) -> bool:
        if ch in (" ", "\t", "\n", "\r"):
            return True
        return unicodedata.category(ch) == "Zs"

    def _is_punctuation(self, ch: str) -> bool:
        cp = ord(ch)
        if (33 <= cp <= 47) or (58 <= cp <= 64) or (91 <= cp <= 96) or (123 <= cp <= 126):
            return True
        return unicodedata.category(ch).startswith("P")

    def _clean_text(self, text: str) -> str:
        out = []
        for ch in text:
            cp = ord(ch)
            if cp == 0 or cp == 0xFFFD or self._is_control(ch):
                continue
            if self._is_whitespace(ch):
                out.append(" ")
            elif ch == "\u3000":
                out.append(" ")
            else:
                out.append(ch)
        return "".join(out)

    def _tokenize_chinese(self, text: str) -> str:
        out = []
        for ch in text:
            cp = ord(ch)
            if (
                0x4E00 <= cp <= 0x9FFF
                or 0x3400 <= cp <= 0x4DBF
                or 0x20000 <= cp <= 0x2A6DF
                or 0x2A700 <= cp <= 0x2B73F
                or 0x2B740 <= cp <= 0x2B81F
                or 0x2B820 <= cp <= 0x2CEAF
                or 0xF900 <= cp <= 0xFAFF
                or 0x2F800 <= cp <= 0x2FA1F
            ):
                out.append(" " + ch + " ")
            else:
                out.append(ch)
        return "".join(out)

    def _basic_tokenize(self, text: str) -> list[str]:
        text = self._clean_text(text)
        text = self._tokenize_chinese(text)
        tokens: list[str] = []
        for chunk in text.split():
            current = []
            for ch in chunk:
                if self._is_punctuation(ch):
                    if current:
                        tokens.append("".join(current))
                        current = []
                    tokens.append(ch)
                else:
                    current.append(ch)
            if current:
                tokens.append("".join(current))
        return tokens

    def _wordpiece(self, token: str) -> list[str]:
        if len(token) > self.max_input_chars_per_word:
            return ["[UNK]"]
        if token in self.vocab:
            return [token]
        sub_tokens: list[str] = []
        start = 0
        while start < len(token):
            end = len(token)
            found: str | None = None
            while start < end:
                piece = token[start:end]
                if start > 0:
                    piece = self.continuing_prefix + piece
                if piece in self.vocab:
                    found = piece
                    break
                end -= 1
            if found is None:
                return ["[UNK]"]
            sub_tokens.append(found)
            start = end
        return sub_tokens

    def encode(self, text: str, max_len: int = MAX_LEN) -> tuple[list[int], list[int], list[int]]:
        ids: list[int] = [self.cls_id]
        type_ids: list[int] = [0]
        for tok in self._basic_tokenize(text):
            for piece in self._wordpiece(tok):
                ids.append(self.vocab.get(piece, self.unk_id))
                type_ids.append(0)
                if len(ids) >= max_len - 1:
                    break
            if len(ids) >= max_len - 1:
                break
        ids.append(self.sep_id)
        type_ids.append(0)
        mask = [1] * len(ids)
        return ids, mask, type_ids


class EmbeddingBackend:
    def __init__(self, model_dir: Path = MODEL_DIR) -> None:
        self.tokenizer = WordPieceTokenizer(model_dir / "tokenizer.json")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        options.log_severity_level = 3
        self.session = ort.InferenceSession(
            str(model_dir / "model_quantized.onnx"),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self.input_names = [i.name for i in self.session.get_inputs()]
        self.dim = int(self.session.get_outputs()[0].shape[-1])

    def embed(self, texts: list[str], *, is_query: bool = False) -> list[list[float]]:
        if not texts:
            return []
        batch_ids = []
        batch_mask = []
        batch_type = []
        for text in texts:
            if is_query and not text.startswith(QUERY_INSTRUCTION):
                text = QUERY_INSTRUCTION + text
            ids, mask, type_ids = self.tokenizer.encode(text)
            batch_ids.append(ids)
            batch_mask.append(mask)
            batch_type.append(type_ids)
        max_len = max(len(x) for x in batch_ids)
        pad = 0
        input_ids = np.array([x + [pad] * (max_len - len(x)) for x in batch_ids], dtype=np.int64)
        attention_mask = np.array([x + [0] * (max_len - len(x)) for x in batch_mask], dtype=np.int64)
        token_type_ids = np.array([x + [0] * (max_len - len(x)) for x in batch_type], dtype=np.int64)
        feeds = {"input_ids": input_ids, "attention_mask": attention_mask}
        if "token_type_ids" in self.input_names:
            feeds["token_type_ids"] = token_type_ids
        outputs = self.session.run(None, feeds)
        hidden = outputs[0]  # (batch, seq, dim)
        # BGE uses CLS pooling.
        cls_vecs = hidden[:, 0, :]
        norms = np.linalg.norm(cls_vecs, axis=1, keepdims=True)
        norms = np.where(norms == 0, 1.0, norms)
        normalized = cls_vecs / norms
        return normalized.astype("float32").tolist()


_backend: EmbeddingBackend | None = None
MODEL_NAME = "bge-small-zh-v1.5"


def get_backend() -> EmbeddingBackend:
    global _backend
    if _backend is None:
        _backend = EmbeddingBackend()
    return _backend


app = FastAPI(title="ITutor local embedding (bge-small-zh-v1.5)", docs_url=None, redoc_url=None)


class EmbeddingRequest(BaseModel):
    model: str = MODEL_NAME
    input: str | list[str]
    dimensions: int | None = None
    encoding_format: str | None = None
    # Non-standard hint: OpenAI-compatible clients may pass it; BGE needs the
    # query instruction only for short retrieval queries, not document chunks.
    is_query: bool = False


@app.get("/health")
async def health() -> dict:
    backend = get_backend()
    return {"status": "ok", "model": MODEL_NAME, "dim": backend.dim}


@app.get("/v1/models")
async def list_models() -> dict:
    return {"object": "list", "data": [{"id": MODEL_NAME, "object": "model", "owned_by": "local"}]}


@app.post("/v1/embeddings")
async def create_embeddings(req: EmbeddingRequest) -> dict:
    started = time.perf_counter()
    texts = [req.input] if isinstance(req.input, str) else list(req.input)
    if not texts or any(not str(t).strip() for t in texts):
        raise HTTPException(status_code=400, detail="input must be non-empty text(s)")
    if req.model != MODEL_NAME:
        raise HTTPException(status_code=404, detail=f"model {req.model} not found (only {MODEL_NAME})")
    backend = get_backend()
    # 约定：批量请求（文档分块批量 embed_batch，含多条）一律按文档处理，不加指令；
    # 单条请求按文本形态判断（短文本=检索 query 加指令，长段落/多行=文档不加指令）。
    if len(texts) > 1:
        is_query = False
    elif req.is_query:
        is_query = True
    else:
        is_query = _looks_like_query(str(texts[0]))
    vectors = backend.embed([str(t) for t in texts], is_query=is_query)
    return {
        "object": "list",
        "data": [
            {"object": "embedding", "index": i, "embedding": vec} for i, vec in enumerate(vectors)
        ],
        "model": MODEL_NAME,
        "usage": {
            "prompt_tokens": sum(len(t) for t in texts),
            "total_tokens": sum(len(t) for t in texts),
            "latency_ms": int((time.perf_counter() - started) * 1000),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8099)
    args = parser.parse_args()
    # Warm up the model so the first request is not slow.
    backend = get_backend()
    print(f"[local-embedding] {MODEL_NAME} ready, dim={backend.dim}, listening on {args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
