# English voice and live order tracking

## Using voice

Open **Voice input** in Genie chat, read the browser disclosure, then choose **Start listening**. Genie requests a single English utterance with `en-IN`. On a language support error it retries with `en-US`. The browser can ask for microphone access and may send audio to its own recognition service. Twiggy Genie receives the reviewed transcript only when **Send transcript** is selected. The microphone indicator pulses while listening. It indicates capture state because the recognition API does not expose raw audio samples.

**Stop listening** ends capture and waits for the final result. Review or edit the transcript before sending. Cancel discards the transcript, and navigation or sign-out releases capture. Silence and a capture deadline return the user to an editable form or a retry. Use the text composer when speech recognition is unavailable or denied. Support varies by browser, OS, microphone permission and network. [Web Speech recognition compatibility](https://developer.mozilla.org/en-US/docs/Web/API/SpeechRecognition)

**Read aloud** plays a response with browser SpeechSynthesis. Automatic reading of voice replies is opt-in. The app prefers an available English (India) voice, offers installed English choices when there is more than one, and stores voice and mute preferences locally. Stop or pause playback in the composer. Starting capture cancels speech. The response uses readable text and authoritative commerce values. [SpeechSynthesis compatibility](https://developer.mozilla.org/en-US/docs/Web/API/SpeechSynthesis)

Text and voice submit to `POST /api/chat/stream` with the same conversation ID and `input_mode` set to `text` or `voice`. They share the same preferences, recommendations, cart and approvals. Checkout shows the actual quote. The voice panel accepts an explicitly submitted final transcript only, and it blocks low-confidence input during approval. The backend requires a distinct, unambiguous approval for the current quote, plus a separate approval above ₹2,000. Changes invalidate old quotes. The visual review remains available.

## Tracking

`GET /api/orders/{order_id}/events` uses the same cookie or bearer authorization as tracking REST. Ownership is verified before the response opens. The stream produces `tracking` events containing a snapshot of the persisted timeline. SSE IDs are the latest persisted order event ID in each snapshot. A valid `Last-Event-ID` receives missed transitions in order. With no known cursor, the stream sends the current snapshot. Heartbeats cover idle periods, terminal orders close the stream, and long-lived streams rotate after approximately one minute. The connection is reauthenticated when it reconnects.

The order detail, visible active orders and recent in-chat order cards consume this stream. Active lists open at most four live connections and keep the REST list refresh for additional orders. Pages fall back to polling while the live connection is unavailable. Duplicate event IDs are ignored, and status changes update the timeline and trigger an in-app notice. The simulator persists placed, accepted, preparing, out-for-delivery, delivered and cancelled transitions. The default acceptance, preparation, dispatch and delivery offsets are 15, 45, 90 and 150 seconds after placement. The browser tests shorten those offsets.

Welcome recommendations use the existing eligible catalogue and the server's Asia/Kolkata meal period. Breakfast, lunch, evening snacks, dinner and late-night ranking share the same diet, allergen, location and budget rules. When the returned dishes have no verified match for the period, the screen uses a general recommendations heading.

## Verification and limits

- The native Chrome recognizer started with a synthetic audio device and ended without a transcript. Chrome reported zero available English synthesis voices. The automated capture and playback tests use browser API doubles. Physical microphone recognition and audible speaker playback remain unverified.
- 53 targeted backend tests passed, including mixed-mode checkout, separate high-value approval, SSE authentication and isolation, simulator transitions, missed-event replay, cancellation and all five meal periods.
- Eight frontend tests, ESLint, strict TypeScript, and the production build passed.
- The Chrome walkthrough verifies transcript review, microphone denial, duplicate results, cancellation, playback controls, mixed-mode checkout, responsive layouts, and tracking over real SSE with REST fallback.
- Gemini 3.8 Flash is a current model with native function calling. The existing provider is disabled pending confirmation that the key's project is eligible for Free Tier with Cloud Billing unlinked, and authorization for a small live smoke test. The [model configuration](LLM_CONFIGURATION.md) explains the settings. [Official model documentation](https://aistudio.google.com/docs/models/gemini-3.8-flash)
- Browser verification uses `frontend/scripts/phase10-browser.mjs` against the isolated QA API and Vite app. Screenshots are saved in `.runtime/phase10-screenshots`.
