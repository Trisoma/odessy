#include "flutter_window.h"

#include <optional>
#include <dwmapi.h>
#include <flutter/standard_method_codec.h>

#include "flutter/generated_plugin_registrant.h"
#include "credential_vault.h"

FlutterWindow::FlutterWindow(const flutter::DartProject& project)
    : project_(project) {}

FlutterWindow::~FlutterWindow() {}

bool FlutterWindow::OnCreate() {
  if (!Win32Window::OnCreate()) {
    return false;
  }

  RECT frame = GetClientArea();

  // The size here must match the window dimensions to avoid unnecessary surface
  // creation / destruction in the startup path.
  flutter_controller_ = std::make_unique<flutter::FlutterViewController>(
      frame.right - frame.left, frame.bottom - frame.top, project_);
  // Ensure that basic setup of the controller was successful.
  if (!flutter_controller_->engine() || !flutter_controller_->view()) {
    return false;
  }
  RegisterPlugins(flutter_controller_->engine());
  credential_vault_ = CreateCredentialVault(flutter_controller_->engine()->messenger());
  window_theme_ = std::make_unique<flutter::MethodChannel<flutter::EncodableValue>>(
      flutter_controller_->engine()->messenger(), "odessy/window_theme",
      &flutter::StandardMethodCodec::GetInstance());
  window_theme_->SetMethodCallHandler([this](const auto& call, auto result) {
    const auto& method = call.method_name();
    const HWND hwnd = GetHandle();
    if (method == "enableCaption") {
      // Keep the native sizing frame and system menu. Flutter draws the caption.
      const LONG_PTR style = GetWindowLongPtr(hwnd, GWL_STYLE);
      SetWindowLongPtr(hwnd, GWL_STYLE, style & ~WS_CAPTION);
      SetWindowPos(hwnd, nullptr, 0, 0, 0, 0,
                   SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE |
                       SWP_FRAMECHANGED);
      result->Success(flutter::EncodableValue(true));
      return;
    }
    if (method == "minimizeCaption" || method == "maximizeCaption" ||
        method == "closeCaption" || method == "dragCaption") {
      result->Success();
      if (method == "minimizeCaption") {
        PostMessage(hwnd, WM_SYSCOMMAND, SC_MINIMIZE, 0);
      } else if (method == "maximizeCaption") {
        PostMessage(hwnd, WM_SYSCOMMAND, IsZoomed(hwnd) ? SC_RESTORE : SC_MAXIMIZE, 0);
      } else if (method == "closeCaption") {
        PostMessage(hwnd, WM_SYSCOMMAND, SC_CLOSE, 0);
      } else if (GetAsyncKeyState(VK_LBUTTON) & 0x8000) {
        POINT cursor{};
        if (GetCursorPos(&cursor)) {
          ReleaseCapture();
          PostMessage(hwnd, WM_NCLBUTTONDOWN, HTCAPTION,
                      MAKELPARAM(cursor.x, cursor.y));
        }
      }
      return;
    }
    const auto* dark = call.arguments() ? std::get_if<bool>(call.arguments()) : nullptr;
    if (call.method_name() != "setDark" || !dark) {
      result->NotImplemented();
      return;
    }
    const COLORREF caption = *dark ? RGB(20, 28, 32) : RGB(248, 245, 236);
    const COLORREF text = *dark ? RGB(243, 239, 228) : RGB(34, 44, 44);
    constexpr DWORD caption_attribute = 35;
    constexpr DWORD text_attribute = 36;
    DwmSetWindowAttribute(GetHandle(), caption_attribute, &caption, sizeof(caption));
    DwmSetWindowAttribute(GetHandle(), text_attribute, &text, sizeof(text));
    result->Success();
  });
  SetChildContent(flutter_controller_->view()->GetNativeWindow());

  flutter_controller_->engine()->SetNextFrameCallback([&]() {
    this->Show();
  });

  // Flutter can complete the first frame before the "show window" callback is
  // registered. The following call ensures a frame is pending to ensure the
  // window is shown. It is a no-op if the first frame hasn't completed yet.
  flutter_controller_->ForceRedraw();

  return true;
}

void FlutterWindow::OnDestroy() {
  if (flutter_controller_) {
    window_theme_.reset();
    credential_vault_.reset();
    flutter_controller_ = nullptr;
  }

  Win32Window::OnDestroy();
}

LRESULT
FlutterWindow::MessageHandler(HWND hwnd, UINT const message,
                              WPARAM const wparam,
                              LPARAM const lparam) noexcept {
  // Give Flutter, including plugins, an opportunity to handle window messages.
  if (flutter_controller_) {
    std::optional<LRESULT> result =
        flutter_controller_->HandleTopLevelWindowProc(hwnd, message, wparam,
                                                      lparam);
    if (result) {
      return *result;
    }
  }

  switch (message) {
    case WM_FONTCHANGE:
      flutter_controller_->engine()->ReloadSystemFonts();
      break;
  }

  return Win32Window::MessageHandler(hwnd, message, wparam, lparam);
}
