# Git Behavior

## Committing Changes

1. Add new files with `git add <specific-file>` before committing
2. Commit with `git commit -a` (all modified tracked files) or `git commit <files>` (subset)

## Pull Requests

PRs are **squash merged** into `main`. A squash rewrites the SHA, so every
branch stacked on top of a merged PR is instantly based on a commit that is
not an ancestor of `main` and has to be rebased by hand.

So when a piece of work splits into several sequential PRs, do **not** open
the whole stack up front. Open one PR, get it merged, rebase/branch the next
from the new `main`, and repeat.

## What NOT to do

- NEVER use `git add -A`, `git add .`, or `git add --all`
- NEVER add untracked files — they may be local notes, logs, or temporary data

## What Belongs in the Repo

**Commit:** source code, dependency specs, project config, user-facing documentation

**Do NOT commit:** personal notes, planning docs, internal architecture docs, TODOs, local convenience scripts, one-time setup utilities

Guiding question: "Would someone cloning this repo to USE the software need this file?" If no, don't commit. When uncertain, ask before committing.

# Debugging

## Use Existing Loggers

- Use `self.logger` — classes already have one
- Use DEBUG level: `self.logger.debug('[DEBUG] ...')`
- Don't invent new logging mechanisms (no custom file writes, HTTP endpoints, new logging infra)
- Code may run in Docker or on remote machines — the existing logger already handles this

## Revert Failed Fixes

1. Revert the failed change first — don't pile hacks on top of failed hacks
2. Return to the last known good state before trying a new approach
3. One change at a time, so we know exactly what worked or didn't

## Known Benign Log Warnings

These show up periodically and are not indicative of a kbox bug — don't chase them:

- **yt-dlp: "GVS PO Token which was not provided" / android client formats skipped** —
  ongoing YouTube-vs-yt-dlp arms race over bot-detection tokens. yt-dlp falls back to
  another client automatically; only worth investigating if extraction actually fails
  outright (no playable format found), not just this warning appearing.

- **yt-dlp: "No supported JavaScript runtime could be found… extraction without a JS
  runtime has been deprecated"** — printed on every download. kbox uses yt-dlp's default
  client, which without a JS runtime (none is in the Docker image) is `visionos`, and it
  serves the formats kbox asks for. Only act on it if a yt-dlp bump stops downloads
  working; the fix then is adding deno and `yt-dlp-ejs` to the image.

- **GStreamer-Audio-CRITICAL: "gst_audio_ring_buffer_set_channel_positions: should not
  be reached"** — fires on essentially every song load. Upstream GStreamer quirk in
  gstaudioringbuffer.c, not an app-level bug — full root-cause analysis is in the
  `load_file()` docstring in [kbox/streaming/controller.py](kbox/streaming/controller.py).

# Testing

This is a multimedia project with GStreamer pipelines, audio/video hardware, and real-time playback. pytest tests use mocks and fakesinks — they verify logic but don't test the actual pipeline.

CI already runs pytest on every PR — no need to run it manually as a merge gate.

For PRs with substantial changes (especially to streaming, playback, queue, or pipeline code):

1. Merging to `main` does NOT require e2e hardware testing first — `main` accumulates changes between releases, gated only by CI passing.
2. Before cutting a release, do a round of end-to-end testing (run the actual app, play a song, verify it works) covering the changes merged since the last release. Only cut the release after e2e testing passes.

CI/pytest is not the final signal for changes that could affect the real pipeline — the e2e pass before release is what actually validates them, it's just decoupled from individual merges.

## Don't Run the Checks Manually

Lint, formatting, type-checking and tests are already automated at three
points. Do not run them by hand after each edit — commit and let the hooks
run, push and let CI run.

