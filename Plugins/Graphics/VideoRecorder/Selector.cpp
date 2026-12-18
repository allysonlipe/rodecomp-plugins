#include "Selector.h"
#include "Encoder.h"

#include <algorithm>
#include <cstdint>
#include <cwchar>
#include <iterator>

namespace recorder {
  namespace {
    enum Grip { Left = 1, Right = 2, Top = 4, Bottom = 8, Move = 16, Draw = 32 };
    constexpr int kGrips[] = {Left | Top, Top, Top | Right, Right, Right | Bottom, Bottom, Bottom | Left, Left};
    struct Preset { const wchar_t* name; int w, h; };
    constexpr Preset kRatios[] = {{L"Free", 0, 0}, {L"16:9", 16, 9}, {L"4:3", 4, 3}, {L"1:1", 1, 1}, {L"9:16", 9, 16}};
    constexpr Preset kSizes[] = {{L"1920 x 1080", 1920, 1080}, {L"1280 x 720", 1280, 720},
                                 {L"854 x 480", 854, 480}, {L"640 x 360", 640, 360}};
    constexpr int kBarWidth = 490, kBarHeight = 134;

    struct Selector {
      HWND game, overlay, keyboard, panel, previousFocus;
      Area* result;
      int width, height;   // viewport pixels
      int cx, cy, dpi;     // overlay client pixels
      Area box, start;
      POINT down;
      int grip, ratio;
      bool barTop, toolbarPressed;
      int field = -1;
      int digits = -1;     // -1: replace the focused field on the first keystroke
      int values[4];
      HDC dc;
      HBITMAP image;
      HFONT font;
      std::uint32_t* pixels;
    } s;

    int Px(int n) { return MulDiv(n, s.dpi, 96); }
    void Redraw() { InvalidateRect(s.overlay, nullptr, FALSE); }

    int Even(int n, int limit) { return std::clamp(n & ~1, 64, limit & ~1); }

    void Place(int x, int y) {
      s.box.x = std::clamp(x, 0, s.width - s.box.width);
      s.box.y = std::clamp(y, 0, s.height - s.box.height);
    }

    // Round only the final dimensions to video pixels. Limit the scale by both axes so a constrained drag
    // doesn't stretch the rectangle when it reaches the frame edge.
    bool Proportional(int& w, int& h, int maxW, int maxH, int rw, int rh, bool byWidth) {
      const double low = 64.0 / std::min(rw, rh);
      const double high = std::min(double(maxW & ~1) / rw, double(maxH & ~1) / rh);
      if (low > high) return false;
      const double scale = std::clamp(byWidth ? double(w) / rw : double(h) / rh, low, high);
      w = Even(int(scale * rw + 1), maxW);
      h = Even(int(scale * rh + 1), maxH);
      return true;
    }

    void Center(int w, int h) {
      const Area a = s.box;
      s.box.width = w;
      s.box.height = h;
      Place(a.x + (a.width - w) / 2, a.y + (a.height - h) / 2);
    }

    RECT Frame() {
      const Area& a = s.box;
      return {MulDiv(a.x, s.cx, s.width), MulDiv(a.y, s.cy, s.height),
              MulDiv(a.x + a.width, s.cx, s.width), MulDiv(a.y + a.height, s.cy, s.height)};
    }

    RECT Handle(const RECT& r, int grip, int radius) {
      const int x = grip & Left ? r.left : grip & Right ? r.right : (r.left + r.right) / 2;
      const int y = grip & Top ? r.top : grip & Bottom ? r.bottom : (r.top + r.bottom) / 2;
      return {x - radius, y - radius, x + radius, y + radius};
    }

    int Hit(POINT p) {
      const RECT r = Frame();
      for (int grip : kGrips) {
        const RECT handle = Handle(r, grip, Px(9));
        if (PtInRect(&handle, p)) return grip;
      }
      return PtInRect(&r, p) ? Move : Draw;
    }

