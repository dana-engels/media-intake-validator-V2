# Media Intake Validator

A React and TypeScript screen for inspecting a video, seeing whether it meets
an example delivery policy, and reopening the saved decision. Flask runs
ffprobe and records the observed metadata, policy version, and reasons in SQLite.

## Quickstart

Use Python 3.10 or later, Node.js 24, and an FFmpeg build with `ffmpeg`, `ffprobe`, and
the `prores_ks` encoder. The commands below use a macOS/Linux shell and run
from the repository root. SQLite is included with standard Python installations;
no separate database server is needed. See [FFmpeg setup](#ffmpeg-setup) first
if the tools are not on your PATH.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m flask --app app:create_app run --host 127.0.0.1 --port 5056
```

Open [the local validator](http://127.0.0.1:5056). Choose a clip, select
**Inspect clip**, and use **Open saved result** or enter its result ID to
retrieve the original decision. The local database is `intake.sqlite3`.

### API example

In a second terminal, generate a MOV and upload it under an MP4 filename.

```sh
samples=$(mktemp -d)
ffmpeg -v error -f lavfi -i color=c=red:s=160x96:r=24 -frames:v 12 \
  -c:v prores_ks -pix_fmt yuv422p10le "$samples/review.mov"
curl -i -F "file=@$samples/review.mov;filename=mislabeled.mp4" \
  http://127.0.0.1:5056/assets/inspect
```

The response is HTTP 201 with `status: needs_review` and two reasons. The API
detects the MOV container and ProRes codec from the upload. Copy the response's
`Location` path into this command. The first upload in a fresh database uses
`/assets/1`.

```sh
curl -i http://127.0.0.1:5056/assets/1
```

The GET returns HTTP 200 and the original decision, including after a restart.
Follow [file inspection](inspection.py), [decision storage](app.py),
and the [real-file integration checks](probe_checks.py).

### More examples

With an FFmpeg build that includes `libx264`, try a file that meets the policy.
The API saves it with HTTP 201 and `status: ready`.

```sh
ffmpeg -v error -f lavfi -i color=c=blue:s=160x96:r=24 -frames:v 12 \
  -c:v libx264 -pix_fmt yuv420p "$samples/ready.mp4"
curl -i -F "file=@$samples/ready.mp4" http://127.0.0.1:5056/assets/inspect
```

To try a failure, upload a plain-text file under a video filename. The API
returns HTTP 422 and creates no asset record.

## How it works

1. `POST /assets/inspect` accepts one uploaded file. The service uses a
   temporary path for inspection and stores the filename for display.
2. `ffprobe` reads the file metadata. The container describes how streams are
   packaged, while the codec describes how video in the stream is encoded.
   The local adapter recognizes a subset of MP4 brands and QuickTime MOV
   and checks that the file contains readable video packets.
3. The example `web-delivery-v1` policy checks for MP4 with H.264. A readable
   video that fails the policy is still a valid intake decision. Unreadable or
   unsupported files fail before the policy runs.
4. SQLite stores the observed metadata, its source, the rule version, the
   decision, and its reasons. `GET /assets/<id>` reads that stored result.
5. The original `POST /assets` endpoint still accepts declared metadata such
   as `{"filename":"clip.mp4","container":"mp4","video_codec":"h264"}`.
   It checks the caller's metadata without inspecting file bytes. Records
   identify their metadata source as `declared` or `inspected`; a declared
   `ready` decision does not establish that a file was inspected.

The [architecture decision record](docs/adr/0001-inspect-file-metadata.md)
explains the choice to inspect bytes and retain the declared-metadata path.

## Sample-only demo

[Open the live sample demo](https://media-intake-validator-dana.onrender.com/).

The demo offers two bundled synthetic clips. `color-bars.mp4` is an MP4
with H.264 and passes the policy. `test-pattern.mov` is a QuickTime MOV with
ProRes and returns both review reasons. The first request for each sample runs
the same ffprobe and policy code as local uploads, saves the result to SQLite,
and returns a link. Subsequent requests reuse that sample's saved decision.
The demo uses its own database and disables both upload and declared-metadata
submission, including from loopback.

Build and run the Docker image to preview the hosted configuration:

```sh
docker build -t media-intake-demo .
docker run --rm -p 127.0.0.1:8080:8080 media-intake-demo
```

Open [the sample demo preview](http://127.0.0.1:8080). To host it on
[Render](https://render.com/docs/docker), create a Docker web service from
this repository using the root Dockerfile and set the health check path to
`/`. Gunicorn binds to the platform's `PORT`. The demo's SQLite file lives
on the container filesystem. If the host replaces that filesystem, run the
sample again to recreate its saved decision.

The sample clips are generated with FFmpeg:

```sh
ffmpeg -v error -f lavfi -i 'smptebars=s=160x96:r=24' -frames:v 12 \
  -c:v libx264 -pix_fmt yuv420p -movflags +faststart samples/color-bars.mp4
ffmpeg -v error -f lavfi -i 'testsrc=s=160x96:r=24' -frames:v 12 \
  -c:v prores_ks -pix_fmt yuv422p10le -movflags +faststart samples/test-pattern.mov
```

## Prototype roadmap

- [x] Apply the example policy and persist decisions in SQLite.
- [x] Inspect real files, handle invalid uploads, and document a synthetic demo.
- [x] Inspect and reopen decisions in one screen. Package a sample-only demo.
- [ ] Extend the policy to cover additional delivery requirements and sample formats.
- [ ] Evaluate job queues, duplicate submissions, and deployment isolation if
  the prototype grows beyond a local demonstration.

The upload endpoint accepts a subset of MP4 and MOV files with one video
stream. `POST /assets/inspect` accepts requests only from loopback addresses
(localhost); non-loopback clients receive HTTP 403. The entire upload request,
including multipart overhead, is limited to 25 MiB; larger requests receive
HTTP 413. The ffprobe subprocess has a five-second timeout. The declared-metadata
endpoint does not apply these upload-specific access and request-size restrictions.

`ready` covers the requirements of the example delivery policy. The validator
checks metadata and readable packets without decoding the full video.

## Verify

Install the development requirements in your project virtual environment.
They include the same pinned Ruff version that CI uses.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m ruff check .
.venv/bin/python -m ruff format --check .
.venv/bin/python -m unittest -v
```

To apply the formatter locally, run `.venv/bin/python -m ruff format .`.

The API unit tests can run without FFmpeg. The real-file tests generate
synthetic clips and exercise `ffprobe` through the upload endpoint. They need
both `libx264` and `prores_ks` encoders. Run them with
`.venv/bin/python -m unittest -v probe_checks`.

### FFmpeg setup

On Ubuntu 24.04 (the CI environment), install the distribution package:

```sh
sudo apt-get update
sudo apt-get install --yes ffmpeg
```

On macOS with Homebrew already installed, use
[`brew install ffmpeg`](https://formulae.brew.sh/formula/ffmpeg).
For other systems, see the [FFmpeg download page](https://ffmpeg.org/download.html).
Installation can change system packages; use the route appropriate to your machine.

Check that the executables and fixture encoders are available before running
the media examples or real-file tests:

```sh
ffmpeg -version
ffprobe -version
ffmpeg -hide_banner -encoders
```

The encoder list must include `prores_ks` for the renamed-MOV quickstart and
`libx264` for the ready-MP4 example and full real-file suite. These tools are
external programs, so installing the Python requirements alone does not supply them.

### Automated checks

The [CI workflow](.github/workflows/ci.yml) runs on pushes and pull requests
to `main` and can also be run manually. It uses Ubuntu 24.04, runs API tests
on Python 3.10 and 3.14, and runs Ruff lint, Ruff formatting, and the six
real-file checks on Python 3.14. The media job installs FFmpeg and checks both
encoders before testing.
The tests use temporary SQLite databases and verify that saved decisions can
be retrieved after creating a new application instance with the same database.

Open [Actions → CI](https://github.com/dana-engels/media-intake-validator-V2/actions/workflows/ci.yml),
select a run, and open a job to see its commands and results for that commit.
Each run installs dependencies. The container job builds the production browser
bundle and exercises the demo through Gunicorn on Linux.
