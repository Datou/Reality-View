# 共享骨干与 RV 解码器

[架构图](../RV_ARCHITECTURE.md) · [仿真与回放](ENTRY_RV.md)

- FusionNet 从仓库内 bev/model/fusion-v5.pt 加载，类别表由 bev/classes.json 校验。加入了单频段 128 线距离图支持，保留原版双频段输入。
- rv/model/rv.pt 为本次演示使用的解码器，47,064 个参数。移植时仅调整骨干路径并更新源码摘要，保留 original_model 记录旧摘要。模型参数已逐张量核对。自训输出 out/check/shared-rv/rv.pt 优先加载。
- shared_train.py 使用下一帧相机及 LiDAR 自监督训练解码器。shared_data.py 定义开发、验证和测试划分。训练数据和旧实验的中间产物没有上传。使用历史评测脚本前需提供匹配的日志和资产。
- 停车场记录只用于开发和回归测试。上方 FSD 画面来自独立视频，不进入传感器或训练。
