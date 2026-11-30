# AI Telecaller

A modular Django application with registration and login, a counsellor dashboard, browser-managed AI prompts, a document knowledge base, and LiveKit WebRTC room connectivity. Per-user enquiries, prompts, documents and call sessions are stored in the database. See [the project submission](PROJECT_SUBMISSION.md) for the broader production design.

## How it works

1. A counsellor registers, signs in and adds an enquiry with the student's contact permission.
2. The counsellor creates or selects an active prompt in the dashboard. Its text is saved in the database and snapshotted when a call starts.
3. Optional TXT, Markdown and PDF documents are saved to the account's knowledge base. The call pipeline retrieves relevant passages using TF-IDF and supplies them as reference context to the AI.
4. The browser captures speech (Chrome speech recognition) and sends turns to Django. After consent, the dashboard can join a LiveKit room over WebRTC and publish microphone audio.
5. `guidance/ai.py` combines the saved prompt, retrieved documents, catalogue, call stage and recent conversation. It validates model output before saving structured call updates.
4. Django validates the model's output before saving it:
   - Course IDs must exist in the catalogue.
   - Any rupee amount in the reply must be a catalogue fee. Otherwise the model is asked to correct itself.
   - Languages must be supported.
   - Turns use optimistic revision checks.
6. Replies are spoken with a neural voice (`edge-tts`), and the microphone listens again.
7. **Counsellor reports** show each call with the profile, recommended course, questions the AI could not confirm and callback requests.

Only button actions (opt-out, stop and saving a callback) use fixed confirmation text. If the model cannot be reached, the student hears a short request to repeat, and the bubble is marked as a fixed message.

## Run locally

```powershell
python -m pip install -r requirements.txt
python run.py --port 8000
```

`run.py` applies the Django migrations and starts the server. The standard Django commands work too:

```powershell
python manage.py migrate
python manage.py runserver 8000
```

Either way, Django reads the AI key from `.env`. Open **http://127.0.0.1:8000** in Google Chrome.

On first launch, create an account from the sign-in page. Create and activate a prompt in the dashboard before starting a call. For production, set a unique `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_SECURE_COOKIES=1` and `DJANGO_SECURE_SSL_REDIRECT=1` in the environment or `.env` file.

### AI key

Create a `.env` file next to `run.py`. A Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey) is enough. `.env` is ignored by git.

```
GEMINI_API_KEY=your-key
GEMINI_MODEL=gemini-flash-lite-latest
# Optional backup: a free Groq key from https://console.groq.com/keys
GROQ_API_KEY=
GROQ_MODEL=qwen/qwen3.8-27b
# Optional: an OpenAI key takes priority for text replies when set
OPENAI_API_KEY=
OPENAI_MODEL=gpt-4o-mini
LIVEKIT_URL=wss://your-livekit-host
LIVEKIT_API_KEY=your-livekit-api-key
LIVEKIT_API_SECRET=your-livekit-api-secret
```

The first configured provider (OpenAI, Gemini, then Groq) writes the replies. The next one is a backup: if the main model fails, hits its rate limit or takes longer than 9 seconds, the backup answers the same turn. The free Gemini tier allows about 15 requests per minute, which is about one call at a time.

Live voice uses a LiveKit Agents worker as the second participant in a private WebRTC room. The worker transcribes microphone audio with Gemini, sends the transcript through the same Django call service as typed replies, and publishes Gemini-generated speech back to the browser. Set the three `LIVEKIT_*` values plus `GEMINI_API_KEY` for live voice. The Gemini project must have access to the text-to-speech model. Set `GEMINI_STT_MODEL` or `GEMINI_TTS_MODEL` to override the default speech models. Start the Django app and worker from the same project directory so they use the same database.

```powershell
python -m guidance.voice_worker dev
```

Use `start` instead of `dev` for a deployed worker. The dashboard also supports typed turns and browser voice without the worker. Use localhost or HTTPS for browser microphone access.

## Try a call

1. Register or sign in. Create and activate a prompt under **AI settings**, then upload TXT, Markdown or PDF reference documents.
2. Add a fictional enquiry, tick **Contact permission granted**, choose a language, and press **Call**.
3. After giving consent as the test student, click **Start live voice** and allow microphone access. Once **Live AI voice connected** appears, speak a question. The reply plays over WebRTC and appears in the transcript.
4. Click **End call** and open **Counsellor reports** to see the saved conversation and outcome.

Django snapshots the active database prompt when each call starts. The call service retrieves matching passages from that account's documents on each turn.

## Tests

```powershell
python manage.py test guidance
```

The tests replace the model with scripted outputs. They cover call flow, prompt snapshots, authentication and per-user data isolation, knowledge retrieval, LiveKit token scope, catalogue grounding, callbacks, opt-out suppression, model-failure fallback and stale revisions.

## Project layout

| Path | Purpose |
|---|---|
| `telecaller/` | Django settings, auth/session configuration and root URLs |
| `guidance/auth_views.py` | Account registration |
| `guidance/models.py` | User-owned enquiries, prompts, documents and call sessions |
| `guidance/ai.py` | Database prompt/context composition, model call and output validation |
| `guidance/knowledge.py` | TXT/Markdown/PDF ingestion and TF-IDF retrieval |
| `guidance/livekit.py` | Short-lived, microphone-only browser tokens and agent dispatch |
| `guidance/voice_worker.py` | WebRTC audio, speech recognition and synthesis |
| `guidance/calling.py` and `guidance/call_views.py` | Shared call state and protected call APIs |
| `guidance/prompt_views.py` and `guidance/knowledge_views.py` | Account-scoped prompt and document APIs |
| `guidance/views.py` | Dashboard, enquiries and catalogue |
| `guidance/templates/guidance/dashboard.html` | Voice dashboard UI |
| `guidance/templates/guidance/login.html` | Sign-in UI |
| `guidance/templates/guidance/register.html` | Registration UI |
| `catalogue.json` | Approved sample course catalogue |

## Deployment scope

Calls run in the browser over WebRTC. For a hosted deployment, set `DJANGO_DEBUG=0`, configure a strong `DJANGO_SECRET_KEY` and set `DJANGO_ALLOWED_HOSTS`. Production mode enables secure cookies and HTTPS redirects by default.
