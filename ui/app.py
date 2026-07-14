import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import tkinter as tk
from tkinter import ttk
from tkinter import scrolledtext
from memory.session import SessionMemory
from prompts.prompts import PromptManager
from api.ollama import query_ollama, stream_ollama
import threading
import time
from tkinter import filedialog
from PIL import Image, ImageTk
from transformers import Blip2Processor, Blip2ForConditionalGeneration
import torch
from duckduckgo_search import DDGS
import requests
from bs4 import BeautifulSoup
import re
from fuzzywuzzy import fuzz
from datetime import datetime
import json
import random
from googleapiclient.discovery import build
import ttkbootstrap as ttk
from ttkbootstrap.constants import *
from main import APP_THEME
from vision.running_vision import VisionEngine
from search.search_engine import SearchEngine

import textwrap 
from voice.voice import VoiceEngine
from .message_handler import send_message as external_send_message
#from voice.speech import SpeechRecognizer  


#from api.chatgpt import query_chatgpt "Whenever you feel like paying"


class AnnieApp:
    
    def choose_model(self, prompt):
        system_prompt = """
    You are a smart routing agent. Your job is to choose the most suitable AI model from this list, based on the user's input.

    Available models:
    - magistral:24b → Heavy reasoning: coding, math, logic
    - qwen3:14b     → General chat, creativity, summaries
    - llama3        → Router / classifier (never shown to end-user)

    Output ONLY the model name. Do not explain or add anything else.
    """

        query = f"{system_prompt.strip()}\n\nUser input:\n\"{prompt.strip()}\"\n\nAnswer:"
        result = query_ollama(query, model="llama3").strip().lower()

        allowed_models = ["magistral:24b", "qwen3:14b"]

        # Clean and validate result
        if result in allowed_models:
            return result
        for model in allowed_models:
            if model in result:
                return model

        return "qwen3:14b"      # safest general-purpose fallback
    
    def __init__(self, root):
        self.user_id = os.getenv("ANNIE_USER_NAME", "User")
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.root = root
        self.last_greet_time = None
        from memory.session import SessionMemory
        from memory.code_indexer import CodeIndexer
        self.code_indexer = CodeIndexer()
        self.model_var = tk.StringVar(value="DefaultModel")
        self.memory = SessionMemory()
        
        self.model_var = tk.StringVar(value="auto")

        

        # build all Tk widgets (moved to separate helper)
        from ui.user_interface import init_chat
        
        init_chat(self)
        self.uploaded_file_path = None
        self.preview_window_id = None     
        self.preview_image     = None
        self.preview_images = []   # 🆕 holds per-thumbnail references
        self.preview_frame_widgets = []
        self.preview_indexes = []         # ✅ Add this line
        self.root.title("Annie")
        self.root.configure(bg="#1e1e1e")
        self.prompt_manager = PromptManager()
        self.loading = False
        self.voice = VoiceEngine(rate=1.2)
        
        # load the large-v3 checkpoint (≈11 GB FP16, 5.6 GB int8)
        #self.stt = SpeechRecognizer(
            #model_name="medium.en",           # ← new
            #wake_callback=self._wake_trigger
        #)
        #self.listening  = False                                   # mic off
        #self.root.after(200, self._check_speech)                  # poll queue

        self.loading_thread = None
        self.pending_corrections = []
        self.correction_cache_path = "correction_cache.json"
        self.correction_cache = {}
        # --- after you call load_dotenv() ------------------------------
        self.google_enabled = bool(os.getenv("GOOGLE_API_KEY") and
                                   os.getenv("GOOGLE_CSE_ID"))
        self.internet_enabled = True

        # Initialize with BLIP enabled but using lazy loading
        self.vision = VisionEngine(use_blip=True)
        self.uploaded_files = self.vision.uploaded_files   # ← FIX: prevents AttributeError
        self.is_processing = False
        # Helper to extract only the search query from LLM reply
        def extract_final_query(raw_text: str) -> str:
            match = re.search(r'"([^"]{10,})"', raw_text)
            return match.group(1).strip() if match else raw_text.strip()
        self.searcher = SearchEngine(
            google_api_key=os.getenv("GOOGLE_API_KEY"),
            google_cse_id=os.getenv("GOOGLE_CSE_ID"),
            recent_days=14,
            refine_fn=lambda q: extract_final_query(
                query_ollama(
                    f"Rewrite the following as a clean web search query only. No explanation.\n\nQuery:\n«{q}»",
                    model="llama3"
                )
            ),
            summarise_fn=lambda page: query_ollama(
                f"Summarise this page in <160 wds:\n{page}", model="llama3"
            )
        )
        
        # — DEBUG — show which provider we’ll use
        print("[Annie] Google CSE enabled :", bool(self.searcher.google_api_key))
        print("[Annie] DuckDuckGo        :", "available")
        if not (self.searcher.google_api_key and self.searcher.google_cse_id):
            print("[Annie] ⚠️  Google CSE keys missing – falling back to DuckDuckGo")
        
        
        
        self.correction_vocab = [
            "typo", "correction", "stock", "price", "news", "update", "search", "image",
            "summary", "nvidia", "tesla", "google", "microsoft", "weather", "question",
            "model", "choose", "upload", "summarize", "latest", "today", "current", "assistant"
        ]
        
        if os.path.exists(self.correction_cache_path):
            with open(self.correction_cache_path, "r") as f:
                content = f.read().strip()
                if content:
                    self.correction_cache = json.loads(content)
                else:
                    self.correction_cache = {}
        try:
            
            self.slang_map = {}

            # Load slang from JSON if exists
            if os.path.exists("slang_map.json"):
                with open("slang_map.json", "r") as f:
                    self.slang_map = json.load(f)
            else:
                # Load from seed .txt if no json exists
                try:
                    with open("slang_seed.txt", "r") as slang_file:
                        for line in slang_file:
                            if "=" in line:
                                slang, full = map(str.strip, line.split("=", 1))
                                self.slang_map[slang.lower()] = full.lower()
                    # Save new slang map for reuse
                    with open("slang_map.json", "w") as f:
                        json.dump(self.slang_map, f, indent=2)
                except FileNotFoundError:
                    self.slang_map = {}

            self.correction_vocab.extend(self.slang_map.values())

            # Vocabulary handling
            vocab_path = "vocab_custom.json"
            existing_vocab = set()
            if os.path.exists(vocab_path):
                with open(vocab_path, "r") as f:
                    existing_vocab = set(json.load(f))

            

            with open(vocab_path, "w") as f:
                json.dump(sorted(existing_vocab), f, indent=2)
        
        except Exception as e:
            print(f"[Startup Load Error] {e}")
        
        # Register cleanup on window close
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
            
    
    def on_closing(self):
        """Clean up resources before closing"""
        if hasattr(self, 'vision'):
            self.vision.cleanup()
        
        if hasattr(self, "voice"):
            self.voice.shutdown()
        
        self.root.destroy()
    
    def _check_speech(self):
         if not hasattr(self, "stt") or self.stt is None:           # STT disabled
            return
    
    def _wake_trigger(self):
        #"""
        #Called by SpeechRecognizer after it hears “hey annie”.
        #1.  Resume full-length transcription.
        #2.  Play a short chime (or TTS “I’m listening”).
        #3.  Update mic-button UI.
        #"""
        #self.stt.resume()           # start capturing speech
        #self.listening = True
        #self._refresh_mic_ui()

        # 🔊  play an audible confirmation
        #     – comment out the TTS line if you prefer a pure beep
        #self.voice.speak("I'm listening")   # ← you can change the phrase

        # optional: add a plain beep instead of TTS
        # import winsound; winsound.Beep(880, 120)   # (freq, ms)

        # small delay so Whisper is fully ready before user starts talking
        #self.root.after(300, lambda: print("[WakeTrigger] STT resumed"))
        return
    
    def _toggle_listen(self):
        """🎤 button – start/stop mic, independent of voice mute."""
        if self.listening:
            if self.stt:            # safe when STT is disabled
                self.stt.pause()
            self.listening = False
        else:
            self.stt.reset_session()
            self.stt.resume()
            self.listening = True
        self._refresh_mic_ui()

    def _check_speech(self):
        """
        Poll STT queue every 200 ms.
        • When a non-empty transcript arrives:
            1. Stop the listener.
            2. Un-mute Annie first (so TTS can play).
            3. Call send_message() exactly as if the user pressed Send.
        """
        txt = self.stt.get_text()
        if txt:
            self.user_input.delete("1.0", tk.END)
            self.user_input.insert(tk.END, txt)

            # 1️⃣  Pause STT so we return to wake-word mode
            self.stt.pause()
            self.listening = False
            self._refresh_mic_ui()

            # 2️⃣  Make sure Annie can speak the reply
            if self.voice._muted:
                self.voice.toggle_mute()

            # 3️⃣  Auto-press “Send” once the UI thread is free
            #     (small delay ensures the Text widget is updated first)
            self.root.after(50, self.send_message)

        self.root.after(200, self._check_speech)
        
    def _refresh_mic_ui(self):
        """Update mic button colour & icon to reflect listening state."""
        if hasattr(self, "mic_btn"):
            self.mic_btn.config(
                text=self.MIC_ON if self.listening else self.MIC_OFF,
                bg="#28a745" if self.listening else "#aa3333"   # green / red
            )
    
    def _wait_for_tts_done(self):
        #"""Re-arm mic only after **all** audio finished playing."""
        #if not self.voice.is_busy():              # queue empty *and* stream idle
            #if not self.listening:                # prevent double-toggle
                #self._toggle_listen()             # mutes Annie & starts STT
                #self._refresh_mic_ui()            # 🟢 lamp back to green
        #else:
            #self.root.after(200, self._wait_for_tts_done)
        return
    
   
    def maybe_greet_user(self):
        now = datetime.now()

        # Only greet if:
        # - Never greeted
        # - OR last greeting was more than 30 minutes ago
        if not self.last_greet_time or (now - self.last_greet_time).total_seconds() > 1800:
            self.display_message("Annie", f"{self.build_dynamic_greeting()} Let’s chat!")
            self.last_greet_time = now

    def model_correct_input(self, raw_input):
        input_key = raw_input.strip().lower()

        # ✅ Use cache if exists
        if input_key in self.correction_cache:
            return self.correction_cache[input_key]

        prompt = f"""
    You are a natural language fixer.

    The user might type slang, make spelling mistakes, or use shorthand. Your job is to return the **corrected version** with proper spelling and meaning, while keeping the intent intact.

    Respond with only the corrected version, no extra comments.

    Examples:

    - "whts tesla stock rn" → "What's Tesla stock right now?"
    - "nvda close price plz" → "NVIDIA closing price please"
    - "whats msfts quote today" → "What's Microsoft's quote today"
    - "can u plz tell me googl price" → "Can you please tell me Google's price"

    User input: "{raw_input}"
    Corrected:
    """
        corrected = query_ollama(prompt, model="llama3").strip()
        self.correction_cache[input_key] = corrected

        # ✅ Save updated cache
        with open(self.correction_cache_path, "w") as f:
            json.dump(self.correction_cache, f, indent=2)

        return corrected

    def get_time_context(self):

        now = datetime.now()
        hour = now.hour

        if hour < 12:
            part_of_day = "morning"
        elif 12 <= hour < 18:
            part_of_day = "afternoon"
        else:
            part_of_day = "evening"

        return {
            "timestamp": now.isoformat(),
            "date": now.strftime("%B %d, %Y"),
            "time": now.strftime("%I:%M %p"),
            "weekday": now.strftime("%A"),
            "part_of_day": part_of_day
        }
    
    def build_dynamic_greeting(self):
        time_info = self.get_time_context()
        part = time_info['part_of_day'].capitalize()
        return f"Good {part}, {self.user_id}!"
    
    def display_message(self, sender, message):
        # ─── Thread-safety guard ───────────────────────────────────
        import threading
        if threading.current_thread() is not threading.main_thread():
            self.root.after(0, lambda: self.display_message(sender, message))
            return
        # ───────────────────────────────────────────────────────────

        is_annie = sender == "Annie"
        outer = tk.Frame(self.chat_frame, bg="#1e1e1e")

        if is_annie:
            outer.pack(anchor="w", fill="x", padx=(20, 100), pady=6)
        else:
            outer.pack(anchor="e", fill="x", padx=(20, 100), pady=6)  # balanced edge spacing

        if is_annie:
            bubble = tk.Frame(
                outer,
                bg="#3a3a3a",
                padx=12,
                pady=8
            )
        else:
            bubble = tk.Frame(
                outer,
                bg="#007acc",
                padx=12,
                pady=8,
                highlightbackground="#ffffff",
                highlightthickness=1,
                borderwidth=0,
                relief="flat"
            )
        
        
        
        message_label = tk.Label(
            bubble,
            text=message,
            wraplength=self.canvas.winfo_width() - 100,
            justify="left",
            fg="#ffffff",
            bg=bubble["bg"],
            font=("Segoe UI", 11)
        )
        message_label.pack()
        
        

        

        if is_annie:
            bubble.pack(anchor="w", padx=(0, 40))
        else:
            bubble.pack(anchor="e", padx=(40, 0))  # reduced from 80 for left shift

        
        self.canvas.yview_moveto(1.0)

    
    # ── NEW: live-token streamer ─────────────────────────────────────
    def _append_stream_token(self, token: str, label: tk.Label):
        current = label.cget("text")
        label.config(text=current + token)
        self.canvas.update_idletasks()
        self.canvas.yview_moveto(1.0)
