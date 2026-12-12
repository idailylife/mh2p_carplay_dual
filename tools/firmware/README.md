# P2873 离线分析工具与复现

所有命令从项目根目录运行。只在本地主机解析固件数据，不加载固件 ELF/JAR 或运行包内脚本。提取目录必须是新目录，已有结果不会自动覆盖。

## 工具

| 工具 | 输入与输出 |
| --- | --- |
| `extract_qnx6.py` | little-endian QNX6 镜像 → 普通文件与 JSON 清单；符号链接仅记录 |
| `extract_mifs.py` | 完整 P2873 `LZ4_` 容器 → 分 IFS 目录与 JSON 清单；验证每个 IFS 校验 |
| `disassemble_arm.py` | ARM ELF 和函数名正则 → 标注调用目标/原始 literal 的线性反汇编 |
| `inspect_p2873_abi.py` | 已验证实车 libairplay/dio → 哈希门、31 个符号/代码指纹和 relocation；不推断完整原型 |
| `inspect_jar.py` | JAR → class 结构、方法签名及短方法字节码 JSON |
| `prepare_p2873_display_evidence.py` | 固定原版 lsd.jar → 83 个显示/地图相关 class 子集与逐方法指纹；拒绝错误基线和覆盖已有输出 |
| `verify_p2873.py` | 已提取目录与 installer 清单 → `data/analysis/verification.json` |
| `summarize_carplay_plist.py` | 单个已导出的 `/info` 或 SETUP plist 正文 → displays 数量/尺寸、streams 类型与端口；按角色检查键，不推断请求方向或是否收帧 |
| `test_extractors.py` | 合成样本，验证寻址、损坏处理、路径限制及重复记录保存 |
| `test_summarize_carplay_plist.py` | 合成 XML/二进制 plist，验证字段汇总、类型标签、角色不匹配及 CLI 退出码 |

Python 3 标准库用于文件系统/完整性工具；MIFS 使用主机 `liblz4.so.1`。反汇编依赖本地 `data/tools/python/` 内的 Capstone **5.0.9**、pyelftools **0.33**。Java 反编译使用 `data/tools/jre/bin/java` 和 CFR **0.152**，并不执行目标类。

EFS 使用保存在 `data/tools/qnxprobe.py` 的上游 qnxprobe **1.29**，SHA-256 为 `af8697851db58b1283cdb1b5f21feb0af2a48a7e6078ca3bb9227a57f28f2330`，来源 <https://github.com/abrignoni/qnxprobe>。这是按下载文件哈希固定的快照，未声称固定其上游提交。结构参考另见 <https://github.com/ReFirmLabs/qnx6-extractor>；本项目 QNX6 提取器为 Python 3 实现，不依赖旧 Python 2 工具。

CFR JAR SHA-256：`f686e8f3ded377d7bc87d216a90e9e9512df4156e75b06c655a16648ae8765b2`。

## 提取

原 ZIP 和三个镜像的哈希见[固件静态分析](../../docs/firmware-analysis.md)。缺少 `data/package/` 时，仅从原包恢复 `Meta/`、三个目标镜像及其同目录 `installer.txt`；保持 ZIP 的 `Data/...` 层级。不得执行 installer。

```bash
python3 tools/firmware/extract_qnx6.py \
  data/package/Data/MMX2P.app_CLU28_MMX2P_AU_AS_G35_002PROD/20/app.img \
  --sb-offset 0x2000 --data-offset 0x4000 \
  --output data/extracted/app --manifest data/analysis/app-manifest.json

python3 tools/firmware/extract_mifs.py \
  data/extracted/app/img_restore/main_stage2.ifs.lzo \
  --output data/extracted/mifs-full --manifest data/analysis/mifs-manifest.json

python3 data/tools/qnxprobe.py \
  --extract data/analysis/efs-system.zip \
  data/package/Data/MMX2P.efs-system_CLU28_MMX2P_AU_AS_G35_002PROD/20/efs-system.img
```

QNX6 可以省略 `--output` 先只生成目录清单。默认偏移专门对应本目标；不自动猜测其他固件布局。使用新的输出目录重复提取时，也为 `--manifest` 指定新的文件名。

