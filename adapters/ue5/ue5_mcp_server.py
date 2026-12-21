"""
UE 5.6+ Live Editor MCP Server (zero C++ plugin required).
Uses Unreal Engine's built-in PythonScriptPlugin Remote Execution protocol
(239.0.0.1:6766) via Epic's official remote_execution.py client.

Tools exposed:
  - ue5_ping
  - ue5_run_python
  - ue5_capture_viewport
  - ue5_pie_control
  - ue5_get_level_summary
"""

import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Iterable, Optional

from mcp.server.mcpserver import MCPServer

_UE_DIR_RE = re.compile(r"^UE_(\d+)\.(\d+)$", re.IGNORECASE)
_DEFAULT_EPIC_BASES = (
    Path(r"C:\Program Files\Epic Games"),
    Path(r"D:\Epic Games"),
    Path(r"D:\Program Files\Epic Games"),
)


def _discover_ue_install_dirs(search_bases: Optional[Iterable[Path]] = None) -> list[Path]:
    """Discover UE_<major>.<minor> installations dynamically, newest version first."""
    found: list[tuple[tuple[int, int], int, Path]] = []
    bases = list(search_bases) if search_bases is not None else list(_DEFAULT_EPIC_BASES)
    for base_idx, base in enumerate(bases):
        if not base.is_dir():
            continue
        try:
            entries = list(base.iterdir())
        except OSError:
            continue
        for entry in entries:
            if not entry.is_dir():
                continue
            m = _UE_DIR_RE.match(entry.name)
            if m:
                ver = (int(m.group(1)), int(m.group(2)))
                found.append((ver, -base_idx, entry))
    found.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item[2] for item in found]


def _find_ue_remote_execution_py(search_bases: Optional[Iterable[Path]] = None) -> Path:
    candidates: list[Path] = []
    if os.environ.get("UE_ROOT"):
        candidates.append(Path(os.environ["UE_ROOT"]))
    candidates.extend(_discover_ue_install_dirs(search_bases))

    rel = Path("Engine/Plugins/Experimental/PythonScriptPlugin/Content/Python/remote_execution.py")
    for root in candidates:
        p = root / rel
        if p.is_file():
            return p
    raise FileNotFoundError(
        "Could not find UE remote_execution.py. Set UE_ROOT to your Unreal Engine 5.x installation."
    )


