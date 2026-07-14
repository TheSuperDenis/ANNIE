# ─────────────── REPLACE WITH THIS COMPLETE FILE ───────────────
"""
voice/voice.py — queue-based, fully offline neural TTS using Coqui XTTS-v2
Requires:  pip install TTS sounddevice numpy
"""

from __future__ import annotations
import queue, threading, time
from pathlib import Path
import numpy as np
import sounddevice as sd
from TTS.api import TTS
import inspect
import os, sys
import re
import string
extra_dirs = [
    os.path.join(                       # wheel location (keep!)
        os.path.dirname(sys.executable),
        "Lib", "site-packages", "nvidia", "cudnn", "bin"
    )
]
cudnn_bin = os.getenv("CUDNN_BIN")
if cudnn_bin:
    extra_dirs.append(cudnn_bin)
for d in extra_dirs:
    if os.path.isdir(d):
        os.add_dll_directory(d)
import torch 


class VoiceEngine:
    """Non-blocking TTS engine.  Public API unchanged (speak / toggle_mute /
    shutdown), so Annie’s UI code needs **no** modifications."""

    def __init__(self, rate: float = 1.0) -> None:
        self._q: "queue.Queue[str]" = queue.Queue()
        self._muted  = False
        self._alive  = True
        self._rate   = rate
        self._audio_q: "queue.Queue[tuple[np.ndarray,int]]" = queue.Queue()
        self._tts: TTS | None = None          # lazy-loaded model
        self._sr          = 24_000
        self._busy        = False
        
        # ── choose ONE, comment the other ─────────────────────────
        self._speaker_wav = os.getenv("ANNIE_SPEAKER_WAV") or None
        self._speaker_idx = None                 # 0-5 demo voices shipped with XTTS
        # ──────────────────────────────────────────────────────────
        self._language    = "en"
        self._ensure_tts()      # blocking – finishes in ~6-10 s on GPU
        threading.Thread(target=self._worker,  daemon=True).start()
        threading.Thread(target=self._player,  daemon=True).start()

    # ─── internal helpers ───────────────────────────────────────────
    def _ensure_tts(self) -> None:
        if self._tts is None:
            t0 = time.time()
            print("[VoiceEngine] ⏳ Loading Coqui XTTS-v2 …")
            # build kwargs that work on any TTS version
            tts_kwargs = {"gpu": True}                 # always safe
            if "compute_type" in inspect.signature(TTS).parameters:
                tts_kwargs["compute_type"] = "float16" # ≥ 0.23-dev

            self._tts = TTS(
                "tts_models/multilingual/multi-dataset/your_tts",
                **tts_kwargs,
            )
            # Log which processor we actually landed on (works on every Coqui build)
            dev = getattr(self._tts.synthesizer, "_device","cuda" if torch.cuda.is_available() else "cpu")
            if dev == "cuda":
                gpu = torch.cuda.get_device_name(0)
                cc  = ".".join(map(str, torch.cuda.get_device_capability(0)))
                print(f"[VoiceEngine] ▶︎ running on CUDA ({gpu}, CC {cc})")
                try:
                    import ctypes; ctypes.CDLL("cudnn_ops64_9.dll")
                    print("[VoiceEngine]    cuDNN ✔ loaded")
                except OSError as e:
                    print(f"[VoiceEngine]    cuDNN ✖ {e}")
            else:
                print("[VoiceEngine] ▶︎ running on CPU")
            self._sr = self._tts.synthesizer.output_sample_rate
            print(f"[VoiceEngine] ✅ XTTS ready in {time.time()-t0:.1f}s")
    
    # ─── public helpers ───────────────────────────────────────────
    def is_busy(self) -> bool:
        """True while any audio is still being played."""
        return self._busy or not self._audio_q.empty()
    
    
    def stop_now(self) -> None:
        """Force-stop current playback immediately."""
        try:
            sd.stop()   # interrupts sounddevice stream
        except Exception:
            pass
        self._busy = False
    
    def _player(self) -> None:
        """Gap-free playback using a single long-lived OutputStream."""
        import sounddevice as sd, numpy as np

        # open the device *once* – no clicks or gaps between chunks
        stream = sd.OutputStream(samplerate=self._sr, channels=1, dtype='float32')
        stream.start()

        while self._alive:
            item = self._audio_q.get()
            if item is None:          # shutdown signal
                break

            wav, sr = item
            self._busy = True   # playback starts

            # 1️⃣ ensure we have a float32 ndarray (Coqui can return list)
            if not isinstance(wav, np.ndarray):
                wav = np.asarray(wav, dtype=np.float32)
            else:
                wav = wav.astype(np.float32)

            if sr != self._sr:                            # e.g. rate = 1.1
                wav = np.interp(
                    np.linspace(0, 1, int(len(wav) * self._sr / sr), endpoint=False),
                    np.linspace(0, 1, len(wav),                endpoint=False),
                    wav
                ).astype(np.float32)      # 🔑 cast back to float-32
            else:
                wav = wav.astype(np.float32)  # make sure *every* path is f32

            # 3️⃣ gap-free write
            stream.write(wav)
            self._busy = False  # finished chunk

        stream.stop()
    
    
    def _worker(self) -> None:
        while self._alive:
            text = self._q.get()
            if text is None:
                break
            if self._muted or not text.strip():
                continue

            self._ensure_tts()
            try:
                params = dict(
                    text=text,
                    speaker_wav=self._speaker_wav,
                    language=self._language,
                )

                sig = inspect.signature(self._tts.tts)

                if isinstance(self._speaker_idx, int):
                    # We have a numeric ID ⇒ always use the numeric API.
                    if "speaker_idx" in sig.parameters:
                        params["speaker_idx"] = self._speaker_idx
                    else:              # bleeding-edge builds still accept int via `speaker`
                        params["speaker"] = self._speaker_idx
                else:
                    if self._speaker_wav is None:
                        voice_name = self._speaker_idx or "Ana Florence"
                        params["speaker"] = voice_name
                    
                    
                    
                    # None  ➜ default demo voice   |  str  ➜ explicit voice name / clip ID
                    #voice_name = self._speaker_idx or "Ana Florence"
                    #params["speaker"] = voice_name
                sentences = re.split(r'(?<=[.!?])\s+', text.strip())
                for sentence in sentences:
                    sentence = sentence.strip().rstrip(string.punctuation)
                    if len(sentence) < 2:
                        continue
                    try:
                        params["text"] = sentence
                        wav = self._tts.tts(**params)

                        if not isinstance(wav, np.ndarray):
                            wav = np.asarray(wav, dtype=np.float32)
                        else:
                            wav = wav.astype(np.float32)

                        play_sr = int(self._sr * self._rate)
                        self._audio_q.put((wav, play_sr))
                    except Exception as e:
                        print(f"[VoiceEngine] ⚠️ Sentence playback error: {e}")
            except Exception as e:
                print("[VoiceEngine] ⚠️  Playback error:", e)

    # ─── public API (unchanged) ────────────────────────────────────
    def speak(self, txt: str) -> None:
        self._q.put(txt)

    def toggle_mute(self) -> bool:
        """Toggle mute on/off. Returns the new mute state."""
        self._muted = not self._muted
        if self._muted:
            self.stop_now()  # ⬅️ stop if muting mid-sentence
        return self._muted

    def shutdown(self) -> None:
        self._alive = False
        self._q.put(None)
        self._audio_q.put(None)   # stop the player thread, too
# ──────────────────────────────────────────────────────────────────
