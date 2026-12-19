"""
Headless Blender Python auto-rigger & Idle/Run animation baker for UE5 AI Game Pipeline.

Usage:
  blender --background --python blender_autorig.py -- --input in.glb --output out_rigged.glb

Assumes input .glb is a normalized upright front-facing humanoid mesh (bottom-center
at origin) as produced by generate_3d.py / paint_3d.py.
Outputs a standard glTF 2.0 (.glb) containing:
  - Skinned mesh with PBR textures preserved
  - 17-bone humanoid Armature (Automatic Weights with envelope fallback)
  - Two looping NLA animation clips: 'Idle' (48f @ 30fps) and 'Run' (24f @ 30fps)
"""

import json
import math
import statistics
import struct
import sys
from pathlib import Path

import bpy
from mathutils import Vector


def parse_args():
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    args = {}
    i = 0
    while i < len(argv):
        if argv[i].startswith("--") and i + 1 < len(argv):
            args[argv[i][2:]] = argv[i + 1]
            i += 2
        else:
            i += 1
    if "input" not in args or "output" not in args:
        raise SystemExit("Usage: blender -b -P blender_autorig.py -- --input <in.glb> --output <out.glb> [--profile auto|chibi|humanoid]")
    return Path(args["input"]).resolve(), Path(args["output"]).resolve(), args.get("profile", "auto").strip().lower()


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def import_and_join_mesh(glb_path: Path):
    bpy.ops.import_scene.gltf(filepath=str(glb_path))
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not meshes:
        raise RuntimeError(f"No mesh objects found in {glb_path}")

    bpy.ops.object.select_all(action="DESELECT")
    for m in meshes:
        m.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()

    mesh_obj = bpy.context.view_layer.objects.active
    mesh_obj.name = "CharacterMesh"

    # Apply transforms so vertex coordinates are in world space (Blender Z-up, meters)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    # Remove parent empties if any
    if mesh_obj.parent is not None:
        mat = mesh_obj.matrix_world.copy()
        mesh_obj.parent = None
        mesh_obj.matrix_world = mat

    for o in list(bpy.context.scene.objects):
        if o != mesh_obj:
            bpy.data.objects.remove(o, do_unlink=True)

    return mesh_obj


def measure_mesh_slices(mesh_obj, profile="auto"):
    verts = [mesh_obj.matrix_world @ v.co for v in mesh_obj.data.vertices]
    min_x = min(v.x for v in verts)
    max_x = max(v.x for v in verts)
    min_y = min(v.y for v in verts)
    max_y = max(v.y for v in verts)
    min_z = min(v.z for v in verts)
    max_z = max(v.z for v in verts)
    height = max(0.01, max_z - min_z)

    # Use median X/Y of upper body (Z >= 0.45*h) so asymmetric tails never skew the skeleton center
    upper_verts = [v for v in verts if v.z >= min_z + 0.45 * height]
    cx = statistics.median(v.x for v in upper_verts) if upper_verts else 0.5 * (min_x + max_x)
    cy = statistics.median(v.y for v in upper_verts) if upper_verts else 0.5 * (min_y + max_y)

    def half_width_at(z_frac, band=0.06):
        z0 = min_z + (z_frac - band) * height
        z1 = min_z + (z_frac + band) * height
        xs = [abs(v.x - cx) for v in verts if z0 <= v.z <= z1]
        if not xs:
            return 0.18 * height
        xs.sort()
        return xs[int(len(xs) * 0.92)]

    w_upper_head = half_width_at(0.82, 0.06)
    w_shoulder_band = half_width_at(0.72, 0.06)
    w_mid_torso = half_width_at(0.50, 0.06)
    if profile == "chibi":
        is_chibi = True
    elif profile == "humanoid":
        is_chibi = False
    else:
        is_chibi = (w_upper_head >= w_shoulder_band * 0.72) and (w_shoulder_band >= w_mid_torso * 1.10)

    if is_chibi:
        shoulder_hw = max(0.10 * height, min(0.28 * height, half_width_at(0.46, 0.06)))
        arm_reach = max(shoulder_hw * 1.15, min(0.40 * height, half_width_at(0.32, 0.09)))
        hip_hw = max(0.06 * height, min(0.15 * height, half_width_at(0.26, 0.06) * 0.48))
    else:
        shoulder_hw = max(0.11 * height, min(0.32 * height, half_width_at(0.75)))
        arm_reach = max(shoulder_hw * 1.15, min(0.42 * height, half_width_at(0.62, 0.10)))
        hip_hw = max(0.06 * height, min(0.14 * height, half_width_at(0.45) * 0.45))

    print(
        f"[blender_autorig] Proportion profile={'chibi' if is_chibi else 'humanoid'} "
        f"(cx={cx:.3f}, w_head={w_upper_head:.3f}, w_sh={w_shoulder_band:.3f}, w_mid={w_mid_torso:.3f})"
    )

    return {
        "min_z": min_z,
        "max_z": max_z,
        "height": height,
        "cx": cx,
        "cy": cy,
        "shoulder_hw": shoulder_hw,
        "arm_reach": arm_reach,
        "hip_hw": hip_hw,
        "is_chibi": is_chibi,
        "depth": max(0.05, max_y - min_y),
    }


