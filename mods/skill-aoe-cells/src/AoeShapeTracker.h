#ifndef MODS_SKILL_AOE_CELLS_AOE_SHAPE_TRACKER_H
#define MODS_SKILL_AOE_CELLS_AOE_SHAPE_TRACKER_H

#include <cstdint>

namespace SkillAoeCells {
typedef void (*CellEmitter)(void* context, int column, int row);

constexpr int ID_ZC_SKILL_AOE_PREVIEW = 0x0B81;

void CaptureGroundSkill(const unsigned char* record);
void CaptureGroundSkillAt(std::uint32_t owner, std::int16_t x, std::int16_t y, int level);
void CapturePreviewPacket(const unsigned char* record);
void ForEachCell(int skillId, int skillLevel, int centerX, int centerY, int playerX, int playerY, void* context, CellEmitter emit);
void ForEachImpact(void* context, CellEmitter emit);
}

#endif
