# ui/message_handler.py
"""
Standalone home for AnnieApp.send_message().
NO code changes – we are only relocating it.
"""

# ── REQUIRED STANDARD LIB IMPORTS ──────────────────────────
import tkinter as tk       # for widget references inside send_message
from tkinter import scrolledtext
import keyword, re      # ← NEW for syntax hilite & line-count
import threading           # for background tasks
import requests            # used in get_yahoo_price()
import json                # parsing classifier/web-summary data
from api.ollama import query_ollama, stream_ollama   # ✅ provides LLM helpers



def _fences_to_tags(txt: str) -> str:
    """
    Replace Markdown-style triple-backtick fences with
    <code lang="…"> … </code> so the UI parser keeps working
    even if the model forgets the hard-code rule.
    """
    import re                       # local import keeps globals untouched

    # opening fence: ```lang\n   →   <code lang="lang">
    def _open(m):
        lang = m.group(1) or "text"
        return f'<code lang="{lang}">'

    # 1️⃣ Classic fences (``` or ~~~)
    txt = re.sub(r"(?:```|~~~)([A-Za-z0-9_+-]*)\n", _open, txt)

    # 2️⃣ “Orphan” language lines like:
    #     **index.html**
    #     html
    #     <!DOCTYPE …
    # Treat the lone language line as a missing fence.
    txt = re.sub(
        r"\n([A-Za-z0-9_+-]{2,16})\n(?=[<\[{A-Za-z])",
        lambda m: f'\n<code lang="{m.group(1).lower()}">\n',
        txt
    )

    # 3️⃣ Any leftover fence markers (``` / ~~~ / ***) → close tag
    txt = re.sub(r"(?:```|~~~|\*\*\*)", "</code>", txt)
    
     # ── NEW: auto-close orphaned <code> blocks ───────────────────
    opens  = len(re.findall(r"<code\b",  txt, flags=re.I))
    closes = len(re.findall(r"</code>", txt, flags=re.I))
    if opens > closes:
        txt += "</code>" * (opens - closes)
    
    return txt

# ── NEW: ask an LLM whether this prompt needs live web data ───────────
def _should_search_llm(query: str) -> bool:
    """
    Return **True** when the user’s question really needs fresh / external
    information (news, prices, weather, etc.).  Uses a fast local model so
    the check is cheap (~10–20 ms).
    """
    prompt = (
        "Answer ONLY with YES or NO.\n"
        "Does the user query _require_ up-to-date information from the web?\n\n"
        f"User query:\n\"{query.strip()}\"\n"
    )
    try:
        reply = query_ollama(prompt, model="llama3").strip().lower()
        return reply.startswith("y")
    except Exception:
        # play it safe – if the classifier fails we skip the search
        return False