def build_humanoid_armature(metrics):
    h = metrics["height"]
    z0 = metrics["min_z"]
    cx = metrics["cx"]
    cy = metrics["cy"]
    hip_x = metrics["hip_hw"]
    is_chibi = metrics.get("is_chibi", False)
    sh_x = metrics["shoulder_hw"] * 0.55
    el_x = metrics["arm_reach"] * 0.82
    ha_x = metrics["arm_reach"] * 0.98

    arm_data = bpy.data.armatures.new("CharacterRig")
    arm_obj = bpy.data.objects.new("CharacterRig", arm_data)
    bpy.context.collection.objects.link(arm_obj)
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="EDIT")

    eb = arm_data.edit_bones

    def add_bone(name, head, tail, parent=None, connected=False, deform=True):
        b = eb.new(name)
        b.head = Vector(head)
        b.tail = Vector(tail)
        b.use_deform = deform
        b.head_radius = 0.04 * h
        b.tail_radius = 0.03 * h
        b.envelope_distance = 0.09 * h
        if parent is not None:
            b.parent = parent
            b.use_connect = connected
        return b

    root = add_bone("root", (cx, cy, z0), (cx, cy, z0 + 0.10 * h), deform=False)

    if is_chibi:
        # 2-3 head-tall cute/chibi creature proportions: arms attach below the big head
        pelvis = add_bone("pelvis", (cx, cy, z0 + 0.28 * h), (cx, cy, z0 + 0.35 * h), root)
        spine = add_bone("spine", (cx, cy, z0 + 0.35 * h), (cx, cy, z0 + 0.43 * h), pelvis, True)
        chest = add_bone("chest", (cx, cy, z0 + 0.43 * h), (cx, cy, z0 + 0.50 * h), spine, True)
        neck = add_bone("neck", (cx, cy, z0 + 0.50 * h), (cx, cy, z0 + 0.55 * h), chest, True)
        add_bone("head", (cx, cy, z0 + 0.55 * h), (cx, cy, z0 + 0.96 * h), neck, True)

        for side, sgn in (("L", 1.0), ("R", -1.0)):
            ua = add_bone(
                f"upper_arm.{side}",
                (cx + sgn * sh_x, cy, z0 + 0.46 * h),
                (cx + sgn * el_x, cy, z0 + 0.36 * h),
                chest,
            )
            la = add_bone(
                f"lower_arm.{side}",
                (cx + sgn * el_x, cy, z0 + 0.36 * h),
                (cx + sgn * ha_x, cy, z0 + 0.26 * h),
                ua,
                True,
            )
            add_bone(
                f"hand.{side}",
                (cx + sgn * ha_x, cy, z0 + 0.26 * h),
                (cx + sgn * (ha_x + 0.03 * h), cy, z0 + 0.20 * h),
                la,
                True,
            )

            th = add_bone(
                f"thigh.{side}",
                (cx + sgn * hip_x, cy, z0 + 0.28 * h),
                (cx + sgn * hip_x, cy, z0 + 0.15 * h),
                pelvis,
            )
            sh = add_bone(
                f"shin.{side}",
                (cx + sgn * hip_x, cy, z0 + 0.15 * h),
                (cx + sgn * hip_x, cy, z0 + 0.05 * h),
                th,
                True,
            )
            add_bone(
                f"foot.{side}",
                (cx + sgn * hip_x, cy, z0 + 0.05 * h),
                (cx + sgn * hip_x, cy - 0.09 * h, z0 + 0.01 * h),
                sh,
                True,
            )
    else:
        pelvis = add_bone("pelvis", (cx, cy, z0 + 0.48 * h), (cx, cy, z0 + 0.57 * h), root)
        spine = add_bone("spine", (cx, cy, z0 + 0.57 * h), (cx, cy, z0 + 0.68 * h), pelvis, True)
        chest = add_bone("chest", (cx, cy, z0 + 0.68 * h), (cx, cy, z0 + 0.78 * h), spine, True)
        neck = add_bone("neck", (cx, cy, z0 + 0.78 * h), (cx, cy, z0 + 0.84 * h), chest, True)
        add_bone("head", (cx, cy, z0 + 0.84 * h), (cx, cy, z0 + 0.98 * h), neck, True)

        for side, sgn in (("L", 1.0), ("R", -1.0)):
            # Arms (slightly angled downward for natural A-pose)
            ua = add_bone(
                f"upper_arm.{side}",
                (cx + sgn * sh_x, cy, z0 + 0.74 * h),
                (cx + sgn * el_x, cy, z0 + 0.61 * h),
                chest,
            )
            la = add_bone(
                f"lower_arm.{side}",
                (cx + sgn * el_x, cy, z0 + 0.61 * h),
                (cx + sgn * ha_x, cy, z0 + 0.49 * h),
                ua,
                True,
            )
            add_bone(
                f"hand.{side}",
                (cx + sgn * ha_x, cy, z0 + 0.49 * h),
                (cx + sgn * (ha_x + 0.04 * h), cy, z0 + 0.43 * h),
                la,
                True,
            )

            # Legs
            th = add_bone(
                f"thigh.{side}",
                (cx + sgn * hip_x, cy, z0 + 0.47 * h),
                (cx + sgn * hip_x, cy, z0 + 0.25 * h),
                pelvis,
            )
            sh = add_bone(
                f"shin.{side}",
                (cx + sgn * hip_x, cy, z0 + 0.25 * h),
                (cx + sgn * hip_x, cy, z0 + 0.06 * h),
                th,
                True,
            )
            # Foot pointing forward (-Y in Blender when glTF +Z front is imported as -Y)
            add_bone(
                f"foot.{side}",
                (cx + sgn * hip_x, cy, z0 + 0.06 * h),
                (cx + sgn * hip_x, cy - 0.10 * h, z0 + 0.01 * h),
                sh,
                True,
            )

    bpy.ops.object.mode_set(mode="OBJECT")
    return arm_obj


