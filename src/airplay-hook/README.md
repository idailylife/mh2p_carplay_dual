# AirPlay Stream-111 Hook (`src/airplay-hook`)

面向 2019 Audi A8 (D5) `MH2p_AS_AUG35_P2873` 的 freestanding ARM32 `LD_PRELOAD` 共享库，部署到车机 `/mnt/app/eso/bin/apps/p2873_observer.so`，由 `deploy/dio_manager.wrapper` 注入原厂 `dio_manager`。

## 核心能力

导出并拦截 `libairplay.so` 中的两个函数（加载时校验原函数前 16 字节 Thumb 指令前缀，不匹配自动静默直通）：

1. **`AirPlayCopyServerInfo`**（当 `MH2P_CAP_PROBE=1` 且 `/tmp/p2873-cap-apply` 存在时）：
   - 根键写入 `extendedFeatures = ["altScreen", "viewAreas"]`；
   - 补全主屏 `displays[0]` 的 `uid`、`cornerMasks`、`nightMode`、`limitedUI`、`limitedUIElements`、`initialVideoStreams`；
   - 构造仪表 `displays[1]`：`name="Instrument Cluster"`、`type=111`、`1920×720@30fps`、`292×110 mm`、`safeArea=(500, 155, 940, 370)`、`uid`/`uuid="C1057E12-A0D1-4E20-B0C0-1057E12A0D10"`、`initialVideoStreams=[{uuid:"D1057E12-A0D1-4E20-B0C0-1057E12A0D11"}]`；
   - 同步设置 `displayPanels` 并将缺少 `displayUUID` 的 `hidDevices` 绑定到主屏 `displays[0].uuid`。
2. **`AirPlayReceiverSessionSetup`**：
   - 首包 session SETUP（含 `features`）响应中保留原项并追加 `enabledFeatures = [..., "altScreen", "viewAreas"]`；
   - 收到 `type=111` 流请求时在响应 `streams` 中追加 `{type: 111, dataPort: 6100}`，并在后台线程监听 `AF_INET6` TCP `:6100`；
   - 通过原厂 `PairingSessionDeriveKey` 与 `chacha20_poly1305_*` 解密视频流，收到首包 AVCC 后调用 `AirPlayReceiverSessionSendCommand` 下发 `showUI("maps:/car/instrumentcluster")` 与 `forceKeyFrame`；
   - 将解密后的 Annex-B H.264 帧写入 POSIX 共享内存 `/cluster_h264_shm`（16 MiB 环形缓冲，魔数 `0x48323634`），断连时将 `flags` 置 `0` 通知 `p2873_cluster_player` 释放 Layer `"62"`。

## 环境变量与控制文件

| 变量 / 文件 | 作用 |
| --- | --- |
| `MH2P_OBSERVE_SETUP=1` | 启用 Hook 初始化与协商日志 |
| `MH2P_CAP_PROBE=1` | 允许双屏能力声明与 Stream 111 接收 |
| `MH2P_OBSERVE_LOG` | 日志路径（默认 `/tmp/p2873-observer.log`，生产包装器设为 `/dev/shmem/p2873-observer.log`） |
| `/tmp/p2873-cap-apply` | 运行期生效开关；删除后下次会话回退原厂单屏 |
| `/tmp/p2873-dump-h264` | 可选调试开关；存在时同步将解密流录盘到 `/tmp/alt111.h264`（上限 2 MiB） |

## 构建与宿主测试

```bash
# 1. 主机单元测试（使用模拟 CoreFoundation 对象验证被动日志与双屏 schema / SETUP 111）
python3 src/airplay-hook/test_observer.py

# 2. 交叉编译为 ARM32 EABI5 共享库（输出到 src/airplay-hook/build/libp2873_observer.so）
PYTHONPATH=data/tools/python python3 src/airplay-hook/build.py

# 3. 静态 ELF 合约检查（软浮点、仅依赖 libc.so.3、无 textrel / W+X、精确导入导出表）
PYTHONPATH=data/tools/python python3 src/airplay-hook/verify_elf.py \
  src/airplay-hook/build/libp2873_observer.so
```

## 衍生与许可声明

本模块衍生自 [fifthBro/mh2p-cluster](https://github.com/fifthBro/mh2p-cluster)（`v1256`，CC BY-NC-SA 4.0），沿用了其 `/info` 第二屏能力字段结构与 UUID、SETUP 111 响应追加与监听端口列表（`6100/6200/7100`）以及 `/cluster_h264_shm` 共享内存约定（魔数 `0x48323634`），并结合 [MHI2Q-CarPlay-AltScreen](https://github.com/yuedizhibo/MHI2Q-CarPlay-AltScreen) / [mib2q-carplay-rgi](https://github.com/luka-dev/mib2q-carplay-rgi) 的 CarPlay Stream 111 协商模式，面向 Audi A8 (D5) `MH2p_AS_AUG35_P2873` 进行了源码级适配。本模块随仓库以 **[CC BY-NC-SA 4.0](../../LICENSE)** 协议发布。
