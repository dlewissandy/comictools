"""THE PAGE BUDGET: 'this scene gets 2 pages' is the layout lever — the
flow lands in exactly that many exact-fill pages, budgeted scenes own
their pages, a budgeted story's scenes flow together, and the size of an
unlocked panel belongs to the solver (size is lock vocabulary now)."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from schema import SceneModel, Panel, Story, FrameLayout

WL, CARN = "wonders-of-the-witchlight", "witchlight-carnival"


# ---------------------------------------------------------------------------
# the solver
# ---------------------------------------------------------------------------
def _panels(n, aspect="square", size="1x", locked=False):
    return [{"aspect": aspect, "size": size, "locked": locked} for _ in range(n)]


def test_budget_lands_in_exactly_that_many_pages():
    from helpers.pagination import paginate
    for pages in (2, 3, 4):
        flow = paginate(_panels(24), pages=pages)
        assert len(flow) == pages
        assert sorted(i for p in flow for i in p["indices"]) == list(range(24))
        for p in flow:
            area = sum(w * h for (_x, _y, w, h) in p["pieces"])
            assert area == 60, "every budgeted page is an exact fill"


def test_budget_flexes_sizes_freely_but_respects_locks():
    from helpers.pagination import paginate
    # 8 squares into 1 page requires resizing some — size is the solver's
    flow = paginate(_panels(8), pages=1)
    assert len(flow) == 1
    # a locked 2x landscape survives the squeeze
    ps = _panels(5)
    ps[0] = {"aspect": "landscape", "size": "2x", "locked": True}
    flow = paginate(ps, pages=1)
    pg = flow[0]
    piece = pg["pieces"][pg["indices"].index(0)]
    assert (piece[2], piece[3]) == (6, 4), "the lock survives the budget"


def test_impossible_budget_says_why():
    from helpers.pagination import paginate, LayoutImpossible
    with pytest.raises(LayoutImpossible) as ex:
        paginate(_panels(7), pages=3)          # 3 pages need at least 12
    assert "exactly 3 pages" in str(ex.value)
    with pytest.raises(LayoutImpossible):
        paginate(_panels(40), pages=2)         # 2 pages hold at most 30


# ---------------------------------------------------------------------------
# seams and budget assignment
# ---------------------------------------------------------------------------
def _sc(scene_id, story_id=None, budget=None):
    return SimpleNamespace(scene_id=scene_id, story_id=story_id,
                           page_budget=budget)


def test_budget_seam_fires_at_budget_edges_only():
    from helpers.stitcher import budget_seam
    stories = {"s1": SimpleNamespace(page_budget=8, name="F")}
    a, b = _sc("a"), _sc("b")
    assert not budget_seam(a, b, {}), "no budgets, no seam"
    assert budget_seam(_sc("a", budget=2), b, {}), "a budgeted scene closes at a turn"
    assert budget_seam(a, _sc("b", budget=2), {}), "…and opens on a fresh page"
    assert budget_seam(_sc("a", "s1"), _sc("b", "s2"), stories), \
        "a budgeted story's edge is a seam"
    assert not budget_seam(_sc("a", "s1"), _sc("b", "s1"), stories), \
        "inside a budgeted story the panels flow together"


def test_assign_run_budgets_scene_story_and_splits(storage):
    from helpers.stitcher import assign_run_budgets
    st = Story(story_id="unassigned", issue_id=CARN, series_id=WL, story_number=9,
               name="The Backup", text="", page_budget=6)
    storage.create_object(st)
    try:
        sid = st.story_id
        s1 = _sc("s1", sid, budget=2)
        s2, s3 = _sc("s2", sid), _sc("s3", sid)

        # one free run: the story's remainder lands on it
        budgets, note = assign_run_budgets(storage, WL, CARN, [[s1], [s2, s3]])
        assert budgets == [2, 4] and note is None

        # the story split into two free runs: the budget stands down, honestly
        budgets, note = assign_run_budgets(storage, WL, CARN, [[s2], [s3]])
        assert budgets == [None, None]
        assert note and "split" in note
    finally:
        storage.delete_object(Story, st.primary_key)


# ---------------------------------------------------------------------------
# end to end: a budgeted scene owns exactly its pages in the stitch
# ---------------------------------------------------------------------------
def test_budgeted_scene_owns_exactly_its_pages(storage):
    from helpers.stitcher import stitch_pages
    scenes = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                      order_by="scene_number")
    with_p = [(sc, storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                                    "scene_id": sc.scene_id}))
              for sc in scenes]
    target = next((sc for sc, ps in with_p if 4 <= len(ps) <= 15), None)
    if target is None:
        pytest.skip("fixture has no scene sized for a 1-page budget")
    target.page_budget = 1
    storage.update_object(target)

    pages = stitch_pages(storage, WL, CARN)
    mine = [p for p in pages
            if any(c.scene_id == target.scene_id for c in p.cells)]
    assert len(mine) == 1, "the budgeted scene fills exactly its budget"
    assert all(c.scene_id == target.scene_id for c in mine[0].cells), \
        "…and shares its pages with no other scene"


# ---------------------------------------------------------------------------
# the tools
# ---------------------------------------------------------------------------
class _Ctx:
    def __init__(self, state):
        self.context = state


def _invoke(tool, state, **args):
    return asyncio.run(tool.on_invoke_tool(_Ctx(state), json.dumps(args)))


def test_budget_tools_write_and_clear(storage):
    from agentic.tools.updater import update_scene_page_budget, update_story_page_budget
    state = SimpleNamespace(storage=storage, is_dirty=False, selection=[])
    sc = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                  order_by="scene_number")[0]
    out = _invoke(update_scene_page_budget, state, series_id=WL, issue_id=CARN,
                  scene_id=sc.scene_id, pages=3)
    assert "Updated" in out
    assert storage.read_object(SceneModel, sc.primary_key).page_budget == 3
    _invoke(update_scene_page_budget, state, series_id=WL, issue_id=CARN,
            scene_id=sc.scene_id, pages=None)
    assert storage.read_object(SceneModel, sc.primary_key).page_budget is None

    st = Story(story_id="unassigned", issue_id=CARN, series_id=WL, story_number=9,
               name="The Backup", text="")
    storage.create_object(st)
    out = _invoke(update_story_page_budget, state, series_id=WL, issue_id=CARN,
                  story_id=st.story_id, pages=8)
    assert "Updated" in out
    assert storage.read_object(Story, st.primary_key).page_budget == 8


def test_budget_tools_ride_the_issue_toolkit():
    import agentic.toolkits as tk
    names = {getattr(t, 'name', getattr(t, '__name__', '?')) for t in tk.TOOLKITS["issue"]}
    assert "update_scene_page_budget" in names
    assert "update_story_page_budget" in names
