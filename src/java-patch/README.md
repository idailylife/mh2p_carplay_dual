# Java HMI 自动切换与指南针压制补丁 (`src/java-patch`)

面向 2019 Audi A8 (D5) `MH2p_AS_AUG35_P2873` IBM J9（Java 1.4 / class version `48.0`）的极简字节码补丁构建器。生成仅含 3 个 class 的覆盖 JAR（`/mnt/app/eso/hmi/lsd/jars/P2873DualCluster.jar`），不修改 `/ifs/lsd.jxe` 或 `lsd.sh`，与既有 `FullScreenAACPCL.jar` 零类重叠。

## 包含的 3 个类

| 类名 | 来源 | 作用 |
| --- | --- | --- |
| `de/eso/hmiservice/display/P2873ClusterHook` | 新建 | 轮询 `/tmp/p2873_cluster_active`（400 ms 间隔、6 秒 dead-man 超时回退）；提供 `filterDisplayables`（`33 -> 62`）、`normalizeShown`（`62 -> 33` 保留 KDK/Tab 状态）、`onSetPosition`（同步图层 33 坐标到 62）与 `gateNaviOnPhone` |
| `de/eso/hmiservice/display/DisplayManager` | 原厂 `lsd.jar` 精准打补丁 | 在 `switchContext`、`showDisplayablesResult`、`setPosition` 插入 Hook，并新增 `p2873ReapplyCluster()` 供状态跳变时即时重刷 display 4 组合 |
| `de/audi/tghu/navi/app/cluster/GALHandler` | 原厂 `lsd.jar` 精准打补丁 | 在 `updateNaviAppState(boolean)` 入口通过 `gateNaviOnPhone` 压制手机导航触发的原厂指南针页，并新增 `p2873ReapplyNavi(boolean)` 供断流后即时恢复 |

## 构建与校验

`test_patch.py` 会先调用 `build_patch.py` 生成 JAR，再通过 `data/tools/jre/bin/java -Xverify:all` 加载原厂 `lsd.jar` + 补丁 JAR，完整校验 class 版本（`48.0`）、字节码严格验证以及 inactive / active / stale(>6s) 三种运行时状态：

```bash
python3 src/java-patch/build_patch.py
python3 src/java-patch/test_patch.py
```

产物位于 `src/java-patch/build/P2873DualCluster.jar`。

## 衍生与许可声明

本模块的 `de/eso/hmiservice/display/DisplayManager` 图层 `62` 显示交接思路衍生自 [fifthBro/mh2p-cluster](https://github.com/fifthBro/mh2p-cluster)（`v1256`，CC BY-NC-SA 4.0），随仓库以 **[CC BY-NC-SA 4.0](../../LICENSE)** 协议发布。
