/* SPDX-FileCopyrightText: 2026 Blender Authors
 * SPDX-FileCopyrightText: 2026 Aurora Systems
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup spaurora
 *
 * Native Nexus Studio editor. The window region is a panel host, not a View3D
 * canvas. Python panels in this region reuse Aurora's existing modeling tools.
 */

#include "BLI_listbase.hh"
#include "BLI_string_utf8.hh"

#include "BKE_screen.hh"
#include "BKE_context.hh"

#include "ED_screen.hh"
#include "ED_space_api.hh"

#include "DNA_space_types.h"

#include "MEM_guardedalloc.h"

#include "WM_api.hh"
#include "WM_types.hh"

#include "UI_interface.hh"
#include "UI_view2d.hh"

#include <cmath>

#include "BLO_read_write.hh"

namespace blender {

static SpaceLink *aurora_create(const ScrArea * /*area*/, const Scene * /*scene*/)
{
  SpaceAurora *space = MEM_new<SpaceAurora>("Nexus Studio space");
  space->spacetype = SPACE_AURORA;

  ARegion *header = BKE_area_region_new();
  BLI_addtail(&space->regionbase, header);
  header->regiontype = RGN_TYPE_HEADER;
  header->alignment = RGN_ALIGN_TOP;

  ARegion *window = BKE_area_region_new();
  BLI_addtail(&space->regionbase, window);
  window->regiontype = RGN_TYPE_WINDOW;

  return reinterpret_cast<SpaceLink *>(space);
}

/* SpaceAurora stores value-only editor state, so no runtime allocations need cleanup. */
static void aurora_free(SpaceLink * /*sl*/) {}
static void aurora_init(wmWindowManager * /*wm*/, ScrArea * /*area*/) {}

static SpaceLink *aurora_duplicate(SpaceLink *sl)
{
  return reinterpret_cast<SpaceLink *>(
      MEM_dupalloc(reinterpret_cast<SpaceAurora *>(sl)));
}

static void aurora_blend_write(ScreenBlendWriteData &screen_writer, SpaceLink *sl)
{
  screen_writer.writer->write_struct_cast<SpaceAurora>(sl);
}

static void aurora_header_init(wmWindowManager * /*wm*/, ARegion *region)
{
  ED_region_header_init(region);
}

static void aurora_header_draw(const bContext *C, ARegion *region)
{
  ED_region_header(C, region);
}

static void aurora_region_init(wmWindowManager *wm, ARegion *region)
{
  region->v2d.scroll = V2D_SCROLL_RIGHT | V2D_SCROLL_VERTICAL_HIDE;
  ED_region_panels_init(wm, region);
}

static void aurora_region_layout(const bContext *C, ARegion *region)
{
  const bool view_was_at_bottom =
      (region->v2d.flag & V2D_IS_INIT) &&
      std::abs(region->v2d.cur.ymin - region->v2d.tot.ymin) < 2.0f;
  ED_region_panels_layout(C, region);
  const ScrArea *area = CTX_wm_area(C);
  SpaceAurora *space = area ? area->spacedata.first_as<SpaceAurora>() : nullptr;
  if (space && space->editor_mode == 1 && (region->v2d.flag & V2D_IS_INIT))
  {
    if (space->scroll_to_bottom || (space->scroll_if_at_bottom && view_was_at_bottom)) {
      const float height = region->v2d.cur.ymax - region->v2d.cur.ymin;
      region->v2d.cur.ymin = region->v2d.tot.ymin;
      region->v2d.cur.ymax = region->v2d.cur.ymin + height;
      ui::view2d_curRect_validate(&region->v2d);
    }
    space->scroll_to_bottom = 0;
    space->scroll_if_at_bottom = 0;
  }
}

static void aurora_region_draw(const bContext *C, ARegion *region)
{
  ED_region_panels(C, region);
}

static void aurora_region_listener(const wmRegionListenerParams *params)
{
  /* The hosted panels read active object/selection state from the surrounding scene. */
  if (params->region) {
    ED_region_tag_redraw(params->region);
  }
}

void ED_spacetype_aurora()
{
  std::unique_ptr<SpaceType> st = std::make_unique<SpaceType>();
  st->spaceid = SPACE_AURORA;
  STRNCPY_UTF8(st->name, "Nexus Studio");
  st->struct_size = sizeof(SpaceAurora);
  st->create = aurora_create;
  st->free = aurora_free;
  st->init = aurora_init;
  st->duplicate = aurora_duplicate;
  st->blend_write = aurora_blend_write;

  ARegionType *art = MEM_new_zeroed<ARegionType>("Aurora editor window region");
  art->regionid = RGN_TYPE_WINDOW;
  art->init = aurora_region_init;
  art->layout = aurora_region_layout;
  art->draw = aurora_region_draw;
  art->listener = aurora_region_listener;
  art->keymapflag = ED_KEYMAP_UI;
  BLI_addhead(&st->regiontypes, art);

  art = MEM_new_zeroed<ARegionType>("Aurora editor header region");
  art->regionid = RGN_TYPE_HEADER;
  art->prefsizey = HEADERY;
  art->keymapflag = ED_KEYMAP_UI | ED_KEYMAP_VIEW2D | ED_KEYMAP_HEADER;
  art->init = aurora_header_init;
  art->draw = aurora_header_draw;
  art->listener = aurora_region_listener;
  BLI_addhead(&st->regiontypes, art);

  BKE_spacetype_register(std::move(st));
}

}  // namespace blender
