# Control a Pi camera and mount by voice

**English** | [简体中文](../zh-CN/devices/voice-control.md) | [Español](../es/devices/voice-control.md)

## Launch the source desktop

From this revision, follow [Getting started](../getting-started.md#launch-with-desktop-owned-startup). Use the normal desktop entry, not `device_preview.dart`. In **Settings**, configure your model, speech input/output and wake-word model. Test audio before connecting the Pi. Use existing speech assets and dependencies; this flow does not require changing your installed Odessy.

Temporary connections in **Devices** use the existing [monitor and SSH connector](../setup/ssh-computers.md). If the source service cannot find the monitor, point `ODESSY_MONITOR_BIN` at your source-compatible monitor executable before launching the desktop. Use an SSH key or agent and a verified `known_hosts` entry. Do not accept a changed key just to proceed.

## Prepare the Pi while you are beside it

The enable check reads controller readiness. It does not take a photo, start the PWM driver or move the mount. The Pi can be off until this supervised step.

Stage the three source files in the existing `$HOME/.odessy-raspfan-servo-v1/` directory. The example uses OpenSSH, the SSH user `JFan`, hostname `RaspFan` and port `22`. Run from the Windows checkout root and change `$pi` and `$port` for your device. Verify the Pi's host key independently before running this; stop if SSH refuses it. If the remote directory is missing, create it as that SSH user first. Keep the existing calibration and servo database.

```powershell
$pi = 'JFan@RaspFan'
$port = 22
scp -P $port -o StrictHostKeyChecking=yes src/odessy/devices/raspfan_controller.py "${pi}:.odessy-raspfan-servo-v1/controller.py"
scp -P $port -o StrictHostKeyChecking=yes src/odessy/devices/servo_plan.py src/odessy/devices/servo_controller.py "${pi}:.odessy-raspfan-servo-v1/"
```

On the Pi, check that `pigs pigpv` reports a version. If it cannot connect, restore the existing PWM service under supervision. Check both axes for clearance, confirm the stored direction mapping and limits, and physically establish the actual starting position before recording it. Follow [the calibration and reference steps](servo-move.md#before-live-acceptance). The reference command records position; it does not center, sense or move the mount. Reboot, manual displacement, calibration changes or unconfirmed motion require a new supervised reference.

## Ask, review and approve

1. Open **Devices → Connect a device**. Enter the SSH address and port. Set **Device name** to **Desk Camera** (or any unique name you will say), and connect. Open the new device in **Devices** and choose **Enable camera and mount**. Confirm and check **Status**, **Photo** and **Calibrated motion**. Leave **Use for agent commands** off; no shell permission is needed. If a capability is unavailable, correct the Pi setup and select **Recheck capabilities**.
2. Open a **Custom** chat. Enable wake listening. Say your configured wake phrase, wait for recording, then ask one of the requests below. Use that same wake phrase again for each request. Verify the displayed device name and action before clicking **Allow once**; speaking consent does not approve photos or motion.

   | Say after the wake phrase | Check after approval |
   | --- | --- |
   | “Turn Desk Camera left one small step.” | One left step in the calibrated camera direction, then PWM off. |
   | “Take a photo with Desk Camera.” | One photo appears in chat. Check where the camera points before approving. |
   | “Desk Camera, nod twice.” | Two tilt-only nods, return of tilt to its reference, and PWM off. |

3. If speech output is enabled, listen for the result after each action. Reopen the chat from **Recent**; the original photo and movement results should remain without repeating an action. In **Devices**, rename **Desk Camera** to **Shelf Camera**, then ask using the new name. The old name should no longer resolve. If two devices have the same alias, rename one before asking again.
4. For a rejection check, make one more request and select **Reject**. For an **Unconfirmed** job, check the device yourself; Odessy does not retry or switch devices. Select **Disable camera and mount** to revoke hardware access without granting or changing SSH shell access. Enablement and its display alias are session-only. Saved results stay in chat.

With an image-capable model selected, ask **“What’s in that photo?”** in the same Custom chat. Odessy uses the latest matching saved photo. A cloud model provider receives the photo for that request.

## Verify without a Pi

From the source checkout root with test dependencies installed:

```powershell
python -m pytest -q tests/test_voice_device_control.py
python scripts/check_desktop_contracts.py --check
```

The fixture suite runs the normal desktop wake and chat routes with simulated SSH, camera and servos. It does not prove microphone, live hardware or installer behavior.
