// The game side of the grass: once per frame the renderer draws (RenderLayer's publish callback, on the game's thread,
// after the game queued the frame) it reads the camera, the map, the water and the steps, and hands them to the render
// side in one of two slots by the publish index's parity. The stage callback (RenderLayerStage_Opaque: the map's models
// and ground drawn, no sprites yet) reads only the slot of the frame it draws.
// World: the chunks of green ground within the Distance setting of the camera are built (a few a frame, the nearest
// first) and kept until the camera leaves them well behind; each frame lists those in the view's frustum, the
// farthest first, each with the blades its nearest point's distance keeps. Screen: the ground cells about the camera
// (for the passes' "own ground" test), and whether any green chunk is in view at all (none: no passes).
#include "Grass.h"

#include "FoliageApi.h"
#include "RenderLayerApi.h"

#include "RoPlugin.h"

#include "Client/Mode/CGameMode.h"
#include "Client/Mode/ModeMgr.h"
#include "Contents/Actors/GameActor.h"
#include "Contents/Actors/Pc.h"
#include "Contents/Camera/Camera.h"
#include "Contents/Ground/GroundGeometry.h"
#include "Contents/World/World.h"
#include "Render/Projection/RenderProjection.h"
#include "Render/Renderer.h"

#include <algorithm>
#include <cmath>
#include <deque>
#include <iterator>
#include <unordered_map>
#include <vector>

namespace grass {
  namespace {
    // Footprints: the characters' feet followed from frame to frame; one that has gone far enough since its last step
    // leaves another, left and right by turns, a little aside of its way.
    struct Step {
      float x, z, born;
    };

    // A foot: the actor it belongs to (its walker's key - an actor's address while it lives) and where it stands.
    struct Foot {
      const void* who;
      vector3d at;
    };

    class Tracker {
    public:
      static constexpr size_t kMax = 64;       // the newest kept
      static constexpr float kStride = 4.5f;   // world units between steps

      void Update(const std::vector<Foot>& feet, float time, float life) {
        for (const Foot& foot : feet) {
          const vector3d& f = foot.at;
          // Its walker by the actor it is, no search (100 monsters in one spot cost 100 lookups, not 100 x 100).
          // An address taken again by a new actor finds the old one's walker far off: a warp, no trail.
          auto [it, fresh] = walkers_.try_emplace(foot.who, Walker{f.x, f.z, time, false});
          Walker& w = it->second;
          w.seen = time;
          if (fresh) continue;
          const float dx = f.x - w.lastX, dz = f.z - w.lastZ, d2 = dx * dx + dz * dz;
          if (d2 < kStride * kStride) continue;  // most frames: not a stride yet, no square root
          if (d2 > kStride * kStride * 36.0f) {  // a warp, a jump of the camera: no trail across
            w.lastX = f.x;
            w.lastZ = f.z;
            continue;
          }
          const float side = (w.left ? -0.9f : 0.9f) / std::sqrt(d2);
          steps_.push_back({f.x - dz * side, f.z + dx * side, time});
          ++revision_;
          w.left = !w.left;
          w.lastX = f.x;
          w.lastZ = f.z;
        }
        for (auto it = walkers_.begin(); it != walkers_.end();)
          it = time - it->second.seen > 1.0f ? walkers_.erase(it) : std::next(it);
        while (!steps_.empty() && (time - steps_.front().born > life || steps_.size() > kMax)) {
          steps_.pop_front();
          ++revision_;
        }
      }
      const std::deque<Step>& Steps() const { return steps_; }
      // Changes whenever a step is added or dropped.
      unsigned Revision() const { return revision_; }
      void Clear() {
        walkers_.clear();
        if (!steps_.empty()) ++revision_;
        steps_.clear();
      }

    private:
      struct Walker {
        float lastX, lastZ, seen;  // its last step; when it was last seen
        bool left;
      };
      std::unordered_map<const void*, Walker> walkers_;
      std::deque<Step> steps_;
      unsigned revision_ = 0;
    };

