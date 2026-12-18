#include "AoeShapeTracker.h"
#include "AoeShapeTable.h"
#include "Client/Mode/CGameMode.h"
#include "Client/Mode/ModeMgr.h"
#include "Client/Session/Session.h"
#include "Contents/Actors/GroundScope.h"
#include "Script/LuaScript.h"

#include <windows.h>

#include <algorithm>
#include <cstddef>
#include <cstdint>

namespace {
struct GroundSkillRecord {
  std::int16_t id;
  std::int16_t length;
  std::uint32_t aid;
  std::uint32_t owner;
  std::int16_t x;
  std::int16_t y;
  int type;
  signed char level;
  unsigned char visible;
  unsigned char flags;
};

struct PreviewPacketCell {
  std::int16_t x;
  std::int16_t y;
  std::uint16_t delay;
};

struct PreviewPacket {
  std::int16_t id;
  std::int16_t length;
  std::uint32_t castId;
  std::uint32_t owner;
  std::int16_t skillId;
  std::uint16_t range;
  unsigned char level;
  unsigned char count;
  std::int16_t centerX;
  std::int16_t centerY;
  PreviewPacketCell cells[1];
};

static_assert(offsetof(PreviewPacket, cells) == 22);
static_assert(sizeof(PreviewPacket) == 28);
static_assert(sizeof(PreviewPacketCell) == 6);

struct CapturedCell {
  std::uint32_t owner;
  int skillId;
  int skillLevel;
  std::int16_t column;
  std::int16_t row;
  std::uint32_t tick;
};

const int kMaxCapturedCells = 512;
const std::uint32_t kCaptureLifetime = 15000;
CapturedCell g_capturedCells[kMaxCapturedCells];
int g_capturedCount = 0;
int g_capturedSkill = -1;
int g_capturedLevel = -1;

const int kMaxPreviews = 8;
const int kMaxPreviewCells = 255;
const std::uint32_t kImpactLead = 1200;
const std::uint32_t kImpactLifetime = 1500;
int g_previewSlot = 0;
int g_lastSkillId = -1;
int g_lastSkillLevel = -1;

struct PreviewGroup {
  std::uint32_t castId;
  std::uint32_t owner;
  int skillId;
  int skillLevel;
  int range;
  std::int16_t centerX;
  std::int16_t centerY;
  int count;
  int maxDelay;
  std::uint32_t tick;
  std::int16_t x[kMaxPreviewCells];
  std::int16_t y[kMaxPreviewCells];
  std::uint16_t delay[kMaxPreviewCells];
};

PreviewGroup g_previews[kMaxPreviews];

int Sign(int value) {
  if (value > 0) {
    return 1;
  }
  if (value < 0) {
    return -1;
  }
  return 0;
}

const SkillAoeCellsShape::Entry* FindEntry(int skillId, int skillLevel) {
  int first = 0;
  int last = SkillAoeCellsShape::kEntryCount - 1;
  while (first <= last) {
    const int middle = (first + last) / 2;
    const SkillAoeCellsShape::Entry& entry = SkillAoeCellsShape::kEntries[middle];
    if (entry.id < skillId) {
      first = middle + 1;
    } else if (entry.id > skillId) {
      last = middle - 1;
    } else {
      int lower = middle;
      int upper = middle;
      while (lower > 0 && SkillAoeCellsShape::kEntries[lower - 1].id == skillId) {
        --lower;
      }
      while (upper + 1 < SkillAoeCellsShape::kEntryCount && SkillAoeCellsShape::kEntries[upper + 1].id == skillId) {
        ++upper;
      }
      const SkillAoeCellsShape::Entry* fallback = nullptr;
      for (int index = lower; index <= upper; ++index) {
        const SkillAoeCellsShape::Entry& candidate = SkillAoeCellsShape::kEntries[index];
        if (candidate.id != skillId) {
          break;
        }
        if (skillLevel < candidate.minLevel || skillLevel > candidate.maxLevel) {
          continue;
        }
        if (candidate.shape >= SkillAoeCellsShape::kLayout) {
          return &candidate;
        }
        if (!fallback) {
          fallback = &candidate;
        }
      }
      return fallback;
    }
  }
  return nullptr;
}

int Direction(int playerX, int playerY, int targetX, int targetY) {
  const int dx = targetX - playerX;
  const int dy = targetY - playerY;
  if (dx == 0 && dy == 0) {
    return 6;
  }
  if (dx >= 0 && dy >= 0) {
    if (dx >= dy * 3) {
      return 6;
    }
    if (dx * 3 < dy) {
      return 0;
    }
    return 7;
  }
  if (dx >= 0 && dy <= 0) {
    if (dx >= -dy * 3) {
      return 6;
    }
    if (dx * 3 < -dy) {
      return 4;
    }
    return 5;
  }
  if (dx <= 0 && dy <= 0) {
    if (dx * 3 >= dy) {
      return 4;
    }
    if (dx < dy * 3) {
      return 2;
    }
    return 3;
  }
  if (-dx * 3 <= dy) {
    return 0;
  }
  if (-dx > dy * 3) {
    return 2;
  }
  return 1;
}

int FallbackRadius(int skillId, int skillLevel) {
  static CGroundScope scope;
  const int side = scope.SkillScopeType(skillId) + 2;
  if (side > 1) {
    const int radius = (side - 1) / 2;
    return radius > 14 ? 14 : radius;
  }
  if (g_session.m_hotkeyScript) {
    int width = 0;
    int height = 0;
    if (g_session.m_hotkeyScript->Call("GetSkillScale", "dd>dd", skillId, skillLevel, &width, &height) &&
        width > 0 && height > 0) {
      const int radius = (std::max(width, height) - 1) / 2;
      return radius > 14 ? 14 : radius;
    }
  }
  return 0;
}

void EmitSquare(int centerX, int centerY, int radius, void* context, SkillAoeCells::CellEmitter emit) {
  for (int row = -radius; row <= radius; ++row) {
    for (int column = -radius; column <= radius; ++column) {
      emit(context, centerX + column, centerY + row);
    }
  }
}

void EmitDiamond(int centerX, int centerY, int radius, void* context, SkillAoeCells::CellEmitter emit) {
  for (int row = -radius; row <= radius; ++row) {
    const int remaining = radius - (row < 0 ? -row : row);
    for (int column = -remaining; column <= remaining; ++column) {
      emit(context, centerX + column, centerY + row);
    }
  }
}

void EmitBand(int centerX, int centerY, int playerX, int playerY, int radius, int length, void* context, SkillAoeCells::CellEmitter emit) {
  const int dx = centerX - playerX;
  const int dy = centerY - playerY;
  if (dx == 0 && dy == 0) {
    emit(context, centerX, centerY);
    return;
  }
  const int stepX = Sign(dx);
  const int stepY = Sign(dy);
  int steps = std::max(dx < 0 ? -dx : dx, dy < 0 ? -dy : dy);
  if (length > 0 && steps > length) {
    steps = length;
  }
  if (steps == 0) {
    EmitSquare(centerX, centerY, radius, context, emit);
    return;
  }
  for (int step = 0; step <= steps; ++step) {
    const int stepRadius = radius * step / steps;
    const int x = playerX + stepX * step;
    const int y = playerY + stepY * step;
    EmitSquare(x, y, stepRadius, context, emit);
  }
}

void EmitLayout(int layoutId, int centerX, int centerY, void* context, SkillAoeCells::CellEmitter emit) {
  if (layoutId < 0 || layoutId >= SkillAoeCellsShape::kLayoutCount) {
    return;
  }
  const SkillAoeCellsShape::Layout& layout = SkillAoeCellsShape::kLayouts[layoutId];
  for (int index = 0; index < layout.count; ++index) {
    const SkillAoeCellsShape::Offset& offset = SkillAoeCellsShape::kOffsets[layout.start + index];
    emit(context, centerX + offset.dx, centerY + offset.dy);
  }
}
}

