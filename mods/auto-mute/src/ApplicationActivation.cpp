#include "Client/Application/ApplicationActivation.h"
#include "Client/Application/ApplicationWindow.h"
#include "Client/Mode/CLoginMode.h"
#include "Client/Session/Session.h"
#include "Contents/Configuration/ServiceOptions.h"
#include "Contents/Skills/AutomaticSkills.h"
#include "Contents/Sound/SoundMgr.h"
#include "UI/GameSettings/GameSettingsUI.h"

// OFFSET: 0x00E5A190
// FUNCTION: fn_24369
void SetApplicationActive(int value) {
  g_isAppActive = value;
  if (value != 0) {
    SetPriorityClass(GetCurrentProcess(), g_session.m_priorityClass);
    if (g_serviceOptions.Get(ServiceOption::ConfineCursor) != 0) {
      ClipApplicationCursor();
    }
    if (g_soundMgr != nullptr) {
      g_soundMgr->Pause(0);
    }
  } else {
    SetPriorityClass(GetCurrentProcess(), IDLE_PRIORITY_CLASS);
    ClipCursor(nullptr);
    g_session.m_automaticSkills.DisableAll();
    if (g_soundMgr != nullptr) {
      g_soundMgr->Pause(1);
    }
  }
}