    float AgeOf(const Step& s, float now, float life) {
      return life > 0.0f ? std::clamp((now - s.born) / life, 0.0f, 1.0f) : 1.0f;
    }

    std::uint8_t Byte(float v) {  // -1..1 as 128 + round(v * 127), away from zero
      const float s = std::clamp(v, -1.0f, 1.0f) * 127.0f;
      return static_cast<std::uint8_t>(128 + static_cast<int>(s < 0.0f ? s - 0.5f : s + 0.5f));
    }

    // The steps' hold over the grid around them: how far each spot's blades are pushed aside (x, z) and the share of
    // their height left. A step pushes within sqrt(12) units.
    void BuildTrample(const std::deque<Step>& steps, float now, float life, TrampleGrid& out, std::vector<float>& sums) {
      constexpr float kReach = 3.4641016f;
      constexpr int n = TrampleGrid::kSide;
      out.texels.reset();
      float x0 = 0, z0 = 0, x1 = 0, z1 = 0;
      bool any = false;
      for (const Step& s : steps) {
        if (AgeOf(s, now, life) >= 1.0f) continue;
        x0 = any ? std::min(x0, s.x) : s.x;
        x1 = any ? std::max(x1, s.x) : s.x;
        z0 = any ? std::min(z0, s.z) : s.z;
        z1 = any ? std::max(z1, s.z) : s.z;
        any = true;
      }
      if (!any) return;
      const float span = std::max(x1 - x0, z1 - z0) + 2.0f * kReach;
      out.cell = std::max(0.5f, span / static_cast<float>(n - 4));
      out.originX = 0.5f * (x0 + x1) - 0.5f * n * out.cell;
      out.originZ = 0.5f * (z0 + z1) - 0.5f * n * out.cell;
      sums.assign(static_cast<size_t>(n) * n * 3, 0.0f);
      for (size_t i = 2; i < sums.size(); i += 3) sums[i] = 1.0f;
      const float reach = kReach + out.cell;
      for (const Step& s : steps) {
        const float age = AgeOf(s, now, life);
        if (age >= 1.0f) continue;
        const int ix0 = std::max(0, static_cast<int>(std::floor((s.x - reach - out.originX) / out.cell)));
        const int ix1 = std::min(n - 1, static_cast<int>(std::ceil((s.x + reach - out.originX) / out.cell)));
        const int iz0 = std::max(0, static_cast<int>(std::floor((s.z - reach - out.originZ) / out.cell)));
        const int iz1 = std::min(n - 1, static_cast<int>(std::ceil((s.z + reach - out.originZ) / out.cell)));
        for (int iz = iz0; iz <= iz1; ++iz)
          for (int ix = ix0; ix <= ix1; ++ix) {
            float* t = &sums[(static_cast<size_t>(iz) * n + ix) * 3];
            const float dx = out.originX + (ix + 0.5f) * out.cell - s.x, dz = out.originZ + (iz + 0.5f) * out.cell - s.z;
            const float dd = dx * dx + dz * dz;
            if (dd < 12.0f && dd > 1e-4f) {
              const float k = (1.0f - age) * (1.0f - dd / 12.0f) / std::sqrt(dd);
              t[0] += dx * k;
              t[1] += dz * k;
            }
            t[2] *= 1.0f + (std::clamp(dd / 9.0f, 0.0f, 1.0f) - 1.0f) * (1.0f - age);
          }
      }
      auto texels = std::make_shared<std::vector<std::uint8_t>>(static_cast<size_t>(n) * n * 4);
      for (size_t i = 0, j = 0; i < sums.size(); i += 3, j += 4) {
        (*texels)[j] = Byte(0.5f * sums[i]);
        (*texels)[j + 1] = Byte(0.5f * sums[i + 1]);
        (*texels)[j + 2] = Byte(sums[i + 2]);
        (*texels)[j + 3] = 128;
      }
      out.texels = std::move(texels);
    }

