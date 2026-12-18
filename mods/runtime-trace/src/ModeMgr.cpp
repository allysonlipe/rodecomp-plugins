#include "Client/Mode/ModeMgr.h"
#include "Client/Mode/ModeMessage.h"

#include "Client/Mode/CGameMode.h"
#include "Client/Mode/CLoginMode.h"

#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <windows.h>

namespace {
void TraceLog(const char* fmt, ...) {
  FILE* f = nullptr;
  fopen_s(&f, "runtime_trace.log", "a");
  if (!f) {
    f = std::fopen("runtime_trace.log", "a");
  }
  if (!f) {
    return;
  }
  std::fprintf(f, "[%lu] ", static_cast<unsigned long>(GetTickCount()));
  va_list args;
  va_start(args, fmt);
  std::vfprintf(f, fmt, args);
  va_end(args);
  std::fprintf(f, "\n");
  std::fflush(f);
  std::fclose(f);
}
}

// STATIC: 0x013495b8
// GLOBAL: gl_24475
CModeMgr g_modeMgr = {1};

// OFFSET: 0x00AD6450
// FUNCTION: fn_17831
CGameMode* CModeMgr::GetGameMode() {
  return this->state == 1 ? static_cast<CGameMode*>(this->currentMode) : nullptr;
}

// OFFSET: 0x00AD6460
// FUNCTION: fn_17832
CLoginMode* CModeMgr::GetLoginMode() {
  return this->state == 0 ? static_cast<CLoginMode*>(this->currentMode) : nullptr;
}

// OFFSET: 0x00AD6820
// FUNCTION: fn_17846
void CModeMgr::Run(int mode, const char* name) {
  TraceLog("CModeMgr::Run enter mode=%d name=%s", mode, name ? name : "(null)");
  this->state = mode;
  this->nextState = mode;
  std::strcpy(this->modeName, name);
  std::strcpy(this->nextModeName, name);
  while (this->running && !g_modalImmediate) {
    this->state = this->nextState;
    std::strcpy(this->modeName, this->nextModeName);
    TraceLog("CModeMgr::Run loop state=%d nextState=%d modeName=%s nextModeName=%s running=%d", this->state, this->nextState, this->modeName, this->nextModeName, this->running);
    switch (this->state) {
    case MT_LOGIN:
      TraceLog("CModeMgr::Run creating CLoginMode");
      this->currentMode = new CLoginMode();
      break;
    case MT_GAME:
      TraceLog("CModeMgr::Run creating CGameMode");
      this->currentMode = new CGameMode();
      break;
    }

    TraceLog("CModeMgr::Run Initialize begin currentMode=%p modeName=%s", this->currentMode, this->modeName);
    this->currentMode->Initialize(this->modeName);
    TraceLog("CModeMgr::Run Initialize end; Run begin");
    this->currentMode->Run();
    TraceLog("CModeMgr::Run Run end; End begin");
    this->currentMode->End();
    TraceLog("CModeMgr::Run End end; delete begin");
    delete this->currentMode;
    this->currentMode = nullptr;
    TraceLog("CModeMgr::Run delete end");
  }
  TraceLog("CModeMgr::Run exit running=%d modalImmediate=%d state=%d nextState=%d", this->running, g_modalImmediate, this->state, this->nextState);
}

// OFFSET: 0x00AD66D0
// FUNCTION: fn_17835
void CMode::OnChangeState(int) {
}

// OFFSET: 0x00AD66E0
// FUNCTION: fn_17836
void CMode::End() {
}

// OFFSET: 0x00AD66F0
// FUNCTION: fn_17837
void CMode::Initialize(const char*) {
}

// OFFSET: 0x00AD6700
// FUNCTION: fn_17838
void CMode::OnUpdateEx(int) {
}

// OFFSET: 0x00AD6720
// FUNCTION: fn_17840
void CMode::Update() {
}

// OFFSET: 0x00AD6710
// FUNCTION: fn_17839
int CMode::Run() {
  return 0;
}