def point_to_segment_dist_sq(p: Vector, a: Vector, b: Vector) -> float:
    ab = b - a
    denom = ab.length_squared
    if denom < 1e-12:
        return (p - a).length_squared
    t = max(0.0, min(1.0, (p - a).dot(ab) / denom))
    proj = a + ab * t
    return (p - proj).length_squared


def fill_unweighted_vertices(mesh_obj, arm_obj):
    """Ensure zero vertices are left unweighted (which pins hands/feet in place like gum)."""
    deform_bones = [
        (b.name, arm_obj.matrix_world @ b.head_local, arm_obj.matrix_world @ b.tail_local)
        for b in arm_obj.data.bones
        if b.use_deform
    ]
    if not deform_bones:
        return

    vg_by_name = {vg.name: vg for vg in mesh_obj.vertex_groups}
    for b_name, _, _ in deform_bones:
        if b_name not in vg_by_name:
            vg_by_name[b_name] = mesh_obj.vertex_groups.new(name=b_name)

    # Also remove any stray weights on non-deform bones (like root)
    non_deform_indices = {
        vg.index for vg in mesh_obj.vertex_groups
        if vg.name in arm_obj.data.bones and not arm_obj.data.bones[vg.name].use_deform
    }

    mesh_world = mesh_obj.matrix_world
    rescued = 0
    for v in mesh_obj.data.vertices:
        total_w = 0.0
        for g in v.groups:
            if g.group not in non_deform_indices:
                total_w += g.weight
        if total_w > 1e-4:
            continue

        p = mesh_world @ v.co
        best_name = None
        best_d2 = float("inf")
        second_name = None
        second_d2 = float("inf")
        for b_name, head, tail in deform_bones:
            d2 = point_to_segment_dist_sq(p, head, tail)
            if d2 < best_d2:
                second_name, second_d2 = best_name, best_d2
                best_name, best_d2 = b_name, d2
            elif d2 < second_d2:
                second_name, second_d2 = b_name, d2

        if best_name is not None:
            # Smooth blend if a second bone is nearly equidistant, otherwise crisp nearest bone
            if second_name is not None and second_d2 < best_d2 * 1.8:
                w1 = 1.0 / (best_d2 + 1e-6)
                w2 = 1.0 / (second_d2 + 1e-6)
                s = w1 + w2
                vg_by_name[best_name].add([v.index], w1 / s, "REPLACE")
                vg_by_name[second_name].add([v.index], w2 / s, "REPLACE")
            else:
                vg_by_name[best_name].add([v.index], 1.0, "REPLACE")
            rescued += 1

    # Remove non-deform vertex groups completely so root never pins feet
    for vg in list(mesh_obj.vertex_groups):
        if vg.index in non_deform_indices:
            mesh_obj.vertex_groups.remove(vg)

    print(f"[blender_autorig] Weight coverage check: rescued {rescued} unweighted vertex/vertices (0 left unweighted).")


