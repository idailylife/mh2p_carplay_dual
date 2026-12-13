# P2873 独立苹果地图双屏：目标固件静态分析

> 技术参考文档（2026-09-16 原厂固件基线分析）。基于本文结论的端到端双屏实现与部署方式见根目录 [README.md](../README.md)。

日期：2026-09-16。目标：2019 Audi A8，`MH2p_AS_AUG35_P2873`。

## 1. 结论

**本次检查的 P2873 原厂候选基线没有实现 CarPlay 类型 111 的额外视频接收路径；不能通过全屏参数或现有显示配置直接激活独立苹果地图双屏。** 已直接验证会话建立、平台流配置与拆除三个分派点。它们识别 100、101、102、110，111 进入不支持分支。

这里的“不支持”具体指：跳过该流，不为它建立视频接收资源；**不是必然断开整个 CarPlay 会话**。实际 iPhone 会如何响应，需要运行时验证。

这不等于 A8 的硬件永远做不到。目标固件包含 NvMedia 解码与仪表显示管理能力，但增加独立苹果地图需要补齐额外流协商、接收、解码实例和仪表生命周期。解码余量、双路并发、认证/手机兼容及稳定性仍未知。

| 问题 | 当前判断 | 证据边界 |
| --- | --- | --- |
| 原厂已内置 111 接收器，只是未启用？ | 已检查路径否 | 目标库的三个实际分派点，不依赖其他车型推论 |
| 修改窗口尺寸能解决？ | 不能补齐缺失接收分支 | 原厂窗口参数、全屏补丁 ABI 与接收分支分别核查 |
| 仪表存在可接入的图层和上下文？ | 有明确候选 | 原厂 Java 上下文、显示配置、图形配置；尚无新画面实车验证 |
| 现有 CarPlay 画面可切换/镜像到仪表？ | 工程上值得验证，尚未证明 | 显示管理接口存在；复用、所有权、裁剪和注释数据仍需验证 |
| 能否开发独立苹果地图？ | 协议/接收层需要实质开发，可行性未闭环 | 不承诺软件修改必然能完成 |

本轮完成离线提取、关键分派逆向、显示映射与补丁结构比较；未生成可刷包，未执行固件程序或连接车辆。

后续已追通原厂仪表地图的隐藏控制：手机获得 NAVI 所有权时切换到指南针页，退出地图状态并向地图服务请求 `viewSetVisible(false)`。触发条件不是单纯连接 CarPlay。完整条件、恢复分支和复用 tab 的边界见[专项分析](native-map-gating.md)。

## 2. 固件完整性与提取结果

目标原厂固件包为 `4K0906961AD_MH2p_AS_AUG35_P2873.zip`，重新计算的 SHA-256 与此前记录一致：

`a7342dc471e23fcdede2293fa486224916f67635a40d9f3707656db910e4cc69`

元数据标识仍为 `MH2p_AS_AUG35_P2873`、MMX2P `2164.4.0`；应用内部 `build_parameters.txt` 指向 `CLU28_MMX2P_AU_AS_G35_002PROD`。原包身份和块校验不等同于官方签名认证，不能保证车辆当前运行内容与之相同。

| 对象 | 本轮验证 |
| --- | --- |
| app.img | 2,147,418,112 字节；4096 个 512 KiB/末块 SHA-1 全部匹配 installer 清单 |
| main_stage2.img | 32,505,856 字节；62 个块全部匹配；与原 ZIP 内容一致 |
| efs-system.img | 2,097,152 字节；4 个块全部匹配 |
| QNX6 | 7082 个目录树条目；6059 个普通文件，共 1,440,117,292 字节；734 个符号链接只记录、不创建 |
| 完整 MIFS | 87 个 LZ4 块，177,732,316 字节解压数据；6 个 IFS 加法校验全部为零；502 个普通文件记录 |
| EFS/F3S | qnxprobe 导出 147 个文件；ZIP CRC 通过。此 CRC 检查导出容器，不是独立证明 EFS 解析算法正确 |
| 文件结构 | 三个正式提取目录内 66 个 JAR 的条目 CRC 全部通过，1109 个 ELF 的文件头/段/节文件边界通过 |

### QNX6 的实际布局

`app.img` 主超级块在 `0x2000`，备份在 `0x7ffef000`，两份 512 字节完全相同，serial 均为 1。使用非反射 CRC-32（多项式 `0x04c11db7`，初值 0，无最终异或）计算超级块 `[8:512]`，得到 `0xb60230b7`，与 little-endian 存储值一致。

