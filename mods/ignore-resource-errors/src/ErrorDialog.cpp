#include "Client/Application/ErrorDialog.h"
#include "Render/DeviceContext/DCSurface.h"
#include "Render/RenderSystemBase.h"

#include <windows.h>

// OFFSET: 0x00AD6320
// FUNCTION: fn_17827
int ShowErrorDialog(const std::string& text, const UINT& type) {
  const UINT flags = type;
  (void)flags;
  const char* message = text.c_str();
  GetRenderSystemHolder()->PrepareErrorDialog();
  OutputDebugStringA(message);
  return 0;
}

// OFFSET: 0x00AD6360
// FUNCTION: fn_17828
int ShowErrorDialog(const char* text, UINT type) {
  (void)type;
  GetRenderSystemHolder()->PrepareErrorDialog();
  OutputDebugStringA(text);
  return 0;
}

// INLINED
int ShowErrorDialog(CRenderSystemBase* renderSystem, const char* text, UINT type) {
  (void)type;
  if (renderSystem) {
    renderSystem->PrepareErrorDialog();
  }

  OutputDebugStringA(text);
  return 0;
}

// OFFSET: 0x00AD6390
// FUNCTION: fn_17829
int ShowErrorDialog(int code) {
  char text[80];
  wsprintfA(text, "%d\n", code);
  GetRenderSystemHolder()->PrepareErrorDialog();
  OutputDebugStringA(text);
  return 0;
}
