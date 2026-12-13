# Audi A8 (D5) MH2p CarPlay 仪表独立双屏

面向 **2019 Audi A8 (D5)**、`MH2p_AS_AUG35_P2873`（QNX 6.6.0 / NVIDIA Tegra K1 ARM32）的无线 CarPlay 独立仪表地图实现。

- **中控主屏**保持常规 CarPlay（Home / 音乐 / 任意应用），**虚拟座舱（仪表）**在原厂导航页独立渲染 1920×720 苹果地图视频流。
- **不改写原厂固件分区或 `/ifs/lsd.jxe`**，全部通过 `LD_PRELOAD` Hook、独立 NvMedia 解码守护进程、3 个类的 Java 1.4 覆盖 JAR 与 ModKit 开机钩子实现，支持热熔断与一键无损卸载回原厂。
- **上游衍生与许可声明**：本项目架构与核心协议约定衍生自 [fifthBro/mh2p-cluster](https://github.com/fifthBro/mh2p-cluster)（`v1256`），依据其相同方式共享条款，本仓库采用 **[CC BY-NC-SA 4.0](LICENSE)** 协议发布（署名-非商业性使用-相同方式共享，禁止商业用途）。另注：上游 `fifthBro/mh2p-cluster` 本身也已以车型 ID `6_5` 支持 Audi A8 D5（含 CarPlay、Android Auto、转向引导框与 HUD）。

## 架构概览

```mermaid
flowchart LR
    iPhone["iPhone Wireless CarPlay<br/>Stream 111 (1920x720@30 H.264)"]
    Hook["src/airplay-hook<br/>p2873_observer.so (LD_PRELOAD)<br/>/info + SETUP 111 + ChaCha20 解密"]
    SHM["POSIX SHM<br/>/cluster_h264_shm (16 MiB ring)"]
    Player["src/cluster-player<br/>p2873_cluster_player (--shm --daemon)<br/>NvMedia 硬解 -> Screen Layer 62"]
    HB["1s 心跳文件<br/>/tmp/p2873_cluster_active"]
    Java["src/java-patch<br/>P2873DualCluster.jar (Java 1.4)<br/>DisplayManager [41,33]<->[41,62]<br/>GALHandler 压制指南针 + 6s 熔断"]

    iPhone -->|AF_INET6 TCP :6100| Hook
    Hook -->|Annex-B H.264| SHM
    SHM --> Player
    Player -->|写入/刷新| HB
    HB -->|400ms 轮询| Java
```

## 目录结构

| 路径 | 作用 |
| --- | --- |
| [`src/airplay-hook/`](src/airplay-hook/README.md) | 注入原厂 `dio_manager` 的 `LD_PRELOAD` 库：声明 `altScreen`、协商 Stream 111、ChaCha20-Poly1305 解密、发送 `showUI`/`forceKeyFrame` 并写入 `/cluster_h264_shm` |
| [`src/cluster-player/`](src/cluster-player/README.md) | 独立 NvMedia H.264 硬解 + QNX Screen Layer `"62"` 渲染守护进程（1920×720 native 1:1），负责断连释放与 1 秒心跳 |
| [`src/java-patch/`](src/java-patch/README.md) | 仅含 3 个 class 的 Java 1.4 (`v48.0`) 字节码补丁构建器与 `-Xverify:all` 校验测试（自动切换 `[41,33] <-> [41,62]`、保留 KDK/Tab、同步位置、压制指南针、6 秒 dead-man 回退） |
| [`deploy/`](deploy/README.md) | 实车持久化部署脚本、`dio_manager` 包装器、ModKit 开机脚本与一键回滚原厂脚本 |
| [`tools/vehicle-access/`](tools/vehicle-access/README.md) | 首次通过 MH2p SD ModKit v2 安装 USB 以太网 SSH 访问（r04）与只读基线采集工具 |
| [`tools/firmware/`](tools/firmware/README.md) | 离线固件解包（QNX6 / MIFS）、ARM 反汇编、JAR 检查、CarPlay plist 汇总与基线校验脚本 |
| [`tools/display-probe/`](tools/display-probe/README.md) | Stage-1 独立 Layer `"62"` 图形诊断测试探针（不依赖 CarPlay） |
| [`docs/`](docs/README.md) | 固件静态分析、原厂地图隐藏链、实车基线哈希与 Layer 62 显示交接记录 |

## 快速开始

### 构建与离线测试

前提：本地 `data/` 已按 [`docs/firmware-analysis.md`](docs/firmware-analysis.md) 准备好离线固件提取结果（`data/extracted/app/eso/hmi/lsd/lsd.jar`）、实车基线备份（`data/vehicle-access/live-backup-20261011/`）及交叉编译工具链（`data/tools/{llvm,qnx65,qnx66,jre,python}`），均由 `.gitignore` 排除。

```bash
# 交叉编译全部 3 个车端组件并执行 ELF / 字节码校验
make build

# 运行全部主机单元测试（AirPlay Hook、Java 字节码、SSH 接入、离线固件工具、显示探针）
make test
```

### 实车部署与回滚

前提：已通过 [`tools/vehicle-access/`](tools/vehicle-access/README.md) 开启 USB 以太网 SSH（默认 `root@172.16.250.248:2012`，密钥 `~/.ssh/mh2p-dev-p2873`）。

```bash
# 重新编译、校验并持久化部署到车机（部署后需重启 MMI 使 JAR 与守护进程生效）
make deploy

# 临时关闭双屏（车机端执行，无需重启）
# touch /tmp/p2873-disable

# 一键无损卸载回 100% 原厂并校验 dio_manager SHA-256
make uninstall
```

## 固件与文件基线

- 目标版本：`MH2p_AS_AUG35_P2873`（`CLU28_MMX2P_AU_AS_G35_002PROD`）
- 原厂 `dio_manager` SHA-256：`ee612ef89d3fe6f92127aa52cfbdd62edb3dd4b0079390a8782b2b6798f2ab23`
- 原厂 `libairplay.so` SHA-256：`9047820a1ab598adf1461b9cb41cf1852529566b3c395a57df43f3c1cf676188`
- 原厂 `lsd.jar` SHA-256：`2c9fa79bddcda57f95cc7ecd2d6561b11d34d7dede1dae727da2b28c8c1d24ed`

## 外部项目、衍生声明与开源致谢

本仓库**不随仓库分发任何原厂固件文件、第三方二进制安装包或工具链压缩包**。本项目在架构设计、协议约定、构建、部署与离线分析中衍生自或使用了以下社区与开源项目，特此按原协议声明并致谢：

### 1. 运行与构建依赖

| 项目 | 使用位置 | 说明 |
| --- | --- | --- |
| [LawPaul/MH2p_SD_ModKit](https://github.com/LawPaul/MH2p_SD_ModKit)（commit `82f94524`） | `tools/vehicle-access/`、`deploy/` | 使用 ModKit v2 更新框架打包首次 SSH 接入介质（打包时校验并原样保留上游基础文件与 `LICENSE.md`）；`deploy/persist-install.sh` 复用其 `/mnt/ota/modkit/Mods/<Mod>/Persist/` 开机持久化入口 |
| [luka-dev/qnx65-armv7-toolchain](https://github.com/luka-dev/qnx65-armv7-toolchain)（commit `baa45224`） | `src/cluster-player/build.py`、`tools/display-probe/` | 使用其 QNX 6.5 ARMv7 sysroot 头文件、CRT 与 `libc.so.3` 配合 Clang/LLD 18 进行交叉编译（需本地准备至 `data/tools/qnx65/`，未随仓库分发） |

### 2. 上游衍生来源与协议参考

| 项目 | 涉及模块 | 说明 |
| --- | --- | --- |
| [fifthBro/mh2p-cluster](https://github.com/fifthBro/mh2p-cluster)（`v1256`，CC BY-NC-SA 4.0） | `src/airplay-hook/`、`src/cluster-player/`、`src/java-patch/`、`docs/display-handover.md` | **本实现衍生自 `fifthBro/mh2p-cluster`（`v1256`）**：沿用了其 `LD_PRELOAD` 分层注入架构、`/info` 第二屏能力字段结构与 UUID（`C1057E12-...` / `D1057E12-...`）、SETUP 111 响应追加与监听端口列表（`6100/6200/7100`）、`/cluster_h264_shm` 环形缓冲布局与魔数（`0x48323634`），以及 Screen Layer `"62"` 窗口注册与 `DisplayManager` 显示组合思路，并针对 Audi A8 (D5) `MH2p_AS_AUG35_P2873` 进行了源码级适配与精简。本仓库未包含或分发上游发布包，并依据上游 CC BY-NC-SA 4.0 相同方式共享（ShareAlike）要求以同协议发布 |
| [tearfalls1987/mh2p-cluster](https://github.com/tearfalls1987/mh2p-cluster)（PR #17，`6fd951bd`） | `docs/display-handover.md` | 参考其 Audi MH2p 平台 `displayable 62` 仪表显示交接线索与实测记录 |
| [yuedizhibo/MHI2Q-CarPlay-AltScreen](https://github.com/yuedizhibo/MHI2Q-CarPlay-AltScreen) & [luka-dev/mib2q-carplay-rgi](https://github.com/luka-dev/mib2q-carplay-rgi) | `src/airplay-hook/`、`docs/firmware-analysis.md` | 参考其 CarPlay Stream 111 协商流程、`enabledFeatures` 保留原项追加、`showUI` / `forceKeyFrame` 触发时机与独立渲染解耦模式 |
| [fifthBro/mh2p-ssh-access](https://github.com/fifthBro/mh2p-ssh-access) | `tools/vehicle-access/` | 参考其 MH2p ModKit SSH Persist 启动思路 |

### 3. 离线固件分析工具（均本地准备，未随仓库分发）

| 项目 / 工具 | 使用位置 | 说明 |
| --- | --- | --- |
| [abrignoni/qnxprobe](https://github.com/abrignoni/qnxprobe)（v1.29） | `tools/firmware/` | 离线提取 `efs-system.img`（EFS/F3S），并参考其 QNX IFS 结构说明 |
| [ReFirmLabs/qnx6-extractor](https://github.com/ReFirmLabs/qnx6-extractor) | `tools/firmware/extract_qnx6.py` | 参考其 QNX6 文件系统布局文档 |
| [Capstone](https://github.com/capstone-engine/capstone)（5.0.9）、[pyelftools](https://github.com/eliben/pyelftools)（0.33）、[CFR](https://github.com/leibnitz27/cfr)（0.152） | `tools/firmware/`、`src/airplay-hook/verify_elf.py`、`src/cluster-player/build.py` | 本地离线 ARM 反汇编、ELF 静态合约校验与 Java 字节码静态分析依赖 |

## 许可证

由于本项目衍生自 [fifthBro/mh2p-cluster](https://github.com/fifthBro/mh2p-cluster)（`v1256`），本仓库同样采用 **Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International（[CC BY-NC-SA 4.0](LICENSE)）** 许可协议发布：

- **署名（BY）**：须保留对原作者 `fifthBro/mh2p-cluster` 及本仓库的署名与协议链接；
- **非商业性使用（NC）**：不得将本项目用于商业用途；
- **相同方式共享（SA）**：基于本项目修改或衍生的作品必须继续以相同或兼容的许可证发布。