    // Dew on the grass, 0-1: at dawn and in the morning, gone by noon.
    float Ramp(float x, float a, float b) {
      const float t = std::clamp((x - a) / (b - a), 0.0f, 1.0f);
      return t * t * (3.0f - 2.0f * t);
    }
    float Dew(int minute) {
      const float h = minute / 60.0f;
      return Ramp(h, 5.0f, 6.5f) * (1.0f - Ramp(h, 9.0f, 12.0f));
    }
    // The hour the dew follows: DayNightCycle's sky when it sets a time of day, so there is no dew at the sky's night;
    // otherwise the computer's clock.
    int DewMinute() {
      using SkyMinute = int (*)();
      static const SkyMinute sky = [] {
        const HMODULE day = GetModuleHandleA("DayNightCycle.dll");
        return day ? reinterpret_cast<SkyMinute>(GetProcAddress(day, "DayNightCycle_Minute")) : nullptr;
      }();
      const int minute = sky ? sky() : -1;
      return minute >= 0 ? minute : Foliage_LocalMinute();
    }

    constexpr int kMostCells = 256;

    struct Building {
      Tracker tracker;
      std::vector<Foot> feet;
      std::vector<float> sums;
      const GroundGeometry* ground = nullptr;
      int cellsColumn = 0, cellsRow = 0;  // the grid's first cell
      std::shared_ptr<CellGrid> cells;
      unsigned revision = 0;
      const GroundGeometry* waterGround = nullptr;
      float waterTop = 1e9f;
      TrampleGrid lastTrample;   // the steps' grid last built, and its revision
      unsigned trampleSteps = 0;  // the tracker's revision it was built from
      float trampleBuilt = 0.0f;  // and when
    } g_building;
    constexpr float kFadeSteps = 64.0f;

    // The highest the map's water comes (its level less its waves; up is -y), when some ground lies under it (the
    // game draws a water cell only there); none: far below.
    float WaterTop(const GroundGeometry& ground) {
      float top = 1e9f;
      for (const GroundWater& water : ground.waterSurfaces) top = std::min(top, water.parameters.level - std::fabs(water.parameters.height));
      if (top >= 1e9f) return top;
      for (const GroundCell& cell : ground.cells) {
        if (!cell.top) continue;
        for (const GroundVertex& v : cell.top->vertices)
          if (v.position[1] > top) return top;
      }
      return 1e9f;
    }

    GrassFrame g_published[2];

    // Each cell's lowest and highest y of its own top (the cliffs' walls left out), 256 cells a side about the camera.
    void BuildCells(const GroundGeometry& ground, int column, int row) {
      auto grid = std::make_shared<CellGrid>();
      const int w = std::min(ground.width, kMostCells), h = std::min(ground.height, kMostCells);
      const int c0 = std::clamp(column - w / 2, 0, ground.width - w), r0 = std::clamp(row - h / 2, 0, ground.height - h);
      grid->side = ground.cellSize;
      grid->width = w;
      grid->height = h;
      grid->originX = static_cast<float>(c0 - ground.width / 2) * ground.cellSize;
      grid->originZ = static_cast<float>(r0 - ground.height / 2) * ground.cellSize;
      grid->span.assign(static_cast<size_t>(w) * h * 2, 0.0f);
      for (int r = 0; r < h; ++r)
        for (int c = 0; c < w; ++c) {
          const GroundCell& cell = ground.cells[static_cast<size_t>(r0 + r) * ground.width + c0 + c];
          float* s = &grid->span[(static_cast<size_t>(r) * w + c) * 2];
          if (!cell.top) {
            s[0] = 1e30f;
            s[1] = -1e30f;
            continue;
          }
          s[0] = s[1] = cell.top->vertices[0].position[1];
          for (const GroundVertex& v : cell.top->vertices) {
            s[0] = std::min(s[0], v.position[1]);
            s[1] = std::max(s[1], v.position[1]);
          }
        }
      grid->revision = ++g_building.revision;
      g_building.cellsColumn = c0;
      g_building.cellsRow = r0;
      g_building.cells = std::move(grid);
    }

