import bpy
import bmesh
import math
import mathutils
from mathutils import kdtree
from mathutils import bvhtree
import re
import os
import shutil
import time
import numpy as np
import functools
import heapq
addon_path = os.path.dirname(os.path.abspath(__file__))
from .PyVMF import new_vmf, Solid, Side

bl_info = {
    "name": "Source Engine Collision Tools",
    "description": "Quickly generate and optimize collision models for use in Source Engine",
    "author": "Theanine3D",
    "version": (3, 3, 0),
    "blender": (4, 2, 0),
    "category": "Mesh",
    "location": "3D Viewport -> Sidebar (N) -> Collision",
    "support": "COMMUNITY"
}

# PROPERTY DEFINITIONS


# Options of the path settings. They accept paths that are relative to the .blend file ("//").
# Blender 4.5 and later draw such a path in red if the property does not declare this
PATH_OPTIONS = {'PATH_SUPPORTS_BLEND_RELATIVE'} if bpy.app.version >= (4, 5, 0) else set()


class SrcEngCollProperties(bpy.types.PropertyGroup):
    Dissolve: bpy.props.BoolProperty(
        name="Dissolve",
        description="If enabled, the resulting collision mesh is much more optimized, but also potentially less accurate. If you prefer accuracy over optimization, disable this",
        default=True)
    Post_Merge: bpy.props.BoolProperty(
        name="Post-Merge",
        description="Can dramatically reduce the hull count for smaller or individual props. Leave this disabled if you're generating collision for entire rooms, levels, or any objects with interior cavities",
        default=False
        )
    Decimate_Ratio: bpy.props.FloatProperty(
        name="Decimate Ratio",
        subtype="FACTOR",
        description="At 1.0, decimation is disabled. Lower value = stronger decimation, resulting in less accurate but more performant collision mesh. Note: Decimation reduces effectiveness of Merge Adjacent Similars",
        max=1.0,
        min=0.0,
        default=1
        )
    Fracture_Target: bpy.props.IntProperty(
        name="Fracture Target",
        subtype="UNSIGNED",
        description="This setting is used to limit how many hulls are generated via Fracture",
        soft_max=32,
        min=2,
        default=4
        )
    Fracture_Gap: bpy.props.FloatProperty(
        name="Gap Width",
        subtype="FACTOR",
        description="How large or small the gap between hulls should be. Used only by the Fracture generation method",
        soft_max=1,
        min=0,
        default=0.01
        )
    Extrusion_Modifier: bpy.props.FloatProperty(
        name="Extrude Factor",
        description="The setting affects the extrusion of each hull. Default will work in most cases",
        min=0.001,
        soft_max=200.0,
        default=40.0
        )
    Merge_Distance: bpy.props.FloatProperty(
        name="Merge Distance",
        description="A value higher than zero will cause close-together vertices to merge, resulting in a more performant (but potentially less accurate) collision mesh",
        min=0.0001,
        soft_max=1,
        default=0.0001
        )
    Similar_Factor: bpy.props.FloatProperty(
        name="Similar Factor",
        subtype="PERCENTAGE",
        description="Percentage of similarity between hulls that is required in order for them to be merged together. At the default setting, hulls must be 90 percent similar in order to be merged",
        min=50,
        max=100,
        default=90
        )
    Thin_Threshold: bpy.props.FloatProperty(
        name="Thin Threshold",
        subtype="PERCENTAGE",
        description="The threshold to use when processing thin hulls. At the default setting, a hull is considered thin if its volume is lower than 1 percent of the average volume of all hulls in the object",
        min=0.01,
        max=50,
        default=1
        )
    Thin_Mode: bpy.props.EnumProperty(
        items= [
                ("find", "Find", "Finds thin hulls, based on the Thin Threshold setting. The hulls are highlighted in Edit Mode, without any modification"),
                ("merge", "Merge", "Merges thin hulls with adjacent hulls (if any), based on the Thin Threshold setting"),
                ("remove", "Remove", "Removes thin hulls, based on the Thin Threshold setting")
                ],
        name="Mode",
        description="The method of action to use when processing thin hulls in the selected object(s)",
        default="find"
        )
    QC_Folder: bpy.props.StringProperty(
        options=PATH_OPTIONS,
        name="QC Folder",
        subtype="DIR_PATH",
        description="Full path of the folder in which to save the generated QCs",
        default="//export/phys/",
        maxlen=1024
        )
    QC_Src_Models_Dir: bpy.props.StringProperty(
        name="Models Path",
        description="Path of the folder where your compiled models are stored in the Source Engine game directory. This is the $modelname path from your QC files, but without the model filename/extension at the end. Must end with a trailing slash '/'",
        default="mymodels/",
        maxlen=1024
        )
    QC_Src_Mats_Dir: bpy.props.StringProperty(
        name="Materials Path",
        description="Path of the folder where your VMT and VTF files are stored in the Source Engine game directory. This is the $cdmaterials path from your QC files.  Must end with a trailing slash '/'",
        default="models/mymodels/",
        maxlen=1024
        )
    QC_SurfaceProp: bpy.props.StringProperty(
        name="Surface Property",
        description="The $surfaceprop setting to assign in the generated QC files. Can be left to default if you don't care about the type of footstep sounds that play when players walk on this collision",
        default="default",
        maxlen=40
        )
    VMF_File: bpy.props.StringProperty(
        options=PATH_OPTIONS,
        name="VMF File",
        subtype="FILE_PATH",
        description="Path of the VMF map file, created in Hammer or some other mapping tool' ",
        default="",
        maxlen=1024
        )
    VMF_Remove: bpy.props.BoolProperty(
        name="Remove Mode",
        description="If enabled, the 'Update VMF' button will REMOVE partitioned ('_phys_part_') collision models from the VMF along with their corresponding entity (ie. prop_static). Can't be undone. Keep a backup VMF just in case",
        default=False
        )
    VMF_Export_Dir: bpy.props.StringProperty(
        options=PATH_OPTIONS,
        name="Export to",
        subtype='DIR_PATH',
        description="Folder where exported hulls will be saved as Hammer brush .VMF files",
        default=""
        )
    VMF_Texture: bpy.props.EnumProperty(
        items= [
                ("tools/toolsnodraw", "NODRAW", "Solid / Not rendered"),
                ("tools/toolsinvisible", "INVISIBLE", "Solid / Not rendered"),
                ("tools/toolstrigger", "TRIGGER", "Not solid / Trigger"),
                ("tools/toolsblack", "BLACK", "Solid / Rendered / Not affected by light"),
                ("tools/toolswhite", "WHITE", "Solid / Rendered / Not affected by light"),
                ("tools/toolsblocklight", "BLOCKLIGHT", "Not solid / Not rendered / Blocks light"),
                ],
        name="Brush Texture",
        description="The texture to apply to brushes exported as VMF",
        default="tools/toolsnodraw"
        )
    Bisect_Gap: bpy.props.FloatProperty(
        name="Gap Width",
        subtype="FACTOR",
        description="How big the gap should be between bisected sections. Used only by the Bisection generator",
        min=0.001,
        max=.3,
        default=.01
        )
    Bisections: bpy.props.IntProperty(
        name="Bisections",
        subtype="UNSIGNED",
        description="How many times should the model be bisected along the middle by the Bisection generator",
        soft_max=32,
        min=2,
        default=4
        )
    Bisect_Mode: bpy.props.EnumProperty(
        items= [
                ("xy", "Sides", "Slices the model with horizontal planes, stacked along the Z axis, resulting in horizontally flat hulls"),
                ("z", "Top/Bottom", "Slices the model with vertical planes, stacked along the Y axis, resulting in vertical hulls"),
                ("xyz", "Hybrid", "A blend of the above two options, resulting in cuts along all axes"),
                ],
        name="Mode",
        description="The method used when bisecting the model to generate the hulls",
        default="xy"
        )
    Split_Increment: bpy.props.IntProperty(
        name="Split Increment",
        subtype="UNSIGNED",
        description="Some versions of Source Engine have a higher or lower limit than the default of 32 hulls per collision mesh. If you're not sure, just use the default setting",
        soft_max=40,
        min=2,
        default=32
        )
    Inside_Mode: bpy.props.EnumProperty(
        items= [
                ("find", "Find", "Finds hulls that are mostly or entirely inside another hull, or covered by several other hulls together. The hulls are highlighted in Edit Mode, without any modification"),
                ("remove", "Remove", "Removes hulls that are mostly or entirely inside another hull, or covered by several other hulls together. Of identical hulls, one is kept"),
                ],
        name="Mode",
        description="The method of action to use when processing inside hulls in the selected object(s)",
        default="find"
        )
    Strength_Threshold: bpy.props.FloatProperty(
        name="Strength Threshold",
        description="How strong a weight must be in order to be included for collision. A higher value will result in fewer hulls, while a lower value will result in more",
        subtype="PERCENTAGE",
        min=20,
        max=100,
        default=40
        )
    Skip_Size: bpy.props.FloatProperty(
        name="Skip Size",
        subtype="PERCENTAGE",
        description="Any hulls smaller than this size will be omitted from the final resulting collision. This can be used to skip small body parts like finger and toes, for example. If you don't want ANY hulls to be skipped, set this to zero",
        min=0,
        max=50,
        default=1
        )
    Manual_Margin: bpy.props.FloatProperty(
        name="Margin",
        subtype="DISTANCE",
        description="Grows (positive) or shrinks (negative) the hulls made by the Manual tools by this distance. A flat selection, such as a single face, needs a positive margin to get a thickness",
        soft_min=-1.0,
        soft_max=10.0,
        default=0.0
        )
    Manual_Replace: bpy.props.BoolProperty(
        name="Replace Selected Hulls",
        description="Only used when you edit a collision mesh (_phys). If enabled, the hulls that are completely selected are removed, and the new hull takes their place. Hulls that are only partly selected are always kept",
        default=True
        )
    Unreal_Export_Dir: bpy.props.StringProperty(
        options=PATH_OPTIONS,
        name="FBX Folder",
        subtype="DIR_PATH",
        description="Folder where 'Export FBX for Unreal' saves its files. One FBX file is saved per mesh, holding the mesh and its UCX collision objects",
        default="//export/unreal/",
        maxlen=1024,
        )


# FUNCTION DEFINITIONS


def display_msg_box(message="", title="Info", icon='INFO'):
    ''' Open a pop-up message box to notify the user of something               '''
    ''' Example:                                                                '''
    ''' display_msg_box("This is a message", "This is a custom title", "ERROR") '''

    def draw(self, context):
        lines = message.split("\n")
        for line in lines:
            self.layout.label(text=line)
            print(line)

    bpy.context.window_manager.popup_menu(draw, title=title, icon=icon)


class OperatorState:
    ''' Saves the global undo preference, the 3D cursor and the transform pivot, and switches global undo off
    (the many bpy.ops calls of the operators are much faster without it). restore() puts everything back '''

    def __init__(self):
        self.edit_prefs = bpy.context.preferences.edit
        self.scene = bpy.context.scene
        self.undo = self.edit_prefs.use_global_undo
        self.cursor = self.scene.cursor.location.copy()
        self.pivot = self.scene.tool_settings.transform_pivot_point
        self.edit_prefs.use_global_undo = False

    def restore(self):
        self.edit_prefs.use_global_undo = self.undo
        self.scene.cursor.location = self.cursor
        self.scene.tool_settings.transform_pivot_point = self.pivot


def preserve_state(execute):
    ''' Decorator for operator execute methods. Switches global undo off while the operator runs, and restores
    the global undo preference, the 3D cursor and the transform pivot afterwards, even if the operator raises
    an exception or returns early '''

    @functools.wraps(execute)
    def wrapper(self, context):
        state = OperatorState()
        try:
            return execute(self, context)
        finally:
            state.restore()

    return wrapper


class LongOperation:
    ''' Mixin for operators that can take a long time. The work is written as a generator, run(self, context),
    which yields (amount done, total amount, text) between steps and returns the operator result.

    From a button, the operator runs as a modal operator: the progress is shown in the status bar and on the
    mouse cursor, and Esc requests a cancel. From a script, execute() runs everything at once.

    A cancel request sets self.cancel_requested. run() checks it after a yield and winds down cleanly, so the
    scene is never left half-processed. Work that was already finished is kept (and can be undone with Undo) '''

    cancel_after: bpy.props.IntProperty(
        name="Cancel After",
        description="For scripts and tests: request a cancel after this many progress steps. -1 disables this",
        default=-1,
        options={'HIDDEN', 'SKIP_SAVE'}
        )

    cancel_requested = False
    _job = None
    _state = None
    _timer = None

    def execute(self, context):
        self.cancel_requested = False
        state = OperatorState()
        job = self.run(context)
        steps = 0
        try:
            while True:
                try:
                    next(job)
                except StopIteration as stop:
                    result = stop.value or {'FINISHED'}
                    break
                steps += 1
                if 0 <= self.cancel_after < steps:
                    self.cancel_requested = True
        finally:
            job.close()
            state.restore()
        self._report_cancel()
        return result

    def invoke(self, context, event):
        # No window, no events: run everything at once
        if bpy.app.background or context.window is None:
            return self.execute(context)

        self.cancel_requested = False
        self._state = OperatorState()
        self._job = self.run(context)
        window_manager = context.window_manager
        self._timer = window_manager.event_timer_add(0.01, window=context.window)
        window_manager.progress_begin(0, 1000)
        window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'ESC':
            if event.value == 'PRESS' and not self.cancel_requested:
                self.cancel_requested = True
                context.workspace.status_text_set(self.bl_label + ": cancelling...")
            return {'RUNNING_MODAL'}

        # All other events are swallowed, so that nothing can change the scene while the operator works on it
        if event.type != 'TIMER':
            return {'RUNNING_MODAL'}

        # Work for a short while, then give Blender the chance to redraw and to read the keyboard
        deadline = time.perf_counter() + 0.03
        try:
            while True:
                progress = next(self._job)
                if not self.cancel_requested:
                    self._show_progress(context, progress)
                if time.perf_counter() >= deadline:
                    return {'RUNNING_MODAL'}
        except StopIteration as stop:
            self._finish(context)
            self._report_cancel()
            return stop.value or {'FINISHED'}
        except Exception:
            self._finish(context)
            raise

    def cancel(self, context):
        self._finish(context)

    def _show_progress(self, context, progress):
        done, total, text = progress
        fraction = min(max(done / total, 0.0), 1.0) if total else 0.0
        context.window_manager.progress_update(int(fraction * 1000))
        context.workspace.status_text_set(f"{self.bl_label}: {text} ({int(fraction * 100)}%)   |   Esc: cancel")

    def _finish(self, context):
        if self._timer is not None:
            context.window_manager.event_timer_remove(self._timer)
            self._timer = None
        context.window_manager.progress_end()
        context.workspace.status_text_set(None)
        if self._job is not None:
            self._job.close()
            self._job = None
        if self._state is not None:
            self._state.restore()
            self._state = None

    def _report_cancel(self):
        if self.cancel_requested:
            self.report({'WARNING'}, self.bl_label + " was cancelled. Work that was already finished is kept. Use Undo to revert it")


