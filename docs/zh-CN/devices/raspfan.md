# 在聊天中查看 RaspFan 状态并拍摄一张照片

要用自己的设备名称连接树莓派，请参阅[在普通 Custom 聊天中用语音控制设备](voice-control.md)。

**仅限源码预览，不代表已安装应用通过验证。** RaspFan 是真实设备；Atlas 和 Nova
仍是模拟设备。[舵机设置](servo-move.md)另见专门指南；本次无新面板、安装器或自动发现功能。

## 从仓库根目录运行

先按[源码安装指南](../../getting-started.md)准备带 `.[ui,test]` 的 Python 环境。
Pi 使用现有的系统 Python 和 `rpicam-still` 或 `libcamera-still`，不要改全局包或服务。
用正常 Windows SSH 配置验证 `ssh JFan@RaspFan`。保持严格主机密钥检查；不要复制
私钥、跳过校验或使用沙箱中不同的信任文件。

把 `src/odessy/devices/raspfan_controller.py` 放到 Pi 的
`/home/JFan/.odessy-raspfan-servo-v1/controller.py`。仅在目录不存在时创建；已有目录必须
先检查归属再更新。不要运行或导入旧的 Pi 项目，它们可能在初始化时驱动 GPIO。
控制器是独立可运行的标准库程序。完整暂存命令见[英文指南](../../devices/raspfan.md)。

启动仅监听本机的服务，状态写入独立目录，令牌不会写入服务日志：

```powershell
$env:PYTHONPATH = "src"
$env:ODESSY_API_TOKEN = [guid]::NewGuid().ToString("N")
python scripts/raspfan_preview.py --state-dir .verification/raspfan-preview --port 8876
```

在第二个终端设置**同一个临时令牌**，再运行已有的自动连接源码预览入口。
它使用单独的临时偏好、项目和布局存储，不保存正常应用的令牌：

```powershell
cd apps/desktop
flutter pub get --offline
flutter run -d windows --target lib/device_preview.dart --dart-define=ODESSY_DEVICE_PREVIEW_URL=http://127.0.0.1:8876 --dart-define=ODESSY_DEVICE_PREVIEW_TOKEN=$env:ODESSY_API_TOKEN
```

## 在同一个聊天中审批

1. 只读状态应显示四台已注册设备：本机、模拟 Atlas、模拟 Nova 和真实 RaspFan。
   它不是目标下拉框；在请求中点名 RaspFan 即选择该注册设备，模糊请求会先询问。
2. 输入 **How's RaspFan?**。检查目标 `raspfan`、`device.status`、可信指纹和
   精确参数，再点 **Allow once**。聊天中应出现真实主机名和相机可用状态；状态查询不拍照。
3. **先检查相机朝向，再进行下一次审批。** 输入 **Take a photo with RaspFan**，
   检查 `device.image` 和 RaspFan 目标，再点 **Allow once**。控制器把它映射到
   `camera.capture`；聊天中应显示一张真实的 320 x 240 PNG，而非 Nova 的蓝色模拟图片。
4. 打开另一个聊天，再从 **Recent** 重开原聊天。状态和照片应仍然可见，不能重新派发任务。
   若显示 **Outcome unknown**，不要自动重试或换设备。

审批绑定会话、设备、操作、参数、连接 ID、端点和可信身份。握手前断线表示未派发；
派发后缺少确认则持久保存 `unconfirmed`。取消请求不代表远程已停止。
Pi 不能指定笔记本保存路径；Odessy 使用现有会话/任务绑定的制品库验证并保存图片。
上限为 256 KiB、1024 x 1024、非交错 8 位 PNG。

## 修改和测试

适配器是 `src/odessy/devices/raspfan.py`，硬件访问在
`src/odessy/devices/raspfan_controller.py`。接口与模型提供商无关；本预览用明确标注的
确定性路由复现流程，不代表真实模型已通过目标选择验证。
控制器 v1 使用有版本、操作 ID、截止时间、空参数和固定操作白名单的类型化 JSON。

在仓库根目录运行：

```powershell
python -m pytest tests/test_raspfan.py tests/test_simulated_devices.py tests/test_device_job_lifecycle.py tests/test_device_job_http.py tests/test_chat_device_controls.py tests/test_device_job_dec5_contract.py -q
python scripts/check_desktop_contracts.py --check
```

服务运行时，在 `apps/desktop` 运行真实原生状态/重开测试，**默认不拍照**：

```powershell
flutter test integration_test/raspfan_test.dart -d windows --no-pub --dart-define=ODESSY_DEVICE_PREVIEW_URL=http://127.0.0.1:8876 --dart-define=ODESSY_DEVICE_PREVIEW_TOKEN=$env:ODESSY_API_TOKEN --dart-define=ODESSY_DEVICE_CAPTURE_DIR=C:/temp/odessy-raspfan-status
```

仅在检查相机朝向并明确授权后，才添加
`--dart-define=ODESSY_RASPFAN_CAPTURE_APPROVED=true`，审批一次真实拍照并检查重开后的照片。
截图可能包含私人画面，请仅保存在本地。仅状态测试不能算完整拍照验收。
本次不构建安装器；模块无新依赖。后续发布仍需[安装验证](../../release-verification.md)。

[English](../../devices/raspfan.md) · [Español](../../es/devices/raspfan.md)


[Servo movement / 舵机运动 / Movimiento del servo](servo-move.md): explicit simulation and supervised hardware acceptance.

新控制器目录还需 `src/odessy/devices/` 下的 `servo_plan.py` 和 `servo_controller.py`。保留旧控制器目录；见[监督设置](servo-move.md)。
