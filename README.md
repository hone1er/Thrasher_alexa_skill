# Thrasher Magazine — Alexa Skill

<img src="icon_108_A2Z.png" alt="Thrasher Video icon" width="108">

An Alexa skill powered by the official [Alexa Skills Kit SDK for Python](https://github.com/alexa/alexa-skills-kit-sdk-for-python) (`ask-sdk-core`) that fetches the latest video uploads from [Thrasher Magazine](https://www.thrashermagazine.com/articles/videos/), lets users browse them by voice or touch, and plays supported videos directly on screen-enabled devices (Echo Show, Echo Spot, and Fire TV).

## Features

- **Fresh feed fetching with fallback**: Reads Thrasher's official RSS 2.0 feed with a 5-minute in-memory TTL cache and automatically falls back to scraping the main video list HTML if needed.
- **Per-user session state**: Tracks each user's video list and cursor inside Alexa `sessionAttributes` (no shared global state across users).
- **Rich screen browsing (APL)**: Displays video thumbnails, titles, descriptions, dates, and touch buttons (`Previous`, `Watch Video`, `Next`) on APL-enabled devices.
- **Video playback on compatible devices**:
  - Uses `VideoApp.Launch` (native full-screen player) when the device supports the `VideoApp` interface, resolving JW Player feeds to direct HTTPS MP4 streams (up to 720p, or HLS fallback).
  - Falls back to an inline APL `Video` component with `Play`, `Pause`, and `Next Video` controls on APL-only devices.
  - Sends a clean `StandardCard` with thumbnails and Thrasher/external links to the Alexa app.
- **Graceful handling of non-playable embeds**: Posts hosted solely on YouTube or Vimeo cannot be streamed directly by Alexa `VideoApp` or APL `Video`. For those posts, the skill explains why and sends the watch link to the user's Alexa app.

## Using the Skill

**Invocation name:** `Skateboard Bible`

### Sample Utterances

```text
Alexa, open Skateboard Bible
Alexa, ask Skateboard Bible what's new
Alexa, ask Skateboard Bible what's playing on Thrasher
Alexa, ask Skateboard Bible to check what's on
Alexa, ask Skateboard Bible to play the latest video
```

### In-Session Commands

- **Play / Watch**: `"play"`, `"watch this"`, `"watch the video"` (plays on screen devices; sends card link on audio-only devices)
- **Next**: `"yes"`, `"next"`
- **Previous**: `"previous"`
- **Repeat**: `"repeat"`
- **Start Over**: `"start over"`
- **Help**: `"help"`
- **Stop / Exit**: `"no"`, `"stop"`, `"cancel"`

## Local Development & Testing

Requires Python 3.12+ (matching modern AWS Lambda runtimes).

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements-dev.txt
.venv/bin/python -m pytest -v
```

## Project Structure

- [app.py](app.py) — Alexa Skills Kit request/exception handlers and `lambda_handler` entrypoint
- [thrasher.py](thrasher.py) — RSS/HTML video feed parsing, TTL caching, and JW Player / direct / YouTube / Vimeo stream resolution
- [apl.py](apl.py) — APL `2023.2` browse card and inline video player fallback documents
- [skill-package/skill.json](skill-package/skill.json) — Skill manifest template declaring `VIDEO_APP` and `ALEXA_PRESENTATION_APL`
- [skill-package/interactionModels/custom/en-US.json](skill-package/interactionModels/custom/en-US.json) — Interaction model (`en-US`)
- [tests/](tests/) — Unit and integration tests covering parsing, caching, stream resolution, and full `lambda_handler` payloads

## Deployment (AWS Lambda)

1. Package the code and dependencies for AWS Lambda (Python 3.12 or 3.13):

   ```bash
   mkdir -p package
   pip install -r requirements.txt --target ./package
   cp app.py thrasher.py apl.py package/
   (cd package && zip -r ../lambda.zip .)
   ```

2. Upload `lambda.zip` to an AWS Lambda function (runtime **Python 3.12** or **Python 3.13**, handler `app.lambda_handler`, timeout **10–15 seconds**) with an **Alexa Skills Kit** trigger.
3. In the Alexa Developer Console:
   - Import [skill-package/interactionModels/custom/en-US.json](skill-package/interactionModels/custom/en-US.json) under **Interaction Model → JSON Editor**.
   - Under **Interfaces**, enable both **Video App** and **Alexa Presentation Language**.
   - Point **Endpoint** to your AWS Lambda ARN (or update `apis.custom.endpoint.uri` in [skill-package/skill.json](skill-package/skill.json) and deploy via ASK CLI).
   - Build the model and test in the simulator or on an Echo Show / Fire TV device.

## Author

* **Joseph Villavicencio** — [hone1er](https://github.com/hone1er)

## License

MIT License
