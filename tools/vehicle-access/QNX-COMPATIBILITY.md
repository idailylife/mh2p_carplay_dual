# P2873 SSH 模块的 QNX 环境核对

2026-10-11。依据用户下载的原版 P2873 固件，静态提取，不执行固件程序。

## 已确认的环境

| 对象 | 固件证据 |
| --- | --- |
| 系统版本 | 完整 MIFS 的 `ifs/version_info.txt`：`OS = QNX 6.6.0`、`Toolchain = MAIN_QNX_OS_660_MMX2P_23.42.04B` |
| SSH | APP `armle/usr/sbin/sshd` 字符串：`OpenSSH_7.4 QNX_Secure_Shell-20161225`；ARM ELF，解释器 `/usr/lib/ldqnx.so.2` |
| awk | APP `armle/bin/awk -> gawk`，gawk 字符串为 GNU Awk 3.1.5 |
| 基础文件工具 | IFS4 的 `/bin/cp`、`chmod`、`mkdir`、`mv`、`sync`，程序信息 `VERSION=6.6.0` |
| 网络工具 | IFS1 `/usr/sbin/ifconfig`；IFS4 `/usr/sbin/netstat`；IFS4 含 `/etc/protocols` |
| 其他依赖 | IFS3 `/bin/sleep`、IFS2 `/bin/cat`、IFS4 `/bin/uname`、APP `/mnt/app/armle/usr/bin/id` |
| basename | APP `/mnt/app/armle/usr/bin/basename` 存在；更新 PATH 不含其目录 |
| cmp | 在本次枚举的 APP 和完整 stage2 MIFS 中未发现。未覆盖全部启动/更新镜像，不能据此宣称整机没有 |

原版 `etc/boot/startup.swup.sh` 设置：

```sh
PATH=.:/proc/boot:/bin:/usr/bin:/usr/sbin:/sbin
```

正常启动的 `etc/boot/common.sh` 另含 `/mnt/app/armle/bin` 与 `/mnt/app/armle/usr/bin` 等目录。更新环境缺少这些目录，与实车 basename 无法执行的日志吻合，但未直接采集安装进程的实际 PATH，故具体继承链仍属推断。

## 参数核对与现有实车证据

- 原版 cp 自带用法明确支持 `-p`；mkdir 用法及 QNX 文档支持 `-p`。
- QNX 官方 netstat 文档支持 `-a` 和 `-n`，地址格式为 host.port；r03 接受点或冒号分隔。文档要求 `/etc/protocols`，已在目标 IFS 中发现。
- QNX 官方 ksh 文档说明是 public-domain Korn shell，支持 `read -r` 和脚本使用的 POSIX 类语法。尚未从本轮 stage2 镜像中提取 ksh 本体，不能声称验证了其确切构建版本。
- r02 实车 `sshd -t` 已通过，所以 r03 保留的 SSH 配置有目标运行证据。r02 的 awk 公钥格式检查、cp、chmod、mkdir 也已经执行到后续步骤。
- awk 完整文件比较使用基本语言功能（NR/FNR、字符串拼接、END、exit），不依赖新版本 GNU 扩展。

## 测试含义与未完成项

新增 `test_p2873_update_path_layout`，按照固件实际的基础工具目录、APP awk 链接与 basename 路径布置环境，使用更新 PATH，验证本模块补充工具路径后可以完成安装、启动及卸载。此前缺命令测试继续作为异常注入测试保留。

全部测试仍使用 Linux 工具实现和 `/bin/sh`。这些是流程回归测试和目录布局验证，不能称为 QNX 执行测试。

真正运行目标 ARM/QNX 二进制，需要具有 QNX 内核、动态链接器和库的运行环境，以及匹配的机器/BSP。当前 WSL 不提供这样的环境。本次没有启动 QNX 虚拟机，也没有验证整套车机固件可在 QEMU 启动。QNX 官方提供虚拟机使用资料，但通用虚拟机不能自动代表 Audi 的 ARM 板卡。

## 提取记录

本机证据保存在忽略提交的 `data/vehicle-access/firmware-audit/`：

- `app-manifest.json`：APP 全部路径、模式与链接；本次选择的文件附 SHA-256。
- `mifs-manifest.json`：完整 stage2 的六个 IFS，87 个 LZ4 块，解压 177,732,316 字节，各 IFS 加法校验通过。
- `ssh-utility-inventory.json`：相关工具记录及所在镜像。
- `app/` 与 `mifs/`：选择提取的 APP 工具和完整 stage2 文件。

使用工作区现有 `tools/firmware/extract_qnx6.py` 和 `extract_mifs.py`；stage2 输入取 APP 中完整 `img_restore/main_stage2.ifs.lzo`。

## 官方资料

- [QNX Neutrino 架构和 POSIX API](https://get.qnx.com/developers/docs/7.0.0/com.qnx.doc.neutrino.sys_arch/topic/intro_embeddable.html)：说明 QNX 为独立操作系统，不能把它视作 Linux。
- [QNX ksh 参考](https://qnx.com/developers/docs/6.4.0/neutrino/utilities/k/ksh.html)、[可检索的 ksh 参考](https://qnx.com/developers/docs/7.1/com.qnx.doc.neutrino.utilities/topic/k/ksh.html)：用于语法参考；不是目标 6.6 构建的替代证据。
- [QNX netstat 参考](https://qnx.com/developers/docs/6.4.0/neutrino/utilities/n/netstat.html)：选项与输出格式。
- [QNX 官方 QEMU 客体说明](https://community.qnx.com/sf/wiki/do/viewHtml/projects.qemu/wiki/NeutrinoAsGuestInQEMU)：文中安装流程针对 x86 PC，不能直接照搬到本车 ARM 镜像。
