#include "AoeShapeTracker.h"
#include "Client/Session/Session.h"
#include "Client/Mode/CGameMode.h"
#include "Client/Mode/ModeMgr.h"
#include "Contents/Actors/GroundScope.h"
#include "Contents/Camera/Camera.h"
#include "Contents/Effects/Core/EffectLists.h"
#include "Contents/Ground/GroundGeometry.h"
#include "Contents/Ground/GroundRendering.h"
#include "Contents/Models/ModelActor.h"
#include "Contents/Navigation/NavigationManager.h"
#include "Contents/Sound/SoundMaker.h"
#include "Contents/World/World.h"
#include "Contents/World/WorldModelView.h"
#include "Contents/World/WorldSpatialTree.h"
#include "Render/Primitives/RenderPrimitivePool.h"
#include "Render/Primitives/RenderQueues.h"
#include "Render/Primitives/TextureQuad.h"
#include "Render/Renderer.h"
#include "Render/Textures/Texture.h"
#include "Render/Textures/TextureCache.h"
#include "Script/LuaScript.h"
#include "Utility/Math/AffineMatrix.h"

#include <cmath>
#include <cstdint>

// GLOBAL: gl_24780
int g_groundOverlayA;

// GLOBAL: gl_24781
int g_groundOverlayB;

// GLOBAL: gl_24782
int g_groundOverlaySkip;

// GLOBAL: gl_24783
int g_groundOverlayC;

namespace SkillAoeCellsConfig {
  extern bool g_enabled;
}

namespace SkillAoeCellsOverlay {
  static const std::uint32_t kAoeCellColor = 0xC00060FF;
  static const float kAoeCellInset = 0.16f;

  struct DrawContext {
    CGameMode* mode;
    const float* matrix;
  };

  void DrawInnerContour(GroundGeometry& ground, const float* matrix, int column, int row, std::uint32_t color) {
    float vertices[4][3] = {};
    if (!ground.CellRectangle(column, row, vertices[0])) {
      return;
    }

    for (int index = 0; index < 4; ++index) {
      float* vertex = vertices[index];
      if (column & 1) {
        if (vertices[1][0] > vertex[0]) {
          vertex[0] = (vertices[1][0] - vertex[0]) * 0.5f + vertex[0];
        }
      } else if (vertex[0] > vertices[0][0]) {
        vertex[0] = vertex[0] - (vertex[0] - vertices[0][0]) * 0.5f;
      }

      if (row & 1) {
        if (vertices[2][2] > vertex[2]) {
          vertex[2] = (vertices[2][2] - vertex[2]) * 0.5f + vertex[2];
        }
      } else if (vertex[2] > vertices[0][2]) {
        vertex[2] = vertex[2] - (vertex[2] - vertices[0][2]) * 0.5f;
      }
    }

    float center[3] = {};
    for (int index = 0; index < 4; ++index) {
      center[0] += vertices[index][0] * 0.25f;
      center[1] += vertices[index][1] * 0.25f;
      center[2] += vertices[index][2] * 0.25f;
    }

    const float scale = 1.0f - kAoeCellInset * 2.0f;
    for (int index = 0; index < 4; ++index) {
      for (int axis = 0; axis < 3; ++axis) {
        vertices[index][axis] = center[axis] + (vertices[index][axis] - center[axis]) * scale;
      }
    }

    CTexture& texture = *g_texMgr.Load("grid.tga", 0, false, true, false);
    RenderPrimitive* primitive = g_renderer->primitives.Acquire();
    for (int index = 0; index < 4; ++index) {
      g_renderer->viewport.Project(vertices[index], matrix, primitive->vertices[index]);
      primitive->vertices[index].z = primitive->vertices[index].z - 3.0517578e-05f;
    }

    const float scaleU = static_cast<float>(texture.ImageWidth()) / static_cast<float>(texture.TextureWidth());
    const float scaleV = static_cast<float>(texture.ImageHeight()) / static_cast<float>(texture.TextureHeight());
    for (int index = 0; index < 4; ++index) {
      primitive->vertices[index].u = scaleU * g_groundGridUV[index * 2];
      primitive->vertices[index].v = scaleV * g_groundGridUV[index * 2 + 1];
      primitive->vertices[index].diffuse = color;
    }

    primitive->sourceBlend = 5;
    primitive->destinationBlend = 6;
    primitive->texture = &texture;
    g_renderer->queues.Submit(primitive, 1, g_renderer->fog.supported != 0, g_depthStart, g_depthEnd);
  }

  void DrawCell(void* context, int column, int row) {
    DrawContext* draw = static_cast<DrawContext*>(context);
    if (!draw->mode->scene->terrain->CellAt(column, row)) {
      return;
    }
    DrawInnerContour(*draw->mode->scene->ground, draw->matrix, column, row, kAoeCellColor);
  }