# ─────────────────────────────────────────────────────────────────
    
    # ── NEW: animated type-writer output ─────────────────────────────
    def animate_typing(self, full_text: str):
        """
        Show Annie's reply word-by-word (≈30 ms per token).
        """
        # create an empty assistant bubble, exactly like display_message()
        outer = tk.Frame(self.chat_frame, bg="#1e1e1e")
        outer.pack(anchor="w", fill="x", padx=(20, 100), pady=6)

        bubble = tk.Frame(outer, bg="#3a3a3a", padx=12, pady=8)
        bubble.pack(anchor="w", padx=(0, 40))

        label = tk.Label(
            bubble, text="", wraplength=self.canvas.winfo_width() - 100,
            justify="left", fg="#ffffff", bg="#3a3a3a", font=("Segoe UI", 11)
        )
        label.pack()

        chars = list(full_text)
        total = len(chars)

        def _tick(i=0, acc=""):
            if i >= total:
                return                               # finished
            acc += chars[i]
            label.config(text=acc)
            self.canvas.update_idletasks()
            self.canvas.yview_moveto(1.0)
            self.root.after(5, _tick, i + 1, acc)   # 30 ms cadence

        _tick()                                      # kick off
        # ────────────────────────────────────────────────────────────────

    def fuzzy_correct_words(self, text, vocab, threshold=30):
        words = text.split()
        corrected = []
        corrections = []

        for word in words:
            best_match = word
            max_score = 0
            for candidate in vocab:
                score = fuzz.ratio(word.lower(), candidate.lower())
                if score > max_score and score >= threshold:
                    best_match = candidate
                    max_score = score

            corrected.append(best_match)

            if word != best_match:
                corrections.append((word, best_match))
                if best_match not in self.correction_vocab and best_match != word:
                    self.correction_vocab.append(best_match)
                    
        self.pending_corrections = corrections
        
        if corrections:
            vocab_path = "vocab_custom.json"
            existing_vocab = set()
            if os.path.exists(vocab_path):
                with open(vocab_path, "r") as f:
                    existing_vocab = set(json.load(f))

            updated = False
            for _, best in corrections:
                if best.lower() not in existing_vocab:
                    existing_vocab.add(best.lower())
                    updated = True

            if updated:
                with open(vocab_path, "w") as f:
                    json.dump(sorted(existing_vocab), f, indent=2)

            log = "🔧 Corrections auto-added: " + ", ".join(f"{w} → {c}" for w, c in corrections)
            self.memory.add_message("system", log)

        return ' '.join(corrected)
    
    
    def clean_user_input(self, text):
        if len(text.strip().split()) == 1:
            return text.strip()

        original = text.strip()
        corrected = ""

        try:
            # 🧠 First try LLaMA correction
            corrected = self.model_correct_input(original)

            # Safety check for hallucination or echo
            if not corrected or len(corrected.split()) < 2 or corrected.strip().lower() == original.lower():
                raise ValueError("LLaMA correction uncertain")

            #Log if corrected
            if corrected.strip().lower() != original.lower():
                self.memory.add_message("system", f"[LLaMA corrected] '{original}' → '{corrected}'")

        except Exception as e:
            print(f"[Correction fallback] {e}")
            # 🛟 Fallback to slang + fuzzy
            words = original.split()
            replaced = [self.slang_map.get(w, w) for w in words]
            slang_fixed = " ".join(replaced)
            corrected = self.fuzzy_correct_words(slang_fixed, self.correction_vocab)
            self.memory.add_message("system", f"[Fuzzy fallback] '{original}' → '{corrected}'")

        return corrected
    

    
    
    def classify_intent(self, text):
        try:
            with open("intent_examples.json", "r") as f:
                intent_data = json.load(f)
        except Exception as e:
            print(f"[Intent Load Error] {e}")
            return "general_convo"

        labels = list(intent_data.keys())

        examples = "\n".join(
            f'- "{ex}" → {label}'
            for label, samples in intent_data.items()
            for ex in samples
        )

        prompt = f"""
    You are a smart classifier that tags user messages with a task intent label.

    Valid intents:
    {', '.join(labels)}

    Examples:
    {examples}

    Now classify the following message:
    "{text}"
    →
    """.strip()

        result = query_ollama(prompt, model="llama3").strip().lower()

        for label in labels:
            if label == result or label in result:
                return label
        return "general_convo"
    
    
    def add_intent_example(label, example):
        path = "intent_examples.json"
        if not os.path.exists(path):
            data = {}
        else:
            with open(path, "r") as f:
                data = json.load(f)

        if label not in data:
            data[label] = []

        if example not in data[label]:
            data[label].append(example)

        with open(path, "w") as f:
            json.dump(data, f, indent=2)
            
        if predicted_intent == "general_convo" and user_text not in intent_data.get("general_convo", []):
            self.add_intent_example("general_convo", user_text)    
    
    
    def replace_status_message(self, new_prefix, emoji="🤖"):
        self.stop_loading()
        self.display_status_message(new_prefix, emoji)
    
    
    def is_time_context_needed(self, user_input):
        """Ask LLM if time context is implied or required by user input."""
        prompt = f"""
    Does the following message imply or require awareness of current date or time?
    Respond only with "yes" or "no".

    Message: "{user_input}"
    """.strip()
        try:
            result = query_ollama(prompt, model="llama3").strip().lower()
            return "yes" in result
        except Exception as e:
            print(f"[Time Context Check Error] {e}")
            return False  # fail-safe: no injection
    
    
    def build_prompt_context(self):
        conversation = self.memory.get_history()
    
        recent_user_input = self.memory.get_latest_user_message()
        topic_context = self.memory.get_dynamic_context(recent_user_input)

        context = f"[Current Topic: {self.memory.current_topic}]\n" + topic_context
        context += "\n\n" + "\n".join(f"{msg['role']}: {msg['content']}" for msg in conversation[-10:])

        if self.is_time_context_needed(recent_user_input):
            time_info = self.get_time_context()
            context += (
                f"\n\n[Time Info]\n"
                f"- Date: {time_info['date']}\n"
                f"- Time: {time_info['time']}\n"
                f"- Weekday: {time_info['weekday']}\n"
                f"- Part of Day: {time_info['part_of_day']}\n"
            )
        
        context += (
            "\n\n[SYSTEM INSTRUCTION]\n"
            "You are allowed to retrieve context actively.\n"
            "- If the user’s question refers to recent events, uncommon tools, new models, error codes, recent news, live data, or external facts, you may search the web.\n"
            "- If the question may relate to previously uploaded code or documents, you may retrieve from memory.\n"
            "Always reason about whether additional context is needed before answering.\n"
        )
        return context
    

    def clear_conversation(self):
        """Clear the current conversation context"""
        # Keep only system messages, clear user/assistant messages
        self.memory.conversation = [msg for msg in self.memory.conversation if msg['role'] == 'system']
        # Clear topic memory
        self.memory.topic_memory = {}
        self.memory.current_topic = None
        print("[DEBUG] Conversation context cleared")
    
    def remove_file(self):
        self.vision.clear_upload()
        self.uploaded_file_path = None

        txt = self.user_input

        # 1) kill the frame widget
        if getattr(self, "preview_frame_widgets", None):
            for widget in self.preview_frame_widgets:
                try:
                    widget.destroy()
                except Exception:
                    pass
            self.preview_frame_widgets = []

        # 2) delete the window placeholder from the Text
        if getattr(self, "preview_indexes", None):
            for idx in self.preview_indexes:
                try:
                    txt.delete(idx)
                except Exception:
                    pass
            self.preview_indexes = []

        # 3) strip any leading blank lines we added
        while txt.get("1.0", "1.1") == "\n":
            txt.delete("1.0", "1.1")

        # 4) restore original size & caret
        txt.configure(height=4)        # ⬇️ shrink back to normal
        txt.mark_set("insert", "1.0")  # caret on the first line
        txt.focus_set()

    def upload_file(self):
        file_paths = self.vision.handle_upload()    # may be 1 or many
        if not file_paths:                          # user pressed Cancel
            return

        for file_path in file_paths:                # loop now runs only when we DO have files
            if file_path in self.uploaded_files:
                continue            # skip duplicates
            self.uploaded_files.append(file_path)
            ext = os.path.splitext(file_path)[1].lower()
            # (the existing thumbnail-builder lines stay right here, indented inside the loop)

        

        # --- build thumbnail widget ---------------------------------
        frame  = tk.Frame(self.user_input, bg="#000000", bd=0)
        thumb_lbl = tk.Label(frame, bg="#000000")
        thumb_lbl.pack()

        # ❌ button (appears on hover)
        close_lbl = tk.Label(
            frame, text="❌", font=("Segoe UI", 9, "bold"),
            fg="#ffffff", bg="#000000", cursor="hand2"
        )
        close_lbl.place(relx=1.0, rely=0.0, anchor="ne")
        close_lbl.place_forget()

        frame.bind("<Enter>", lambda _: close_lbl.place(relx=1.0, rely=0.0, anchor="ne"))
        frame.bind("<Leave>", lambda _: close_lbl.place_forget())
        def remove_this_file(path=file_path, frame=frame):
            if path in self.uploaded_files:
                self.uploaded_files.remove(path)
            try:
                idx = self.preview_frame_widgets.index(frame)
                frame.destroy()
                self.preview_frame_widgets.pop(idx)
                self.preview_indexes.pop(idx)
                self.preview_images.pop(idx)
                if path in self.uploaded_files:
                    self.uploaded_files.remove(path)    # ✅ always remove file too
            except Exception:
                pass

            txt.configure(height=max(4, 6 + len(self.preview_frame_widgets)))
        close_lbl.bind("<Button-1>", lambda e: remove_this_file())

        # thumbnail img or filename
        if ext in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"):
            try:
                img = Image.open(file_path)
                img.thumbnail((60, 60), Image.LANCZOS)
                preview_image = ImageTk.PhotoImage(img)

                self.preview_image = preview_image                 # 🟢 Keeps display alive
                self.preview_images.append(preview_image)          # 🟢 Prevents GC on others
                thumb_lbl.configure(image=preview_image)
            except Exception:
                thumb_lbl.configure(text=os.path.basename(file_path))
        else:
            thumb_lbl.configure(text=os.path.basename(file_path))

        # --- insert into the Text box ----------------------------------
        txt = self.user_input
        self.preview_frame_widgets.append(frame)
        self.preview_indexes.append(txt.window_create("end-1c", window=frame))
        txt.insert("end", "  ")  # horizontal spacing only
        txt.configure(height=6 + len(self.preview_frame_widgets))  # grows with each file                 # ⬆️ expand box 4 → 6 rows
        txt.focus_set()
    
    
    # place anywhere inside the class (e.g. just above show_loading)
    def _disable_inputs(self):
        """Grey-out the Send / Upload controls so the user can’t double-submit."""
        if hasattr(self, "send_button"):
            self.send_button.config(state="disabled")
        
        self.user_input.configure(height=4)   # shrink after Send

    def _enable_inputs(self):
        """Re-enable controls after the response is delivered."""
        if hasattr(self, "send_button"):
            self.send_button.config(state="normal")
        
        self.user_input.config(state="normal")
    
    def process_extracted_input(self, user_text):
        try:
            conversation = self.memory.get_history()
            prompt_context = "\n".join(f"{msg['role']}: {msg['content']}" for msg in conversation)
            full_prompt = f"{self.prompt_manager.get_prompt()}\n\n{prompt_context}\n\nAssistant:"
            selected_model = self.model_var.get()
            
            # STREAMING IMPLEMENTATION ---------------------------------
            stream = query_ollama(full_prompt, model=selected_model, stream=True)

            # ➊ build an empty assistant bubble once
            outer = tk.Frame(self.chat_frame, bg="#1e1e1e")
            outer.pack(anchor="w", fill="x", padx=(20, 100), pady=6)

            bubble = tk.Frame(outer, bg="#3a3a3a", padx=12, pady=8)
            bubble.pack(anchor="w", padx=(0, 40))

            label = tk.Label(
                bubble, text="", wraplength=self.canvas.winfo_width() - 100,
                justify="left", fg="#ffffff", bg="#3a3a3a", font=("Segoe UI", 11)
            )
            label.pack()

            buffer = []                     # collect tokens for memory
            tts_buf = ""                    # NEW – builds up speech
            word_counter = 0

            for chunk in stream:                       # Ollama streams dicts like {"response":"Ho", ...}
                if chunk.get("done"):                  # final message; ignore
                    continue
                token = chunk.get("response", "")
                if not token:
                    continue

                buffer.append(token)
                # schedule UI update on the Tk thread
                self.root.after(0, self._append_stream_token, token, label)
            
            if tts_buf.strip():
                self.voice.speak(tts_buf.strip())
            
            response = "".join(buffer)      # full reply text
            self.memory.add_message("assistant", response)
            # -----------------------------------------------------------
            
        finally:
            self.stop_loading()
    
    
    def display_status_message(self, prefix, emoji="🔎", interval=500):
        if not hasattr(self, "chat_frame"):
            return

        self.loading = True
        if hasattr(self, 'loading_bubble') and self.loading_bubble:
            self.loading_bubble.destroy()

        self.loading_bubble = tk.Frame(self.chat_frame, bg="#3a3a3a", padx=10, pady=4)
        self.loading_bubble.pack(anchor="w", padx=(20, 100), pady=(5, 5))

        self.loading_label = tk.Label(
            self.loading_bubble,
            text=f"{emoji} {prefix}",
            font=("Segoe UI", 10),
            fg="#cccccc",
            bg="#3a3a3a",
            justify="left"
        )
        self.loading_label.pack()

        self.loading_prefix = prefix
        self.loading_emoji = emoji
        self.dot_count = 0
        self.loading_interval = interval

        self.animate_status_dots()
        self.canvas.update_idletasks()
        self.canvas.yview_moveto(1.0)

    def animate_status_dots(self):
        if not self.loading:
            return
        dots = '.' * (self.dot_count % 4)
        if self.loading_label.winfo_exists():
            self.loading_label.config(text=f"{self.loading_emoji} {self.loading_prefix}{dots}")
        self.dot_count += 1
        self.root.after(self.loading_interval, self.animate_status_dots)


    def stop_loading(self):
    
        if threading.current_thread() is not threading.main_thread():
            self.root.after(0, self.stop_loading)
            return

        self.loading = False
        if hasattr(self, 'loading_bubble') and self.loading_bubble:
            self.loading_bubble.destroy()
            self.loading_bubble = None

    def show_loading(self):
        self.display_status_message("Annie is thinking", emoji="🤖")
    
    

    
AnnieApp.send_message = external_send_message
if __name__ == "__main__":
    
    root = tk.Tk()
    app = AnnieApp(root)
    
    root.mainloop()