def group_hulls_spatially(centers, group_size):
    ''' Sorts hulls into groups of at most group_size hulls that are close together.
    centers: the center of every hull. Returns a list of groups, each a list of indices into centers.

    The hulls are cut in two along the longest side of their bounding box, again and again, until every group
    is small enough. Each cut is placed so that all groups but one are completely full. This gives the lowest
    possible amount of groups (the same amount as cutting up the list in order) '''
    group_size = max(group_size, 1)

    def split(indices):
        if len(indices) <= group_size:
            return [indices]
        spans = []
        for axis in range(3):
            values = [centers[i][axis] for i in indices]
            spans.append(max(values) - min(values))
        axis = spans.index(max(spans))
        indices = sorted(indices, key=lambda i: (centers[i][axis], i))
        group_count = -(-len(indices) // group_size)
        left_count = (group_count // 2) * group_size
        return split(indices[:left_count]) + split(indices[left_count:])

    if len(centers) == 0:
        return []
    return split(list(range(len(centers))))


# A hull counts as not convex if its volume is more than this fraction smaller than the volume of its convex hull
NONCONVEX_VOLUME_FRACTION = 0.001


def convex_hull_volume(points):
    ''' Volume of the convex hull around the points. Returns 0.0 if no hull can be made '''
    bm = bmesh.new()
    for point in points:
        bm.verts.new(point)
    try:
        result = bmesh.ops.convex_hull(bm, input=bm.verts, use_existing_faces=False)
        bmesh.ops.delete(bm, geom=list(set(result["geom_unused"] + result["geom_interior"])), context='VERTS')
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        volume = abs(bm.calc_volume(signed=True))
    except (RuntimeError, ValueError):
        volume = 0.0
    bm.free()
    return volume


def classify_hull(hull):
    ''' Checks one hull (a list of bmesh vertices that form a loose part). Face normals must be up to date.
    Returns None if the hull is a closed, convex shape, or else what is wrong with it:
    'degenerate' (not enough geometry, or flat), 'open' (holes or non-manifold edges) or 'nonconvex' '''
    faces = {face for vert in hull for face in vert.link_faces}
    edges = {edge for vert in hull for edge in vert.link_edges}
    if len(hull) < 4 or len(faces) < 4:
        return 'degenerate'
    if any(len(edge.link_faces) != 2 for edge in edges):
        return 'open'

    low = mathutils.Vector((min(v.co.x for v in hull), min(v.co.y for v in hull), min(v.co.z for v in hull)))
    high = mathutils.Vector((max(v.co.x for v in hull), max(v.co.y for v in hull), max(v.co.z for v in hull)))
    size = (high - low).length
    if size == 0.0:
        return 'degenerate'

    # Signed volume, from a fan of tetrahedrons. It is positive when the normals point outwards
    volume = 0.0
    for face in faces:
        first = face.verts[0].co - low
        for i in range(1, len(face.verts) - 1):
            volume += first.dot((face.verts[i].co - low).cross(face.verts[i + 1].co - low))
    volume /= 6.0
    if abs(volume) < 0.000001 * size ** 3:
        return 'degenerate'
    outside = 1.0 if volume > 0.0 else -1.0

    # A closed shape is convex if no face rises above the plane of a face next to it
    tolerance = 0.0001 * size
    smallest_area = 0.00000001 * size ** 2
    suspect = False
    for edge in edges:
        face_a, face_b = edge.link_faces
        if face_a.calc_area() < smallest_area or face_b.calc_area() < smallest_area:
            continue
        plane_point = edge.verts[0].co
        if any(face_a.normal.dot(vert.co - plane_point) * outside > tolerance for vert in face_b.verts) \
                or any(face_b.normal.dot(vert.co - plane_point) * outside > tolerance for vert in face_a.verts):
            suspect = True
            break
    if not suspect:
        return None

    # The plane of a very thin triangle is not reliable, and a convex hull made by Blender can have such triangles
    # where vertices lie almost in one plane. So a hull that fails the check above is compared with its own
    # convex hull. A real dent or bend makes its volume clearly smaller
    hull_volume = convex_hull_volume([vert.co for vert in hull])
    if hull_volume > 0.0 and (hull_volume - abs(volume)) <= NONCONVEX_VOLUME_FRACTION * hull_volume:
        return None
    return 'nonconvex'


def hull_color(index):
    ''' A color for hull number index. Hulls next to each other in the list get clearly different colors '''
    color = mathutils.Color()
    color.hsv = ((index * 0.61803398875) % 1.0, 0.55 + 0.35 * ((index * 7) % 3) / 2.0, 0.95)
    return (color.r, color.g, color.b, 1.0)


HULL_COLOR_ATTRIBUTE = "hull_color"
HULL_COUNT_MAX_VERTS = 200000
hull_count_cache = {}


def cached_hull_count(obj):
    ''' Hull count of a mesh object, for the panel. The mesh is only counted again when its amount of vertices,
    edges or faces has changed. Returns None for a very large mesh, which would make the interface stutter '''
    mesh = obj.data
    state = (len(mesh.vertices), len(mesh.edges), len(mesh.polygons))
    if state[0] > HULL_COUNT_MAX_VERTS:
        return None
    key = mesh.session_uid
    cached = hull_count_cache.get(key)
    if cached is not None and cached[0] == state:
        return cached[1]
    if len(hull_count_cache) > 256:
        hull_count_cache.clear()
    count = count_loose_geometry(obj)
    hull_count_cache[key] = (state, count)
    return count


def set_viewport_color_type(color_type):
    ''' Sets what the solid shading of every 3D viewport on the screen uses for color '''
    if bpy.context.screen is None:
        return
    for area in bpy.context.screen.areas:
        if area.type == 'VIEW_3D':
            area.spaces[0].shading.color_type = color_type


def get_bone_rotation_limits(armature, bone_name):
    ''' Reads the first enabled Limit Rotation constraint of a pose bone.
    Returns None if the bone has none. Otherwise returns (limits, is_local): limits holds, for the X, Y and Z
    axis, a (min, max) tuple in degrees, or None if that axis is not limited. is_local says if the constraint
    works in the local space of the bone, which is the space that Source Engine uses '''
    pose_bone = armature.pose.bones.get(bone_name) if armature is not None and armature.pose is not None else None
    if pose_bone is None:
        return None
    for constraint in pose_bone.constraints:
        if constraint.type != 'LIMIT_ROTATION' or constraint.mute:
            continue
        limits = []
        for axis in "xyz":
            if getattr(constraint, "use_limit_" + axis):
                limits.append((math.degrees(getattr(constraint, "min_" + axis)), math.degrees(getattr(constraint, "max_" + axis))))
            else:
                limits.append(None)
        return limits, constraint.owner_space in {'LOCAL', 'LOCAL_WITH_PARENT'}
    return None


def generate_QCI_lines(obj, surfaceprop, root_bone, vertex_groups, armature=None):
    ''' Lines of the ragdoll QCI file of a rigged collision mesh.

    Every vertex group is a bone with collision. If the armature is given:
    - a bone with a Limit Rotation constraint gets its $jointconstrain limits from that constraint
    - a bone that is locked on all three axes (all limits 0) can't move against its parent, so it is merged
      into its nearest parent bone with collision, with $jointmerge
    Bones without the constraint get the default limits. The root bone has no joint, so it gets no limits '''
    QCI_template = list()
    QCI_template.append(f'$surfaceprop "{surfaceprop.lower()}"\n\n\n')
    QCI_template.append(f"$collisionjoints {obj.name}" + " {\n\n")
    QCI_template.append('\t$mass 90.0\n')
    QCI_template.append('\t$inertia 2.00\n')
    QCI_template.append('\t$damping 0.01\n')
    QCI_template.append('\t$rotdamping 0.4\n')
    QCI_template.append(f'\t$rootbone "{root_bone}"\n')
    QCI_template.append('\t$animatedfriction 1 1000 0.8 0.0 0.5\n')
    QCI_template.append('\n')

    bone_names = [vg.name for vg in vertex_groups if vg]
    collision_bones = set(bone_names)
    merges = []

    for bone_name in bone_names:
        # The root bone is not connected to a parent by a joint
        if bone_name == root_bone:
            continue

        found = get_bone_rotation_limits(armature, bone_name)
        limits, is_local = found if found is not None else ([(-50.0, 50.0)] * 3, True)

        # A joint that is locked on every axis is merged into its parent
        if found is not None and all(limit is not None and abs(limit[0]) < 0.005 and abs(limit[1]) < 0.005 for limit in limits):
            parent = armature.data.bones[bone_name].parent
            while parent is not None and parent.name not in collision_bones:
                parent = parent.parent
            if parent is not None:
                merges.append((parent.name, bone_name))
                continue

        if not is_local:
            QCI_template.append(f'\t// The Limit Rotation constraint of "{bone_name}" is not in Local Space. Check these limits\n')
        for axis, limit in zip("xyz", limits):
            # An axis that the constraint leaves free can turn all the way around
            low, high = limit if limit is not None else (-180.0, 180.0)
            QCI_template.append(f'\t$jointconstrain "{bone_name}" {axis} limit {low:.2f} {high:.2f} 1.00\n')
        QCI_template.append('\n')

    for parent_name, bone_name in merges:
        QCI_template.append(f'\t$jointmerge "{parent_name}" "{bone_name}"\n')
    if merges:
        QCI_template.append('\n')

    QCI_template.append('}\n\n')
    QCI_template.append('$sequence ragdoll "ragdoll_pose" FPS 30 activity ACT_DIERAGDOLL 1')

    return QCI_template


def build_convex_bmesh(points, margin=0.0):
    ''' Returns a new bmesh with the convex hull of the points, grown or shrunk by the margin, with the
    normals pointing out. Returns None if the points don't span a volume (fewer than 4, or flat) '''
    for grow in ((margin,) if margin == 0.0 else (margin, 0.0)):
        bm = bmesh.new()
        for point in points:
            bm.verts.new(point)
        ch = bmesh.ops.convex_hull(bm, input=bm.verts, use_existing_faces=False)
        bmesh.ops.delete(
            bm,
            geom=list(set(ch["geom_unused"] + ch["geom_interior"])),
            context='VERTS')
        if len(bm.faces) < 4 or abs(bm.calc_volume(signed=False)) < 1e-12:
            bm.free()
            return None
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)

        # Points that lie on a face or on an edge of the hull are not corners. They give sliver triangles, so the
        # hull is built again from the real corners only. A corner has faces that point in three different directions
        bm.normal_update()
        smallest_area = 0.00001 * max(face.calc_area() for face in bm.faces)
        corners = []
        for vert in bm.verts:
            normals = [face.normal for face in vert.link_faces if face.calc_area() > smallest_area]
            is_corner = False
            for second in normals[1:]:
                edge_direction = normals[0].cross(second)
                if edge_direction.length > 0.00001 and any(abs(edge_direction.dot(third)) > 0.00001 for third in normals):
                    is_corner = True
                    break
            if is_corner:
                corners.append(vert.co.copy())
        if 4 <= len(corners) < len(bm.verts):
            bm.free()
            bm = bmesh.new()
            for corner in corners:
                bm.verts.new(corner)
            ch = bmesh.ops.convex_hull(bm, input=bm.verts, use_existing_faces=False)
            bmesh.ops.delete(
                bm,
                geom=list(set(ch["geom_unused"] + ch["geom_interior"])),
                context='VERTS')
            if len(bm.faces) < 4:
                bm.free()
                return None
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        if grow == 0.0:
            return bm
        # Move every vertex along its normal, then build the hull again from the moved points (second pass)
        bm.normal_update()
        points = [vert.co + vert.normal * grow for vert in bm.verts]
        bm.free()
    return None


def oriented_box(points, margin=0.0):
    ''' Returns the 8 corners of a tight box around the points. The box is rotated to fit the points, it is
    not lined up with the world axes unless that is the tightest fit.
    Returns None if the box would have no volume (a flat set of points needs a positive margin).

    Tried directions: the world axes, the main directions of the point cloud, and every face of the convex
    hull of the points. For each direction, the tightest rectangle around the points, seen from that
    direction, gives the other two sides of the box. The smallest box wins '''
    if len(points) == 0:
        return None
    points = [mathutils.Vector(point) for point in points]

    directions = [mathutils.Vector((0.0, 0.0, 1.0)), mathutils.Vector((1.0, 0.0, 0.0)), mathutils.Vector((0.0, 1.0, 0.0))]

    if len(points) >= 3:
        # Main directions of the point cloud. The smallest one is the normal of a flat selection
        coords = np.array([point[:] for point in points], dtype=np.float64)
        eigenvalues, eigenvectors = np.linalg.eigh(np.cov((coords - coords.mean(axis=0)).T))
        for column in range(3):
            direction = mathutils.Vector(eigenvectors[:, column].tolist())
            if direction.length > 0.0:
                directions.append(direction.normalized())

    hull_points = points
    hull = build_convex_bmesh(points)
    if hull is not None:
        hull_points = [vert.co.copy() for vert in hull.verts]
        seen = set()
        for face in hull.faces:
            normal = face.normal
            # A box that fits a direction also fits the opposite direction
            if (normal.x, normal.y, normal.z) < (0.0, 0.0, 0.0):
                normal = -normal
            key = (round(normal.x, 3), round(normal.y, 3), round(normal.z, 3))
            if key not in seen and normal.length > 0.0:
                seen.add(key)
                directions.append(normal.normalized())
        hull.free()
        # Enough directions for a tight fit on any shape, without getting slow on a very dense selection
        if len(directions) > 1500:
            directions = directions[:6] + directions[6::len(directions) // 1500 + 1]

    low = mathutils.Vector((min(p.x for p in hull_points), min(p.y for p in hull_points), min(p.z for p in hull_points)))
    high = mathutils.Vector((max(p.x for p in hull_points), max(p.y for p in hull_points), max(p.z for p in hull_points)))
    scale = max((high - low).length, 1e-12)

    best = None
    best_score = None
    for axis_a in directions:
        side_u = axis_a.orthogonal().normalized()
        side_v = axis_a.cross(side_u).normalized()
        flat_points = [(point.dot(side_u), point.dot(side_v)) for point in hull_points]
        angle = mathutils.geometry.box_fit_2d(flat_points)
        for turn in ((0.0, angle, -angle) if abs(angle) > 1e-7 else (0.0,)):
            axis_b = side_u * math.cos(turn) + side_v * math.sin(turn)
            axis_c = axis_a.cross(axis_b).normalized()
            axes = (axis_a, axis_b, axis_c)
            lows = [min(point.dot(axis) for point in hull_points) for axis in axes]
            highs = [max(point.dot(axis) for point in hull_points) for axis in axes]
            sizes = [highs[i] - lows[i] for i in range(3)]
            # Smallest volume first. For a flat set of points every volume is zero, so then the smallest surface wins.
            # The values are rounded, so that the first direction that was tried (a world axis) wins a tie
            score = (round(sizes[0] * sizes[1] * sizes[2] / scale ** 3, 7),
                     round((sizes[0] * sizes[1] + sizes[1] * sizes[2] + sizes[0] * sizes[2]) / scale ** 2, 7))
            if best_score is None or score < best_score:
                best_score = score
                best = (axes, lows, highs)

    axes, lows, highs = best
    lows = [value - margin for value in lows]
    highs = [value + margin for value in highs]
    if any(highs[i] - lows[i] <= 1e-6 * max(scale, 1.0) for i in range(3)):
        return None

    corners = []
    for a in (lows[0], highs[0]):
        for b in (lows[1], highs[1]):
            for c in (lows[2], highs[2]):
                corners.append(axes[0] * a + axes[1] * b + axes[2] * c)
    return corners


def build_manual_shape(points, shape, margin):
    ''' Returns a bmesh with one new hull around the points: their convex hull ('HULL') or their oriented box ('BOX').
    Returns None if the points don't span a volume '''
    if shape == 'BOX':
        corners = oriented_box(points, margin)
        if corners is None:
            return None
        return build_convex_bmesh(corners)
    return build_convex_bmesh(points, margin)


def bmesh_add_hull(target_bm, hull_bm, matrix, deform_group=None):
    ''' Copies a hull into the target bmesh, transformed by the matrix. The faces are smooth shaded, like the
    hulls of the generators. If deform_group (a vertex group index) is given, the hull is fully weighted to it.
    Returns the new vertices '''
    deform_layer = None
    if deform_group is not None:
        deform_layer = target_bm.verts.layers.deform.verify()
    vert_map = {}
    for vert in hull_bm.verts:
        new_vert = target_bm.verts.new(matrix @ vert.co)
        if deform_layer is not None:
            new_vert[deform_layer][deform_group] = 1.0
        vert_map[vert] = new_vert
    flip = matrix.determinant() < 0.0
    for face in hull_bm.faces:
        new_face = target_bm.faces.new([vert_map[vert] for vert in face.verts])
        new_face.smooth = True
        if flip:
            new_face.normal_flip()
    return list(vert_map.values())


def strongest_vertex_group(weights):
    ''' weights: a dictionary of vertex group name to summed weight. Returns the name with the highest sum, or None '''
    weights = {name: weight for name, weight in weights.items() if weight > 0.0}
    if not weights:
        return None
    return sorted(weights.items(), key=lambda item: (-item[1], item[0]))[0][0]


def add_vertex_weights(weights, obj, vert, deform_layer):
    ''' Adds the weights of one bmesh vertex to the dictionary, by vertex group name '''
    if deform_layer is None:
        return
    for group_index, weight in vert[deform_layer].items():
        if group_index < len(obj.vertex_groups):
            name = obj.vertex_groups[group_index].name
            weights[name] = weights.get(name, 0.0) + weight


def get_manual_phys_object(source_obj, replace_existing=False):
    ''' Returns the collision mesh that the Manual tools add to, for a visual mesh. It is named and placed like
    the output of the generators: <name>_phys, in its own collection inside 'Collision Models', with the origin
    on the origin of the visual mesh. It is created if it doesn't exist yet.
    If replace_existing is enabled, an existing collision mesh is emptied first '''
    base_name = source_obj.name.lower().strip().replace(" ", "_")
    phys_name = base_name + "_phys"
    obj_phys = bpy.data.objects.get(phys_name)
    if obj_phys is not None and obj_phys.type != 'MESH':
        obj_phys = None

    root_collection = get_root_collection()
    if obj_phys is None:
        obj_phys = bpy.data.objects.new(phys_name, bpy.data.meshes.new(phys_name))
        obj_phys.location = source_obj.matrix_world.translation
        assign_phys_material(obj_phys)
        collection_phys = get_phys_collection(phys_name, root_collection)
        collection_phys.objects.link(obj_phys)
        sanitize_names(source_obj, obj_phys, collection_phys)
        bpy.context.view_layer.update()
    elif replace_existing:
        obj_phys.data.clear_geometry()

    return obj_phys


def get_target_vertex_group(obj_phys, group_name, source_obj):
    ''' Index of the vertex group with this name in the collision mesh. It is created if it is missing. A collision
    mesh that gets its first vertex group is parented to the armature of the visual mesh, which the ragdoll
    QCI needs. Returns None if group_name is None '''
    if group_name is None:
        return None
    group = obj_phys.vertex_groups.get(group_name)
    if group is None:
        group = obj_phys.vertex_groups.new(name=group_name)
    armature = find_armature(source_obj)
    if armature is not None and obj_phys.parent is None and obj_phys != armature:
        bpy.context.view_layer.update()
        world_matrix = obj_phys.matrix_world.copy()
        obj_phys.parent = armature
        obj_phys.matrix_world = world_matrix
        bpy.context.view_layer.update()
    return group.index


def manual_shape_from_selection(operator, shape):
    ''' Shared code of 'Hull from Selection' and 'Box from Selection'. Returns the operator result '''
    scene_props = bpy.context.scene.SrcEngCollProperties
    margin = scene_props.Manual_Margin
    obj = bpy.context.edit_object

    if obj is None or obj.type != 'MESH' or obj.mode != 'EDIT':
        display_msg_box(
            "A mesh object must be in Edit Mode, with the vertices selected that the new hull should wrap around.", "Info", "INFO")
        return {'CANCELLED'}

    edit_objects = [o for o in bpy.context.objects_in_mode_unique_data if o.type == 'MESH']
    if obj not in edit_objects:
        edit_objects.append(obj)

    # The selected vertices of every object in Edit Mode, in world space, and their vertex weights
    points = []
    weights = {}
    for edit_obj in edit_objects:
        bm = bmesh.from_edit_mesh(edit_obj.data)
        deform_layer = bm.verts.layers.deform.active
        for vert in bm.verts:
            if vert.select and not vert.hide:
                points.append(edit_obj.matrix_world @ vert.co)
                add_vertex_weights(weights, edit_obj, vert, deform_layer)

    if len(points) < (3 if shape == 'BOX' else 4):
        display_msg_box(
            "Not enough vertices are selected. Select the vertices that the new hull should wrap around.", "Info", "INFO")
        return {'CANCELLED'}

    hull_bm = build_manual_shape(points, shape, margin)
    if hull_bm is None:
        display_msg_box(
            "The selection is flat, so the new hull would have no volume.\nSelect more vertices, or set a positive Margin to give it a thickness.", "Info", "INFO")
        return {'CANCELLED'}

    # A collision mesh gets the new hull itself. A visual mesh gets it in its collision mesh
    editing_phys = "_phys" in obj.name
    obj_phys = obj if editing_phys else get_manual_phys_object(obj)
    group_index = get_target_vertex_group(obj_phys, strongest_vertex_group(weights), obj)
    to_local = obj_phys.matrix_world.inverted_safe()
    removed_count = 0

    if obj_phys in edit_objects:
        bm = bmesh.from_edit_mesh(obj_phys.data)

        if editing_phys and scene_props.Manual_Replace:
            replaced = [hull for hull in bmesh_get_hull_islands(bm) if all(vert.select and not vert.hide for vert in hull)]
            removed_count = len(replaced)
            if replaced:
                bmesh.ops.delete(bm, geom=[vert for hull in replaced for vert in hull], context='VERTS')

        for face in bm.faces:
            face.select = False
        for edge in bm.edges:
            edge.select = False
        for vert in bm.verts:
            vert.select = False
        new_verts = bmesh_add_hull(bm, hull_bm, to_local, group_index)
        for vert in new_verts:
            vert.select = True
        bm.select_flush(True)
        bm.normal_update()
        bmesh.update_edit_mesh(obj_phys.data)
    else:
        bm = bmesh.new()
        bm.from_mesh(obj_phys.data)
        bmesh_add_hull(bm, hull_bm, to_local, group_index)
        bm.to_mesh(obj_phys.data)
        bm.free()
        obj_phys.data.update()

    vertex_count = len(hull_bm.verts)
    hull_bm.free()

    message = f"Added a {'box' if shape == 'BOX' else 'hull'} with {vertex_count} vertices to {obj_phys.name}."
    if removed_count > 0:
        message += f" It replaces {removed_count} hull(s)."
    operator.report({'INFO'}, message)
    return {'FINISHED'}


# Recommended Settings

MEASURE_SAMPLES = 2000
NEARLY_CONVEX = 0.85


def distance_behind(tree, origin, direction, diagonal):
    ''' Distance from a point on the surface to the first face in the given direction. Returns None if there is
    nothing, or if the face is so close that it must be a duplicate of the surface itself '''
    location, _normal, _index, distance = tree.ray_cast(origin + direction * (diagonal * 0.00001), direction)
    if location is None or distance < diagonal * 0.0001:
        return None
    return distance


def world_mesh_bmesh(obj):
    ''' Returns a new bmesh of the object as the generators see it: with modifiers applied, in world space.
    The caller must free it '''
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated_obj = obj.evaluated_get(depsgraph)
    evaluated_mesh = evaluated_obj.to_mesh()
    bm = bmesh.new()
    bm.from_mesh(evaluated_mesh)
    evaluated_obj.to_mesh_clear()
    bm.transform(obj.matrix_world)
    if obj.matrix_world.determinant() < 0:
        # A mirrored object. The transform turned the faces inside out
        bmesh.ops.reverse_faces(bm, faces=bm.faces)
    bm.normal_update()
    return bm


def percentile(sorted_values, fraction):
    ''' Value at the given fraction (0 to 1) of a sorted list '''
    index = int(round(fraction * (len(sorted_values) - 1)))
    return sorted_values[min(max(index, 0), len(sorted_values) - 1)]


def estimate_face_hulls(bm, merge_distance, dissolve):
    ''' Roughly how many hulls Generate Collision from Faces makes: the number of faces that are left after the
    same cleanup. Returns (faces, triangles). At a Decimate Ratio of 1 every face becomes a hull. Below 1, the
    decimation works on triangles and leaves triangles, so the hull count is the ratio times the triangle count.
    This changes the bmesh '''
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=merge_distance)
    if dissolve:
        try:
            bmesh.ops.join_triangles(bm, faces=bm.faces, cmp_seam=True, cmp_sharp=True, cmp_materials=True,
                                     angle_face_threshold=0.698132, angle_shape_threshold=0.698132)
        except (TypeError, RuntimeError):
            pass
        bmesh.ops.dissolve_limit(bm, angle_limit=0.0872665, verts=bm.verts, edges=bm.edges, delimit={'NORMAL'})
    bmesh.ops.connect_verts_concave(bm, faces=bm.faces)
    bmesh.ops.planar_faces(bm, faces=bm.faces, iterations=20, factor=1.0)
    bmesh.ops.connect_verts_nonplanar(bm, angle_limit=0.0872665, faces=bm.faces)
    return len(bm.faces), sum(len(face.verts) - 2 for face in bm.faces)


def estimated_hull_count(infos, decimate_ratio):
    ''' Estimated hull count of Generate Collision from Faces for measured objects, at a Decimate Ratio '''
    if decimate_ratio >= 1.0:
        return sum(info["face_hulls"] for info in infos)
    return sum(max(info["loose_parts"], int(round(info["face_triangles"] * decimate_ratio))) for info in infos)


def measure_object(obj, convexity=True):
    ''' Measures a mesh object for Recommended Settings. Everything is measured the way the
    generators see the object: with modifiers and in world space. Returns None if the object has no faces.

    largest, dimensions: size of the bounding box
    edge_length: average length of the edges
    thickness, thickness_mid: how thick the thin areas of the object are (10th percentile), and how thick it
               typically is (median over the surface area). Rays are shot from the faces into the object, and the
               distance to the other side is taken
    hit_fraction: share of those rays that found another side. Low for open meshes, such as a room or a terrain
    With convexity enabled, also:
    thickness_high: how thick the thick areas are (90th percentile)
    closed: every edge joins exactly two faces
    convexity: volume / volume of the convex hull. 1 for a convex object. Zero or below for an open mesh, or for
               a mesh whose faces point inward (a room)
    loose_parts, rigged
    face_hulls, face_triangles: faces and triangles that are left after the cleanup of Generate Collision from
               Faces. See estimate_face_hulls '''
    bm = world_mesh_bmesh(obj)
    faces = [face for face in bm.faces if face.calc_area() > 0.0 and face.normal.length_squared > 0.0]
    if not faces:
        bm.free()
        return None

    lows = [min(vert.co[axis] for vert in bm.verts) for axis in range(3)]
    highs = [max(vert.co[axis] for vert in bm.verts) for axis in range(3)]
    dimensions = sorted(highs[axis] - lows[axis] for axis in range(3))
    largest = dimensions[2]
    diagonal = math.sqrt(sum(d * d for d in dimensions))
    info = {"dimensions": dimensions, "largest": largest, "thickness": 0.0, "thickness_mid": 0.0, "thickness_high": 0.0,
            "hit_fraction": 0.0, "edge_length": sum(edge.calc_length() for edge in bm.edges) / len(bm.edges)}

    # Thickness: from just below the middle of a face, to whatever is behind it
    tree = bvhtree.BVHTree.FromBMesh(bm)
    distances = []
    by_area = []
    samples = faces[::max(1, len(faces) // MEASURE_SAMPLES)]
    for face in samples:
        distance = distance_behind(tree, face.calc_center_median(), -face.normal, diagonal)
        if distance is not None:
            distances.append(distance)
            by_area.append((distance, face.calc_area()))
    if distances:
        distances.sort()
        info["thickness"] = percentile(distances, 0.1)
        # Typical thickness: the median over the surface area. A plate has two large faces and four small ones.
        # Counted by face it would be as thick as it is wide
        by_area.sort()
        half = 0.5 * sum(area for distance, area in by_area)
        for distance, area in by_area:
            half -= area
            if half <= 0.0:
                info["thickness_mid"] = distance
                break
        info["thickness_high"] = percentile(distances, 0.9)
        info["hit_fraction"] = len(distances) / len(samples)

    if convexity:
        info["closed"] = len(bm.edges) > 0 and all(edge.is_manifold for edge in bm.edges)
        info["convexity"] = 0.0
        if info["closed"]:
            hull_volume = convex_hull_volume([vert.co for vert in bm.verts[::max(1, len(bm.verts) // 20000)]])
            if hull_volume > 0.0:
                info["convexity"] = bm.calc_volume(signed=True) / hull_volume

        info["loose_parts"] = len(bmesh_get_hull_islands(bm))
        info["rigged"] = find_armature(obj) is not None and len(obj.vertex_groups) > 0
        # This changes the bmesh, so it comes last
        scene_props = bpy.context.scene.SrcEngCollProperties
        info["face_hulls"], info["face_triangles"] = estimate_face_hulls(bm, scene_props.Merge_Distance, scene_props.Dissolve)

    bm.free()
    return info

def auto_extrude_distance(info):
    ''' Extrude Factor for an object that was measured with measure_object.
    The base is 7 percent of the average edge length. If the object is typically thinner than twice that, half of
    its typical (median) thickness is used instead, so that the hulls don't poke out of the other side. The result
    is never below 1 percent of the largest dimension: hulls that are paper thin are not accepted by Source '''
    distance = 0.07 * info["edge_length"]
    if info["hit_fraction"] >= 0.2:
        distance = min(distance, 0.5 * info["thickness_mid"])
    return max(distance, 0.01 * info["largest"], 0.001)

def auto_fracture_gap(info):
    ''' Gap Width of the Fracture generator for a measured object: average edge length / 522.507 '''
    return info["edge_length"] / 100


def format_setting(value):
    if isinstance(value, bool):
        return "on" if value else "off"
    return "%.4g" % value


def recommend_settings(objs):
    ''' Works out the recommended settings for the mesh objects. Returns (values, lines): the values by property
    name, and the lines of the report for the console. Returns (None, lines) if nothing could be measured.
    With several objects, the values fit the thinnest and smallest one '''
    scene_props = bpy.context.scene.SrcEngCollProperties
    infos = [info for info in (measure_object(obj) for obj in objs) if info is not None]
    if not infos:
        return None, ["The selected objects have no faces."]

    # Post-Merge turns every connected piece into one hull. That only fits pieces that are nearly convex
    nearly_convex = all(info["closed"] and info["convexity"] >= NEARLY_CONVEX for info in infos)
    values = {
        "Extrusion_Modifier": min(auto_extrude_distance(info) for info in infos),
        "Post_Merge": nearly_convex,
        "Fracture_Gap": min(auto_fracture_gap(info) for info in infos),
    }

    lines = [f"Measured {len(infos)} object(s), with modifiers and scale applied."]
    labels = {"Extrusion_Modifier": "Extrude Factor", "Post_Merge": "Post-Merge", "Fracture_Gap": "Fracture Gap Width"}
    for name, value in values.items():
        lines.append(f"- {labels[name]}: {format_setting(getattr(scene_props, name))} -> {format_setting(value)}")

    loose_parts = sum(info["loose_parts"] for info in infos)
    estimate = loose_parts if nearly_convex else estimated_hull_count(infos, scene_props.Decimate_Ratio)
    parts = math.ceil(estimate / scene_props.Split_Increment)
    lines.append(f"- Generate from Faces: about {estimate} hull(s), {parts} part(s) after Split Up.")
    lines.append(f"- Fracture: up to {loose_parts * scene_props.Fracture_Target} hull(s).")

    if any(info["rigged"] for info in infos):
        lines.append("- Suggestion: a rigged mesh is selected. Use the Rigged generator for it.")
    elif nearly_convex:
        lines.append("- Suggestion: nearly convex. Generate from Faces with Post-Merge gives one hull per piece.")
    elif all(info["hit_fraction"] < 0.2 for info in infos):
        lines.append("- Suggestion: open mesh (room or terrain). Use Generate from Faces, without Post-Merge.")
    if len(infos) > 1:
        lines.append("- The values fit the thinnest and smallest object.")
    elif any(info["thickness_high"] > 4.0 * info["thickness"] > 0.0 for info in infos):
        lines.append("- The thickness varies a lot. One Extrude Factor is shallow for the thick areas.")
    return values, lines

def unreal_base_name(name):
    ''' Name of the visual mesh that a collision object belongs to: wall_phys_part_001 or UCX_wall_03 give wall '''
    if name.startswith("UCX_"):
        return re.sub(r'_\d+$', '', name[4:])
    return re.sub(r'_phys(_part_\d+)?$', '', name)


def find_ucx_objects(base_name):
    ''' All UCX collision objects of a mesh, in order of their number '''
    pattern = re.compile("UCX_" + re.escape(base_name) + r"_(\d+)")
    found = []
    for obj in bpy.data.objects:
        match = pattern.fullmatch(obj.name)
        if match is not None and obj.type == 'MESH':
            found.append((int(match.group(1)), obj))
    return [obj for number, obj in sorted(found, key=lambda entry: entry[0])]


def find_layer_collection(layer_collection, collection):
    ''' Recursively finds the view layer's LayerCollection for the given collection. Returns None if it isn't in the view layer '''
    if layer_collection.collection == collection:
        return layer_collection
    for child in layer_collection.children:
        found = find_layer_collection(child, collection)
        if found is not None:
            return found
    return None


def get_root_collection(create=True):
    ''' Returns the 'Collision Models' collection, making sure it isn't excluded from the view layer.
    If create is enabled, the collection is created and/or linked into the current scene when needed.
    Otherwise, returns None if the collection doesn't exist '''
    root_collection = bpy.data.collections.get("Collision Models")
    if root_collection is None:
        if not create:
            return None
        root_collection = bpy.data.collections.new("Collision Models")
        bpy.context.scene.collection.children.link(root_collection)

    layer_collection = find_layer_collection(bpy.context.view_layer.layer_collection, root_collection)
    if layer_collection is None and create:
        # The collection exists, but not in this scene
        bpy.context.scene.collection.children.link(root_collection)
        layer_collection = find_layer_collection(bpy.context.view_layer.layer_collection, root_collection)
    if layer_collection is not None:
        layer_collection.exclude = False

    return root_collection


def move_to_collection(obj, target_collection):
    ''' Links the object to the target collection, and unlinks it from every other collection '''
    if obj.name not in target_collection.objects.keys():
        target_collection.objects.link(obj)
    for c in list(obj.users_collection):
        if c != target_collection:
            c.objects.unlink(obj)


def find_armature(obj):
    ''' Returns the armature that the object is rigged to, either by parenting or by an Armature modifier. Otherwise, returns None '''
    if obj.parent is not None and obj.parent.type == "ARMATURE":
        return obj.parent
    for modifier in obj.modifiers:
        if modifier.type == "ARMATURE" and modifier.object is not None:
            return modifier.object
    return None


def point_inside_planes(point, planes, tolerance=0.0):
    ''' Checks if a point is behind every plane in a list of (normal, point on plane) tuples - ie. inside a convex hull '''
    for normal, plane_point in planes:
        if normal.dot(point - plane_point) > tolerance:
            return False
    return True


def point_behind_planes(point, planes, tolerance=0.0):
    ''' Same check as point_inside_planes, for planes stored as (normal, offset) tuples, where offset is
    normal.dot(point on plane). Faster when the same planes are tested against many points '''
    for normal, offset in planes:
        if normal.dot(point) - offset > tolerance:
            return False
    return True


def dedupe_coplanar_triangles(triangles):
    ''' A brush side is an infinite plane, so a brush only needs one triangle per plane. For every plane,
    keeps only the largest triangle, and drops zero-area triangles entirely '''
    planes = {}
    for triangle in triangles:
        normal = (triangle[1] - triangle[0]).cross(triangle[2] - triangle[0])
        area = normal.length
        if area < 0.000001:
            continue
        normal = normal / area
        key = (round(normal.x, 3), round(normal.y, 3), round(normal.z, 3), round(normal.dot(triangle[0]), 1))
        if key not in planes or area > planes[key][0]:
            planes[key] = (area, triangle)
    return [triangle for area, triangle in planes.values()]


VMF_BLOCK_REGEX = re.compile(r'^[a-z_]+\n\{\n.*?^\}(?:\n|\Z)', re.IGNORECASE | re.MULTILINE | re.DOTALL)
VMF_MODEL_REGEX = re.compile(r'"model"\s*"([^"]+)"', re.IGNORECASE)
VMF_ORIGIN_REGEX = re.compile(r'"origin"\s*"([^"]*)"', re.IGNORECASE)
VMF_ANGLES_REGEX = re.compile(r'"angles"\s*"([^"]*)"', re.IGNORECASE)
VMF_ID_REGEX = re.compile(r'^\t"id" "\d+"\n', re.MULTILINE)


def vmf_model_name(entity_text):
    ''' Returns the lowercase model filename (no folder, no extension) of a VMF entity, or None if it has no model '''
    model = VMF_MODEL_REGEX.search(entity_text)
    if model is None:
        return None
    filename = model.group(1).replace("\\", "/").split("/")[-1]
    return os.path.splitext(filename)[0].lower()


def vmf_remove_blocks(contents, should_remove):
    ''' Removes every top-level VMF block for which should_remove(block text) is True. Everything else in the
    file is kept exactly as it was. Returns the new contents and the number of blocks removed '''
    kept = []
    last_end = 0
    removed_count = 0
    for block in VMF_BLOCK_REGEX.finditer(contents):
        if should_remove(block.group()):
            kept.append(contents[last_end:block.start()])
            last_end = block.end()
            removed_count += 1
    kept.append(contents[last_end:])
    return "".join(kept), removed_count


def write_vmf_safely(vmf_path, contents):
    ''' Saves a backup of the existing VMF (.bak), then replaces the VMF in a single step, so that a failed
    write can never leave behind a half-written map file '''
    shutil.copy2(vmf_path, vmf_path + ".bak")
    temp_path = vmf_path + ".tmp"
    with open(temp_path, 'w') as temp_file:
        temp_file.write(contents)
    os.replace(temp_path, vmf_path)


def get_phys_collection(name, root_collection):
    ''' Returns the collection that holds one collision model. It is created inside the root collection if it doesn't exist yet '''
    name = name.lower()
    collection = bpy.data.collections.get(name)
    if collection is None:
        collection = bpy.data.collections.new(name)
        root_collection.children.link(collection)
    return collection


def sanitize_names(obj, obj_phys, collection_phys):
    ''' Replaces spaces with underscores in the names of the source object, its collision model and the
    collision model's collection - otherwise compiling the QC can fail due to misread syntax.
    The source object is renamed to lowercase too, because the collision model is named after it '''
    obj_phys.name = obj_phys.name.strip().replace(" ", "_")
    obj.name = obj.name.lower().strip().replace(" ", "_")
    collection_phys.name = collection_phys.name.strip().replace(" ", "_")


def get_populated_root_collection():
    ''' Returns the 'Collision Models' collection for the QC generators.
    Shows a message and returns None if it doesn't exist or has no objects in it '''
    root_collection = bpy.data.collections.get("Collision Models")
    if root_collection is None:
        display_msg_box(
            "There is no 'Collision Models' collection. Please create one with that exact name, and then place your collision models inside it", "Error", "ERROR")
        return None
    if len(root_collection.all_objects) == 0:
        display_msg_box(
            "There are no collision models in the 'Collision Models' collection. Place your collision models there first", "Error", "ERROR")
        return None
    get_root_collection(create=False)
    return root_collection


def replace_spaces_in_names(objs, root_collection):
    ''' Replaces spaces with underscores in the names of the given collision meshes and of the collections
    inside the root collection - otherwise compiling the QC can fail due to misread syntax '''
    for obj in objs:
        if " " in obj.name:
            obj.name = obj.name.strip().replace(" ", "_")
    for collection in list(root_collection.children):
        if " " in collection.name:
            collection.name = collection.name.strip().replace(" ", "_")


def with_trailing_slash(directory):
    ''' Source Engine directories in a QC file must end with a slash. Adds one if it is missing '''
    if directory == "" or directory.endswith(("/", "\\")):
        return directory
    return directory + "/"


def assign_phys_material(obj):
    ''' Replaces the materials of the object with the shared 'phys' material. The material is created if it
    doesn't exist yet. An existing 'phys' material is used as it is, so that its color is never overwritten '''
    material = bpy.data.materials.get("phys")
    if material is None:
        material = bpy.data.materials.new("phys")
        material.diffuse_color = (1, 0, 0.78315, 1)
    obj.data.materials.clear()
    obj.data.materials.append(material)


def check_for_selected():
    ''' Checks if any valid mesh objects are selected, and returns a list of the objects if so. Otherwise, returns False'''
    mesh_objs = list()

    for o in bpy.context.selected_objects:
        if o.type == "MESH" and not o.hide_get():
            if len(o.data.polygons) > 0:
                mesh_objs.append(o)
    
    # Check if any objects are selected.
    if len(mesh_objs) >= 1:
        return mesh_objs
    else:
        return False

def get_current_mode():
    obj = bpy.context.active_object
    
    if obj is None:
        return None
    
    return obj.mode

# A single box, used as the visible (reference) mesh of every collision model
EMPTY_SMD = """version 1
nodes
0 "root" -1
end
skeleton
time 0
0 0 0 0 0 0 0
end
triangles
phys
0  23.812263 -23.812263 25.878662  -0.577350 0.577350 -0.577350  1.000000 0.000000 0
0  -23.812263 -23.812263 25.878662  0.577350 0.577350 -0.577350  0.000000 0.000000 0
0  -23.812263 23.812263 25.878662  0.577350 -0.577350 -0.577350  0.000000 1.000000 0
phys
0  23.812263 -23.812263 25.878662  -0.577350 0.577350 -0.577350  1.000000 0.000000 0
0  -23.812263 23.812263 25.878662  0.577350 -0.577350 -0.577350  0.000000 1.000000 0
0  23.812263 23.812263 25.878662  -0.577350 -0.577350 -0.577350  1.000000 1.000000 0
phys
0  23.812263 -23.812263 -25.879150  -0.577350 0.577350 0.577350  1.000000 0.000000 0
0  -23.812263 23.812263 -25.879150  0.577350 -0.577350 0.577350  0.000000 1.000000 0
0  -23.812263 -23.812263 -25.879150  0.577350 0.577350 0.577350  0.000000 0.000000 0
phys
0  23.812263 -23.812263 -25.879150  -0.577350 0.577350 0.577350  1.000000 0.000000 0
0  23.812263 23.812263 -25.879150  -0.577350 -0.577350 0.577350  1.000000 1.000000 0
0  -23.812263 23.812263 -25.879150  0.577350 -0.577350 0.577350  0.000000 1.000000 0
phys
0  -23.812263 23.812263 25.878662  0.577350 -0.577350 -0.577350  0.000000 1.000000 0
0  23.812263 23.812263 -25.879150  -0.577350 -0.577350 0.577350  1.000000 1.000000 0
0  23.812263 23.812263 25.878662  -0.577350 -0.577350 -0.577350  1.000000 1.000000 0
phys
0  23.812263 -23.812263 25.878662  -0.577350 0.577350 -0.577350  1.000000 0.000000 0
0  -23.812263 -23.812263 -25.879150  0.577350 0.577350 0.577350  0.000000 0.000000 0
0  -23.812263 -23.812263 25.878662  0.577350 0.577350 -0.577350  0.000000 0.000000 0
phys
0  23.812263 23.812263 25.878662  -0.577350 -0.577350 -0.577350  1.000000 1.000000 0
0  23.812263 -23.812263 -25.879150  -0.577350 0.577350 0.577350  1.000000 0.000000 0
0  23.812263 -23.812263 25.878662  -0.577350 0.577350 -0.577350  1.000000 0.000000 0
phys
0  -23.812263 -23.812263 25.878662  0.577350 0.577350 -0.577350  0.000000 0.000000 0
0  -23.812263 23.812263 -25.879150  0.577350 -0.577350 0.577350  0.000000 1.000000 0
0  -23.812263 23.812263 25.878662  0.577350 -0.577350 -0.577350  0.000000 1.000000 0
phys
0  -23.812263 23.812263 25.878662  0.577350 -0.577350 -0.577350  0.000000 1.000000 0
0  -23.812263 23.812263 -25.879150  0.577350 -0.577350 0.577350  0.000000 1.000000 0
0  23.812263 23.812263 -25.879150  -0.577350 -0.577350 0.577350  1.000000 1.000000 0
phys
0  23.812263 -23.812263 25.878662  -0.577350 0.577350 -0.577350  1.000000 0.000000 0
0  23.812263 -23.812263 -25.879150  -0.577350 0.577350 0.577350  1.000000 0.000000 0
0  -23.812263 -23.812263 -25.879150  0.577350 0.577350 0.577350  0.000000 0.000000 0
phys
0  23.812263 23.812263 25.878662  -0.577350 -0.577350 -0.577350  1.000000 1.000000 0
0  23.812263 23.812263 -25.879150  -0.577350 -0.577350 0.577350  1.000000 1.000000 0
0  23.812263 -23.812263 -25.879150  -0.577350 0.577350 0.577350  1.000000 0.000000 0
phys
0  -23.812263 -23.812263 25.878662  0.577350 0.577350 -0.577350  0.000000 0.000000 0
0  -23.812263 -23.812263 -25.879150  0.577350 0.577350 0.577350  0.000000 0.000000 0
0  -23.812263 23.812263 -25.879150  0.577350 -0.577350 0.577350  0.000000 1.000000 0
end
"""


def generate_SMD_lines():
    ''' Returns the lines of the empty placeholder SMD '''
    return EMPTY_SMD.splitlines(keepends=True)


def generate_QC_lines(obj, models_dir, mats_dir, surfaceprop):
    QC_template = list()
    QC_template.append(f'$modelname "{models_dir}{obj.name}.mdl"\n')
    QC_template.append(f'$scale 1\n')
    QC_template.append(f'$body {obj.name} "Empty.smd"\n')
    QC_template.append(f'$surfaceprop "{surfaceprop.lower()}"\n')
    QC_template.append('$staticprop\n')
    QC_template.append(f'$cdmaterials "{mats_dir}"\n')
    QC_template.append('$sequence ref "Empty.smd"\n')
    QC_template.append(f'$collisionmodel "{obj.name}.smd"\n')
    QC_template.append('{\n')
    QC_template.append('\t$concave\n')
    QC_template.append('\t$automass\n')
    QC_template.append('}\n')

    # Overrides
    qc_overrides = {prop: obj[prop] for prop in obj.keys() if prop.startswith("$")}

    # Check if any of the override commands already exist, and if so, replace the existing one with the override
    existing_overrides = []
    for override in qc_overrides.keys():
        for index, line in enumerate(QC_template):
            # Match the command word exactly, so e.g. a "$body" override doesn't also match the "$bodygroup" line
            if line.strip().split(" ")[0] == override:
                QC_template[index] = f'{override} {str(qc_overrides[override])}\n'
                existing_overrides.append(override)

    # Clean up the override list by removing the ones that already existed in the template
    for override in existing_overrides:
        del qc_overrides[override]

    if len(qc_overrides.keys()) > 0:
        QC_template.append('\n')
        QC_template.append('# Overrides')
        QC_template.append('\n')

        # Add any remaining commands
        for override in qc_overrides.keys():
            QC_template.append('\n')
            QC_template.append(f'{override} {str(qc_overrides[override])}\n')

    return QC_template


def bmesh_get_hulls(bm, verts=None):
    ''' Returns the loose parts (hulls) of the bmesh, as lists of vertices, in a fixed order.
    If verts is given, only the hulls that contain at least one of those vertices are returned '''
    islands = bmesh_get_hull_islands(bm)
    if verts is None or len(verts) == len(bm.verts):
        return islands
    wanted = {vert.index for vert in verts}
    return [island for island in islands if any(vert.index in wanted for vert in island)]


def bmesh_get_hull_islands(bm):
    ''' Returns the loose parts (hulls) of the bmesh, as lists of vertices.
    The hulls are ordered by their lowest vertex index, so the order is always the same for the same mesh '''
    bm.verts.index_update()
    seen = [False] * len(bm.verts)
    islands = []
    for start_vert in bm.verts:
        if seen[start_vert.index]:
            continue
        seen[start_vert.index] = True
        island = []
        stack = [start_vert]
        while stack:
            vert = stack.pop()
            island.append(vert)
            for edge in vert.link_edges:
                other = edge.other_vert(vert)
                if not seen[other.index]:
                    seen[other.index] = True
                    stack.append(other)
        islands.append(island)
    return islands


def bmesh_copy_hulls(hulls, source_deform_layer=None):
    ''' Returns a new bmesh that holds a copy of the given hulls (lists of vertices from one bmesh).
    Vertex weights, wire edges, smooth shading and material slots of the faces are kept '''
    new_bm = bmesh.new()
    new_deform_layer = None
    if source_deform_layer is not None:
        new_deform_layer = new_bm.verts.layers.deform.verify()

    for hull in hulls:
        vert_map = {}
        for vert in hull:
            new_vert = new_bm.verts.new(vert.co)
            if new_deform_layer is not None:
                for group_index, weight in vert[source_deform_layer].items():
                    new_vert[new_deform_layer][group_index] = weight
            vert_map[vert] = new_vert

        copied_faces = set()
        for vert in hull:
            for face in vert.link_faces:
                if face in copied_faces:
                    continue
                copied_faces.add(face)
                new_face = new_bm.faces.new([vert_map[v] for v in face.verts])
                new_face.smooth = face.smooth
                new_face.material_index = face.material_index
            for edge in vert.link_edges:
                if edge.is_wire and edge.verts[0] == vert:
                    new_bm.edges.new((vert_map[edge.verts[0]], vert_map[edge.verts[1]]))
    return new_bm


def bmesh_join(target_bm, source_bm, deform_group=None):
    '''
    source_bm into target_bm
    returns target_bm with added geometry, if source_bm is not empty.
    If deform_group (a vertex group index) is given, the added vertices are fully weighted to that group.
    '''
    deform_layer = None
    if deform_group is not None:
        deform_layer = target_bm.verts.layers.deform.verify()

    vert_map = {}

    for face in source_bm.faces:
        new_verts = []
        for old_vert in face.verts:
            new_vert = vert_map.get(old_vert)
            if new_vert is None:
                new_vert = target_bm.verts.new(old_vert.co)
                if deform_layer is not None:
                    new_vert[deform_layer][deform_group] = 1.0
                vert_map[old_vert] = new_vert
            new_verts.append(new_vert)

        target_bm.faces.new(new_verts)
    return target_bm

def get_3d_viewport():
    ''' Function to get the 3D view context. Returns None if there is no 3D viewport '''
    if bpy.context.screen is None:
        return None
    for area in bpy.context.screen.areas:
        if area.type == 'VIEW_3D':
            return area
    return None

def purge_unassigned_vertex_groups(obj):
    '''Removes any vertex groups that have no vertices assigned to them with a weight above zero'''
    used_groups = set()
    for vert in obj.data.vertices:
        for assigned_group in vert.groups:
            if assigned_group.weight > 0:
                used_groups.add(assigned_group.group)
    for group_name in [vg.name for vg in obj.vertex_groups if vg.index not in used_groups]:
        obj.vertex_groups.remove(obj.vertex_groups[group_name])


def force_convex(objs, preserve_weights = False):
    total_hull_count = 0
    rigged_objs = []

    if len(objs) >= 1:
        for obj in objs:
            obj.select_set(False)

        total_hull_count = 0
        rigged_objs = []

        if preserve_weights:
            # Check for any rigged collision
            for obj in objs:
                if obj.parent != None:
                    if obj.parent.type == "ARMATURE" and len(obj.vertex_groups) > 0:
                        rigged_objs.append(obj)

        for obj in objs:
            
            bpy.ops.object.select_all(action='DESELECT')

            bpy.context.view_layer.objects.active = obj
            obj.select_set(True)

            original_name = obj.name

            # Make sure no faces are selected
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.reveal()
            bpy.ops.mesh.select_mode(type='VERT')
            bpy.ops.mesh.select_all(action='DESELECT')
            bpy.ops.object.mode_set(mode='OBJECT')
            bpy.ops.object.transform_apply(
                location=False, rotation=True, scale=True)

            # Select all hulls and separate them into separate objects
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.mesh.dissolve_limited(
                angle_limit=0.0872665, delimit={'NORMAL'})
            bpy.ops.mesh.quads_convert_to_tris(
                quad_method='BEAUTY', ngon_method='BEAUTY')
            bpy.ops.mesh.normals_make_consistent(inside=False)
            bpy.ops.mesh.select_all(action='DESELECT')
            bpy.ops.object.mode_set(mode='OBJECT')

            # Begin Bmesh processing
            me = obj.data
            bm = bmesh.new()

            bm.from_mesh(me)
            bm.verts.ensure_lookup_table()
            deform_layer = bm.verts.layers.deform.verify()

            bm_processed = bm.copy()

            hulls = [hull for hull in bmesh_get_hulls(
                bm, verts=bm.verts)]

            bmesh.ops.delete(
                bm_processed,
                geom=bm_processed.verts,
                context='VERTS')
            
            # Create individual hull bmeshes
            # Every hull is built in its own small bmesh. Building it inside the result bmesh gets slower with every hull added
            for hull in hulls:

                hull_vertex_group = None
                if len(hull[0][deform_layer]) != 0:
                    hull_vertex_group = hull[0][deform_layer].keys()[0]

                # Add vertices to individual bmesh hull
                bm_hull = bmesh.new()
                for vert in hull:
                    bm_hull.verts.new(vert.co)

                # Generate convex hull
                ch = bmesh.ops.convex_hull(
                    bm_hull, input=bm_hull.verts, use_existing_faces=False)
                bmesh.ops.delete(
                    bm_hull,
                    geom=list(set(ch["geom_unused"] + ch["geom_interior"])),
                    context='VERTS')

                # Add the processed hull to the result, weighted to the vertex group of the original hull
                bmesh_join(bm_processed, bm_hull, hull_vertex_group)
                bm_hull.free()

            bm_processed.to_mesh(me)
            me.update()
            bm.clear()
            bm.free()
            bm_processed.clear()
            bm_processed.free()

            # End Bmesh processing

            # Rejoin and clean up
            obj.name = original_name
            bpy.ops.object.transform_apply(
                location=False, rotation=True, scale=True)
            bpy.ops.object.shade_smooth()

            # Remove non-manifolds
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_mode(
                use_extend=False, use_expand=False, type='VERT')
            bpy.ops.mesh.select_all(action='DESELECT')
            bpy.ops.mesh.select_non_manifold()
            bpy.ops.mesh.select_linked(delimit=set())
            bpy.ops.mesh.delete(type='VERT')
            bpy.ops.mesh.select_all(action='DESELECT')
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.mesh.normals_make_consistent(inside=False)
            bpy.ops.mesh.select_all(action='DESELECT')
            bpy.ops.object.mode_set(mode='OBJECT')
            bpy.ops.mesh.customdata_custom_splitnormals_clear()
            obj.shape_key_clear()

            # Count the hulls that are actually left. Degenerate hulls were removed by the cleanup above
            total_hull_count += count_loose_geometry(obj)

            # Remove unnecessary and/or corrupted data like UVs and color attributes
            while len(obj.data.uv_layers) > 0:
                obj.data.uv_layers.remove(obj.data.uv_layers[0])
            attributes = [attr.name for attr in obj.data.attributes if attr.is_required == False]
            for attr in attributes:
                obj.data.attributes.remove(obj.data.attributes[attr])


    # Final weights cleanup for any rigged collision
    if preserve_weights:
        if len(rigged_objs) > 0:
            for obj in rigged_objs:
                purge_unassigned_vertex_groups(obj)

    return total_hull_count

def set_origin(location):
    ''' Moves the origin of the selected object(s) to a world-space location, without moving the 3D cursor '''
    saved_location= bpy.context.scene.cursor.location.copy()
    bpy.context.scene.cursor.location = location
    bpy.ops.object.origin_set(type='ORIGIN_CURSOR')
    bpy.context.scene.cursor.location = saved_location

def count_loose_geometry(obj):
    ''' Returns the amount of loose parts (hulls) in the mesh of the object '''
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    island_count = len(bmesh_get_hull_islands(bm))
    bm.free()
    return island_count

def isnan(var):
    return var != var

def get_hull_volumes(obj):
    """Calculate volumes of all convex hulls in the mesh."""
    if not obj or obj.type != 'MESH':
        return None

    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.faces.ensure_lookup_table()

    hull_islands = []
    visited = set()

    for face in bm.faces:
        if face.index in visited:
            continue

        # Get all connected faces (this island)
        island_faces = []
        face_indices = set()
        stack = [face]

        while stack:
            current_face = stack.pop()
            if current_face.index in visited:
                continue
            visited.add(current_face.index)
            island_faces.append(current_face)
            face_indices.add(current_face.index)

            # Add adjacent faces
            for edge in current_face.edges:
                for neighbor in edge.link_faces:
                    if neighbor.index not in visited:
                        stack.append(neighbor)

        # Store face indices and BMesh faces (temporarily)
        hull_islands.append((face_indices, island_faces))

    # Calculate volume for each hull
    hull_volumes = []
    for face_indices, island_faces in hull_islands:
        # Create a temporary BMesh to calculate volume
        temp_bm = bmesh.new()
        vert_map = {}  # To maintain vertex sharing
        
        for face in island_faces:
            new_verts = []
            for v in face.verts:
                if v.index not in vert_map:
                    vert_map[v.index] = temp_bm.verts.new(v.co)
                new_verts.append(vert_map[v.index])
            temp_bm.faces.new(new_verts)
        
        # Calculate volume
        temp_bm.faces.ensure_lookup_table()
        temp_bm.verts.ensure_lookup_table()
        volume = temp_bm.calc_volume()
        temp_bm.free()
        
        if not isnan(volume):
            hull_volumes.append((face_indices, volume))

    bm.free()
    return hull_volumes

def select_thin_hulls(obj, threshold=0.01):
    """Selects thin hulls based on volume threshold."""
    hull_volumes = get_hull_volumes(obj)
    if not hull_volumes:
        return False

    # Calculate average volume
    total_volume = sum(vol for _, vol in hull_volumes)
    avg_volume = total_volume / len(hull_volumes)

    # Find thin hulls (volume <= threshold * average)
    thin_face_indices = set()
    thin_hull_count = 0
    for face_indices, volume in hull_volumes:
        if volume <= threshold * avg_volume:
            thin_face_indices.update(face_indices)
            thin_hull_count += 1

    if not thin_face_indices:
        return 0

    # Switch to edit mode and select thin hulls
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.reveal()
    bpy.ops.mesh.select_mode(type='FACE')
    bpy.ops.mesh.select_all(action='DESELECT')

    # Select thin faces using their indices
    bm = bmesh.from_edit_mesh(obj.data)
    bm.faces.ensure_lookup_table()
    
    for face in bm.faces:
        if face.index in thin_face_indices:
            face.select = True

    bmesh.update_edit_mesh(obj.data)
    bpy.ops.object.mode_set(mode='OBJECT')

    return thin_hull_count


# Generate Collision Mesh operator


class GenerateFromFaces(LongOperation, bpy.types.Operator):
    """Generate a Source Engine-compliant collision model for all selected mesh objects, based on their polygon faces. The original object(s) will be temporarily hidden, but not modified otherwise"""
    bl_idname = "object.src_eng_gen_faces"
    bl_label = "Generate Collision from Faces"
    bl_options = {'REGISTER', 'UNDO'}

    def run(self, context):

        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one valid mesh object must be selected, in Object Mode.", "Info", "INFO")

            return {'FINISHED'}


        obj_results = []

        if len(objs) >= 1:
            for obj in objs:
                obj.select_set(False)

            total_hull_count = 0
            extrude_modifier = (-1) * \
                bpy.context.scene.SrcEngCollProperties.Extrusion_Modifier
            merge_distance = bpy.context.scene.SrcEngCollProperties.Merge_Distance

            for obj in objs:
                yield (objs.index(obj), len(objs), obj.name)
                if self.cancel_requested:
                    break
                bpy.ops.object.select_all(action='DESELECT')
                root_collection = get_root_collection()

                obj_phys = None
                collection_phys = None

                bpy.ops.object.mode_set(mode="OBJECT")
                bpy.context.view_layer.objects.active = obj
                obj.select_set(True)

                if (obj.name + "_phys") in bpy.data.objects.keys():
                    bpy.data.objects.remove(bpy.data.objects[obj.name + "_phys"])

                bpy.ops.object.duplicate(linked=False)
                obj.hide_set(True)
                obj_phys = bpy.context.active_object
                obj_phys.name = obj.name + "_phys"

                bpy.ops.object.make_single_user(object=True, obdata=True)
                # Apply the modifiers of the original object (ie. Mirror, Array), so that the collision matches what is visible
                bpy.ops.object.convert(target='MESH')
                bpy.ops.object.transform_apply(
                    location=True, rotation=True, scale=True)
                bpy.ops.object.shade_smooth()
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.reveal()
                bpy.ops.mesh.select_all(action='DESELECT')
                bpy.ops.mesh.select_mode(
                    use_extend=False, use_expand=False, type='VERT')
                bpy.ops.mesh.select_all(action='SELECT')
                bpy.ops.mesh.mark_sharp(clear=True)
                bpy.ops.mesh.remove_doubles(threshold=merge_distance)
                if bpy.context.scene.SrcEngCollProperties.Dissolve:
                    bpy.ops.mesh.tris_convert_to_quads(
                        seam=True, sharp=True, materials=True)
                    bpy.ops.mesh.dissolve_limited(
                        angle_limit=0.0872665, delimit={'NORMAL'})

                # Decimate and clean up mesh to minimize unnecessary hulls being generated later
                bpy.ops.mesh.vert_connect_concave()
                bpy.ops.mesh.face_make_planar(repeat=20)
                bpy.ops.mesh.vert_connect_nonplanar()
                bpy.ops.mesh.decimate(
                    ratio=bpy.context.scene.SrcEngCollProperties.Decimate_Ratio)
                bpy.ops.mesh.vert_connect_concave()
                bpy.ops.mesh.vert_connect_nonplanar()

                bpy.ops.mesh.edge_split(type='VERT')
                bpy.ops.mesh.select_all(action='SELECT')

                # Extrude faces
                bpy.ops.mesh.extrude_region_move(MESH_OT_extrude_region={"use_normal_flip": False, "use_dissolve_ortho_edges": False, "mirror": False}, TRANSFORM_OT_translate={"value": (0, 0, 0), "orient_type": 'GLOBAL', "orient_matrix": ((0, 0, 0), (0, 0, 0), (0, 0, 0)), "orient_matrix_type": 'GLOBAL', "constraint_axis": (
                    False, False, False), "mirror": False, "use_proportional_edit": False, "snap": False, "gpencil_strokes": False, "cursor_transform": False, "texture_space": False, "remove_on_cancel": False, "view2d_edge_pan": False, "release_confirm": False, "use_accurate": False, "use_automerge_and_split": False})

                # Move the extruded faces inward
                bpy.context.scene.tool_settings.transform_pivot_point = 'INDIVIDUAL_ORIGINS'
                bpy.ops.transform.shrink_fatten(value=(
                    extrude_modifier), use_even_offset=False, mirror=True, use_proportional_edit=False, snap=False)

                bpy.ops.mesh.select_all(action='SELECT')
                bpy.ops.mesh.normals_make_consistent(inside=False)
                bpy.ops.object.mode_set(mode='OBJECT')
                bpy.ops.object.shade_smooth()

                # Setup collection
                collection_phys = get_phys_collection(obj_phys.name, root_collection)

                # Move the new collision model into its own collection, unlinking it from all others
                move_to_collection(obj_phys, collection_phys)

                bpy.ops.object.mode_set(mode='OBJECT')

                # Begin Bmesh processing
                me = obj_phys.data
                bm = bmesh.new()
                bm_processed = bmesh.new()

                bm.from_mesh(me)
                hulls = [hull for hull in bmesh_get_hulls(
                    bm, verts=bm.verts)]

                # Create individual hull bmeshes
                for hull in hulls:
                    bm_hull = bmesh.new()

                    # Add vertices to individual bmesh hull
                    for vert in hull:
                        bmesh.ops.create_vert(bm_hull, co=vert.co)

                    # Generate convex hull
                    ch = bmesh.ops.convex_hull(
                        bm_hull, input=bm_hull.verts, use_existing_faces=False)
                    bmesh.ops.delete(
                        bm_hull,
                        geom=list(set(ch["geom_unused"] + ch["geom_interior"])),
                        context='VERTS')

                    # Add the processed hull to the new main object, which will store all of them
                    bm_processed = bmesh_join(bm_processed, bm_hull)
                    bm_hull.clear()
                    bm_hull.free()

                bm_processed.to_mesh(me)
                me.update()
                bm.clear()
                bm.free()
                bm_processed.clear()
                bm_processed.free()

                # End Bmesh processing

                # Recombine into one object
                bpy.ops.object.mode_set(mode='OBJECT')
                obj_phys.name = obj.name.lower() + "_phys"
                bpy.ops.object.shade_smooth()

                # Replace spaces with underscores - otherwise compiling the QC can fail due to misread syntax
                sanitize_names(obj, obj_phys, collection_phys)

                # Remove non-manifold and degenerates
                bpy.ops.object.mode_set(mode='EDIT')
                bpy.ops.mesh.select_mode(
                    use_extend=False, use_expand=False, type='VERT')
                bpy.ops.mesh.select_all(action='DESELECT')
                bpy.ops.mesh.select_non_manifold()
                bpy.ops.mesh.select_linked(delimit=set())
                bpy.ops.mesh.delete(type='VERT')

                # Cleanup materials
                bpy.ops.object.mode_set(mode='OBJECT')
                assign_phys_material(bpy.context.active_object)

                # Finalize transforms and restore the original object's origin point
                bpy.ops.object.transform_apply(
                    location=False, rotation=True, scale=True)
                set_origin(obj.matrix_world.translation)

                # Optional post-merge
                if bpy.context.scene.SrcEngCollProperties.Post_Merge:
                    bpy.ops.object.mode_set(mode='EDIT')
                    bpy.ops.mesh.select_all(action='SELECT')
                    bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='VERT')
                    bpy.ops.mesh.remove_doubles(threshold=merge_distance)
                    bpy.ops.object.mode_set(mode='OBJECT')
                    force_convex([bpy.context.active_object])
                    total_hull_count += count_loose_geometry(bpy.context.active_object)
                else:
                    # Count the hulls that are actually left after the cleanup above
                    total_hull_count += count_loose_geometry(obj_phys)
                
                obj_results.append(obj_phys.name)
                obj.select_set(False)

            display_msg_box(
                "Generated collision mesh(es) with total hull count of " + str(total_hull_count) + ".", "Info", "INFO")

        for obj in obj_results:
            bpy.data.objects[obj].select_set(True)
            

        return {'FINISHED'}
    
# Generate UV-based Collision operator


class GenerateFromUVMap(LongOperation, bpy.types.Operator):
    """Generate a collision model for every selected mesh object, based on the original mesh's UV Map. A collision hull is generated for every UV island"""
    bl_idname = "object.src_eng_gen_uvmap"
    bl_label = "Generate Collision via UV Map"
    bl_options = {'REGISTER', 'UNDO'}

    def run(self, context):
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one mesh object must be selected, in Object Mode.", "Info", "INFO")

            return {'FINISHED'}


        obj_results = []

        if len(objs) >= 1:
            for obj in objs:
                obj.select_set(False)

            total_hull_count = 0
            merge_distance = bpy.context.scene.SrcEngCollProperties.Merge_Distance

            for obj in objs:
                yield (objs.index(obj), len(objs), obj.name)
                if self.cancel_requested:
                    break

                # Check if this mesh object even has a UV Map first. If it doesn't, skip it.
                if len(obj.data.uv_layers) == 0:
                    continue

                bpy.ops.object.select_all(action='DESELECT')
                root_collection = get_root_collection()

                obj_phys = None
                collection_phys = None

                bpy.ops.object.mode_set(mode="OBJECT")
                bpy.context.view_layer.objects.active = obj
                obj.select_set(True)

                if (obj.name + "_phys") in bpy.data.objects.keys():
                    bpy.data.objects.remove(bpy.data.objects[obj.name + "_phys"])

                bpy.ops.object.duplicate(linked=False)
                obj.hide_set(True)
                obj_phys = bpy.context.active_object
                obj_phys.name = obj.name + "_phys"

                bpy.ops.object.make_single_user(object=True, obdata=True)
                # Apply the modifiers of the original object (ie. Mirror, Array), so that the collision matches what is visible
                bpy.ops.object.convert(target='MESH')
                bpy.ops.object.transform_apply(
                    location=True, rotation=True, scale=True)
                bpy.ops.object.shade_smooth()
                
                # Split up object based on UV seams
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.reveal()
                bpy.ops.mesh.select_all(action='SELECT')
                bpy.ops.mesh.remove_doubles(threshold=merge_distance)
                bpy.ops.uv.select_all(action='SELECT')
                bpy.ops.uv.seams_from_islands()
                bpy.ops.mesh.select_all(action='DESELECT')
                bpy.ops.uv.select_all(action='DESELECT')
                bpy.ops.object.mode_set(mode="OBJECT")

                seams = [edge for edge in bpy.context.active_object.data.edges if edge.use_seam]
                for seam in seams:
                        seam.select = True
                    
                bpy.ops.object.mode_set(mode='EDIT')
                bpy.ops.mesh.edge_split(type='EDGE')
                bpy.ops.object.mode_set(mode='OBJECT')

                force_convex([obj_phys])

                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.reveal()
                bpy.ops.mesh.select_all(action='DESELECT')
                bpy.ops.mesh.select_mode(
                    use_extend=False, use_expand=False, type='VERT')
                bpy.ops.mesh.select_all(action='SELECT')

                if bpy.context.scene.SrcEngCollProperties.Dissolve:
                    bpy.ops.mesh.tris_convert_to_quads(
                        seam=True, sharp=True, materials=True)
                    bpy.ops.mesh.dissolve_limited(
                        angle_limit=0.0872665, delimit={'NORMAL'})

                # Clean up mesh to minimize unnecessary hulls being generated later
                bpy.ops.mesh.vert_connect_concave()
                bpy.ops.mesh.face_make_planar(repeat=20)
                bpy.ops.mesh.vert_connect_nonplanar()
                bpy.ops.mesh.vert_connect_concave()
                bpy.ops.mesh.vert_connect_nonplanar()
                bpy.ops.mesh.decimate(
                    ratio=bpy.context.scene.SrcEngCollProperties.Decimate_Ratio)
                bpy.ops.mesh.select_all(action='SELECT')
                bpy.ops.mesh.normals_make_consistent(inside=False)
                bpy.ops.object.mode_set(mode='OBJECT')
                bpy.ops.object.shade_smooth()

                # Setup collection
                collection_phys = get_phys_collection(obj_phys.name, root_collection)

                # Move the new collision model into its own collection, unlinking it from all others
                move_to_collection(obj_phys, collection_phys)

                # Replace spaces with underscores - otherwise compiling the QC can fail due to misread syntax
                sanitize_names(obj, obj_phys, collection_phys)

                bpy.ops.object.mode_set(mode='OBJECT')

                force_convex([bpy.context.active_object])

                # Cleanup materials
                bpy.ops.object.mode_set(mode='OBJECT')
                assign_phys_material(bpy.context.active_object)

                # Finalize transforms and restore the original object's origin point
                bpy.ops.object.transform_apply(
                    location=False, rotation=True, scale=True)
                set_origin(obj.matrix_world.translation)
                
                # Optional post-merge
                if bpy.context.scene.SrcEngCollProperties.Post_Merge:
                    bpy.ops.object.mode_set(mode='EDIT')
                    bpy.ops.mesh.select_all(action='SELECT')
                    bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='VERT')
                    bpy.ops.mesh.remove_doubles(threshold=merge_distance)
                    bpy.ops.object.mode_set(mode='OBJECT')
                    force_convex([obj_phys])

                total_hull_count += count_loose_geometry(obj_phys)

                obj_results.append(obj_phys.name)
                obj.select_set(False)

        display_msg_box(
            "Generated collision mesh(es) with total hull count of " + str(total_hull_count) + ".", "Info", "INFO")

        for obj in obj_results:
            bpy.data.objects[obj].select_set(True)


        return {'FINISHED'}

# Fracture Generator operator

class GenerateFromFracture(LongOperation, bpy.types.Operator):
    """Generates a collision mesh by simulating the fracture of the original mesh into multiple random pieces. Works best on completely sealed objects with no holes. Requires the Cell Fracture addon to be enabled in Blender preferences"""
    bl_idname = "object.src_eng_gen_fracture"
    bl_label = "Generate Collision via Fracture"
    bl_options = {'REGISTER', 'UNDO'}

    def run(self, context):

        # Check for Cell Fracture addon (dependency)
        if not hasattr(bpy.types, "OBJECT_OT_add_fracture_cell_objects"):
            display_msg_box(
                "You must first install and enable the Cell Fracture extension in your Blender preferences (Get Extensions). It's required by this feature.", "Error", "ERROR")

            return {'FINISHED'}

        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":

            display_msg_box(
                "At least one mesh object must be selected, in Object Mode.", "Info", "INFO")
            
            return {'FINISHED'}

        obj_results = []

        if len(objs) >= 1:
            fracture_target = bpy.context.scene.SrcEngCollProperties.Fracture_Target
            gap_width = bpy.context.scene.SrcEngCollProperties.Fracture_Gap
            total_hull_count = 0
            
            for obj in objs:
                obj.select_set(False)

            for obj in objs:
                yield (objs.index(obj), len(objs), obj.name)
                if self.cancel_requested:
                    break
                bpy.ops.object.select_all(action='DESELECT')

                root_collection = get_root_collection()

                obj_phys = None
                collection_phys = None

                bpy.ops.object.mode_set(mode="OBJECT")
                bpy.context.view_layer.objects.active = obj
                obj.select_set(True)

                # Check if the object is made up entirely of nonmanifold geometry or has extremely low face count, and if so, skip it.
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='VERT')
                bpy.ops.mesh.reveal()
                bpy.ops.mesh.select_all(action='DESELECT')
                bpy.ops.mesh.select_non_manifold()
                bpy.ops.object.mode_set(mode="OBJECT")
                
                nonmanifold_count = len([vert for vert in obj.data.vertices if vert.select == True])
                print(f"Nonmanifold verts in {obj.name} = {str(nonmanifold_count)}")
                vertex_count = len(obj.data.vertices)
                print(f"Total verts in {obj.name} = {str(vertex_count)}")
                
                if nonmanifold_count == vertex_count or vertex_count < 4:
                    print(f"{obj.name} contains invalid geometry. Skipping...")
                    continue

                if (obj.name + "_phys") in bpy.data.objects.keys():
                    bpy.data.objects.remove(bpy.data.objects[obj.name + "_phys"])

                obj_phys = obj.copy()
                obj_phys.name = obj.name.lower() + "_phys"
                bpy.context.collection.objects.link(obj_phys)
                obj.select_set(False)
                obj.hide_set(True)
                obj_phys.select_set(True)
                bpy.context.view_layer.objects.active = obj_phys

                bpy.ops.object.make_single_user(object=True, obdata=True)
                # Apply the modifiers of the original object (ie. Mirror, Array), so that the collision matches what is visible
                bpy.ops.object.convert(target='MESH')
                bpy.ops.object.transform_apply(
                    location=False, rotation=True, scale=True)
                bpy.ops.object.shade_smooth()

                split_parts = []

                # Attempt to seal any non-manifold areas
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.reveal()
                bpy.ops.mesh.select_all(action='SELECT')
                bpy.ops.mesh.quads_convert_to_tris(quad_method='BEAUTY', ngon_method='BEAUTY')
                bpy.ops.mesh.normals_make_consistent(inside=False)
                bpy.ops.mesh.select_all(action='DESELECT')
                bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='VERT')
                bpy.ops.mesh.select_non_manifold()
                bpy.ops.mesh.edge_face_add()
                bpy.ops.object.mode_set(mode="OBJECT")
                if len([e for e in obj_phys.data.edges if e.select == True]) > 0:
                    bpy.ops.object.mode_set(mode="EDIT")
                    bpy.ops.mesh.delete(type='FACE')
                    bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='VERT')
                    bpy.ops.mesh.select_non_manifold()
                    bpy.ops.object.mode_set(mode="OBJECT")
                    if len([e for e in obj_phys.data.edges if e.select == True]) > 0:
                        bpy.ops.object.mode_set(mode="EDIT")
                        bpy.ops.mesh.delete(type='FACE')
                else:
                    print("No non-manifold geometry found in object: " + obj_phys.name)
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_all(action='SELECT')
                bpy.ops.mesh.quads_convert_to_tris(quad_method='BEAUTY', ngon_method='BEAUTY')
                bpy.ops.mesh.separate(type='LOOSE')
                bpy.ops.object.mode_set(mode="OBJECT")

                split_parts = bpy.context.selected_objects

                # Cell Fracture, based on the Fracture Target set by user
                bpy.ops.object.add_fracture_cell_objects(source = {'VERT_OWN'}, source_limit = fracture_target, source_noise = 0.0, cell_scale = (1.0, 1.0, 1.0), recursion = 0, recursion_source_limit = 8, recursion_clamp = 250, recursion_chance = 0.25, recursion_chance_select = 'SIZE_MIN', use_smooth_faces = False, use_sharp_edges = False, use_sharp_edges_apply = False, use_data_match = False, use_island_split = False, margin = gap_width, material_index = 0, use_interior_vgroup = False, mass_mode = 'VOLUME', mass = 1.0, use_recenter = True, use_remove_original = True, use_debug_points = False, use_debug_redraw = False, use_debug_bool = False)
                bpy.context.view_layer.objects.active = bpy.context.selected_objects[0]
                bpy.ops.object.join()

                for split_part in split_parts:
                    bpy.data.objects.remove(split_part)
                obj_phys = bpy.context.active_object

                shrinkwrap_modifier = obj_phys.modifiers.new(name="ShrinkwrapPhys", type='SHRINKWRAP')
                shrinkwrap_modifier.target = obj

                with bpy.context.temp_override(object=obj_phys):
                    bpy.ops.object.modifier_apply(modifier="ShrinkwrapPhys")
            
                total_hull_count += force_convex([obj_phys])

                # Begin finalizing
                bpy.ops.object.mode_set(mode='OBJECT')
                obj_phys.name = obj.name.lower() + "_phys"
                
                bpy.ops.object.shade_smooth()
                obj.hide_set(True)
                bpy.ops.object.transform_apply(
                    location=False, rotation=True, scale=True)
                
                # Setup collection
                collection_phys = get_phys_collection(obj_phys.name, root_collection)

                if obj_phys.name not in collection_phys.objects.keys():
                    collection_phys.objects.link(obj_phys)

                # Replace spaces with underscores - otherwise compiling the QC can fail due to misread syntax
                sanitize_names(obj, obj_phys, collection_phys)

                # Unlink the new collision model from other collections
                move_to_collection(obj_phys, collection_phys)
                
                # Restore original origin point
                set_origin(obj.matrix_world.translation)
               
                # Cleanup materials
                bpy.ops.object.mode_set(mode='OBJECT')
                assign_phys_material(obj_phys)
                
                obj_results.append(obj_phys.name)
                obj.select_set(False)

            if total_hull_count > 0:
                display_msg_box(
                    "Generated collision mesh, with total hull count of " + str(total_hull_count) + ".", "Info", "INFO")
            else:
                display_msg_box(
                    "No collision meshes were generated. Select a different mesh and try again.", "Info", "INFO")

        for obj in obj_results:
            bpy.data.objects[obj].select_set(True)


        return {'FINISHED'}


class GenerateFromBisection(LongOperation, bpy.types.Operator):
    """Generate a collision model for every selected mesh object, by bisecting each object repeatedly by a specified number of cuts along the X, Y, and/or Z axes"""
    bl_idname = "object.src_eng_gen_bisect"
    bl_label = "Generate Collision via Bisection"
    bl_options = {'REGISTER', 'UNDO'}

    def run(self, context):
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one mesh object must be selected, in Object Mode.", "Info", "INFO")

            return {'FINISHED'}
            
        slice_mode = bpy.context.scene.SrcEngCollProperties.Bisect_Mode        
        gap_width = bpy.context.scene.SrcEngCollProperties.Bisect_Gap
        cuts = bpy.context.scene.SrcEngCollProperties.Bisections
        merge_distance = bpy.context.scene.SrcEngCollProperties.Merge_Distance
        

        obj_results = []

        def gen_bisect_setup(obj):
            obj.hide_set(False)

            obj_phys = obj.copy()
            obj_phys.data = obj.data.copy()
            obj_phys.name = obj.name.lower() + "_phys"
            obj.name = obj.name.lower()
            bpy.context.collection.objects.link(obj_phys)
            obj_phys.select_set(True)
            obj.select_set(False)
            obj.hide_set(True)
            bpy.context.view_layer.objects.active = obj_phys
            bpy.ops.object.make_single_user(object=True, obdata=True)
            bpy.ops.object.transform_apply(
                location=False, rotation=True, scale=True)
            set_origin(obj.matrix_world.translation)
            bpy.ops.object.shade_smooth()
            bpy.ops.object.convert(target='MESH')

            obj_bbox = obj_phys.copy()
            obj_bbox.data = obj_phys.data.copy()
            bpy.context.collection.objects.link(obj_bbox)
            obj_bbox.name = obj.name.lower() + "_bbox"
            me = obj_bbox.data
            
            obj_phys.select_set(False)
            obj_phys.hide_set(True)
            obj_bbox.select_set(True)
            bpy.context.view_layer.objects.active = obj_bbox
            set_origin(obj.matrix_world.translation)
            obj_phys.hide_set(False)
            obj_phys.select_set(True)
            obj_bbox.select_set(False)
            bpy.context.view_layer.objects.active = obj_phys

            bm = bmesh.new()

            verts = [bm.verts.new(b) for b in obj_bbox.bound_box]
            bmesh.ops.convex_hull(bm, input=verts)
            bm.to_mesh(me)
            bm.clear()
            bm.free()
            
            return obj_phys, obj_bbox

        def cull_edges(obj, threshold=0.1, mode="xy"):
            bm = bmesh.new()
            bm.from_mesh(obj.data)
            # Calculate bounding box dimensions
            bbox = [obj.matrix_world @ mathutils.Vector(corner) for corner in obj.bound_box]
            x_dim = max(v.x for v in bbox) - min(v.x for v in bbox)
            y_dim = max(v.y for v in bbox) - min(v.y for v in bbox)
            z_dim = max(v.z for v in bbox) - min(v.z for v in bbox)
            min_edge_length = 0.9 * min(x_dim, y_dim, z_dim)

            edges_to_delete = []

            if mode == "xy":
                for edge in bm.edges:
                    vert1, vert2 = edge.verts
                    vertical_length = abs(vert1.co.z - vert2.co.z)
                    if vertical_length > threshold:
                        edges_to_delete.append(edge)
            
            elif mode == "z":
                # Delete all faces but keep the edges
                bm.faces.ensure_lookup_table()
                bmesh.ops.delete(bm, geom=bm.faces, context='FACES_ONLY')

            edges_to_delete = list(set(edges_to_delete + [edge for edge in bm.edges if edge.calc_length() < min_edge_length]))

            bmesh.ops.delete(bm, geom=edges_to_delete, context='EDGES')
            
            bm.to_mesh(obj.data)
            bm.clear()
            bm.free()

        def auto_bisect(obj, cuts=4, mode="xy"):
            # Ensure we are in object mode
            bpy.ops.object.mode_set(mode='OBJECT')

            # Calculate the object's world-aligned bounding box
            world_bbox = [obj.matrix_world @ mathutils.Vector(corner) for corner in obj.bound_box]
            min_z = min(corner.z for corner in world_bbox)
            max_z = max(corner.z for corner in world_bbox)
            min_y = min(corner.y for corner in world_bbox)
            max_y = max(corner.y for corner in world_bbox)

            # Create a new BMesh to work on the object's mesh data
            bm = bmesh.new()
            bm.from_mesh(obj.data)
            bm.transform(obj.matrix_world)  # Apply the object's transformation matrix to the BMesh

            # Simplify the mesh (optional step)
            bmesh.ops.dissolve_limit(bm, angle_limit=0.0872665, use_dissolve_boundaries=False, verts=bm.verts, edges=bm.edges, delimit={'NORMAL'})

            # Apply bisection based on mode
            if mode == "xy":
                step = (max_z - min_z) / (cuts + 1)
                for i in range(1, cuts + 1):
                    cut_z = min_z + step * i
                    plane_co = mathutils.Vector((0, 0, cut_z))
                    plane_no = mathutils.Vector((0, 0, 1))

                    bmesh.ops.bisect_plane(
                        bm,
                        geom=bm.faces[:] + bm.edges[:] + bm.verts[:],
                        plane_co=plane_co,
                        plane_no=plane_no,
                        clear_inner=False,
                        clear_outer=False,
                    )

            elif mode == "z":
                step = (max_y - min_y) / (cuts + 1)
                for i in range(1, cuts + 1):
                    cut_y = min_y + step * i
                    plane_co = mathutils.Vector((0, cut_y, 0))
                    plane_no = mathutils.Vector((0, 1, 0))

                    bmesh.ops.bisect_plane(
                        bm,
                        geom=bm.faces[:] + bm.edges[:] + bm.verts[:],
                        plane_co=plane_co,
                        plane_no=plane_no,
                        clear_inner=False,
                        clear_outer=False,
                    )

            # Convert the BMesh back to a mesh, counter-transform to local space
            bm.transform(obj.matrix_world.inverted())
            bm.to_mesh(obj.data)
            bm.clear()
            bm.free()
            obj.data.update()

        def cull_boundaries(obj, mode="xy"):
            bpy.ops.object.mode_set(mode='OBJECT')
            obj.select_set(True)
            obj.hide_set(False)
            bpy.ops.object.mode_set(mode='EDIT')

            # Create a BMesh representation
            bm = bmesh.from_edit_mesh(obj.data)
            bm.faces.ensure_lookup_table()

            top_face = None
            bottom_face = None
            max_z = float('-inf')
            min_z = float('inf')

            front_face = None
            back_face = None
            max_y = float('-inf')
            min_y = float('inf')
            
            if mode == "xy":
                for face in bm.faces:
                    face_z = sum([v.co.z for v in face.verts]) / len(face.verts)
                    if face_z > max_z:
                        max_z = face_z
                        top_face = face
                    if face_z < min_z:
                        min_z = face_z
                        bottom_face = face
            elif mode == "z":
                for face in bm.faces:
                    face_y = sum([v.co.y for v in face.verts]) / len(face.verts)
                    if face_y > max_y:
                        max_y = face_y
                        front_face = face
                    if face_y < min_y:
                        min_y = face_y
                        back_face = face

            if mode == "xy":
                if top_face == bottom_face and top_face:
                    bmesh.ops.delete(bm, geom=[top_face], context='FACES')
                elif top_face and bottom_face:
                    bmesh.ops.delete(bm, geom=[top_face, bottom_face], context='FACES')
            elif mode == "z":
                if front_face == back_face and front_face:
                    bmesh.ops.delete(bm, geom=[front_face], context='FACES')
                elif front_face and back_face:
                    bmesh.ops.delete(bm, geom=[front_face, back_face], context='FACES')

            # Update the mesh
            bmesh.update_edit_mesh(obj.data)
            bpy.ops.object.mode_set(mode='OBJECT')

        def get_modified_dimensions(obj):
            # Get the evaluated object, which considers modifiers
            depsgraph = bpy.context.evaluated_depsgraph_get()
            evaluated_obj = obj.evaluated_get(depsgraph)
            dimensions = evaluated_obj.dimensions

            return mathutils.Vector((dimensions.x, dimensions.y))

        def fill_bbox(obj_phys, obj_bbox):
            bpy.ops.object.mode_set(mode='OBJECT')
            obj_phys.select_set(False)
            obj_bbox.select_set(True)
            bpy.context.view_layer.objects.active = obj_bbox
            obj_phys.hide_set(True)
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='DESELECT')
            bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='EDGE')
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.mesh.edge_face_add()
            bpy.ops.mesh.dissolve_faces()
            bpy.ops.mesh.select_all(action='DESELECT')
            bpy.ops.object.mode_set(mode='OBJECT')
            obj_phys.hide_set(False)

        def pre_clean(obj_phys, obj_bbox):
            bpy.ops.object.mode_set(mode='OBJECT')
            obj_phys.hide_set(False)
            obj_phys.select_set(True)
            bpy.context.view_layer.objects.active = obj_phys
            obj_bbox.select_set(False)
            obj_bbox.hide_set(True)
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.reveal()
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.mesh.remove_doubles(threshold=merge_distance)
            bpy.ops.mesh.quads_convert_to_tris(quad_method='BEAUTY', ngon_method='BEAUTY')
            if bpy.context.scene.SrcEngCollProperties.Dissolve:
                bpy.ops.mesh.tris_convert_to_quads(
                    seam=True, sharp=True, materials=True)
                bpy.ops.mesh.dissolve_limited(
                    angle_limit=0.0872665, delimit={'NORMAL'})
            bpy.ops.mesh.decimate(
                ratio=bpy.context.scene.SrcEngCollProperties.Decimate_Ratio)
            bpy.ops.mesh.select_all(action='DESELECT')
            bpy.ops.object.mode_set(mode='OBJECT')
            obj_phys.select_set(False)
            obj_bbox.select_set(True)
            obj_bbox.hide_set(False)

        def solidify_and_bool(obj_phys, obj_bbox, mode="xy"):
            bpy.ops.object.mode_set(mode='OBJECT')
            bpy.ops.object.select_all(action='DESELECT')
            obj_phys.select_set(False)
            obj_bbox.select_set(True)
            bpy.context.view_layer.objects.active = obj_bbox
            solidify_modifier = obj_bbox.modifiers.new(name="BisectSolidify", type='SOLIDIFY')
            solidify_modifier.thickness = obj_bbox.dimensions.z * gap_width

            with bpy.context.temp_override(object=obj_bbox):
                bpy.ops.object.modifier_apply(modifier="BisectSolidify")

            force_convex([obj_bbox])

            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='FACE')
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.mesh.normals_make_consistent(inside=False)
            bpy.ops.object.mode_set(mode='OBJECT')

            bpy.ops.object.origin_set(type='ORIGIN_GEOMETRY', center='MEDIAN')
            if mode == "xy":
                bpy.ops.transform.resize(value=(1.35, 1.35, 1))
            elif mode == "z":
                bpy.ops.transform.resize(value=(1, 1, 1.35))
                
            bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
            set_origin(obj.matrix_world.translation)

            obj_bbox.select_set(False)
            obj_bbox.hide_set(False)
            obj_phys.hide_set(False)
            obj_phys.select_set(True)
            bpy.context.view_layer.objects.active = obj_phys

            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.mesh.separate(type='LOOSE')
            bpy.ops.object.mode_set(mode='OBJECT')
            split_parts = bpy.context.selected_objects                    
            obj_phys = bpy.context.active_object

            # Store the bbox vertex locations so we can remove them later
            bbox_vert_coords = []
            for vert in obj_bbox.data.vertices:
                bbox_vert_coords.append(vert.co)
            
            for split_part in split_parts:
                phys_dimensions = mathutils.Vector((split_part.dimensions.x, split_part.dimensions.y))
                bool_modifier = split_part.modifiers.new(name="BisectBoolean", type='BOOLEAN')
                bool_modifier.object = obj_bbox

                if bpy.app.version < (5, 0, 0):
                    bool_modifier.solver = 'FAST'
                else:
                    bool_modifier.solver = 'FLOAT'

                bool_dimensions = get_modified_dimensions(split_part)

                # Compare the dimensions with boolean modifier ENABLED, to check if the boolean modifier has unwanted artifacts
                if (bool_dimensions - phys_dimensions).length > 0.0001 * max(phys_dimensions.length, 1.0):
                    print("\nSetting boolean solver to EXACT mode due to dimensions warning\n")
                    bool_modifier.solver = 'EXACT'

                with bpy.context.temp_override(object=split_part):
                    bpy.ops.object.modifier_apply(modifier="BisectBoolean")
            
            bpy.ops.object.join()

            # Some cleanup on the boolean'd result
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='FACE')
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.mesh.hide(unselected=False)
            bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='VERT')
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.mesh.split()
            bpy.ops.mesh.delete(type='VERT')
            bpy.ops.mesh.reveal()
            bpy.ops.mesh.normals_make_consistent(inside=False)
            bpy.ops.mesh.select_all(action='DESELECT')
            bpy.ops.object.mode_set(mode='OBJECT')

            # Remove unwanted bbox vertices if any remain due to boolean artifacts
            for vert in obj_phys.data.vertices:
                if vert.co in bbox_vert_coords:
                    vert.select = True
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.delete(type='VERT')
            bpy.ops.object.mode_set(mode='OBJECT')

            bpy.data.objects.remove(obj_bbox)
            total_hull_count = force_convex([obj_phys])
            return total_hull_count

        if len(objs) >= 1:
            for obj in objs:
                obj.select_set(False)

            total_hull_count = 0

            for obj in objs:
                yield (objs.index(obj), len(objs), obj.name)
                if self.cancel_requested:
                    break

                bpy.ops.object.select_all(action='DESELECT')

                root_collection = get_root_collection()

                obj_phys = None
                collection_phys = None

                bpy.context.view_layer.objects.active = obj
                obj.select_set(True)

                # Check if the object is made up entirely of nonmanifold geometry or has extremely low face count, and if so, skip it.
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='VERT')
                bpy.ops.mesh.reveal()
                bpy.ops.mesh.select_all(action='DESELECT')
                bpy.ops.mesh.select_non_manifold()
                bpy.ops.object.mode_set(mode="OBJECT")

                nonmanifold_count = len([vert for vert in obj.data.vertices if vert.select == True])
                print(f"Nonmanifold verts in {obj.name} = {str(nonmanifold_count)}")
                vertex_count = len(obj.data.vertices)
                print(f"Total verts in {obj.name} = {str(vertex_count)}")
                
                if nonmanifold_count == vertex_count or vertex_count < 4:
                    print(f"{obj.name} contains invalid geometry. Skipping...")
                    continue

                if (obj.name + "_phys") in bpy.data.objects.keys():
                    bpy.data.objects.remove(bpy.data.objects[obj.name + "_phys"])

                obj_phys, obj_bbox = gen_bisect_setup(obj)

                if slice_mode == 'xy':
                    auto_bisect(obj_bbox, cuts=cuts, mode="xy")
                    cull_edges(obj_bbox, threshold=0.1, mode="xy")
                    fill_bbox(obj_phys, obj_bbox)
                    pre_clean(obj_phys, obj_bbox)
                    cull_boundaries(obj_bbox, mode="xy")
                    total_hull_count += solidify_and_bool(obj_phys, obj_bbox, mode="xy")

                elif slice_mode == 'z':
                    auto_bisect(obj_bbox, cuts=cuts, mode="z")
                    cull_edges(obj_bbox, threshold=0.1, mode="z")
                    fill_bbox(obj_phys, obj_bbox)
                    pre_clean(obj_phys, obj_bbox)
                    cull_boundaries(obj_bbox, mode="z")
                    total_hull_count += solidify_and_bool(obj_phys, obj_bbox, mode="z")

                elif slice_mode == 'xyz':
                    auto_bisect(obj_bbox, cuts=cuts, mode="xy")
                    cull_edges(obj_bbox, threshold=0.1, mode="xy")
                    fill_bbox(obj_phys, obj_bbox)
                    pre_clean(obj_phys, obj_bbox)
                    cull_boundaries(obj_bbox, mode="xy")
                    solidify_and_bool(obj_phys, obj_bbox, mode="xy")

                    bpy.context.view_layer.objects.active = obj
                    obj_phys.select_set(False)
                    obj.select_set(True)
                    
                    obj_phys2, obj_bbox2 = gen_bisect_setup(obj)
                    auto_bisect(obj_bbox2, cuts=cuts, mode="z")
                    cull_edges(obj_bbox2, threshold=0.1, mode="z")
                    fill_bbox(obj_phys2, obj_bbox2)
                    pre_clean(obj_phys2, obj_bbox2)
                    cull_boundaries(obj_bbox2, mode="z")
                    solidify_and_bool(obj_phys2, obj_bbox2, mode="z")

                    hybrid_boolean = obj_phys.modifiers.new(name="HybridBool", type='BOOLEAN')
                    hybrid_boolean.object = obj_phys2
                    hybrid_boolean.operation = 'INTERSECT'
                    hybrid_boolean.solver = 'EXACT'
                    
                    with bpy.context.temp_override(object=obj_phys):
                        bpy.ops.object.modifier_apply(modifier="HybridBool")
                    bpy.data.objects.remove(obj_phys2)
                    
                    bpy.context.view_layer.objects.active = obj_phys
                    obj_phys.select_set(True)
                    total_hull_count += force_convex([obj_phys])

                # Begin finalizing
                bpy.ops.object.shade_smooth()
                obj.hide_set(True)
                bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
                set_origin(obj.matrix_world.translation)

                # Setup collection
                collection_phys = get_phys_collection(obj_phys.name, root_collection)

                if obj_phys.name not in collection_phys.objects.keys():
                    collection_phys.objects.link(obj_phys)

                # Unlink the new collision model from other collections
                move_to_collection(obj_phys, collection_phys)

                # Replace spaces with underscores - otherwise compiling the QC can fail due to misread syntax
                sanitize_names(obj, obj_phys, collection_phys)
                
                # Restore original origin point
                set_origin(obj.matrix_world.translation)

                # Remove non-manifold and degenerates
                bpy.ops.object.mode_set(mode='EDIT')
                bpy.ops.mesh.select_mode(
                    use_extend=False, use_expand=False, type='VERT')
                bpy.ops.mesh.select_all(action='DESELECT')
                bpy.ops.mesh.select_non_manifold()
                bpy.ops.mesh.select_linked(delimit=set())
                bpy.ops.mesh.delete(type='VERT')
                
                # Cleanup materials
                bpy.ops.object.mode_set(mode='OBJECT')
                assign_phys_material(obj_phys)
                
                obj_results.append(obj_phys.name)
                obj.select_set(False)

            if total_hull_count > 0 :
                display_msg_box(
                "Generated collision mesh(es) with total hull count of " + str(total_hull_count) + ".", "Info", "INFO")
            else:
                display_msg_box(
                    "No collision meshes were generated. Select a different mesh and try again.", "Info", "INFO")

        for obj in obj_results:
            bpy.data.objects[obj].select_set(True)


        return {'FINISHED'}

