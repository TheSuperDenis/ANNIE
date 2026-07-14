"""
Pure-Whisper speech recogniser for Annie.
•  Wake word (“hey annie” / “annie”) arms the mic
•  After you finish talking, the full sentence is pushed to .get_text()
"""

import threading, queue, time
import numpy as np
import sounddevice as sd
import torch, whisper
from silero_vad import load_silero_vad      # ← NEW


WAKE_WORDS = ("hey annie", "annie")        # case-insensitive

# deterministic, no creative guessing
WHISPER_CFG = dict(
    temperature=0.0,
    beam_size=1,
    no_speech_threshold=0.3,
    condition_on_previous_text=False,
)


class SpeechRecognizer:
    """Background 16-kHz mic listener → text queue."""

    def __init__(self, model_name: str = "base.en", wake_callback=None):
        # ── load Whisper ────────────────────────────────────────────
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.whisper = whisper.load_model(model_name, device=self.device)

        # ── runtime knobs ───────────────────────────────────────────
        self.sr          = 16_000          # sample-rate
        self.chunk_sec   = 4096 / self.sr           # 0.5-s frames
        self._SILENCE_MAX = 4              # 3×0.5 s = 1.5 s pause ⇒ flush
        # NEW – tiny GPU/CPU VAD (prob ∈ [0,1])
        self.vad           = load_silero_vad()   # API has no kwargs
        self.vad = self.vad.to(self.device)      # move model to CPU/GPU
        self._VAD_THRESH   = 0.55          # prob > 0.55 → treat as speech

        # duplicate-chunk tracker (helps kill “thank you” loops)
        self._prev_txt     = ""


        # ── state ---------------------------------------------------
        self._audio_q  = queue.Queue()
        self._text_q   = queue.Queue()
        self._buf_text = ""                # accumulates one utterance
        self._silence_ticks = 0
        self._armed    = False             # True ⇢ listening for a command
        self._alive    = True
        self._wake_cb  = wake_callback

        # ── threads -------------------------------------------------
        threading.Thread(target=self._mic,   daemon=True).start()
        threading.Thread(target=self._trans, daemon=True).start()

    # ===== public API ==============================================
    def get_text(self, timeout: float = 0.1) -> str | None:
        try:
            return self._text_q.get(timeout=timeout)
        except queue.Empty:
            return None

    def reset_session(self):
        self._buf_text = ""
        self._silence_ticks = 0
        self._prev_txt = ""            # ← NEW
        while not self._text_q.empty():
            try:
                self._text_q.get_nowait()
            except queue.Empty:
                break

    def pause(self):
        """Return to wake-word mode."""
        self._armed = False
        self.reset_session()

    def resume(self):
        """Arm the recogniser for a full utterance."""
        self._armed = True
        self.reset_session()

    def stop(self):
        self._alive = False
        self._audio_q.put(None)
    # ===============================================================

    # ──  mic thread ------------------------------------------------
    def _mic(self):
        while self._alive:
            buf = sd.rec(int(self.chunk_sec * self.sr),
                         samplerate=self.sr,
                         channels=1,
                         dtype="int16",
                         blocking=True)
            self._audio_q.put(buf.flatten().copy())

    # ──  transcription / wake-word logic ---------------------------
    def _trans(self):
        while self._alive:
            buf = self._audio_q.get()
            if buf is None:
                break

            audio = buf.astype(np.float32) / 32768.0        # scale once

            if self._armed:
                # 🔇  Gate with VAD *after* wake-word
                voiced = self.vad(torch.from_numpy(audio[-512:]).to(self.device),
                                self.sr).item() >= self._VAD_THRESH
                if voiced:
                    txt = self.whisper.transcribe(
                            audio, language="en",
                            fp16=(self.device == "cuda"),
                            **WHISPER_CFG)["text"].strip().lower()
                else:
                    txt = ""               # silence
            else:
                # 🔔  Wake-word mode → always transcribe
                txt = self.whisper.transcribe(
                        audio, language="en",
                        fp16=(self.device == "cuda"),
                        **WHISPER_CFG)["text"].strip().lower()

            # 1️⃣  Wake-word detector
            if not self._armed:
                if any(w in txt for w in WAKE_WORDS):
                    print("[Wake] detected wake word")
                    self._armed = True
                    self.reset_session()          # fresh buffer
                    if self._wake_cb:
                        self._wake_cb()
                continue                          # wait for next chunk

            # 2️⃣  Armed mode with VAD + de-echo

            
            # ── 2b  Accumulate ONLY new speech ───────────────────────
            if txt and txt != self._prev_txt:
                self._buf_text += (" " + txt) if self._buf_text else txt
                self._silence_ticks = 0
            else:
                self._silence_ticks += 1
            self._prev_txt = txt               # remember chunk            

            # 3️⃣  Flush after long enough pause
            if self._buf_text and self._silence_ticks >= self._SILENCE_MAX:
                final = self._buf_text.strip()
                print("[Speech] flush →", final)
                self._text_q.put(final)

                # go back to wake-word listening
                self.pause()
