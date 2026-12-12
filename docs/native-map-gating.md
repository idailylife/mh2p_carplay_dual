# P2873：CarPlay 导航接管与仪表原厂地图隐藏

日期：2026-09-16。对象：`MH2p_AS_AUG35_P2873`，Audi A8 G35。

## 结论

**找到明确的软件控制链：手机取得导航所有权后，仪表导航界面切到指南针页；若此前处在原厂地图页，退出动作会暂停地图上下文，并请求地图服务隐藏该视图。** 这比“停止原厂路线引导”更进一步，但不能据此认定底层渲染线程、图层或显存已经释放。

此链判断的是 `Application.NAVI` 是否归属 `DEVICE`，不是 CarPlay 是否连接，也不是 CarPlay 是否占用中控屏幕。手机何时上报这一所有权，仍需对照实车日志；不能把“手机导航所有权”简单等同于用户打开地图 App 或开始路线引导的某个瞬间。

已定位的替代页面是 `NAV_FPK_COMPASS`，不是删除整个导航 tab。这为复用原厂 tab 提供了具体控制点，但没有补齐第二路 CarPlay 视频接收能力。

## 1. 输入状态与两条后续路径

以下类均来自目标原厂 `eso/hmi/lsd/lsd.jar`，不是公开修改版：

`SHA-256: 2c9fa79bddcda57f95cc7ecd2d6561b11d34d7dede1dae727da2b28c8c1d24ed`

1. `CarplayDSILifecycleController.DSICarplayListenerImpl.updateMode()` 将 DSI 的 `AppState[]`、`Resource[]` 转换后传给终端模式控制器。`CarPlayAppState` 保留有效的 App ID / owner 值。
2. `TMState.updateCurrentAppState()` 以 **DSI App ID 2** 识别 NAVI；`modifyOwner()` 在 **owner 2** 时置为 `ApplicationOwner.DEVICE`。当前归属手机而收到 owner 0、1 或其他非 2 值时，清为 `NOBODY`。这里的 ID 不等于 Java enum ordinal。
3. `StateHandlerImpl` 对 `NAVI: MAINUNIT → DEVICE` 和 `NOBODY → DEVICE` 都加入 `StopNaviRouteGuidance`；该命令实际调用 `getNaviAppHandler().stopRouteGuidance()`。这是停止原厂路线引导的路径。
4. `TMInterAppHandler.createTMAppState()` 另生成 `TerminalModeAppState(1, isAppOwnerDevice(Application.NAVI))`。这里的 **interapp App ID 1** 与上面的 **DSI App ID 2** 属于不同编号空间。
5. `NaviClusterCommonActivator` 把 `GALHandler` 注册为 `ITerminalModeUpdateListener`。`GALHandler.updateAppStates()` 读取 interapp App ID 1，然后 `updateNaviAppState()` 将 ChoiceModel **4000032** 写为手机导航时 1，否则 0。

模型正式名称为 `ICoreCombiNaviModelBank.NAVI_COMBI_IS_NAVI_RUNNING_ON_SMART_PHONE_CHOICE`。`GALHandler` 虽有 GAL 命名，实际接收的是通用 TerminalMode 通知；上述链包含 CarPlay，不能因类名就只归于 Android Auto。

```mermaid
flowchart TD
    A[CarPlay 上报 NAVI owner = DEVICE] --> B[终端模式导航归属变化]
    B --> C[停止原厂路线引导]
    B --> D[ChoiceModel 4000032 = 1]
    D --> E[仪表导航状态机切到指南针页面]
    E --> F[退出原厂地图页]
    F --> G[暂停地图上下文]
    G --> H[DSIMapViewerControl.viewSetVisible false]
```

## 2. 原厂地图页被哪个页面替代

相关类包为 `de/audi/tghu/combinavi/sm/`，页面工厂为 `de/audi/tghu/combinavi/hmi/highg35/`。

| 位置 | 关键条件或目标 |
| --- | --- |
| `CombiContextSMMInitMediators.initMediators()` | ChangeMediator 4000003 监听模型 4000032，发出事件 4000012 |
| `CombiContextSMMInitStates.initStateTrigger1()` | 状态 4000023 将事件 4000012 绑定到转移 4000073 |
| `CombiContextSMM.checkGuard()` | 转移 4000073 的目标 0 条件为模型值 `== 1`；目标 1 是默认分支 |
| `CombiContextSMMInitTransitions.initTransitionTargetStateList0()` | 转移 4000073 目标继承 4000029 的数组：`[4000048, 4000041]` |
| `CombiContextSMMInitStates.initStateDHSList()` | 状态 4000048 对应显示内容 4000025；原厂地图状态 4000045 对应 4000010 |
| `CombiNaviScreenFactory.createScreen()` | 屏幕 4000025 → `nAV_FPK_COMPASS()`；4000010 → `nAV_FPK_MAP()` |
| `CombiNaviScreenBag1.nAV_FPK_COMPASS()` | 创建 `HandCodedWidgetASICompass`，绑定模型 4000030 |

首次进入相关状态也受检查：转移 4000029、4000062 使用同样的模型条件；地图分支的转移 4000036 在手机导航为真时去 4000048，否则才进原厂地图状态 4000045。因此它不只是“已显示时遮盖一下”，手机拥有导航时重新进入也会选择替代页。

这里的模型 ID、状态 ID、转移 ID、屏幕 ID 都要分别解释。数字相同不表示同一个对象，尤其不能把这些数值与 DisplayManager 的 context/displayable 编号混用。

## 3. 隐藏命令确实到达地图服务接口

从地图状态退出的调用链：