namespace SkillAoeCells {
void CaptureGroundSkillAt(std::uint32_t owner, std::int16_t x, std::int16_t y, int level) {
  CGameMode* mode = g_modeMgr.GetGameMode();
  if (!mode || owner != g_session.m_aid || mode->skillId <= 0) {
    return;
  }
  if (level <= 0) {
    level = mode->skillUseLevel;
  }
  if (g_capturedSkill != mode->skillId || g_capturedLevel != level) {
    g_capturedCount = 0;
    g_capturedSkill = mode->skillId;
    g_capturedLevel = level;
  }
  if (g_capturedCount >= kMaxCapturedCells) {
    return;
  }
  CapturedCell& cell = g_capturedCells[g_capturedCount++];
  cell.owner = owner;
  cell.skillId = mode->skillId;
  cell.skillLevel = level;
  cell.column = x;
  cell.row = y;
  cell.tick = GetTickCount();
}

void CaptureGroundSkill(const unsigned char* record) {
  const GroundSkillRecord& packet = *reinterpret_cast<const GroundSkillRecord*>(record);
  CaptureGroundSkillAt(packet.owner, packet.x, packet.y, packet.level);
}

void CapturePreviewPacket(const unsigned char* record) {
  const PreviewPacket& packet = *reinterpret_cast<const PreviewPacket*>(record);
  if (packet.length < static_cast<std::int16_t>(sizeof(PreviewPacket))) {
    return;
  }
  if (packet.count == 0 || packet.count > kMaxPreviewCells) {
    return;
  }
  const int expected = static_cast<int>(offsetof(PreviewPacket, cells)) + packet.count * static_cast<int>(sizeof(PreviewPacketCell));
  if (packet.length < expected) {
    return;
  }
  if (packet.skillId <= 0) {
    return;
  }
  if (packet.owner != g_session.m_aid) {
    return;
  }

  int slot = -1;
  for (int index = 0; index < kMaxPreviews; ++index) {
    const PreviewGroup& group = g_previews[index];
    if (group.castId == packet.castId && group.owner == packet.owner && group.skillId == packet.skillId) {
      slot = index;
      break;
    }
  }
  if (slot < 0) {
    slot = g_previewSlot % kMaxPreviews;
    ++g_previewSlot;
  }

  PreviewGroup& group = g_previews[slot];
  group.castId = packet.castId;
  group.owner = packet.owner;
  group.skillId = packet.skillId;
  group.skillLevel = packet.level;
  group.range = packet.range;
  group.centerX = packet.centerX;
  group.centerY = packet.centerY;
  group.count = packet.count;
  group.maxDelay = 0;
  group.tick = GetTickCount();
  for (int index = 0; index < packet.count; ++index) {
    group.x[index] = packet.cells[index].x;
    group.y[index] = packet.cells[index].y;
    group.delay[index] = packet.cells[index].delay;
    if (static_cast<int>(group.delay[index]) > group.maxDelay) {
      group.maxDelay = group.delay[index];
    }
  }
}

void ForEachImpact(void* context, CellEmitter emit) {
  const std::uint32_t now = GetTickCount();
  for (int index = 0; index < kMaxPreviews; ++index) {
    const PreviewGroup& group = g_previews[index];
    if (group.count <= 0 || group.tick == 0) {
      continue;
    }
    const std::int32_t elapsed = static_cast<std::int32_t>(now - group.tick);
    if (elapsed < 0 || elapsed > group.maxDelay + static_cast<int>(kImpactLifetime)) {
      continue;
    }
    for (int cell = 0; cell < group.count; ++cell) {
      const std::int32_t cellElapsed = elapsed - (static_cast<std::int32_t>(group.delay[cell]) - static_cast<std::int32_t>(kImpactLead));
      if (cellElapsed < 0 || cellElapsed > static_cast<std::int32_t>(kImpactLead) + static_cast<std::int32_t>(kImpactLifetime)) {
        continue;
      }
      EmitSquare(group.x[cell], group.y[cell], group.range, context, emit);
    }
  }
}

void ForEachCell(int skillId, int skillLevel, int centerX, int centerY, int playerX, int playerY, void* context, CellEmitter emit) {
  if (g_lastSkillId != skillId || g_lastSkillLevel != skillLevel) {
    g_lastSkillId = skillId;
    g_lastSkillLevel = skillLevel;
    g_capturedCount = 0;
  }

  const std::uint32_t now = GetTickCount();
  int captured = 0;
  for (int index = 0; index < g_capturedCount; ++index) {
    const CapturedCell& cell = g_capturedCells[index];
    if (cell.skillId != skillId || cell.skillLevel != skillLevel) {
      continue;
    }
    if (static_cast<std::int32_t>(now - cell.tick) < 0 || now - cell.tick > kCaptureLifetime) {
      continue;
    }
    emit(context, cell.column, cell.row);
    ++captured;
  }
  if (captured > 0) {
    return;
  }

  const SkillAoeCellsShape::Entry* entry = FindEntry(skillId, skillLevel);
  if (!entry) {
    EmitSquare(centerX, centerY, FallbackRadius(skillId, skillLevel), context, emit);
    return;
  }
  int level = skillLevel;
  if (level < 0) {
    level = 0;
  } else if (level > 15) {
    level = 15;
  }
  if (entry->shape == SkillAoeCellsShape::kLayout) {
    EmitLayout(entry->layout, centerX, centerY, context, emit);
  } else if (entry->shape == SkillAoeCellsShape::kDirectional) {
    EmitLayout(entry->layout + Direction(playerX, playerY, centerX, centerY), centerX, centerY, context, emit);
  } else if (entry->shape == SkillAoeCellsShape::kDiamond) {
    EmitDiamond(centerX, centerY, entry->radius[level], context, emit);
  } else if (entry->shape == SkillAoeCellsShape::kBand) {
    EmitBand(centerX, centerY, playerX, playerY, entry->radius[level], entry->length, context, emit);
  } else {
    EmitSquare(centerX, centerY, entry->radius[level], context, emit);
  }
}
}
