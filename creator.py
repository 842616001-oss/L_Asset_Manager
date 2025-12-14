# creator.py

import bpy
import os
import sys
import json
import subprocess
import math
import mathutils
from pathlib import Path
from bpy.app.handlers import persistent

# from .cache import addon_asset_libraries # <--- 我们将修改这一部分


try:
    # 此导入在Blender主界面作为插件加载时会成功
    from .cache import addon_asset_libraries
except ImportError:
    # 当作为后台独立脚本运行时，相对导入会失败。
    # 我们捕获这个错误，并定义一个假的空列表，以确保脚本的其余部分能够被Python解释器正常解析。
    # 后台进程实际上并不需要这个缓存数据。
    addon_asset_libraries = []

# ==============================================================================
#  部分 1: Blender 插件属性、操作符和注册
# ==============================================================================

class L_ASSET_CategoryItem(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="Name", default="")


class L_ASSET_SubCategoryItem(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="Name", default="")


# --- 核心回调与更新函数 ---

def get_asset_libs_callback(self, context):
    """获取资产库列表 (最终方案: 从纯Python缓存中获取)"""
    if not addon_asset_libraries:
        return [('NONE', "无缓存,请在设置中刷新", "")]

    items = [(str(i), lib['name'], f"路径: {lib['path']}") for i, lib in enumerate(addon_asset_libraries) if
             lib['name'] and lib['path']]

    return items if items else [('NONE', "无有效资产库", "")]


def update_collections_and_path(self, context):
    """核心更新函数 (最终方案: 通过索引从缓存中查找)"""
    selected_lib_path = ""

    try:
        # self.library_name 现在是数字索引的字符串形式，例如 "0", "1"
        lib_index = int(self.library_name)

        # 检查索引是否有效，防止越界
        if 0 <= lib_index < len(addon_asset_libraries):
            # 通过安全的索引从我们的全局缓存中获取路径
            selected_lib_path = addon_asset_libraries[lib_index]['path']
    except (ValueError, IndexError):
        pass

    # --- 后续逻辑完全保持不变 ---
    if not selected_lib_path or not os.path.isdir(bpy.path.abspath(selected_lib_path)):
        self.category_collection.clear()
        self.subcategory_collection.clear()
        self.final_path = ""
        return

    type_path = Path(bpy.path.abspath(selected_lib_path)) / self.asset_type
    self.category_collection.clear()
    if type_path.is_dir():
        try:
            subdirs = sorted([d.name for d in os.scandir(str(type_path)) if d.is_dir()])
            for name in subdirs:
                item = self.category_collection.add()
                item.name = name
        except Exception as e:
            print(f"Error scanning categories: {e}")

    effective_category = ""
    if self.use_new_category:
        effective_category = self.new_category_name.strip()
    else:
        effective_category = self.category

    if not effective_category:
        self.subcategory_collection.clear()
        self.final_path = ""
        return

    category_path = type_path / effective_category
    self.subcategory_collection.clear()
    if category_path.is_dir():
        try:
            subdirs = sorted([d.name for d in os.scandir(str(category_path)) if d.is_dir()])
            for name in subdirs:
                item = self.subcategory_collection.add()
                item.name = name
        except Exception as e:
            print(f"Error scanning subcategories: {e}")

    effective_subcategory = ""
    if self.use_new_subcategory:
        effective_subcategory = self.new_subcategory_name.strip()
    else:
        effective_subcategory = self.subcategory

    if effective_subcategory:
        self.final_path = str(category_path / effective_subcategory)
    else:
        self.final_path = str(category_path)



@persistent
def on_load_post_handler(dummy):
    """文件加载后运行，确保UI状态正确"""
    def update_ui():
        if bpy.context.scene and hasattr(bpy.context.scene, 'l_asset_creator_props'):
            props = bpy.context.scene.l_asset_creator_props
            update_collections_and_path(props, bpy.context)
        return None # 返回None可以让定时器只运行一次

    # 新代码，使用 register
    if not bpy.app.timers.is_registered(update_ui):
        bpy.app.timers.register(update_ui, first_interval=0.1)


