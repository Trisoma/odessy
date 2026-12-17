"""Pinned, offline multilingual E5 encoder for the source desktop preview."""
from __future__ import annotations

import hashlib
from pathlib import Path
from threading import Lock
from functools import cached_property

from .embeddings import EmbeddingBackend, EmbeddingUnavailable

MODEL_DIR_ENV = 'ODESSY_LOCAL_RETRIEVAL_MODEL_DIR'
REPOSITORY = 'Xenova/multilingual-e5-small'
REVISION = '761b726dd34fb83930e26aab4e9ac3899aa1fa78'
MODEL_ID = f'multilingual-e5-small@{REVISION}:int8:mean:v1'
FILES = {
    'tokenizer.json': '0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39',
    'model_quantized.onnx': 'f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193',
}


class LocalE5:
    def __init__(self, directory: Path):
        self.directory = directory
        self._lock = Lock()

    def check_assets(self):
        if not all((self.directory / name).is_file() for name in FILES):
            raise EmbeddingUnavailable('model_missing')

    @cached_property
    def _runtime(self):
        # Verify before opening the ONNX graph or tokenizer. The cached session
        # remains tied to this revision until the service restarts.
        for name, expected in FILES.items():
            with (self.directory / name).open('rb') as source:
                digest = hashlib.sha256()
                for block in iter(lambda: source.read(1024 * 1024), b''):
                    digest.update(block)
            if digest.hexdigest() != expected:
                raise EmbeddingUnavailable('model_failed')

        import onnxruntime as ort
        from tokenizers import Tokenizer

        tokenizer = Tokenizer.from_file(str(self.directory / 'tokenizer.json'))
        tokenizer.enable_padding(pad_id=1, pad_token='<pad>')
        tokenizer.enable_truncation(max_length=512)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        session = ort.InferenceSession(str(self.directory / 'model_quantized.onnx'),
                                       sess_options=options, providers=['CPUExecutionProvider'])
        return tokenizer, session

    def _encode(self, prefix, texts):
        import numpy as np

        result = []
        with self._lock:
            tokenizer, session = self._runtime
            for offset in range(0, len(texts), 8):
                tokens = tokenizer.encode_batch([prefix + text for text in texts[offset:offset + 8]])
                ids = np.asarray([token.ids for token in tokens], dtype=np.int64)
                mask = np.asarray([token.attention_mask for token in tokens], dtype=np.int64)
                values = {'input_ids': ids, 'attention_mask': mask,
                          'token_type_ids': np.zeros_like(ids)}
                inputs = {item.name: values[item.name] for item in session.get_inputs()}
                hidden = session.run(['last_hidden_state'], inputs)[0]
                result.extend(((hidden * mask[..., None]).sum(axis=1) /
                               mask.sum(axis=1, keepdims=True)).tolist())
        return result

    def check_ready(self):
        with self._lock:
            _ = self._runtime

    def backend(self):
        return EmbeddingBackend(
            MODEL_ID, 384, lambda texts: self._encode('passage: ', texts),
            embed_query=lambda texts: self._encode('query: ', texts),
            check_assets=self.check_assets,
            check_ready=self.check_ready,
        )
