from __future__ import annotations

"""ui/user_interface.py

All chat‑UI construction for Annie lives here so `app.py` can stay focused on
logic.  This file contains a single helper – `init_chat(app)` – which attaches
all Tk widgets to the passed‑in `AnnieApp` **instance**.

Example
-------
>>> from ui.user_interface import init_chat
>>> app = AnnieApp(root)
>>> init_chat(app)
"""

import tkinter as tk
from tkinter import filedialog
from tkinter import ttk        # ← NEW, provides ttk.Combobox / Scrollbar
from ttkbootstrap import Style                     # keep
from ttkbootstrap.constants import *               # keep
from main import APP_THEME
from PIL import Image, ImageTk         



# ----------------------------------------------------------------------
# public helper
# ----------------------------------------------------------------------

def init_chat(app: "AnnieApp" ) -> None:  # forward‑ref type hint keeps mypy happy
    """Builds the full chat UI onto an existing *app* instance.

    The code is verbatim from the old `AnnieApp.init_chat_ui`.  We rely on
    attributes that `app.__init__` already sets (self.root, self.user_input,
    self.display_message, etc.).  No return value – widgets are attached
    directly to *app*.
    """

    root = app.root  # convenience alias

    # ------------------------------------------------------------------
    # window basics
    # ------------------------------------------------------------------
    root.geometry("1000x700")
    root.configure(bg="#1e1e1e")
    root.grid_rowconfigure(1, weight=1)
    root.grid_columnconfigure(0, weight=1)

    # ------------------------------------------------------------------
    # header bar (title + model dropdown)
    # ------------------------------------------------------------------
    header = tk.Frame(root, bg="#1e1e1e")
    header.pack(fill=tk.X, pady=10, padx=20)

    tk.Label(header, text="Annie", font=("Segoe UI", 18, "bold"), fg="#ffffff", bg="#1e1e1e").pack(side=tk.LEFT)

    style = Style(theme=APP_THEME)  

    

    style.configure(
        "TCombobox",
        foreground="#ffffff",
        background="#2b2b2b",
        fieldbackground="#2b2b2b",
        selectbackground="#007acc",
        selectforeground="#ffffff",
        bordercolor="#007acc",
        arrowcolor="#ffffff",
        relief="flat",
        padding=6,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", "#2b2b2b")],
        foreground=[("readonly", "#ffffff")],
        background=[("readonly", "#2b2b2b")],
    )
    
    
    def _toggle_voice():
        muted = app.voice.toggle_mute()          # flip the flag inside VoiceEngine
        mute_btn.config(text="🔇" if muted else "🔈")

    mute_btn = tk.Button(
        header,
        text="🔈",                               # starts un-muted
        font=("Segoe UI", 12, "bold"),
        bg="#444",
        fg="#ffffff",
        relief=tk.FLAT,
        padx=10,
        command=_toggle_voice,
    )
    # U+20E0 = “COMBINING ENCLOSING CIRCLE SLASH”  → overlays a slash
    MIC_ON  = "🎤"
    MIC_OFF = "🔕"        # mic with slash

    def _toggle_mic():
        app._toggle_listen()                    # flip listening flag
        mic_btn.config(text=MIC_ON if app.listening else MIC_OFF)

    #mic_btn = tk.Button(
        #header,
        #text=MIC_OFF,                           # start *disabled*
        #font=("Segoe UI", 12, "bold"),
        #bg="#444", fg="#ffffff",
        #relief=tk.FLAT, padx=10,
        #command=_toggle_mic,
    #)
    #mic_btn.pack(side=tk.RIGHT, padx=(10, 0))   # stays at far-right
    #app.mic_btn   = mic_btn
    #app.MIC_ON    = MIC_ON
    #app.MIC_OFF   = MIC_OFF

    # existing TTS-mute button (unchanged)
    mute_btn.pack(side=tk.RIGHT, padx=(10, 0))
    
    
    model_dropdown = ttk.Combobox(
        header,
        textvariable=app.model_var,
        values=[
            "auto",
            "magistral:24b",
            "qwen3:14b",
            "llama3",          # keep visible only if you ever want to test the router
        ],
        state="readonly",
        width=25,
        style="TCombobox",
    )
    model_dropdown.pack(side=tk.RIGHT)

    tk.Label(header, text="Model:", fg="#ffffff", bg="#1e1e1e").pack(side=tk.RIGHT, padx=(0, 5))

    # ------------------------------------------------------------------
    # greeting banner
    # ------------------------------------------------------------------
    greeting_frame = tk.Frame(root, bg="#1e1e1e")
    greeting_frame.pack(pady=(20, 10))

    tk.Label(
        greeting_frame,
        text="Hey! I'm Annie. Let's get started.",
        font=("Segoe UI", 26, "bold"),
        fg="#ffffff",
        bg="#1e1e1e",
    ).pack()

    tk.Label(
        greeting_frame,
        text="What can I help with?",
        font=("Segoe UI", 20),
        fg="#aaffcc",
        bg="#1e1e1e",
    ).pack()

    # ------------------------------------------------------------------
    # scrollable chat canvas
    # ------------------------------------------------------------------
    chat_container = tk.Frame(root, bg="#1e1e1e")
    chat_container.pack(fill=tk.BOTH, expand=True, padx=20, pady=(0, 10))

    app.canvas = tk.Canvas(chat_container, bg="#1e1e1e", highlightthickness=0)
    scrollbar = ttk.Scrollbar(chat_container, orient="vertical", command=app.canvas.yview)
    app.canvas.configure(yscrollcommand=scrollbar.set)

    scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
    app.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    # frame inside canvas
    app.chat_frame = tk.Frame(app.canvas, bg="#1e1e1e")
    app.canvas_window = app.canvas.create_window((0, 0), window=app.chat_frame, anchor="nw")
    spacer = tk.Label(app.chat_frame, text="", font=("Segoe UI", 1), bg="#1e1e1e")
    spacer.pack()
    app.canvas.update_idletasks()
    app.canvas.configure(scrollregion=app.canvas.bbox("all"))

    # auto‑stretch bubbles when window resizes
    def _resize_canvas(event):
        app.canvas.itemconfig(app.canvas_window, width=event.width)
    app.canvas.bind("<Configure>", _resize_canvas)

    def _update_scroll(event):
        app.canvas.configure(scrollregion=app.canvas.bbox("all"))
    app.chat_frame.bind("<Configure>", _update_scroll)

    def _update_wrap(event):
        for frame in app.chat_frame.winfo_children():
            for bubble in frame.winfo_children():
                for label in bubble.winfo_children():
                    if isinstance(label, tk.Label):
                        label.config(wraplength=event.width - 100)
    app.canvas.bind("<Configure>", _update_wrap)

    app.maybe_greet_user()  # reusable logic from AnnieApp

    
        # ------------------------------------------------------------------
    # input bar (textbox + upload + send)
    # ------------------------------------------------------------------
    input_frame = tk.Frame(root, bg="#1e1e1e")
    input_frame.pack(fill=tk.X, padx=10, pady=10)

    
    
    # ------------------------------------------------------------------
    # input bar (textbox + upload + send)
    # ------------------------------------------------------------------

    
    input_frame.pack(fill=tk.X, padx=10, pady=10)

    app.user_input = tk.Text(
        input_frame,
        font=("Segoe UI", 13),
        bg="#2b2b2b",
        fg="#ffffff",
        insertbackground="#ffffff",
        relief=tk.FLAT,
        height=4,
        wrap=tk.WORD,
    )
    app.user_input.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(5, 5))
    
    
    def _on_enter(event):
        app.send_message()
        return "break"      # prevents newline insertion

    def _on_shift_enter(event):
        app.user_input.insert(tk.INSERT, "\n")
        return "break"

    def _auto_resize_input(event=None):
        """
        Resize the typing box dynamically, but never shrink below
        6 rows while an inline-preview is showing.
        """
        widget = app.user_input
        lines  = int(widget.index("end-1c").split(".")[0])

        # keep at least 6 rows if a preview frame exists
        min_rows = 6 if getattr(app, "preview_frame_widget", None) else 4

        widget.config(height=max(min(lines, 10), min_rows))

    app.user_input.bind("<Return>",        _on_enter)
    app.user_input.bind("<Shift-Return>",  _on_shift_enter)
    app.user_input.bind("<KeyRelease>",    _auto_resize_input)
 

    # --- upload button ------------------------------------------------



    tk.Button(
        input_frame,
        text="📷 Upload",
        font=("Segoe UI", 12, "bold"),
        bg="#444",
        fg="#ffffff",
        command=app.upload_file,
        relief=tk.FLAT,
        padx=20,
        pady=6,
    ).pack(side=tk.LEFT, padx=(0, 5))

    # --- send button --------------------------------------------------
    app.send_button = tk.Button(
        input_frame,
        text="Send",
        font=("Segoe UI", 12, "bold"),
        bg="#007acc",
        fg="#ffffff",
        activebackground="#005f99",
        relief=tk.FLAT,
        padx=20,
        pady=6,
        command=app.send_message,
    )
    app.send_button.pack(side=tk.RIGHT, padx=(5, 10))

    