# --- 属性组 ---
class L_ASSET_CreatorProperties(bpy.types.PropertyGroup):
    library_name: bpy.props.EnumProperty(name="资产库", description="选择目标资产库", items=get_asset_libs_callback,
                                         update=update_collections_and_path)
    asset_type: bpy.props.EnumProperty(name="资产类型", description="选择要创建的资产类型",
                                       items=[('models', "模型", ""), ('materials', "材质", ""),
                                              ('hdri', "世界(HDRI)", ""), ('images', "图片", ""), ('mixed', "综合资产", "适用于包含多种类型资产的混合文件"),('GeometryNodes', "几何节点", "")],
                                       default='models', update=update_collections_and_path)


    # --- 一级分类 ---
    use_new_category: bpy.props.BoolProperty(name="创建新一级分类", default=False, update=update_collections_and_path)
    new_category_name: bpy.props.StringProperty(name="新名称", description="输入新的一级分类文件夹名", default="",
                                                update=update_collections_and_path)
    category: bpy.props.StringProperty(name="一级分类", description="选择已有的一级分类目录", default="",
                                       update=update_collections_and_path)
    category_collection: bpy.props.CollectionProperty(type=L_ASSET_CategoryItem)

    # --- 二级分类 ---
    use_new_subcategory: bpy.props.BoolProperty(name="创建新二级分类", default=False,
                                                update=update_collections_and_path)
    new_subcategory_name: bpy.props.StringProperty(name="新名称", description="输入新的二级分类文件夹名", default="",
                                                   update=update_collections_and_path)
    subcategory: bpy.props.StringProperty(name="二级分类", description="选择已有的二级分类目录", default="",
                                          update=update_collections_and_path)
    subcategory_collection: bpy.props.CollectionProperty(type=L_ASSET_SubCategoryItem)

    # --- 最终路径和渲染设置 ---
    final_path: bpy.props.StringProperty(name="最终存放路径", description="根据您的选择生成的最终路径")
    render_engine: bpy.props.EnumProperty(name="渲染引擎",
                                          items=[('CYCLES', "Cycles", ""), ('BLENDER_EEVEE', "Eevee", "")],
                                          default='CYCLES')
    resolution_x: bpy.props.IntProperty(name="宽度", default=512, min=64, max=4096)
    resolution_y: bpy.props.IntProperty(name="高度", default=512, min=64, max=4096)
    samples: bpy.props.IntProperty(name="Cycles采样", default=64, min=1, max=4096)


def run_background_process(data_to_pass):
    script_path = os.path.realpath(__file__)
    blender_exe = bpy.app.binary_path
    command = [blender_exe, "--background", "--python", script_path, '--', '--worker', json.dumps(data_to_pass)]
    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.CREATE_NO_WINDOW
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8',
                               creationflags=creationflags)
    stdout, stderr = process.communicate()
    return process.returncode, stdout, stderr