def bind_mesh_to_armature(mesh_obj, arm_obj):
    # Merge micro-duplicates so Blender's Bone Heat (ARMATURE_AUTO) Laplacian solver succeeds
    # instead of falling back to Euclidean envelopes (which glue hanging hands to thighs).
    bpy.ops.object.select_all(action="DESELECT")
    mesh_obj.select_set(True)
    bpy.context.view_layer.objects.active = mesh_obj
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=0.0005)
    bpy.ops.object.mode_set(mode="OBJECT")

    bpy.ops.object.select_all(action="DESELECT")
    mesh_obj.select_set(True)
    arm_obj.select_set(True)
    bpy.context.view_layer.objects.active = arm_obj

    try:
        bpy.ops.object.parent_set(type="ARMATURE_AUTO")
        has_weights = any(len(v.groups) > 0 for v in mesh_obj.data.vertices)
        if not has_weights:
            raise RuntimeError("ARMATURE_AUTO produced empty vertex weights")
        print("[blender_autorig] Bound mesh with ARMATURE_AUTO (heat diffusion).")
    except Exception as exc:
        print(f"[blender_autorig] ARMATURE_AUTO fallback ({exc}); using ARMATURE_ENVELOPE.")
        bpy.ops.object.parent_set(type="ARMATURE_ENVELOPE")

    fill_unweighted_vertices(mesh_obj, arm_obj)


def finalize_action(arm_obj, action):
    # Keep actions standalone (no NLA tracks) so Blender's FBX/glTF exporters never
    # blend NLA strips (e.g. Run leg motion) into Idle when baking all actions.
    action.use_fake_user = True
    arm_obj.animation_data.action = None


def verify_glb_animations(glb_path: Path, expected_names=("Idle", "Run")):
    data = glb_path.read_bytes()
    if len(data) < 20 or data[:4] != b"glTF":
        raise RuntimeError(f"Invalid GLB header: {glb_path}")
    chunk_len, chunk_type = struct.unpack_from("<II", data, 12)
    if chunk_type != 0x4E4F534A:  # 'JSON'
        raise RuntimeError(f"Missing JSON chunk in GLB: {glb_path}")
    gltf = json.loads(data[20 : 20 + chunk_len].decode("utf-8"))
    anim_names = [a.get("name", "") for a in gltf.get("animations", [])]
    skins_count = len(gltf.get("skins", []))
    print(f"[blender_autorig] GLB verify: skins={skins_count}, animations={anim_names}")
    if skins_count < 1:
        raise RuntimeError(f"Exported GLB has no skin: {glb_path}")
    missing = [n for n in expected_names if n not in anim_names]
    if missing:
        raise RuntimeError(f"Exported GLB is missing animations {missing} (found: {anim_names})")


