import os, json
from datetime import datetime
from sentence_transformers import SentenceTransformer, util
import torch
# ─── NEW: fast ANN search  &  lightweight vectors ───
import faiss, numpy as np
import sqlite3
import re
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MEMORY_DIR = os.path.join(BASE_DIR)
DB_FILE = os.path.join(MEMORY_DIR, "annie_messages.db")
os.makedirs(MEMORY_DIR, exist_ok=True)

with sqlite3.connect(DB_FILE) as _conn:
    _conn.executescript("""
    PRAGMA journal_mode=WAL;              -- concurrent readers/writers
    PRAGMA synchronous  = NORMAL;         -- faster fsync
    CREATE TABLE IF NOT EXISTS messages(
        id        TEXT PRIMARY KEY,
        role      TEXT,
        content   TEXT,
        embedding BLOB       -- JSON-encoded list[float]
    );
    CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts
      USING fts5(content, tokenize='porter');
    """)

class SessionMemory:
    def __init__(self):
        
        self.conversation = []
        self.topic_memory = {}
        self.current_topic = None
        # ── GPU + optional FP16 ──────────────────────────────────────────
        device_str = "cuda:0" if torch.cuda.is_available() else "cpu"

        self.embedder = SentenceTransformer(
            "BAAI/bge-m3",
            trust_remote_code=True,
        )

        # move weights to chosen device
        self.embedder = self.embedder.to(device_str)

        # enable mixed-precision only when we’re on CUDA
        if device_str.startswith("cuda"):
            self.embedder.half()        # FP16 weights & activations
        print("[memory] embedder param device ->",
            next(self.embedder.parameters()).device,
            "| dtype ->", next(self.embedder.parameters()).dtype)
        # ─── NEW: global HNSW index (1024-dim, M=32) ─────────────────────
        dim = 1024                       # BGE-M3 vector length
        self.ann_index = faiss.IndexHNSWFlat(dim, 32)   # cosine via Inner-Product
        self.ann_index.hnsw.efConstruction = 200
        self.ann_index.hnsw.efSearch      = 64          # tune ↑ for recall, ↓ for speed
        self.id_map = []                  # keeps SQLite row-ids in build order

    
    
    def get_latest_user_message(self):
        for msg in reversed(self.conversation):
            if msg["role"] == "user":
                return msg["content"]
        return ""
    

        
        
        
    def get_recent(self, n=10):
        return self.conversation[-n:]
    

    def add_message(self, role, content, topic=None, embedding=None):
        if embedding is None:
            # 1. encode & unit-norm
            embedding = self.embedder.encode(
                content, convert_to_tensor=False, normalize_embeddings=True
            ).tolist()

        # 2️⃣  Add to FAISS and SQLite (one insert only)
        vec = np.asarray(embedding, dtype='float32')
        self.ann_index.add(vec[None, :])          # 1 × 1024

        uid = f"{datetime.now().timestamp()}_{len(self.conversation)}"
        with sqlite3.connect(DB_FILE) as conn:
            cur = conn.execute(
                "INSERT INTO messages(id,role,content,embedding) VALUES(?,?,?,?)",
                (uid, role, content, json.dumps(embedding))
            )
            rowid = cur.lastrowid
            conn.execute(
                "INSERT INTO messages_fts(rowid,content) VALUES(?,?)",
                (rowid, content)
            )

        self.id_map.append(rowid)                 # keep FAISS ↔ SQLite mapping
        
        # keep a light mirror in RAM for quick UI history
        self.conversation.append({
            "timestamp": datetime.now().isoformat(),
            "role": role,
            "content": content,
            "topic": topic,
            "embedding": torch.tensor(embedding)
        })
    

    def get_history(self):
        return self.conversation
        
    def get_dynamic_context(self, new_msg, max_tokens=500):
        if not self.conversation:
            return ""

        # ── 1. keyword hits via FTS5 ───────────────────────────────────
        
        fts_query = re.sub(r'[^\w\s]', ' ', new_msg).strip()   # drop ?, !, :, etc.

        lexical = []
        if fts_query:                                          # skip if nothing left
            with sqlite3.connect(DB_FILE) as conn:
                rows = conn.execute(
                    "SELECT content FROM messages_fts WHERE messages_fts MATCH ? LIMIT 3",
                    (fts_query,)
                ).fetchall()
                lexical = [r[0] for r in rows]

        # 2️⃣ top-3 ANN hits across *all* messages  (~3 ms @ 10 M rows)
        q_vec = np.asarray(
            self.embedder.encode(new_msg, convert_to_tensor=False, normalize_embeddings=True),
            dtype='float32'
        )[None, :]
        _, idxs = self.ann_index.search(q_vec, 3)

        semantic = []
        with sqlite3.connect(DB_FILE) as conn:
            for ann_idx in idxs[0]:
                if ann_idx < 0 or ann_idx >= len(self.id_map):
                    continue
                rowid = self.id_map[ann_idx]
                row = conn.execute(
                    "SELECT content FROM messages WHERE rowid=?",
                    (rowid,)
                ).fetchone()
                if row:
                    semantic.append(row[0])

        return "\n".join(lexical + semantic)


    def update_topic(self, user_message):
        # Lowercase input
        lower = user_message.lower()

        # Auto-categorize loosely (light filtering)
        candidates = {
            "coding": ["code", "python", "script", "function", "logic"],
            "math": ["math", "equation", "graph", "solve", "trig"],
            "ai": ["model", "prompt", "embed", "generate", "chatbot"]
        }

        topic = "general"
        for t, keys in candidates.items():
            if any(k in lower for k in keys):
                topic = t
                break

        # Append message to that topic's memory
        if topic not in self.topic_memory:
            self.topic_memory[topic] = []

        self.topic_memory[topic].append(user_message)
        self.current_topic = topic  # Just set current context
        
        
    def recall_context(self, new_msg, max_tokens=500):
        if not self.topic_memory or not self.current_topic:
            return ""

        context = self.topic_memory.get(self.current_topic, [])[-10:]
        new_embedding  = self.embedder.encode(new_msg,    convert_to_tensor=True,
                                      normalize_embeddings=True)
        last_embedding = self.embedder.encode(context[-1], convert_to_tensor=True,
                                      normalize_embeddings=True)
        sim = util.cos_sim(new_embedding, last_embedding).item()

        if sim < 0.4:
            return ""

        return "\n".join(context)

        return best_context if best_sim > 0.5 else ""
    def get_topic_context(self, force_time=False):
        if self.current_topic == "time" and not force_time:
            return ""  # Avoid injecting time context unless explicitly needed
        if self.current_topic and self.current_topic in self.topic_memory:
            return "\n".join(self.topic_memory[self.current_topic][-10:])
        return ""
        
   