class GenerateFromWeights(LongOperation, bpy.types.Operator):
    """Generate a collision mesh based on the rigged weights (ie. vertex groups) of the model, for use in dynamic collision, such as for ragdolls or animation"""
    bl_idname = "object.src_eng_gen_weights"
    bl_label = "Generate Collision from Weights"
    bl_options = {'REGISTER', 'UNDO'}

    def run(self, context):
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one mesh object must be selected, in Object Mode.", "Info", "INFO")

            return {'FINISHED'}


        obj_results = []

        if len(objs) >= 1:
            for obj in objs:
                obj.select_set(False)

            total_hull_count = 0
            strength_threshold = bpy.context.scene.SrcEngCollProperties.Strength_Threshold * 0.01
            skip_size = bpy.context.scene.SrcEngCollProperties.Skip_Size * 0.01

            for obj in objs:
                yield (objs.index(obj), len(objs), obj.name)
                if self.cancel_requested:
                    break

                # Check if this mesh object even has any vertex groups first. If it doesn't, skip it.
                if len(obj.vertex_groups) == 0:
                    continue

                bpy.ops.object.select_all(action='DESELECT')

                root_collection = get_root_collection()

                obj_phys = None
                collection_phys = None

                bpy.ops.object.mode_set(mode="OBJECT")
                bpy.context.view_layer.objects.active = obj
                obj.select_set(True)

                if (obj.name + "_phys") in bpy.data.objects.keys():
                    bpy.data.objects.remove(bpy.data.objects[obj.name + "_phys"])

                bpy.ops.object.duplicate(linked=False)
                obj.hide_set(True)
                obj_phys = bpy.context.active_object
                obj_phys.name = obj.name + "_phys"

                bpy.ops.object.convert(target='MESH')
                bpy.ops.object.make_single_user(object=True, obdata=True)
                bpy.ops.object.transform_apply(
                    location=True, rotation=True, scale=True)
                bpy.ops.object.shade_smooth()
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.reveal()
                bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='VERT')
                bpy.ops.mesh.select_all(action='DESELECT')
                bpy.ops.object.mode_set(mode="OBJECT")

                # Only vertex groups that belong to a bone can become a hull. If none of the vertex groups
                # match a bone name (or there's no armature at all), every vertex group is considered
                armature = find_armature(obj)
                bone_names = None
                if armature is not None:
                    bone_names = set(armature.data.bones.keys())
                    if not any(vg.name in bone_names for vg in obj_phys.vertex_groups):
                        bone_names = None

                # Gather list of vertex groups that meet the user's specified settings
                vertex_groups = {}
                for vert in obj_phys.data.vertices:
                    if len(vert.groups) > 0:
                        for group in vert.groups:
                            group_index = group.group
                            
                            if group.weight >= strength_threshold:

                                # Check if there are stronger weights on the same vertex
                                dominant = True
                                if len(vert.groups) > 1:
                                    for othergroup in vert.groups:
                                        if othergroup.weight > group.weight:
                                            dominant = False
                                            break
                                        
                                if dominant == True:
                                    group_name = obj_phys.vertex_groups[group_index].name
                                    if bone_names is not None and group_name not in bone_names:
                                        continue
                                    if group_name not in vertex_groups:
                                        vertex_groups[group_name] = []
                                    vertex_groups[group_name].append(vert.index)

                    # If zero vertex groups are assigned to this vertex, skip it
                    else:
                        continue

                # Remove any marked groups if they only have a tiny amount of vertices assigned
                remove_list = []
                for group in vertex_groups.keys():
                    if len(vertex_groups[group]) < 4:
                        remove_list.append(group)
                for group in remove_list:
                    del vertex_groups[group]

                # If no vertex group met the settings, there is nothing to generate for this object
                if len(vertex_groups) == 0:
                    bpy.data.objects.remove(obj_phys)
                    obj.hide_set(False)
                    continue

                # Split up geometry into loose separate pieces, for each marked vertex group
                hull_parts = []
                for marked_group in vertex_groups.keys():
                    bpy.ops.object.mode_set(mode="EDIT")
                    bpy.ops.mesh.select_all(action='DESELECT')
                    bpy.ops.object.mode_set(mode="OBJECT")
                    for vert_index in vertex_groups[marked_group]:
                        obj_phys.data.vertices[vert_index].select = True

                    # Convert the new loose piece into a convex hull
                    bpy.ops.object.mode_set(mode="EDIT")
                    bpy.ops.mesh.duplicate_move()
                    bpy.ops.mesh.separate(type='SELECTED')
                    bpy.ops.object.mode_set(mode="OBJECT")
                    hull_part = [o for o in bpy.context.selected_objects if o != obj_phys][0]
                    hull_parts.append(hull_part)

                    bpy.context.view_layer.objects.active = hull_part
                    obj_phys.select_set(False)
                    bpy.ops.object.mode_set(mode="EDIT")
                    bpy.ops.mesh.select_all(action='SELECT')
                    bpy.ops.mesh.decimate(
                        ratio=bpy.context.scene.SrcEngCollProperties.Decimate_Ratio)
                    bpy.ops.mesh.dissolve_limited(
                        angle_limit=0.174533, delimit={'NORMAL'})
                    bpy.ops.mesh.quads_convert_to_tris(
                        quad_method='BEAUTY', ngon_method='BEAUTY')
                    bpy.ops.mesh.convex_hull(join_triangles=False)
                    bpy.ops.object.mode_set(mode="OBJECT")

                    for group in list(hull_part.vertex_groups):
                        if group.name != marked_group:
                            hull_part.vertex_groups.remove(group)
                    hull_part.vertex_groups[marked_group].add([vert.index for vert in hull_part.data.vertices],1.0,type="REPLACE")
                    hull_part.name = "VERTGROUP_" + marked_group
                    hull_part.select_set(False)
                    total_hull_count += 1
                    bpy.context.view_layer.objects.active = obj_phys
                    obj_phys.select_set(True)

                bpy.data.objects.remove(obj_phys)
                for part in hull_parts:
                    part.select_set(True)
                bpy.context.view_layer.objects.active = hull_parts[0]
                bpy.ops.object.join()
                obj_phys = bpy.context.active_object
                obj_phys.name = obj.name + "_phys"

                if skip_size > 0:
                    bpy.ops.object.mode_set(mode="EDIT")
                    bpy.ops.mesh.select_all(action='DESELECT')
                    bpy.ops.object.mode_set(mode="OBJECT")
                    skip_amount = select_thin_hulls(obj_phys, skip_size)
                    bpy.ops.object.mode_set(mode="EDIT")
                    bpy.ops.mesh.delete(type='VERT')
                    bpy.ops.object.mode_set(mode="OBJECT")
                    total_hull_count -= skip_amount

                # Begin finalizing
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_all(action='SELECT')
                bpy.ops.mesh.normals_make_consistent(inside=False)
                bpy.ops.mesh.mark_sharp(clear=True)
                bpy.ops.mesh.mark_seam(clear=True)
                bpy.ops.object.mode_set(mode='OBJECT')
                bpy.ops.object.shade_smooth()

                # Re-add armature modifier
                if armature is not None:
                    armature_modifier = obj_phys.modifiers.new(name="ArmaturePhys",type="ARMATURE")
                    armature_modifier.object = armature

                # Setup collection
                collection_phys = get_phys_collection(obj_phys.name, root_collection)

                # Move the new collision model into its own collection, unlinking it from all others
                move_to_collection(obj_phys, collection_phys)

                # Replace spaces with underscores - otherwise compiling the QC can fail due to misread syntax
                sanitize_names(obj, obj_phys, collection_phys)

                # Cleanup materials
                bpy.ops.object.mode_set(mode='OBJECT')
                assign_phys_material(bpy.context.active_object)

                # Finalize transforms and restore the original object's origin point
                bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
                set_origin(obj.matrix_world.translation)
                                    
                obj_results.append(obj_phys.name)
                obj.select_set(False)

        display_msg_box(
            "Generated rigged collision mesh(es) with total hull count of " + str(total_hull_count) + ".", "Info", "INFO")

        for obj in obj_results:
            bpy.data.objects[obj].select_set(True)


        return {'FINISHED'}
    

