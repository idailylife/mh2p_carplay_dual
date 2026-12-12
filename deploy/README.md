# 实车部署与持久化安装 (`deploy`)

目标固件：`MH2p_AS_AUG35_P2873`（2019 Audi A8 D5，QNX 6.6.0 / Tegra K1 ARM32）。

## 车机端安装清单

| 车机路径 | 来源 | 作用 |
| --- | --- | --- |
| `/mnt/app/eso/hmi/lsd/jars/P2873DualCluster.jar` | `src/java-patch/build/` | 3-class Java 1.4 (`v48.0`) 覆盖 JAR：自动 `[41,33] <-> [41,62]` 切换、KDK/Tab 保留、`setPosition` 同步、指南针压制与 6 秒 dead-man 回退 |
| `/mnt/app/eso/bin/apps/p2873_observer.so` | `src/airplay-hook/build/` | `LD_PRELOAD` AirPlay Stream 111 Hook：声明 `altScreen`（1920×720），监听 `:6100`，ChaCha20-Poly1305 解密并写入 `/cluster_h264_shm` |
| `/mnt/app/eso/bin/apps/p2873_cluster_player` | `src/cluster-player/build/` | 独立 NvMedia H.264 解码 + Screen Layer `"62"` 渲染守护进程（`1920×720 native`，`--shm --daemon`，1 秒心跳写 `/tmp/p2873_cluster_active`） |
| `/mnt/app/eso/bin/apps/dio_manager` | `deploy/dio_manager.wrapper` | 原厂 `dio_manager.real`（SHA-256 `ee612ef89d3fe6f92127aa52cfbdd62edb3dd4b0079390a8782b2b6798f2ab23`）包装脚本 |
| `/mnt/ota/modkit/Mods/00P2873DualCluster/Persist/install.sh` | `deploy/persist-install.sh` | ModKit 开机持久化钩子（以 `00` 前缀确保先于 `MH2pDevSSH` 执行，无网线日常驾驶零启动延迟） |

## 使用方法

```bash
# 重新编译、校验并持久化部署到车机
bash deploy/deploy.sh

# 车机端临时熔断关闭（无需重启）
# touch /tmp/p2873-disable

# 一键无损卸载回 100% 原厂（自动校验恢复后的 dio_manager SHA-256）
bash deploy/uninstall.sh
```

可通过环境变量覆盖 SSH 连接参数：`SSH_KEY`（默认 `~/.ssh/mh2p-dev-p2873`）、`SSH_HOST`（默认 `root@172.16.250.248`）、`SSH_PORT`（默认 `2012`）。

> 持久化开机钩子依赖通过 [LawPaul/MH2p_SD_ModKit](https://github.com/LawPaul/MH2p_SD_ModKit) v2 安装的 `/mnt/ota/modkit/Mods/` 框架。
