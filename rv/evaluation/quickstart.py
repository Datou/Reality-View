"""Run the public FusionNet/RV weights on a procedural six-camera sensor log.

No simulator checkout, recorded data, native rasterizer or ego asset required.
The optional optimisation step updates an in-memory copy of the decoder only.
"""
import argparse
import json
import math
from pathlib import Path
import tempfile

import cv2
import numpy as np
import torch

from shared_model import Clip, OUT, features, orbit
from shared_stream import StreamEncoder
from shared_live import decoder
from shared_train import record, losses
from aisle_policy import Aisle
from bev_common import direction_table


def trace(origin, rays):
    """Intersect a ground plane and three boxes. Use the same geometry for both sensors."""
    d = np.where(abs(rays) < 1e-7, 1e-7, rays)
    dist = np.where(d[..., 2] < 0, -origin[2] / d[..., 2], np.inf)
    x, y = (origin + d * np.minimum(dist, 120)[..., None])[..., :2].transpose(2, 0, 1)
    rgb = np.empty(rays.shape, np.uint8)
    rgb[:] = [90, 96, 111]
    rgb[abs(x) > 12] = [103, 149, 110]
    rgb[(abs(x) < .07) & (y % 4 < 2)] = [240, 194, 57]
    rgb[(x > 5) & (x < 11) & (abs((y - 1) % 3.3 - 1.65) < .08)] = 245
    rgb[dist > 120] = [185, 214, 229]
    for lo, hi, color in [
        ((6, 3.3, 0), (10, 5.3, 1.6), (206, 83, 48)),
        ((6, -3.3, 0), (10, -1.3, 1.6), (41, 139, 87)),
        ((-14, 9, 0), (-6, 19, 6), (162, 168, 180)),
    ]:
        a, b = (lo - origin) / d, (hi - origin) / d
        start, end = np.minimum(a, b).max(2), np.maximum(a, b).min(2)
        hit = (start > 0) & (start < end) & (start < dist)
        dist[hit] = start[hit]
        rgb[hit] = color
    return rgb, np.where(dist < 120, dist, 0)


def make_log(folder):
    lidar = dict(channels=128, azimuths=1024, core=128, wide=0, range=120,
                 mountAhead=.4, mountHeight=1.52, verticalFovDeg=[-22.5, 22.5])
    beams = direction_table(lidar)
    focal = 240 / math.tan(math.radians(35))
    v, u = np.mgrid[:288, :480].astype(np.float32) + .5
    local = np.stack([(u - 240) / focal, (v - 144) / focal, np.ones_like(u)], -1)
    calib, rays, frames = [], [], []
    for j, yaw in enumerate([0, 60, 120, 180, -120, -60]):
        c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
        pose = [[c, 0, s, 0], [-s, 0, c, .4], [0, -1, 0, 1.52]]
        calib.append(dict(id=j, yaw=yaw, w=480, h=288, c2e=pose,
                          fovY=math.degrees(2 * math.atan(144 / focal))))
        rays.append(local @ np.float32(pose)[:, :3].T)
    with (folder / 'ranges.bin').open('wb') as f:
        for i in range(8):
            origin = np.float32([0, .4 + i / 5, 1.52])
            _, ranges = trace(origin, beams)
            np.rint(ranges * (65535 / 120)).astype('<u2').tofile(f)
            names = []
            for j, ray in enumerate(rays):
                rgb, _ = trace(origin, ray)
                name = f'{i}-{j}.png'
                if not cv2.imwrite(str(folder / name), rgb[..., ::-1]):
                    raise IOError(name)
                names.append(name)
            frames.append(dict(t=i / 5, can=dict(speed=1., yawRate=0.), imgs=names))
    meta = dict(hz=5, calib=calib, lidar=lidar, frames=frames)
    (folder / 'index.json').write_text(json.dumps(meta), encoding='utf8')


def train_step(encoder, clip, net):
    # Frame 7 is the target for frame 6. It is never used by the driving loop.
    crops = record(encoder, clip, 6, 'day', np.random.default_rng(642))
    if not crops[:, 35].any():
        raise RuntimeError('Missing depth support')
    net.train()
    opt = torch.optim.AdamW(net.parameters(), lr=.002)
    terms = losses(net, crops[:24].cuda().float(), True)
    loss = terms @ terms.new_tensor([1., .35, .12, .12])
    loss.backward()
    norm = torch.nn.utils.clip_grad_norm_(net.parameters(), 2., error_if_nonfinite=True)
    if norm.item() == 0 or any(p.grad is not None for p in encoder.m.parameters()):
        raise RuntimeError('Unexpected gradient flow')
    before = net.net[-1].weight.detach().clone()
    opt.step()
    if torch.equal(before, net.net[-1].weight):
        raise RuntimeError('Decoder weights did not change')
    return dict(loss=loss.item(), grad_norm=norm.item(), crops=len(crops))


def run(folder, dest, train):
    clip = Clip(folder)
    encoder, net, policy = StreamEncoder(), decoder(), Aisle()
    report = dict(device=torch.cuda.get_device_name(), steps=[])
    for t in (4, 5, 6):
        state = encoder.encode(clip, t, 'day')
        phase, cmd, path = policy.step(state, clip.idx['frames'][t])
        report['steps'].append(dict(frame=t, phase=phase, cmd=cmd, path_points=len(path)))
    report['bay'] = policy.bay
    drive = state['drive'].clone()
    if drive.shape != (2, 256, 256) or state['shared'].shape != (96, 256, 256):
        raise RuntimeError('Unexpected feature shape')
    dest.mkdir(exist_ok=True, parents=True)
    np.save(dest / 'drive.npy', drive.cpu().numpy())
    with torch.no_grad():
        for yaw in (0, 35):
            x, _, _ = features(state, orbit(yaw))
            rgb, inv_depth = net(x[None])
            if x.shape != (32, 360, 640) or not torch.isfinite(rgb).all() or not torch.isfinite(inv_depth).all():
                raise RuntimeError('Invalid camera query')
            image = (rgb[0].permute(1, 2, 0) * 255).round().byte().cpu().numpy()
            if not cv2.imwrite(str(dest / f'yaw-{yaw}.png'), image[..., ::-1]):
                raise IOError(dest)
    if not torch.equal(state['drive'], drive):
        raise RuntimeError('Display changed driving state')
    report.update(shared=list(state['shared'].shape), drive=list(drive.shape),
                  query=list(x.shape), cache_hits=encoder.hits, cache_misses=encoder.misses)
    if train:
        report['decoder_step'] = train_step(encoder, clip, net)
    payload = json.dumps(report, indent=2, allow_nan=False)
    (dest / 'report.json').write_text(payload, encoding='utf8')
    print(payload)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--train-step', action='store_true')
    parser.add_argument('--out', type=Path, default=OUT / 'quickstart')
    args = parser.parse_args()
    if not torch.cuda.is_available():
        parser.error('A CUDA-enabled PyTorch installation and GPU are required')
    if (OUT / 'rv.pt').exists():
        parser.error('A local decoder overrides the published weights. Set RV_DATA to a fresh directory.')
    torch.manual_seed(642)
    with tempfile.TemporaryDirectory() as directory:
        make_log(Path(directory))
        run(Path(directory), args.out, args.train_step)
