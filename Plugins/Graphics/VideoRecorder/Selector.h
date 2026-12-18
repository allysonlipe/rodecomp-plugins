#pragma once

#include <windows.h>

namespace recorder {
  struct Area;

  // Game thread. The caller keeps area alive until the overlay closes. Only confirmation writes to it.
  void SelectArea(HWND game, int width, int height, Area& area);
  bool Selecting();
  void CancelSelection();
}
