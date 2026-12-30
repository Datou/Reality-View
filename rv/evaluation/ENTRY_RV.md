# 从空目录复现 Reality View 泊车实验

[十个模块怎样工作](../RV_ARCHITECTURE.md) · [训练与评测](SHARED_RV.md) · [三倍速对照](../media/parking-fv-rv-3x.mp4)

先选要验证的内容。以下命令使用 Windows x64 和 PowerShell 7。克隆项目后在仓库根目录执行。

| 路线 | 能验证什么 | 还需要什么 |
|---|---|---|
| A 公开示例 | 六路 RGB、雷达和 CAN → 共享特征 → 空位确认、两个视角、一次解码器更新 | NVIDIA GPU 和 CUDA 版 PyTorch |
| B 完整仿真 | 控制器实际驱动车辆、倒车入库、交互、无界面评分、异步基准 | 可读的 [brilliant-simulator](https://github.com/Datou/brilliant-simulator) 私有仓库、Chrome、Node、MSVC 和 FFmpeg |
| C 原始训练 | 重新训练 RV 解码器，在未见场景冻结并评分 | 历史传感器日志、夜景采集与评测资源。原始数据未随仓库发布 |

## A　先跑公开示例

### 1　安装依赖并确认显卡

本次使用 Python 3.12.10、PyTorch 2.8.0+cu128 和 RTX 4090。需要兼容的 NVIDIA 驱动。当前没有 CPU 推理实现。

```powershell
git clone https://github.com/Datou/Reality-View.git
Set-Location Reality-View
py -3.12 -m venv .venv
$py = (Resolve-Path .venv/Scripts/python.exe).Path
& $py -m pip install torch==2.8.0 --index-url https://download.pytorch.org/whl/cu128
& $py -m pip install numpy==2.2.6 scipy==1.16.2 Pillow==11.3.0 opencv-python-headless==4.13.0.92
& $py -c "import torch; print(torch.__version__, torch.cuda.is_available()); print(torch.cuda.get_device_name(0))"
```

最后一条应打印 `True` 和显卡名称。每次重开 PowerShell，先回仓库根目录并重新设置 `$py`。

### 2　核对公开权重

```powershell
Get-Content SHA256SUMS | Where-Object { $_ -match '  (bev/model/fusion-v5|rv/model/rv)\.pt$' } | ForEach-Object {
    $expected, $file = $_ -split '\s+', 2
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash -ne $expected) { throw "Checksum mismatch $file" }
    Write-Output "OK $file"
}
```

应出现两行 OK。[加载器](shared_live.py)还会比较解码器中保存的骨干和 `shared_model.py` 摘要。若不匹配，先检查是否修改了文件或换行符。自训练的 `out/check/shared-rv/rv.pt` 优先于公开权重。公开示例遇到这种情况会提示改用空目录，例如 `$env:RV_DATA = Join-Path $PWD 'out/clean'`。后续示例路径假定未设置该变量。

### 3　生成传感器，执行前向推理和一次可选更新

```powershell
& $py -B rv/evaluation/quickstart.py --train-step
$demo = 'out/check/shared-rv/quickstart'
Get-Content "$demo/report.json"
Get-ChildItem $demo
```

[quickstart.py](quickstart.py) 在临时目录里用射线与地面、三个长方体求交，生成 8 帧照片、测距和 CAN。模型只读取这些传感器文件。控制器依次读取第 4、5、6 帧的状态。两次相机查询共享第 6 帧的状态，脚本检查前后两张驾驶平面逐元素相同。第 7 帧只在训练步骤提供监督。省略 `--train-step` 即只推理。不会写回模型。

| 产物或字段 | 本次实测 | 可以排查什么 |
|---|---|---|
| `steps` 和 `bay` | `search → search → stage`，右侧车位宽约 3.28 米 | 连续三帧是否确认同一个空位 |
| `shared`、`drive.npy` | 96×256×256、2×256×256 | 感知和驾驶输出形状 |
| `query`、`yaw-0.png`、`yaw-35.png` | 32×360×640，两张 640×360 图 | 镜头是否变化，模型输出有无非有限值 |
| `cache_hits`、`cache_misses` | 2、7 | 第 6 帧再次使用第 2、4 帧的编码 |
| `decoder_step` | 32 个候选裁块，前 24 个参与更新，损失约 0.0353 | 是否有深度监督、有效梯度，解码器权重是否变化，骨干是否保持冻结 |

浮点数不用逐位相等。两张图是原始解码结果，场景使用简化的色块几何，没有自车、车身网格、场景地图和提示图层。控制命令不会反过来改变固定短片。要验证真的能停进去，继续 B。

## B　完整仿真和闭环验收

### 4　准备模拟器与工具

本次在有仓库权限的机器上，使用 Node 25.4.0、npm 11.19.0、VS 2022 的 MSVC x64 工具、Windows SDK、FFmpeg/FFprobe 8.0.1 和系统微软雅黑。

```powershell
git clone -b codex/reality-view-fsd-camera https://github.com/Datou/brilliant-simulator.git simulator
git -C simulator checkout edea1400b13d9cf8c1998714286ae8725a91d27c
npm --prefix simulator install --no-save --no-audit --no-fund
npm --prefix simulator ls vite @playwright/test --depth=0
Get-Command ffmpeg, ffprobe
Test-Path 'C:/Program Files/Google/Chrome/Application/chrome.exe'
Test-Path 'C:/Windows/Fonts/msyh.ttc'
```

这次安装得到 Vite 8.3.0、Playwright Test 1.63.0。该提交的锁文件在 npm 11.19.0 下执行 `npm ci` 会因缺少可选平台依赖报 `EUSAGE`。上述安装方式已在干净目录验证，不改写包清单或锁文件。若无法克隆私有仓库，请先走 A。仅克隆上游 JevPilot 不能提供定制采集接口和自车资产。

### 5　启动仿真并编译显示组件

窗口一保持运行。关闭开发热更新可以避免改动前端时重置正在采集的页面。

```powershell
$env:CAPTURE_NO_HMR = '1'
npm --prefix simulator run dev -- --host 127.0.0.1 --port 5198 --strictPort
```

窗口二回到 Reality-View 根目录。若使用其他端口，下文 `RV_PORT`、`-Vite`、`-Port` 要一致。

```powershell
$py = (Resolve-Path .venv/Scripts/python.exe).Path
$env:RV_PORT = '5198'
./rv/evaluation/prepare_drive_view.ps1 -Vite 5198
Get-Item out/check/shared-rv/unified/geometry640_raster.dll, out/check/shared-rv/unified/hero.bin
& $py -B rv/evaluation/test_entry_runtime.py
```

[准备脚本](prepare_drive_view.ps1) 编译光栅化 DLL，再通过浏览器导出自车模型。本次得到 2,474 个三角形。两个文件都应存在，三个运行时测试应通过。若修改了 `RV_DATA`，还需显式传入 `-Root "$env:RV_DATA/shared-rv"`。

### 6　跑一次能重复核查的闭环

```powershell
./rv/evaluation/run_entry.ps1 -Name docs01 -Seed 552819 -Side right -Port 5198 -Benchmark -Python $py
$run = 'out/check/shared-rv/aisle/docs01'
Get-Content "$run/result.json"
Get-Content "$run/environment/events.json"
Get-Content "$run/bench/summary.json"
```

[run_entry.ps1](run_entry.ps1) 遇到已完成的同名记录会复用旧传感器数据。要重新采集或修改场景，用新名称。比如把 `-Name docs01 -Seed 552819 -Side right` 换成 `-Name docs02 -Seed 552822 -Side left`。若中途退出留下半成品，也用新名称。

| 顺序 | 入口 | 检查点 |
|---|---|---|
| 1 | [entry_drive.py](entry_drive.py) | `index.json`、`images/`、`ranges.bin` 是观测。`path.json` 是规划。`audit.json` 和 `result.json` 用于核对执行结果 |
| 2 | [entry_movie.py](entry_movie.py) 的 `--common` | `shared/` 下的基础渲染。重新计算每帧驾驶命令和路径，与原记录逐帧比对 |
| 3 | 同一脚本的 `--environment` | `environment/075-raw.png` 不含提示层，`075.png` 含自车、蓝条和目标车。`parking-rv.mp4` 与 `parking-rv-3x.mp4` 分别按 5 和 15 帧/秒播放 |
| 4 | [entry_score.py](entry_score.py) | `environment/075-compare.png` 从上到下为同一时刻的基础版、环境融合版、仿真参考。`environment/scores.json` 提供各区域误差 |
| 5 | [entry_bench.py](entry_bench.py) | `bench/summary.json` 给出串行、异步及定速回放的指令数、显示数、丢包与耗时 |

**成功判据**　`last` 为 `parked`、`stopped` 为真、`crash` 为空、`clearance` 大于零。脚本还会校验种子和左右侧。本次公开代码基线 `f6399b9` 实测 111 个控制时刻，车身最终最小边界余量约 0.587 米，角度偏差约 −0.21°。这只说明该仿真案例成功。

| 回放模式 | 控制指令 | RV 显示 | 丢弃的待显示包 | 指令速率 | 显示速率 |
|---|---:|---:|---:|---:|---:|
| 串行 | 111 | 111 | 0 | 4.56 Hz | 4.56 Hz |
| 不限速异步 | 111 | 44 | 67 | 13.08 Hz | 5.07 Hz |
| 5 Hz 节拍异步 | 111 | 111 | 0 | 5.02 Hz | 4.96 Hz |

这些是一次 4090 机器回放的测量值，包含模型和显示读回，未计入实时传感器生成、网页网络和视频编码。定速组从提交计时到画面读回的 P95 约 300 毫秒，平均速率达到约 5 Hz 不代表每帧都在 200 毫秒内显示。

### 7　再试网页交互

保持窗口一运行，在窗口二执行。端口 5198 提供传感器场景，8795 提供泊车页面。

```powershell
$env:RV_PORT = '5198'
& $py -B rv/evaluation/parking_web.py --port 8795 --seed 552819 --side right
```

打开[本地泊车页](http://127.0.0.1:8795/)，点击“开始泊车”。暂停后记录帧号，拖动改变方向和俯角，切换 BEV，再切回 RV 并双击复位。暂停期间帧号应保持不变。如需自动检查，在第三个终端运行 `node rv/evaluation/test_parking_web.mjs`。它会重置共享的本地仿真。用 Ctrl+C 关闭各自的服务。

### 8　如何生成 README 的上下对照

[正常速度](../media/parking-fv-rv-1x.mp4) 和 [三倍速](../media/parking-fv-rv-3x.mp4) 均可直接观看。重新制作上下对照时，需自行提供有权使用的同一段实拍素材。普通泊车复现不需要它。

```powershell
& $py -B rv/evaluation/compare_fv.py --reference 'D:/video/reference.mp4' --run "$run/environment"
```

脚本的裁剪参数对应 568×320 的参考原片，其他素材需要重新标定画面范围和升镜时间。脚本以倒车后第一次镜头升高为锚点，输出两段 640×800 无声 MP4 和 `fv-rv-sync.json`。原片标注为 3 倍速，三倍速版保留原片速度，正常速度版将原片慢放到三分之一。输出封装为 30 fps，传感器仍是 5 Hz。下方提前停稳时有定格说明。

**版本差异**　首页视频采用后续车道跟随版本，包含 106 帧 RV。上表的实测来自公开基线的 111 帧，两者都在第 13 秒开始转俯视。基线在搜索阶段沿直线前进，不能仅凭相同种子重现后续版的每个像素。完整道路界面截图与这里的独立泊车页也属于不同入口。