class L_ASSET_OT_BatchSaveAssets(bpy.types.Operator):
    bl_idname = "l_asset_manager.batch_save_assets"
    bl_label = "创建选中项的资产"
    bl_description = "根据模式，为选中项批量创建资产"
    mode: bpy.props.StringProperty()
    _timer = None;
    targets = [];
    current_index = 0;
    total_files = 0
    base_path: bpy.props.StringProperty();
    shared_settings_data_str: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        settings = context.scene.l_asset_creator_props
        return context.selected_objects and bpy.data.is_saved and settings.final_path != ""

    def modal(self, context, event):
        if event.type == 'TIMER':
            if self.current_index >= self.total_files: self.finish(context); return {'FINISHED'}
            progress_text = f"正在处理资产 ({self.current_index + 1}/{self.total_files})... 按 ESC 取消"
            context.workspace.status_text_set_internal(progress_text)
            item = self.targets[self.current_index]
            asset_type_map = {'OBJECTS': 'OBJECT', 'MATERIALS': 'MATERIAL', 'GEOMETRY_NODES': 'GEOMETRY_NODES'}
            asset_type = asset_type_map.get(self.mode, '')
            asset_name = item.name.split('.')[0]
            print(f"--- 处理中 ({self.current_index + 1}/{self.total_files}): {asset_type} '{asset_name}' ---")
            asset_folder_path = Path(self.base_path) / asset_name
            os.makedirs(asset_folder_path, exist_ok=True)
            shared_data = json.loads(self.shared_settings_data_str)
            data_to_pass = shared_data.copy()
            data_to_pass.update(
                {"asset_name": asset_name, "asset_type": asset_type, "output_folder": str(asset_folder_path)})
            if self.mode == 'OBJECTS':
                data_to_pass["object_names"] = [o.name for o in self.get_object_hierarchy(item)]
            elif self.mode == 'MATERIALS':
                data_to_pass["material_name"] = item.name
            elif self.mode == 'GEOMETRY_NODES':
                data_to_pass["node_group_name"] = item.name
            returncode, stdout, stderr = run_background_process(data_to_pass)
            if returncode != 0:
                error_message = f"创建资产 '{asset_name}' 时后台失败! 详情请查看系统控制台。操作已中止。"
                self.report({'ERROR'}, error_message);
                print(f"后台错误输出:\nSTDOUT:\n{stdout}\nSTDERR:\n{stderr}");
                self.finish(context);
                return {'CANCELLED'}
            print(f"后台成功输出:\n{stdout}");
            self.current_index += 1;
            context.area.tag_redraw();
            return {'PASS_THROUGH'}
        elif event.type == 'ESC':
            print("用户取消操作。"); self.finish(context); return {'CANCELLED'}
        return {'PASS_THROUGH'}

    def invoke(self, context, event):
        try:
            bpy.ops.wm.save_mainfile()
        except RuntimeError as e:
            self.report({'WARNING'}, f"自动保存当前文件失败: {e}。")
        settings = context.scene.l_asset_creator_props;
        self.base_path = settings.final_path
        if not self.base_path: self.report({'ERROR'}, "未能生成有效的存放路径。"); return {'CANCELLED'}
        # 在执行时，如果路径不存在则创建它
        os.makedirs(self.base_path, exist_ok=True)
        shared_settings = {"render_engine": settings.render_engine, "resolution_x": settings.resolution_x,
                           "resolution_y": settings.resolution_y, "samples": settings.samples,
                           "source_blend_file": bpy.data.filepath}
        self.shared_settings_data_str = json.dumps(shared_settings)
        if self.mode == 'OBJECTS':
            self.targets = [obj for obj in context.selected_objects if
                            obj.parent is None or obj.parent not in context.selected_objects]
        elif self.mode == 'MATERIALS':
            mats = set(mat_slot.material for obj in context.selected_objects for mat_slot in obj.material_slots if
                       mat_slot.material)
            if not mats: self.report({'WARNING'}, "选中的物体上没有任何材质。"); return {'CANCELLED'}
            self.targets = list(mats)
        elif self.mode == 'GEOMETRY_NODES':
            gn_groups = set(mod.node_group for obj in context.selected_objects for mod in obj.modifiers if
                            mod.type == 'NODES' and mod.node_group)
            if not gn_groups: self.report({'WARNING'}, "选中物体上无几何节点修改器。"); return {'CANCELLED'}
            self.targets = list(gn_groups)
        self.total_files = len(self.targets)
        if self.total_files == 0: self.report({'INFO'}, "未找到符合条件的目标。"); return {'CANCELLED'}
        self.report({'INFO'}, f"即将开始为 {self.total_files} 个 '{self.mode}' 资产创建任务...")
        self.current_index = 0;
        context.window_manager.modal_handler_add(self);
        self._timer = context.window_manager.event_timer_add(0.1, window=context.window);
        return {'RUNNING_MODAL'}

    def finish(self, context):
        if self._timer: context.window_manager.event_timer_remove(self._timer); self._timer = None
        context.workspace.status_text_set_internal(None);
        self.report({'INFO'}, "批处理任务结束！");
        print("模态操作结束。")

    def get_object_hierarchy(self, obj):
        hierarchy = {obj};
        to_process = list(obj.children)
        while to_process:
            child = to_process.pop(0);
            hierarchy.add(child);
            to_process.extend(child.children)
        return list(hierarchy)


