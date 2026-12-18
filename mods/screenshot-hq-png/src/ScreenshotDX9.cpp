#include "Render/DX9/D3DX9Runtime.h"
#include "Render/DX9/DeviceOwnerDX9.h"
#include "Render/DX9/RendererDX9.h"
#include "Render/DeviceContext/DCSurface.h"
#include "Render/Primitives/UIRPData.h"

#include <windows.h>

#include <algorithm>
#include <cstdint>

namespace {
  constexpr int screenshotFormatJpg = 1;
  constexpr int screenshotFormatPng = 3;

  constexpr DWORD screenshotFilterNone = 0x00000001u;
  constexpr DWORD screenshotFilterTriangle = 0x00000004u;

  constexpr wchar_t screenshotConfigPath[] = L".\\screenshot_hq.ini";

  int ScreenshotScale() {
    return GetPrivateProfileIntW(L"screenshot", L"scale", 0, screenshotConfigPath);
  }

  DWORD ScreenshotFilter() {
    return GetPrivateProfileIntW(L"screenshot", L"smooth", 0, screenshotConfigPath) != 0 ? screenshotFilterTriangle : screenshotFilterNone;
  }

  int ScreenshotAutoScale(UINT width, UINT height) {
    int scale = 1;
    const int desktopWidth = GetSystemMetrics(SM_CXSCREEN);
    const int desktopHeight = GetSystemMetrics(SM_CYSCREEN);

    if (width != 0 && height != 0 && desktopWidth > 0 && desktopHeight > 0) {
      const int horizontal = desktopWidth / static_cast<int>(width);
      const int vertical = desktopHeight / static_cast<int>(height);
      scale = std::min(horizontal, vertical);
    }

    return std::clamp(scale, 1, 8);
  }

  IDirect3DSurface9* CreateEnlargedSurface(IDirect3DDevice9Ex* device, IDirect3DSurface9* source, int scale, DWORD filter) {
    if (scale <= 1 || source == nullptr || device == nullptr) {
      return nullptr;
    }

    D3DSURFACE_DESC description;
    if (FAILED(source->GetDesc(&description))) {
      return nullptr;
    }

    IDirect3DSurface9* enlarged = nullptr;
    if (FAILED(device->CreateOffscreenPlainSurface(
          description.Width * static_cast<UINT>(scale), description.Height * static_cast<UINT>(scale), description.Format, D3DPOOL_SYSTEMMEM,
          &enlarged, nullptr
        ))) {
      return nullptr;
    }

    if (FAILED(D3DXLoadSurfaceFromSurface(enlarged, nullptr, nullptr, source, nullptr, nullptr, filter, 0))) {
      enlarged->Release();
      return nullptr;
    }

    return enlarged;
  }

  class ScreenshotOverlay : public UIRPData {
  public:
    // INLINED
    const std::list<RenderPrimitive*>& Primitives() const {
      return this->m_primitives;
    }
  };
}

// OFFSET: 0x005680A0
// FUNCTION: fn_02236
bool CRendererDX9::SaveScreenshot(const char* filename, int format, CTexture* overlay, const tagRECT* rectangle) {
  if (overlay) {
    unsigned x = rectangle ? static_cast<unsigned>(rectangle->right) : this->device->backBufferDescription.Width;
    unsigned y = rectangle ? static_cast<unsigned>(rectangle->bottom) : this->device->backBufferDescription.Height;
    x -= overlay->Width();
    y -= overlay->Height();
    ScreenshotOverlay drawing;
    drawing.Draw(x, y, overlay, 0xFFFFFFFFu, 0, 0, false);

    if (this->device->Begin()) {
      ScopedDeviceStateDX9 restore(this->device->state);
      this->device->state.SetRenderState(D3DRS_ZENABLE, D3DZB_FALSE);
      this->device->state.SetRenderState(D3DRS_FOGENABLE, 0);
      this->device->state.SetRenderState(D3DRS_ALPHAREF, 1);
      this->device->state.SetRenderState(D3DRS_ALPHATESTENABLE, 1);
      this->device->state.SetRenderState(D3DRS_ALPHABLENDENABLE, 1);

      for (RenderPrimitive* command : drawing.Primitives()) {
        this->device->state.SetTexture(0, command->texture ? static_cast<CTextureDX9*>(command->texture)->NativeTexture() : nullptr);
        this->DrawPrimitive(command);
      }

      this->device->End();
    }
  }

  if (format == screenshotFormatJpg) {
    format = screenshotFormatPng;
  }

  IDirect3DSurface9* surface = this->device->backBuffer;
  IDirect3DSurface9* enlarged = nullptr;

  if (format == screenshotFormatPng && rectangle == nullptr) {
    const int configuredScale = ScreenshotScale();
    const int scale = configuredScale > 0 ? std::clamp(configuredScale, 1, 8) : ScreenshotAutoScale(
      this->device->backBufferDescription.Width, this->device->backBufferDescription.Height
    );

    enlarged = CreateEnlargedSurface(this->device->device, surface, scale, ScreenshotFilter());
    if (enlarged != nullptr) {
      surface = enlarged;
    }
  }

  const bool saved = SUCCEEDED(D3DXSaveSurfaceToFileA(filename, format, surface, nullptr, rectangle));

  if (enlarged != nullptr) {
    enlarged->Release();
  }

  return saved;
}