  void Draw(const float* matrix) {
    if (!SkillAoeCellsConfig::g_enabled) {
      return;
    }

    CGameMode* mode = g_modeMgr.GetGameMode();
    if (!mode || !mode->scene || !mode->scene->ground || !mode->scene->terrain) {
      return;
    }
    DrawContext context;
    context.mode = mode;
    context.matrix = matrix;
    SkillAoeCells::ForEachImpact(&context, &DrawCell);

    if (mode->skillUseType == 0 || mode->skillId == 0) {
      return;
    }

    int column = 0;
    int row = 0;
    if (!mode->PickScreenTerrain(column, row)) {
      return;
    }

    int playerX = 0;
    int playerY = 0;
    mode->PlayerCell(&playerX, &playerY);

    SkillAoeCells::ForEachCell(mode->skillId, mode->skillUseLevel, column, row, playerX, playerY, &context, &DrawCell);
  }
}

namespace {
  // INLINED
  float Absolute(float value) {
    return std::fabs(value);
  }

  // INLINED
  void IncludeRectangle(const int* rectangle, int* output) {
    if (output[0] > rectangle[0]) {
      output[0] = rectangle[0];
    }

    if (output[2] < rectangle[2]) {
      output[2] = rectangle[2];
    }

    if (output[1] > rectangle[1]) {
      output[1] = rectangle[1];
    }

    if (output[3] < rectangle[3]) {
      output[3] = rectangle[3];
    }
  }
}

// OFFSET: 0x00ADB7F0
// FUNCTION: fn_17922
int WorldViewSpatial::ClassifyOriented(const OrientedBounds& bounds) const {
  bool clipped = false;

  for (int plane = 0; plane < 6; ++plane) {
    const float* normal = this->planes.normals[plane];
    const float second = Absolute(((normal[0] * bounds.axes[1][0] + normal[1] * bounds.axes[1][1]) + normal[2] * bounds.axes[1][2]) * bounds.halfSize[1]);
    const float first = Absolute(((normal[0] * bounds.axes[0][0] + normal[1] * bounds.axes[0][1]) + normal[2] * bounds.axes[0][2]) * bounds.halfSize[0]);
    const float third = Absolute(((normal[0] * bounds.axes[2][0] + normal[1] * bounds.axes[2][1]) + normal[2] * bounds.axes[2][2]) * bounds.halfSize[2]);
    const float radius = (second + first) + third;
    const float distance = ((normal[0] * bounds.center[0] + normal[1] * bounds.center[1]) + normal[2] * bounds.center[2]) + this->planes.planes[plane][3];

    if (!(distance > radius)) {
      const float negative = -radius;

      if (!(distance > negative)) {
        return 0;
      }

      clipped = true;
    }
  }

  return clipped ? 2 : 1;
}

// INLINED
int ClassifyModelView(const OrientedBounds& bounds, const ModelViewPlanes& planes) {
  bool clipped = false;

  for (unsigned plane = 0; plane < 6; ++plane) {
    const float* normal = planes.normals[plane];
    const float second = Absolute(((bounds.axes[1][0] * normal[0] + bounds.axes[1][1] * normal[1]) + bounds.axes[1][2] * normal[2]) * bounds.halfSize[1]);
    const float first = Absolute(((bounds.axes[0][0] * normal[0] + bounds.axes[0][1] * normal[1]) + bounds.axes[0][2] * normal[2]) * bounds.halfSize[0]);
    const float third = Absolute(((bounds.axes[2][0] * normal[0] + bounds.axes[2][1] * normal[1]) + bounds.axes[2][2] * normal[2]) * bounds.halfSize[2]);
    const float radius = (second + first) + third;
    const float distance =
      ((bounds.center[0] * normal[0] + bounds.center[1] * normal[1]) + bounds.center[2] * normal[2]) + planes.planes[plane][3];

    if (!(distance > radius)) {
      const float negative = -radius;

      if (!(distance > negative)) {
        return 0;
      }

      clipped = true;
    }
  }

  return clipped ? 2 : 1;
}

// INLINED
void DrawWorldModelLeaves(
  std::list<WorldSpatialTree*>& clipped, std::list<WorldSpatialTree*>& inside, const ModelViewPlanes& planes, const float* matrix, unsigned frame, int updates,
  GroundGeometry& ground, int* visibleRectangle
) {
  visibleRectangle[0] = visibleRectangle[1] = 999;
  visibleRectangle[2] = visibleRectangle[3] = 0;

  for (WorldSpatialTree* node : clipped) {
    for (C3dActor* model : node->objects) {
      if (model->renderFrame == frame) {
        continue;
      }

      const int visibility = ClassifyModelView(model->oriented, planes);

      if (updates > 0) {
        model->Update();
      }

      if (visibility == 1 || visibility == 2) {
        model->Draw(matrix, visibility == 2);
      }

      model->renderFrame = frame;
    }

    ground.DrawLit(matrix, node->groundCells, true);
    IncludeRectangle(node->groundCells, visibleRectangle);
  }

  for (WorldSpatialTree* node : inside) {
    for (C3dActor* model : node->objects) {
      if (updates > 0) {
        model->Update();
      }

      if (model->renderFrame != frame) {
        model->Draw(matrix, false);
        model->renderFrame = frame;
      }
    }

    ground.DrawLit(matrix, node->groundCells, false);
    IncludeRectangle(node->groundCells, visibleRectangle);
  }
}