    // The view -> world affine of the game's world -> view matrix (row vectors: view = p B + t).
    bool Invert(const float* m, float* out) {
      const double b[3][3] = {{m[0], m[1], m[2]}, {m[3], m[4], m[5]}, {m[6], m[7], m[8]}};
      const double det = b[0][0] * (b[1][1] * b[2][2] - b[1][2] * b[2][1]) - b[0][1] * (b[1][0] * b[2][2] - b[1][2] * b[2][0]) +
                         b[0][2] * (b[1][0] * b[2][1] - b[1][1] * b[2][0]);
      if (!(std::fabs(det) > 1e-12)) return false;
      double n[3][3];
      for (int i = 0; i < 3; ++i)
        for (int j = 0; j < 3; ++j) {
          const int r0 = (j + 1) % 3, r1 = (j + 2) % 3, c0 = (i + 1) % 3, c1 = (i + 2) % 3;
          n[i][j] = (b[r0][c0] * b[r1][c1] - b[r0][c1] * b[r1][c0]) / det;
        }
      for (int i = 0; i < 3; ++i)
        for (int j = 0; j < 3; ++j) out[3 * i + j] = static_cast<float>(n[i][j]);
      for (int j = 0; j < 3; ++j) out[9 + j] = static_cast<float>(-(m[9] * n[0][j] + m[10] * n[1][j] + m[11] * n[2][j]));
      return true;
    }

    // The steps' life: the footprints' (dust 0.9 s, snow 25 s, sand 14 s).
    float StepLife(const FoliagePlace& place) {
      return place.snow ? 25.0f : place.sand ? 14.0f : 0.9f;
    }

    // World: the chunks kept, by column + row * across.
    struct Residency {
      const GroundGeometry* ground = nullptr;
      const GroundCell* cells = nullptr;
      float waterTop = 0.0f;
      std::unordered_map<int, std::shared_ptr<const GrassChunk>> chunks;  // null: built, no blades
      std::shared_ptr<const std::vector<std::shared_ptr<const GrassChunk>>> list;
      unsigned revision = 0;
      std::uint64_t serial = 0;
      bool changed = true;
      std::vector<std::pair<float, int>> wanted;
      std::vector<std::pair<float, ChunkDraw>> draws;
    } g_residency;
    bool g_rebuild;

    constexpr int kBuildsPerFrame = 4;

    // The chunk box's view depth range and whether it can be on screen (a frustum test in the game's projection).
    bool InView(const GrassFrame& f, const float box[6], float& nearest, float& farthest) {
      const float* m = f.fromWorld;
      bool left = true, right = true, above = true, below = true, behind = true;
      nearest = 1e30f;
      farthest = 0.0f;
      const float margin = 0.1f * f.gameWidth;
      for (int i = 0; i < 8; ++i) {
        const float x = box[i & 1 ? 3 : 0], y = box[i & 2 ? 4 : 1], z = box[i & 4 ? 5 : 2];
        const float vx = x * m[0] + y * m[3] + z * m[6] + m[9];
        const float vy = x * m[1] + y * m[4] + z * m[7] + m[10];
        const float vz = x * m[2] + y * m[5] + z * m[8] + m[11];
        nearest = std::min(nearest, vz);
        farthest = std::max(farthest, vz);
        if (vz < f.nearZ) {  // behind the near plane: its side is unknown
          left = right = above = below = false;
          continue;
        }
        behind = false;
        const float px = f.cx + f.f0 * vx / vz, py = f.cy + f.f1 * vy / vz;
        left &= px < -margin;
        right &= px > f.gameWidth + margin;
        above &= py < -margin;
        below &= py > f.gameHeight + margin;
      }
      nearest = std::max(nearest, f.nearZ);
      return !(behind || left || right || above || below);
    }

