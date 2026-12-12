# P2873 仪表显示接管：33 / 62 与恢复约束

目标为 2019 A8 `MH2p_AS_AUG35_P2873`。10 月 24 日的原厂分析见下文。

## 2026-12-05 驻车实测

**目标是让无线 CarPlay 内容显示在仪表原厂地图或指南针所在区域。** 本轮打通了该区域的显示端并验证了定时恢复，输入为本地测试图。手机第二路视频和自动切换仍待接入。

### 原厂行为基线

| 阶段 | 车主观察 | 本机证据 |
| --- | --- | --- |
| A0 | CarPlay 断开，原厂仪表地图可见 | `A0-pX3F34.txt` |
| A4 | 苹果地图开始路线，仪表切到指南针 | `A4-dv4xPY.txt` |
| A6 | 路线保持，切出再切回仪表导航页，仍是指南针 | `A6-rSemae.txt` |
| A7 | 结束路线，CarPlay 保持连接，原厂仪表地图恢复 | `A7-jjNEAZ.txt` |
| A8 | 断开 CarPlay 并切回导航页，原厂地图可见 | `A8-BvbQGf.txt` |

二次采集直接读取 Screen 实例的数字目录。同一次 CarPlay 连接内，从指南针切回原厂地图时，原厂窗口和流条目一致，`dio_manager` 的 `win-17` / `str-21` 也仍在。窗口条目无法说明实际选择了哪一层。既有 `sloginfo` 未找到对应切换的 `showDisplayablesResult`；后续组合验证改用原厂 `dmdt`、Screen 诊断和截图互证。所有路径以 `data/vehicle-access/display-discovery-20261205/` 为基准。

### 逐步验证

