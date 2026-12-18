// VideoRecorder: records what the game window shows, interface included, to H.264 or HEVC MP4 files through Media
// Foundation's sink writer (Encoder.cpp), on its own thread; each frame carries the QueryPerformanceCounter time it
// was presented, so the video plays at the game's real speed whatever its frame rate. Nothing is captured or hooked
// into the frame's work until a recording starts.
// - Codec, Quality, Encoder, MaxFps, Folder: the recording's format, read when a recording starts (Codec, Quality and
//   MaxFps can be changed in the GameControl panel, and saved from it).
// - DirectX 9: DeviceOwnerDX9::Present and ::Close (hooked, CaptureDX9.cpp): an asynchronous GPU copy of the back
//   buffer, read a few frames later. DirectX 7: DeviceOwnerDX7::Present (hooked, CaptureDX7.cpp).
// - Plugin renderers (DirectX 12, Vulkan, OpenGL: RendererCore's PluginRenderer, whose Present is not an exe
//   function): CMode::TakeScreenshot (hooked), which every mode's Update calls right after CRenderer::Present, asks
//   RendererCore_RequestReadback for the next frame, as GameControl's game_screenshot does, and reads the frame just
//   presented through CRenderer::LockBackBuffer (PluginRenderer::LockBackBuffer, the renderer's own ReadScene).
//   RendererCore offers no asynchronous readback yet, so that read waits for the frame on the GPU.
// - Hotkey: polled in the same CMode::TakeScreenshot detour, only while the game window has the focus.
// - GameControl: a panel (GameControl_GetPanelV1) and the tools game_video_start / game_video_stop, registered
//   through GameControl.dll's GameControl_RegisterTools when that plugin is loaded (no dependency).
// - ShutdownManagers (hooked): a recording still running when the game closes is finished, so the file plays.
#include "RoPlugin.h"

#include "Capture.h"
#include "Encoder.h"
#include "Selector.h"
#include "../../System/GameControl/GameControlApi.h"

#include "Client/Application/ApplicationWindow.h"
#include "Client/Application/Launcher.h"
#include "Client/Mode/CMode.h"
#include "Render/Renderer.h"

#include <cstdio>
#include <cwchar>
#include <iterator>
#include <string>

namespace recorder {
  const RoHostApi* g_host;

  namespace {
    enum class Hotkey { None, ScrollLock, CtrlShiftF9 };

    Config g_config;           // the panel's values; the folder and encoder come from plugin.toml
    Hotkey g_hotkey = Hotkey::None;
    bool g_keyHeld;
    unsigned g_lastFrame;      // CRenderer::frame at the last plugin renderer read
    bool g_readbackAsked;      // RendererCore_RequestReadback was called for the frame being drawn
    std::wstring g_lastError;  // the last failure to start, for the panel

    void (CMode::*g_takeScreenshot)();
    void (*g_shutdownManagers)();

    constexpr const char* kCodecs[] = {"H264", "HEVC"};
    constexpr const char* kQualities[] = {"Best", "High", "Compact"};
    constexpr const char* kEncoders[] = {"Auto", "Hardware", "Software"};
    constexpr const char* kHotkeys[] = {"None", "ScrollLock", "CtrlShiftF9"};

    template <std::size_t N>
    int Index(const char* const (&names)[N], const char* value) {
      for (std::size_t i = 0; i < N; ++i) {
        if (std::strcmp(names[i], value) == 0) return static_cast<int>(i);
      }
      return 0;
    }

    bool Recording() {
      return Accepting();
    }