```text
CombiContextSMMActions.execExitAction(stateID = 4000045)
  → NaviClusterFPKRevoActionProxyImpl.onMapScreenLeft()
  → MapClusterServiceProxy.switchKombiMapToHiddenContext()
  → MapClusterService.switchKombiMapToHiddenContext()
      → kombiMap.switchToHiddenContext()
          → AbstractMap.pauseContext(activeContext)
              → activeContext.onPause()
                  → Context.showMap(false)
                      → MVRequest.viewSetVisible(false)
                          → MVRequestControl.viewSetVisible(false)
                              → DSIMapViewerControl.viewSetVisible(false)
      → kombiMap.exitMapScreen()
```

`pauseContext()` 只对 `mResumed` 为真的上下文执行暂停；暂停后清除此标志并发送 `PAUSE_CONTEXT` 事件。`exitMapScreen()` 还会隐藏相关虚拟地图并置 `isInMap=false`。

已补查实际子类，避免只看基类作结论：`MapFactoryRevo` 为 mapNumber 1 创建 `MapKombiRevo`，其 AUTO 选择位置地图或总览地图。`CtxPositionMapRevo`、`CtxOverviewMapRevoKombi` 的继承链最终经 `CtxShown.onPause()` 调用 `Context.onPause()`；没有绕开 `showMap(false)`。`MapKombi.switchDisplayContext()` 虽为空，地图隐藏走的是上述另一条调用链。

**例外条件：** `MVRequestControl.viewSetVisible()` 在 DSI 未就绪时返回；若隐藏请求遇到 Java 系统属性 `AlwaysRenderMap=true`，会跳过向 DSI 发送 false。已搜索提取出的相关启动脚本/配置和 HMI 非 JAR 文件，未找到该属性的设置；这不是实车属性值的证明，也不是建议启用它。它只绕过地图服务的隐藏请求，不会撤销指南针页面切换。

证据目前到达 DSI 隐藏调用。尚未继续证明原生地图服务是否停止每帧绘制、保留后台低帧率渲染，或何时释放 Screen window / pipeline。不能把 `viewSetVisible(false)` 当作第二个 producer 已可安全占用 displayable 33 的证明。

## 4. 恢复与仪表通知

手机不再拥有 NAVI 后，`GALHandler` 将模型写回 0，同一 ChangeMediator 触发转移 4000073，默认分支回到状态 4000041 的原厂导航层级；随后进入地图分支时，4000036 的默认目标为 4000045。

`execEnterAction(4000045)` → `onMapScreenEntered()` → `switchKombiMapToAShownContext()` → `startActivity(Intent.AUTO)` + `enterMapScreen()`。上下文恢复时调用 `showMap(true)` 和解除 freeze。**地图可见性恢复不等于自动恢复此前已停止的原厂路线引导**；回到导航层级后的具体菜单/地图选择还受其他状态和用户操作影响。

另有 BAP 通知路径：`GALHandler` → `NaviClusterCommonExtension.updateGALState()` → `CombiBAPListener.setGALState()`。手机导航为真时 `updateInfoStates()` 优先发送状态 6。仅在 `isClusterMapFPKEntry()` 条件下，另设置 active RG type 为 2/3；不把 FPK Entry 条件无差别套到本车所有仪表配置。

## 5. 对复用原厂 tab 的意义

现在可以把下一步接入点缩小到两个地方：

- **页面选择：** 为“第二视频流已经就绪”增加独立状态，决定原厂地图、指南针、苹果地图视频的显示；仅修改 `GALHandler` 的布尔值会同时影响其他导航行为，不能当成完整接入方案。
- **画面生命周期：** 利用已存在的原厂地图隐藏/恢复入口，再验证显示 context、displayable 33、图层所有权、切 tab、断开及错误回退。必须确认旧画面停止占用输出，再让新画面接管。

若只想原厂地图与手机导航共存，可以研究这个 UI 条件的局部调整；若目标是独立苹果地图，仍需补齐[接收层报告](firmware-analysis.md)所述的类型 111 接收/解码缺口。原厂地图的隐藏逻辑不会自行产生第二路视频。

实车验证可围绕四种情况记录同一组状态：只连接 CarPlay、只切中控到 CarPlay、手机导航取得所有权、手机结束导航或断开。观察 DSI AppState、模型 4000032、屏幕 4000010/4000025、地图 visible 请求及实际 Screen 图层；这能验证手机端上报时机和底层输出行为。本次未连接车辆、未制作或安装修改固件。

## 6. 证据与复现

本次派生数据均在 `data/analysis/`：

- `native-map-evidence.jar`：从目标 JAR 原样选出的 219 个相关 class。
- `native-map-evidence.json`：原 JAR SHA-256、各 class 路径/哈希、继承关系、方法签名与字节码哈希。
- `java-native-map-evidence/`：统一的 CFR 0.152 反编译输出。
- `native-map-*-search.json`、`native-map-*-classes.jar`、`java-native-map-*/`：按 interapp、状态机、视图和上下文逐步追踪的中间结果。

复查统一证据包的结构与方法指纹：

```sh
python3 tools/firmware/inspect_jar.py data/analysis/native-map-evidence.jar > data/analysis/native-map-evidence-inspection.json
data/tools/jre/bin/java -Xmx1500m -jar data/tools/cfr-0.152.jar data/analysis/native-map-evidence.jar --outputdir data/analysis/java-native-map-evidence --silent true
```

读取 class ZIP 条目时校验 CRC，结构解析固定原始字节码指纹；条件语义和调用链由 CFR 输出人工追踪。没有执行目标 Java 类，也不把指纹检查称为运行时测试。选取子集造成的依赖缺失提示不表示固件缺少这些类。
