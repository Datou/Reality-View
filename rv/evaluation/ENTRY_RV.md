# Reality View 泊车实验

使用 Windows x64、PowerShell 7、Python 3.12、PyTorch CUDA、NumPy、SciPy、Pillow、OpenCV、Chrome、Node 及 MSVC x64 编译工具。导出视频需要 FFmpeg、FFprobe 和微软雅黑。请在仓库根目录执行。

```powershell
git clone -b codex/reality-view-fsd-camera https://github.com/Datou/brilliant-simulator.git simulator
git -C simulator checkout edea1400b13d9cf8c1998714286ae8725a91d27c
npm --prefix simulator ci
npm --prefix simulator run dev -- --host 127.0.0.1 --port 5189
```

保持模拟器运行，在另一窗口执行以下命令。首次编译会生成光栅化 DLL，并从模拟器导出自车显示模型。

```powershell
./rv/evaluation/prepare_drive_view.ps1
./rv/evaluation/run_entry.ps1 -Name garden1 -Seed 552819 -Side right -Benchmark -Python (Get-Command python).Source
```

录像和报告在 out/check/shared-rv/aisle/garden1。第一次会采集，之后沿用同名已完成的传感器记录。更换种子或停车侧时用新名称。参考实拍原片未附带。可用 -Reference 指向本地原片，裁剪参数对应这段 568×320 的中控实拍。

- entry_landscape.js 在采集端布置景物。新增景物参与传感器渲染，碰撞逻辑沿用原模拟器。
- entry_movie.py 校验驾驶指令、路径和视角。shared 目录存基线，environment 目录存多帧融合和静止目标遮挡保持版。两者在画面生成后叠加自车和路径。
- entry_score.py 用无 HUD 画面对比同机位仿真真值。scores.json 按像素累计归一化 RGB 平均绝对误差。
- entry_bench.py 通过传感器回放比较串行、不限速异步和 5 Hz 异步。计时包含编码和显示读回，不包含仿真采集和保存录像。
- python -B rv/evaluation/test_entry_runtime.py 检查队列覆盖、故障回传与遮挡过期。
