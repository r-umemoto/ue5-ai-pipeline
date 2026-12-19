"""
Headless UE 5.6 Python map generator template for /Game/Maps/{{MAP_NAME}}.
Run via:
  ue_pipeline.ps1 map -Project "<project_dir>" -File "<project_dir>\Scripts\create_map.py"
"""

import unreal


def spawn_static_mesh_actor(actor_subsys, mesh_path, label, location, rotation, scale, hidden_in_game=False):
    mesh = unreal.EditorAssetLibrary.load_asset(mesh_path)
    if not mesh:
        unreal.log_warning(f"[create_map] Mesh not found: {mesh_path} (skipping {label})")
        return None

    actor = actor_subsys.spawn_actor_from_class(unreal.StaticMeshActor, location, rotation)
    if not actor:
        return None

    actor.set_actor_label(label)
    actor.set_actor_scale3d(scale)
    comp = actor.static_mesh_component
    if comp:
        comp.set_static_mesh(mesh)
        comp.set_collision_profile_name("BlockAll")
        if hidden_in_game:
            comp.set_visibility(False, True)
            comp.set_hidden_in_game(True, True)
            comp.set_editor_property("cast_shadow", False)

    if hidden_in_game:
        actor.set_actor_hidden_in_game(True)

    return actor


def main():
    level_subsys = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    actor_subsys = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)

    map_path = "/Game/Maps/{{MAP_NAME}}"
    if unreal.EditorAssetLibrary.does_asset_exist(map_path):
        unreal.EditorAssetLibrary.delete_asset(map_path)

    if not level_subsys.new_level(map_path):
        unreal.log_error(f"[create_map] Failed to create level: {map_path}")
        raise SystemExit(1)

    # Lighting
    sun = actor_subsys.spawn_actor_from_class(
        unreal.DirectionalLight, unreal.Vector(0.0, 0.0, 1200.0), unreal.Rotator(-50.0, -35.0, 0.0)
    )
    if sun:
        sun.set_actor_label("SunLight")

    sky = actor_subsys.spawn_actor_from_class(
        unreal.SkyLight, unreal.Vector(0.0, 0.0, 1300.0), unreal.Rotator(0.0, 0.0, 0.0)
    )
    if sky:
        sky.set_actor_label("SkyLight")
        comp = sky.get_component_by_class(unreal.SkyLightComponent)
        if comp:
            comp.set_editor_property("real_time_capture", True)

    atmo = actor_subsys.spawn_actor_from_class(
        unreal.SkyAtmosphere, unreal.Vector(0.0, 0.0, 0.0), unreal.Rotator(0.0, 0.0, 0.0)
    )
    if atmo:
        atmo.set_actor_label("SkyAtmosphere")

    # 60m x 60m Floor + 4 Invisible Perimeter Blocking Walls
    cube_mesh = "/Engine/BasicShapes/Cube.Cube"
    spawn_static_mesh_actor(
        actor_subsys, cube_mesh, "ArenaFloor",
        unreal.Vector(0.0, 0.0, -50.0), unreal.Rotator(0.0, 0.0, 0.0), unreal.Vector(60.0, 60.0, 1.0)
    )
    for label, loc, scale in [
        ("Wall_North", unreal.Vector(3050.0, 0.0, 600.0), unreal.Vector(1.0, 62.0, 12.0)),
        ("Wall_South", unreal.Vector(-3050.0, 0.0, 600.0), unreal.Vector(1.0, 62.0, 12.0)),
        ("Wall_East",  unreal.Vector(0.0, 3050.0, 600.0), unreal.Vector(62.0, 1.0, 12.0)),
        ("Wall_West",  unreal.Vector(0.0, -3050.0, 600.0), unreal.Vector(62.0, 1.0, 12.0)),
    ]:
        spawn_static_mesh_actor(actor_subsys, cube_mesh, label, loc, unreal.Rotator(0.0, 0.0, 0.0), scale, hidden_in_game=True)

    # PlayerStart
    start = actor_subsys.spawn_actor_from_class(
        unreal.PlayerStart, unreal.Vector(0.0, 0.0, 100.0), unreal.Rotator(0.0, 0.0, 0.0)
    )
    if start:
        start.set_actor_label("PlayerStart")

    if not level_subsys.save_current_level():
        unreal.log_error(f"[create_map] Failed to save level: {map_path}")
        raise SystemExit(1)

    unreal.log(f"[create_map] Successfully created and saved {map_path}")


main()
