# ANNIE

ANNIE is my first AI project, originally built in June and July 2025. It is a local AI harness that connects a language model to conversation memory, web search, file and image handling, voice, and early code-review tools.

This repository is an archival public release of that original project. The rough edges are intentional: it has been cleaned for safe publication, not redesigned or modernized.

The source is available only for private, non-commercial, non-production evaluation under the custom license in this repository. It is not open-source software.

## What is here

- A simple command-line chat loop backed by Ollama
- A Tkinter desktop chat interface
- SQLite, full-text, sentence-transformer, and FAISS conversation memory
- Web search with DuckDuckGo and optional Google Custom Search
- File extraction, OCR, and Ollama-based image analysis
- Local speech recognition and Coqui YourTTS speech output
- Experimental patch-building and sandbox-runner utilities

The patch and sandbox utilities are standalone experiments. They are included as part of the original project, but they are not wired into the main chat loop. The sandbox runner also reflects its unfinished state: it expects GNU `patch`, `pytest`, and editable-package metadata that this archive does not include.

## What is intentionally not in Git

The original working folder also contains local material that does not belong in a public source repository:

- API credentials and `.env` files
- Conversation databases, correction caches, and learned vocabulary
- Personal voice-reference recordings
- Downloaded Hugging Face and Ollama model weights
- Python bytecode and other generated files
- A bundled Windows Tesseract installation

Those files remain local. The public repository contains the authored source needed to understand and run the harness.

## Original environment

ANNIE was built as a Windows project with Python 3.10/3.11, a local Ollama server, and an NVIDIA GPU. The command-line path is lighter; the desktop path loads the memory, vision, search, and voice modules and may require substantial model downloads and compatible CUDA/audio drivers.

The historical model names remain in the source. At minimum, the command-line chat expects the Ollama tag `llama3` unless a caller passes another model directly.

## Setup

1. Install Python 3.10 or 3.11 and [Ollama](https://ollama.com/).
2. Create and activate a virtual environment.
3. Install the Python dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

4. Copy the example configuration and fill only the optional integrations you want:

   ```powershell
   Copy-Item .env.example .env
   ```

5. Install the original default chat model and start Ollama:

   ```powershell
   ollama pull llama3
   ```

6. Run the simple command-line harness:

   ```powershell
   python main.py
   ```

   Or run the desktop interface from the repository root:

   ```powershell
   python -m ui.app
   ```

## Optional local integrations

- Set `GOOGLE_API_KEY` and `GOOGLE_CSE_ID` for Google Custom Search. DuckDuckGo remains available without them.
- Set `OPENAI_API_KEY` only if you use the standalone `api/chatgpt.py` adapter.
- Set `ANNIE_SPEAKER_WAV` to the path of a voice reference you have permission to use. Without it, the original YourTTS demo speaker is used.
- Install Tesseract and put it on `PATH` to enable OCR.
- Set `HF_HOME` or `CUDNN_BIN` only when your local installation needs custom paths. Configure `OLLAMA_MODELS` in the environment that starts the Ollama server if its model directory is customized.

## Scope

This is an early experimental harness, not a production agent framework. Some optional branches depend on the original local model setup and some are incomplete. The repository is published to preserve and show the first working ANNIE architecture as it existed, without pretending it was more finished than it was.

## License

ANNIE is source-available under the [ANNIE Evaluation-Only Source License 1.0](LICENSE.md). You may clone and run it, and make only private local configuration or compatibility changes needed for non-commercial testing and evaluation in a non-production environment.

Production use, public deployment, internal business use, commercial use, sale, monetization, hosted services, redistribution, and publication of modified versions are prohibited without a separate written agreement from the copyright holder. Third-party APIs, models, services, and dependencies remain governed by their providers' own terms, licenses, privacy policies, pricing, and usage rules.