| When | What runs | Where it's configured |
| --- | --- | --- |
| Every commit (via [prek](https://github.com/j178/prek)) | `ruff check --fix`, `ruff format`, `mypy kbox`, plus whitespace/YAML/JSON/TOML/merge-conflict/private-key hygiene, and `no-commit-to-branch` for `main` | `.pre-commit-config.yaml` |
| Every push | whatever carries `stages: [pre-push]` | `.pre-commit-config.yaml` |
| Every PR | `ruff check .`, `ruff format --check .`, `mypy kbox`, **pytest inside the Docker image**, and Playwright e2e | `.github/workflows/ci.yml` |

A failing hook blocks the commit, so a commit that succeeds has already
passed ruff and mypy. Re-running them to confirm is wasted work.

**The Docker test job in CI is the authoritative run**, because it is the
only one where the GStreamer pipeline actually exists on the hardware kbox
targets.

A full local run on a macOS dev machine can pass with the setup in
[docs/development/macos-setup.md](docs/development/macos-setup.md):
Homebrew GStreamer and Python, plus `pkgconf` and a C++ compiler so that
`uv sync` can build the native `signalsmithpitch` plugin (via
`hatch_build.py`) in each checkout or worktree. A fresh `uv sync` builds `.venv` on
Homebrew's Python by itself (`pyproject.toml` sets
`python-preference = "system"`). If conftest raises a `RuntimeError` saying
the interpreter is uv-managed, the `.venv` predates that setting:
`rm -rf .venv && uv sync --group dev`.

Even when green it is not the gate: it uses fakesinks and mocks, so it
verifies logic rather than the real pipeline.

Targeted local runs are still fine while iterating on something specific —
`uv run pytest test/test_queue.py -k reorder` to watch one test, or to read a
failure in detail. What's not useful is a full `uv run pytest` as a
self-imposed gate before committing or pushing.

If a check needs to run earlier or differently, change the hook config rather
than running it by hand, so it applies next time too.

# Tech Stack

- **Python package/env manager: `uv`.** Always use `uv` — do not call `pip`, `python -m venv`, or a bare `python`/`pytest` directly.
- [FastAPI](https://fastapi.tiangolo.com/) + Jinja2 templates for the web server.
- SQLite for persistent storage (queue, config, history).
- **Display/playback**: two supported backends — a **GStreamer** pipeline (real audio/video pipeline, hardware output) and the [YouTube IFrame Player API](https://developers.google.com/youtube/iframe_api_reference) embedded on the `/display` page.
- **Search**: [YouTube Data API v3](https://developers.google.com/youtube/v3) when an API key is configured, with a `youtube-dl` / `yt-dlp` fallback when it isn't.
- [LiteLLM](https://github.com/BerriAI/litellm) for AI suggestions and metadata extraction (works with OpenAI, Anthropic, Google, Ollama, etc.).
- Runs on macOS, Linux/Raspberry Pi, and in Docker.

## Common Commands

```bash
uv sync --group dev          # install deps (incl. dev tools)
uv run prek install          # wire up the hooks (see "Don't Run the Checks Manually")
uv run python -m kbox.main   # run the app (http://localhost:8000)
```

The checks below run automatically on commit, push and in CI. Reach for them
directly only for a targeted run while iterating, not as a gate:

```bash
uv run pytest test/test_queue.py -k reorder   # one test, while iterating
uv run ruff check .                           # lint
uv run mypy kbox/                             # type-check
```

## Driving kbox via Browser Automation

Before using a browser-automation tool against a live kbox instance (e.g. for burn-in
testing), see [docs/development/browser-automation-notes.md](docs/development/browser-automation-notes.md) —
covers native `confirm()` dialogs being silently auto-declined, search form quirks, and
the operator-auth vs. controls-unlock distinction.

## Changing Search Autocomplete

Before changing `kbox/search_suggest.py`, the suggestion handling in
`kbox/web/static/js/search.js`, or `karaoke_search_query()`, see
[docs/development/search-autocomplete.md](docs/development/search-autocomplete.md) —
covers why the YouTube Data API can't serve suggestions (no endpoint, and
`search.list` is capped at 100 calls/day), where the minimum query length and
debounce numbers came from (both measured), why the cache is not what makes this
affordable, and the questions still open until it's tested on real phones.

## Changing the GStreamer Pipeline

Before changing anything in `kbox/streaming/`, see
[docs/development/gstreamer-pipeline.md](docs/development/gstreamer-pipeline.md) — covers
why the video sink lives in its own pipeline, why the render size is fixed and capped,
and a list of things that look like they should work but do not (kmssink already scales
in hardware; `intervideosrc`'s `timeout` does not hold a frame; `inter` elements only
pair up inside one process; CPU percentage hides dropped frames).

# Product Context

This software runs karaoke parties. Primary focus is home karaoke; bar/KJ environments are a secondary consideration (keep flexibility, don't hardcode one mode).

## Design Principles

- **Reliability is paramount.** Mid-song failures embarrass performers and break the shared experience. Prefer graceful recovery (resume from saved position, retry) over clever features.
- **The technology gets out of the way.** Minimize friction everywhere — in identity, in adding songs, in operator controls.
- **Continuous flow.** Dead air kills the energy. Songs auto-advance; the next singer is announced before the current song ends.
- **Self-service for guests.** The host often wants to sing too and shouldn't be stuck on IT duty. Guests manage their own song selections via mobile.

## Identity

- Users identify by **first name or nickname only** — no logins, passwords, emails, or accounts.
- Duplicate names are disambiguated lightly (e.g., "Mike" vs "Mike B."), never via formal registration.

## Queue & Flow

- Songs auto-advance when one ends.
- Display the next singer's name subtly as the current song wraps (not distracting).
- **Fairness**: a non-blocking "soft nudge" (never a hard block) warns a guest when they add a second unplayed song, since there are legitimate reasons for it (adding for someone else, duets, fixing a mistake). Toggle: `duplicate_singer_nudge_enabled` config (group "queue", default on) — operators running strict FCFS can turn it off.
- **No-shows**: handled via the general-purpose "Play Next" / reorder controls (no dedicated bump-down feature — removed in favor of this simpler, more general mechanism).
- **Duets**: idea, not currently implemented — see [issue #130](https://github.com/mdz/kbox/issues/130). No code exists for treating a duet as a single turn today.
- Show queue position, estimated wait time, and song download status on mobile — reduces anxiety and helps people be ready.

## Operator Controls

- Controls are **locked by default** (PIN-protected) to prevent accidental disruption.
- Operator must be able to: skip, pause/resume, seek (recovery), reorder queue, remove songs, adjust pitch per-song.
- Keep controls accessible but unobtrusive — no "million buttons."
- UI must be mobile-friendly so the operator isn't chained to one device.

## Display

- Performer and audience typically see the **same mirrored content** (lyrics/karaoke video on both screens).
- Between songs: show the next performer's name prominently; song title is optional (surprise is part of the fun).
