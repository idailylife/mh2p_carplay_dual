# P2873 首次实车备份与原版比对

2026-10-11，2019 Audi A8，`MH2p_AS_AUG35_P2873`。r04 已通过专用 RSA 密钥实车 root SSH 登录，系统 QNX 6.6.0 / NVIDIA Tegra K1 ARM。

## 备份与校验

通过 SFTP 只读下载 **39 个文件，共 147,286,237 字节**。下载完成后逐文件核对远端大小，计算本地 SHA-256，验证 JAR/ZIP 条目 CRC。没有向车机上传补丁、主动执行参数写入或重启服务。这是选定开发文件的备份，不是完整分区镜像或经过验证的整机恢复介质。

备份：`data/vehicle-access/live-backup-20261011/`。`backup-manifest.json` 包含远端路径、权限、大小、本地 SHA-256 与原版比较结果；传输及元数据查询分别记录于 `transfer.log` 和 `remote-stat.log`。首次进程/启动日志在 `data/vehicle-access/first-ssh-session/`。

## 比对结果

原版依据用户下载的 P2873 ZIP，解析 APP、完整 stage2 MIFS 和 EFS。39 个文件中：32 个与原版对应路径一致，2 个不同，5 个在原版对应路径没有文件。其中两份另名备份与原版原件一致。

| 范围 | 结果 |
| --- | --- |
| libairplay.so、dio_manager、smartphone_integrator | 全部与原版逐字节一致 |
| `/ifs/lsd.jxe`（139,914,144 字节） | 一致 |
| lsd.sh、lsd_production.sh、原版 jars、DSITracer | 一致 |
| 14 个选定 production 配置及 enforcer.config | 一致 |
| runHMI.sh | 多出 `pc b:0x5F22:0x22AD:20.5 0`；可能随既有全屏/无线改装安装；已确认是适配 byte 20 bit 5 写 0，具体功能待确认，未主动执行 |
| runHMI.sh.bak | 与原版 runHMI.sh 一致 |
| servicemgrmibhigh | 已成为本次 ModKit 接入使用的启动包装脚本 |
| servicemgrmibhigh0 | 与原版 servicemgrmibhigh 一致 |
| FullScreenAACPCL.jar | 原版无对应文件，是车上已有附加补丁 |
| SSH 模块配置及 Persist 日志 | 本次新增文件 |

核心 SHA-256：

```text
libairplay.so: 9047820a1ab598adf1461b9cb41cf1852529566b3c395a57df43f3c1cf676188
dio_manager: ee612ef89d3fe6f92127aa52cfbdd62edb3dd4b0079390a8782b2b6798f2ab23
smartphone_integrator: d9bbd75414f3f2b9a4fb465938c365b85610bc53a1168d638ea939b84120044e
ifs/lsd.jxe: 7cbbe87db4fda0c082911208f34bc192725d451fa33f1e29b787a16c5899646c
```

只覆盖已下载文件，不能宣称整车所有文件/参数均原厂。原生库在具体 CarPlay 会话中的加载映射尚未采集。

## 已有 HMI 补丁

`FullScreenAACPCL.jar` 为 13,272 字节，J9 的实际启动参数包含它，证实它进入当前 boot classpath；不能单凭顺序确认每个类的覆盖效果。静态检查发现两个 class，原版 lsd.jar 均有对应类：

- `de/audi/app/terminalmode/revo/RevoTMConfiguration`
- `de/audi/tghu/terminalmode/hmi/highg35/TerminalModeScreenBag1`

已保存类结构、方法签名与字节码指纹，没有运行目标 Java 类。方法字节码哈希不同可能来自常量池重排，不能直接等同于语义改变；后续需反编译或解析常量引用。

不能由名称或日期把该 JAR 归因于先前无线安装包，也不能把车上改动范围解释为仅全屏显示。

## 后续开发依据

原生 CarPlay 文件与此前分析的原版 P2873 相同，因此[原版接收链路分析](firmware-analysis.md)可以继续作为这些磁盘文件的依据。既有全屏补丁需纳入 Java 覆盖冲突检查（后续 [`src/java-patch/`](../src/java-patch/README.md) 已确认与 `FullScreenAACPCL.jar` 零类重叠）。

## EFS 工具复现

恢复 qnxprobe 历史提交 `88dbfbe344063e1b7ba4011792343c719a2ead7d`，版本 1.29，SHA-256 与此前固定值一致：`af8697851db58b1283cdb1b5f21feb0af2a48a7e6078ca3bb9227a57f28f2330`。未使用已变化的最新版替代。导出 ZIP CRC 和条目路径检查通过；F3S 重建仍未由第二套解析器独立验证。

原版提取与比较记录在 `data/vehicle-access/firmware-audit/`，JAR 结构报告和 runHMI 差异在备份目录。