def create_idle_action(arm_obj, h: float):
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="POSE")

    action = bpy.data.actions.new("Idle")
    arm_obj.animation_data_create()
    arm_obj.animation_data.action = action

    pb = arm_obj.pose.bones
    for b in pb:
        b.rotation_mode = "XYZ"
        b.location = (0.0, 0.0, 0.0)
        b.rotation_euler = (0.0, 0.0, 0.0)

    total_frames = 48
    for f in range(0, total_frames + 1, 4):
        t = 2.0 * math.pi * (f / total_frames)
        s = math.sin(t)

        # Explicitly key rest pose on legs & forearms so Idle stays firmly planted
        for side in ("L", "R"):
            for bone_name in (f"thigh.{side}", f"shin.{side}", f"foot.{side}", f"lower_arm.{side}"):
                pb[bone_name].rotation_euler = (0.0, 0.0, 0.0)
                pb[bone_name].keyframe_insert(data_path="rotation_euler", frame=f)

        # Keep pelvis planted so feet never lift or shuffle during Idle; breathe with spine/chest/arms
        pb["pelvis"].location = (0.0, 0.0, 0.0)
        pb["pelvis"].rotation_euler = (0.0, 0.0, 0.0)
        pb["pelvis"].keyframe_insert(data_path="location", frame=f)
        pb["pelvis"].keyframe_insert(data_path="rotation_euler", frame=f)

        pb["chest"].rotation_euler = (math.radians(3.0 * s), 0.0, 0.0)
        pb["chest"].keyframe_insert(data_path="rotation_euler", frame=f)

        pb["head"].rotation_euler = (math.radians(-2.0 * s), 0.0, math.radians(2.5 * math.sin(t * 0.5)))
        pb["head"].keyframe_insert(data_path="rotation_euler", frame=f)

        for side, sgn in (("L", 1.0), ("R", -1.0)):
            pb[f"upper_arm.{side}"].rotation_euler = (math.radians(3.0 * s), 0.0, math.radians(sgn * 2.5 * s))
            pb[f"upper_arm.{side}"].keyframe_insert(data_path="rotation_euler", frame=f)

    bpy.ops.object.mode_set(mode="OBJECT")
    finalize_action(arm_obj, action)


