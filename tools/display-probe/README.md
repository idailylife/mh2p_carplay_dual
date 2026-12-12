# P2873 仪表地图区域测试图（Stage-1 显示诊断探针）

> 说明：本工具为不依赖 CarPlay 的独立 Layer `"62"` 图形诊断与回归探针。实际的 CarPlay 第二路视频解码与仪表渲染由 [`src/cluster-player/`](../../src/cluster-player/README.md) 实现。

2026-12-05 已在 A8 原厂仪表大地图区域显示 1920×600 的本地测试图。短时替换和 30 秒居中帧号测试均恢复到原厂地图。详见[实车验收与证据](../../docs/display-handover.md#2026-12-05-驻车实测)。

[动态预览](preview.png) 使用 320×128 的示例尺寸。两像素白边用来检查裁剪，移动竖线与 00–99 帧号用来识别画面来源及停帧。

在电脑上构建并导出同一组灰度帧：

```sh
cc -std=c99 -O2 -Wall -Wextra -Werror probe.c -o /tmp/display-probe
/tmp/display-probe 320 128 > /tmp/frames.pgm
```

QNX 分支使用 Screen 子窗口，调用方提供宽、高和已存在的隔离窗口组名，参数顺序为 `display-probe WIDTH HEIGHT GROUP`。程序分配两个 RGBA 缓冲区，每次提交后等待 100 毫秒，完成 100 帧后销毁自身窗口。父进程在子进程调用 Screen 之前启动监控，以单调时钟限制总时长为 15 秒。超时返回 124，收到 SIGINT 或 SIGTERM 会终止并回收渲染子进程。

驻车测试可用 `display-probe 320 128 --own-group`。程序建立透明的父窗口和独立窗口组，在其子窗口绘制测试图，正常退出时按子窗口、父窗口、Screen context 的顺序清理。父子窗口均忽略输入。首次实车运行触发超时后，测试窗的 Screen 实例随进程退出而消失。后续版本使用显式整帧更新矩形，并调整了缓冲区与等待方式。它完成了 100 帧，但自建组和中控单窗口均未看到画面，后者在 Screen 诊断中显示 `ENOTSUP`。

安装并激活 [QNX SDP 6.6](https://www.qnx.com/download/feature.html?programid=26114) 后，加载安装目录中的 `qnx660-env.sh`。在此目录执行 `sh build-qnx.sh /tmp/display-probe-qnx`。构建脚本检查 Screen 头文件，并在输出前核对 ARM ELF、解释器以及动态库名。

`display-probe 320 128 --main-display` 用独立应用窗口绘图，按 P2873 的配置选择 Screen 显示器 1。窗口位于 (48, 96)，Z-order 为 4，并忽略输入。Screen 接受帧提交后，仍需目视确认实际画面。

驻车时可从仓库根目录运行以下命令，同步保存 Screen 显示器和窗口诊断节点。日志写到电脑，车机内存盘只暂存测试图程序。

```sh
log=$(mktemp tmp/p2873-screen-output.XXXXXX)
timeout 35s ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes \
  -i ~/.ssh/mh2p-dev-p2873 -p 2012 root@172.16.250.248 \
  "$(cat tools/display-probe/collect-output.sh)" \
  < data/analysis/p2873-display-probe/own-group/display-probe-direct > "$log" 2>&1
printf '%s\n' "$log"
```

优先对照 `scene`、管线 `source`、窗口 `status`、裁剪后的目标矩形和 `posts` / `updates`。节点读取失败会单独记在日志里，即使测试图正常退出也要检查这些状态。

P2873 固件的 `libscreen.so.1` 导出了本程序调用的 Screen 函数。`python3 tests/run.py` 可在电脑上重跑帧序列和模拟 Screen 退出测试。

## 已实测的仪表模式

| 模式 | 作用 | 实车结果 |
| --- | --- | --- |
| `--register-62` | 透明窗口提交一次，保留约 8 秒供诊断 | 原厂 DisplayManager 登记为图层 62，退出时实例消失 |
| `--pattern-62` | 向图层 62 提交测试图 | 1920×600 测试图在原厂地图位置可见，短时恢复已验证 |
| `--film-62` | 同一图层居中绘制三位帧号，渲染看门狗为 45 秒 | 录像脚本将图层选入约 30 秒，随后恢复原厂地图 |

仪表组合实验使用 `collect-output.sh` 的 `composition` 模式。先用原厂 `dmdt gs` 确认内部 display 4 的当前组合是 `[41, 33]`，因为脚本的定时恢复值固定为该组合。字号大小和其它 VIEW 布局尚未单独校准。脚本会预检窗口 ID `62`，启动车机内存盘上的实验程序，并保留原厂 HMI 层 41。`replace_map=1` 选择已验证可见的 `[41, 62]`，`film=1` 将选层时间延长到约 30 秒。原厂 `dmdt` 在这台车上需用 SSH 伪终端才能取得查询输出。实车截图由 `dmdt ts 4` 保存并取回本机，属于仪表合成画布，画布尺寸 1920×722。

## QNX 6.5 sysroot 实验构建

使用 [luka-dev/qnx65-armv7-toolchain 固定提交](https://github.com/luka-dev/qnx65-armv7-toolchain/tree/baa45224f18ae6b13c2e9c77c6663bb8181eb6a1) 的 ARMv7 头文件、CRT 和 libc，与本机 Clang/LLD 18 完成交叉编译和链接。36 个 sysroot 文件逐个通过 Git blob 哈希校验。

候选 sysroot 缺少 Screen 开发文件。编译使用 MHI2Q 参考仓库中的 Screen 头文件。P2873 固件库的动态符号可读取，但其裁剪后的 ELF 节表无法供 LLD 直接链接。实验用固件导出的符号生成仅供链接的临时库。生成的程序在加载时请求车机的 `libscreen.so.1` 和 `libc.so.3`。

早期本机输出位于 `data/analysis/p2873-display-probe/qnx65-experimental/`，附有 `readelf.txt`。12 月 5 日的登记、地图替换和录像产物使用同类 Clang/LLD 工具链构建，存于 `data/analysis/p2873-display-probe/own-group/`，已在目标 QNX 6.6 上运行。

## QNX 6.5 GCC 8.5 容器构建（2026-12-05）

社区项目实际使用的是 QNX 6.5 SDP 工具链，而不是 6.6 SDK。本轮用 Docker Desktop（Windows 用户级安装，WSL 内通过 `docker.exe` 调用）构建了 [luka-dev/qnx65-armv7-toolchain](https://github.com/luka-dev/qnx65-armv7-toolchain/tree/baa45224f18ae6b13c2e9c77c6663bb8181eb6a1) 的 `base-8.5` 阶段镜像，并用其中的 GCC 8.5 重编测试图：

```sh
# 构建镜像（上下文从 WSL 经 stdin 送入，不依赖 Docker 文件共享）
tar -C data/tools/qnx65 -cf - . | docker.exe --config '<clean-config>' \
  build --progress plain --target base-8.5 \
  -t qnx65-armv7-toolchain:8.5 -

# 编译：源码、screen.h 和 libscreen stub 一并从 stdin 送入
tar -C tmp/gcc-build-in -cf - . | docker.exe --config '<clean-config>' \
  run --rm -i qnx65-armv7-toolchain:8.5 sh -c '
    set -eu; mkdir -p /w; tar -xf - -C /w; cd /w
    arm-unknown-nto-qnx6.5.0eabi-gcc -O2 -s -march=armv7-a \
      -mfloat-abi=softfp -mfpu=vfpv3-d16 -I. probe.c -L. -lscreen -o probe
    tar -cf - probe'
```

Docker Desktop 默认配置里的 `credsStore: desktop` 在 WSL 内找不到 credential helper；使用一份不含 `credsStore` 的临时 `config.json`，并把 `cli-plugins` junction 进去即可。镜像 `qnx65-armv7-toolchain:8.5` 占 856 MB（内容 216 MB），只在本机。

产物在忽略目录 `data/analysis/p2873-display-probe/gcc85/`：`display-probe-gcc85` 8,279 字节，SHA-256 `071d3d07...b9b4f1`，附 `readelf.txt`。静态结果：

- ELF32 ARM EABI5，解释器 `/usr/lib/ldqnx.so.2`，NEEDED `libscreen.so.1`、`libc.so.3`；
- 含 `.init_array` / `.fini_array`（各 4 字节，来自 GCC 的 crtbegin/crtend）；
- e_flags `0x5000002`，ARM 属性含 `VFPv3-D16`。

与另外两个早期产物的差异：Clang/LLD 版本 e_flags 为 `0x5000200`（soft-float ABI）且没有 init 数组；Clang + QNX GNU ld 2.19 版本为 `0x5000002`、无 init 数组。三者都通过静态检查。GCC 8.5 早期产物在实车无参数启动时按预期返回 2；后续仪表供图使用的是 Clang/LLD 产物。