    POINT Pixel(POINT p) {
      return {MulDiv(p.x, s.width, s.cx), MulDiv(p.y, s.height, s.cy)};
    }

    void Drag(POINT p, bool shift) {
      const Area& a = s.start;
      const int dx = p.x - s.down.x, dy = p.y - s.down.y;
      if (s.grip == Move) {
        Place(a.x + dx, a.y + dy);
      } else {
        // A corner anchors its opposite corner; a side anchors the midpoint of the opposite side.
        const bool draw = s.grip == Draw;
        if (draw && !dx && !dy) return;
        const int gx = draw ? (dx < 0 ? -1 : 1) : (s.grip & Right ? 1 : s.grip & Left ? -1 : 0);
        const int gy = draw ? (dy < 0 ? -1 : 1) : (s.grip & Bottom ? 1 : s.grip & Top ? -1 : 0);
        const int x = draw ? int(s.down.x) : a.x + (1 - gx) * a.width / 2;
        const int y = draw ? int(s.down.y) : a.y + (1 - gy) * a.height / 2;
        const int maxW = gx < 0 ? x : gx > 0 ? s.width - x : 2 * std::min(x, s.width - x);
        const int maxH = gy < 0 ? y : gy > 0 ? s.height - y : 2 * std::min(y, s.height - y);
        if (maxW < 64 || maxH < 64) return;
        int w = (draw ? 0 : a.width) + gx * dx;
        int h = (draw ? 0 : a.height) + gy * dy;
        if (shift || s.ratio) {
          const Preset& ratio = kRatios[s.ratio];
          const int rw = s.ratio ? ratio.w : a.width, rh = s.ratio ? ratio.h : a.height;
          const bool byWidth = gx && (!gy || std::abs(double(dx)) * rh >= std::abs(double(dy)) * rw);
          if (!Proportional(w, h, maxW, maxH, rw, rh, byWidth)) return;
        } else {
          w = Even(w, maxW);
          h = Even(h, maxH);
        }
        s.box = {x - (1 - gx) * w / 2, y - (1 - gy) * h / 2, w, h};
      }
      Redraw();
    }

    void FocusField(int field) {
      if (s.field < 0) {
        s.values[0] = s.box.x;
        s.values[1] = s.box.y;
        s.values[2] = s.box.width;
        s.values[3] = s.box.height;
      }
      s.field = field;
      s.digits = -1;
      Redraw();
    }

    bool FieldsValid() {
      return s.field < 0 || Area{s.values[0], s.values[1], s.values[2], s.values[3]}.Fits(s.width, s.height);
    }

    void EditDigit(int key) {
      int& value = s.values[s.field];
      if (key == VK_BACK || key == VK_DELETE) {
        if (s.digits < 0 || key == VK_DELETE) s.digits = 0;
        else if (s.digits) --s.digits;
        value = s.digits ? value / 10 : 0;
      } else {
        if (s.digits == 5) return;
        if (s.digits < 0) s.digits = value = 0;
        value = 10 * value + key - '0';
        ++s.digits;
      }
      if (s.ratio && s.field >= 2 && value >= 64) {
        const Preset& r = kRatios[s.ratio];
        const int other = s.field == 2 ? 3 : 2;
        s.values[other] = 2 * (s.field == 2 ? MulDiv(value, r.h, 2 * r.w) : MulDiv(value, r.w, 2 * r.h));
      }
      // Allow intermediate out-of-bounds values, e.g. entering X before reducing the width.
      if (FieldsValid()) s.box = {s.values[0], s.values[1], s.values[2], s.values[3]};
      Redraw();
    }

    void Confirm() {
      if (!FieldsValid()) return;
      *s.result = s.box;
      CancelSelection();
    }