- **上游进展。** fifthBro 的 v1256 增加了 Audi 实验支持，兼容表列出同系列 AUG35 P2873 的 Q8 和 A6 C8。A8 未列入该表。本轮校验发布 ZIP、对照三个候选 JAR 和本车既有全屏补丁，并用同名 `DisplayManager` 的 `famC` 追踪图层 62。没有运行发布包安装器，A8 的安装选择与卸载覆盖范围仍无实车证据。[v1256 发布说明](https://github.com/fifthBro/mh2p-cluster/releases/tag/v1256)
- **渲染窗口命名。** fifthBro v1256 的 `cluster`（SHA-256 `04f9e05118f631354ab45238c284f66ee5a0fb2b372ec7a21398b67a1db0eb2a`）在五处调用 `screen_set_window_property_cv`，传入属性 20（`SCREEN_PROPERTY_ID_STRING`）、长度 2 和字符串 `"62"`。例如调用点 `0x0804a84a` 紧随窗口创建，字符串的虚拟地址为 `0x080645e0`。同一个 `62` 也出现在 `famC` 的 Java 组合请求里。
- **原厂发现路径。** A8 固件的 DisplayManager 二进制在 Screen 事件处理器中包含读取 `SCREEN_PROPERTY_ID_STRING`、登记 displayable、订阅更新及把软件窗口加入管理器根窗口组的诊断字符串。它也包含相同 displayable ID 已注册时先注销旧窗口的分支，因此每次登记前检查 ID 是否已占用。
- **组合路径。** `famC` 对 HMI terminal 1 请求内部 display 4 的 `[41, 33, 62]`，隐藏 33 并显示 62。它还从原厂地图层 33 同步位置，在页面切换或部分确认缺少 62 时重新请求。手动恢复方法返回 `[41, 33]`。移植到 A8 时要根据当前页面、布局和 KDK 状态恢复，并核对与本次请求对应的 session 和返回列表。
- **实车对照。** 中控普通应用窗口进入 Screen 显示器 1 的场景后标记为 `ENOTSUP`，更新计数为零。管线 3 始终使用原厂 `LVDS1` 窗口。这解释了独立窗口提交 100 帧后无可见画面，具体是哪项合成条件触发 `ENOTSUP` 尚未确定。快照为 `screen-output-HeB5cU.txt`。

- **A8 实车登记已验证。** 驻车预检读完 17 个窗口，没有发现 ID 字符串 `62`。透明测试窗首次提交后，两个快照都显示其 ACL 归属 `manager:ctx-1`，父窗口和根窗口均为原厂 DisplayManager 的 `win-0`。窗口状态为 `INVISIBLE`，期间仪表管线 13 的来源始终为原厂 `LVDS2`（`win-2`）。探针返回 0，退出后其 Screen 实例消失。日志为 `data/vehicle-access/display-discovery-20261205/register-62-TCqgoN.txt`。

- **A8 仪表地图区域已实测供图并恢复。** 原厂 `dmdt` 在 SSH 伪终端里返回当前组合。大地图导航页的 display 4 基线为 `[41, 33]`。短时加层 `[41, 33, 62]` 后，仪表截图仍是原厂地图。第二次用 `[41, 62]` 将图层 33 暂时移出组合，保留仪表 HMI 层 41。图层 62 的 1920×600 测试图替换了原厂地图区域。DisplayManager 的 1920×722 截图捕获了帧号 10，车主也确认仪表上看到了测试图。约 5 秒后组合恢复为 `[41, 33]`，截图再次显示原厂地图，探针返回 0，窗口实例消失。证据保存在 `data/vehicle-access/display-discovery-20261205/instrument-62-replace/`。
- **录像测试。** 使用 1920×600 画面、居中的三位帧号和 30 秒定时恢复，再次从 `[41, 33]` 切到 `[41, 62]` 后恢复。日志确认请求和恢复均成功，探针正常退出，临时 Screen 实例消失。证据为 `instrument-film-VQYYVW.txt`。

### 后续工作

1. 在本车验证无线 CarPlay 第二路视频协商、接收和解码，再把视频帧送到图层 62。1920×600 是此次测试图尺寸，手机编码尺寸和不同仪表布局的裁剪仍需单独确认。
2. 将切换接到 Java/HMI 生命周期，按当前导航所有权、VIEW 布局、KDK 和弹窗状态恢复。自动路径需核对 `showDisplayablesResult` 的 session、返回图层列表和实际画面。本轮验证的是驻车、大地图视图和原厂诊断工具定时切换，不包含这些自动交接行为。

## 10 月 24 日结论

**下一步先采集原厂仪表显示状态，再实现有独立恢复监控的短时测试图。** 已把原厂地图页追到 DisplayController → DisplayManager → DSI 的实际组合调用。不能直接用 A7 的 62 替换此前的 33，也不能只给窗口命名后就认为已完成接管。

本车原厂 context 25/26/94 包含 displayable 33；`defineContexts()` 没有组合任何 displayable 62。原厂 `IDisplayManager`、`DisplayManager`、`DisplayManagerMIB2High` 都没有 A7 helper 要求的 `activateClusterMirror62()` / `restoreClusterMapFromMirror62()`。这与 PR 说明“必须使用后期 Audi 集成构建”一致。

当时将 62 作为后期集成方案的候选。原厂 JSON 的 displayables 列表只有部分显式配置；静态配置缺少某 ID，不能判断它是否能动态注册。12 月 5 日实车验证见上文。

## 原厂页面、组合和确认

| 层级 | 目标代码证据 | 对原型的约束 |
| --- | --- | --- |
| 地图页 | `CombiNaviScreenBag1.nAV_FPK_MAP()` 创建 screen 4000010；DisplayController 绑定模型 168，static context 25 | 25 是静态后备值；模型存在时优先返回模型值，不能直接称为当前运行 context |
| 页面驱动 | `AbstractEALWindow.handleContextSwitch()` 优先取 popup 的 DisplayController，其次取页面；没有 controller 时使用窗口默认 context | 菜单、弹窗和切 tab 都可能重新发起原厂组合请求，一次切屏不能维持所有权 |
| 仪表默认 | `EALWindowCluster.getDefaultTerminalID()` 返回 1；`getDefaultContext()` 返回 23 | terminal 1 在 DisplayManager 映射到内部 display 4；不是 Screen display 1 |
| 地图组合 | context 25 = `[41,33]`；26 = `[20,41,33]`；94 = `[33]` | 94 省掉 HMI 41 等内容，不能直接当正式接管方案 |
| 非地图组合 | context 23 = `[41]`；24 = `[20,61]`；36 = `[61]` | 61 是原厂 Cluster Subframe，不能当作待用的视频层 |
| 实际请求 | `DisplayManager.switchContext()` 将 context 转为 displayable 列表，调用 `showDisplayables(internalDisplayID, list, sessionID)` | 本车此路径不是直接调用 DSI `switchContext()` |
| 确认 | `showDisplayablesResult()` 比较请求/返回列表并核对 session；事件分发再次检查 session | 需要观察确认和可见画面；发出请求或 getter 返回目标值不足以验收 |

`getCurrentContextID()` 在等待确认时可以返回 **requested context**。因此即便它返回新编号，也不能据此宣布接管成功。返回列表与请求不符时会构建 ID 为 -1 的 context；旧 session 的事件会被忽略。原型应保留请求代次、回调、返回列表与实际窗口状态。

原厂 `DSIDisplayListener.activeContext()` 只写日志，明确期待 `showDisplayablesResult()`。只监控 activeContext 将漏掉这条实际确认路径。原厂 wrapper 的 `showDisplayablesResult()` 没有利用参数 `result` 来决定列表是否匹配，后续观测仍应同时保存它，不能只复用 wrapper 的判断作为底层成功证明。

## 必须处理的三个覆盖/恢复问题

### 1. KDK 会把未知 context 改回 24

`DisplayManagerMIB2High.switchContext()` 在 `visibleKDKs[hmiTerm] == 20` 时调用 `addKDKToContext()`：25→26、27→28、23→24，**其他输入默认也变为 24**。因此只增加一个带 62 的新 context 后调用现有 switch，遇到 KDK 就可能丢掉新的视频组合。

移除 KDK 时，`removeKDKFromContext()` 还会把 26→25、28→27、24→23，并通过 terminal 1 切回。协调模块必须根据当前页面、KDK 与流状态重算组合；不能反复抢写 context 来抵消原厂事件。具体新 context 编号和是否使用 62 尚不分配。

### 2. 原厂 HMI 与注释行不是普通视频像素

`EALWindowCluster` 为 HMI 层 41 创建 1920×720 窗口。启用 subframe 时，另建 displayable 61，名义内容尺寸 1920×360；annotations 开启时窗口高度额外加 2，调用 `setAnnotation(true)`。初始化还在 terminal 7 上设置 61 的位置，并选择 context 36。

实车备份的 `displaymanager.json` 定义：41 为 HMI Cluster；61 的 annotation source 为 `(x=0,width=500,height=2)`，target 为 `(x=0,y=720)`；KDK 20 的 annotation target 为 `(x=1000,y=720)`。这些字段描述注释数据的位置，不是允许视频覆盖的地图矩形。

这说明至少要分别观察 terminal 1 / 内部 display 4 和 terminal 7 / 内部 display 7。**1920×720 只证明 HMI 画布大小，不能直接用作手机第二流编码尺寸或当前地图裁剪尺寸。** A7 的宽/窄地图还存在不同水平位置，不能仅按宽度推断布局。

### 3. 几何 API 的编号空间不一致

原厂 `DisplayManager.setPosition()` / `setOpacity()` 把 HMI terminal 转成内部 display ID 再调用 DSI。`setCropping()` 虽也计算 `internalDisplayID`，实际传给 DSI 的却是原始 `displayID` 参数：

```text
IDisplayManager.setCropping(cid, hmiTerminal, ...)
  -> DSIDisplayManagement.setCropping(hmiTerminal, cid, ...)
```

这是本轮反编译中的具体不一致，尚未实车验证，不能仅凭它断言当前地图存在 bug；其他调用者可能直接使用另一层 API。新模块不能照抄这个 wrapper 并假设所有方法使用相同编号空间。先采集调用及确认的 display ID、cid、源/目标矩形，再确定调用层。

`declareContexts()` 也不是增量追加：它把 `dc` 整体替换成输入长度的新数组。未来增加组合必须保留原表的索引、内容和既有特殊项，否则可能连主屏、下屏组合一起丢失。本轮没有调用该接口。

## 历史方案：只读基线的采集方法

新增只读 [collect-display-state.sh](../tools/vehicle-access/collect-display-state.sh)。通过 SSH stdin 执行，所有重定向放在电脑端。脚本记录阶段、起止时间、版本、进程、已有 slog、`/dev/screen` 及几个已确认别名目录的条目；还查询 loader 文件是否存在。每条命令保留退出码，不会把目录访问失败伪装成采集完整。

它不读取 Screen 像素、requests 节点或未经核实的 debug 内容，不创建 Screen context，不改地图可见性，不启用 DSITracer。Screen 目录访问仍可能触发系统自身的诊断模块延迟加载，不能称为完全零运行开销。

先在驻车状态做以下四份快照，另用同一时间线记录中控和仪表画面：

| 阶段 | 状态 | 主要比较 |
| --- | --- | --- |
| A0 | 断开 CarPlay，原厂仪表地图可见 | 原厂窗口/producer 与目录结构 |
| A4 | 苹果地图导航使仪表变指南针 | 原厂地图窗口是否仍存在；已有日志是否报告组合变化 |
| A6 | 切出仪表导航 tab 再切回，分别记录画面时间 | 页切换是否重建窗口或重新显示原厂层 |
| A8 | 断开 CarPlay 后重进导航 tab | 与 A0 对照恢复结果 |

Linux/WSL 从仓库根目录执行，每次换一个新文件名；先确保电脑网卡仍为 172.16.250.250/24，并已连接车机：

```sh
mkdir -p data/vehicle-access/display-discovery-20261024
timeout 45s ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes \
  -i ~/.ssh/mh2p-dev-p2873 -p 2012 root@172.16.250.248 \
  'ksh -s A0' < tools/vehicle-access/collect-display-state.sh \
  > data/vehicle-access/display-discovery-20261024/A0.txt 2>&1
```

其他快照同时改远端阶段参数与电脑文件名。`>` 会覆盖同名本地日志，重复采集请加序号。若退出码为 1，检查具体 failed command；124 表示电脑超时，需要保留部分输出。没有结束标记则不能视为完整快照。旧固件时间可能从 Jan 01 起算，需要以视频和电脑时间对齐。

**这轮是目录发现，不保证能取得 context、裁剪和图层归属。** 根据实际条目再挑已核实的文本状态节点；若已有 slog 不含确认链，再实现被动 HMI 观察或单独准备有恢复步骤的 scoped DSI trace。不要为补日志直接执行现有会改分区的 tracer 安装脚本。

## 2026-11-29 驻车实测

| 阶段 | 实车画面 | Screen 目录对照 |
| --- | --- | --- |
| A0 | CarPlay 断开，原厂仪表地图可见 | `navigation`、`displaymanager` 和 `j9` 已存在 |
| A4 | CarPlay 已连接，开始苹果地图路线后显示指南针 | 新增 `dio_manager`，原厂实例编号与 A0 一致 |
| A6 | 保持苹果地图导航，切出再切回仪表导航页，仍显示指南针 | 实例编号与 A4 一致 |
| A7 | 结束苹果地图导航，CarPlay 保持连接，原厂仪表地图恢复 | 包括 `dio_manager` 在内的实例编号与 A6 一致 |

日志保存在本地 `data/vehicle-access/display-discovery-20261129/`。四次采集均有结束标记。每次唯一失败的检查是 `/proc/boot/ldqnx.so.2`，补查确认实际路径 `/usr/lib/ldqnx.so.2` 指向 `/proc/boot/libc.so.3`。未采集 A8 断连恢复。

A7 记录了原厂行为。CarPlay 保持连接时，结束手机导航后恢复原厂地图为可选行为。目录快照能确认实例编号，实际组合请求、确认结果和地图可见性仍需下一轮观察。

## 后续原型的明确交付边界

1. 确认运行态地图 producer、实际几何、组合确认与原厂恢复入口；补齐 libc/loader 与 SDK/导入 ABI 验证。
2. 实现短时动态测试图：独立新 producer、帧号/边框；独立进程监控超时/崩溃恢复；保留 HMI 与注释链，处理 KDK、弹窗和 tab 变化。初次不加入 CarPlay 能力声明。
3. 测试图通过后验证本地第二路 NvMedia 与主屏并行；随后才接手机 111 接收、认证、解密与拆除。

退出不能固定“恢复到 25”：退出时页面可能已变，应让原厂按**当前**导航所有权、页面、KDK 和布局重新选择状态；确认原厂 producer、组合与可见画面恢复。恢复显示也不自动恢复先前已被停止的原厂路线引导。

## 证据与复现

原版 `lsd.jar` SHA-256：`2c9fa79bddcda57f95cc7ecd2d6561b11d34d7dede1dae727da2b28c8c1d24ed`；实车 `/ifs/lsd.jxe` 与原版一致，既有全屏补丁只有 terminalmode 的两个 class，见[实车基线](live-baseline.md)。静态 JAR 仍不是本轮取得的运行类转储。

工具 [prepare_p2873_display_evidence.py](../tools/firmware/prepare_p2873_display_evidence.py) 固定原版哈希，选出 83 个未经修改的 class，保存 class/方法字节码指纹；不加载或执行原厂类。本轮逐项比对所选 class 与原 JAR 的字节，错误基线和覆盖已有目录的负例通过。采集脚本通过 Bash 语法检查，尚未在目标 QNX 上运行。

```sh
python3 tools/firmware/prepare_p2873_display_evidence.py \
  --jar data/vehicle-access/firmware-audit/app/eso/hmi/lsd/lsd.jar \
  --output data/analysis/p2873-display-evidence-new
data/tools/jre/bin/java -Xmx1500m -jar data/tools/cfr-0.152.jar \
  data/analysis/p2873-display-evidence-new/display-evidence.jar \
  --outputdir data/analysis/p2873-display-evidence-new/java --silent true
```

本轮结果在忽略目录 `data/analysis/p2873-display-evidence-20261024/`，另有逐步选类的 `p2873-display-handover/`。CFR 0.152 SHA-256 为 `f686e8f3ded377d7bc87d216a90e9e9512df4156e75b06c655a16648ae8765b2`；条件和调用语义来自人工阅读反编译，字节码指纹只固定证据，不是运行验证。

外部对照为已保存的 [Audi PR #17 固定分支](https://github.com/tearfalls1987/mh2p-cluster/tree/6fd951bd8d830d6df4c34fb1c1f0250ba7fcda20/audi-mh2p) README/helper 与 field notes；本轮没有重新查询上游状态。其他依据：[原厂地图隐藏链](native-map-gating.md)、[显示路由与接收缺口](firmware-analysis.md)。
