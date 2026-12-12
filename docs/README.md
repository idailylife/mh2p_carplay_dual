# 技术参考文档

本目录保留 Audi A8 (D5) `MH2p_AS_AUG35_P2873` 双屏方案的核心逆向证据、基线哈希与架构依据（早期阶段日记与已失效的探索计划已清理，历史记录保留在 Git 中）。

| 文档 | 内容 |
| --- | --- |
| [固件静态分析](firmware-analysis.md) | 原厂 P2873 固件包哈希、QNX6/MIFS/EFS 提取结果、`libairplay.so` 类型 111 缺失分支地址与显示映射 |
| [原厂仪表地图隐藏链](native-map-gating.md) | 手机取得 NAVI 所有权后 `GALHandler` → ChoiceModel `4000032` → 指南针页与 `viewSetVisible(false)` 调用链（Java 补丁直接依据） |
| [实车首次备份与原版比对](live-baseline.md) | 实车 39 个文件的只读备份、核心组件 SHA-256 基线与车上既有 `FullScreenAACPCL.jar` 冲突检查 |
| [仪表图层 33/62 接管与恢复](display-handover.md) | `DisplayManager` 内部 display 4 组合 `[41, 33] <-> [41, 62]` 实车验证、Screen 诊断与恢复约束 |
| [v1256 参考实现静态拆解](v1256-reference.md) | 同代 P2873 参考实现的 `/info` 字段结构、SETUP 111、`/cluster_h264_shm` 格式与 `famC` DisplayManager 机制 |