class L_ASSET_OT_SaveWorldAsset(bpy.types.Operator):
    bl_idname = "l_asset_manager.save_world_asset";
    bl_label = "创建世界(HDRI)资产";
    bl_description = "将当前场景的世界环境保存为一个资产"

    @classmethod
    def poll(cls, context):
        settings = context.scene.l_asset_creator_props
        return context.scene.world and bpy.data.is_saved and settings.final_path != ""

    def execute(self, context):
        try:
            bpy.ops.wm.save_mainfile()
        except RuntimeError as e:
            self.report({'WARNING'}, f"自动保存失败: {e}")
        settings = context.scene.l_asset_creator_props;
        base_path = settings.final_path
        if not base_path: self.report({'ERROR'}, "未能生成有效的存放路径。"); return {'CANCELLED'}
        os.makedirs(base_path, exist_ok=True)
        world_to_save = context.scene.world;
        asset_name = world_to_save.name.split('.')[0]
        asset_folder_path = os.path.join(base_path, asset_name);
        os.makedirs(asset_folder_path, exist_ok=True)
        world_to_save.asset_mark();
        world_to_save.preview_ensure();
        preview = world_to_save.preview
        if not (preview and preview.image_size[0] > 0):
            self.report({'ERROR'}, f"无法为世界 '{asset_name}' 生成预览图。");
            world_to_save.asset_clear();
            return {'CANCELLED'}
        try:
            png_filename = f"{asset_name}.png";
            filepath = os.path.join(asset_folder_path, png_filename)
            img = bpy.data.images.new(name=png_filename, width=preview.image_size[0], height=preview.image_size[1],
                                      alpha=True)
            img.pixels.foreach_set(preview.image_pixels_float);
            img.filepath_raw = filepath;
            img.file_format = 'PNG';
            img.save()
            print(f"已提取并保存世界预览图: {filepath}")
        except Exception as e:
            self.report({'ERROR'}, f"提取预览图失败: {e}");
            world_to_save.asset_clear();
            return {'CANCELLED'}
        finally:
            if 'img' in locals() and img.name in bpy.data.images: bpy.data.images.remove(img)
        data_to_save = get_all_dependencies_worker(world_to_save)
        blend_filepath = os.path.join(asset_folder_path, asset_name + ".blend")
        bpy.data.libraries.write(blend_filepath, data_to_save, fake_user=True, compress=True)
        world_to_save.asset_clear();
        self.report({'INFO'}, f"世界资产 '{asset_name}' 已成功创建！");
        return {'FINISHED'}


classes_to_register = (
    L_ASSET_CategoryItem, L_ASSET_SubCategoryItem, L_ASSET_CreatorProperties, L_ASSET_OT_BatchSaveAssets,
    L_ASSET_OT_SaveWorldAsset)


def register():
    try:
        for cls in classes_to_register: bpy.utils.register_class(cls)
        bpy.types.Scene.l_asset_creator_props = bpy.props.PointerProperty(type=L_ASSET_CreatorProperties)
        if on_load_post_handler not in bpy.app.handlers.load_post:
            bpy.app.handlers.load_post.append(on_load_post_handler)
    except (ValueError, RuntimeError):
        pass