# Split Up Collision Mesh operator

class SplitUpSrcCollision(LongOperation, bpy.types.Operator):
    """Splits up a selected collision model into multiple separate objects, with every part adhering to a hull limit based on the Split Increment setting"""
    bl_idname = "object.src_eng_split"
    bl_label = "Split Up Collision Mesh"
    bl_options = {'REGISTER', 'UNDO'}

    def run(self, context):

        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one mesh object must be selected, in Object Mode.", "Info", "INFO")

            return {'FINISHED'}

        split_increment = bpy.context.scene.SrcEngCollProperties.Split_Increment

        if len(objs) >= 1:
            total_part_count = 0
            active_obj = bpy.context.active_object
            if active_obj.type != "MESH":
                active_obj = objs[0]
                
            new_selected = list()

            for obj in objs:
                obj.select_set(False)

            for obj in objs:
                yield (objs.index(obj), len(objs), obj.name)
                if self.cancel_requested:
                    break

                bpy.ops.object.select_all(action='DESELECT')

                root_collection = get_root_collection()

                # An object that is not in the current view layer can't be made active
                try:
                    bpy.context.view_layer.objects.active = obj
                except RuntimeError:
                    continue

                obj.select_set(True)
                original_origin = obj.matrix_world.translation.copy()

                bpy.ops.object.transform_apply(
                    location=True, rotation=True, scale=True)
                original_name = obj.name
                obj_collections = [
                    c for c in bpy.data.collections if obj.name in c.objects.keys()]
                
                for c in obj_collections:
                    if "_part_" in c.name:
                        display_msg_box(
                            "A selected collision mesh is inside a collection with '_part_' inside the name, indicating it's already split up. Rename the collection so that it ends in '_phys', and try again.", "Error", "ERROR")
                        return {'FINISHED'}
                if "_part_" in obj.name:
                    display_msg_box(
                        "A collision model you're trying to split up already has '_part_' in its name, indicating that it's already been split up.\nRename the mesh object first so its name ends in '_phys' and try again.", "Error", "ERROR")
                    return {'FINISHED'}

                bpy.ops.object.mode_set(mode='OBJECT')

                # Nothing to split
                if len(obj.data.vertices) == 0:
                    continue

                # Restore the original object's origin point. Every part is a copy of this object, so all parts get the same origin
                set_origin(original_origin)

                # Find the hulls in the mesh data. Separating every hull into its own object is very slow on high hull counts
                me = obj.data
                bm = bmesh.new()
                bm.from_mesh(me)
                deform_layer = bm.verts.layers.deform.active
                hulls = bmesh_get_hull_islands(bm)

                # Split up into parts of hulls that are close together, based on the Split Increment
                hull_centers = [sum((vert.co for vert in hull), mathutils.Vector((0.0, 0.0, 0.0))) / len(hull) for hull in hulls]
                hull_groups = [[hulls[index] for index in group] for group in group_hulls_spatially(hull_centers, split_increment)]
                new_parts = []

                for i, hull_group in enumerate(hull_groups):
                    bm_part = bmesh_copy_hulls(hull_group, deform_layer)

                    # The part is a copy of the original object, so it keeps the parent, vertex groups, modifiers and QC overrides
                    part_name = original_name + "_part_" + str(i).zfill(3)
                    # The mesh is copied too, because the vertex group names and material slots are stored in it
                    new_group_obj = obj.copy()
                    new_group_obj.data = me.copy()
                    if new_group_obj.data.shape_keys is not None:
                        new_group_obj.shape_key_clear()
                    bm_part.to_mesh(new_group_obj.data)
                    bm_part.free()
                    new_group_obj.name = part_name
                    new_group_obj.data.name = part_name
                    total_part_count += 1

                    # Check if collection for this part already exists. If not, create it
                    if new_group_obj.name not in bpy.data.collections.keys():
                        new_group_collection = bpy.data.collections.new(
                            new_group_obj.name)
                    else:
                        new_group_collection = bpy.data.collections[new_group_obj.name]

                    if new_group_collection.name not in root_collection.children.keys():
                        root_collection.children.link(new_group_collection)

                    new_group_collection.objects.link(new_group_obj)
                    new_parts.append(new_group_obj)

                bm.free()
                new_selected.extend(reversed(new_parts))

                # Clean up
                bpy.data.objects.remove(obj)
                if me.users == 0:
                    bpy.data.meshes.remove(me)
                if original_name in bpy.data.collections.keys():
                    bpy.data.collections.remove(
                        bpy.data.collections[original_name])

            bpy.context.view_layer.update()

            # A part can't be selected if its collection is excluded from the view layer
            for obj in new_selected:
                try:
                    obj.select_set(True)
                except RuntimeError:
                    continue
            try:
                bpy.context.view_layer.objects.active = new_selected[0]
            except (IndexError, RuntimeError):
                bpy.context.view_layer.objects.active = None

        total_part_count = str(total_part_count)
        display_msg_box(
            "Split up collision mesh into " + total_part_count + " part(s).", "Info", "INFO")


        return {'FINISHED'}