    void Key(WPARAM key) {
      if (key == VK_ESCAPE) { CancelSelection(); return; }
      if (key == VK_RETURN) { Confirm(); return; }
      if (s.grip) return;
      if (key == VK_TAB) {
        const bool reverse = (GetKeyState(VK_SHIFT) & 0x8000) != 0;
        FocusField(s.field < 0 ? (reverse ? 3 : 0) : (s.field + (reverse ? 3 : 1)) % 4);
      } else if (key >= VK_LEFT && key <= VK_DOWN) {
        s.field = -1;
        Place(s.box.x + (key == VK_RIGHT) - (key == VK_LEFT), s.box.y + (key == VK_DOWN) - (key == VK_UP));
        Redraw();
      } else if (s.field >= 0) {
        if (key >= VK_NUMPAD0 && key <= VK_NUMPAD9) key = key - VK_NUMPAD0 + '0';
        if ((key >= '0' && key <= '9') || key == VK_BACK || key == VK_DELETE) EditDigit(int(key));
        else if (key == 'A' && (GetKeyState(VK_CONTROL) & 0x8000)) FocusField(s.field);
      }
    }

    RECT Bar() {
      const int x = (s.cx - Px(kBarWidth)) / 2;
      const int y = s.barTop ? Px(8) : s.cy - Px(kBarHeight + 8);
      return {x, y, x + Px(kBarWidth), y + Px(kBarHeight)};
    }

    void Fill(RECT rect, COLORREF color) {
      SetDCBrushColor(s.dc, color);
      FillRect(s.dc, &rect, static_cast<HBRUSH>(GetStockObject(DC_BRUSH)));
    }

    // Use the exact same rectangles for drawing and hit testing, including after DPI scaling.
    void Toolbar(const POINT* click) {
      const RECT bar = Bar();
      if (!click) Fill(bar, RGB(26, 30, 37));
      const auto item = [&](int x, int y, int w, const wchar_t* text, bool active = false, bool enabled = true, bool label = false) {
        RECT r{bar.left + Px(x), bar.top + Px(y), bar.left + Px(x + w), bar.top + Px(y + 26)};
        if (click) return enabled && PtInRect(&r, *click) != FALSE;
        if (!label) Fill(r, active ? RGB(0, 101, 159) : RGB(46, 52, 62));
        SetTextColor(s.dc, enabled ? RGB(242, 245, 249) : RGB(134, 141, 152));
        DrawTextW(s.dc, text, -1, &r, DT_SINGLELINE | DT_CENTER | DT_VCENTER | DT_NOPREFIX);
        return false;
      };
      const wchar_t* labels[] = {L"X", L"Y", L"Width", L"Height"};
      const int values[] = {s.box.x, s.box.y, s.box.width, s.box.height};
      for (int i = 0; i < 4; ++i) {
        wchar_t text[24];
        const bool selected = s.field == i;
        swprintf_s(text, L"%s  %d%s", labels[i], s.field < 0 ? values[i] : s.values[i], selected && s.digits >= 0 ? L"|" : L"");
        if (item(9 + i * 100, 8, 95, text, selected)) { FocusField(i); return; }
      }
      if (item(409, 8, 72, s.barTop ? L"Bottom" : L"Top")) { s.barTop = !s.barTop; Redraw(); return; }
      for (int i = 0; i < int(std::size(kRatios)); ++i) {
        const Preset& r = kRatios[i];
        int w = s.box.width, h = s.box.height;
        const bool fits = !i || Proportional(w, h, s.width, s.height, r.w, r.h, true);
        if (item(9 + i * 61, 39, 56, r.name, i == s.ratio, fits)) {
          s.field = -1;
          s.ratio = i;
          Center(w, h);
          Redraw();
          return;
        }
      }
      if (item(314, 39, 81, L"Apply", true, FieldsValid())) { Confirm(); return; }
      if (item(400, 39, 81, L"Cancel")) { CancelSelection(); return; }
      for (int i = 0; i < int(std::size(kSizes)); ++i) {
        const Preset& r = kSizes[i];
        if (item(9 + i * 119, 70, 114, r.name, s.box.width == r.w && s.box.height == r.h, r.w <= s.width && r.h <= s.height)) {
          s.field = -1;
          s.ratio = 0;
          Center(r.w, r.h);
          Redraw();
          return;
        }
      }
      item(0, 101, kBarWidth, !FieldsValid() ? L"Stay inside the frame. Use even dimensions of at least 64 px."
                             : s.field >= 0 ? L"Type pixels to replace   /   Tab next   /   Enter apply   /   Esc cancel"
                                            : L"Drag to move or resize   /   Shift locks ratio   /   Arrows 1 px   /   Enter or Esc",
           false, true, true);
    }