def unregister():
    try:
        if on_load_post_handler in bpy.app.handlers.load_post:
            bpy.app.handlers.load_post.remove(on_load_post_handler)
        if hasattr(bpy.types.Scene, 'l_asset_creator_props'): del bpy.types.Scene.l_asset_creator_props
        for cls in reversed(classes_to_register): bpy.utils.unregister_class(cls)
    except (AttributeError, RuntimeError, ValueError):
        pass


# ==============================================================================
#  部分 2: 后台工作者
# ==============================================================================

def get_all_dependencies_worker(data_block):
    deps = set()
    if data_block is None: return deps
    deps.add(data_block)
    if hasattr(data_block, 'objects'):
        for obj in data_block.objects: deps.update(get_all_dependencies_worker(obj))
    if hasattr(data_block, 'data') and data_block.data: deps.update(get_all_dependencies_worker(data_block.data))
    if hasattr(data_block, 'materials'):
        for mat in data_block.materials:
            if mat: deps.update(get_all_dependencies_worker(mat))
    if hasattr(data_block, 'node_tree') and data_block.node_tree: deps.add(data_block.node_tree)
    return deps


def frame_camera_to_objects_worker(camera, objects_to_frame, asset_type):
    if not objects_to_frame: return
    if asset_type in ['OBJECT', 'GEOMETRY_NODES']:
        temp_mesh_obs = []
        depsgraph = bpy.context.evaluated_depsgraph_get()
        for obj in objects_to_frame:
            eval_obj = obj.evaluated_get(depsgraph)
            try:
                mesh_data = eval_obj.to_mesh()
                mesh_obj = bpy.data.objects.new(f"{obj.name}_TempMesh", mesh_data)
                mesh_obj.matrix_world = obj.matrix_world
                bpy.context.scene.collection.objects.link(mesh_obj)
                temp_mesh_obs.append(mesh_obj)
            except RuntimeError as e:
                print(f"警告：为物体 '{obj.name}' 计算最终网格失败: {e}。将使用原始边界框。")
                temp_mesh_obs.append(obj)
        targets_to_frame = temp_mesh_obs
    else:
        targets_to_frame = objects_to_frame

    bpy.ops.object.select_all(action='DESELECT')
    for obj in targets_to_frame:
        try:
            obj.select_set(True)
        except RuntimeError:
            print(f"无法选择物体 {obj.name}，可能不在当前视图层。跳过...")
            continue

    if not bpy.context.selected_objects: return

    bpy.context.view_layer.objects.active = camera
    camera.select_set(True)

    if asset_type == 'MATERIAL':
        camera.location = (0, -2.8, 0.2)
        look_at_target = mathutils.Vector((0.0, 0.0, 0.0))
        camera.rotation_euler = (look_at_target - camera.location).to_track_quat('-Z', 'Y').to_euler()
    else:
        direction_to_camera = mathutils.Vector((1, -1.5, 0.8)).normalized()
        min_corner = mathutils.Vector((float('inf'),) * 3)
        max_corner = mathutils.Vector((float('-inf'),) * 3)
        for obj in targets_to_frame:
            for corner in obj.bound_box:
                world_corner = obj.matrix_world @ mathutils.Vector(corner)
                min_corner = mathutils.Vector(min(c1, c2) for c1, c2 in zip(min_corner, world_corner))
                max_corner = mathutils.Vector(max(c1, c2) for c1, c2 in zip(max_corner, world_corner))
        center = (min_corner + max_corner) / 2.0
        camera.location = center + direction_to_camera * 5
        camera.rotation_euler = (center - camera.location).to_track_quat('-Z', 'Y').to_euler()

    bpy.ops.view3d.camera_to_view_selected()

    if camera.data.type == 'PERSP':
        if asset_type == 'MATERIAL':
            camera.data.lens += 30
        else:
            camera.data.lens += 5

    if asset_type in ['OBJECT', 'GEOMETRY_NODES'] and targets_to_frame != objects_to_frame:
        for obj in temp_mesh_obs: bpy.data.objects.remove(obj, do_unlink=True)