# Merge Adjacent Similars: helpers

# Two hulls are adjacent if the gap between them is at most this share of the diagonal of the smaller one
MERGE_ADJACENT_TOLERANCE = 0.02
# A hull is compared with this many of the hulls whose centers are nearest
MERGE_NEIGHBORS = 12


class MergeHull:
    ''' One convex hull of Merge Adjacent Similars: the points and faces of the hull, in world space.
    source_volume is the volume of the hulls that it was merged from. The difference with volume is what the
    merges have filled in '''
    __slots__ = ("points", "faces", "volume", "source_volume", "group", "low", "high", "pad", "bvh", "center")

    def __init__(self, points, faces, volume, group, source_volume):
        self.points = points
        self.faces = faces
        self.volume = volume
        self.source_volume = source_volume
        self.group = group
        self.low = mathutils.Vector([min(point[axis] for point in points) for axis in range(3)])
        self.high = mathutils.Vector([max(point[axis] for point in points) for axis in range(3)])
        self.pad = max(MERGE_ADJACENT_TOLERANCE * (self.high - self.low).length, 0.000001)
        self.bvh = None
        self.center = sum(points, mathutils.Vector()) / len(points)

    @classmethod
    def from_points(cls, points, group, source_volume=None):
        ''' The convex hull around the points. Returns None if there is none (too few points, or all flat) '''
        bm = bmesh.new()
        for point in points:
            bm.verts.new(point)
        faces = []
        volume = 0.0
        try:
            result = bmesh.ops.convex_hull(bm, input=bm.verts, use_existing_faces=False)
            bmesh.ops.delete(bm, geom=list(set(result["geom_unused"] + result["geom_interior"])), context='VERTS')
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
            bm.verts.index_update()
            hull_points = [vert.co.copy() for vert in bm.verts]
            faces = [tuple(vert.index for vert in face.verts) for face in bm.faces]
            volume = abs(bm.calc_volume(signed=True))
        except (RuntimeError, ValueError):
            faces = []
        bm.free()
        if len(faces) < 4 or not volume > 0.0:
            return None
        return cls(hull_points, faces, volume, group, volume if source_volume is None else source_volume)

    @staticmethod
    def volume_around(points):
        ''' Volume of the convex hull around the points, or 0.0 if there is none. Much faster than from_points:
        the hull is not cleaned up, and its volume is summed from its faces and a point inside it '''
        bm = bmesh.new()
        for point in points:
            bm.verts.new(point)
        volume = 0.0
        try:
            result = bmesh.ops.convex_hull(bm, input=bm.verts, use_existing_faces=False)
            inside = sum(points, mathutils.Vector()) / len(points)
            for element in result["geom"]:
                if isinstance(element, bmesh.types.BMFace):
                    verts = element.verts
                    first = verts[0].co - inside
                    for index in range(1, len(verts) - 1):
                        volume += abs(first.dot((verts[index].co - inside).cross(verts[index + 1].co - inside)))
        except (RuntimeError, ValueError):
            volume = 0.0
        bm.free()
        return volume / 6.0

    def tree(self):
        if self.bvh is None:
            self.bvh = bvhtree.BVHTree.FromPolygons(self.points, self.faces)
        return self.bvh

    def box_near(self, other):
        ''' The bounding boxes, each made larger by its own tolerance, overlap '''
        pad = self.pad + other.pad
        return all(self.low[axis] - pad <= other.high[axis] and other.low[axis] - pad <= self.high[axis] for axis in range(3))

    def touches(self, other):
        ''' The gap between the two hulls is at most the tolerance of the smaller one. Hulls that overlap also touch '''
        tolerance = min(self.pad, other.pad)
        if any(self.low[axis] - tolerance > other.high[axis] or other.low[axis] - tolerance > self.high[axis] for axis in range(3)):
            return False
        for hull, points in ((other, self.points), (self, other.points)):
            tree = hull.tree()
            for point in points:
                if tree.find_nearest(point, tolerance)[0] is not None:
                    return True
        return len(self.tree().overlap(other.tree())) > 0

    def add_to(self, bm):
        ''' Adds the hull to a bmesh. If it has a vertex group, the vertices are fully weighted to it '''
        # The layer is made before the vertices: a new layer makes earlier references to vertices invalid
        deform_layer = bm.verts.layers.deform.verify() if self.group is not None else None
        verts = [bm.verts.new(point) for point in self.points]
        if deform_layer is not None:
            for vert in verts:
                vert[deform_layer][self.group] = 1.0
        for face in self.faces:
            bm.faces.new([verts[index] for index in face])


class HullMerger:
    ''' Merges adjacent, similar hulls. hulls: MergeHull by id. similarity: 0.5 to 1.

    Two hulls can be merged if
    - they are weighted to the same bone (or to none),
    - their volumes and their face counts are similar: the smaller is at least similarity times the larger,
    - they touch (see MergeHull.touches).
    There are two kinds of merges:
    - A merge that fills in little: of the volume of the merged hull, at most (1 - similarity) is not volume of
      the original hulls. Such a hull can be merged again, until no pair is left.
    - A merge that fills in more, such as the tread and the riser of a step that become a wedge. These are done
      after the others, with the hulls that were not merged yet. A hull takes part in one such merge per run at
      most, and only with a hull whose center is near (as before Round 16), so that the result stays
      predictable. Run the operator again to merge further.
    Of the first kind, the pair that fills in the least is merged first. Of the second kind, the pair whose
    centers are nearest: that gives compact hulls (tread with riser, not tread with the next tread).

    A hull is only compared with the MERGE_NEIGHBORS hulls whose centers are nearest to it. Without that limit,
    hulls that all overlap each other (a deep Extrude Factor) would each be compared with every other hull.
    run() is a generator that yields the progress (0 to 1). If it is not run to the end, hulls is still valid '''

    def __init__(self, hulls, similarity):
        self.hulls = hulls
        self.similarity = similarity
        self.limit = 1.0 - similarity
        self.merged_count = 0
        self.candidates = {hull_id: set() for hull_id in hulls}
        # The hull that a merged hull went into
        self.successor = {}
        self.heap = []
        # Filled in share by pair of hulls, see filled_in
        self.pair_cost = {}

    def current(self, hull_id):
        ''' The hull that this hull is part of now '''
        while hull_id in self.successor:
            hull_id = self.successor[hull_id]
        return hull_id

    def neighbors(self, hull_id):
        ''' The hulls near this one, as they are now, in a fixed order '''
        return sorted({self.current(other_id) for other_id in self.candidates[hull_id]} - {hull_id})

    def similar(self, a, b):
        return (a.group == b.group
                and min(a.volume, b.volume) >= max(a.volume, b.volume) * self.similarity
                and min(len(a.faces), len(b.faces)) >= max(len(a.faces), len(b.faces)) * self.similarity)

    def filled_in(self, id_a, id_b):
        ''' Share of the volume of the merged hull of the two that is not volume of the original hulls.
        None if the two can't be merged. The result is kept: the same pair is asked for more than once '''
        key = (min(id_a, id_b), max(id_a, id_b))
        if key not in self.pair_cost:
            a = self.hulls[id_a]
            b = self.hulls[id_b]
            cost = None
            if self.similar(a, b) and a.touches(b):
                volume = MergeHull.volume_around(a.points + b.points)
                if volume > 0.0:
                    cost = round(max(0.0, volume - a.source_volume - b.source_volume) / volume, 6)
            self.pair_cost[key] = cost
        return self.pair_cost[key]

    def consider(self, id_a, id_b):
        ''' Puts the pair on the heap if it can be merged and fills in little '''
        cost = self.filled_in(id_a, id_b)
        if cost is not None and cost <= self.limit + 0.000001:
            heapq.heappush(self.heap, (cost, min(id_a, id_b), max(id_a, id_b)))

    def merge(self, id_a, id_b, merged_id):
        ''' Merges the two hulls. Returns the hulls that are near the merged hull, or None if it failed '''
        a = self.hulls[id_a]
        b = self.hulls[id_b]
        merged = MergeHull.from_points(a.points + b.points, a.group, a.source_volume + b.source_volume)
        if merged is None:
            return None
        return self.replace(id_a, id_b, merged, merged_id)

    def replace(self, id_a, id_b, merged, merged_id):
        ''' Puts the merged hull in the place of the two. Returns the hulls that are near it '''
        near = set(self.neighbors(id_a)) | set(self.neighbors(id_b))
        near -= {id_a, id_b}
        del self.hulls[id_a]
        del self.hulls[id_b]
        del self.candidates[id_a]
        del self.candidates[id_b]
        self.successor[id_a] = merged_id
        self.successor[id_b] = merged_id
        self.hulls[merged_id] = merged
        near = [other_id for other_id in sorted(near) if merged.box_near(self.hulls[other_id])]
        # A merged hull keeps more neighbors than a new one: it is larger. Hulls that it can be merged with now
        # come first, then the nearest
        if len(near) > 3 * MERGE_NEIGHBORS:
            near.sort(key=lambda other_id: (not self.similar(merged, self.hulls[other_id]),
                                            (self.hulls[other_id].center - merged.center).length_squared, other_id))
            near = sorted(near[:3 * MERGE_NEIGHBORS])
        self.candidates[merged_id] = set(near)
        for other_id in near:
            self.candidates[other_id].add(merged_id)
        self.merged_count += 1
        return near

    def run(self):
        # The hulls near every hull: the nearest centers, if the bounding boxes are near each other too
        order = sorted(self.hulls)
        initial_count = len(order)
        tree = kdtree.KDTree(len(order))
        for index, hull_id in enumerate(order):
            tree.insert(self.hulls[hull_id].center, index)
        tree.balance()
        for position, hull_id in enumerate(order):
            if position % 64 == 0:
                yield 0.2 * position / initial_count
            hull = self.hulls[hull_id]
            for _co, index, _distance in tree.find_n(hull.center, MERGE_NEIGHBORS + 1):
                other_id = order[index]
                if other_id != hull_id and hull.box_near(self.hulls[other_id]):
                    self.candidates[hull_id].add(other_id)
                    self.candidates[other_id].add(hull_id)
        for position, hull_id in enumerate(order):
            if position % 64 == 0:
                yield 0.2 + 0.2 * position / initial_count
            for other_id in self.neighbors(hull_id):
                if other_id > hull_id:
                    self.consider(hull_id, other_id)

        # Merges that fill in little: the cheapest pair first, until none is left
        next_id = max(self.hulls, default=-1) + 1
        first_merged_id = next_id
        while self.heap:
            _filled, id_a, id_b = heapq.heappop(self.heap)
            if id_a not in self.hulls or id_b not in self.hulls:
                continue
            near = self.merge(id_a, id_b, next_id)
            if near is None:
                continue
            for other_id in near:
                self.consider(other_id, next_id)
            next_id += 1
            if self.merged_count % 16 == 0:
                yield 0.4 + 0.3 * min(1.0, self.merged_count / initial_count)

        # Merges that fill in more: only hulls that were not merged above, every hull once at most
        pairs = []
        for position, id_a in enumerate(sorted(self.hulls)):
            if position % 64 == 0:
                yield 0.7 + 0.2 * position / len(self.hulls)
            if id_a >= first_merged_id:
                break
            a = self.hulls[id_a]
            for id_b in self.neighbors(id_a):
                if id_b <= id_a or id_b >= first_merged_id:
                    continue
                b = self.hulls[id_b]
                # Only hulls whose centers are near each other, compared with their size
                distance = (a.center - b.center).length / max(a.volume, b.volume) ** (1 / 3)
                if not distance < 2.5:
                    continue
                cost = self.filled_in(id_a, id_b)
                if cost is not None:
                    pairs.append((round(distance, 4), cost, id_a, id_b))
        pairs.sort()
        for position, (_distance, _filled, id_a, id_b) in enumerate(pairs):
            if id_a in self.hulls and id_b in self.hulls:
                if self.merge(id_a, id_b, next_id) is None:
                    continue
                next_id += 1
                if self.merged_count % 16 == 0:
                    yield 0.9 + 0.1 * position / len(pairs)


# Merge Adjacent Similars operator

