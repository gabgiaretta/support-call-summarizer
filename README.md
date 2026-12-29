# Support Call Summarizer

**Drop in support call recordings, get ticket-ready summaries back.**
Local transcription with Whisper + structured summaries with any LLM, fully automatic and in order.

🇧🇷 [Leia em português](README.pt-BR.md)

![Call list](docs/screenshot-lista.png)

## The problem

Support agents spend a good part of their day re-listening to calls and typing what happened into the ticket: what the customer reported, what was done and how it ended. It's repetitive, slow, and the quality of the record depends on how tired the agent is.

## What it does

1. **You drop the audio files** (or point to a folder).
2. **Renames and orders them** by the call date in the file name and skips duplicates (SHA-256). If the file name ends with a 6-digit ticket number, the call is linked to that ticket.
3. **Transcribes locally** with `faster-whisper` (large-v3, CPU, int8), with a custom vocabulary so technical terms come out right. **Audio never leaves the computer.**
4. **Summarizes with an LLM** into structured JSON: title, contact, problem, steps taken, solution, pending items, module, status, and terms that may have been mistranscribed.
5. **One list with everything:** copy the title or the formatted ticket scope with one click, listen to the audio, mark as done.

Transcription and summarization run as a **pipeline**: while call #2 is being transcribed, call #1 is already being summarized.

![Summary](docs/screenshot-resumo.png)

## Architecture

![Architecture](docs/arquitetura.png)

| Part | Stack | Notes |
|---|---|---|
| Transcription | faster-whisper (CTranslate2) | large-v3 on CPU with int8; VAD filter; custom `initial_prompt` vocabulary |
| Summary | Any OpenAI-compatible API | OpenRouter, OpenAI, Gemini, or **Ollama for 100% local** |
| Backend | Python, FastAPI, threads | Two queues (transcription + summary) chained by a pipeline; atomic writes |
| Frontend | Vanilla HTML/CSS/JS | Adaptive polling (fast while working, slow when idle, paused when the tab is hidden) |

### Engineering details worth a look

- **Resilient LLM calls:** retries with backoff on 429/5xx, honors `Retry-After`, optional fallback model. If the provider is down, the queue **cools down for 10 minutes and resumes by itself** instead of failing every remaining call.
- **Strict output:** the model must return JSON; code fences are tolerated, and if parsing still fails the raw text is kept, so nothing is lost.
- **Survives restarts:** a watcher re-queues anything unfinished, so closing the app in the middle is fine.
- **Ordering is guaranteed:** both queues sort numerically (call 2 before call 10), including retries.
- **Privacy by design:** audio stays local, only text goes to the LLM (or nothing does, with Ollama). The API key lives only in `.env` and is never sent to the browser. Calls marked as done are auto-deleted after a configurable time.
- **Cost:** about **US$ 0.0004 per call** with Gemma 4 (paid tier), or free with the free tier or Ollama.

## Running it (Windows)

1. Download the repository and double-click **`INICIAR.bat`**. On first run it installs Python 3.12 if missing (via winget), creates a virtual env and installs the dependencies. The Whisper model (~3 GB) is downloaded once.
2. The browser opens at `http://127.0.0.1:8765`. The server only listens on your own machine.
3. For summaries, copy `.env.example` to `.env` and fill in `IA_API_KEY`.

Linux/macOS: `python -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python -m app.main`

### Adapting it to your team

- `.env` → `SISTEMA_SUPORTADO`: the product your team supports (it goes into the summary prompt).
- `vocabulario.txt`: module names, acronyms and tools your customers mention. This noticeably improves transcription of technical terms.
- `.env` → `IA_BASE_URL` / `IA_MODELO`: switch the LLM provider without touching code.

The interface and summaries are in Brazilian Portuguese; the prompt lives in `app/resumir.py` if you want another language.

## Project structure

```
app/
├── main.py         # FastAPI server and API routes
├── pipeline.py     # rename → transcribe → summarize, automatically and in order
├── renomear.py     # ordering, dedupe and numbering
├── transcrever.py  # transcription queue (faster-whisper; model stays loaded)
├── resumir.py      # LLM calls, retries, cool-down, structured JSON
├── limpeza.py      # auto-deletes calls marked as done
└── static/         # web interface
```

## License

MIT. See [LICENSE](LICENSE).

---

Built by **Gabriel Pauluk Giaretta** · [LinkedIn](https://linkedin.com/in/gabriel-giaretta) · [GitHub](https://github.com/gabgiaretta)
