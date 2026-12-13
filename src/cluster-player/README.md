# Cluster Player (`src/cluster-player`)

面向 2019 Audi A8 (D5) `MH2p_AS_AUG35_P2873`（QNX 6.6.0 / Tegra K1 ARM32）的独立 NvMedia H.264 硬件解码与 QNX Screen Layer `"62"` 渲染守护进程。

## 功能与实车验证结果

- **实时共享内存模式（`--shm --daemon`）**：消费 `src/airplay-hook/observer.c` 写入 `/cluster_h264_shm`（16 MiB 环形缓冲，魔数 `0x48323634`）的实时 Annex-B H.264 帧，通过 `libnvmedia.so` + `libnvparser.so`（`NvMediaVideoDecoderCreateEx` → YV12 sibling → `screen_blit` → RGBX8888 `SCREEN_PROPERTY_ID_STRING="62"`）以 `1920×720` native 1:1 渲染，单帧 `blit+post` 耗时 1–2 ms，0 错误。
- **离线文件回放模式（`--file <path.h264>`）**：支持直接回放原始 Annex-B H.264 文件用于离线诊断。
- **生命周期与心跳**：活跃出帧期间每 1 秒刷新 `/tmp/p2873_cluster_active`；检测到 `shm->flags == 0`（CarPlay 断连）时释放解码器与 Layer `"62"` 并在 `--daemon` 模式下等待下次重连。

## 构建

构建脚本使用 [luka-dev/qnx65-armv7-toolchain](https://github.com/luka-dev/qnx65-armv7-toolchain)（固定提交 `baa45224`）的 QNX 6.5 ARMv7 sysroot（位于 `data/tools/qnx65/`）、本地 `data/tools/qnx66/screen.h` 与 Clang/LLD 18，并在构建目录中动态生成仅供链接的 `libscreen.so.1` stub（不依赖 `tmp/`），链接后通过 `pyelftools` 自动校验 ARM32 ELF 合约：

```bash
python3 src/cluster-player/build.py
```

产物位于 `src/cluster-player/build/p2873_cluster_player`（`ELF32 ARM`, soft-float EABI5, `/usr/lib/ldqnx.so.2`, `NEEDED: libscreen.so.1, libc.so.3`）。

## 衍生与许可声明

本模块的 `/cluster_h264_shm` 环形缓冲格式（魔数 `0x48323634`）与 Screen Layer `"62"` 窗口注册设计衍生自 [fifthBro/mh2p-cluster](https://github.com/fifthBro/mh2p-cluster)（`v1256`，CC BY-NC-SA 4.0），随仓库以 **[CC BY-NC-SA 4.0](../../LICENSE)** 协议发布。