class Cleanup_MergeAdjacentSimilars(LongOperation, bpy.types.Operator):
    """Merges convex hulls with similar adjacent hulls aggressively, lowering the final amount of hulls & producing a less accurate, but more performant model. If original model was already low-poly to begin with, you probably won't need this"""
    bl_idname = "object.src_eng_cleanup_merge_similars"
    bl_label = "Merge Adjacent Similars"
    bl_options = {'REGISTER', 'UNDO'}

    def run(self, context):
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one mesh object must be selected, in Object Mode.", "Info", "INFO")

            return {'FINISHED'}


        if len(objs) >= 1:
            initial_hull_count = 0
            merged_count = 0
            similarity_threshold = bpy.context.scene.SrcEngCollProperties.Similar_Factor * 0.01
            active_obj = bpy.context.active_object
            if active_obj.type != "MESH":
                active_obj = objs[0]

            for obj in objs:
                obj.select_set(False)

            for obj in objs:
                yield (objs.index(obj), len(objs), obj.name)
                if self.cancel_requested:
                    break
                # Nothing to merge if the object has fewer than two hulls. Skip it before modifying anything
                if count_loose_geometry(obj) < 2:
                    continue

                original_origin = obj.matrix_world.translation.copy()
                bpy.ops.object.select_all(action='DESELECT')

                work_obj = obj
                bpy.context.view_layer.objects.active = obj
                obj.select_set(True)
                
                # Make sure no faces are selected
                bpy.ops.object.mode_set(mode='OBJECT')
                bpy.ops.object.mode_set(mode='EDIT')
                bpy.ops.mesh.reveal()
                bpy.ops.mesh.select_mode(type='FACE')
                bpy.ops.mesh.select_all(action='DESELECT')
                bpy.ops.object.mode_set(mode='OBJECT')
                # Remember the parent, so it can be restored afterwards. Rigged collision needs its armature parent
                saved_parent = obj.parent
                saved_parent_type = obj.parent_type
                saved_parent_bone = obj.parent_bone
                bpy.ops.object.parent_clear(type='CLEAR_KEEP_TRANSFORM')
                bpy.ops.object.transform_apply(
                    location=True, rotation=True, scale=True)

                # Begin Bmesh processing
                me = work_obj.data
                bm = bmesh.new()
                bm_processed = bmesh.new()

                bm.from_mesh(me)
                bm.verts.index_update()
                deform_layer = bm.verts.layers.deform.verify()
                bm.verts.ensure_lookup_table()

                # Every hull is rebuilt as a convex hull. A hull that can't be rebuilt (it is flat) is kept as it is
                merge_hulls = {}
                for hull in bmesh_get_hulls(bm, verts=bm.verts):
                    initial_hull_count += 1
                    # The vertex group of the hull, so that rigged collision keeps its weights through the merge
                    hull_group = hull[0][deform_layer].keys()[0] if len(hull[0][deform_layer]) != 0 else None
                    merge_hull = MergeHull.from_points([work_obj.matrix_world @ vert.co for vert in hull], hull_group)
                    if merge_hull is None:
                        kept_bm = bmesh_copy_hulls([hull], deform_layer)
                        bmesh_join(bm_processed, kept_bm, hull_group)
                        kept_bm.free()
                    else:
                        merge_hulls[len(merge_hulls)] = merge_hull

                # Merge. If the operation is cancelled, the hulls that were merged so far are kept
                merger = HullMerger(merge_hulls, similarity_threshold)
                for fraction in merger.run():
                    yield (objs.index(obj) + fraction, len(objs), obj.name)
                    if self.cancel_requested:
                        break
                merged_count += merger.merged_count

                for merge_hull in merger.hulls.values():
                    merge_hull.add_to(bm_processed)

                # Finally update mesh
                bm_processed.to_mesh(me)
                me.update()
                bm.clear()
                bm.free()
                bm_processed.clear()
                bm_processed.free()

                # End Bmesh processing

                # Cleanup mesh
                bpy.ops.object.mode_set(mode='OBJECT')
                bpy.ops.object.mode_set(mode='EDIT')
                bpy.ops.mesh.select_all(action='DESELECT')
                bpy.ops.mesh.select_mode(
                    use_extend=False, use_expand=False, type='VERT')
                bpy.ops.mesh.select_all(action='DESELECT')
                bpy.ops.object.mode_set(mode='OBJECT')
                bpy.ops.object.shade_smooth()

                # Reset dimensions and apply final transforms
                bpy.ops.object.transform_apply(
                    location=True, rotation=True, scale=True)
                set_origin(original_origin)

                # Restore the original parent, keeping the object exactly where it is
                if saved_parent is not None:
                    bpy.context.view_layer.update()
                    world_matrix = obj.matrix_world.copy()
                    obj.parent = saved_parent
                    obj.parent_type = saved_parent_type
                    if saved_parent_type == 'BONE':
                        obj.parent_bone = saved_parent_bone
                    obj.matrix_world = world_matrix
            
            for obj in objs:
                obj.select_set(True)
            bpy.context.view_layer.objects.active = active_obj

            display_msg_box(
                "Processed original " + str(initial_hull_count) + " hull(s).\nMerged " + str(merged_count) + " pair(s) of hulls. " + str(initial_hull_count - merged_count) + " hull(s) are left.", "Info", "INFO")


        return {'FINISHED'}

# Process Thin Hulls operator

class Cleanup_ProcessThinHulls(bpy.types.Operator):
    """Finds thin hulls, based on the Thin Threshold setting, and optionally takes action on them, based on the mode set"""
    bl_idname = "object.src_eng_cleanup_process_thin_hulls"
    bl_label = "Process Thin Hulls"
    bl_options = {'REGISTER', 'UNDO'}

    @preserve_state
    def execute(self, context):
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one mesh object must be selected, in Object Mode.", "Info", "INFO")

            return {'FINISHED'}

        thin_mode = bpy.context.scene.SrcEngCollProperties.Thin_Mode

        if len(objs) >= 1:
            amount_selected = 0
            thin_threshold = bpy.context.scene.SrcEngCollProperties.Thin_Threshold * 0.01

            active_obj = bpy.context.active_object
            if active_obj.type != "MESH":
                active_obj = objs[0]

            for obj in objs:
                obj.select_set(False)

            for obj in objs:
                bpy.ops.object.select_all(action='DESELECT')

                bpy.context.view_layer.objects.active = obj
                obj.select_set(True)

                amount_selected += select_thin_hulls(obj, thin_threshold)
                
            for obj in objs:
                obj.select_set(True)

            bpy.context.view_layer.objects.active = active_obj

            if amount_selected > 0:
                bpy.ops.object.mode_set(mode='EDIT')
                
                if thin_mode == "find":
                    area = get_3d_viewport()
                    if area is not None:
                        area.spaces[0].shading.type = 'WIREFRAME'
                    display_msg_box(
                        "Selected " + str(amount_selected) + " thin hull(s).", "Info", "INFO")
                elif thin_mode == "remove":
                    bpy.ops.mesh.delete(type='VERT')
                    bpy.ops.object.mode_set(mode='OBJECT')
                    display_msg_box(
                        "Deleted " + str(amount_selected) + " thin hull(s).", "Info", "INFO")
                    
                elif thin_mode == "merge":
                    original_count = sum(count_loose_geometry(o) for o in objs)
                    bpy.ops.mesh.remove_doubles(threshold=0.0001, use_unselected=True)
                    bpy.ops.object.mode_set(mode='OBJECT')
                    # Process every selected object, not only the last one
                    force_convex(objs)
                    new_count = sum(count_loose_geometry(o) for o in objs)
                    for o in objs:
                        o.select_set(True)
                    bpy.context.view_layer.objects.active = active_obj

                    bpy.ops.object.transform_apply(
                        location=False, rotation=True, scale=True)
                    
                    display_msg_box(
                        "Merged " + str(original_count - new_count) + " thin hull(s) with adjacent hulls", "Info", "INFO")
            else:
                display_msg_box(
                    "No thin hulls found. Try increasing the Thin Threshold setting.", "Info", "INFO")

        return {'FINISHED'}

# Force Convex operator

class Cleanup_ForceConvex(LongOperation, bpy.types.Operator):
    """Forces all existing hulls in the selected object to be convex. Warning: This operator will remove any non-manifold geometry, along with UV maps and vertex colors"""
    bl_idname = "object.src_eng_cleanup_force_convex"
    bl_label = "Force Convex"
    bl_options = {'REGISTER', 'UNDO'}

    def run(self, context):
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one mesh object must be selected, in Object Mode.", "Info", "INFO")

            return {'FINISHED'}
        
        active_obj = bpy.context.active_object
        if active_obj.type != "MESH":
            active_obj = objs[0]

        total_hull_count = 0
        for obj in objs:
            yield (objs.index(obj), len(objs), obj.name)
            if self.cancel_requested:
                break
            total_hull_count += force_convex([obj], preserve_weights=True)

        for obj in objs:
            obj.select_set(True)
        bpy.context.view_layer.objects.active = active_obj

        display_msg_box(
            "Processed " + str(total_hull_count) + " hulls.", "Info", "INFO")

        return {'FINISHED'}
    

class Cleanup_CountHulls(bpy.types.Operator):
    """Counts all loose mesh islands in the selected object(s) and prints out the result, without modifying the mesh(es). Note that this will work on non-collision meshes too"""
    bl_idname = "object.src_eng_cleanup_count_hulls"
    bl_label = "Count Hulls"
    bl_options = {'REGISTER'}

    @preserve_state
    def execute(self, context):
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one mesh object must be selected, in Object Mode.", "Info", "INFO")

            return {'FINISHED'}
        
        if len(objs) >= 1:
            total_hull_count = 0
            
            for obj in objs:
                total_hull_count += count_loose_geometry(obj)
            
        display_msg_box(
            "Counted " + str(total_hull_count) + " hull(s).", "Info", "INFO")

        return {'FINISHED'}

# Process Inside Hulls: helpers

# A hull is compared with this many of the hulls whose centers are nearest
INSIDE_NEIGHBORS = 24
# A hull is inside one larger hull if at most this share of its volume is outside it
INSIDE_SINGLE_UNCOVERED_FRACTION = 0.1
# A hull is covered by other hulls if at most this share of its volume is outside all of them
INSIDE_UNCOVERED_FRACTION = 0.01
# The check of one hull stops (the hull is kept) when it has been cut into more pieces than this
INSIDE_MAX_PIECES = 64


def box_planes(bbox_min, bbox_max):
    ''' The six sides of a bounding box, as (normal, offset) planes that point outward '''
    planes = []
    for axis in range(3):
        normal = mathutils.Vector((0.0, 0.0, 0.0))
        normal[axis] = 1.0
        planes.append((normal, bbox_max[axis]))
        planes.append((-normal, -bbox_min[axis]))
    return planes


def convex_split(points, normal, offset, tolerance):
    ''' Cuts a convex shape (the points are its corners) by a plane. Returns (front, back): the corners of the
    part in front of the plane and of the part behind it. A part is None if the shape has nothing on that side '''
    distances = [normal.dot(point) - offset for point in points]
    if all(distance <= tolerance for distance in distances):
        return None, points
    if all(distance >= -tolerance for distance in distances):
        return points, None

    front = [point for point, distance in zip(points, distances) if distance >= -tolerance]
    back = [point for point, distance in zip(points, distances) if distance <= tolerance]
    # The corners that the cut adds are on the edges that cross the plane
    bm = bmesh.new()
    for point in points:
        bm.verts.new(point)
    try:
        bmesh.ops.convex_hull(bm, input=bm.verts, use_existing_faces=False)
        bm.verts.index_update()
        for edge in bm.edges:
            first = distances[edge.verts[0].index]
            second = distances[edge.verts[1].index]
            if (first > tolerance and second < -tolerance) or (first < -tolerance and second > tolerance):
                cut = edge.verts[0].co.lerp(edge.verts[1].co, first / (first - second))
                front.append(cut)
                back.append(cut)
    except (RuntimeError, ValueError):
        pass
    bm.free()
    return front, back


def hull_uncovered_volume(points, covers, tolerance, limit):
    ''' Volume of the part of a convex hull (the points are its corners) that is outside all covering hulls.
    covers: list of (planes, bbox_min, bbox_max), the planes as (normal, offset) that point outward.
    The hull is cut along the planes of every covering hull. What is behind all planes of a covering hull is
    inside it, and is dropped. Returns None as soon as more than limit is found to be outside, or if the hull
    falls apart into too many pieces: the hull is then not covered '''
    pieces = [points]
    outside = 0.0
    for cover_index, (planes, _bbox_min, _bbox_max) in enumerate(covers):
        remaining = []
        for piece in pieces:
            rest = piece
            for normal, offset in planes:
                front, rest = convex_split(rest, normal, offset, tolerance)
                if front is not None and len(front) >= 4 and MergeHull.volume_around(front) > 0.0:
                    remaining.append(front)
                if rest is None:
                    break
        if len(remaining) > INSIDE_MAX_PIECES:
            return None

        # A piece that no later covering hull can reach stays outside
        pieces = []
        for piece in remaining:
            low = [min(point[axis] for point in piece) for axis in range(3)]
            high = [max(point[axis] for point in piece) for axis in range(3)]
            reachable = any(all(low[axis] <= later_max[axis] + tolerance and later_min[axis] - tolerance <= high[axis] for axis in range(3))
                            for _planes, later_min, later_max in covers[cover_index + 1:])
            if reachable:
                pieces.append(piece)
            else:
                outside += MergeHull.volume_around(piece)
                if outside > limit:
                    return None
        if not pieces:
            break
    return outside


# Process Inside Hulls operator

class Cleanup_ProcessInsideHulls(LongOperation, bpy.types.Operator):
    """Finds hulls that are (entirely or mostly) inside another hull, or covered by several other hulls together, and optionally takes action on them based on the mode set. Of identical hulls, one is kept"""
    bl_idname = "object.src_eng_cleanup_process_inside"
    bl_label = "Process Inside Hulls"
    bl_options = {'REGISTER', 'UNDO'}

    def run(self, context):
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one valid mesh object must be selected, in Object Mode.", "Info", "INFO")

            return {'FINISHED'}

        inside_mode = bpy.context.scene.SrcEngCollProperties.Inside_Mode

        if len(objs) >= 1:
            active_obj = bpy.context.active_object
            if active_obj.type != "MESH":
                active_obj = objs[0]
            
            for obj in objs:
                obj.select_set(False)

            amount_to_select = 0

            for obj in objs:
                yield (objs.index(obj), len(objs), obj.name)
                if self.cancel_requested:
                    break

                bpy.ops.object.select_all(action='DESELECT')

                bpy.context.view_layer.objects.active = obj
                obj.select_set(True)

                # Make sure nothing is selected
                bpy.ops.object.mode_set(mode='OBJECT')
                bpy.ops.object.mode_set(mode='EDIT')
                bpy.ops.mesh.reveal()
                bpy.ops.mesh.select_mode(type='VERT')
                bpy.ops.mesh.select_all(action='DESELECT')
                bpy.ops.object.mode_set(mode='OBJECT')

                bpy.context.view_layer.update()

                # Find the hulls in the mesh data. Separating every hull into its own object is very slow on high hull counts
                me = obj.data
                bm = bmesh.new()
                bm.from_mesh(me)
                bm.normal_update()
                bm.edges.index_update()
                bm.faces.index_update()

                # Gather the world-space data of every hull once, so that rotated, scaled or parented objects are handled correctly
                world_matrix = obj.matrix_world.copy()
                normal_matrix = world_matrix.to_3x3().inverted_safe().transposed()
                hull_data = []
                hull_face_centers = []
                for hull in bmesh_get_hull_islands(bm):
                    hull_faces = {f for v in hull for f in v.link_faces}
                    hull_edges = {e for v in hull for e in v.link_edges}
                    world_verts = [world_matrix @ v.co for v in hull]
                    # Planes are stored as (normal, offset), which is faster to test against many points
                    planes = []
                    for f in hull_faces:
                        plane_normal = (normal_matrix @ f.normal).normalized()
                        planes.append((plane_normal, plane_normal.dot(world_matrix @ f.calc_center_median())))
                    bbox_min = mathutils.Vector((min(v.x for v in world_verts), min(v.y for v in world_verts), min(v.z for v in world_verts)))
                    bbox_max = mathutils.Vector((max(v.x for v in world_verts), max(v.y for v in world_verts), max(v.z for v in world_verts)))
                    center = sum(world_verts, mathutils.Vector((0.0, 0.0, 0.0))) / len(world_verts)
                    indices = ([v.index for v in hull], [e.index for e in hull_edges], [f.index for f in hull_faces])
                    hull_data.append((indices, world_verts, planes, bbox_min, bbox_max, center, (bbox_max - bbox_min).length))
                    hull_face_centers.append([world_matrix @ f.calc_center_median() for f in hull_faces])
                bm.free()

                # KD-tree of the hull centers, so that every hull is only compared with the hulls near it
                hull_tree = kdtree.KDTree(len(hull_data))
                for hull_index, hull_entry in enumerate(hull_data):
                    hull_tree.insert(hull_entry[5], hull_index)
                hull_tree.balance()

                hulls_to_select = set()
                # The volume of a hull, computed when it is first needed
                hull_volumes = {}

                for outer_index, (outer_indices, outer_verts, outer_planes, outer_min, outer_max, outer_center, outer_size) in enumerate(hull_data):
                    if outer_index % 64 == 0:
                        yield (objs.index(obj) + 0.5 * outer_index / len(hull_data), len(objs), obj.name)
                        if self.cancel_requested:
                            hulls_to_select.clear()
                            break

                    tolerance = outer_size * 0.00001

                    # A center that is inside the bounding box is never further from the middle of the box than half its diagonal
                    nearby = hull_tree.find_range((outer_min + outer_max) * 0.5, outer_size * 0.50005 + 0.000001)

                    for found in nearby:
                        inner_index = found[1]
                        inner_indices, inner_verts, inner_planes, inner_min, inner_max, inner_center, inner_size = hull_data[inner_index]

                        # Only check hulls that are smaller than this hull, and centered within its bounding box
                        if inner_index == outer_index or inner_size >= outer_size:
                            continue
                        if not (outer_min[0] < inner_center[0] < outer_max[0]
                                and outer_min[1] < inner_center[1] < outer_max[1]
                                and outer_min[2] < inner_center[2] < outer_max[2]):
                            continue

                        # The center of the inner hull must be inside the outer hull...
                        if not point_behind_planes(inner_center, outer_planes):
                            continue

                        # ...and so must (nearly) all of its volume. Otherwise, a hull that pokes out
                        # would be removed, leaving a hole in the collision
                        if inner_index in hulls_to_select:
                            continue
                        inside_count = len([v for v in inner_verts if point_behind_planes(v, outer_planes, tolerance)])
                        if inside_count == len(inner_verts):
                            hulls_to_select.add(inner_index)
                            continue
                        if inner_index not in hull_volumes:
                            hull_volumes[inner_index] = MergeHull.volume_around(inner_verts)
                        inner_volume = hull_volumes[inner_index]
                        if inner_volume > 0.0:
                            cover = [(outer_planes + box_planes(outer_min, outer_max), outer_min, outer_max)]
                            if hull_uncovered_volume(inner_verts, cover, tolerance, INSIDE_SINGLE_UNCOVERED_FRACTION * inner_volume) is not None:
                                hulls_to_select.add(inner_index)
                        elif inside_count * 2 >= len(inner_verts):
                            # A flat hull has no volume: at least half of its vertices must be inside
                            hulls_to_select.add(inner_index)

                # Hulls that are covered by several other hulls together. No single one of those contains the hull,
                # so the check above does not find it. Of identical hulls, this also finds all but one.
                # The smallest hulls go first, and a hull that is found no longer counts as cover for the others:
                # two hulls can't be removed because of each other
                order = sorted(range(len(hull_data)), key=lambda hull_index: (hull_data[hull_index][6], hull_index))
                # The planes of a hull together with the sides of its bounding box. A hull that is not closed has
                # too few planes to enclose anything. With the box, it never counts for more than its own size
                cover_planes = {}

                def get_cover_planes(hull_index):
                    if hull_index not in cover_planes:
                        cover_planes[hull_index] = hull_data[hull_index][2] + box_planes(hull_data[hull_index][3], hull_data[hull_index][4])
                    return cover_planes[hull_index]

                for position, inner_index in enumerate(order):
                    if position % 64 == 0:
                        yield (objs.index(obj) + 0.5 + 0.5 * position / len(order), len(objs), obj.name)
                        if self.cancel_requested:
                            hulls_to_select.clear()
                            break
                    if inner_index in hulls_to_select:
                        continue
                    _indices, inner_verts, _planes, inner_min, inner_max, inner_center, inner_size = hull_data[inner_index]
                    tolerance = inner_size * 0.00001

                    # The nearest hulls that are still there, and whose bounding box overlaps
                    near = []
                    for _co, other_index, _distance in hull_tree.find_n(inner_center, INSIDE_NEIGHBORS + 1):
                        if other_index == inner_index or other_index in hulls_to_select:
                            continue
                        other_min, other_max = hull_data[other_index][3], hull_data[other_index][4]
                        if all(inner_min[axis] <= other_max[axis] + tolerance and other_min[axis] - tolerance <= inner_max[axis] for axis in range(3)):
                            near.append(other_index)
                    if not near:
                        continue

                    # A quick check first: the center, the middle of every face and every corner must be inside one
                    # of them. Almost every hull has a face on the outside of the model, and stops here
                    samples = [inner_center] + hull_face_centers[inner_index] + inner_verts
                    holders = set()
                    for sample in samples:
                        holder = next((other_index for other_index in near
                                       if point_behind_planes(sample, get_cover_planes(other_index), tolerance)), None)
                        if holder is None:
                            break
                        holders.add(holder)
                    else:
                        # The exact check: cut away everything that is inside the other hulls
                        volume = MergeHull.volume_around(inner_verts)
                        if volume > 0.0:
                            covers = [(get_cover_planes(other_index), hull_data[other_index][3], hull_data[other_index][4])
                                      for other_index in sorted(near, key=lambda other_index: (other_index not in holders, other_index))]
                            outside = hull_uncovered_volume(inner_verts, covers, tolerance, INSIDE_UNCOVERED_FRACTION * volume)
                            if outside is not None:
                                hulls_to_select.add(inner_index)

                amount_to_select += len(hulls_to_select)

                # Mark the inside hulls as selected
                for hull_index in hulls_to_select:
                    vert_indices, edge_indices, face_indices = hull_data[hull_index][0]
                    for index in vert_indices:
                        me.vertices[index].select = True
                    for index in edge_indices:
                        me.edges[index].select = True
                    for index in face_indices:
                        me.polygons[index].select = True

                bpy.ops.object.transform_apply(
                    location=False, rotation=True, scale=True)

            for obj in objs:
                obj.select_set(True)
            bpy.context.view_layer.objects.active = active_obj

            if amount_to_select > 0:
                bpy.ops.object.mode_set(mode="EDIT")

                if inside_mode == "find":
                    bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='VERT')
                    display_msg_box(
                        "Selected " + str(amount_to_select) + " hull(s).", "Info", "INFO")
                else:
                    bpy.ops.mesh.delete(type='VERT')
                    bpy.ops.object.mode_set(mode="OBJECT")
                    display_msg_box(
                        "Removed " + str(amount_to_select) + " hull(s).", "Info", "INFO")
            else:
                display_msg_box(
                    "No inside hulls found.", "Info", "INFO")


        return {'FINISHED'}
    

# Find Multiweighted Hulls operator

class Cleanup_FindMultiweightedHulls(bpy.types.Operator):
    """Finds rigged hulls that incorrectly have more than 1 vertex group assigned. Note that Source Engine requires that each hull have ONLY a single vertex group assigned in order for ragdoll collision to compile properly"""
    bl_idname = "object.src_eng_cleanup_find_multiweighted"
    bl_label = "Find Multiweighted Hulls"
    bl_options = {'REGISTER', 'UNDO'}

    @preserve_state
    def execute(self, context):
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one valid rigged mesh object must be selected, in Object Mode.", "Info", "INFO")

            return {'FINISHED'}

        active_obj = bpy.context.active_object
        if active_obj.type != "MESH":
            active_obj = objs[0]

        rigged_objs = [obj for obj in objs if len(obj.vertex_groups) > 0 and find_armature(obj) is not None]

        if len(rigged_objs) == 0:
            display_msg_box(
                "At least one *rigged* mesh object (meaning at least 1 vertex group assigned, along with an Armature parent or Armature modifier) must be selected, in Object Mode.", "Info", "INFO")
            return {'FINISHED'}

        amount_to_select = 0

        for obj in rigged_objs:

            bpy.ops.object.select_all(action='DESELECT')

            bpy.context.view_layer.objects.active = obj
            obj.select_set(True)

            # Make sure nothing is selected
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.reveal()
            bpy.ops.mesh.select_mode(type='VERT')
            bpy.ops.mesh.select_all(action='DESELECT')
            bpy.ops.object.mode_set(mode='OBJECT')

            bm = bmesh.new()
            bm.from_mesh(obj.data)
            bm.verts.index_update()
            bm.edges.index_update()
            bm.faces.index_update()
            deform_layer = bm.verts.layers.deform.verify()

            verts_to_select = set()
            edges_to_select = set()
            faces_to_select = set()

            for hull in bmesh_get_hulls(bm, verts=bm.verts):

                # Gather every vertex group used anywhere in this hull. A hull is multiweighted if its vertices
                # use more than one group in total, even if no single vertex has more than one group
                hull_groups = set()
                for v in hull:
                    for group_index, weight in v[deform_layer].items():
                        if weight > 0:
                            hull_groups.add(group_index)

                if len(hull_groups) > 1:
                    amount_to_select += 1
                    for v in hull:
                        verts_to_select.add(v.index)
                        for e in v.link_edges:
                            edges_to_select.add(e.index)
                        for f in v.link_faces:
                            faces_to_select.add(f.index)

            bm.free()

            # Mark the multiweighted hulls as selected
            for index in verts_to_select:
                obj.data.vertices[index].select = True
            for index in edges_to_select:
                obj.data.edges[index].select = True
            for index in faces_to_select:
                obj.data.polygons[index].select = True

        for obj in objs:
            obj.select_set(True)
        bpy.context.view_layer.objects.active = active_obj

        if amount_to_select > 0:
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='VERT')
            display_msg_box(
                "Selected " + str(amount_to_select) + " multiweighted rigged hull(s).", "Info", "INFO")
        else:
            display_msg_box(
                "No multiweighted hulls found.", "Info", "INFO")

        return {'FINISHED'}


# Shrinkwrap to Visuals operator

class Cleanup_Shrinkwrap(LongOperation, bpy.types.Operator):
    '''Tightens the shape of the selected collision mesh(es) by shrinkwrapping to the original visual 
    (source) mesh, while maintaining convexity. Has no effect if the original visual mesh can not be found'''
    bl_idname = "object.src_eng_cleanup_shrinkwrap"
    bl_label = "Shrinkwrap to Visuals"
    bl_options = {'REGISTER', 'UNDO'}

    def run(self, context):
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one valid mesh object must be selected, in Object Mode.", "Info", "INFO")

            return {'FINISHED'}


        if len(objs) >= 1:
            active_obj = bpy.context.active_object
            if active_obj.type != "MESH":
                active_obj = objs[0]
            
            for obj in objs:
                obj.select_set(False)

            count = 0
            missing = 0

            for obj in objs:
                yield (objs.index(obj), len(objs), obj.name)
                if self.cancel_requested:
                    break
                if "_phys" not in obj.name:
                    continue
                
                original_name = obj.name.split("_phys")[0]
                if original_name not in bpy.context.scene.objects.keys():
                    missing += 1
                    continue
                
                bpy.ops.object.select_all(action='DESELECT')

                bpy.context.view_layer.objects.active = obj
                obj.select_set(True)

                shrinkwrap_modifier = obj.modifiers.new(name="ShrinkwrapPhys",type="SHRINKWRAP")
                shrinkwrap_modifier.target = bpy.data.objects[original_name]

                with bpy.context.temp_override(object=obj):
                    bpy.ops.object.modifier_apply(modifier="ShrinkwrapPhys")

                force_convex([obj], preserve_weights=True)

                count += 1

            for obj in objs:
                obj.select_set(True)
            bpy.context.view_layer.objects.active = active_obj

            confirmation_msg = "Shrinkwrapped " + str(count) + " collision mesh(es)."
            if missing > 0:
                confirmation_msg = confirmation_msg + "\n" + str(missing) + " visual mesh(es) couldn't be found."
            display_msg_box(confirmation_msg, "Info", "INFO")


        return {'FINISHED'}


