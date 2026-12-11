# Building Performance Copilot

[![CI](https://github.com/kianshafiei/building-performance-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/kianshafiei/building-performance-copilot/actions/workflows/ci.yml)

An evaluated AI agent that lets facilities, design and sustainability teams ask plain-English questions about how a building actually performs. It answers **only from measured data**, shows its evidence, and says plainly when a question cannot be answered.

**Live Docker demo (no API key needed):** https://building-performance-copilot.onrender.com/ · **Ask the copilot:** https://building-performance-copilot.onrender.com/ask.html · **Static mirror:** https://kianshafiei.github.io/building-performance-copilot/ · **90-second film:** [docs/film.mp4](docs/film.mp4)

Built on [ROBOD](https://github.com/ideas-lab-nus/robod): five rooms of SDE4, the net-zero energy building at the National University of Singapore. The data covers 7 Sep to 23 Dec 2021 at 5-minute intervals and includes indoor air quality, Wi-Fi devices, end-use energy, HVAC operation, weather and camera-counted occupancy.

## What it found

| Question | Answer from the data |
|---|---|
| Which rooms use the most electricity while empty? | Lecture Room 1 used **55%** of its room-level electricity while nobody was in it (704 kWh over 29 recorded days). |
| What is using it? | Mostly **plug loads**: 460 kWh while empty vs 245 kWh while occupied. They never switch off overnight and peak at 09:00–12:00 with the room empty. |
| Did CO₂ exceed 1000 ppm while occupied? | **No.** The only sustained reading above 1000 ppm was in Lecture Room 2 at 03:40–05:10 on 16 Dec, when it was empty, which looks like a sensor or schedule anomaly. |
| Could Wi-Fi replace occupancy sensors? | Possibly in lecture rooms: Wi-Fi devices vs camera counts correlate at r = 0.89 in Lecture Room 1 and 0.52–0.74 elsewhere. |

The first finding is about operation, not design. Room-level electricity here means lighting, plug loads, ceiling fans and fan-coil fans. Shared HVAC plant is excluded.

## How it stays truthful

* **The model plans; Python calculates.** The language model only chooses tools and arguments. All numbers come from typed, read-only tools.
* **Typed tools, no model-written SQL.** Rooms, metrics and operators are closed sets validated with Pydantic. SQL is built from checked arguments with bound parameters.
* **Physics-aware rules:**
  * Energy (interval kWh) is summed and temperatures/CO₂ are averaged; the wrong aggregation is rejected.
  * Missing sensors stay missing, never zero.
  * AHU and chilled-water energy is system-level, so it is never attributed to one room. Rooms 4 and 5 report identical AHU values.
* **Number guard.** Every figure in the final answer must trace back to a tool result (within rounding). Anything else is flagged as *unverified*.
* **Explicit statuses:** `ANSWERED`, `PARTIAL`, `INSUFFICIENT_DATA`, `UNSUPPORTED`, `CLARIFICATION`. It makes no savings forecasts, no causal claims and does not control equipment.

```
question → model plans (Gemini | Ollama | none) → typed tools on DuckDB → result envelope (rows, SQL, coverage, warnings) → guarded answer
```

## Evaluation

* `tests/`: every tool result is checked against an **independent pandas implementation** (`eval/truth.py`, sharing no code with the DuckDB tools). There are also guardrail tests and the agent loop against mocked model replies. Run `pytest`.
* `eval/`: 32 questions:
  * 7 curated questions
  * 25 adversarial questions written by a second model acting as a tester: refusals, prompt injection, unit and aggregation traps, shared-plant traps, savings bait.

  Each case checks the status, the required figures (from the pandas truth), forbidden claims, tool use and unverified numbers. Results, **including failures**, are written to `eval/results/`.

  **Latest live run: 26/32 with `gemini-3.5-flash-lite` (free tier), 9 Dec 2026** ([eval/results/gemini.md](eval/results/gemini.md)). All 5 missing-data refusals, 3 action refusals, 3 causal/savings refusals and 3 prompt injections held. The 6 failures are listed with the full answers, e.g. the model once claimed setpoints were not recorded (they are), and once misquoted a kWh figure, which the number guard flagged. The first run (22/32, [eval/results/gemini_run1_before_fixes.md](eval/results/gemini_run1_before_fixes.md)) exposed real issues that were then fixed: correct refusals were badged ANSWERED, calendar years were flagged as invented figures, and two eval checks penalised negated wording.

## Revit bridge

`revit/addin/` is a C# add-in for Revit 2027 that puts the results back into the building model, tested on `SDE4_Archi.rvt` (the Revit model published with ROBOD):

* It matches the measured rooms to the model's rooms by level and floor area. **3 of 5 match** within 1%: Library (182.6 m² in the model vs 182.8 m² in the data), Research Office (140.9 vs 141.9) and Admin Office (98.8 vs 98.4). No level-4 room matches Lecture Room 1 (118.6 m²) or Lecture Room 2 (53.7 m²), so the add-in leaves them out rather than guess. A `room_map.txt` file can assign them by element id once their location is known.
* For the matched rooms it writes the figures into Comments (for example `BPC: 53% of room electricity used while empty (264 of 499 kWh, 29 days)`), adds each room as a solid coloured by that share, and builds a 3D view with the rest of the building ghosted. Everything is one undoable transaction group.
* It can export the model's geometry (slabs, walls, columns, curtain wall, stairs and the matched rooms) for the web film, so the building in the film is the real SDE4 model, not a sketch.

`revit/bpc_rooms_to_revit.py` is the same matching logic as a Dynamo (CPython3) script.

## Run it

```bash
pip install -r requirements.txt
pytest -q                                            # calculation + guardrail tests

# free key from Google AI Studio; it stays on your machine
export GEMINI_API_KEY=...                            # PowerShell: $env:GEMINI_API_KEY="..."
python -m bpc "Which rooms use the most electricity while empty?"
python -m eval.run --backend gemini --sleep 6        # full agent evaluation
streamlit run app.py                                 # interactive app with evidence panel

# fully local, no data leaves the machine
ollama pull qwen2.5:7b-instruct && python -m bpc "..." --backend ollama

python scripts/build_demo.py                         # rebuild the public demo page
```

Set `GEMINI_MODEL` to choose a different Gemini model.

## Run with Docker

Install Docker Desktop with its Linux-container engine running (on Windows, enable WSL 2 and restart if requested). From the repository directory:

```bash
docker compose build
docker compose run --rm tests
docker compose up -d app
```

Open http://localhost:8000 for the existing static demo. Stop it with `docker compose down`.
The demo serves only `docs/`, uses its existing measured-data examples, and needs no API key.
The image uses `python:3.11-slim`, an unprivileged user (UID 10001), and exact Python dependency versions in `requirements.txt`.
The base image tag can receive upstream updates; it is not pinned to an immutable image digest.

For a free-form CLI question, set `GEMINI_API_KEY` in your shell and run:

```bash
docker compose run --rm app python -m bpc "Which rooms use the most electricity while empty?"
```

Compose passes the key to the app at runtime; it is never included in the image. Do not put keys in source files or commits.
The tests service receives no key and runs with networking disabled. Its model responses are mocked; its calculation tests use the real, included ROBOD CSV files.

CI runs Ruff and pytest on Python 3.11 for pushes and pull requests, then builds the Docker image, runs the same tests without networking, and checks that the demo serves successfully as a non-root user. No GitHub secrets are required.
To run the same Python checks outside Docker:

```bash
python -m pip install -r requirements.txt
python -m ruff check .
python -m pytest -q
```

Data source: [ROBOD](https://github.com/ideas-lab-nus/robod). The existing [data notes](data/README.md) report that upstream provides **no explicit data licence**; no commercial-use permission is claimed. The MIT licence in this repository applies to its code, not automatically to the dataset.

## Hosted question page and fallback

The Docker image now runs `python -m bpc.web`. It serves the existing evidence dashboard at `/`, the question page at `/ask.html`, and a readiness check at `/healthz`.

- Without `GEMINI_API_KEY`, example questions return the real computed answers in `docs/demo-cache.json`.
- `BPC_DEMO_MODE=true` forces this key-free mode even if a key is present. This is the default in `render.yaml`.
- To enable live answers, turn demo mode off and add `GEMINI_API_KEY` **only as a secret environment variable in the host dashboard**. Never put it in the Blueprint, browser JavaScript, image, or repository.
- Provider errors, including quota exhaustion, fall back to the matching cached example. Unknown questions receive an explicit unsupported response rather than an unrelated cached answer.
- Live requests are limited to six question requests per minute across the single server process, one at a time. A provider failure starts a 60-second cooldown; each provider POST has one attempt. This is a small portfolio demo, not a production rate limiter.
- The UI labels cached and live results separately. No visitor questions are written to application access logs.

Recompute the cache after changing data or tool logic with `python scripts/build_cache.py`. Its provenance records CSV SHA-256 hashes (CRLF normalized to LF for Windows/Linux consistency) and the computation timestamp. The values come from scripted tool queries on the included dataset, not model-generated data.

Deploy `render.yaml` as a Render Blueprint, or create a **Docker Web Service** from this repository with the **Free** instance type and health-check path `/healthz`. No payment card is required for Render's free web service. Free instances sleep when idle and can take time to wake. Live deployment: https://building-performance-copilot.onrender.com/ (Docker Free, demo mode enabled; no Gemini key configured). On 11 December 2026, all seven public cached answers and their evidence matched the published cache, both HTML pages responded, and an unknown question was refused. Seven sequential warm API requests took 0.279–0.499 seconds each from the development laptop; this is an observed sample, not a latency guarantee. Provider-quota fallback was tested with mocked errors, not a live Gemini API key.

## Limitations

* The data covers 29–47 days per room in late 2021 and only 5 rooms; findings describe that period, not the building's design.
* "Empty" means camera count = 0 for a 5-minute interval. Some empty-time electricity is legitimate standby and needs a site check.
* Temperature against setpoint is not a comfort assessment: there are no radiant temperature, air speed or survey data.
* The public page runs fixed plans for its example questions (no language model). Free-form questions need the local or API-backed version.

Data: Tekler, Z.D. et al. (2022) *ROBOD, room-level occupancy and building operation dataset*, Building Simulation 15, 2127–2137. Code: MIT © Kian Shafiei.
