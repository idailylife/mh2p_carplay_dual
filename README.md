# Audi A8 (D5) MH2p CarPlay 仪表独立双屏

面向 **2019 Audi A8 (D5)**、`MH2p_AS_AUG35_P2873`（QNX 6.6.0 / NVIDIA Tegra K1 ARM32）的无线 CarPlay 独立仪表地图实现。

- **中控主屏**保持常规 CarPlay（Home / 音乐 / 任意应用），**虚拟座舱（仪表）**在原厂导航页独立渲染 1920×720 苹果地图视频流。
- **不改写原厂固件分区或 `/ifs/lsd.jxe`**，全部通过 `LD_PRELOAD` Hook、独立 NvMedia 解码守护进程、3 个类的 Java 1.4 覆盖 JAR 与 ModKit 开机钩子实现，支持热熔断与一键无损卸载回原厂。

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
| [`docs/`](docs/README.md) | 固件静态分析、原厂地图隐藏链、实车基线哈希、Layer 62 显示交接与 v1256 参考拆解 |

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

## 外部项目与开源致谢声明

本仓库仅包含独立编写的源码、脚本与技术文档，**不随仓库分发任何原厂固件文件、第三方闭源/受限二进制或工具链压缩包**。项目在构建、部署、离线分析与架构设计中使用或参考了以下开源与社区项目，特此声明并致谢：

### 1. 运行与构建依赖

| 项目 | 使用位置 | 说明 |
| --- | --- | --- |
| [LawPaul/MH2p_SD_ModKit](https://github.com/LawPaul/MH2p_SD_ModKit)（commit `82f94524`） | `tools/vehicle-access/`、`deploy/` | 使用 ModKit v2 更新框架打包首次 SSH 接入介质（打包时校验并原样保留上游基础文件与 `LICENSE.md`）；`deploy/persist-install.sh` 复用其 `/mnt/ota/modkit/Mods/<Mod>/Persist/` 开机持久化入口 |
| [luka-dev/qnx65-armv7-toolchain](https://github.com/luka-dev/qnx65-armv7-toolchain)（commit `baa45224`） | `src/cluster-player/build.py`、`tools/display-probe/` | 使用其 QNX 6.5 ARMv7 sysroot 头文件、CRT 与 `libc.so.3` 配合 Clang/LLD 18 进行交叉编译（需本地准备至 `data/tools/qnx65/`，未随仓库分发） |

### 2. 架构、协议与显示交接参考（独立实现，未复制上游代码或二进制）

| 项目 | 参考内容 | 说明 |
| --- | --- | --- |
| [fifthBro/mh2p-cluster](https://github.com/fifthBro/mh2p-cluster)（`v1256`） | `src/airplay-hook/`、`src/cluster-player/`、`src/java-patch/`、`docs/v1256-reference.md` | 参考其同代 MH2p P2873 的 `LD_PRELOAD` 分层注入架构、`/info` 第二屏能力字段约定、`/cluster_h264_shm` 环形缓冲设计、Screen Layer `"62"` 窗口命名与 DisplayManager 组合思路；本项目针对 Audi A8 D5 全部独立编写，未包含、运行或分发其发布包 |
| [tearfalls1987/mh2p-cluster](https://github.com/tearfalls1987/mh2p-cluster)（PR #17，`6fd951bd`） | `docs/display-handover.md` | 参考其 Audi MH2p 平台 `displayable 62` 仪表显示交接线索与实测记录 |
| [yuedizhibo/MHI2Q-CarPlay-AltScreen](https://github.com/yuedizhibo/MHI2Q-CarPlay-AltScreen) & [luka-dev/mib2q-carplay-rgi](https://github.com/luka-dev/mib2q-carplay-rgi) | `src/airplay-hook/`、`docs/firmware-analysis.md` | 参考其 CarPlay Stream 111 协商流程、`enabledFeatures` 保留原项追加、`showUI` / `forceKeyFrame` 触发时机与独立渲染解耦模式 |
| [fifthBro/mh2p-ssh-access](https://github.com/fifthBro/mh2p-ssh-access) | `tools/vehicle-access/` | 对比参考其 MH2p ModKit SSH Persist 启动思路（`MH2pDevSSH` 为本项目独立实现） |

### 3. 离线固件分析工具（均本地准备，未随仓库分发）

| 项目 / 工具 | 使用位置 | 说明 |
| --- | --- | --- |
| [abrignoni/qnxprobe](https://github.com/abrignoni/qnxprobe)（v1.29） | `tools/firmware/` | 离线提取 `efs-system.img`（EFS/F3S），并参考其 QNX IFS 结构说明 |
| [ReFirmLabs/qnx6-extractor](https://github.com/ReFirmLabs/qnx6-extractor) | `tools/firmware/extract_qnx6.py` | 参考其 QNX6 文件系统布局文档（本项目提取器为独立 Python 3 实现） |
| [Capstone](https://github.com/capstone-engine/capstone)（5.0.9）、[pyelftools](https://github.com/eliben/pyelftools)（0.33）、[CFR](https://github.com/leibnitz27/cfr)（0.152） | `tools/firmware/`、`src/airplay-hook/verify_elf.py`、`src/cluster-player/build.py` | 本地离线 ARM 反汇编、ELF 静态合约校验与 Java 字节码静态分析依赖 |