    // Outside a grassy map: let go of the chunks and the map (a later map may reuse its memory).
    void ForgetResidency() {
      if (!g_residency.ground && !g_residency.list) return;
      g_residency.chunks.clear();
      g_residency.list.reset();
      g_residency.ground = nullptr;
      g_residency.cells = nullptr;
      g_residency.changed = true;
      GrassMapUse(nullptr, 0.0f);
    }

    // Keeps the chunks about the camera, then lists those in view.
    void PublishWorld(GrassFrame& out, const GroundGeometry& ground, const vector3d& target, float flowers) {
      Residency& r = g_residency;
      if (r.ground != &ground || r.cells != ground.cells.data() || r.waterTop != out.waterTop) {
        r.ground = &ground;
        r.cells = ground.cells.data();
        r.waterTop = out.waterTop;
        GrassMapUse(&ground, out.waterTop);
        r.chunks.clear();
        r.changed = true;
      }
      const int across = GrassMapAcross(), down = GrassMapDown();
      const float cx = (target.x / ground.cellSize + ground.width / 2) / kChunkCells, cz = (target.z / ground.cellSize + ground.height / 2) / kChunkCells;
      const float reach = std::min(static_cast<float>(g_settings.distance) * ground.cellSize, kTuftReach) / ground.cellSize / kChunkCells;
      // Leave the chunks well behind.
      for (auto it = r.chunks.begin(); it != r.chunks.end();) {
        const float dx = it->first % across + 0.5f - cx, dz = it->first / across + 0.5f - cz;
        if (dx * dx + dz * dz > (reach * 1.25f + 1.0f) * (reach * 1.25f + 1.0f)) {
          it = r.chunks.erase(it);
          r.changed = true;
        } else {
          ++it;
        }
      }
      // Build the nearest missing ones.
      r.wanted.clear();
      float box[6];
      const int c0 = std::max(0, static_cast<int>(cx - reach - 1.0f)), c1 = std::min(across - 1, static_cast<int>(cx + reach + 1.0f));
      const int r0 = std::max(0, static_cast<int>(cz - reach - 1.0f)), r1 = std::min(down - 1, static_cast<int>(cz + reach + 1.0f));
      for (int row = r0; row <= r1; ++row)
        for (int column = c0; column <= c1; ++column) {
          const float dx = column + 0.5f - cx, dz = row + 0.5f - cz, d2 = dx * dx + dz * dz;
          if (d2 > (reach + 0.75f) * (reach + 0.75f) || r.chunks.count(column + row * across) || !GrassMapChunk(column, row, box)) continue;
          r.wanted.emplace_back(d2, column + row * across);
        }
      if (!r.wanted.empty()) {
        const size_t n = std::min<size_t>(r.wanted.size(), kBuildsPerFrame);
        std::partial_sort(r.wanted.begin(), r.wanted.begin() + n, r.wanted.end());
        for (size_t i = 0; i < n; ++i) {
          const int key = r.wanted[i].second;
          r.chunks.emplace(key, GrassMapBuild(key % across, key / across, ++r.serial, flowers));
        }
        r.changed = true;
      }
      if (r.changed || !r.list) {
        r.changed = false;
        auto list = std::make_shared<std::vector<std::shared_ptr<const GrassChunk>>>();
        for (const auto& entry : r.chunks)
          if (entry.second) list->push_back(entry.second);
        r.list = std::move(list);
        ++r.revision;
      }
      out.resident = r.list;
      out.residentRevision = r.revision;
      // In view: the farthest first, each with the tufts kept at its nearest point to the camera's target.
      r.draws.clear();
      out.target[0] = target.x;
      out.target[1] = target.z;
      out.reach = std::min(static_cast<float>(g_settings.distance) * ground.cellSize, kTuftReach);
      const auto& list = *r.list;
      for (std::uint32_t i = 0; i < list.size(); ++i) {
        const GrassChunk& chunk = *list[i];
        float nearest, farthest;
        if (!InView(out, chunk.box, nearest, farthest)) continue;
        const float dx = std::max({chunk.box[0] - target.x, 0.0f, target.x - chunk.box[3]});
        const float dz = std::max({chunk.box[2] - target.z, 0.0f, target.z - chunk.box[5]});
        const float along = std::sqrt(dx * dx + dz * dz);
        if (along >= out.reach) continue;
        // the shader fades each tuft out over a band above its share: those up to 1.25 times it are drawn
        const float kept = 1.25f * KeptAt(along, kTuftFull) * out.keep;
        if (kept <= 0.0f) continue;
        const size_t blades = static_cast<size_t>(std::upper_bound(chunk.keys.begin(), chunk.keys.end(), kept) - chunk.keys.begin());
        if (!blades) continue;
        r.draws.push_back({farthest, {i, chunk.ends[blades - 1]}});
      }
      std::sort(r.draws.begin(), r.draws.end(), [](const auto& a, const auto& b) { return a.first > b.first; });
      out.draws.clear();
      for (const auto& d : r.draws) out.draws.push_back(d.second);
    }

