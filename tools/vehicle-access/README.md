# 车机 SSH 访问准备 (`tools/vehicle-access`)

通过 **MH2p SD ModKit v2** + **USB 以太网网卡** 为 2019 Audi A8（`MH2p_AS_AUG35_P2873`）建立独立公钥 root SSH 访问（`r04` 已实车验证通过），供后续 [`deploy/`](../../deploy/README.md) 部署与日志采集使用。

## 硬件与基础依赖

- **USB 网卡**：实测通过的 D-Link DUB-E100（USB ID `2001:1A02`，固件自带驱动）。
- **ModKit 基础包**：[LawPaul/MH2p_SD_ModKit](https://github.com/LawPaul/MH2p_SD_ModKit/tree/82f9452401022a4a5deadbbb4aaa86fdf7ce71fb)，固定提交解压至 `data/tools/MH2p_SD_ModKit-82f9452401022a4a5deadbbb4aaa86fdf7ce71fb`（由 `.gitignore` 排除）。
- **模块行为（`MH2pDevSSH` r04）**：
  - 仅允许在 `MH2p_AS_AUG35_P2873` / QNX / root 下安装与运行；
  - 使用独立公钥 `/mnt/app/root/.ssh/mh2p-dev/authorized_keys` 与独立配置（RSA host key、`UsePrivilegeSeparation no`），不修改原厂 SSH 配置与原车公钥；
  - 开机每 2 秒等待 `en0 = 172.16.250.248` 就绪（最长 180 秒），仅在该地址监听 TCP `2012` 且仅允许公钥认证；
  - 首次安装自动备份现有 SSH 配置与版本文件到介质 `Backup/MH2pDevSSH/first/`。

## 1. 生成密钥与制作安装介质

在 Windows PowerShell 生成专用 RSA 密钥（也可运行 `prepare-key.ps1`）：

```powershell
ssh-keygen -t rsa -b 3072 -f "$env:USERPROFILE\.ssh\mh2p-dev" -C "mh2p-dev-p2873"
```

打包 FAT32 U 盘/SD 卡更新包（工具会逐文件校验 15 个 ModKit 基础文件的 Git blob 哈希并拒绝私钥/弱密钥）：

```bash
python3 tools/vehicle-access/build_ssh_media.py \
  --base data/tools/MH2p_SD_ModKit-82f9452401022a4a5deadbbb4aaa86fdf7ce71fb \
  --public-key /path/to/mh2p-dev.pub \
  --output data/vehicle-access/MH2p-P2873-SSH.zip
```

将 ZIP 根目录（直接包含 `Data/Meta/Mods/Logs`）解压到 FAT32 介质，插车执行工程/软件更新；重启后核对介质 `Logs/MH2pDevSSH.log` 含 `BUILD: p2873-ssh-r04` 与 `RESULT: SUCCESS`。

## 2. 连接与只读基线采集

车机 USB 数据口 → USB 网卡 → 网线 → 电脑（设置静态 IPv4 `172.16.250.250/24`，网关/DNS 留空）：

```bash
ssh -i ~/.ssh/mh2p-dev-p2873 -p 2012 root@172.16.250.248

# 只读采集系统基线
ssh -i ~/.ssh/mh2p-dev-p2873 -p 2012 root@172.16.250.248 'ksh -s' \
  < tools/vehicle-access/collect-baseline.sh > vehicle-baseline.txt

# 只读采集 Screen 显示状态快照
ssh -i ~/.ssh/mh2p-dev-p2873 -p 2012 root@172.16.250.248 'ksh -s A0' \
  < tools/vehicle-access/collect-display-state.sh > display-A0.txt
```

## 3. 卸载与主机回归测试

- **卸载 SSH 模块**：使用相同公钥介质，在 `Mods/MH2pDevSSH/` 下放置空文件 `uninstall.txt` 并执行一次更新流程，重启后撤销独立密钥并禁用模块（原车公钥与 ModKit 框架保留）。
- **主机模拟测试**（26 项，覆盖安装、r04 等待网卡、端口冲突、只读分区启动、诊断 failsafe、卸载及 ModKit 基础校验）：

```bash
python3 -m unittest discover -s tools/vehicle-access -p 'test_*.py' -v
```

QNX 6.6 工具路径与 OpenSSH 7.4 兼容性核对见 [QNX-COMPATIBILITY.md](QNX-COMPATIBILITY.md)。