    bool StartRecording(const Config& config = g_config) {
      if (Selecting()) {
        g_lastError = L"Confirm or cancel the area selection first";
        return false;
      }
      if (!config.area.Full() && (!g_renderer || !config.area.Fits(g_renderer->viewport.width, g_renderer->viewport.height))) {
        g_lastError = L"Choose an area inside the game window with even dimensions of at least 64 pixels";
        return false;
      }
      std::wstring error;
      g_readbackAsked = false;
      g_lastFrame = g_renderer ? g_renderer->frame : 0;
      if (!Start(config, error)) {
        g_lastError = error;
        char utf8[256] = {};
        WideCharToMultiByte(CP_UTF8, 0, error.c_str(), -1, utf8, sizeof(utf8) - 1, nullptr, nullptr);
        g_host->Log("%s: cannot record: %s", kName, utf8);
        return false;
      }
      g_lastError.clear();
      return true;
    }

    // The DirectX 9 copies still on the GPU are read first: they are the recording's last frames.
    void StopRecording() {
      if (!Recording()) return;
      FlushDX9();
      Stop();
    }

    // A plugin renderer's frame, read right after it was presented.
    void CapturePluginFrame() {
      static const auto request = [] {
        const HMODULE core = GetModuleHandleA("RendererCore.dll");
        return core ? reinterpret_cast<bool (*)()>(GetProcAddress(core, "RendererCore_RequestReadback")) : nullptr;
      }();
      if (!g_renderer || !request) return;
      const unsigned frame = g_renderer->frame;
      if (frame == g_lastFrame) return;  // nothing presented (a skipped render)
      g_lastFrame = frame;
      LARGE_INTEGER now;
      QueryPerformanceCounter(&now);
      if (g_readbackAsked && Due(now.QuadPart)) {
        // PluginRenderer::LockBackBuffer copies the retained frame into memory the renderer owns until the next
        // lock. UnlockBackBuffer would upload it back unchanged: it is left out, and the pointer dropped.
        // Its rows are the device's width (pitch / 4); the viewport has the device's size (RendererCore_Resize).
        if (g_renderer->LockBackBuffer() && g_renderer->backBuffer.pixels && g_renderer->backBuffer.bitsPerPixel == 32) {
          const unsigned pitch = static_cast<unsigned>(g_renderer->backBuffer.pitch);
          Submit(g_renderer->backBuffer.pixels, pitch, pitch / 4, static_cast<unsigned>(g_renderer->viewport.height), now.QuadPart);
        } else {
          Drop(1);
        }
        g_renderer->backBuffer.pixels = nullptr;
      }
      // The next frame stays readable after its Present (flip-discard swap chains drop the back buffer).
      g_readbackAsked = Recording() && request();
    }

    bool HotkeyDown() {
      switch (g_hotkey) {
      case Hotkey::ScrollLock:
        return (GetAsyncKeyState(VK_SCROLL) & 0x8000) != 0;
      case Hotkey::CtrlShiftF9:
        return (GetAsyncKeyState(VK_F9) & GetAsyncKeyState(VK_CONTROL) & GetAsyncKeyState(VK_SHIFT) & 0x8000) != 0;
      default:
        return false;
      }
    }

    void PollHotkey() {
      if (g_hotkey == Hotkey::None) return;
      const bool down = HotkeyDown() && GetForegroundWindow() == hWnd;
      if (down && !g_keyHeld) {
        if (Recording()) StopRecording();
        else StartRecording();
      }
      g_keyHeld = down;
    }

    // ---- GameControl tools -------------------------------------------------------------------------------------

    std::string Utf8(const std::wstring& text) {
      std::string out(text.size() * 3 + 1, '\0');
      const int length = WideCharToMultiByte(CP_UTF8, 0, text.c_str(), static_cast<int>(text.size()), out.data(),
                                             static_cast<int>(out.size()), nullptr, nullptr);
      out.resize(length > 0 ? length : 0);
      return out;
    }

    std::string JsonString(const std::string& text) {
      std::string out = "\"";
      for (const char c : text) {
        if (c == '"' || c == '\\') out += '\\', out += c;
        else if (static_cast<unsigned char>(c) < 0x20) {
          char escaped[8];
          std::snprintf(escaped, sizeof(escaped), "\\u%04x", c);
          out += escaped;
        } else out += c;
      }
      return out + "\"";
    }

