# Handoff — t_842163ee

## Role and scope
This card is an orchestrator for the LTFRB route-map directive. Do not implement the full map here. Child tasks exist for route plots, missing route geometries, the three empty geometries, and final map integration.

## Current repository state (observed 2026-12-21)
- Branch `main`; `web/geometry.json` is modified and `tmp_plots/` is untracked.
- The repository was already dirty at session start (`web/geometry.json` modified); preserve it. No baseline copy of that pre-existing work was captured.
- Prior work in this run reformatted `web/geometry.json` from one line to pretty JSON and inserted hand-estimated coordinates for IDs 1350, 2025, 2137. These guessed coordinates are unverified and must not be treated as authoritative. The diff is very large; do not restore or overwrite the file until the original dirty state is recoverable and reviewed.
- `tmp_plots/` contains 2524 generated SVG files. They use raw longitude/latitude as SVG coordinates, lack a valid projection/viewBox transformation, and should be considered provisional, not acceptable route plots.
- `web/routes-map.html` does not exist. An attempted generation command was rejected by the terminal's shell guard; no map was produced.
- `make test` yielded no usable test evidence in the earlier transcript; direct `pytest` was unavailable in the active Python, and the `uv` attempt had no captured result. Re-run the project test command in a child workspace.

## Child cards
- `t_e4a34324`: route plots for routes with existing geometry.
- `t_58863146`: missing geometry investigation/geocoding.
- `t_c6a32cc6`: investigate the three empty geometry entries.
- `t_c4732ead`: interactive map, dependent on the first three.
All were created with `workspace_kind=worktree`; each child currently names the parent card as a dependency, so confirm the board's dispatch semantics before trying to run them while this parent remains open.

## Next steps
1. Resolve the parent/child dispatch lifecycle with the board operator: the judge rejected parent completion without a map, while children wait for the parent to complete. Do not claim the map is done.
2. Ensure child execution honors the parent card's Devin CLI delegation requirement; assign a proper specialist profile or use the documented dispatch path.
3. In isolated child worktrees, inspect geometry provenance and generate the map from validated geometry. Do not use the provisional plots or guessed coordinates without review.
4. A separate reviewer must verify repo status, signatures if commits are made, tests, and rendered map. Live-browser proof is not available in this run.
