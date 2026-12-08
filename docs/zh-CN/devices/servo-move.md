# 在聊天中移动 RaspFan 相机支架

仅限源码桌面预览。在仓库根目录使用已准备好的 Python 源码环境（`.[ui,test]`）运行明确标注的模拟器：

```powershell
$env:PYTHONPATH = "$PWD/src"
$env:ODESSY_API_TOKEN = [guid]::NewGuid().ToString('N')
python scripts/raspfan_preview.py --simulate-servo --state-dir .verification/servo-manual --port 8877
```

在 `apps/desktop` 的第二个终端中，将 `ODESSY_API_TOKEN` 私下设为相同值，再运行：

```powershell
flutter run -d windows --target lib/device_preview.dart --dart-define=ODESSY_DEVICE_PREVIEW_URL=http://127.0.0.1:8877 --dart-define=ODESSY_DEVICE_PREVIEW_TOKEN=$env:ODESSY_API_TOKEN
```

输入 **Turn RaspFan left three small steps, then right two.** 核对 **Left × 3, then right × 2 on RaspFan**、目标和有序参数，然后点击 **Allow once**。结果应依次显示 `left, left, left, right, right`，重新打开聊天不能再次执行。拒绝不会发送命令。预览使用确定性路由；语音转写 API 测试走相同工具及审批流程，未验证真实模型或麦克风。动作属于高风险，必须在聊天中审批。

两个终端不会自动共享临时令牌。结束后按 Ctrl+C 停止预览并移除令牌。模拟器保存命令位置；再次验收使用新的状态目录。

## 实机验收前

请操作者注视支架，先确认左右/上下方向和保守行程。旧脚本只读参考，启动可能自动移动。`servo_simulation.py` 中的值不是实机标定。本功能不会启动 pigpiod 或自动建立位置参考。

使用现有严格 SSH 信任，将 `src/odessy/devices/raspfan_controller.py`（改名 `controller.py`）、`servo_plan.py` 和 `servo_controller.py` 放到 `/home/JFan/.odessy-raspfan-servo-v1/`。保留旧 `/home/JFan/.odessy-raspfan-v1/`。新固定入口处理状态、拍照和舵机；缺少标定时不会发送 GPIO 命令。

在 Pi 新目录创建 `servo-config.json`，字段为 `revision`、`axes`、`step_seconds`、`max_duration`。`axes` 中 `pan` 和 `tilt` 各需 `pin`、`minimum`、`maximum`、`step_us`、`positive_direction`。pan 为 GPIO17，tilt 为 GPIO22。微秒脉宽行程和正方向必须经过监督确认；pan 正方向可选 left/right，tilt 可选 up/down。代码上限为每步 1–50 微秒、0.05–0.5 秒，总计最多 20 秒；不代表硬件安全范围。

操作者已建立并确认当前位置后，替换两个占位符，记录其已知脉宽：

```sh
python3 /home/JFan/.odessy-raspfan-servo-v1/controller.py --reference PAN_US TILT_US --confirm-supervised
```

该命令只记录已有参考，不会定位支架。位置是命令值，不是测量值。重启、标定变化、中断/结果不确定或手动挪动后必须重新监督建立参考。

去掉 `--simulate-servo`，使用新状态目录和 8876 端口运行预览，桌面连接同一端口。先检查状态，再请求每一步都在验证行程内的短序列。核对一次审批并同意，由操作者确认方向、顺序和 PWM 关闭。仅在全部中间位置安全时实测五步示例；拍照前单独检查镜头朝向并审批。沿用聊天 Stop/任务取消；只有控制器确认才显示已取消。发送后断连记为 `unconfirmed`，不会自动重放。

## 修改和验证

`servo_plan.py` 负责完整行程验证；`servo_controller.py` 负责 Pi 标定、持久化防重放、互斥、取消及独立 PWM 看门狗；`raspfan.py` 绑定审批与传输。模型不能传入脉宽。协议仍为版本 1，新增允许列表操作。

```powershell
python -m pytest tests/test_servo_move.py tests/test_raspfan.py tests/test_device_job_lifecycle.py tests/test_device_job_http.py tests/test_chat_device_controls.py -q
python scripts/check_desktop_contracts.py --check
```

在 `apps/desktop` 运行 `flutter analyze --no-pub` 和 `flutter test --no-pub`。原生集成测试支持 `ODESSY_SERVO_SIMULATION=true`，配合新状态目录及原有 API URL/令牌参数。此验证不代表 wheel、安装器或已安装应用通过验收。实机运动、方向标定、真实麦克风及模型分别记录验收证据。英文完整说明见 [servo-move.md](../../devices/servo-move.md)。

## 在聊天中点头或摇头

在已配置 Python 和 Flutter 的 Windows 源码仓库根目录打开 PowerShell，启动独立预览。

```powershell
.\scripts\raspfan_preview_windows.ps1 -SimulateServo -Port 8891
```

输入 **RaspFan, nod twice.**，核对 **RaspFan · Nod × 2** 后点击 **Allow once**。聊天应显示 **Confirmed 2 of 2 repeats** 和 **PWM off confirmed**。从 **Recent** 重新打开聊天可查看保存的结果。点击 **Reject** 不发送请求。关闭预览或在 PowerShell 按 `q` 结束，启动脚本会关闭本地服务。若工具不在 `PATH`，用 `-Python` 和 `-Flutter` 指定已有工具路径。

`servo.gesture` 接收已注册的设备、`nod` 或 `shake` 及一到两次重复。Pi 使用已标定的步长，在已保存的参考位置两侧各走一步，保留 SP5 的往复节奏。点头只驱动 GPIO22 的俯仰；摇头只驱动 GPIO17 的水平旋转。完成时该轴回到参考位置。停止时保留最后的命令位置并报告控制器确认的完整次数。结果不确定时先检查，再请求新的动作。显式方向仍用 `servo.move`，拍照须独立请求和审批。

### RaspFan 人工验收

沿用上文的三个控制器文件和 Pi 目录。用更新后的控制器记录受监督确认的参考位置，使参考与最后的命令位置分开保存。沿用已确认的参考、脉宽范围和方向。记录参考不会驱动两个轴。若缺少脉宽范围或方向映射，先在监督下确认，再审批动作。角度范围无法直接换算为脉宽范围。

```powershell
.\scripts\raspfan_preview_windows.ps1
```

注视支架并确认两轴有足够空间后，输入 **RaspFan, nod once.**，核对 **RaspFan · Nod × 1** 并点击 **Allow once**。确认只有俯仰轴运动，结束后回到参考位置。然后单独输入并审批 **RaspFan, shake once.**，卡片应显示 **RaspFan · Shake × 1**。确认只有水平轴运动且回到参考位置。每次应显示确认完成一次和 PWM 关闭。分别反馈实际运动。两次重复用模拟器验证，语音转写自动测试验证同一审批流程。

```powershell
python -m pytest tests/test_servo_gesture.py tests/test_servo_move.py tests/test_raspfan.py -q
```