EFS 导出 ZIP 的 `lba0/` 是镜像根目录标签，映射车端 `/mnt/system`。本轮将其解压至 `data/extracted/efs-system/`，先验证每个条目不是绝对路径且不含 `..`，再检查 ZIP CRC。导出档还含 qnxprobe 的元数据，147 是固件普通文件数，不是 ZIP 总条目数。qnxprobe 对 F3S 的重建未做第二套独立解析；清单字段与生产配置相互吻合，不把导出 CRC 当成算法认证。

完整 MIFS 位于应用内恢复文件。**不要用 32.5 MB 的 `main_stage2.img` 代替 71.98 MB 的恢复文件**，它只是相同容器的 NOR 前段。提取器会拒绝截断块。

## 关键反汇编

```bash
PYTHONPATH=data/tools/python python3 tools/firmware/disassemble_arm.py \
  data/extracted/app/eso/lib/libairplay.so \
  '^(AirPlayCopyServerInfo|AirPlayReceiverSessionSetup|AirPlayReceiverSessionTearDown|AirPlayReceiverSessionScreen_Setup|ScreenStreamCreate)$' \
  > data/analysis/airplay-core.asm

PYTHONPATH=data/tools/python python3 tools/firmware/disassemble_arm.py \
  data/extracted/app/eso/lib/libairplay.so \
  '^(AirPlayReceiverSessionPlatformControl|AirPlayReceiverServerCopyProperty)$' \
  > data/analysis/airplay-platform.asm
```

其他证据函数可按报告中的名字筛选；`--start 0x3738a --size 0x16` 可以从明确 Thumb 边界复核局部。该工具不恢复控制流，不区分全部嵌入数据；ASM 中可能包含文字池与跳表的伪指令。PLT 注释按 ARM 指令及 ELF relocation 解析，包括旋转立即数；地址均为 ELF VA，不是运行时 ASLR 地址。

独立核查 SETUP 跳表：

```python
import struct
from pathlib import Path
b = Path('data/extracted/app/eso/lib/libairplay.so').read_bytes()
print([(100 + i, hex(0x373a0 + 2 * value))
       for i, value in enumerate(struct.unpack_from('<11H', b, 0x373a0))])
```

## Java 与完整性

本轮从原厂 `lsd.jar` 中按类路径提取研究子集 JAR，不改 class 字节：

- `target-classes.jar`：terminalmode、CarPlay DSI、cluster、显示服务相关包及 ScreenId 类。
- `display-classes.jar`：DisplayManagerMIB2High、DisplayContext/DisplayManagement 等类。
- `map-classes.jar`：`de/eso/hmiservice/display/`、`de/audi/tghu/navi/app/map/instances/` 以及 `AbstractMap`。

这些是派生研究输入，不是部署包。若重建其他子集，按报告列出的原类完整路径从原 JAR 读取并保留路径即可。

```bash
data/tools/jre/bin/java -Xmx1500m -jar data/tools/cfr-0.152.jar \
  data/analysis/target-classes.jar --outputdir data/analysis/java --silent true

python3 tools/firmware/inspect_jar.py data/extracted/app/eso/hmi/lsd/lsd.jar \
  --match org/dsi/ifc/carplay/AppState --match org/dsi/ifc/carplay2/AppState

python3 tools/firmware/verify_p2873.py \
  --source-zip /path/to/4K0906961AD_MH2p_AS_AUG35_P2873.zip

python3 -m unittest discover -s tools/firmware -p 'test_*.py' -v
```

原包已核验后日常复核可省略 `--source-zip`，避免重复读取 4.4 GiB。校验脚本比较全部清单分块、主备超级块、NOR 前段/完整恢复文件、66 个 JAR 和 1109 个 ELF，并比较本地两个参考补丁与目标 class 结构。它不进行签名认证、运行测试或硬件兼容性证明。

`data/analysis/verification.json` 保存本轮实际结果。`changed_methods` 指原始 Code 字节不同，不能忽略常量池后把每项自动解释成语义变化；报告中的 getter 与构造器结论另有反编译/字节码核查。