    const char* InvokeTool(CGameMode&, const char* name, const char* arguments, bool* success) {
      static std::string reply;
      Status status;
      const bool areaTool = std::strcmp(name, "game_video_area") == 0;
      if (areaTool || std::strcmp(name, "game_video_start") == 0) {
        const auto args = jsoncons::ojson::parse(arguments);
        if (areaTool && args.empty()) {
          const auto& a = g_config.area;
          char result[192];
          std::snprintf(result, sizeof(result), "{\"full\":%s,\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d,\"selecting\":%s}",
                        a.Full() ? "true" : "false", a.x, a.y, a.Full() ? int(g_renderer->viewport.width) : a.width,
                        a.Full() ? int(g_renderer->viewport.height) : a.height, Selecting() ? "true" : "false");
          reply = result;
          *success = true;
          return reply.c_str();
        }
        if (Recording()) {
          Read(status);
          reply = "Already recording to " + Utf8(status.path) + ".";
          *success = false;
          return reply.c_str();
        }
        Config config = g_config;
        if (areaTool && args.size() == 1 && args.get_value_or<bool>("full", false)) {
          config.area = {};
        } else if (!args.empty()) {
          auto pixel = [&](const char* key) {
            if (!args.contains(key)) return -1;
            const auto v = args.at(key).as<std::uint64_t>();
            return v <= INT_MAX ? static_cast<int>(v) : -1;
          };
          config.area = {pixel("x"), pixel("y"), pixel("width"), pixel("height")};
          if (args.size() != 4 || !g_renderer || !config.area.Fits(g_renderer->viewport.width, g_renderer->viewport.height)) {
            *success = false;
            return "Supply x,y,width,height inside the window; dimensions must be even and at least 64.";
          }
        }
        if (areaTool) {
          CancelSelection();
          g_config.area = config.area;
          g_lastError.clear();
          *success = true;
          return "{\"applied\":true}";
        }
        if (!StartRecording(config)) {
          reply = Utf8(g_lastError) + ".";
          *success = false;
          return reply.c_str();
        }
        Read(status);
        reply = "{\"recording\":true,\"path\":" + JsonString(Utf8(status.path)) + "}";
      } else {
        const bool was = Recording();
        StopRecording();
        Read(status);
        char numbers[160];
        std::snprintf(numbers, sizeof(numbers), ",\"frames\":%u,\"dropped\":%u,\"seconds\":%.2f,\"bytes\":%llu}", status.frames,
                      status.dropped, status.seconds, status.bytes);
        reply = std::string("{\"was_recording\":") + (was ? "true" : "false") + ",\"path\":" + JsonString(Utf8(status.path)) + numbers;
      }
      *success = true;
      return reply.c_str();
    }

    const gamecontrol::ExtensionTool kTools[] = {
      {"game_video_start", "Record MP4 using the panel area, or supply all four pixel coordinates for this clip only.",
       {{"x", "integer", "Left edge from game origin", true}, {"y", "integer", "Top edge from game origin", true},
        {"width", "integer", "Even width, at least 64", true}, {"height", "integer", "Even height, at least 64", true}}, InvokeTool},
      {"game_video_area", "Read the panel crop, set all four values or reset with full:true. Persist with game_panel_set save:true.",
       {{"x", "integer", "Left edge", true}, {"y", "integer", "Top edge", true}, {"width", "integer", "Even width", true},
        {"height", "integer", "Even height", true}, {"full", "boolean", "Reset to full screen", true}}, InvokeTool},
      {"game_video_stop",
       "Stop the recording. The file is finished in the background: frames, dropped frames, seconds and bytes so far are returned.",
       {}, InvokeTool},
    };