def send_message(self):
        # ❌ Block if we’re already handling a previous click
        if self.is_processing:
            return
        raw_input = self.user_input.get("1.0", tk.END)
        user_text = raw_input.strip()
        
        

        # ✅ clear while editable
        self.user_input.delete("1.0", tk.END)

        # 🔒 then lock input
        self.is_processing = True
        self._disable_inputs()
        
        
        
        
        file_paths = getattr(self, "uploaded_files", [])
    
        if not user_text and not file_paths:      # ← uses the list we just fixed
            self._enable_inputs()
            self.is_processing = False
            self.user_input.focus_set()  # put cursor back in box
            return

        # Process uploaded image if present using VisionEngine
        formatted_contexts = []
        image_contexts    = []
        for p in file_paths:
            ctx  = self.vision.analyze_image_context(p)
            fctx = self.vision.format_image_context_for_annie(ctx)
            image_contexts.append(ctx)
            formatted_contexts.append(fctx)
        image_context = image_contexts[0] if image_contexts else None

        # Build the message for memory and display
        if user_text and formatted_contexts:
            # User has both text and image
            memory_message = user_text + "\n\n" + "\n\n".join(formatted_contexts)
            names = ", ".join(ctx['filename'] for ctx in image_contexts)
            self.memory.add_message("user", memory_message)
            display_text  = f"{user_text}\n📎 Attached: {names}"
        
        elif user_text:
            # Just text, no image
            self.memory.add_message("user", user_text)
            display_text = user_text
        
        elif formatted_contexts:
            # Just image, no text
            both = "\n\n".join(formatted_contexts)
            self.memory.add_message("user", both)
            names = ", ".join(ctx['filename'] for ctx in image_contexts)
            display_text = f"📎 Uploaded: {names}"
    
        # Display the user's message
        self.display_message(self.user_id, display_text)
    
        # Update topic
        if user_text:
            self.memory.update_topic(user_text)
        elif image_context:
            self.memory.update_topic(f"Analyzing image: {image_context['filename']}")
    
        # Show loading
        self.show_loading()
    

         
        def get_yahoo_price(ticker: str) -> float | None:
            url = f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{ticker}?modules=price"
            try:
                data = requests.get(url, timeout=6).json()
                return data["quoteSummary"]["result"][0]["price"]["regularMarketPrice"]["raw"]
            except Exception:
                return None
        def fetch_response():
            try:
                # ✅ Retrieve relevant code chunks
                # ✅ Retrieve code and web context
                retrieved_code = self.code_indexer.search(user_text or "")
                
                
                retrieved_web  = []
                search_results = []
                if self.internet_enabled and _should_search_llm(user_text):
                    search_results = self.searcher.search(user_text, max_results=5)
                    retrieved_web  = [
                        f"[{r.title}]\n{r.summary or r.snippet}\n{r.url}"
                        for r in search_results
                    ]
                
                
                # Build prompt with image context if available
                prompt_context = self.build_prompt_context()
                if retrieved_code:
                    prompt_context = f"[Relevant Code Snippets]\n" + "\n\n".join(retrieved_code) + "\n\n" + prompt_context
                if retrieved_web:
                    prompt_context = f"[Web Search Results]\n" + "\n\n".join(retrieved_web) + "\n\n" + prompt_context
                
            
                if image_context:
                    has_text = image_context.get('text_content') and image_context['text_content'] != "[Image uploaded]"
                    has_description = image_context.get('descriptions') and not any(
                        "cannot determine" in desc or "analysis unavailable" in desc 
                        for desc in image_context['descriptions']
                    )

                    if not has_text and not has_description:
                        analysis_prompt = """
                The user has uploaded an image, but I was unable to analyze its contents properly.
                Please acknowledge this and ask the user to describe what they see or what they need help with.
                Do not make up or hallucinate any details about the image.
                """
                    else:
                        analysis_prompt = (
                            "SYSTEM:\n"
                            "First, reason step-by-step about what the image shows, then answer briefly.\n\n"
                            + self.vision.get_image_analysis_prompt(image_context)
                        )

                    # Append image prompt even if text is present
                    prompt_context = f"{analysis_prompt}\n\n{prompt_context}"
    
                if image_context:                                  # <- ALWAYS add a hint if a picture was sent
                    desc = image_context["descriptions"][0]
                    prompt_context = (
                        f"The user has attached an image that looks like: {desc}.\n"
                        f"Please answer their question using the image information.\n\n"
                        + prompt_context
                    )   
                conversation = self.memory.get_history()


                # 1️⃣ add step-by-step to every reply
                reasoning_header = (
                    "SYSTEM:\n"
                    # 1️⃣ hidden thinking
                    "Think step-by-step INSIDE <think> … </think> tags so the UI can hide it.\n"
                    # 2️⃣ public reply
                    "After </think>, write the final answer that the user will read/hear.\n\n"
                    # 3️⃣ *hard* code-format rule
                    """\
                        Below are **mandatory** formatting rules for every code block .

                        1. Open with:  <code lang="LANG">
                        2. Close with: </code>
                        3. Replace any ``` or ~~~ with the tags above.
                        4. Do **not** add extra newlines immediately after <code> or before </code>.
                        5. Do **not** think about the code, outline the code to the user prompt INSIDE <think> … </think>, and then print the code for the prompt with the other rules above.

                        Example you must mimic:
                        User: show quicksort in python
                        Assistant: Here’s quicksort:

                        <code lang="python">
                        def quicksort(arr):
                            if len(arr) <= 1:
                                return arr
                            pivot = arr[len(arr) // 2]
                            left  = [x for x in arr if x < pivot]
                            mid   = [x for x in arr if x == pivot]
                            right = [x for x in arr if x > pivot]
                            return quicksort(left) + mid + quicksort(right)
                        </code>

                        End of example. Apply the exact pattern to every code block in your reply.
                        """
                )

                # 2️⃣ …but soften it if the user explicitly asked for super-short output
                if any(x in user_text.lower() for x in ("tl;dr", "summary only", "short answer")):
                    reasoning_header = ""   # let brevity win
                
                
                
                format_rules = """
                <SYSTEM:FORMAT>
                1. Wrap hidden reasoning inside <think> … </think>.
                2. Wrap every code block **exactly** like:
                   <code lang="python">
                   # code
                   </code>
                   (Replace any ``` , ~~~ or bare language lines with these tags.)
                3. Never write code outside <code> tags.
                </SYSTEM:FORMAT>
                """

                full_prompt = (
                    f"{self.prompt_manager.get_prompt()}\n\n"
                    f"You are chatting with {self.user_id}. {prompt_context}\n\n"
                    f"{reasoning_header}\n\n"
                    f"{format_rules}\n\n"
                    "Assistant:"
                )
            
                # Model selection
                manual_choice = self.model_var.get()
                # Image → force a stronger model unless the user explicitly picked one
                if image_context and manual_choice == "auto":
                    selected_model = "qwen3:14b"
                elif manual_choice == "auto":
                    selected_model = self.choose_model(user_text)
                else:
                    selected_model = manual_choice
                if manual_choice == "auto":
                    # For image analysis, use appropriate model based on content type
                    if image_context:
                        content_type = image_context.get("content_type", "general_image")
                        if content_type == "code":
                            selected_model = "magistral:24b"
                        elif content_type in ["error_message", "screenshot", "data_visualization"]:
                            selected_model = "qwen3:14b"
                        else:
                            selected_model = self.choose_model(user_text or "analyze this image")
                    else:
                        selected_model = self.choose_model(user_text)
                else:
                    selected_model = manual_choice
            
            
                
                # ── STREAMING IMPLEMENTATION ──────────────────────────
                stream = stream_ollama(full_prompt, model=selected_model)

                # ➊ build an *empty* assistant bubble once
                outer = tk.Frame(self.chat_frame, bg="#1e1e1e")
                outer.pack(anchor="w", fill="x", padx=(20, 100), pady=6)

                bubble = tk.Frame(outer, bg="#3a3a3a", padx=12, pady=8)
                bubble.pack(anchor="w", padx=(0, 40))
                
                reasoning_frame = tk.Frame(bubble, bg="#3a3a3a")
                reasoning_frame.pack(anchor="w", fill="x")
                reason_var = tk.StringVar(value="")
                toggle_btn = tk.Label(
                    reasoning_frame,
                    text="▲ Reasoning",
                    fg="#aaaaaa",
                    bg="#3a3a3a",
                    cursor="hand2",
                    font=("Segoe UI", 9, "italic"),
                )
                toggle_btn.pack(anchor="w", pady=(4, 0))
                toggle_btn.bind("<Button-1>", lambda e: _toggle_reason())

                reason_label = tk.Label(
                    reasoning_frame,
                    textvariable=reason_var,
                    font=("Segoe UI", 10),
                    fg="#cccccc",
                    bg="#3a3a3a",
                    wraplength=self.canvas.winfo_width() - 120,
                    justify="left",
                )
                reason_label.pack(anchor="w", pady=(2, 0))

                label = tk.Label(
                    bubble, text="",
                    wraplength=self.canvas.winfo_width() - 100,
                    justify="left", fg="#ffffff", bg="#3a3a3a",
                    font=("Segoe UI", 11)
                )
                label.pack()
                code_text  = None   # points to ScrolledText once a ``` fence opens
                in_code    = False  # True while inside a fenced code block
                
                

                def _toggle_reason():
                    if reason_label.winfo_viewable():
                        reason_label.pack_forget()
                        toggle_btn.config(text="▼ Reasoning")
                    else:
                        reason_label.pack(anchor="w", pady=(2, 0))
                        toggle_btn.config(text="▲ Reasoning")

                
                # ──────────────────────────────────────────────────────────────

                buffer     = []        # final answer tokens
                tts_buf    = ""        # sentence buffer for speech
                reason_buf = ""        # running chain-of-thought
                in_think   = False     # between <think> … </think>
                first_char_sent = False
                
                tail      = "" 

                for chunk in stream:
                    # 1️⃣ normalise bytes / dict  → plain str
                    if isinstance(chunk, (bytes, bytearray)):
                        chunk = chunk.decode("utf-8", errors="ignore")
                    if isinstance(chunk, dict):
                        if chunk.get("done"):
                            continue
                        chunk = chunk.get("response", "")
                    token = _fences_to_tags(str(chunk))

                    # 2️⃣ prepend the 10-char tail from last round so we can
                    #     detect tags that were split across chunks
                    combined = tail + token              # may span across chunks
                    tail     = combined[-10:]                    # save new tail for next iter

                    if not token:
                        continue
                    # NEW – kill the “Annie is thinking” bubble as soon as we see a character
                    if not first_char_sent:
                        self.stop_loading()
                        first_char_sent = True

                    
                    # strip and flip the flag in one pass
                    # ── robust OPEN-tag detection (handles split tokens) ─────────────
                    open_pos  = combined.lower().find("<think>")
                    if open_pos != -1 and not in_think:
                        in_think = True

                        # remove everything up to, and including, the tag
                        if "<think>" in token:
                            token = token.split("<think>", 1)[1]            # tag sits in this chunk
                        else:
                            # tag started in the tail -> cut the remaining chars of the tag
                            cut = len("<think>") - (len(tail) - open_pos)
                            token = token[cut:]
                    close_pos = combined.lower().find("</think>")
                    if close_pos != -1 and in_think:
                        # cut text *after* the closing tag should stay visible
                        if "</think>" in token:
                            token = token.split("</think>", 1)[1]
                        else:
                            # tag ends in the next chunk; everything here is still hidden
                            seg = ""
                        in_think = False

                    if in_think:
                        reason_buf += token
                        # live-update the Reasoning label
                        self.root.after(
                            0,
                            lambda t=reason_buf: (
                                reason_var.set(t.strip()),          # update text
                                self.canvas.update_idletasks(),     # refresh layout ⭢ NOW
                                self.canvas.yview_moveto(1.0)       # auto-scroll to bottom
                            )
                        )
                        continue        # skip chat-bubble & TTS here
                    # normal answer branch ----------------------------------
                    # ▸ NEW – break this chunk into pieces at each ```
                    segments = re.split(r"(<\/?code[^>]*>)", token)
                    for seg in segments:
                        if not seg:
                            continue
                        if seg.lstrip().lower().startswith("<code"):
                            in_code = True            # flip open/close
                            
                        

                            if in_code:                    # opening fence
                                # build a scrollable code pane once
                                
                                # build a scrollable, auto-resizing code pane once
                                code_frame = tk.Frame(bubble, bg="#262626")
                                code_frame.pack(fill="x", pady=(6, 4))

                                # tiny copy button
                                copy_btn = tk.Button(
                                    code_frame, text="📋 Copy",
                                    font=("Segoe UI", 8, "bold"),
                                    bg="#444", fg="#fff", relief=tk.FLAT,
                                    command=lambda w=None: (
                                        self.root.clipboard_clear(),
                                        self.root.clipboard_append(code_text.get("1.0", "end-1c"))
                                    )
                                )
                                copy_btn.pack(anchor="ne", padx=4, pady=2)

                                # --- the code widget plus BOTH scrollbars -------------
                                # --- compact dual-scroll layout -------------
                                # a) inner frame = text + V-scroll
                                inner = tk.Frame(code_frame, bg="#262626")
                                inner.pack(fill="both", expand=True)

                                vbar = tk.Scrollbar(
                                    inner, orient="vertical",
                                    width=6,                 # slimmer track
                                    troughcolor="#1e1e1e",   # match Annie’s dark BG
                                    bg="#555",               # thumb colour
                                    activebackground="#777", relief="flat", bd=0
                                )
                                vbar.pack(side="right", fill="y")

                                code_text = tk.Text(
                                    inner,
                                    height=4,
                                    wrap="none",
                                    font=("Consolas", 10),
                                    bg="#262626", fg="#d0d0d0",
                                    insertbackground="#d0d0d0",
                                    relief=tk.FLAT, borderwidth=0,
                                    yscrollcommand=vbar.set,
                                )
                                code_text.pack(side="left", fill="both", expand=True)
                                vbar.config(command=code_text.yview)

                                # b) bottom frame = H-scroll only (small slider style)
                                hbar = tk.Scrollbar(
                                    code_frame, orient="horizontal",
                                    width=6,
                                    troughcolor="#1e1e1e",
                                    bg="#555", activebackground="#777",
                                    relief="flat", bd=0,
                                )
                                hbar.pack(side="bottom", fill="x")
                                hbar.config(command=code_text.xview)
                                code_text.configure(xscrollcommand=hbar.set)

                                # colour tags (same as before)
                                code_text.tag_config("kw",  foreground="#00dcdc")
                                code_text.tag_config("str", foreground="#ffb86c")
                                code_text.tag_config("com", foreground="#888888")

                                # helper constants
                                MAX_ROWS   = 40
                                MAX_COLS   = 120   # don’t let it sprawl indefinitely
                                

                                # ── helper: grow + colour one token at a time ────────────
                                kw  = set(keyword.kwlist)   # builtin python keywords
                                str_pat   = re.compile(r"(['\"])(?:\\.|[^\\])*?\1")
                                comm_pat  = re.compile(r"#.*?$")

                                

                                def _append_code(tok: str):
                                    """Insert token, colour it, and resize widget both ways."""
                                    # 1) insert new text
                                    code_text.insert("end", tok)

                                    # 2) syntax colour *only the current line*
                                    line_start = "end-%dc linestart" % len(tok)
                                    line_end   = "end"
                                    line_txt   = code_text.get(line_start, line_end)

                                    # clear old tags on that line
                                    for tag in ("kw", "str", "com"):
                                        code_text.tag_remove(tag, line_start, line_end)

                                    # comments
                                    for m in re.finditer(r"#.*?$", line_txt):
                                        s, e = f"{line_start}+{m.start()}c", f"{line_start}+{m.end()}c"
                                        code_text.tag_add("com", s, e)
                                    # strings
                                    for m in re.finditer(r"(['\"])(?:\\.|[^\\])*?\1", line_txt):
                                        s, e = f"{line_start}+{m.start()}c", f"{line_start}+{m.end()}c"
                                        code_text.tag_add("str", s, e)
                                    # keywords
                                    for w in re.finditer(r"\b\w+\b", line_txt):
                                        if w.group(0) in keyword.kwlist:
                                            s, e = f"{line_start}+{w.start()}c", f"{line_start}+{w.end()}c"
                                            code_text.tag_add("kw", s, e)

                                    # 3) auto-resize rows
                                    total_lines = int(code_text.index("end-1c").split(".")[0])
                                    new_height  = min(max(total_lines, 4), MAX_ROWS)
                                    if new_height != int(code_text.cget("height")):
                                        code_text.configure(height=new_height)

                                    # 4) auto-resize cols (use longest line length so far)
                                    longest = max((len(l) for l in code_text.get("1.0", "end-1c").splitlines()),
                                                default=0)
                                    new_width = min(max(longest + 2, 40), MAX_COLS)
                                    if new_width != int(code_text.cget("width")):
                                        code_text.configure(width=new_width)
                                    if new_width != int(code_text.cget("width")):
                                        code_text.configure(width=new_width)

                                    code_text.see("end")
                                    self.canvas.update_idletasks()
                                    self.canvas.yview_moveto(1.0)

                                # colour styles
                                code_text.tag_config("kw",  foreground="#00dcdc")  # cyan
                                code_text.tag_config("str", foreground="#ffb86c")  # orange
                                code_text.tag_config("com", foreground="#888888")  # gray
                                
                                
                                # -- NEW: move the Reasoning toggle *below* the code box -------
                                
                                seg = ""          # eat the <code> tag so it never shows
                                continue          # go to next segment
                                
                        if seg.lstrip().lower().startswith("</code"):
                            in_code = False
                            # always skip the ``` fence itself (and any “python” tag)
                            seg = ""            # eat the fence; nothing should hit UI/TTS
                            continue
                    

                    if in_code:
                        buffer.append(seg)                          # keep for memory
                        self.root.after(0, lambda t=seg: _append_code(t))
                        continue
                    # ── normal answer branch (spoken & shown) ─────────────────
                    buffer.append(seg)
                    # send the whole segment in one go – avoids thousands of tiny GUI updates
                    self.root.after(0, self._append_stream_token, seg, label)

                    tts_buf += seg
                    if any(punct in seg for punct in (".", "!", "?", "\n")) and tts_buf.strip():
                        self.voice.speak(tts_buf.strip())
                        tts_buf = ""
                    



                # speak anything left over (last sentence had no punctuation)
                if tts_buf.strip():
                    self.voice.speak(tts_buf.strip())
                    
                self._wait_for_tts_done()
                # ── Fallback: model forgot the </think> tag ───────────────────
                if in_think:                       # we reached EOF still inside <think>
                    in_think = False               # close it forcibly
                    buffer.append(reason_buf)      # make hidden text visible
                    self.root.after(0, self._append_stream_token, reason_buf, label)
                    
                # >>> NEW: close any dangling <code> so the next text is *outside* the box
                if in_code:
                    in_code = False
                    buffer.append("</code>")
                response = "".join(buffer)          # full text
                
                self.memory.add_message("assistant", response)
                # ──────────────────────────────────────────────────────

            finally:
                self.stop_loading()                # existing line
                self._enable_inputs()              # NEW – turn buttons / textbox back on
                self.is_processing = False         # NEW – allow the next Send

        threading.Thread(target=fetch_response).start()

            

        self.root.update()
        self.uploaded_files.clear()  
         # Clear the inline-preview & reset box height
        self.remove_file()