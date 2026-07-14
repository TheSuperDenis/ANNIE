# memory/code_indexer.py

import os
from sentence_transformers import SentenceTransformer
import faiss
import numpy as np
import hashlib
from typing import List

class CodeIndexer:
    def __init__(self, model_name="BAAI/bge-m3", device="cuda"):
        self.model = SentenceTransformer(model_name, trust_remote_code=True).to(device)
        if device.startswith("cuda"):
            self.model.half()
        self.index = faiss.IndexFlatIP(1024)  # BGE-M3 uses 1024 dim
        self.chunks = []     # List of [filename, chunk text]
        self.vectors = []    # numpy array of vectors (not added until batch)

    def _chunk_text(self, text: str, size: int = 512, overlap: int = 100) -> List[str]:
        lines = text.splitlines()
        chunks = []
        start = 0
        while start < len(lines):
            chunk = "\n".join(lines[start:start + size])
            chunks.append(chunk.strip())
            start += size - overlap
        return chunks

    def add_file(self, file_path: str):
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                raw = f.read()
        except:
            return

        chunks = self._chunk_text(raw)
        embeds = self.model.encode(chunks, convert_to_numpy=True, normalize_embeddings=True)

        for i, chunk in enumerate(chunks):
            self.chunks.append((os.path.basename(file_path), chunk))
            self.vectors.append(embeds[i])

        self.index.add(np.vstack(embeds))

    def search(self, query: str, top_k: int = 5) -> List[str]:
        q = self.model.encode(query, convert_to_numpy=True, normalize_embeddings=True)
        D, I = self.index.search(np.array([q]), top_k)
        results = []
        for i in I[0]:
            if i == -1:
                continue  # FAISS returns -1 when no match
            if i >= len(self.chunks):
                print(f"[WARN] FAISS index {i} out of bounds (max {len(self.chunks)})")
                continue
            name, chunk = self.chunks[i]
            results.append(f"[File: {name}]\n{chunk}")
        return results