block size 为 `0x4000`；数据块基址也是 `0x4000`：

```text
physical_offset = 0x4000 + stored_block_number * 0x4000
inode 根：level=1，首个指针=1
块 1 → 连续指针 2、3、4…… → 块 2 中 inode 1
inode 1 → 合法根目录 → carplay、armle、eso、navigation……
```

原 qnxprobe 的 `(0x2000 >> 14) + (0x1000 >> 14)` 得到 0，对此镜像会读错。新增提取器按显式字节基址寻址，校验超级块、指针、文件长度与路径；遇到无法映射的活跃数据块直接报错，不填零掩盖失败。该布局经过本镜像验证，不声称适用于所有 QNX6。

### main_stage2.img 为什么不能单独完整解包

应用镜像内的 `img_restore/main_stage2.ifs.lzo` 大小为 71,982,080 字节，魔数却是 `LZ4_`。它的前 32,505,856 字节与更新包 `main_stage2.img` 完全相同。完整版本包含 8 KiB 头、87 项压缩长度表及按 512 字节对齐的压缩块；解压块上限 2 MiB，输出是 6 个连续 IFS。

因此更新包的 NOR 部分不是完整恢复容器。续接必须使用应用分区中的完整文件；只读前段会在第六个 IFS 中途停止。正式结果在 `data/extracted/mifs-full/`，早期试探目录 `stage2/`、`mifs/` 不用于结论。

IFS 中有两个重复文件路径；提取器将后续记录另存 `_duplicates/<image>/<inode>/...` 并记录到清单，不覆盖前一条，也不推断运行时优先级。

## 3. 原厂 CarPlay 接收路径

以下地址均为 `libairplay.so` 的 ELF 虚拟地址；这部分 `.text/.rodata` 的地址与文件偏移相同。Thumb 导出符号的最低位为 1，表内已清除该位。

### 运行进程与库

EFS 的 `etc/eso/production/smartphone_integrator.json`：`children.carplay.exec = dio_manager`，启动目录为 `/run/enforcer/eso/bin/apps`，设置 `IPL_CONFIG_DIR_DIO_MANAGER=/etc/eso/production`，并配置有线/无线相关生命周期。

`dio_manager` 的 `DT_NEEDED` 直接包含 `libairplay.so`、`libesoiap2.so`、NvMedia、Screen 和 `libdisplayinit.so`。目标 `libairplay.so` 为 ARM ELF32 little-endian、EABI5 soft-float；版本字符串 `AirPlay/320.17.1` 位于 `0xc8094`。

这条链把分派证据绑定到目标 CarPlay 子进程。尚未在实车上核对最终加载路径、持久配置覆盖及进程内实际库哈希。

### 额外流的三个不支持分支

`AirPlayReceiverSessionSetup`：起点 `0x37170`，长度 `0x20f4`。

```text
0x3737c  CFArrayGetTypedValueAtIndex：读取 streams 中当前字典
0x3738c  CFDictionaryGetInt64：读取 type（CFString 对象 0xc3298）
0x37390  sub.w r3, r0, #100
0x37396  cmp   r3, #10
0x37398  bhi.w 0x37a9e
0x3739c  tbh   [pc, r3, lsl #1]
```

`0x373a0` 的 11 个 halfword 跳表解析结果：

| type | 分派目标 | 行为 |
| --- | --- | --- |
| 100 / 101 | `0x37508` | 主/替代音频分支 |
| 102 | `0x378f4` | 另一音频分支；不能遗漏后套用 MHI2Q 的旧结论 |
| 103–109 | `0x37a9e` | 不支持 |
| 110 | `0x373b6` | 唯一屏幕视频建立分支 |
| 111 | 范围检查直接到 `0x37a9e` | 不进入屏幕建立分支 |

`0x37a9e–0x37ac8` 根据日志级别打印 `0xc52f8` 的 `<AirPlay> Unsupported stream type: %d`，随后递增流索引并处理下一项。它没有为未知流设置独立的错误返回，因此不能把这段描述为“111 必然让会话建立失败”。

第二处：`AirPlayReceiverSessionPlatformControl` 的 `setUpStreams` 分支在 `0x2ce76–0x2ce82` 再次执行减 100、与 10 比较及跳表；111 到 `0x2d09c`，记录不支持后跳到 `0x2d074` 继续循环。**平台处理层也没有替前面的分派补上 111。**