    bool Paint() {
      const RECT r = Frame();
      // Alpha zero would let clicks through the layered window to the game. Keep even the clear part hittable.
      constexpr std::uint32_t dim = 0x90000000, clear = 0x01000000;
      auto* line = s.pixels;
      std::fill_n(line, r.top * s.cx, dim);
      line += r.top * s.cx;
      for (int y = r.top; y < r.bottom; ++y, line += s.cx) {
        std::fill(line, line + r.left, dim);
        std::fill(line + r.left, line + r.right, clear);
        std::fill(line + r.right, line + s.cx, dim);
      }
      std::fill_n(line, (s.cy - r.bottom) * s.cx, dim);
      const auto strip = [](RECT rect, std::uint32_t color) {
        const int x = std::max<int>(0, rect.left), end = std::min<int>(s.cx, rect.right);
        for (int y = std::max<int>(0, rect.top); y < std::min<int>(s.cy, rect.bottom); ++y)
          std::fill(s.pixels + y * s.cx + x, s.pixels + y * s.cx + end, color);
      };
      constexpr std::uint32_t accent = 0xff39c5ff;
      const int edge = Px(2);
      strip({r.left, r.top, r.right, r.top + edge}, accent);
      strip({r.left, r.bottom - edge, r.right, r.bottom}, accent);
      strip({r.left, r.top, r.left + edge, r.bottom}, accent);
      strip({r.right - edge, r.top, r.right, r.bottom}, accent);
      for (int grip : kGrips) {
        strip(Handle(r, grip, Px(6)), 0xff11202a);
        strip(Handle(r, grip, Px(5)), accent);
      }
      Toolbar(nullptr);
      // GDI does not preserve the DIB's alpha byte. Only the toolbar uses GDI text and needs opacity restored.
      GdiFlush();
      const RECT bar = Bar();
      for (int y = bar.top; y < bar.bottom; ++y)
        for (int x = bar.left; x < bar.right; ++x) s.pixels[y * s.cx + x] |= 0xff000000;
      POINT origin{};
      SIZE size{s.cx, s.cy};
      BLENDFUNCTION blend{AC_SRC_OVER, 0, 255, AC_SRC_ALPHA};
      return UpdateLayeredWindow(s.overlay, nullptr, nullptr, &size, s.dc, &origin, 0, &blend, ULW_ALPHA) != FALSE;
    }

    void Cursor(POINT p) {
      const RECT bar = Bar();
      const int grip = s.grip ? s.grip : PtInRect(&bar, p) ? 0 : Hit(p);
      LPCTSTR cursor = IDC_ARROW;
      switch (grip) {
      case Draw: cursor = IDC_CROSS; break;
      case Move: cursor = IDC_SIZEALL; break;
      case Top: case Bottom: cursor = IDC_SIZENS; break;
      case Left: case Right: cursor = IDC_SIZEWE; break;
      case Left | Top: case Right | Bottom: cursor = IDC_SIZENWSE; break;
      case Right | Top: case Left | Bottom: cursor = IDC_SIZENESW; break;
      }
      SetCursor(LoadCursor(nullptr, cursor));
    }