def _load_remote_exec_module():
    path = _find_ue_remote_execution_py()
    spec = importlib.util.spec_from_file_location("ue_remote_execution", str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Failed to load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _exec_in_unreal(
    code: str,
    exec_mode: str = "ExecuteFile",
    discover_timeout: float = 2.0,
) -> dict[str, Any]:
    re_mod = _load_remote_exec_module()
    cfg = re_mod.RemoteExecutionConfig()
    remote = re_mod.RemoteExecution(cfg)
    remote.start()
    try:
        deadline = time.monotonic() + discover_timeout
        nodes = []
        while time.monotonic() < deadline:
            nodes = remote.remote_nodes
            if nodes:
                break
            time.sleep(0.1)

        if not nodes:
            return {
                "connected": False,
                "error": (
                    "No running Unreal Editor with Python Remote Execution found on 239.0.0.1:6766. "
                    "Open your project in Unreal Editor (ensure bRemoteExecution=True in DefaultEngine.ini)."
                ),
            }

        node = nodes[0]
        remote.open_command_connection(node["node_id"])
        try:
            mode_map = {
                "ExecuteFile": re_mod.MODE_EXEC_FILE,
                "ExecuteStatement": re_mod.MODE_EXEC_STATEMENT,
                "EvaluateStatement": re_mod.MODE_EVAL_STATEMENT,
            }
            mode = mode_map.get(exec_mode, re_mod.MODE_EXEC_FILE)
            res = remote.run_command(code, unattended=True, exec_mode=mode)
            return {
                "connected": True,
                "node": {
                    "node_id": node.get("node_id"),
                    "project_name": node.get("project_name"),
                    "engine_version": node.get("engine_version"),
                },
                "success": bool(res.get("success", False)),
                "result": res.get("result", ""),
                "output": res.get("output", []),
            }
        finally:
            remote.close_command_connection()
    finally:
        remote.stop()


mcp = MCPServer("ue5-editor")


@mcp.tool()
def ue5_ping() -> str:
    """Check connection to a running Unreal Editor via Python Remote Execution."""
    code = (
        "import unreal, json\n"
        "ue_sub = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)\n"
        "world = ue_sub.get_editor_world()\n"
        "level_name = world.get_name() if world else 'None'\n"
        "print(json.dumps({'level': level_name, 'project': unreal.Paths.get_project_file_path()}))\n"
    )
    return json.dumps(_exec_in_unreal(code), ensure_ascii=False, indent=2)


@mcp.tool()
def ue5_run_python(code: str, exec_mode: str = "ExecuteFile") -> str:
    """Execute Python code directly inside the running Unreal Editor process."""
    return json.dumps(_exec_in_unreal(code, exec_mode=exec_mode), ensure_ascii=False, indent=2)


def _build_capture_viewport_code(
    out_dir: str,
    out_name: str,
    camera_location: str = "",
    camera_rotation: str = "",
    width: int = 1280,
    height: int = 720,
) -> str:
    cam_setup = (
        "ue_sub = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)\n"
        "cam_loc, cam_rot = ue_sub.get_level_viewport_camera_info()\n"
    )
    if camera_location and camera_rotation:
        loc_vals = [float(x.strip()) for x in camera_location.split(",")]
        rot_vals = [float(x.strip()) for x in camera_rotation.split(",")]
        if len(loc_vals) == 3 and len(rot_vals) == 3:
            cam_setup = (
                "ue_sub = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)\n"
                f"cam_loc = unreal.Vector({loc_vals[0]}, {loc_vals[1]}, {loc_vals[2]})\n"
                f"cam_rot = unreal.Rotator({rot_vals[0]}, {rot_vals[1]}, {rot_vals[2]})\n"
                "ue_sub.set_level_viewport_camera_info(cam_loc, cam_rot)\n"
            )

    out_dir_lit = json.dumps(out_dir)
    out_name_lit = json.dumps(out_name)
    captured_msg_lit = json.dumps(f"CAPTURED_OK:{out_dir}/{out_name}")

    return (
        "import unreal\n"
        f"{cam_setup}"
        "world = ue_sub.get_editor_world()\n"
        "actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)\n"
        f"rt = unreal.RenderingLibrary.create_render_target2d(world, {int(width)}, {int(height)}, unreal.TextureRenderTargetFormat.RTF_RGBA8)\n"
        "cap_actor = actor_sub.spawn_actor_from_class(unreal.SceneCapture2D, cam_loc, cam_rot)\n"
        "try:\n"
        "    comp = cap_actor.capture_component2d\n"
        "    comp.texture_target = rt\n"
        "    comp.capture_source = unreal.SceneCaptureSource.SCS_FINAL_TONE_CURVE_HDR\n"
        "    comp.capture_every_frame = False\n"
        "    comp.capture_on_movement = False\n"
        "    comp.capture_scene()\n"
        f"    unreal.RenderingLibrary.export_render_target(world, rt, {out_dir_lit}, {out_name_lit})\n"
        f"    print({captured_msg_lit})\n"
        "finally:\n"
        "    actor_sub.destroy_actor(cap_actor)\n"
    )


@mcp.tool()
def ue5_capture_viewport(
    output_path: str = "",
    camera_location: str = "",
    camera_rotation: str = "",
    width: int = 1280,
    height: int = 720,
) -> str:
    """
    Capture a PNG screenshot of the active Unreal Editor viewport.
    Optional camera_location='x,y,z' and camera_rotation='pitch,yaw,roll'.
    Returns JSON with the saved PNG path so it can be inspected via read_file.
    """
    if not output_path:
        output_path = str(Path(os.environ.get("TEMP", r"C:\Temp")) / f"ue5_viewport_{int(time.time())}.png")
    out_file = Path(output_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)
    if out_file.exists():
        out_file.unlink()

    out_dir = str(out_file.parent).replace("\\", "/")
    out_name = out_file.name

    code = _build_capture_viewport_code(
        out_dir=out_dir,
        out_name=out_name,
        camera_location=camera_location,
        camera_rotation=camera_rotation,
        width=width,
        height=height,
    )
    res = _exec_in_unreal(code)
    res["screenshot_path"] = str(out_file)
    res["file_exists"] = out_file.is_file()
    return json.dumps(res, ensure_ascii=False, indent=2)


@mcp.tool()
def ue5_pie_control(action: str = "status") -> str:
    """Control Play-In-Editor (PIE) in the running Unreal Editor: action='start'|'stop'|'status'."""
    act = action.strip().lower()
    if act == "start":
        code = (
            "import unreal\n"
            "sub = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)\n"
            "sub.editor_request_begin_play()\n"
            "print('PIE_START_REQUESTED')\n"
        )
    elif act == "stop":
        code = (
            "import unreal\n"
            "sub = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)\n"
            "sub.editor_request_end_play()\n"
            "print('PIE_STOP_REQUESTED')\n"
        )
    else:
        code = (
            "import unreal\n"
            "sub = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)\n"
            "print('PIE_ACTIVE=' + str(sub.is_in_play_in_editor()))\n"
        )
    return json.dumps(_exec_in_unreal(code), ensure_ascii=False, indent=2)


@mcp.tool()
def ue5_get_level_summary(max_actors: int = 50) -> str:
    """Return the open level name and a compact list of actors (label, class, location)."""
    code = (
        "import unreal, json\n"
        "actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)\n"
        "actors = actor_sub.get_all_level_actors()\n"
        "items = []\n"
        f"for a in actors[:{int(max_actors)}]:\n"
        "    loc = a.get_actor_location()\n"
        "    items.append({'label': a.get_actor_label(), 'class': a.get_class().get_name(), "
        "'loc': [round(loc.x, 1), round(loc.y, 1), round(loc.z, 1)]})\n"
        "ue_sub = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)\n"
        "world = ue_sub.get_editor_world()\n"
        "print(json.dumps({'level': world.get_name() if world else 'None', 'total_actors': len(actors), 'actors': items}))\n"
    )
    return json.dumps(_exec_in_unreal(code), ensure_ascii=False, indent=2)


if __name__ == "__main__":
    mcp.run()
