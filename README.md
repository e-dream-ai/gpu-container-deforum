# SD XL Deforum worker image

The RunPod serverless image that renders Deforum animations with [deforum-studio](https://github.com/e-dream-ai/deforum-studio).

Everything a render needs is baked into the image: the SDXL checkpoint, the depth and interpolation models, the bundled LoRAs, ComfyUI, its custom nodes and every Python package. A worker downloads and installs nothing when it starts. It loads the checkpoint once and keeps it in VRAM between jobs.

## Repository structure

```text
├── Dockerfile                        # The image, including every model URL and checksum
├── requirements/
│   ├── constraints.txt               # Pinned versions of every Python package
│   └── overrides.txt                 # Packages swapped in after the install (headless OpenCV, numpy)
├── src/
│   ├── handler.py                    # RunPod entry point: validation, progress, R2 upload
│   ├── predict.py                    # Loads the pipeline once and renders a settings file
│   └── rp_schema.py                  # Input schema
├── test_input.json                   # Sample job for a local run
└── test-settings.txt                 # Sample Deforum settings
```

## How the image is built

The Dockerfile is ordered from what changes least to what changes most, so a normal change rebuilds and re-pushes only the small top layers:

1. **Models and LoRAs.** One `ADD --link --checksum=sha256:…` per file. The build fails if a download does not match its checksum, and BuildKit uses the checksum as the cache key, so a cached file is never downloaded again. `--link` keeps these layers independent of the base image, so a new base image does not re-push them.
2. **apt and Python packages.** Installed from deforum-studio's `setup.py` with `requirements/constraints.txt`. This layer is rebuilt only when `setup.py` or `requirements/` changes, not on every deforum-studio commit.
3. **deforum-studio source, including ComfyUI.** ComfyUI comes from deforum-studio's `src/ComfyUI` submodule, so deforum-studio decides the ComfyUI version. To change it, move the submodule in deforum-studio. The build fails if the submodule is missing.
4. **Custom nodes.** Installed by deforum-studio's own installer, see [Custom nodes](#custom-nodes). The Python sources are compiled to bytecode in the same step.
5. **This repo's `src/`.**

### CI

`.github/workflows/build-and-push.yml` runs on every push to `main` and can be started by hand with another deforum-studio branch and a tag suffix.

- The deforum-studio branch is resolved to a commit and passed as `DEFORUM_REF`, so every image is built from a known commit.
- The image is pushed to `ghcr.io/<owner>/<repo>:<timestamp>-<branch>` and `:latest`.
- The commit is recorded in the label `ai.e-dream.deforum-studio.revision`.
- The build cache is stored in the registry under the `:buildcache` tag, because the GitHub Actions cache is capped at 10 GB and the model and package layers together are larger.

### Local build

Build against a local deforum-studio checkout, including uncommitted changes. The checkout needs its ComfyUI submodule:

```bash
git -C ../deforum-studio submodule update --init
docker buildx build --platform linux/amd64 \
  --build-context deforum-source=../deforum-studio \
  -t deforum-worker:dev .
```

Or against a deforum-studio branch or commit:

```bash
docker buildx build --platform linux/amd64 --build-arg DEFORUM_REF=<branch-or-commit> -t deforum-worker:dev .
```

### Local run

The handler needs the R2 variables from [Configuration](#configuration) and a GPU. `--test_input` runs one job and exits:

```bash
docker run --rm --gpus all --env-file r2.env deforum-worker:dev \
  --test_input "$(cat test_input.json)"
```

## What is baked into the image

| What | Location in the image |
| --- | --- |
| SDXL checkpoint (Protovision XL) | `/deforum_storage/models` |
| Depth models: Midas-3-Hybrid, AdaBins; FILM interpolation | `/deforum_storage/models/other` |
| RIFE interpolation (`rife49.pth`, used by the `RIFE v4.6` engine) | `/deforum_storage/models/other/vfi_rife` |
| RAFT optical flow, EfficientNet weights for AdaBins | `/deforum_storage/torch/hub/checkpoints` |
| EfficientNet code for AdaBins | `/deforum_storage/torch/hub` |
| LoRAs | `/deforum_storage/models/loras` |
| ComfyUI and custom nodes | `/workdir/deforum/src/ComfyUI` |

deforum-studio decides where it looks for each model, so these locations must match its code. The image sets `ROOT_PATH=/deforum_storage` and `TORCH_HOME=/deforum_storage/torch` so that they do.

Not baked:

- **Leres** depth: its weights are licensed for non-commercial use only, and this image is public. It still downloads on first use.
- **Zoe** depth: deforum-studio builds the Zoe model without loading any weights, so there is nothing to bake.
- **Midas-3.1-BeitLarge** and **Depth-Anything**: the worker does not offer them.

### Changing the checkpoint

1. Change the checkpoint `ADD` line in the Dockerfile: URL, `sha256` and file name.
2. Change `MODEL_FILENAME` in `src/predict.py` to the same file name.

### Adding a LoRA

Add one line to the Dockerfile next to the other LoRAs. The file name is the alias used in prompts:

```dockerfile
ADD --link --checksum=sha256:<sha256> \
    https://civitai.com/api/download/models/<version-id>?fileId=<file-id> \
    /deforum_storage/models/loras/<alias>.safetensors
```

Use a LoRA from every keyframe that needs it:

```text
ral-frctlgmtry, <lora:ral-frctlgmtry:1> a fractal landscape
```

Several LoRAs can be chained in one prompt. All keyframes in one animation must use the same aliases and strengths. Different jobs on the same warm worker can use different LoRAs.

### Custom nodes

deforum-studio owns the list of custom nodes and their pinned commits. The build runs its installer once:

```bash
python3 src/deforum/generators/comfy_nodes.py --comfy-path src/ComfyUI --required-only
```

The image sets `COMFY_AUTO_INSTALL=false`, so deforum-studio uses these nodes as they are and does not clone anything when it starts. To change a node or its commit, change it in deforum-studio and rebuild.

`--required-only` leaves out the IP-Adapter and stable-fast nodes. A job that uses an IP-Adapter image fails in this image.

The installer also prepares the Impact Pack so that it does not install its own dependencies when it starts. If a worker log shows `ComfyUI-Impact-Pack: Updating dependencies` or `Reinstall dependencies`, that preparation is broken.

### Python packages

`requirements/constraints.txt` pins every package to the version in the deployed image, so a rebuild cannot pick up a new release by accident. To upgrade a package, change its pin there. `requirements/overrides.txt` replaces OpenCV with the headless build and pins numpy after the main install.

## Configuration

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `R2_BUCKET_NAME` | yes | | Bucket for the rendered video |
| `R2_ENDPOINT_URL` | yes | | `https://<account-id>.r2.cloudflarestorage.com` |
| `R2_ACCESS_KEY_ID` | yes | | R2 API token key |
| `R2_SECRET_ACCESS_KEY` | yes | | R2 API token secret |
| `R2_UPLOAD_DIRECTORY` | no | `test-renders` | Key prefix for uploads |
| `R2_PRESIGNED_EXPIRY` | no | `86400` | Lifetime of the returned video URL, in seconds |
| `REFRESH_WORKER` | no | `false` | See [Worker reuse](#worker-reuse) |

A worker with a missing R2 variable stops at start-up instead of failing after a render.

## Job input and output

Input:

```json
{ "input": { "settings": { "...": "Deforum settings" } } }
```

`video_init_path` and `video_mask_path` may be URLs; they are downloaded before the render.

While rendering, the job reports `progress`, `countdown_ms` and a JPEG `preview_frame` through RunPod progress updates. The output is:

```json
{ "video": "<presigned URL>", "s3_key": "...", "bucket": "...", "expires_in": 86400 }
```

Invalid input and render errors return `error`, which marks the RunPod job as failed.

## Worker reuse

`REFRESH_WORKER` controls what happens to a worker after a job:

| Value   | Behaviour                                                                                                                         |
| ------- | --------------------------------------------------------------------------------------------------------------------------------- |
| `true`  | The container is stopped after every job. Every job pays for the Python start and the checkpoint load.                            |
| `false` | The worker stays up for the endpoint's idle timeout and the next job starts rendering at once, with the checkpoint still in VRAM. |

A job that fails always recycles its worker, whatever the value is, so a broken GPU state is never reused.

With `false`, set the endpoint idle timeout to how long a warm worker should wait for the next job. Idle time is billed.

The endpoint needs no network volume: nothing is read from `/runpod-volume`.