    LRESULT CALLBACK Proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
      if (msg == WM_KEYDOWN) { Key(wp); return 0; }
      if (msg == WM_MOUSEWHEEL || msg == WM_MOUSEHWHEEL) return 0;
      if (hwnd != s.overlay) return DefWindowProcW(hwnd, msg, wp, lp);
      const POINT point{short(LOWORD(lp)), short(HIWORD(lp))};
      switch (msg) {
      case WM_MOUSEACTIVATE: return MA_NOACTIVATE;
      case WM_SETCURSOR: {
        POINT p;
        GetCursorPos(&p);
        ScreenToClient(hwnd, &p);
        Cursor(p);
        return TRUE;
      }
      case WM_LBUTTONDOWN: {
        SetFocus(s.keyboard);
        const RECT bar = Bar();
        if (PtInRect(&bar, point)) {
          s.toolbarPressed = true;
          s.down = point;
          SetCapture(hwnd);
          return 0;
        }
        s.field = -1;
        s.start = s.box;
        s.down = Pixel(point);
        s.grip = Hit(point);
        SetCapture(hwnd);
        Redraw();
        return 0;
      }
      case WM_MOUSEMOVE:
      case WM_LBUTTONUP:
        if (s.toolbarPressed && msg == WM_LBUTTONUP) {
          ReleaseCapture();
          if (std::abs(point.x - s.down.x) <= Px(8) && std::abs(point.y - s.down.y) <= Px(8)) Toolbar(&s.down);
        } else if (s.grip) {
          Drag(Pixel(point), (wp & MK_SHIFT) != 0);
          if (msg == WM_LBUTTONUP) ReleaseCapture();
        }
        return 0;
      case WM_CAPTURECHANGED: s.grip = 0; s.toolbarPressed = false; return 0;
      case WM_TIMER: {
        RECT rect;
        POINT origin{};
        if (!GetClientRect(s.game, &rect) || rect.right != s.cx || rect.bottom != s.cy || IsIconic(s.game)) {
          CancelSelection();
          return 0;
        }
        ClientToScreen(s.game, &origin);
        GetWindowRect(hwnd, &rect);
        if (rect.left != origin.x || rect.top != origin.y)
          SetWindowPos(hwnd, nullptr, origin.x, origin.y, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE);
        if (GetActiveWindow() == s.game && GetFocus() != s.keyboard) SetFocus(s.keyboard);
        return 0;
      }
      case WM_PAINT:
        ValidateRect(hwnd, nullptr);
        Paint();
        return 0;
      case WM_DESTROY:
        if (GetCapture() == hwnd) ReleaseCapture();
        if (GetFocus() == s.keyboard && IsWindow(s.previousFocus)) SetFocus(s.previousFocus);
        if (IsWindow(s.keyboard)) DestroyWindow(s.keyboard);
        if (IsWindow(s.panel)) ShowWindow(s.panel, SW_SHOWNOACTIVATE);
        DeleteDC(s.dc);
        DeleteObject(s.image);
        DeleteObject(s.font);
        s = {};
        return 0;
      }
      return DefWindowProcW(hwnd, msg, wp, lp);
    }