def create_run_action(arm_obj, h: float):
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="POSE")

    action = bpy.data.actions.new("Run")
    arm_obj.animation_data_create()
    arm_obj.animation_data.action = action

    pb = arm_obj.pose.bones
    for b in pb:
        b.rotation_mode = "XYZ"
        b.location = (0.0, 0.0, 0.0)
        b.rotation_euler = (0.0, 0.0, 0.0)

    total_frames = 24
    for f in range(0, total_frames + 1, 2):
        t = 2.0 * math.pi * (f / total_frames)
        s = math.sin(t)
        c = math.cos(t)

        # Pelvis vertical bounce (2 cycles per stride) + torso counter-twist
        bounce = abs(s) * 0.045 * h
        pb["pelvis"].location = (0.0, 0.0, bounce)
        pb["pelvis"].rotation_euler = (math.radians(8.0), 0.0, math.radians(6.0 * s))
        pb["pelvis"].keyframe_insert(data_path="location", frame=f)
        pb["pelvis"].keyframe_insert(data_path="rotation_euler", frame=f)

        pb["chest"].rotation_euler = (math.radians(6.0), 0.0, math.radians(-10.0 * s))
        pb["chest"].keyframe_insert(data_path="rotation_euler", frame=f)

        pb["head"].rotation_euler = (math.radians(-6.0), 0.0, math.radians(4.0 * s))
        pb["head"].keyframe_insert(data_path="rotation_euler", frame=f)

        # Alternating legs & opposite arms
        for side, phase_sgn in (("L", 1.0), ("R", -1.0)):
            leg_swing = math.sin(t if phase_sgn > 0 else t + math.pi)
            knee_bend = max(0.0, -math.cos(t if phase_sgn > 0 else t + math.pi)) * 55.0 + 10.0

            pb[f"thigh.{side}"].rotation_euler = (math.radians(36.0 * leg_swing), 0.0, 0.0)
            pb[f"thigh.{side}"].keyframe_insert(data_path="rotation_euler", frame=f)

            pb[f"shin.{side}"].rotation_euler = (math.radians(-knee_bend), 0.0, 0.0)
            pb[f"shin.{side}"].keyframe_insert(data_path="rotation_euler", frame=f)

            pb[f"foot.{side}"].rotation_euler = (math.radians(15.0 * leg_swing), 0.0, 0.0)
            pb[f"foot.{side}"].keyframe_insert(data_path="rotation_euler", frame=f)

            # Opposite arm swing
            arm_swing = -leg_swing
            pb[f"upper_arm.{side}"].rotation_euler = (math.radians(34.0 * arm_swing), 0.0, 0.0)
            pb[f"upper_arm.{side}"].keyframe_insert(data_path="rotation_euler", frame=f)

            elbow_bend = 32.0 + max(0.0, arm_swing) * 28.0
            pb[f"lower_arm.{side}"].rotation_euler = (math.radians(elbow_bend), 0.0, 0.0)
            pb[f"lower_arm.{side}"].keyframe_insert(data_path="rotation_euler", frame=f)

    bpy.ops.object.mode_set(mode="OBJECT")
    finalize_action(arm_obj, action)


def main():
    in_glb, out_glb, profile = parse_args()
    if not in_glb.is_file():
        raise FileNotFoundError(f"Input .glb not found: {in_glb}")

    bpy.context.scene.render.fps = 30
    clear_scene()
    mesh_obj = import_and_join_mesh(in_glb)
    metrics = measure_mesh_slices(mesh_obj, profile=profile)
    print(f"[blender_autorig] Measured mesh height={metrics['height']:.3f}m, sh_hw={metrics['shoulder_hw']:.3f}m")

    arm_obj = build_humanoid_armature(metrics)
    bind_mesh_to_armature(mesh_obj, arm_obj)

    create_idle_action(arm_obj, metrics["height"])
    create_run_action(arm_obj, metrics["height"])

    out_glb.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(
        filepath=str(out_glb),
        export_format="GLB",
        export_skins=True,
        export_animations=True,
        export_animation_mode="ACTIONS",
        export_anim_single_armature=True,
        export_bake_animation=True,
    )
    verify_glb_animations(out_glb, ("Idle", "Run"))
    print(f"[blender_autorig] Exported rigged+animated GLB -> {out_glb} ({out_glb.stat().st_size} bytes)")

    # Also export FBX alongside canonical GLB so UE 5.6 Interchange imports
    # SkeletalMesh + embedded PBR textures + all AnimSequences (Idle/Run) cleanly.
    # Ensure every packed texture has a real .png file & extension so UE5's
    # InterchangeFbxTranslator resolves TextureTranslator with 0 errors.
    out_fbx = out_glb.with_suffix(".fbx")
    stem = out_glb.stem
    for idx, img in enumerate(bpy.data.images):
        if img.size[0] == 0 or img.size[1] == 0:
            continue
        tex_path = out_glb.parent / f"{stem}_tex_{idx}.png"
        img.filepath_raw = str(tex_path)
        img.file_format = "PNG"
        img.save()
        img.filepath = str(tex_path)
        img.name = tex_path.name

    bpy.ops.export_scene.fbx(
        filepath=str(out_fbx),
        use_mesh_modifiers=True,
        add_leaf_bones=False,
        bake_anim=True,
        bake_anim_use_all_bones=True,
        bake_anim_use_nla_strips=False,
        bake_anim_use_all_actions=True,
        bake_anim_force_startend_keying=True,
        path_mode="COPY",
        embed_textures=True,
    )
    print(f"[blender_autorig] Exported rigged+animated FBX -> {out_fbx} ({out_fbx.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