    // Screen: whether any chunk of green ground is in view (the map read once, as for the world blades). A map whose
    // textures have no green at all may still look green (its colours and lightmaps): the passes decide there.
    bool GreenInView(const GrassFrame& out, const GroundGeometry& ground) {
      GrassMapUse(&ground, out.waterTop);
      bool any = false;
      float box[6], nearest, farthest;
      for (int row = 0; row < GrassMapDown(); ++row)
        for (int column = 0; column < GrassMapAcross(); ++column) {
          if (!GrassMapChunk(column, row, box)) continue;
          if (InView(out, box, nearest, farthest)) return true;
          any = true;
        }
      return !any;
    }

    void Publish(void*) {
      GrassFrame& out = g_published[RenderLayer_PublishIndex() & 1];
      out.valid = false;
      CGameMode* mode = g_modeMgr.GetGameMode();
      CWorld* world = mode ? mode->scene : nullptr;
      const CView* view = mode ? mode->camera : nullptr;
      if (!g_settings.shown || !world || !view || !world->ground || !g_renderer || !RenderLayer_Active() || !Foliage_GrassGrows()) {
        g_building.tracker.Clear();
        ForgetResidency();
        return;
      }
      if (g_rebuild) {
        g_rebuild = false;
        ForgetResidency();
      }
      const GroundGeometry& ground = *world->ground;
      if (ground.width <= 0 || ground.cellSize <= 0.0f || ground.cells.size() != static_cast<size_t>(ground.width) * ground.height) return;
      const RendererViewport& vp = g_renderer->viewport;
      if (vp.width <= 0 || vp.height <= 0 || !Invert(view->frame.view.values, out.toWorld)) return;
      std::copy_n(view->frame.view.values, 12, out.fromWorld);
      out.f0 = g_projectionDepthNumerator * vp.scaleX;
      out.f1 = g_projectionDepthNumerator * vp.scaleY;
      out.cx = static_cast<float>(vp.centerX);
      out.cy = static_cast<float>(vp.centerY);
      out.nearZ = g_projectionDepthOffset;
      out.farScale = 1.0067114f * g_projectionDepthNumerator;
      out.gameWidth = vp.width;
      out.gameHeight = vp.height;
      out.thin = g_settings.thin;
      out.keep = g_settings.thin ? 0.5f : 1.0f;
      out.world = g_settings.mode == Mode::World && !g_worldFailed.load(std::memory_order_relaxed);
      out.time = Foliage_ShaderTime();
      const FoliagePlace place = Foliage_Place(false);
      out.flowers = g_settings.flowers && place.flowers >= 0 ? 0.12f : 0.0f;
      out.palette = std::max(place.flowers, 0);
      out.dew = g_settings.dew ? Dew(DewMinute()) : 0.0f;
      out.wind[0] = out.wind[1] = 0.0f;
      if (Foliage_SharedWind()) {
        const FoliageWind wind = Foliage_WindAt(out.time);
        out.wind[0] = wind.x * wind.strength;
        out.wind[1] = wind.z * wind.strength;
      }
      if (g_building.waterGround != &ground) {
        g_building.waterGround = &ground;
        g_building.waterTop = WaterTop(ground);
      }
      out.waterTop = g_building.waterTop;

      // The steps: every visible actor's feet that casts a round shadow (characters and monsters).
      const float now = static_cast<float>(Foliage_Seconds());
      const float life = StepLife(place);
      auto& feet = g_building.feet;
      feet.clear();
      if (life > 0.0f) {
        for (CGameActor* actor : world->actors)
          if (actor && actor->render.visible && actor->render.shadowVisible && feet.size() < 256) feet.push_back({actor, actor->placement.position});
        g_building.tracker.Update(feet, now, life);
      }
      // The steps' grid rebuilt only when a step came or went, and while steps fade, kFadeSteps times over their life
      // (a byte's fade is 1/127 of it: steps of under 2 %, unseen) - not every frame. The render side uploads it on a
      // new revision alone.
      TrampleGrid& grid = g_building.lastTrample;
      const std::deque<Step>& steps = g_building.tracker.Steps();
      const unsigned stepsSeen = g_building.tracker.Revision();
      const bool fading = grid.texels && now - g_building.trampleBuilt >= life / kFadeSteps;
      if (stepsSeen != g_building.trampleSteps || fading) {
        g_building.trampleSteps = stepsSeen;
        g_building.trampleBuilt = now;
        BuildTrample(steps, now, life, grid, g_building.sums);
        ++grid.revision;
      }
      out.trample = grid;  // the texels shared, not copied

      const vector3d& target = view->camera.target;
      if (out.world) {
        PublishWorld(out, ground, target, out.flowers);
        out.valid = true;
        RenderLayer_RequestDepth();
        return;
      }
      if (g_residency.list) ForgetResidency();
      out.resident.reset();
      out.draws.clear();
      out.inView = GreenInView(out, ground);
      if (!out.inView) return;  // no green ground in view: no passes, no depth needed
      // The ground cells about the camera, rebuilt when the camera nears the grid's edge or the map changes.
      const int column = static_cast<int>(std::floor(target.x / ground.cellSize)) + ground.width / 2;
      const int row = static_cast<int>(std::floor(target.z / ground.cellSize)) + ground.height / 2;
      const int half = kMostCells / 2;
      if (g_building.ground != &ground || !g_building.cells ||
          (ground.width > kMostCells && std::abs(column - (g_building.cellsColumn + half)) > half / 2) ||
          (ground.height > kMostCells && std::abs(row - (g_building.cellsRow + half)) > half / 2)) {
        g_building.ground = &ground;
        BuildCells(ground, column, row);
      }
      out.cells = g_building.cells;
      out.valid = true;
      RenderLayer_RequestDepth();
    }