// OFFSET: 0x00ADC1E0
// FUNCTION: fn_17930
void CView::Render() {
  g_worldViewDrawn = 1;

  const float* matrix = this->frame.view.values;
  this->spatial.Collect(g_renderer->viewport.horizontal, g_renderer->viewport.vertical, matrix, this->scene->spatial);

  g_visibleMinY = 999;
  g_visibleMinX = 999;
  g_visibleMaxY = 0;
  g_visibleMaxX = 0;

  for (auto node = this->spatial.clipped.begin(); node != this->spatial.clipped.end(); ++node) {
    std::vector<C3dActor*>& objects = (*node)->objects;
    for (auto it = objects.begin(); it != objects.end(); ++it) {
      C3dActor* model = *it;
      if (model->renderFrame == g_renderer->frame) {
        continue;
      }

      const int visibility = this->spatial.ClassifyOriented(model->oriented);

      if (g_updateTick > 0) {
        model->Update();
      }

      switch (visibility) {
      case 1:
        model->Draw(matrix, false);
        break;
      case 2:
        model->Draw(matrix, true);
        break;
      }

      model->renderFrame = g_renderer->frame;
    }

    (*node)->ground->DrawLit(matrix, (*node)->groundCells, true);

    if (g_visibleMinX > (*node)->groundCells[0]) {
      g_visibleMinX = (*node)->groundCells[0];
    }

    if (g_visibleMaxX < (*node)->groundCells[2]) {
      g_visibleMaxX = (*node)->groundCells[2];
    }

    if (g_visibleMinY > (*node)->groundCells[1]) {
      g_visibleMinY = (*node)->groundCells[1];
    }

    if (g_visibleMaxY < (*node)->groundCells[3]) {
      g_visibleMaxY = (*node)->groundCells[3];
    }
  }

  for (auto node = this->spatial.inside.begin(); node != this->spatial.inside.end(); ++node) {
    std::vector<C3dActor*>& objects = (*node)->objects;
    for (auto it = objects.begin(); it != objects.end(); ++it) {
      C3dActor* model = *it;
      if (g_updateTick > 0) {
        model->Update();
      }

      if (model->renderFrame != g_renderer->frame) {
        model->Draw(matrix, false);
        model->renderFrame = g_renderer->frame;
      }
    }

    (*node)->ground->DrawLit(matrix, (*node)->groundCells, false);

    if (g_visibleMinY > (*node)->groundCells[1]) {
      g_visibleMinY = (*node)->groundCells[1];
    }

    if (g_visibleMaxY < (*node)->groundCells[3]) {
      g_visibleMaxY = (*node)->groundCells[3];
    }

    if (g_visibleMinX > (*node)->groundCells[0]) {
      g_visibleMinX = (*node)->groundCells[0];
    }

    if (g_visibleMaxX < (*node)->groundCells[2]) {
      g_visibleMaxX = (*node)->groundCells[2];
    }
  }

  g_navigationManager.DrawRoute(matrix);

  if (g_groundOverlaySkip == 0) {
    this->scene->ground->DrawGrid(matrix, g_groundOverlayA, g_groundOverlayB, g_groundOverlayC);
  }

  if (g_session.homunAlive != 0 && g_session.homunEnemyX != 0 && g_session.homunEnemyY != 0) {
    this->scene->ground->DrawGrid(matrix, g_session.homunEnemyX, g_session.homunEnemyY, 0xfeff0000);
  }

  SkillAoeCellsOverlay::Draw(matrix);

  for (auto it = this->scene->objects.begin(); it != this->scene->objects.end(); ++it) {
    (*it)->Render(reinterpret_cast<std::intptr_t>(matrix));
  }

  g_effectMgr->Render();

  CRenderer* const renderer = g_renderer;
  const float x = this->camera.target[0] - this->frame.eye[0];
  const float y = this->camera.target[1] - this->frame.eye[1];
  const float z = this->camera.target[2] - this->frame.eye[2];
  renderer->viewDirectionX = x;
  renderer->viewDirectionY = y;
  renderer->viewDirectionZ = z;
  const float inverseLength = 1.0f / SquareRoot(x * x + y * y + z * z);
  renderer->viewDirectionX *= inverseLength;
  renderer->viewDirectionY *= inverseLength;
  renderer->viewDirectionZ *= inverseLength;

  this->spatial.inside.erase(this->spatial.inside.begin(), this->spatial.inside.end());
  this->spatial.clipped.erase(this->spatial.clipped.begin(), this->spatial.clipped.end());

  this->scene->ground->RenderLod(reinterpret_cast<int>(matrix));
}
