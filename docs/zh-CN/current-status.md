# 当前支持与发布状态

[English](../current-status.md) | **简体中文** | [Español](../es/current-status.md)

> 说明：英文文档为权威版本（canonical），本页为简体中文翻译，仅供参照；界面截图显示英文界面，应用本身尚未本地化。

## 源码与发布基线

[v0.5.0-alpha](https://github.com/Trisoma/odessy/releases/tag/v0.5.0-alpha) 是 2026 年 11 月 19 日公开发布的预览版，包含 Windows x64 安装包。

安装包基于应用源码 `6f96e71`，早于 `08efca9` 的安全修复。[验证记录](../verification/windows-piper-installer-2026-11-18.md)列出了 EXE 的校验值，以及针对该文件的隔离升级和 Piper 合成检查。要使用之后的修复，请[从源码启动](getting-started.md)。

## 当前源码预览

桌面源码支持[多台 SSH 设备连接](../setup/ssh-computers.md)、[在 Custom 聊天中拍照和移动已校准的树莓派云台](devices/voice-control.md)，以及[实验性的英语、普通话和西班牙语语音](../setup/multilingual-voice.md)。界面仍为英文。请在用于录制的版本上检查麦克风、扬声器和设备。

## 首次贡献者运行

先看[入门指南](getting-started.md)，再按[手册](GOLDEN_PATH.md)核对一条获批的本地命令。[贡献指南](CONTRIBUTING.md)列出了组件检查。

## 能力矩阵

| 能力 | 已实现范围 | 重要边界 |
| --- | --- | --- |
| Desktop（桌面端） | 生产可用的 Flutter 外壳、项目/最近对话、inspector（检查器）、Activity & usage（活动与用量）、Jobs（作业）、Handoffs（交接）以及八个设置分组 | 页面可见并不能保证其后端能力可用。 |
| Durable history（持久历史） | 保存在用户配置文件本地的 SQLite 项目/对话/事件、搜索与有界导出 | 浏览历史没有副作用；已存储的调用不会被重放。 |
| Custom continuation（Custom 续接） | 将已完成的公开对话轮次恢复到全新的已授权控制器中 | 工作区绑定必须一致；授权（grants）、审批、作业与进程句柄都不会被恢复。 |
| Harness | 可选择的运行时，以及可读的已保存历史 | 重启后继续，以及 Custom 访问模式/上下文的对等能力均不可用；不会静默回退。 |
| Access modes（访问模式） | Custom 的 ask/auto/full（询问/自动/完全）模式，带服务确认与版本修订 | 现有策略、硬性拒绝、敏感路径与独立授权仍然有效。 |
| Context/memory/retrieval（上下文/记忆/检索） | 显式的项目事实、需主动开启（opt-in）的有界词法索引，以及 Custom 的上下文/引用 | 仍需要来源校验与当前实时工作区的权限。不会进行自动云端索引。 |
| Interactive terminal（交互式终端） | 本地 Windows PTY，配有经验证的打包 Node/原生辅助程序（native helper）与显式授权 | 以用户的操作系统权限运行；不提供远程 PTY、句柄恢复或输入重放。缺少闭环即视为不可用。 |
| Checkpoints（检查点） | 基于 Git 的有界文本快照与预览；受支持的非 Windows 恢复使用精确审批与安全快照 | 在基于句柄的安全机制就绪前，Windows 恢复已在服务与 UI 中禁用。创建/列出/预览仍可用；二进制/敏感/不受支持的文件被排除。 |
| Monitoring（监控） | 可选的 Go 聚合组件，支持本地/配对遥测与只读 SSH 状态 | 连通性、权限与数据新鲜度仍需分别判断。监控 DTO 不授予执行或工作区访问权限。 |
| SSH execution（SSH 执行） | 显式选择临时的 Custom 目标，并执行逐条精确批准的 `ssh.run` 命令 | 与监控相互独立；不提供远程沙箱、PTY、文件检查器，也不支持 Harness 通过 SSH 执行。服务重启后需重新连接。 |
| Voice（语音） | CPU 推荐 Piper，可选 Kokoro；Whisper 输入与唤醒下载分别选择 | 已验证安装后的 Piper 模型加载/合成；麦克风、播放、回声和唤醒需按设备验收。 |
| 安装 | Windows 安装包自带运行时，可选 Piper/Kokoro | 可下载公开的 alpha 版。安装包源码版本和检查见上文。 |

## 平台矩阵

| 平台 | 证据与支持级别 |
| --- | --- |
| Windows x64 | 主要的开发者预览目标平台；针对特定快照存在源码/CI 与已记录的原生/已安装检查。最终候选版本的验收仍另行进行。 |
| Linux x86_64 | 有源码/CI 覆盖；最终快照的可移植打包与原生 GUI 验收尚未确立。 |
| Jetson/Linux ARM64 | 仅有针对特定方向的历史监控、配对与语音证据。并不构成对桌面端或执行能力的普遍性声明。 |
| macOS | 未经验收。 |

本页不主张提供通用的最低 RAM/GPU 规格、完整沙箱、自主协调（autonomous coordination）对等能力或 MCU 支持。SSH 命令执行仅限于上文所述的有界 Custom 范围；它既不是通用的远程 IDE，也不构成隔离保证。

## beta 声明之前的门槛

1. 在基于句柄的保护机制经验证之前，发布候选版本中的 Windows 检查点恢复应保持禁用。对其他任何安全性/数据丢失方面的发现，要么予以解决，要么禁用相关功能。
2. 基于最终源码快照构建并审计一个一致的候选版本，固定运行时/辅助程序闭环、许可证与构建产物哈希。
3. 针对该候选版本验证隔离环境下的安装/更新/卸载，以及配置文件/历史/设置的保留情况；区分夹具（fixtures）与真实的保险库（vault）/提供商证据。
4. 使上手引导、受支持的工作流、截图与限制说明与该候选版本保持一致。
5. 记录维护者的视觉验收结果，以及其余平台/硬件/提供商门槛。

Alpha 并不豁免安全要求。不得将不安全的恢复路径当作生产环境安全的能力分发。参见[发布验证](../release-verification.md)（English only）。