    BOOL CALLBACK FindPanel(HWND window, LPARAM) {
      if (GetWindow(window, GW_OWNER) != s.game || !IsWindowVisible(window)) return TRUE;
      wchar_t name[64];
      if (!GetClassNameW(window, name, int(std::size(name))) || std::wcscmp(name, L"RoGameControlPanel")) return TRUE;
      s.panel = window;
      return FALSE;
    }
  }

  bool Selecting() { return s.overlay != nullptr; }

  void CancelSelection() {
    if (s.overlay) DestroyWindow(s.overlay);
  }

  void SelectArea(HWND game, int width, int height, Area& area) {
    if (Selecting() || width < 64 || height < 64) return;
    RECT client;
    POINT origin{};
    if (!GetClientRect(game, &client) || !ClientToScreen(game, &origin) || IsIconic(game)) return;
    WNDCLASSW cls{};
    cls.hInstance = GetModuleHandleW(L"VideoRecorder.dll");
    cls.lpszClassName = L"RoVideoRecorderSelector";
    cls.lpfnWndProc = Proc;
    if (!RegisterClassW(&cls) && GetLastError() != ERROR_CLASS_ALREADY_EXISTS) {
      g_host->Log("%s: cannot register the area selector (%lu)", kName, GetLastError());
      return;
    }
    s.game = game;
    s.result = &area;
    s.width = width;
    s.height = height;
    s.cx = client.right;
    s.cy = client.bottom;
    HDC dc = GetDC(game);
    s.dpi = std::min({GetDeviceCaps(dc, LOGPIXELSY), 96 * s.cx / (kBarWidth + 16), 96 * s.cy / (kBarHeight + 16)});
    ReleaseDC(game, dc);
    if (s.dpi <= 0) return;
    s.box = {0, 0, width & ~1, height & ~1};
    if (area.Fits(width, height)) s.box = area;
    else {
      const int inset = MulDiv(Px(kBarHeight + 20), height, s.cy);
      Center(Even(width * 3 / 4, width), Even(height * 3 / 4, height));
      s.box.y = std::clamp(height - inset - s.box.height, 0, s.box.y);
    }

    // Activating a second top-level window deactivates the renderer. Keep the game active and give a zero-size
    // child keyboard focus instead. The ordinary game message pump dispatches both windows asynchronously.
    s.overlay = CreateWindowExW(WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW, cls.lpszClassName, L"Recording area",
                                WS_POPUP, origin.x, origin.y, s.cx, s.cy, game, nullptr, cls.hInstance, nullptr);
    if (!s.overlay) {
      g_host->Log("%s: cannot create the area selector (%lu)", kName, GetLastError());
      return;
    }
    s.previousFocus = GetFocus();
    s.keyboard = CreateWindowExW(0, cls.lpszClassName, nullptr, WS_CHILD | WS_VISIBLE, 0, 0, 0, 0, game, nullptr, cls.hInstance, nullptr);
    s.dc = CreateCompatibleDC(nullptr);
    BITMAPINFO info{};
    info.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
    info.bmiHeader.biWidth = s.cx;
    info.bmiHeader.biHeight = -s.cy;
    info.bmiHeader.biPlanes = 1;
    info.bmiHeader.biBitCount = 32;
    info.bmiHeader.biCompression = BI_RGB;
    s.image = CreateDIBSection(s.dc, &info, DIB_RGB_COLORS, reinterpret_cast<void**>(&s.pixels), nullptr, 0);
    s.font = CreateFontW(-Px(14), 0, 0, 0, FW_NORMAL, FALSE, FALSE, FALSE, DEFAULT_CHARSET, 0, 0, ANTIALIASED_QUALITY, 0, L"Segoe UI");
    if (!s.keyboard || !s.dc || !s.image || !s.font || !SetTimer(s.overlay, 1, 100, nullptr)) {
      g_host->Log("%s: cannot initialize the area selector (%lu)", kName, GetLastError());
      CancelSelection();
      return;
    }
    SelectObject(s.dc, s.image);
    SelectObject(s.dc, s.font);
    SetBkMode(s.dc, TRANSPARENT);
    EnumThreadWindows(GetCurrentThreadId(), FindPanel, 0);
    if (s.panel) ShowWindow(s.panel, SW_HIDE);
    if (!Paint()) {
      g_host->Log("%s: cannot display the area selector (%lu)", kName, GetLastError());
      CancelSelection();
      return;
    }
    ShowWindow(s.overlay, SW_SHOWNOACTIVATE);
    if (GetActiveWindow() == game) SetFocus(s.keyboard);
  }
}
