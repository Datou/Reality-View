# Reality View

Six RGB cameras, a 128-channel LiDAR and CAN motion feed a shared FusionNet encoder. The driving policy reads semantic and occupancy grids. The display projects measured surfaces, tracked vehicles and learned features into a selectable virtual camera.

[3× comparison](rv/media/parking-fv-rv-3x.mp4) · [Normal speed](rv/media/parking-fv-rv-1x.mp4) · [模块详解](rv/RV_ARCHITECTURE.md) · [逐步复现](rv/evaluation/ENTRY_RV.md) · [训练与盲测](rv/evaluation/SHARED_RV.md)

## Preview

![Full driving simulator with navigation, Reality View, front camera, LiDAR and driving controls](docs/rv-driving.png)

**Driving simulator.** The main view follows the car. The four panels on the left show navigation, Reality View, the front camera and LiDAR. Drag in the Reality View panel to rotate or tilt the camera, double-click to recenter, or select **BEV** for a bird's-eye view.

[![FSD dashboard footage above the Reality View parking simulation, both at 3× speed](docs/fv-rv-3x.webp)](rv/media/parking-fv-rv-3x.mp4)

**FSD FV and Reality View · 3× playback.** [Watch the 3× video](rv/media/parking-fv-rv-3x.mp4) · [Watch at normal speed](rv/media/parking-fv-rv-1x.mp4)

The top panel shows a filmed FSD display. The bottom panel shows our simulation, with a translucent car marking the selected space and a blue ribbon tracing the planned path. The two cameras start rising together. The scenes and parking durations differ, so the lower panel holds its final frame after parking. The 3× version keeps the source footage at its recorded speed. The normal-speed version slows that footage to one third.

## Architecture

![Shared perception, driving policy and display](rv/media/parking-architecture.svg)

[Follow one parking maneuver through all ten modules](rv/RV_ARCHITECTURE.md). The walkthrough traces sensor measurements into a driving command and two camera views. It includes a frame-by-frame example, source links and a comparison against the simulator reference.

## Reproduce the model

The [public quickstart](rv/evaluation/ENTRY_RV.md) needs a CUDA GPU and the included weights. After installing the Python dependencies, run this command from the repository root.

```powershell
python -B rv/evaluation/quickstart.py --train-step
```

It generates an eight-frame sensor log, checks the driving output across camera angles and writes two 640 × 360 images and a report to `out/check/shared-rv/quickstart/`. The training step runs in memory. The full closed-loop experiment requires access to the separate private simulator. The [training guide](rv/evaluation/SHARED_RV.md) lists the historical recordings required for retraining. Those recordings are not included.

## Contents

- `bev/` contains the shared preprocessing/model definitions, BEV and front-fusion training code, evaluation scripts, HTTP inference service, and checkpoints.
- `policy-net/` contains the small driving-policy encoder, PyTorch training script, and browser-runtime export code. No policy checkpoint is claimed as a deployment-ready model.
- `rv/` includes the view decoder, sensor fusion, parking experiments and visual comparisons.
- `drive-harness/` holds the local road controller modules used by the simulator experiments.

## Checkpoints

The `bev/model/` directory keeps the latest training/runtime checkpoints together with their evaluation metadata. The primary online pair is:

```text
bev/model/fusion-v5.pt
bev/model/light_head_kenney.pt
```

`bev/model/bev-v5mix.pt` is kept as the latest LiDAR initializer for reproducing front-fusion training.

The checkpoints are project artifacts. Their training datasets are not included in this repository. Keep datasets outside Git and pass their directories to the training scripts.

## Quick start

Create a Python environment with PyTorch, NumPy, Pillow, and SciPy. Start the local service from `bev/`:

```powershell
cd bev
$env:BEV_CKPT = 'model/fusion-v5.pt'
$env:LIGHT_CKPT = 'model/light_head_kenney.pt'
$env:BEV_PORT = '8765'
python bev-serve.py
```

The service accepts the documented `/bev2` and `/light` local HTTP protocols. Training and evaluation entry points are `train-bev.py`, `train-fusion.py`, `train-light.py`, `eval-bev.py`, and `eval-light.py`.

## BEV service check

The BEV panel requires the local inference service to be running. Verify the checkpoint and CUDA device before connecting a client:

```powershell
Invoke-WebRequest http://127.0.0.1:8765/health | Select-Object -ExpandProperty Content
```

The response should report `ckpt: model/fusion-v5.pt`, `dev: cuda`, `has_camera: true`, and `bev_disabled: null`. A blank BEV panel means the client cannot reach the service or the service rejected the frame.

## Provenance

The perception and policy code was developed as a secondary development based on JevPilot. The upstream project is available at [standardagents/jevpilot](https://github.com/standardagents/jevpilot). This repository does not include the upstream simulator or its external decision service. See `UPSTREAM.md` for the audited upstream reference and the scope of the extraction.

## Scope and limitations

This research prototype is for simulation and teaching. The parking controller assumes a straight aisle with perpendicular stalls. The external simulator supplies the sensors and executes control commands.

Training data, generated logs, and intermediate artifacts are intentionally excluded. The released checkpoints reproduce the recorded model configurations, while full retraining requires compatible datasets and a CUDA-capable PyTorch environment.