    void RegisterTools() {
      static bool tried = false;
      if (tried) return;
      tried = true;
      const HMODULE control = GetModuleHandleA("GameControl.dll");
      using Register = bool (*)(const gamecontrol::ExtensionTool*, unsigned);
      const auto registerTools = control ? reinterpret_cast<Register>(GetProcAddress(control, "GameControl_RegisterTools")) : nullptr;
      if (registerTools && !registerTools(kTools, static_cast<unsigned>(std::size(kTools)))) {
        g_host->Log("%s: GameControl refused the recording tools", kName);
      }
    }

    struct ModeHook : CMode {
      void TakeScreenshotDetour() {
        (this->*g_takeScreenshot)();
        RegisterTools();
        PollHotkey();
        if (!g_nativePresented && (Recording() || g_readbackAsked)) CapturePluginFrame();
        g_nativePresented = false;
      }
    };

    void ShutdownManagersDetour() {
      CancelSelection();
      if (Recording()) {
        StopRecording();
        g_host->Log("%s: the game is closing, finishing the recording", kName);
      }
      Join(10000);
      g_shutdownManagers();
    }

    // ---- GameControl panel -------------------------------------------------------------------------------------

    const wchar_t* const kCodecLabels[] = {L"H.264", L"HEVC (H.265)"};
    const wchar_t* const kQualityLabels[] = {L"Best", L"High", L"Compact"};

    const wchar_t* const kTransport[] = {L"Start recording", L"Stop recording"};
    const gamecontrol::PanelControl kControls[] = {
      {L"Record", gamecontrol::ControlKind::Toggle, kTransport, 0, 1, [](CGameMode&) { return Recording() ? 1 : 0; },
       [](CGameMode&, int on) {
         if (on && !Recording()) StartRecording();
         else if (!on) StopRecording();
       }},
      {L"Select recording area", gamecontrol::ControlKind::Action, nullptr, 0, 0, nullptr, [](CGameMode&, int) {
         if (Recording() || !g_renderer) return;
         g_lastError.clear();
         SelectArea(hWnd, g_renderer->viewport.width, g_renderer->viewport.height, g_config.area);
       }},
      {L"Reset to full screen", gamecontrol::ControlKind::Action, nullptr, 0, 0, nullptr, [](CGameMode&, int) {
         if (Recording()) return;
         CancelSelection();
         g_config.area = {};
         g_lastError.clear();
       }},
      {L"Video format", gamecontrol::ControlKind::Choice, kCodecLabels, 0, 1, [](CGameMode&) { return static_cast<int>(g_config.codec); },
       [](CGameMode&, int v) { g_config.codec = static_cast<Codec>(v); }},
      {L"Quality", gamecontrol::ControlKind::Choice, kQualityLabels, 0, 2, [](CGameMode&) { return static_cast<int>(g_config.quality); },
       [](CGameMode&, int v) { g_config.quality = static_cast<Quality>(v); }},
      {L"Maximum frames per second", gamecontrol::ControlKind::Range, nullptr, 10, 144, [](CGameMode&) { return g_config.maxFps; },
       [](CGameMode&, int v) { g_config.maxFps = v; }},
    };

    void PanelStatus(CGameMode&, wchar_t* text, unsigned size) {
      Status status;
      Read(status);
      if (Selecting()) {
        swprintf_s(text, size, L"Selecting area: Enter to apply, Escape to cancel");
        return;
      }
      const wchar_t* slash = std::wcsrchr(status.path.c_str(), L'\\');
      const wchar_t* file = slash ? slash + 1 : status.path.c_str();
      const unsigned seconds = static_cast<unsigned>(status.seconds);
      const double megabytes = static_cast<double>(status.bytes) / (1024.0 * 1024.0);
      switch (status.state) {
      case State::Recording:
        swprintf_s(text, size, L"Recording %u:%02u  |  %.1f MB  |  %u dropped  |  %s%s  |  %s", seconds / 60, seconds % 60, megabytes,
                   status.dropped, status.hevc ? L"HEVC" : L"H.264", status.frames ? (status.hardware ? L" (GPU)" : L" (CPU)") : L"", file);
        break;
      case State::Saving:
        swprintf_s(text, size, L"Saving %s...", file);
        break;
      case State::Failed:
        swprintf_s(text, size, L"Recording failed: %s", status.error.c_str());
        break;
      default:
        if (!g_lastError.empty()) swprintf_s(text, size, L"Cannot record: %s", g_lastError.c_str());
        else if (!g_config.area.Full()) {
          const Area& a = g_config.area;
          swprintf_s(text, size, L"Area: %d x %d at (%d, %d)  |  %s", a.width, a.height, a.x, a.y, file);
        }
        else if (status.path.empty()) swprintf_s(text, size, L"Ready  |  Full screen");
        else swprintf_s(text, size, L"Saved %s  |  %u:%02u  |  %.1f MB  |  %u dropped%s%s", file, seconds / 60, seconds % 60,
                        megabytes, status.dropped, status.error.empty() ? L"" : L"  |  ", status.error.c_str());
        break;
      }
    }