# Generate Source Engine QC

class GenerateSourceQC(bpy.types.Operator):
    '''Generate QC files for all collision meshes stored in the Collision Models collection in your Blender
    file. These QC files can be used to compile the models for Source Engine'''
    bl_idname = "object.src_eng_qc"
    bl_label = "Generate Source Engine QC"
    bl_options = {'REGISTER'}

    @preserve_state
    def execute(self, context):
        
        surfaceprop = bpy.context.scene.SrcEngCollProperties.QC_SurfaceProp
        QC_folder = bpy.path.abspath(
            bpy.context.scene.SrcEngCollProperties.QC_Folder)
        models_dir = bpy.context.scene.SrcEngCollProperties.QC_Src_Models_Dir
        mats_dir = bpy.context.scene.SrcEngCollProperties.QC_Src_Mats_Dir

        # A folder relative to the .blend file ('//') only works once the .blend file has been saved
        if bpy.context.scene.SrcEngCollProperties.QC_Folder.startswith("//") and not bpy.data.is_saved:
            display_msg_box(
                "The QC folder is relative to your .blend file, which hasn't been saved yet.\nSave your .blend file first, or choose a different QC folder",
                "Error", "ERROR"
            )
            return {'CANCELLED'}

        # Create the QC folder if it doesn't exist yet
        try:
            os.makedirs(QC_folder, exist_ok=True)
        except OSError as e:
            display_msg_box(
                f"The specified QC folder does not exist and couldn't be created:\n{QC_folder}\n{e}",
                "Error", "ERROR"
            )
            return {'CANCELLED'}

        # Source Engine directories need a trailing slash. It is added if it is missing
        models_dir = with_trailing_slash(models_dir)
        mats_dir = with_trailing_slash(mats_dir)

        # Get the Collision Models collection
        root_collection = get_populated_root_collection()
        if root_collection == None:
            return {'FINISHED'}

        # Get list of all objects in the Collision Models collection, but exclude any that are hidden
        objs = [obj for obj in root_collection.all_objects if not obj.hide_get() and obj.type == "MESH"]
        if len(objs) == 0:
            display_msg_box(
            "There are no visible collision models in the Collision Models collection. Check to make sure that they're not all hidden.", "Error", "ERROR")
            return {'FINISHED'}
        
        # Replace spaces with underscores for all collision meshes - otherwise compiling the QC can fail due to misread syntax
        replace_spaces_in_names(objs, root_collection)

        # Generate QC file for every object
        for obj in objs:
            with open(os.path.join(QC_folder, obj.name + ".qc"), 'w') as qc_file:
                qc_file.writelines(generate_QC_lines(
                    obj, models_dir, mats_dir, surfaceprop))

        # Generate empty placeholder SMD
        with open(os.path.join(QC_folder, "Empty.smd"), 'w') as empty_smd_file:
            empty_smd_file.writelines(generate_SMD_lines())

        # Generate the transparent physics VTF/VMT
        shutil.copy(os.path.join(addon_path, "phys.vmt"), os.path.join(QC_folder, "phys.vmt"))

        display_msg_box("QC files generated successfully in " + QC_folder +
                        "\n\nYou will still need to export your collision models as SMD through other means (ie. Blender Source Tools or SourceOps)", "Info", "INFO")

        return {'FINISHED'}
    

# Generate Source Engine QC

class GenerateRagdollQCI(bpy.types.Operator):
    '''Generate a ragdoll .QCI file for every *rigged* collision mesh, with $collisionjoint lines automatically generated based on
    your armature(s). You can use the $include command in your main QC file to load the .QCI file'''
    bl_idname = "object.src_eng_ragdoll_qci"
    bl_label = "Generate Ragdoll QCI"
    bl_options = {'REGISTER'}

    @preserve_state
    def execute(self, context):
        
        surfaceprop = bpy.context.scene.SrcEngCollProperties.QC_SurfaceProp
        QC_folder = bpy.path.abspath(
            bpy.context.scene.SrcEngCollProperties.QC_Folder)
        models_dir = bpy.context.scene.SrcEngCollProperties.QC_Src_Models_Dir
        mats_dir = bpy.context.scene.SrcEngCollProperties.QC_Src_Mats_Dir

        # A folder relative to the .blend file ('//') only works once the .blend file has been saved
        if bpy.context.scene.SrcEngCollProperties.QC_Folder.startswith("//") and not bpy.data.is_saved:
            display_msg_box(
                "The QC folder is relative to your .blend file, which hasn't been saved yet.\nSave your .blend file first, or choose a different QC folder",
                "Error", "ERROR"
            )
            return {'CANCELLED'}

        # Create the QC folder if it doesn't exist yet
        try:
            os.makedirs(QC_folder, exist_ok=True)
        except OSError as e:
            display_msg_box(
                f"The specified QC folder does not exist and couldn't be created:\n{QC_folder}\n{e}",
                "Error", "ERROR"
            )
            return {'CANCELLED'}

        # Source Engine directories need a trailing slash. It is added if it is missing
        models_dir = with_trailing_slash(models_dir)
        mats_dir = with_trailing_slash(mats_dir)

        # Get the Collision Models collection
        root_collection = get_populated_root_collection()
        if root_collection == None:
            return {'FINISHED'}

        # Create list of all rigged collision meshes
        objs = [obj for obj in root_collection.all_objects if not obj.hide_get() and obj.type == "MESH" and obj.parent != None and len(obj.vertex_groups) > 0]
        if len(objs) == 0:
            display_msg_box(
            "There are no visible rigged collision models in the 'Collision Models' collection. Ensure that each rigged collision mesh is not hidden, and has at least 1 vertex group.", "Error", "ERROR")
            return {'FINISHED'}
        else:
            objs = [obj for obj in objs if obj.parent.type == "ARMATURE"]
            if len(objs) == 0:
                display_msg_box(
                "Please ensure that each rigged collision mesh has an Armature set as its parent.", "Error", "ERROR")
                return {'FINISHED'}
        
        # Replace spaces with underscores for all collision meshes - otherwise compiling the QC can fail due to misread syntax
        replace_spaces_in_names(objs, root_collection)

        # Generate QC file for every object
        for obj in objs:

            # Determine the root bone of the armature
            root_bone = None
            if "ValveBiped.Bip01_Pelvis" in obj.parent.data.bones.keys():
                root_bone = "ValveBiped.Bip01_Pelvis"
            else:
                for bone in obj.parent.data.bones:
                    if bone.parent is None:
                        root_bone = bone.name
                        break
                
            # Purge any unassigned weights
            purge_unassigned_vertex_groups(obj)

            with open(os.path.join(QC_folder, obj.name + ".qci"), 'w') as qci_file:
                qci_file.writelines(generate_QCI_lines(
                    obj, surfaceprop, root_bone, vertex_groups=obj.vertex_groups, armature=obj.parent))

        display_msg_box("QCI file(s) generated successfully in " + QC_folder +
                        "\n\nNOTE: You still need to manually tweak the values in the .QCI file, especally the $jointconstrain limits. Use HLMV to test your changes.", "Info", "INFO")

        return {'FINISHED'}
        
# Copy QC Overrides to Selected

class CopyQCOverrides(bpy.types.Operator):
    """Copy the QC overrides from the current active object (added as string-type Custom Properties) to all other selected objects"""
    bl_idname = "object.copy_qc_overrides"
    bl_label = "Copy QC Overrides"
    bl_options = {'REGISTER', 'UNDO'}

    @preserve_state
    def execute(self, context):
        
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one mesh object must be selected, in Object Mode.", "Info", "INFO")

            return {'FINISHED'}
        
        active_obj = bpy.context.active_object
        if active_obj.type != "MESH":
            active_obj = objs[0]

        if len(objs) < 2:
            display_msg_box(
                "Select at least two mesh objects. The overrides are copied from the active object to the other selected objects.", "Info", "INFO")
            return {'FINISHED'}

        qc_overrides = {prop: active_obj[prop] for prop in active_obj.keys() if not prop.startswith("_RNA_UI") and prop[0] == "$"}

        target_objs = [obj for obj in objs if obj != active_obj]
        for obj in target_objs:
            for override in qc_overrides.keys():
                obj[override] = qc_overrides[override]

        display_msg_box(f"{len(qc_overrides)} override(s) copied to {len(target_objs)} object(s).", "Info", "INFO")

        return {'FINISHED'}
    
# Clear QC Overrides from Selected

class ClearQCOverrides(bpy.types.Operator):
    """Clear the QC overrides from all selected objects"""
    bl_idname = "object.clear_qc_overrides"
    bl_label = "Clear QC Overrides"
    bl_options = {'REGISTER', 'UNDO'}

    @preserve_state
    def execute(self, context):
        
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one mesh object must be selected, in Object Mode.", "Info", "INFO")

            return {'FINISHED'}

        num_deleted = 0
        for obj in objs:

            qc_overrides_keys = [prop for prop in obj.keys() if not prop.startswith("_RNA_UI") and prop[0] == "$"]

            for override in qc_overrides_keys:
                del obj[override]
                num_deleted += 1

        display_msg_box(f"{str(num_deleted)} override(s) deleted from {len(objs)} object(s).", "Info", "INFO")

        return {'FINISHED'}

# Recommended Settings button

class RecommendedCollSettings(bpy.types.Operator):
    '''Measures the selected mesh objects (with modifiers and scale applied) and sets the Extrude Factor, Post-Merge and the
    Fracture Gap Width to fit them. With several objects selected, the values fit the thinnest and smallest one.Note: This is
    not foolproof.You may still need to tweak the settings yourself'''
    bl_idname = "object.src_eng_recc_settings"
    bl_label = "Recommended Settings"
    bl_options = {'REGISTER', 'UNDO'}

    @preserve_state
    def execute(self, context):
        objs = check_for_selected()
        if objs == False:
            self.report({'WARNING'}, "At least one mesh object must be selected.")
            return {'CANCELLED'}

        values, lines = recommend_settings(objs)
        if values is None:
            self.report({'WARNING'}, lines[0])
            return {'CANCELLED'}

        scene_props = bpy.context.scene.SrcEngCollProperties
        for name, value in values.items():
            setattr(scene_props, name, value)

        # The report goes to the system console (Window > Toggle System Console), not to a popup
        print("Recommended Settings:")
        for line in lines:
            print(line)
        self.report({'INFO'}, f"Recommended settings applied, measured from {len(objs)} object(s). Details are in the system console.")
        return {'FINISHED'}

# Update VMF operator

class UpdateVMF(bpy.types.Operator):
    """Automatically adds any split-up (ie. phys_part_000.mdl) collision models from the 'Collision Models' collection to your VMF, if they aren't already in the VMF. IMPORTANT: The first part, '_part_000.mdl' must be added manually to VMF as a prop_static or prop_dynamic"""
    bl_idname = "object.src_eng_vmf_update"
    bl_label = "Update VMF"
    bl_options = {'REGISTER'}

    @preserve_state
    def execute(self, context):

        VMF_path = bpy.path.abspath(
            bpy.context.scene.SrcEngCollProperties.VMF_File)
        remove_on = bpy.context.scene.SrcEngCollProperties.VMF_Remove

        # Get the Collision Models collection
        root_collection = get_root_collection(create=False)
        if root_collection is None:
            display_msg_box(
                "There is no 'Collision Models' collection. Please create one with that exact name, and then place your collision models inside it", "Error", "ERROR")
            return {'FINISHED'}
        if len(root_collection.all_objects) == 0:
            display_msg_box(
                "There are no collision models in the 'Collision Models' collection. Place your collision models there first", "Error", "ERROR")
            return {'FINISHED'}

        # Rename all collision pieces to lowercase to match Hammer's forced lower-casing
        part_objs = [obj for obj in root_collection.all_objects if "_part_" in obj.name]
        for obj in part_objs:
            obj.name = obj.name.lower()
        objs = sorted(obj.name for obj in part_objs)

        print("Opening VMF file at: " + VMF_path)
        try:
            with open(VMF_path, 'r') as vmf_file:
                contents = vmf_file.read()
        except (OSError, UnicodeDecodeError) as e:
            display_msg_box(
                f"Couldn't read the VMF file due to following:\n{e}", "Error", "ERROR")
            return {'CANCELLED'}

        print(str(len(contents.splitlines())) + " lines loaded from VMF file.")

        # Make sure it's a real VMF file first
        if "versioninfo" not in contents[0:30]:
            display_msg_box(
                "Please select a valid VMF file and try again", "Error", "ERROR")
            return {'FINISHED'}

        # Parse VMF for entities
        entities = [block.group() for block in VMF_BLOCK_REGEX.finditer(contents)]
        print(str(len(entities)) +
                " entities were found in the VMF.")

        backup_note = "\nA backup of the previous VMF was saved as " + os.path.basename(VMF_path) + ".bak"

        # If removal mode is enabled, remove entities containing _phys_part_
        if remove_on:
            def is_partitioned_collision(block):
                return block.lower().startswith("entity") and "_phys_part_" in block.lower()

            # Only the matching entities are cut out. The rest of the file is left exactly as it was
            new_contents, removed_count = vmf_remove_blocks(contents, is_partitioned_collision)

            if removed_count > 0:
                try:
                    write_vmf_safely(VMF_path, new_contents)
                except OSError as e:
                    display_msg_box(
                        f"Couldn't write the VMF file due to following:\n{e}", "Error", "ERROR")
                    return {'CANCELLED'}
                display_msg_box(
                    "VMF file modified successfully\n"+f"Removed {str(removed_count)} entities from the VMF." + backup_note, "Info", "INFO")
            else:
                display_msg_box(
                    "No partitioned collision models were found in the VMF file.", "Info", "INFO")
            return {'FINISHED'}

        # Every model that is already somewhere in the VMF
        existing_models = set()
        for ent in entities:
            model_name = vmf_model_name(ent)
            if model_name is not None:
                existing_models.add(model_name)

        new_entities_to_add = set()

        # For every _part_000 that was found...
        for ent in entities:

            model_name = vmf_model_name(ent)
            if model_name is None or not model_name.endswith("_part_000"):
                continue

            print(f"Found part zero: {model_name}")

            # The model name without the part number, ie. 'room01_phys_part_'
            root = model_name[:-3]

            # Match on the exact name, so that 'wall_phys_part_' can never match 'bigwall_phys_part_001'
            matching_objs = sorted(set(o for o in objs if o[:-3] == root and o[-3:].isdigit()))
            print(f"Length of matching_objs: {len(matching_objs)}")

            # For every matched Blender object
            for matched in matching_objs:

                # Check if the matched object exists in the VMF already
                if matched in existing_models:
                    continue

                # Add new part number
                new_entity = re.sub("_part_000", "_part_" + matched[-3:], ent, flags=re.IGNORECASE)

                # Make sure collision is enabled (VPhysics) in the new entity, just in case
                new_entity = new_entity.replace(
                    '"solid" "0"', '"solid" "6"')

                # Remove old entity ID. Hammer will automatically assign a new one
                new_entity = VMF_ID_REGEX.sub("", new_entity, count=1)

                if not new_entity.endswith("\n"):
                    new_entity = new_entity + "\n"

                new_entities_to_add.add(new_entity)

        new_entities_to_add = sorted(new_entities_to_add)

        if len(new_entities_to_add) > 0:
            # Write new entities at the end of the file
            new_contents = contents
            if not new_contents.endswith("\n"):
                new_contents = new_contents + "\n"
            new_contents = new_contents + "\n" + "".join(new_entities_to_add) + "\n"

            try:
                write_vmf_safely(VMF_path, new_contents)
            except OSError as e:
                display_msg_box(
                    f"Couldn't write the VMF file due to following:\n{e}", "Error", "ERROR")
                return {'CANCELLED'}
            display_msg_box(
                "VMF file modified successfully\n"+f"Added {str(len(new_entities_to_add))} new entities to VMF." + backup_note, "Info", "INFO")
        else:
            display_msg_box(
                "VMF is already up-to-date.", "Info", "INFO")

        return {'FINISHED'}

# Clean Duplicate Collision operator

class CleanDuplicateVMF(bpy.types.Operator):
    """Removes any duplicate partitioned collision entries ("_phys_part_") found in the VMF file. An entry is a duplicate if another entry has the same model, position and rotation"""
    bl_idname = "object.src_eng_vmf_clean_duplicate"
    bl_label = "Clean Duplicate Collision"
    bl_options = {'REGISTER'}

    @preserve_state
    def execute(self, context):

        VMF_path = bpy.path.abspath(
            bpy.context.scene.SrcEngCollProperties.VMF_File)

        print("Opening VMF file at: " + VMF_path)
        try:
            with open(VMF_path, 'r') as vmf_file:
                contents = vmf_file.read()
        except (OSError, UnicodeDecodeError) as e:
            display_msg_box(
                f"Couldn't read the VMF file due to following:\n{e}", "Error", "ERROR")
            return {'CANCELLED'}

        print(str(len(contents.splitlines())) + " lines loaded from VMF file.")

        # Make sure it's a real VMF file first
        if "versioninfo" not in contents[0:30]:
            display_msg_box(
                "Please select a valid VMF file and try again", "Error", "ERROR")
            return {'FINISHED'}

        # Duplicate check. The same model placed at a different position or rotation is NOT a duplicate
        entries_seen = set()

        def is_duplicate(block):
            if "_phys_part_" not in block or not ("prop_static" in block or "prop_dynamic" in block):
                return False

            mdl = VMF_MODEL_REGEX.search(block)
            if mdl is None:
                return False

            origin = VMF_ORIGIN_REGEX.search(block)
            angles = VMF_ANGLES_REGEX.search(block)
            entry = (mdl.group(1).lower(),
                     origin.group(1) if origin else None,
                     angles.group(1) if angles else None)

            if entry in entries_seen:
                return True
            entries_seen.add(entry)
            return False

        # Only the duplicates are cut out. The rest of the file is left exactly as it was
        new_contents, removed_count = vmf_remove_blocks(contents, is_duplicate)

        if removed_count > 0:
            try:
                write_vmf_safely(VMF_path, new_contents)
            except OSError as e:
                display_msg_box(
                    f"Couldn't write the VMF file due to following:\n{e}", "Error", "ERROR")
                return {'CANCELLED'}
            display_msg_box(
                "VMF file modified successfully\n"+f"Removed {str(removed_count)} duplicates from the VMF.\nA backup of the previous VMF was saved as " + os.path.basename(VMF_path) + ".bak", "Info", "INFO")
        else:
            display_msg_box(
                "No duplicate collision parts were found in the VMF file.", "Info", "INFO")

        return {'FINISHED'}

# Export VMF operator

class ExportVMF(bpy.types.Operator):
    """Converts all selected collision mesh objects into Hammer brushes and exports them as VMF files, one VMF file per object"""
    bl_idname = "object.src_eng_vmf_export"
    bl_label = "Export VMF"
    bl_options = {'REGISTER'}

    @preserve_state
    def execute(self, context):
        vmf_export_dir = bpy.context.scene.SrcEngCollProperties.VMF_Export_Dir
        if vmf_export_dir == "" or vmf_export_dir == "//":
            display_msg_box(
                f"ERROR: You need to choose an export folder above first. Choose one and then try again.", "Error", "ERROR")
            return {'FINISHED'}
        
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one mesh object must be selected, in Object Mode.", "Info", "INFO")

            return {'FINISHED'}

        if len(objs) >= 1:
            obj_index = 0
            total_solids_count = 0
            vmf_texture = bpy.context.scene.SrcEngCollProperties.VMF_Texture

            for obj in objs:
                obj.select_set(False)

            for obj in objs:
                bpy.ops.object.select_all(action='DESELECT')

                # Prep the meshes first
                bpy.context.view_layer.objects.active = obj
                obj.select_set(True)
                obj_phys = None

                bpy.ops.object.mode_set(mode="OBJECT")
                bpy.ops.object.duplicate(linked=False)

                obj_phys = bpy.context.active_object

                # Bake the full world transform into the copy first. Otherwise the vertices get snapped to the grid
                # in local space, and the brushes end up at the wrong position and off the grid
                if obj_phys.parent is not None:
                    bpy.ops.object.parent_clear(type='CLEAR_KEEP_TRANSFORM')
                bpy.ops.object.make_single_user(object=True, obdata=True)
                bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

                mesh = obj_phys.data

                # Snap vertices to grid scale of 1
                coords = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
                mesh.vertices.foreach_get("co", coords)
                mesh.vertices.foreach_set("co", np.round(coords))

                # Update the mesh
                mesh.update()

                force_convex([obj_phys])

                # Begin Bmesh processing
                bm = bmesh.new()
                bm.from_mesh(obj_phys.data)
                bm.faces.ensure_lookup_table()

                # Tag all faces as unvisited
                for face in bm.faces:
                    face.tag = False

                islands = []


                for face in bm.faces:
                    # Skip already visited faces
                    if face.tag:
                        continue

                    # New island
                    island = []
                    faces_to_visit = [face]
                    face.tag = True

                    while faces_to_visit:
                        current_face = faces_to_visit.pop()
                        current_face.tag = True

                        # Process triangle faces
                        if len(current_face.verts) == 3:
                            vertices = [current_face.verts[i].co.copy() for i in range(3)]
                            island.append(vertices)

                        # Visit adjacent faces
                        for edge in current_face.edges:
                            for linked_face in edge.link_faces:
                                if not linked_face.tag:
                                    linked_face.tag = True
                                    faces_to_visit.append(linked_face)

                    islands.append(island)

                bm.free()
                bpy.data.objects.remove(obj_phys)
                obj.select_set(True)
                bpy.context.view_layer.objects.active = obj

                # VMF Setup
                vmf = new_vmf()
                solids_to_add = []
                print(f"\n\n[VMF Export] Total island count: {len(islands)}")

                for island in islands:

                    sides_to_add = []

                    print(f"[VMF Export] Total triangle count in island: {len(island)}")

                    # One side per plane. Coplanar triangles would otherwise become duplicate planes in the brush
                    for triangle in dedupe_coplanar_triangles(island):
                        new_side = Side()

                        # A Hammer brush's "side" is basically the equivalent of a Blender triangle
                        new_side.plane[0].x, new_side.plane[0].z, new_side.plane[0].y = int(round(triangle[0][0],0)), int(round(triangle[0][1],0)) * -1, int(round(triangle[0][2],0))
                        new_side.plane[1].x, new_side.plane[1].z, new_side.plane[1].y = int(round(triangle[1][0],0)), int(round(triangle[1][1],0)) * -1, int(round(triangle[1][2],0))
                        new_side.plane[2].x, new_side.plane[2].z, new_side.plane[2].y = int(round(triangle[2][0],0)), int(round(triangle[2][1],0)) * -1, int(round(triangle[2][2],0))
                        new_side.plane[0], new_side.plane[2] = new_side.plane[2], new_side.plane[0]
                        sides_to_add.append(new_side)

                    print(f"[VMF Export] Total side count: {len(sides_to_add)}")

                    new_solid = Solid()

                    for side in sides_to_add:
                        new_solid.add_sides(side)

                    new_solid.set_texture(vmf_texture)
                    print(f"[VMF Export] Texture now set: {vmf_texture}")
                    solids_to_add.append(new_solid)

                    print(f"[VMF Export] Added {len(sides_to_add)} sides to solid")
                
                for solid in solids_to_add:
                    vmf.add_solids(solid)
                print(f"[VMF Export] Added {len(solids_to_add)} solids to VMF")

                total_solids_count += len(solids_to_add)

                export_path = os.path.join(bpy.path.abspath(vmf_export_dir), f'{time.strftime("%Y%m%d-%H%M%S")} {obj_index}.vmf')
                print("Export path: " + export_path + "\n")

                obj_index += 1
                
                try:
                    vmf.export(export_path)
                except Exception as e:
                    display_msg_box(
                        f"Couldn't write VMF due to following:\n{e}", "Info", "INFO")

                    return {'FINISHED'}

            display_msg_box(
                f"{total_solids_count} solids exported successfully to VMF folder:\n{vmf_export_dir}", "Info", "INFO")

        return {'FINISHED'}


# Cleanup Collections operator

class CleanupCollection(bpy.types.Operator):
    """Cleans up the Collision Models collection, if it exists, by removing any empty subcollections"""
    bl_idname = "object.src_eng_cleanup_collection"
    bl_label = "Cleanup Collection"
    bl_options = {'REGISTER', 'UNDO'}

    @preserve_state
    def execute(self, context):

        if "Collision Models" in bpy.data.collections.keys():

            removed_count = 0

            children = [
                c.name for c in bpy.data.collections["Collision Models"].children_recursive]

            for c in children:
                if len(bpy.data.collections[c].all_objects) == 0:
                    removed_count += 1
                    bpy.data.collections.remove(bpy.data.collections[c])

            display_msg_box("Removed " + str(removed_count) +
                            " collection(s).", "Info", "INFO")
        else:
            display_msg_box(
                "There is no 'Collision Models' collection to clean up", "Info", "INFO")

        return {'FINISHED'}

class Cleanup_ColorHulls(bpy.types.Operator):
    """Gives every hull of the selected mesh objects its own color, and switches the viewport to show it (Solid shading, Attribute color). Makes it easy to see where one hull ends and the next begins. Run it again after editing or cleaning up the mesh"""
    bl_idname = "object.src_eng_color_hulls"
    bl_label = "Color Hulls"
    bl_options = {'REGISTER', 'UNDO'}

    @preserve_state
    def execute(self, context):
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one mesh object must be selected, in Object Mode.", "Info", "INFO")
            return {'CANCELLED'}

        total_hull_count = 0
        for obj in objs:
            mesh = obj.data
            bm = bmesh.new()
            bm.from_mesh(mesh)
            colors = [0.0] * (len(bm.verts) * 4)
            hulls = bmesh_get_hull_islands(bm)
            for hull_index, hull in enumerate(hulls):
                color = hull_color(hull_index)
                for vert in hull:
                    colors[vert.index * 4:vert.index * 4 + 4] = color
            bm.free()
            total_hull_count += len(hulls)

            existing = mesh.color_attributes.get(HULL_COLOR_ATTRIBUTE)
            if existing is not None:
                mesh.color_attributes.remove(existing)
            attribute = mesh.color_attributes.new(HULL_COLOR_ATTRIBUTE, 'FLOAT_COLOR', 'POINT')
            attribute.data.foreach_set("color", colors)
            mesh.color_attributes.active_color = attribute
            mesh.update()

        set_viewport_color_type('VERTEX')
        self.report({'INFO'}, f"Colored {total_hull_count} hull(s).")
        return {'FINISHED'}


class Cleanup_ClearHullColors(bpy.types.Operator):
    """Removes the hull colors from the selected mesh objects, and switches the viewport back to material colors"""
    bl_idname = "object.src_eng_clear_hull_colors"
    bl_label = "Clear Colors"
    bl_options = {'REGISTER', 'UNDO'}

    @preserve_state
    def execute(self, context):
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one mesh object must be selected, in Object Mode.", "Info", "INFO")
            return {'CANCELLED'}

        for obj in objs:
            existing = obj.data.color_attributes.get(HULL_COLOR_ATTRIBUTE)
            if existing is not None:
                obj.data.color_attributes.remove(existing)

        set_viewport_color_type('MATERIAL')
        return {'FINISHED'}