    void Stage(const RenderLayerFrame& frame, RenderLayerStage stage, void*) {
      if (stage != RenderLayerStage_Opaque) return;
      const GrassFrame& in = g_published[frame.publishedIndex & 1];
      if (!in.valid) return;
      if (in.world && !g_worldFailed.load(std::memory_order_relaxed))
        DrawGrassWorld(frame, in);
      else if (!in.world)
        DrawGrass(frame, in);
    }

    void Release(reshade::api::device* device, void*) {
      ReleaseGrassEffect(device);
      ReleaseGrassWorld(device);
    }
  }

  void RebuildGrass() { g_rebuild = true; }

  std::atomic<bool> g_worldFailed{false};
  std::atomic<float> g_targetScale{1.0f};

  bool InstallGrass(const RoHostApi*) {
    RenderLayer_SetStageDemand(&Stage, [](unsigned published, unsigned stage) {
      return stage == RenderLayerStage_Opaque && g_published[published & 1].valid;
    });
    if (g_settings.mode == Mode::World) PrepareGrassWorld();
    PrepareGrassEffect();
    return RenderLayer_AddPublishCallback(&Publish, nullptr) && RenderLayer_AddStageCallback(&Stage, nullptr) &&
           RenderLayer_AddReleaseCallback(&Release, nullptr);
  }
}