第三处：`AirPlayReceiverSessionTearDown` 起点 `0x35a10`；`0x35ace–0x35ade` 识别 100、102、101、110，`0x35b14–0x35b1a` 的分派同样不覆盖 111。这提供生命周期侧的交叉证据。

### 110 现有资源和解码路径

`AirPlayReceiverSessionCreate` 在 `0x35482` 调用 `AirPlayReceiverSessionScreen_Create`。110 分支使用 session 内固定的 screen 状态/对象字段（`+0x16d4`、`+0x16d8`）；已存在 screen 时 `0x373c0` 跳到 `0x385f2` 的错误路径。单纯发送第二个 110 不能据此视为支持独立多屏。

`0x373e4` 调用 `AirPlayReceiverSessionScreen_Setup`；`0x37464` 调用 `ServerSocketOpen`；`0x3747e` 将响应 type 写为 110，随后写入 dataPort。帧处理函数 `AirPlayReceiverSessionScreen_ProcessFrames` 在 `0x3c6da` 调用 `ScreenStreamProcessData`，并有 AVCC 与宽高处理。

`ScreenStreamCreate` 在 `0xb3a80` 调用 `IVideoAbstraction::createVideoImpl`。后者创建 `CNvMediaVideoImpl`；`initialize` 在 `0xbc3b8` 创建 QNX renderer，在 `0xbc3d8` 或 `0xbc428` 创建普通解码器或带 mixer 的解码器。它们由配置选择，并非同时创建两路视频。`CQNXScreenRenderDM::configDisplay` 在 `0xb5c1a/0xb5c28` 调用 `dint_create_window` 和 `dint_get_native_window`。

这些是现有视频路径的正向证据；没有测量第二解码实例的资源余量。

### 能力声明边界

`AirPlayCopyServerInfo` 起点 `0x2ea28`。`0x2eb4c` 构造 `displays` 键（CFString 对象 `0xc2038`，文本 `0xc2040`），`0x2eb64` 调用 `AirPlayReceiverServerPlatformCopyProperty`；返回非空才在 `0x2eb72` 写入结果字典。

`AirPlayReceiverServerPlatformCopyProperty`（`0x2caec`）在 `0x2cb32` 通过服务端 delegate 回调取值；`dio_manager` 导出 `s_serverCopyPropertyCallback`。本轮未完整还原该回调最终生成的每一个显示属性，也没有实际 `/info` 响应。因此不能声称“实际声明只含某个固定 UUID/一块屏”。即使改声明加入第二显示，已验证的 111 接收缺口依然存在。

## 4. G35 仪表显示链

### 编号分层

`de.eso.hmiservice.display.DisplayManager.getInternalDisplayID()` 与原厂 G35 `displaymanager.json` 可交叉对应：

| HMI terminal | 内部 display ID | 配置名称 | 驱动路由 |
| --- | --- | --- | --- |
| 0 | 0 | Main Display | LVDS1 → HDMI1；1540×720 |
| 8 | 6 | Lower Display | LVDS1；x=1540，1280×660 |
| 1 | 4 | Cluster Display | LVDS2 → INTERNAL2；optional、annotated |
| 7 | 7 | Virtual Cluster Display | LVDS2；annotated |
| 9 | 5 | HUD | 配置标为 MOST |

LVDS2 在该配置中采用 `multiplexing`。`graphics.conf` 将 LVDS2 class 关联 Screen display 2、pipeline 13；LVDS1 为 Screen display 1、pipeline 3。**HMI terminal、内部 display、Screen display、displayable 和 context 是不同编号空间。**

`display-starter.sh` 明确初始化 HDMI serializer DS90UH949（black output）及 LVDS2 serializer DS90UH947（white output）；Audi G33/G35 的脚本分支设置双 lane。这比沿用 MHI2Q MOST 假设更贴近本目标，但仍是固件默认配置和启动脚本证据，未测实际车上信号。

同时，`videoencoderservice.json` 还定义 `CLUSTER → /dev/mlb/isoTX2` 和 `HUD → /dev/mlb/isoTX1`。**存在编码器配置不证明 A8 当前仪表地图使用该链**，不能删去其中一份证据后断言唯一物理通路。

### 上下文与恢复接口

`DisplayManagerMIB2High.defineContexts()`：

