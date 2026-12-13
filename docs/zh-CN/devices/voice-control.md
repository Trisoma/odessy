# 用语音控制树莓派摄像头和云台

[English](../../devices/voice-control.md) | **简体中文** | [Español](../../es/devices/voice-control.md)

## 打开桌面应用

使用包含摄像头和云台控制功能的 Windows 桌面版本。如果电脑安装的是公开发布的 v0.5.0-alpha，请按[源码入门](../getting-started.md)启动预览版。在 **Settings** 中配置模型并测试麦克风和扬声器，再启用已配置的唤醒词。英语、普通话和西班牙语的设置见[多语言语音](../../setup/multilingual-voice.md)。

![使用测试数据的 Devices 监控页面](../../view/current/devices-odyssey.png)

*截图来自使用测试数据的源码预览版。采集详情见[截图集](../../view/README.md)。*

**Devices** 中的临时连接沿用[监控程序和 SSH 连接器](../../setup/ssh-computers.md)。如果源码服务找不到监控可执行文件，在启动桌面应用前将 `ODESSY_MONITOR_BIN` 指到与源码兼容的监控程序。使用 SSH 密钥或代理，并确认 `known_hosts` 中的主机密钥。不要为了继续操作而接受已变化的密钥。

## 在树莓派旁准备

启用检查只读取控制器的就绪状态，不拍照、不启动 PWM 驱动，也不移动云台。在有人监督的这一步之前，树莓派可以关机。

把三个源码文件放入树莓派上已有的 `$HOME/.odessy-raspfan-servo-v1/` 目录。在 Windows 的源码仓库根目录运行以下 OpenSSH 命令。按 `用户@主机` 格式输入 SSH 地址，并输入树莓派配置的端口。先通过独立渠道确认主机密钥；如果 SSH 拒绝连接就停止。若远端目录不存在，先以该 SSH 用户创建目录。保留原有的校准和舵机数据库。

```powershell
$pi = Read-Host 'SSH 地址（用户@主机）'
$port = [int](Read-Host 'SSH 端口')
scp -P $port -o StrictHostKeyChecking=yes src/odessy/devices/raspfan_controller.py "${pi}:.odessy-raspfan-servo-v1/controller.py"
scp -P $port -o StrictHostKeyChecking=yes src/odessy/devices/servo_plan.py src/odessy/devices/servo_controller.py "${pi}:.odessy-raspfan-servo-v1/"
```

在树莓派上确认 `pigs pigpv` 返回版本号。若连不上，在有人监督的情况下恢复现有 PWM 服务。确认两个轴都有活动空间，并核对方向映射和限位。先在现场确定实际起始位置，再按[校准和参考位置步骤](servo-move.md)记录。记录命令不会居中、检测或移动云台。重启、手动移动、修改校准或动作未确认后，都要重新监督确认参考位置。

## 说出请求，检查并批准

1. 打开 **Devices → Connect a device**，输入 SSH 地址和端口，把 **Device name** 设为 **Desk Camera**（也可以用其他唯一名称），然后连接。在 **Devices** 中打开新设备，然后选择 **Enable camera and mount**。确认后检查 **Status**、**Photo** 和 **Calibrated motion**。保持 **Use for agent commands** 关闭，无需授予远程命令权限。设备未准备好时，修正配置再选 **Recheck capabilities**。
2. 打开 **Custom** 聊天并启用唤醒监听。每次先说配置好的唤醒词，等录音开始后再说下列请求之一。检查卡片上的设备和动作，然后点击 **Allow once**。说“允许”不能批准拍照或移动。

   | 唤醒后说 | 批准后检查 |
   | --- | --- |
   | “Turn Desk Camera left one small step.” | 按校准的摄像头方向向左一步，然后关闭 PWM。 |
   | “Take a photo with Desk Camera.” | 聊天中出现一张照片；批准前先确认镜头朝向。 |
   | “Desk Camera, nod twice.” | 只动俯仰轴，点头两次，俯仰回到参考位置并关闭 PWM。 |

3. 启用语音输出后，听每次操作结束后的结果。从 **Recent** 重新打开聊天，确认原照片和动作结果仍在，且没有再次执行。在 **Devices** 把 **Desk Camera** 改为 **Shelf Camera**，用新名字再试。旧名应不再匹配。若两台设备同名，先改名再试。
4. 要验证拒绝，发出请求后选择 **Reject**。若结果是 **Unconfirmed**，到设备旁确认，Odessy 不会重试或切换设备。选择 **Disable camera and mount** 撤销硬件访问；这不会授予或更改远程命令权限。启用状态和名称仅在当前服务会话有效，已保存的结果仍保留在聊天中。

选择支持图像的模型后，在同一个 Custom 聊天中问 **“那张照片里有什么？”**。Odessy 会使用符合请求的最新已保存照片。如果模型在云端运行，服务提供商会收到这张照片来处理该请求。

## 录制前试跑

在同一个 Custom 聊天中，用唤醒词先请求拍照，再请求云台小幅移动一次。分别点击 **Allow once**。确认照片确实来自摄像头，云台实际移动过；如果开启了语音输出，也要确认听到了结果。从 **Recent** 重新打开聊天，确认两项结果仍然可见。如果演示要展示第二台 SSH 电脑，请在发出第一个请求前连接它，然后确认两台设备始终都列在 **Devices** 中。

## 不连接树莓派验证

安装测试依赖后，从源码仓库根目录运行：

```powershell
python -m pytest -q tests/test_voice_device_control.py
python scripts/check_desktop_contracts.py --check
```

测试走正常桌面唤醒和聊天流程，SSH、摄像头和舵机均用模拟替代。它不验证真实麦克风、硬件或安装包。
