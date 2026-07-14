# REPLACE WITH
"""
vision/running_vision.py
-------------------------------------------------
Single-package vision helper that shells out to
`ollama run llava:13b` for both captioning *and*
lightweight OCR.  No transformers, BLIP, or
pytesseract required.

Public API (unchanged):
    • extract_text_from_image(path)  → str
    • analyze_image_context(path)    → dict
    • format_image_context_for_annie(ctx) → str
    • handle_upload() → list[str]
    • clear_upload()
    • cleanup()

These names match the calls already used in
ui/message_handler.py and app.py, so nothing else
breaks.
"""

from tkinter import filedialog
from PIL import Image
import pytesseract, shutil            # 🆕 OCR
import subprocess, os, PyPDF2, chardet
from memory.code_indexer import CodeIndexer


class VisionEngine:
    def __init__(self, *_, **__):
        """
        Accepts any ignored positional / keyword args so that
        existing `VisionEngine(use_blip=True)` instantiation
        keeps working.
        """
        self.uploaded_files: list[str] = []
        self.current_file_paths: list[str] = []
        # ── locate Tesseract ------------------------------------------------
        local  = os.path.join(os.path.dirname(__file__), "tesseract", "tesseract.exe")
        system = shutil.which("tesseract")
        pytesseract.pytesseract.tesseract_cmd = local if os.path.isfile(local) else system

    # ────────────────────────────────────────────
    # private helpers
    # ────────────────────────────────────────────
    def _caption(self, image_path: str, max_chars: int = 400) -> str:
        """
        Ask Ollama-LLaVA-13B to describe / read the image.
        Returns ≤ *max_chars* or a placeholder on failure.
        """
        prompt = f"Describe this image:\n{image_path}"
        try:
            out = subprocess.run(
                ["ollama", "run", "llava:13b", prompt],
                capture_output=True, text=True, encoding="utf-8",  # ← key line
                errors="replace",                                  # swaps bad bytes
                check=True, timeout=300
            )
            return (out.stdout or "").strip()[:max_chars] or "[Image uploaded]"
        except Exception as e:
            print("[Vision] Ollama call failed →", e)
            return "[Image uploaded]"

    # public  ────────────────────────────────────
    def extract_text_from_image(self, image_path):
        return self._caption(image_path)

    def analyze_image_context(self, path: str) -> dict:
        """
        Build a structured summary of *any* file the user picks:
        - Images  → dimensions + caption/OCR
        - PDFs    → first three pages of text
        - Code    → raw text (trimmed)
        - Other   → filename only
        """
        print(f"[Vision] Analyzing: {path}")
        ext = os.path.splitext(path)[1].lower()

        # ── 1) PDF ───────────────────────────────────────────────
        if ext == ".pdf":
            ctx = {
                "filename": os.path.basename(path),
                "path": path,
                "content_type": "pdf",
                "descriptions": ["PDF document uploaded"],
            }
            try:
                reader = PyPDF2.PdfReader(open(path, "rb"))
                first = [p.extract_text() or "" for p in reader.pages[:3]]
                ctx["text_content"] = ("\n".join(first).strip() or "[Empty PDF]")[:4000]
            except Exception as e:
                ctx["error"] = f"PDF read failed: {e}"
            return ctx

        # ── 2) Code / plain-text files ──────────────────────────
        code_exts = {
            ".py", ".js", ".ts", ".java", ".cpp", ".c", ".cs",
            ".rb", ".go", ".rs", ".php", ".html", ".css",
            ".json", ".md", ".yml", ".yaml", ".txt"
        }
        if ext in code_exts:
            ctx = {
                "filename": os.path.basename(path),
                "path": path,
                "content_type": "code_file",
                "descriptions": ["Code / text file uploaded"],
            }
            try:
                raw = open(path, "rb").read()
                enc = chardet.detect(raw)["encoding"] or "utf-8"
                ctx["text_content"] = raw.decode(enc, errors="ignore")[:4000]
                self.app.code_indexer.add_file(path)
            except Exception as e:
                ctx["error"] = f"File read failed: {e}"
            return ctx

        # ── 3) Regular image ───────────────────────────────────
        try:
            img = Image.open(path)
            w, h = img.size
            caption = self._caption(path)
            ocr_txt  = self._ocr(path) 
            ctx = {
                "filename": os.path.basename(path),
                "path": path,
                "dimensions": f"{w}x{h}",
                "mode": img.mode,
                "descriptions": [caption] if caption != "[Image uploaded]" else
                                ["Image uploaded – visual analysis pending"],
            }
            # simple content-type heuristics
            low = caption.lower()
            if any(k in low for k in ("traceback", "exception", "error")):
                ctx["content_type"] = "error_message"
            elif any(k in low for k in ("chart", "graph", "plot", "diagram")):
                ctx["content_type"] = "data_visualization"
            elif any(k in low for k in ("screenshot", "window", "terminal", "cli")):
                ctx["content_type"] = "screenshot"
            else:
                ctx["content_type"] = "general_image"

            if ocr_txt:
                ctx["text_content"] = ocr_txt          # prefer crisp OCR
            elif caption and caption != "[Image uploaded]":
                ctx["text_content"] = caption
            return ctx

        except Exception as e:
            return {
                "filename": os.path.basename(path),
                "path": path,
                "error": f"Image analyse failed: {e}"
            }
    
    
    # REPLACE WITH  (add exactly once)
    def get_image_analysis_prompt(self, context):
        """
        Return a short follow-up prompt for Annie based on the detected
        content_type.  Keeps the assistant on-topic and prevents unwanted
        code reviews.
        """
        table = {
            "code": """
    The user sent an *image* that contains code.
    ① Briefly describe what language / file it seems to be.
    ② **Do NOT** review or critique unless they explicitly ask.
    Ask a clarifying question if they might need deeper help.""",
            "code_file": """
    The user uploaded one or more code / text *files*.
    ① Say what kind of file(s) they are (name, language, ~lines).
    ② **Do NOT** review or critique unless requested.""",
            "error_message": """
    Screenshot shows an *error / traceback*.
    Explain what the error means and give clear steps to fix it.""",
            "screenshot": """
    General UI / screenshot.  Offer to answer questions or clarify what is shown.""",
            "data_visualization": """
    Chart/graph uploaded.  Summarise the trend and key take-aways.""",
            "general_image": """
    General image.  Politely ask what help the user needs with it."""
        }
        return table.get(context.get("content_type", "general_image"), table["general_image"])
    
    
    def format_image_context_for_annie(self, ctx: dict) -> str:
        """Compact one-liner summary fed into Annie’s prompt."""
        parts = [f"[Uploaded: {ctx['filename']}]"]

        if ctx.get("text_content"):
            parts.append(f"[Extracted text: {ctx['text_content']}]")

        if ctx.get("descriptions"):
            parts.append(f"[Image shows: {ctx['descriptions'][0]}]")

        type_map = {
            "error_message": "[Content type: Error message]",
            "screenshot":    "[Content type: Screenshot]",
            "data_visualization": "[Content type: Data visualization]",
            "code_file":     "[Content type: Code / text file]",
            "general_image": "[Content type: General image]",
        }
        parts.append(type_map.get(ctx.get("content_type", ""), ""))

        return "\n".join(filter(None, parts))

    # ────────────────────────────────────────────
    # file-picker helpers (UI layer depends on these)
    # ────────────────────────────────────────────
    def handle_upload(self) -> list[str]:
        paths = filedialog.askopenfilenames(filetypes=[
            ("Images", "*.png;*.jpg;*.jpeg;*.gif;*.bmp;*.webp"),
            ("PDF",    "*.pdf"),
            ("Code",   "*.py;*.js;*.ts;*.java;*.cpp;*.c;*.cs;*.rb;*.go;*.rs;*.php;*.html;*.css"),
            ("Text",   "*.txt;*.md;*.json;*.yml;*.yaml"),
            ("All files", "*.*"),
        ])
        self.current_file_paths = list(paths)
        return self.current_file_paths

    def clear_upload(self):
        self.current_file_paths = []

    def cleanup(self):  # kept for API symmetry
        pass
    
    
    def _ocr(self, image_path: str, max_chars: int = 800) -> str:
        """
        High-accuracy OCR pass with Tesseract.
        Returns trimmed UTF-8 text or "" on failure.
        """
        try:
            txt = pytesseract.image_to_string(Image.open(image_path))
            return (txt or "").strip()[:max_chars]
        except Exception:
            return ""