| context | displayables |
| --- | --- |
| 23 | `[41]`，HMI Cluster 层 |
| 24 | `[20, 61]`，KDK 与 Cluster Subframe |
| 25 | `[41, 33]` |
| 26 | `[20, 41, 33]` |
| 94 | `[33]` |
| 33 | `[60]`：尤其不能与 displayable 33 混淆 |

目标确有 displayable 33，给保时捷参考实现提供了更具体的接入线索。它仍不能证明直接创建 `ID_STRING="33"` 就能接管 A8 地图区域；窗口注册、已有生产者、裁剪及注释行都需核实。

目标 `MapClusterService` 提供 `switchKombiMapToAShownContext()`、`switchKombiMapToHiddenContext()`、`suspendSetup()`、`resumeSetupAndStore()`。`notifyViewSizeChanged()` 还检查 FPK Entry 条件。另一个关键限制：本次反编译的 `MapKombi.switchDisplayContext(int)` 是空方法，不能只凭 API 名称认定完成了底层切屏。恢复设计需记录实际上下文和所有权，再按本车路径回退。

## 5. 原厂 Java 与公开补丁对照

原厂 G35 `RevoTMConfiguration`：主显示 1540×720，CarPlay 窗口 1376×650；左舵偏移 (150,70)，右舵 (0,70)。另有 G33 的分支。全屏补丁修改构造器参数，此次已能与目标基线直接比较。

共比较两个补丁内 6 个 class：5 个在基线中存在，其父类、接口、字段与方法签名一致；`highg33/TerminalModeScreenBag1` 不在本 G35 `lsd.jar` 中。签名一致只支持结构兼容线索，不保证安装、类加载顺序或功能正确。

两套 `AppState` 的原厂 getter 字节码为 `2a b4 00 02 ac`、`2a b4 00 03 ac`（返回实例字段）；补丁是 `03 ac`（恒为 0）。目标调用者也已定位：`CarplayDSILifecycleController.DSICarplayListenerImpl.convertAppState()` 读取这些 getter，随后 `CarPlayAppState` 构造器再次映射 ID/owner。因此“补丁会改变上层可见状态”已从参考假设推进到目标代码证据，不能让未来桥接依赖被抹掉的值。

`dsi.carplay.ScreenId.SCREENID_MAPS` 是字符串 `maps:` 的 UI 请求标识，不是第二物理显示 ID。`carplay2` 包名、KOMBI 页面名、NvMedia 符号都不能替代视频流分派证据。

## 6. 实现缺口与最小验证设计

| 路线 | 所需工作 | 本轮可确认程度 |
| --- | --- | --- |
| 现有流切换 | 追踪现有窗口到仪表的路由、上下文与退出恢复 | 路由候选存在，尚无同时显示证据 |
| 同时镜像 | 主画面捕获/复制、格式转换、仪表窗口与裁剪、所有权恢复 | 有公开参考；P2873 上未运行，不满足独立地图目标 |
| 独立苹果地图 | displays 能力与参数、111 接收/安全会话/端口、独立解码器、显示路由及生命周期 | 确认接收分派缺失；尚不能证明全部工作可由小补丁完成 |

下一步建议按以下顺序验证，先出独立原型设计，不把未知参数写入安装包：

1. **读取运行基线**：核对实车 train、库哈希、加载路径、实际 display/context/window 清单及配置覆盖；分别记录有线/无线 CarPlay 的声明与建立流。只保留协议类型、尺寸与资源标识，不需要导航目的地或账户数据。
2. **完成接收原型设计**：围绕现有认证会话设计独立的流状态对象，覆盖 setup/接收/解密/解码/teardown；保留 110 主流。不能把 switch 的上界从 110 改成 111 后就宣称完成。
3. **独立验证仪表入口**：在静止车辆、受控诊断条件下设计短时测试图，记录原上下文，使用明确退出与超时恢复；先验证注册、注释行和裁剪，再引入视频。当前报告不提供可执行车机写入命令。
4. **双路验收**：主屏切换音乐等页面时仪表仍显示独立地图；分别验证导航开始、有线/无线重连、主屏借用、仪表大小布局、休眠唤醒和异常退出。监测解码帧率、内存/CPU、丢帧及原厂显示回退。CarPlay 保持连接时，结束手机导航后恢复原厂地图为可选行为。