def run_asset_creation_worker(data):
    print("后台工作模式启动...")
    asset_name, asset_type, output_folder, source_blend_file = data["asset_name"], data["asset_type"], data[
        "output_folder"], data["source_blend_file"]
    render_engine, resolution_x, resolution_y, samples = data["render_engine"], data["resolution_x"], data[
        "resolution_y"], data["samples"]

    data_to_append_names = []
    if asset_type == 'OBJECT':
        data_to_append_names = data["object_names"]
    elif asset_type == 'MATERIAL':
        data_to_append_names = [data["material_name"]]
    elif asset_type == 'GEOMETRY_NODES':
        data_to_append_names = [data["node_group_name"]]

    appended_data = []
    with bpy.data.libraries.load(source_blend_file, link=False) as (data_from, data_to):
        if asset_type == 'OBJECT':
            data_to.objects = [name for name in data_from.objects if name in data_to_append_names]
            appended_data = data_to.objects
        elif asset_type == 'MATERIAL':
            data_to.materials = [name for name in data_from.materials if name in data_to_append_names]
            appended_data = data_to.materials
        elif asset_type == 'GEOMETRY_NODES':
            data_to.node_groups = [name for name in data_from.node_groups if name in data_to_append_names]
            appended_data = data_to.node_groups

    if not appended_data:
        raise RuntimeError(f"无法在源文件 '{os.path.basename(source_blend_file)}' 中找到数据: {data_to_append_names}。")

    scene = bpy.data.scenes.new(f"{asset_name}_Preview")
    if bpy.context.window:
        bpy.context.window.scene = scene
    else:
        # 适用于后台无窗口模式
        bpy.context.screen.scene = scene

    objects_to_process = [];
    data_to_mark_as_asset = None
    if asset_type == 'OBJECT':
        for obj in appended_data: scene.collection.objects.link(obj); objects_to_process.append(obj)
        data_to_mark_as_asset = appended_data[0]
    elif asset_type == 'MATERIAL':
        material_to_save = appended_data[0];
        material_to_save.name = asset_name
        bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=1, location=(0, 0, 0))
        sphere = bpy.context.active_object
        subdiv_mod = sphere.modifiers.new(name="Subdivision", type='SUBSURF');
        subdiv_mod.levels = 1
        bpy.context.view_layer.objects.active = sphere
        bpy.ops.object.modifier_apply(modifier=subdiv_mod.name);
        bpy.ops.object.shade_smooth()
        sphere.name = f"{asset_name}_Preview_Sphere"
        if sphere.data.materials:
            sphere.data.materials[0] = material_to_save
        else:
            sphere.data.materials.append(material_to_save)
        objects_to_process.append(sphere);
        data_to_mark_as_asset = material_to_save
    elif asset_type == 'GEOMETRY_NODES':
        gn_group_to_apply = appended_data[0];
        gn_group_to_apply.name = asset_name
        bpy.ops.mesh.primitive_plane_add(size=2, location=(0, 0, 0))
        preview_plane = bpy.context.active_object;
        preview_plane.name = f"{asset_name}_Preview_Plane"
        gn_mod = preview_plane.modifiers.new(name=asset_name, type='NODES');
        gn_mod.node_group = gn_group_to_apply
        objects_to_process.append(preview_plane);
        data_to_mark_as_asset = gn_group_to_apply

    if not data_to_mark_as_asset: raise RuntimeError("无法确定要标记为资产的数据块。")

    world = bpy.data.worlds.new("AssetWorld");
    scene.world = world;
    world.use_nodes = True;
    nt = world.node_tree
    for node in nt.nodes:
        if node.type != 'OUTPUT_WORLD': nt.nodes.remove(node)
    output_node = nt.nodes[0] if nt.nodes else None
    if output_node:
        bg_node = nt.nodes.new(type='ShaderNodeBackground');
        nt.links.new(bg_node.outputs['Background'], output_node.inputs['Surface'])
        tex_coord_node = nt.nodes.new(type='ShaderNodeTexCoord');
        mapping_node = nt.nodes.new(type='ShaderNodeMapping')
        mapping_node.inputs['Rotation'].default_value[2] = math.radians(150);
        env_tex_node = nt.nodes.new(type='ShaderNodeTexEnvironment')

        # --- 修改部分 ---
        # 新路径：动态指向插件目录下的 "hdri" 文件夹
        addon_dir = os.path.dirname(os.path.realpath(__file__))
        hdri_path = os.path.join(addon_dir, "hdri", "OVERCAST_01.hdr")

        if os.path.exists(hdri_path):
            env_tex_node.image = bpy.data.images.load(hdri_path)
        else:
            print(f"警告：未在以下路径找到预览HDRI文件: {hdri_path}")

        bg_node.inputs['Strength'].default_value = 1.0
        nt.links.new(tex_coord_node.outputs['Generated'], mapping_node.inputs['Vector'])
        nt.links.new(mapping_node.outputs['Vector'], env_tex_node.inputs['Vector'])
        nt.links.new(env_tex_node.outputs['Color'], bg_node.inputs['Color'])

    cam_data = bpy.data.cameras.new("AssetCamData");
    camera = bpy.data.objects.new("AssetCamera", cam_data)
    scene.collection.objects.link(camera);
    scene.camera = camera
    frame_camera_to_objects_worker(camera, objects_to_process, asset_type)

    scene.render.engine = render_engine;
    scene.render.resolution_x = resolution_x;
    scene.render.resolution_y = resolution_y
    scene.render.film_transparent = True;
    scene.render.image_settings.file_format = 'PNG'
    scene.render.filepath = os.path.join(output_folder, asset_name + ".png")
    if render_engine == 'CYCLES':
        scene.cycles.samples = samples;
        scene.cycles.max_bounces = 6;
        scene.cycles.diffuse_bounces = 4
        scene.cycles.glossy_bounces = 4;
        scene.cycles.transparent_max_bounces = 4;
        scene.cycles.transmission_bounces = 4
        try:
            cycles_prefs = bpy.context.preferences.addons['cycles'].preferences
            cycles_prefs.compute_device_type = 'CUDA';
            scene.cycles.device = 'GPU'
        except Exception:
            scene.cycles.device = 'CPU'
    bpy.ops.render.render(scene=scene.name, write_still=True)
    data_to_mark_as_asset.asset_mark()
    data_to_save = get_all_dependencies_worker(data_to_mark_as_asset)
    if asset_type in ['MATERIAL', 'GEOMETRY_NODES']:
        data_to_save.update(get_all_dependencies_worker(objects_to_process[0]))
    data_to_save.add(camera);
    data_to_save.add(cam_data);
    data_to_save.add(world)
    if world.node_tree: data_to_save.add(world.node_tree)
    data_to_save.add(scene)
    blend_filepath = os.path.join(output_folder, asset_name + ".blend")
    bpy.data.libraries.write(blend_filepath, data_to_save, fake_user=True, compress=True)
    print(f"资产 '{asset_name}' 已在后台成功创建。")


if __name__ == "__main__":
    if '--worker' in sys.argv:
        worker_arg_index = -1
        try:
            worker_arg_index = sys.argv.index('--worker')
            json_data_arg = sys.argv[worker_arg_index + 1]
            data = json.loads(json_data_arg)
            run_asset_creation_worker(data)
        except Exception as e:
            print(f"后台脚本发生严重错误: {e}");
            import traceback;

            traceback.print_exc();
            sys.exit(1)