    const gamecontrol::ExtensionPanel kPanel = {
      L"Video recorder", L"Stop recording to save the MP4 in your video folder.",
      kControls, static_cast<unsigned>(std::size(kControls)), PanelStatus};
  }
}

RO_PLUGIN_EXPORT const gamecontrol::ExtensionPanel* GameControl_GetPanelV1() {
  return &recorder::kPanel;
}

RO_PLUGIN_EXPORT const char* GameControl_PanelSettingsV1(bool saved) {
  using namespace recorder;
  static char text[192];
  if (saved) return text;
  const Area& a = g_config.area;
  char region[64] = {};
  if (!a.Full()) std::snprintf(region, sizeof(region), "%d,%d,%d,%d", a.x, a.y, a.width, a.height);
  std::snprintf(text, sizeof(text), "{\"Codec\":\"%s\",\"Quality\":\"%s\",\"MaxFps\":%d,\"Area\":\"%s\"}", kCodecs[static_cast<int>(g_config.codec)],
                kQualities[static_cast<int>(g_config.quality)], g_config.maxFps, region);
  return text;
}

RO_PLUGIN_EXPORT bool RoPlugin_Init(const RoHostApi* host) {
  using namespace recorder;
  if (host->version < 7) {
    host->Log("%s: needs RoPluginHost API 7, found %u", kName, host->version);
    return false;
  }
  g_host = host;
  g_config.codec = static_cast<Codec>(Index(kCodecs, host->SettingString(kName, "Codec")));
  g_config.quality = static_cast<Quality>(Index(kQualities, host->SettingString(kName, "Quality")));
  g_config.encoder = static_cast<EncoderChoice>(Index(kEncoders, host->SettingString(kName, "Encoder")));
  g_config.maxFps = static_cast<int>(std::clamp(host->SettingInt(kName, "MaxFps"), 10ll, 144ll));
  g_config.folder = host->SettingPath(kName, "Folder");
  const char* region = host->SettingString(kName, "Area");
  if (*region) {
    Area& a = g_config.area;
    char extra;
    if (sscanf_s(region, " %9d , %9d , %9d , %9d %c", &a.x, &a.y, &a.width, &a.height, &extra, 1u) != 4 || a.Full()) {
      host->Log("%s: invalid Area, select a region or reset to full screen before recording", kName);
      a = {-1, -1, 0, 0};  // Never silently record outside the requested area.
    }
  }
  g_hotkey = static_cast<Hotkey>(Index(kHotkeys, host->SettingString(kName, "Hotkey")));
  host->Log("%s: videos go to %s, start/stop key %s", kName, host->SettingString(kName, "Folder"), kHotkeys[static_cast<int>(g_hotkey)]);
  return InstallCaptureDX9(host) && InstallCaptureDX7(host) &&
         ro::Hook(host, &CMode::TakeScreenshot, &ModeHook::TakeScreenshotDetour, g_takeScreenshot, kName) &&
         ro::Hook(host, &ShutdownManagers, &ShutdownManagersDetour, g_shutdownManagers, kName);
}