本轮不能静态确定的事项：delegate 最终 displays 内容、实车配置覆盖、仪表实际链路选择、独立解码资源余量、iPhone 协商结果以及长期稳定性。它们是明确的后续验证项，不影响已证实的原厂 111 分派缺口。

### 2026-09-26 续研：MHI2Q AltScreen 参考实现

新公开的 [MHI2Q-CarPlay-AltScreen](https://github.com/yuedizhibo/MHI2Q-CarPlay-AltScreen/tree/ff98dcccd4d87cce14702dfc528c711839969e79) 提供中国区 AUG22 的安装包，并声称原生 CarPlay AltScreen 已通过实车验证。这是作者的实车声明；本项目没有在该车或目标 A8 上复现，也没有独立取得其运行日志。公开仓库包含预编译 `libcarplay_altscreen.so`、显示 sidecar 和 HMI JAR，未公开足以逐行审计这些核心组件的源码；安装与状态脚本可以直接核对。

| 可核对的实现线索 | 对 P2873 的意义与边界 |
| --- | --- |
| [安装脚本](https://github.com/yuedizhibo/MHI2Q-CarPlay-AltScreen/blob/ff98dcccd4d87cce14702dfc528c711839969e79/Toolbox/scripts/install_mmi_cockpit_carplay_rx.sh) 描述类型 111 的 H.264/解码帧共享内存桥接；[构建说明](https://github.com/yuedizhibo/MHI2Q-CarPlay-AltScreen/blob/ff98dcccd4d87cce14702dfc528c711839969e79/Toolbox/carplay_alt_screen/mirror_display/release/BUILD_INFO.txt) 标注原厂 OMX 解码、`displayable3` GLES 输出、主屏 110 保留 | 提供“独立接收 111 → 原厂解码后端 → 独立显示”的架构参考；P2873 的原厂视频实现是 NvMedia，不能复用这些二进制或假定相同解码接口 |
| [通用控制脚本](https://github.com/yuedizhibo/MHI2Q-CarPlay-AltScreen/blob/ff98dcccd4d87cce14702dfc528c711839969e79/Toolbox/scripts/altscreen_chain_test_universal.sh) 对 AUG22 使用 `LD_PRELOAD`，修改 CarPlay 启动配置并备份原件，不替换原厂 `dio_manager` / `libairplay.so` | 注入与恢复方式可供设计参考；它拒绝非 AUG22，不能安装到 MH2p AUG35 P2873。P2873 仍需核实实际加载路径、符号 ABI 和原件哈希 |
| 该包使用 `context 80`、`displayable 3`、`1440×455`；[状态脚本](https://github.com/yuedizhibo/MHI2Q-CarPlay-AltScreen/blob/ff98dcccd4d87cce14702dfc528c711839969e79/Toolbox/scripts/status_mmi_cockpit_carplay_test.sh) 将 `PHYSICAL_ROUTE_READY=SOFTWARE_CHAIN_COMPLETE` 定义为软件条件齐备，仍要求目视确认仪表 | 编号和尺寸属于 MHI2Q，不能套用到 A8。P2873 已提取的显示映射及实车上下文验证仍是输出接入依据 |

本次还静态检查了该提交的 [libcarplay_altscreen.so](https://github.com/yuedizhibo/MHI2Q-CarPlay-AltScreen/blob/ff98dcccd4d87cce14702dfc528c711839969e79/Toolbox/carplay_alt_screen/universal/libcarplay_altscreen.so)，SHA-256 为 `2f5ba1a4f3dd2496539dcdff7bafc7a60a24bae5acb96a7ba6bb34cd323c9cfb`。文件是未剥离符号的 ARM ELF32 共享库，导出 `AirPlayReceiverSessionSetup`、`AirPlayReceiverSessionPlatformControl`、`AirPlayReceiverSessionTearDown`、`AirPlayReceiverServerPlatformCopyProperty`、`ScreenStreamProcessData` 等 hook 入口；字符串含 111 会话建立/拆除、H.264 与解码帧共享内存、首帧及失败回退的诊断格式。这些是二进制结构的直接证据，能定位后续逆向入口，但符号和字符串本身不证明各路径在实车上成功执行。

这项新证据提高了“通过软件建立独立第二流”的工程可信度，但不改变 P2873 原厂 111 分派缺失的直接证据，也没有证明目标硬件可并行解码。下一步对照能力声明、111 的建立/拆除、帧交接及显示就绪条件；原型验证使用目标固件实际资源编号，并分别记录有线、无线会话。

## 7. 证据定位与复现

正式数据：`data/package/`、`data/extracted/app/`、`data/extracted/mifs-full/`、`data/extracted/efs-system/lba0/`。原始二进制、反编译输出、第三方工具与参考源码均被 Git 忽略；技术文档和自编工具分别保留在 `docs/` 与 `tools/`。

| 关键文件 | SHA-256 |
| --- | --- |
| app.img | `6b4071f96d1f265bef1f92e2c62f5fc2973cc747c35ab0d298182c8a710ab642` |
| 完整 main_stage2.ifs.lzo | `e7daa9777f496748287c41048d49b85f5268a62f20ee33b14b6a478d62acd868` |
| libairplay.so | `9047820a1ab598adf1461b9cb41cf1852529566b3c395a57df43f3c1cf676188` |
| dio_manager | `ee612ef89d3fe6f92127aa52cfbdd62edb3dd4b0079390a8782b2b6798f2ab23` |
| smartphone_integrator | `d9bbd75414f3f2b9a4fb465938c365b85610bc53a1168d638ea939b84120044e` |
| lsd.jar | `2c9fa79bddcda57f95cc7ecd2d6561b11d34d7dede1dae727da2b28c8c1d24ed` |
| displaymanager | `ffe2c07a7b7239279ba7210b940d841894435c8e211c534c99a0b8b179fc76de` |
| G35 displaymanager.json | `9c07fb3792a9262d788bb6c887c3a9e4e77a6f1eb494c989e49bfe72217c9138` |
| graphics.conf | `3e73de69ba5aabadd4710fbe7fb470d5e1f9c69d5af02943843730e99d4b9b76` |
| display-starter.sh | `3f9b3701ab73edbc12567246bea2cce2210ea4b90c6eac88d66772a48dbf7821` |
| dio_manager.json | `58338785a505196d7f9cabad9d3ecf26e107e57ab99f561181432069327dfe04` |
| smartphone_integrator.json | `bbdbf318f84c14d1d749d29d11ad81eb47b58662cc136baf5e5c1b3568eff4d2` |
| videoencoderservice.json | `d4bd660944bd4ebe39a2cf6647a516a438b2e202e230bb2eecf6d53fafc750e0` |

更细清单：`data/analysis/app-manifest.json`、`mifs-manifest.json`、`verification.json`、`evidence-hashes.json`、`class-evidence-hashes.json`。反汇编为 `airplay-core.asm`、`airplay-platform.asm`、`airplay-capabilities.asm`、`airplay-video.asm`、`airplay-render.asm`；Java 输出为 `java/`、`java-display/`、`java-map/`。

反汇编工具是线性反汇编，函数中的文字池/跳表可能被显示成伪指令；报告使用的分支从明确指令边界追踪，跳表按原始 halfword 独立读取。不能把整份 ASM 当成自动恢复的控制流图。CFR 输出中的缺依赖提示也不等于原车缺类。

提取器的 9 个合成测试覆盖 16 KiB 寻址、直接/多级间接块、文件尾、长文件名、路径穿越、CRC 损坏、非法指针、IFS 重名保存和容器截断。全部通过。完整操作见 [工具与复现说明](../tools/firmware/README.md)。

## 2026-12-06 无线会话基线复核

12 月 5 日 A4 快照记录同一轮驻车连接中的三个事件。以下时间为车机日志时钟。

| 时间 | 事件 | 可验证的结论 |
| --- | --- | --- |
| 00:03:17.307 | CDIOManager 查询 displays | 请求到达属性提供方，日志未列出返回数组 |
| 00:03:17.919 | NvMedia 解码序列报告 1536×720 | 至少一路视频已进入解码 |
| 00:03:18.923 | SCREEN 报告 61 个 Video Frames | 已收帧，计数行没有屏幕或流标识 |

A4 还包含 type 101 的 AltAudio。A8 包含先拆除 Screen 后重新建立 1536×720 解码的记录。两者都不能作为第二路视频并行运行的证据。原始快照位于本机 data/vehicle-access/display-discovery-20261205/。

原版 dio_manager 包含 getDisplays、createDisplaysDictionary 以及 widthPixels、heightPixels、maxFPS 常量。下一次协商验证需要同一无线会话中按方向标注的 /info 响应和 SETUP 请求；若要验证接收成功，还需对应的 SETUP 响应和可归属到该流的收帧事件。现有 slog 快照和只记录返回码的观察原型都没有提供这些字段。先确认诊断导出能提供这些数据，再安排驻车。单纯重复 A4 无法解决归属问题。

已导出的单个 XML 或二进制 plist 正文可用 `python3 tools/firmware/summarize_carplay_plist.py BODY` 离线核对 displays 数量、屏幕尺寸、streams 类型和响应端口。输入方向和所属会话由采集记录确定；工具仅汇总结构，不推断请求方向或是否已收帧。

原版 libairplay.so 另有 “Unsupported stream type %d” 和带冒号的格式。11 月 29 日及 12 月 5 日的 A 阶段快照均未检出 “Unsupported stream type” 文本；只有明确记录 111 的拒绝事件才能以此确认第二流请求到达。按常见扩展名检查现有 vehicle-access 和 analysis 数据，没有找到可直接交给上述工具的协商正文。工具验证使用构造样本。

原厂 HTTP 日志候选：对本地 P2873 libairplay.so 用 readelf 检查，动态符号表中定义了 LogHTTP、LogControlCF 和 gLogCategory_AirPlayReceiverServerHTTP。库内另有 HTTPRequests / HTTPResponses 类别名。现有诊断资料只验证了 sloginfo 快照，未验证该 HTTP 类别的输出目的地、是否包含 plist 正文，或能否通过车机现有工具按会话启用。不能仅凭这些符号安排驻车采集。

### 原厂屏幕数量与 HTTP 日志输出上限

在实车基线对应的 dio_manager 中，getDisplays 的调用点 0x791da 进入 createDisplaysDictionary（0x77ae4）。函数创建一个新数组和一个新字典，填好字典后在 0x77c56 调用一次 CFArrayAppendValue，随后释放局部引用并返回数组。成功路径没有循环追加第二项。getDisplays 返回这个结果。由此可把原厂属性构造路径的预期值定为一块屏。最终交给手机的 /info 响应仍属于运行时验收项。

原厂 libairplay.so 的 HTTPConnectionSendResponse 在 0x74d80 调用 LogHTTP。LogHTTP 区分仅记录首行和详细输出两个分支；在详细分支，遇到非可打印字节（允许 ASCII 9–13 和 32–126）后选择二进制格式。直接读取 ELF 的 0xd7f20 可见占位文本与下一行的 %.1H 同属一个格式串。调用方传入正文指针、实际长度、上限 64。PrintFCoreVAList 的 H 分支在 0x86f50，精度 1 分支在 0x87a46，格式化函数在 0x88750–0x8876c 取实际长度与上限的较小值。结论是详细输出最多给出前 64 字节；即便开启该级别，也不能把它当作完整二进制 plist 导出入口。

离线复核使用仓库内 disassemble_arm.py，未执行车机二进制。以 Python plistlib 生成二进制样本，单项 streams 数组只含 type=111 已有 69 字节，单项 displays 只含 1536×720 尺寸已有 98 字节。长度取决于序列化器与具体字段。这些样本用于说明截断，不代表本车真实响应长度。后续接收端验证应优先读取解码后的 displays 数量与 SETUP 中的各个 type；完整 HTTP 正文不是取得这两个值的必要条件。

本项目随后采用的 `/info` 第二 display 字段结构、SETUP 响应追加 111、监听端口（`6100/6200/7100`）、`/cluster_h264_shm` 共享内存格式及图层 `"62"` 交接设计，衍生自 [fifthBro/mh2p-cluster](https://github.com/fifthBro/mh2p-cluster)（`v1256`，CC BY-NC-SA 4.0）。

### 2026-12-06 实车基线

用 [AirPlay Hook](../src/airplay-hook/README.md)（被动模式）在驻车、无线 CarPlay、苹果地图导航状态下读取原厂值：

- `/info` 只有 1 个 display：1536×720 @ 60 fps、234×110 mm；`altScreen`、`displayPanels`、`enabledFeatures` 都不存在。
- SETUP 只有 110（主屏视频，响应端口 6030）和 101（音频，端口 7071），导航中也没有 111。
- 原始日志 SHA-256 `01ba77f5…`。

这证实了“手机不会在接收端声明第二块屏之前请求 111”。下一步是做只改 `/info`（加第二 display + altScreen）的 probe，先观察 SETUP 是否出现 111，不接接收。