class Cleanup_FindInvalidHulls(bpy.types.Operator):
    """Finds hulls that Source Engine can't use as they are: hulls that are not convex, hulls with holes or non-manifold edges, and degenerate hulls (flat, or fewer than 4 vertices). The hulls are selected in Edit Mode, without any modification. Force Convex fixes most of them"""
    bl_idname = "object.src_eng_cleanup_find_invalid"
    bl_label = "Find Invalid Hulls"
    bl_options = {'REGISTER', 'UNDO'}

    @preserve_state
    def execute(self, context):
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one mesh object must be selected, in Object Mode.", "Info", "INFO")
            return {'CANCELLED'}

        active_obj = bpy.context.active_object
        if active_obj.type != "MESH":
            active_obj = objs[0]

        counts = {'nonconvex': 0, 'open': 0, 'degenerate': 0}
        total_hull_count = 0

        for obj in objs:
            bpy.ops.object.select_all(action='DESELECT')
            bpy.context.view_layer.objects.active = obj
            obj.select_set(True)

            # Make sure nothing is selected
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.reveal()
            bpy.ops.mesh.select_mode(type='VERT')
            bpy.ops.mesh.select_all(action='DESELECT')
            bpy.ops.object.mode_set(mode='OBJECT')

            mesh = obj.data
            bm = bmesh.new()
            bm.from_mesh(mesh)
            bm.normal_update()
            bm.edges.index_update()
            bm.faces.index_update()

            for hull in bmesh_get_hull_islands(bm):
                total_hull_count += 1
                problem = classify_hull(hull)
                if problem is None:
                    continue
                counts[problem] += 1
                for vert in hull:
                    mesh.vertices[vert.index].select = True
                    for edge in vert.link_edges:
                        mesh.edges[edge.index].select = True
                    for face in vert.link_faces:
                        mesh.polygons[face.index].select = True
            bm.free()

        for obj in objs:
            obj.select_set(True)
        bpy.context.view_layer.objects.active = active_obj

        invalid_count = sum(counts.values())
        if invalid_count > 0:
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='VERT')
            display_msg_box(
                f"Selected {invalid_count} invalid hull(s) out of {total_hull_count}:\n"
                f"{counts['nonconvex']} not convex\n"
                f"{counts['open']} with holes or non-manifold edges\n"
                f"{counts['degenerate']} degenerate (flat, or fewer than 4 vertices)\n"
                "Force Convex fixes hulls that are not convex, and removes the others.", "Info", "INFO")
        else:
            display_msg_box(
                f"All {total_hull_count} hull(s) are closed and convex.", "Info", "INFO")

        return {'FINISHED'}


class Manual_HullFromSelection(bpy.types.Operator):
    """Edit Mode: adds one convex hull that wraps around the selected vertices. On a visual mesh, the hull is added to its collision mesh (<name>_phys), which is created if needed. On a collision mesh, the hull is added to the mesh itself. The positions of the vertices in Edit Mode are used, without modifiers"""
    bl_idname = "mesh.src_eng_hull_from_selection"
    bl_label = "Hull from Selection"
    bl_options = {'REGISTER', 'UNDO'}

    @preserve_state
    def execute(self, context):
        return manual_shape_from_selection(self, 'HULL')


class Manual_BoxFromSelection(bpy.types.Operator):
    """Edit Mode: adds one box that fits tightly around the selected vertices. The box is rotated to fit the selection. On a visual mesh, the box is added to its collision mesh (<name>_phys), which is created if needed. On a collision mesh, the box is added to the mesh itself. The positions of the vertices in Edit Mode are used, without modifiers"""
    bl_idname = "mesh.src_eng_box_from_selection"
    bl_label = "Box from Selection"
    bl_options = {'REGISTER', 'UNDO'}

    @preserve_state
    def execute(self, context):
        return manual_shape_from_selection(self, 'BOX')


class Manual_BoxPerPart(LongOperation, bpy.types.Operator):
    """Object Mode: makes one tightly fitting box for every loose part of the selected mesh objects. For a visual mesh, this generates its collision mesh (<name>_phys) with one box per loose part, with modifiers applied, and hides the visual mesh. For a collision mesh, every hull is replaced by its box"""
    bl_idname = "object.src_eng_box_per_part"
    bl_label = "Box per Loose Part"
    bl_options = {'REGISTER', 'UNDO'}

    def run(self, context):
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            display_msg_box(
                "At least one valid mesh object must be selected, in Object Mode.", "Info", "INFO")
            return {'FINISHED'}

        margin = bpy.context.scene.SrcEngCollProperties.Manual_Margin
        total_box_count = 0
        skipped_count = 0
        results = []

        for obj in objs:
            yield (objs.index(obj), len(objs), obj.name)
            if self.cancel_requested:
                break

            editing_phys = "_phys" in obj.name

            # The loose parts are read with the modifiers applied
            depsgraph = bpy.context.evaluated_depsgraph_get()
            evaluated_obj = obj.evaluated_get(depsgraph)
            evaluated_mesh = evaluated_obj.to_mesh()
            source_bm = bmesh.new()
            source_bm.from_mesh(evaluated_mesh)
            evaluated_obj.to_mesh_clear()
            world_matrix = obj.matrix_world.copy()
            deform_layer = source_bm.verts.layers.deform.active

            boxes = []
            for hull in bmesh_get_hull_islands(source_bm):
                weights = {}
                for vert in hull:
                    add_vertex_weights(weights, obj, vert, deform_layer)
                box_bm = build_manual_shape([world_matrix @ vert.co for vert in hull], 'BOX', margin)
                if box_bm is None:
                    skipped_count += 1
                    continue
                boxes.append((box_bm, strongest_vertex_group(weights)))
            source_bm.free()

            if not boxes:
                continue

            obj_phys = obj if editing_phys else get_manual_phys_object(obj, replace_existing=True)
            to_local = obj_phys.matrix_world.inverted_safe()

            target_bm = bmesh.new()
            for box_bm, group_name in boxes:
                bmesh_add_hull(target_bm, box_bm, to_local, get_target_vertex_group(obj_phys, group_name, obj))
                box_bm.free()
            target_bm.to_mesh(obj_phys.data)
            target_bm.free()
            obj_phys.data.update()
            if editing_phys:
                purge_unassigned_vertex_groups(obj_phys)
            else:
                obj.hide_set(True)

            total_box_count += len(boxes)
            results.append(obj_phys)

        if results:
            bpy.ops.object.select_all(action='DESELECT')
            for obj_phys in results:
                try:
                    obj_phys.select_set(True)
                except RuntimeError:
                    continue
            bpy.context.view_layer.objects.active = results[0]

        message = "Generated " + str(total_box_count) + " box hull(s)."
        if skipped_count > 0:
            message += "\nSkipped " + str(skipped_count) + " flat part(s). Set a positive Margin to give them a thickness."
        display_msg_box(message, "Info", "INFO")

        return {'FINISHED'}


class UnrealRename(bpy.types.Operator):
    """Creates Unreal Engine collision from the selected _phys collision meshes. Every hull becomes its own convex object named UCX_<mesh name>_<number>, because Unreal treats each UCX object as a single convex hull. The _phys meshes are kept. The UCX objects are placed in the 'Unreal Collision' collection, and replace the UCX objects of an earlier run"""
    bl_idname = "object.rename_collision_for_unreal"
    bl_label = "Create UCX Collision"
    bl_options = {'REGISTER', 'UNDO'}

    @preserve_state
    def execute(self, context):
        objs = check_for_selected()
        if objs == False or get_current_mode() != "OBJECT":
            self.report({'INFO'}, "At least one mesh object must be selected, in Object Mode.")
            return {'CANCELLED'}

        phys_objects = sorted([obj for obj in objs if "_phys" in obj.name], key=lambda o: o.name)

        if not phys_objects:
            self.report({'INFO'}, "No collision meshes (with _phys in the name) are selected")
            return {'CANCELLED'}

        unreal_collection = bpy.data.collections.get("Unreal Collision")
        if unreal_collection is None:
            unreal_collection = bpy.data.collections.new("Unreal Collision")
        if unreal_collection.name not in bpy.context.scene.collection.children.keys():
            bpy.context.scene.collection.children.link(unreal_collection)

        # Hull numbering continues across the split-up parts (_part_000, _part_001...) of the same mesh
        hull_counters = {}
        new_objects = []
        skipped_hulls = 0

        for obj in phys_objects:
            base_name = unreal_base_name(obj.name)

            # The first time a mesh is seen, the UCX objects of an earlier run are replaced
            if base_name not in hull_counters:
                hull_counters[base_name] = 0
                for old_object in find_ucx_objects(base_name):
                    old_mesh = old_object.data
                    bpy.data.objects.remove(old_object)
                    if old_mesh.users == 0:
                        bpy.data.meshes.remove(old_mesh)

            mesh_collection = bpy.data.collections.get("UCX_" + base_name)
            if mesh_collection is None:
                mesh_collection = bpy.data.collections.new("UCX_" + base_name)
            if mesh_collection.name not in unreal_collection.children.keys():
                unreal_collection.children.link(mesh_collection)

            # The UCX objects get the same origin, rotation and scale as the visual mesh, if it exists
            visual_obj = bpy.data.objects.get(base_name)
            reference_matrix = (visual_obj if visual_obj is not None else obj).matrix_world.copy()
            to_reference = reference_matrix.inverted_safe() @ obj.matrix_world

            bm = bmesh.new()
            bm.from_mesh(obj.data)
            for hull in bmesh_get_hull_islands(bm):
                # Every UCX object must be convex. The hull is rebuilt from its vertices to make sure of that
                bm_hull = bmesh.new()
                for vert in hull:
                    bm_hull.verts.new(to_reference @ vert.co)
                ch = bmesh.ops.convex_hull(bm_hull, input=bm_hull.verts, use_existing_faces=False)
                bmesh.ops.delete(
                    bm_hull,
                    geom=list(set(ch["geom_unused"] + ch["geom_interior"])),
                    context='VERTS')
                if len(bm_hull.faces) < 4:
                    skipped_hulls += 1
                    bm_hull.free()
                    continue
                bmesh.ops.recalc_face_normals(bm_hull, faces=bm_hull.faces)

                hull_counters[base_name] += 1
                hull_name = f"UCX_{base_name}_{hull_counters[base_name]:02d}"
                hull_mesh = bpy.data.meshes.new(hull_name)
                bm_hull.to_mesh(hull_mesh)
                bm_hull.free()
                hull_obj = bpy.data.objects.new(hull_name, hull_mesh)
                hull_obj.matrix_world = reference_matrix
                hull_obj.display_type = 'WIRE'
                mesh_collection.objects.link(hull_obj)
                new_objects.append(hull_obj)
            bm.free()

        bpy.context.view_layer.update()
        bpy.ops.object.select_all(action='DESELECT')
        for obj in new_objects:
            try:
                obj.select_set(True)
            except RuntimeError:
                continue
        if new_objects:
            bpy.context.view_layer.objects.active = new_objects[0]

        message = f"Created {len(new_objects)} UCX hull object(s) from {len(phys_objects)} collision mesh(es)."
        if skipped_hulls > 0:
            message += f" Skipped {skipped_hulls} degenerate hull(s)."
        self.report({'INFO'}, message)
        return {'FINISHED'}


class UnrealExportFBX(bpy.types.Operator):
    """Exports the selected meshes to FBX for Unreal Engine, one file per mesh. Each file holds the visual mesh and its UCX collision objects. You can select the visual mesh, its _phys mesh or its UCX objects. Run 'Create UCX Collision' first"""
    bl_idname = "object.src_eng_unreal_export_fbx"
    bl_label = "Export FBX for Unreal"
    bl_options = {'REGISTER'}

    @preserve_state
    def execute(self, context):
        if get_current_mode() != "OBJECT" or len(bpy.context.selected_objects) == 0:
            display_msg_box(
                "At least one mesh object must be selected, in Object Mode.", "Info", "INFO")
            return {'CANCELLED'}

        if "fbx" not in dir(bpy.ops.export_scene):
            display_msg_box(
                "The FBX exporter is not enabled. Enable the 'FBX format' add-on in your Blender preferences first.", "Error", "ERROR")
            return {'CANCELLED'}

        folder_setting = bpy.context.scene.SrcEngCollProperties.Unreal_Export_Dir
        if folder_setting.startswith("//") and not bpy.data.is_saved:
            display_msg_box(
                "The FBX folder is relative to your .blend file, which hasn't been saved yet.\nSave your .blend file first, or choose a different FBX folder",
                "Error", "ERROR")
            return {'CANCELLED'}
        folder = bpy.path.abspath(folder_setting)
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            display_msg_box(
                f"The FBX folder does not exist and couldn't be created:\n{folder}\n{e}", "Error", "ERROR")
            return {'CANCELLED'}

        originally_selected = list(bpy.context.selected_objects)
        originally_active = bpy.context.view_layer.objects.active
        base_names = sorted({unreal_base_name(obj.name) for obj in originally_selected if obj.type == 'MESH'})

        exported = []
        problems = []
        for base_name in base_names:
            visual_obj = bpy.data.objects.get(base_name)
            ucx_objects = find_ucx_objects(base_name)
            if visual_obj is None or visual_obj.type != 'MESH':
                problems.append(f"{base_name}: there is no mesh object with this name")
                continue
            if not ucx_objects:
                problems.append(f"{base_name}: no UCX objects found. Run 'Create UCX Collision' first")
                continue

            # The generators hide the visual mesh. Hidden objects are not exported, so it is shown for a moment
            export_objects = [visual_obj] + ucx_objects
            hidden = [obj for obj in export_objects if obj.hide_get()]
            bpy.ops.object.select_all(action='DESELECT')
            try:
                for obj in export_objects:
                    obj.hide_set(False)
                    obj.select_set(True)
                bpy.context.view_layer.objects.active = visual_obj
                bpy.ops.export_scene.fbx(
                    filepath=os.path.join(folder, base_name + ".fbx"),
                    use_selection=True,
                    object_types={'MESH'},
                    mesh_smooth_type='FACE',
                    bake_anim=False)
                exported.append(base_name)
            except RuntimeError as e:
                problems.append(f"{base_name}: {e}")
            finally:
                for obj in hidden:
                    obj.hide_set(True)

        bpy.ops.object.select_all(action='DESELECT')
        for obj in originally_selected:
            try:
                obj.select_set(True)
            except RuntimeError:
                continue
        bpy.context.view_layer.objects.active = originally_active

        lines = []
        if exported:
            lines.append(f"Exported {len(exported)} FBX file(s) to {folder}")
        if problems:
            lines.append("Not exported:")
            lines.extend(problems)
        display_msg_box("\n".join(lines) if lines else "Nothing to export.", "Info", "ERROR" if problems else "INFO")
        return {'FINISHED'}


# End classes


# MATERIALS PANEL


class VIEW3D_PT_src_eng_coll_gen(bpy.types.Panel):
    bl_label = 'Source Engine Collision Tools'
    bl_idname = "VIEW3D_PT_src_eng_coll_gen"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Collision"

    @ classmethod
    def poll(cls, context):
        return (context.object != None)

    def draw(self, context):
        layout = self.layout

        # Live hull count of the active object and of the selection
        obj = context.object
        if obj is None or obj.type != 'MESH':
            return
        count = cached_hull_count(obj)
        text = f"{obj.name}: " + ("too large to count here. Use Count Hulls" if count is None else f"{count} hull(s)")
        if obj.mode == 'EDIT':
            text += " (as of Object Mode)"
        layout.label(text=text, icon='MESH_ICOSPHERE')

        selected = [o for o in context.selected_objects if o.type == 'MESH']
        if len(selected) > 1:
            counts = [cached_hull_count(o) for o in selected]
            if None not in counts:
                layout.label(text=f"{len(selected)} selected meshes: {sum(counts)} hull(s)", icon='BLANK1')


class VIEW3D_PT_SrcEngCollGen_SubPanel_Generate(bpy.types.Panel):
    bl_parent_id = "VIEW3D_PT_src_eng_coll_gen"
    bl_label = "Generate"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Collision"
    
    def draw(self, context):
        layout = self.layout
        rowGen = layout.row()
        row1 = layout.row()
        row2 = layout.row()
        row3 = layout.row()
        row4 = layout.row()
        row5 = layout.row()
        row6 = layout.row()
        layout.separator()

        rowFractGen = layout.row()
        rowSeparator1= layout.row()
        rowBisectGen = layout.row()
        rowSeparator2= layout.row()
        rowRiggedGen = layout.row()

        rowGen.operator("object.src_eng_recc_settings")
        row1.prop(bpy.context.scene.SrcEngCollProperties, "Decimate_Ratio")
        row2.prop(bpy.context.scene.SrcEngCollProperties, "Extrusion_Modifier")
        row3.prop(bpy.context.scene.SrcEngCollProperties, "Merge_Distance")
        row4.prop(bpy.context.scene.SrcEngCollProperties, "Dissolve")
        row4.prop(bpy.context.scene.SrcEngCollProperties, "Post_Merge")
        row5.operator("object.src_eng_gen_faces")
        row6.operator("object.src_eng_gen_uvmap")

        # Fracture Generator UI
        boxFractGen = rowFractGen.box()
        boxFractGen.label(text="Fracture")
        rowFractGen2 = boxFractGen.row()
        rowFractGen2.prop(bpy.context.scene.SrcEngCollProperties, "Fracture_Target")
        rowFractGen3 = boxFractGen.row()
        rowFractGen3.prop(bpy.context.scene.SrcEngCollProperties, "Fracture_Gap")
        rowFractGen4 = boxFractGen.row()
        rowFractGen4.operator("object.src_eng_gen_fracture")

        # Bisect Generator UI
        boxBisectGen = rowBisectGen.box()
        boxBisectGen.label(text="Bisection")
        rowBisectGen1 = boxBisectGen.row()
        rowBisectGen1.prop(bpy.context.scene.SrcEngCollProperties, "Bisections")
        rowBisectGen1b = boxBisectGen.row()
        rowBisectGen1b.prop(bpy.context.scene.SrcEngCollProperties, "Bisect_Gap")
        rowBisectGen2 = boxBisectGen.row()
        rowBisectGen2.prop(bpy.context.scene.SrcEngCollProperties, "Bisect_Mode")
        rowBisectGen3 = boxBisectGen.row()
        rowBisectGen3.operator("object.src_eng_gen_bisect")

        # Bone Generator UI
        boxRiggedGen = rowRiggedGen.box()
        boxRiggedGen.label(text="Rigged")
        rowRiggedGen1 = boxRiggedGen.row()
        rowRiggedGen2 = boxRiggedGen.row()
        rowRiggedGen3 = boxRiggedGen.row()
        rowRiggedGen1.prop(bpy.context.scene.SrcEngCollProperties, "Strength_Threshold")
        rowRiggedGen2.prop(bpy.context.scene.SrcEngCollProperties, "Skip_Size")
        rowRiggedGen3.operator("object.src_eng_gen_weights")

        # Manual tools UI
        boxManual = layout.box()
        boxManual.label(text="Manual")
        rowManual1 = boxManual.row()
        rowManual1.prop(bpy.context.scene.SrcEngCollProperties, "Manual_Margin")
        rowManual2 = boxManual.row()
        rowManual2.prop(bpy.context.scene.SrcEngCollProperties, "Manual_Replace")
        rowManual3 = boxManual.row()
        rowManual3.enabled = context.mode == 'EDIT_MESH'
        rowManual3.operator("mesh.src_eng_hull_from_selection")
        rowManual3.operator("mesh.src_eng_box_from_selection")
        rowManual4 = boxManual.row()
        rowManual4.enabled = context.mode == 'OBJECT'
        rowManual4.operator("object.src_eng_box_per_part")

class VIEW3D_PT_SrcEngCollGen_SubPanel_Cleanup(bpy.types.Panel):
    bl_parent_id = "VIEW3D_PT_src_eng_coll_gen"
    bl_label = "Cleanup"
    bl_options = {"DEFAULT_CLOSED"}
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Collision"
    
    def draw(self, context):
        layout = self.layout

        # Cleanup UI
        rowCleanup = layout.row()
        boxCleanup = rowCleanup.box()
        rowCleanup1_Label = boxCleanup.row()
        rowCleanup1 = boxCleanup.row()
        rowCleanup2 = boxCleanup.row()
        rowCleanup3_Label = boxCleanup.row()
        rowCleanup3 = boxCleanup.row()
        rowCleanup4 = boxCleanup.row()
        rowCleanup5 = boxCleanup.row()
        rowCleanup6_Label = boxCleanup.row()
        rowCleanup6 = boxCleanup.row()
        rowCleanup7 = boxCleanup.row()
        rowCleanup8_Label = boxCleanup.row()
        rowCleanup8 = boxCleanup.row()
        rowCleanup9 = boxCleanup.row()
        rowCleanup10 = boxCleanup.row()
        rowCleanup11 = boxCleanup.row()
        rowCleanup12_Label = boxCleanup.row()
        rowCleanup12 = boxCleanup.row()
        rowCleanup13 = boxCleanup.row()
        rowCleanup14 = boxCleanup.row()

        rowCleanup1_Label.label(text="Similarity")
        rowCleanup1.prop(
            bpy.context.scene.SrcEngCollProperties, "Similar_Factor")
        rowCleanup2.operator("object.src_eng_cleanup_merge_similars")

        rowCleanup3_Label.label(text="Thinness")
        rowCleanup3.prop(
            bpy.context.scene.SrcEngCollProperties, "Thin_Mode")
        rowCleanup4.prop(
            bpy.context.scene.SrcEngCollProperties, "Thin_Threshold")
        rowCleanup5.operator("object.src_eng_cleanup_process_thin_hulls")

        rowCleanup6_Label.label(text="Inside Hulls")
        rowCleanup6.prop(
            bpy.context.scene.SrcEngCollProperties, "Inside_Mode")
        rowCleanup7.operator("object.src_eng_cleanup_process_inside")

        rowCleanup8_Label.label(text="Other")
        rowCleanup8.operator("object.src_eng_cleanup_force_convex")
        rowCleanup9.operator("object.src_eng_cleanup_shrinkwrap")
        rowCleanup10.operator("object.src_eng_cleanup_find_multiweighted")
        rowCleanup11.operator("object.src_eng_cleanup_count_hulls")
        
        rowCleanup12_Label.label(text="Splitting")
        rowCleanup12.prop(
            bpy.context.scene.SrcEngCollProperties, "Split_Increment")
        rowCleanup13.operator("object.src_eng_split")
        rowCleanup14.operator("object.src_eng_cleanup_collection")

        # Validation UI
        boxValidate = layout.box()
        boxValidate.label(text="Validation")
        rowValidate1 = boxValidate.row()
        rowValidate1.operator("object.src_eng_color_hulls")
        rowValidate1.operator("object.src_eng_clear_hull_colors")
        rowValidate2 = boxValidate.row()
        rowValidate2.operator("object.src_eng_cleanup_find_invalid")

class VIEW3D_PT_SrcEngCollGen_SubPanel_Compile(bpy.types.Panel):
    bl_parent_id = "VIEW3D_PT_src_eng_coll_gen"
    bl_label = "Compile"
    bl_options = {"DEFAULT_CLOSED"}
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Collision"
    
    def draw(self, context):
        layout = self.layout

        rowQC = layout.row()

        # Compile / QC UI
        boxQC = rowQC.box()
        rowQC1 = boxQC.row()
        rowQC2 = boxQC.row()
        rowQC3 = boxQC.row()
        rowQC4 = boxQC.row()
        rowQC5 = boxQC.row()
        rowQC6 = boxQC.row()
        rowQC7 = boxQC.row()
        rowQC8 = boxQC.row()

        rowQC1.prop(bpy.context.scene.SrcEngCollProperties, "QC_Folder")
        rowQC2.prop(bpy.context.scene.SrcEngCollProperties,
                    "QC_Src_Models_Dir")
        rowQC3.prop(bpy.context.scene.SrcEngCollProperties, "QC_Src_Mats_Dir")
        rowQC4.enabled = len(bpy.context.scene.SrcEngCollProperties.QC_Folder) > 0 and len(
            bpy.context.scene.SrcEngCollProperties.QC_Src_Models_Dir) > 0 and len(bpy.context.scene.SrcEngCollProperties.QC_Src_Mats_Dir) > 0
        rowQC4.prop(bpy.context.scene.SrcEngCollProperties, "QC_SurfaceProp")
        rowQC5.operator("object.src_eng_qc")
        rowQC6.operator("object.src_eng_ragdoll_qci")
        rowQC7.operator("object.copy_qc_overrides")
        rowQC8.operator("object.clear_qc_overrides")

        boxVMF = layout.box()
        rowVMF1 = boxVMF.row()
        rowVMF2 = boxVMF.row()
        boxVMF2 = boxVMF.box()
        rowVMF3 = boxVMF2.row()
        rowVMF4 = boxVMF2.row()
        rowVMF1.prop(bpy.context.scene.SrcEngCollProperties, "VMF_File")
        rowVMF2.prop(bpy.context.scene.SrcEngCollProperties, "VMF_Remove")
        rowVMF3.operator("object.src_eng_vmf_update")
        rowVMF4.operator("object.src_eng_vmf_clean_duplicate")
        boxVMF2.enabled = len(
            bpy.context.scene.SrcEngCollProperties.VMF_File) > 0
        
        # Export as Brushes
        boxBrush = layout.box()
        boxBrush.label(text="Hammer Brushes")
        rowBrush1 = boxBrush.row()
        rowBrush2 = boxBrush.row()
        rowBrush3 = boxBrush.row()

        rowBrush1.prop(bpy.context.scene.SrcEngCollProperties, "VMF_Export_Dir")
        rowBrush2.prop(bpy.context.scene.SrcEngCollProperties, "VMF_Texture")
        rowBrush3.operator("object.src_eng_vmf_export")

        # Unreal Engine
        boxUnreal = layout.box()
        boxUnreal.label(text="Unreal Engine")
        rowUnreal1 = boxUnreal.row()
        rowUnreal1.operator("object.rename_collision_for_unreal")
        rowUnreal2 = boxUnreal.row()
        rowUnreal2.prop(bpy.context.scene.SrcEngCollProperties, "Unreal_Export_Dir")
        rowUnreal3 = boxUnreal.row()
        rowUnreal3.operator("object.src_eng_unreal_export_fbx")
        
# End of classes


classes = (
    VIEW3D_PT_src_eng_coll_gen,
    VIEW3D_PT_SrcEngCollGen_SubPanel_Generate,
    VIEW3D_PT_SrcEngCollGen_SubPanel_Cleanup,
    VIEW3D_PT_SrcEngCollGen_SubPanel_Compile,
    SrcEngCollProperties,
    GenerateFromFaces,
    GenerateFromUVMap,
    GenerateFromFracture,
    GenerateFromBisection,
    GenerateFromWeights,
    SplitUpSrcCollision,
    GenerateSourceQC,
    GenerateRagdollQCI,
    CopyQCOverrides,
    ClearQCOverrides,
    Cleanup_MergeAdjacentSimilars,
    Cleanup_ProcessThinHulls,
    Cleanup_ForceConvex,
    Cleanup_Shrinkwrap,
    Cleanup_ProcessInsideHulls,
    Cleanup_CountHulls,
    Cleanup_FindMultiweightedHulls,
    CleanupCollection,
    RecommendedCollSettings,
    UpdateVMF,
    CleanDuplicateVMF,
    ExportVMF,
    UnrealRename,
    UnrealExportFBX,
    Cleanup_ColorHulls,
    Cleanup_ClearHullColors,
    Cleanup_FindInvalidHulls,
    Manual_HullFromSelection,
    Manual_BoxFromSelection,
    Manual_BoxPerPart,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)

    bpy.types.Scene.SrcEngCollProperties = bpy.props.PointerProperty(
        type=SrcEngCollProperties)


def unregister():
    for cls in classes:
        bpy.utils.unregister_class(cls)

    del bpy.types.Scene.SrcEngCollProperties


if __name__ == "__main__":
    register()
