#pragma once

class CGameMode;
struct RoHostApi;

// Scene Inspector: a hierarchy/inspector window for the map's 3D models with gizmos drawn over the world.
namespace modeldebug {
  bool Install(const RoHostApi* host);
  // Game thread, once per frame after the world is drawn: picking, gizmos and the window's snapshot.
  void Frame(CGameMode& game);
  bool Shown();
  void Show(bool shown);
  int Boxes();  // 0 off, 1 selected, 2 nearby, 3 all
  void SetBoxes(int boxes);
  extern const wchar_t* const kBoxNames[4];
  // GameControl tool game_map_model.
  const char* Invoke(CGameMode& game, const char* name, const char* arguments, bool* success);
}
