# actions.py

import bpy
import os
import json
import time
import re
from mathutils import Vector, Euler


def dispatch_action(operator, context, browser_window, action_type, params):
    action_map = {
        'material_apply': execute_material_action,
        'material_node_group_import': execute_material_node_group_import_action,
        'pbr_texture_set_create': execute_pbr_texture_set_create_action,
        'model_import': execute_model_import,
        'model_import_editable': execute_model_import_editable,
        'model_import_fbx': execute_model_import_fbx, # <--- 【新增】注册FBX导入动作
        'model_replace': execute_model_replace,
        'geometry_node_modifier': execute_gn_action,
        'geometry_node_import': execute_geonode_import_action,
        'generic_node_group_import': execute_generic_node_group_import_action,
        'hdri': execute_hdri_action,
        'image_texture': execute_image_texture_action,
        'image_plane': execute_image_plane_action,
        'vdb_import': execute_vdb_import_action,
        'abc_import': execute_abc_import_action,
        'script_run': execute_script_run,
    }

    if action_type in action_map:
        action_map[action_type](operator, context, **params)
    else:
        print(f"L资产管理器 警告: 未知的动作类型 '{action_type}'")


# --- PBR材质创建相关函数 ---
_texture_type_mapping = {
    "base": "BaseColor", "color": "BaseColor", "diffuse": "BaseColor", "albedo": "BaseColor",
    "metallic": "Metallic", "metalness": "Metallic",
    "roughness": "Roughness", "glossiness": "Roughness",
    "normal": "Normal", "nrm": "Normal",
    "bump": "Bump", "NormalBump": "Bump",
    "height": "Displacement", "displacement": "Displacement", "disp": "Displacement", "depth": "Displacement",
    "opacity": "Alpha", "alpha": "Alpha",
    "specular": "Specular",
    "ao": "AmbientOcclusion", "ambientocclusion": "AmbientOcclusion",
}


def _create_pbr_material_from_textures(material, texture_files, desired_lod_str=None):
    """
    (辅助函数) 为材质添加PBR贴图并排布节点【LOD支持版】
    :param material: 要操作的材质
    :param texture_files: 包含所有贴图路径的列表
    :param desired_lod_str: 期望的LOD字符串，例如 'lod6' (小写)
    """
    material.use_nodes = True
    nodes, links = material.node_tree.nodes, material.node_tree.links
    nodes.clear()

    principled_node = nodes.new(type='ShaderNodeBsdfPrincipled')
    principled_node.location = Vector((200, -200))
    output_node = nodes.new(type='ShaderNodeOutputMaterial')
    output_node.location = Vector((600, -200))
    links.new(principled_node.outputs['BSDF'], output_node.inputs['Surface'])

    # --- 智能LOD贴图匹配逻辑 ---
    final_texture_paths = {}
    any_lod_pattern = re.compile(r'lod\d+', re.IGNORECASE)

    # 反转映射，方便按类型查找关键字: {'BaseColor': ['base', 'color', ...], ...}
    type_to_keywords = {}
    for keyword, tex_type in _texture_type_mapping.items():
        if tex_type not in type_to_keywords:
            type_to_keywords[tex_type] = []
        type_to_keywords[tex_type].append(keyword)

    # 为每一个PBR通道（'BaseColor', 'Roughness'等）寻找最佳贴图
    for tex_type, keywords in type_to_keywords.items():
        found_path = None

        # 优先通道：寻找与模型LOD完全匹配的贴图
        if desired_lod_str:
            for f_path in texture_files:
                f_name_lower = os.path.basename(f_path).lower()
                # 文件名需要同时包含LOD字符串和贴图类型关键字
                if desired_lod_str in f_name_lower and any(kw in f_name_lower for kw in keywords):
                    found_path = f_path
                    break

        # 备用通道：如果没找到LOD匹配的，就找不含任何LOD字样的“默认”贴图
        if not found_path:
            for f_path in texture_files:
                f_name_lower = os.path.basename(f_path).lower()
                if not any_lod_pattern.search(f_name_lower) and any(kw in f_name_lower for kw in keywords):
                    found_path = f_path
                    break

        if found_path:
            final_texture_paths[tex_type] = found_path

    # --- 节点创建和连接 (使用匹配到的final_texture_paths) ---
    tex_coord_node = nodes.new(type='ShaderNodeTexCoord')
    tex_coord_node.location = Vector((-800, 0))
    mapping_node = nodes.new(type='ShaderNodeMapping')
    mapping_node.location = Vector((-600, 0))
    links.new(tex_coord_node.outputs['UV'], mapping_node.inputs['Vector'])

    texture_nodes = {}
    y_offset = 0
    node_order = ["BaseColor", "Metallic", "Specular", "Roughness", "Normal", "Bump", "Alpha", "Displacement",
                  "AmbientOcclusion"]
    for tex_type in node_order:
        if file_path := final_texture_paths.get(tex_type):
            is_color = tex_type not in ["Roughness", "Normal", "Bump", "Displacement", "Alpha", "Metallic",
                                        "AmbientOcclusion", "Specular"]
            tex_node = nodes.new(type='ShaderNodeTexImage')
            tex_node.image = bpy.data.images.load(file_path)
            tex_node.label = tex_type
            tex_node.location = Vector((-400, y_offset))
            tex_node.image.colorspace_settings.name = 'sRGB' if is_color else 'Non-Color'
            links.new(mapping_node.outputs['Vector'], tex_node.inputs['Vector'])
            texture_nodes[tex_type] = tex_node
            y_offset -= 300

    # --- 连接基础贴图 ---
    if "BaseColor" in texture_nodes: links.new(texture_nodes["BaseColor"].outputs['Color'],
                                               principled_node.inputs['Base Color'])
    if "Metallic" in texture_nodes: links.new(texture_nodes["Metallic"].outputs['Color'],
                                              principled_node.inputs['Metallic'])
    if "Roughness" in texture_nodes: links.new(texture_nodes["Roughness"].outputs['Color'],
                                               principled_node.inputs['Roughness'])
    if "Alpha" in texture_nodes: links.new(texture_nodes["Alpha"].outputs['Color'], principled_node.inputs['Alpha'])

    # --- 【新增】连接Specular贴图 ---
    if "Specular" in texture_nodes: links.new(texture_nodes["Specular"].outputs['Color'],
                                              principled_node.inputs['Specular IOR Level'])

    # --- 【修改】重写 Normal 和 Bump 的连接逻辑 ---
    normal_map_node = None
    if "Normal" in texture_nodes:
        normal_map_node = nodes.new(type='ShaderNodeNormalMap')
        normal_map_node.location = Vector((-100, -900)) # 调整位置避免重叠
        links.new(texture_nodes["Normal"].outputs['Color'], normal_map_node.inputs['Color'])

    bump_node = None
    if "Bump" in texture_nodes:
        bump_node = nodes.new(type='ShaderNodeBump')
        bump_node.location = Vector((-100, -1200)) # 调整位置避免重叠
        links.new(texture_nodes["Bump"].outputs['Color'], bump_node.inputs['Height'])

    # 根据您描述的逻辑进行最终连接
    if bump_node:
        # 如果存在Bump节点，它永远是最终连接到BSDF的节点
        if normal_map_node:
            # 如果Normal节点也存在，则将其串联到Bump节点的法向输入上
            links.new(normal_map_node.outputs['Normal'], bump_node.inputs['Normal'])
        # 将Bump节点的最终输出连接到BSDF
        links.new(bump_node.outputs['Normal'], principled_node.inputs['Normal'])
    elif normal_map_node:
        # 如果只存在Normal节点（不存在Bump节点），则直接连接它
        links.new(normal_map_node.outputs['Normal'], principled_node.inputs['Normal'])

    # --- Displacement 连接逻辑保持不变 ---
    if "Displacement" in texture_nodes:
        disp_node = nodes.new(type='ShaderNodeDisplacement')
        disp_node.location = Vector((400, -400))
        links.new(texture_nodes["Displacement"].outputs['Color'], disp_node.inputs['Height'])
        links.new(disp_node.outputs['Displacement'], output_node.inputs['Displacement'])
        disp_node.inputs['Scale'].default_value = 0.05


def execute_pbr_texture_set_create_action(operator, context, file_path, asset_name, **kwargs):
    """从PBR贴图文件夹为选中物体创建新材质"""
    active_obj = context.active_object
    if not active_obj or active_obj.type not in {'MESH', 'CURVE', 'SURFACE'}:
        operator.report({'ERROR'}, "请先选择一个可应用材质的物体。")
        return
    if not os.path.isdir(file_path):
        operator.report({'ERROR'}, f"PBR贴图路径无效: {file_path}")
        return
    texture_files = [os.path.join(file_path, f) for f in os.listdir(file_path) if
                     f.lower().endswith(('.png', '.jpg', '.jpeg', '.exr', '.tif'))]
    if not texture_files:
        operator.report({'ERROR'}, "在文件夹中未找到贴图文件。")
        return

    new_mat = bpy.data.materials.new(name=asset_name)
    if active_obj.material_slots:
        active_obj.material_slots[active_obj.active_material_index].material = new_mat
    else:
        active_obj.data.materials.append(new_mat)

    _create_pbr_material_from_textures(new_mat, texture_files)
    operator.report({'INFO'}, f"成功为物体 '{active_obj.name}' 创建PBR材质 '{asset_name}'。")


# --- 材质、节点组相关动作 ---

def execute_material_action(operator, context, file_path, asset_name, **kwargs):
    active_obj = context.active_object
    if not active_obj or active_obj.type not in {'MESH', 'CURVE', 'SURFACE'}:
        operator.report({'ERROR'}, "请先选择一个可应用材质的物体。")
        return
    try:
        with bpy.data.libraries.load(file_path, link=False) as (data_from, data_to):
            if asset_name not in data_from.materials:
                operator.report({'ERROR'}, f"在文件 '{os.path.basename(file_path)}' 中未能找到材质 '{asset_name}'。")
                return
    except Exception as e:
        operator.report({'ERROR'}, f"无法加载blend文件库: {e}")
        return

    if not (new_mat := bpy.data.materials.get(asset_name)):
        with bpy.data.libraries.load(file_path, link=False, relative=False) as (data_from, data_to):
            if asset_name in data_from.materials: data_to.materials = [asset_name]
        new_mat = bpy.data.materials.get(asset_name)

    if not new_mat:
        operator.report({'ERROR'}, f"在文件中未能加载或找到材质 '{asset_name}'。")
        return
    if active_obj.material_slots:
        active_obj.material_slots[active_obj.active_material_index].material = new_mat
    else:
        active_obj.data.materials.append(new_mat)
    operator.report({'INFO'}, f"成功将材质 '{new_mat.name}' 应用到物体。")


def execute_material_node_group_import_action(operator, context, file_path, asset_name, **kwargs):
    area = next(
        (a for a in context.screen.areas if a.type == 'NODE_EDITOR' and a.spaces.active.tree_type == 'ShaderNodeTree'),
        None)
    if not area:
        operator.report({'ERROR'}, "请先打开一个着色器编辑器窗口。")
        return
    if not (active_node_tree := area.spaces.active.node_tree):
        operator.report({'ERROR'}, "当前着色器编辑器中没有活动的节点树。")
        return

    try:
        if asset_name not in bpy.data.node_groups:
            with bpy.data.libraries.load(file_path, link=False) as (data_from, data_to):
                if asset_name in data_from.node_groups:
                    data_to.node_groups = [asset_name]
                else:
                    operator.report({'ERROR'},
                                    f"在文件 '{os.path.basename(file_path)}' 中未找到节点组 '{asset_name}'。"); return
        else:
            operator.report({'INFO'}, f"节点组 '{asset_name}' 已存在，直接使用。")
    except Exception as e:
        operator.report({'ERROR'}, f"从文件加载节点组失败: {e}");
        return

    imported_node_group = bpy.data.node_groups.get(asset_name)
    if not (imported_node_group and imported_node_group.type == 'SHADER'):
        operator.report({'ERROR'}, "加载的节点组不是一个有效的着色器节点组。")
        return

    new_node = active_node_tree.nodes.new(type='ShaderNodeGroup')
    new_node.node_tree, new_node.name, new_node.label = imported_node_group, asset_name, asset_name
    new_node.location = area.spaces.active.cursor_location
    operator.report({'INFO'}, f"成功导入材质节点组: {asset_name}")


def execute_geonode_import_action(operator, context, file_path, asset_name, **kwargs):
    node_editor_area = next((a for a in context.screen.areas if
                             a.type == 'NODE_EDITOR' and a.spaces.active.tree_type == 'GeometryNodeTree'), None)
    if not node_editor_area:
        operator.report({'ERROR'}, "操作失败，请确保屏幕上有一个可见的几何节点编辑器窗口。")
        return
    if not (active_node_tree := node_editor_area.spaces.active.node_tree):
        operator.report({'ERROR'}, "当前几何节点编辑器中没有活动的节点树。")
        return

    try:
        if asset_name not in bpy.data.node_groups:
            with bpy.data.libraries.load(file_path, link=False) as (data_from, data_to):
                if asset_name in data_from.node_groups:
                    data_to.node_groups = [asset_name]
                else:
                    operator.report({'ERROR'},
                                    f"在文件 '{os.path.basename(file_path)}' 中未找到节点组 '{asset_name}'。"); return
        else:
            operator.report({'INFO'}, f"节点组 '{asset_name}' 已存在，直接使用。")
    except Exception as e:
        operator.report({'ERROR'}, f"从文件加载节点组失败: {e}");
        return

    imported_node_group = bpy.data.node_groups.get(asset_name)
    if not imported_node_group:
        operator.report({'ERROR'}, "节点组已加载但无法在数据中找到，可能存在名称冲突。")
        return

    new_node = active_node_tree.nodes.new(type='GeometryNodeGroup')
    new_node.node_tree, new_node.name, new_node.label = imported_node_group, asset_name, asset_name
    new_node.location = node_editor_area.spaces.active.cursor_location
    operator.report({'INFO'}, f"成功导入节点组: {asset_name}")


def execute_generic_node_group_import_action(operator, context, file_path, asset_name, **kwargs):
    try:
        if asset_name not in bpy.data.node_groups:
            with bpy.data.libraries.load(file_path, link=False) as (data_from, data_to):
                if asset_name in data_from.node_groups:
                    data_to.node_groups = [asset_name]
                else:
                    operator.report({'ERROR'},
                                    f"在文件 '{os.path.basename(file_path)}' 中未找到节点组 '{asset_name}'。"); return
    except Exception as e:
        operator.report({'ERROR'}, f"从文件加载节点组失败: {e}");
        return

    imported_node_group = bpy.data.node_groups.get(asset_name)
    if not imported_node_group:
        operator.report({'ERROR'}, "加载节点组失败，可能存在名称冲突。");
        return

    if imported_node_group.type == 'SHADER':
        area = next((a for a in context.screen.areas if
                     a.type == 'NODE_EDITOR' and a.spaces.active.tree_type == 'ShaderNodeTree'), None)
        if not area: operator.report({'ERROR'},
                                     "这是一个材质节点组，请先打开一个着色器编辑器。"); bpy.data.node_groups.remove(
            imported_node_group); return
        new_node = area.spaces.active.node_tree.nodes.new(type='ShaderNodeGroup')
        new_node.location = area.spaces.active.cursor_location
        operator.report({'INFO'}, f"成功导入材质节点组: {asset_name}")
    elif imported_node_group.type == 'GEOMETRY':
        area = next((a for a in context.screen.areas if
                     a.type == 'NODE_EDITOR' and a.spaces.active.tree_type == 'GeometryNodeTree'), None)
        if not area: operator.report({'ERROR'},
                                     "这是一个几何节点组，请先打开一个几何节点编辑器。"); bpy.data.node_groups.remove(
            imported_node_group); return
        new_node = area.spaces.active.node_tree.nodes.new(type='GeometryNodeGroup')
        new_node.location = area.spaces.active.cursor_location
        operator.report({'INFO'}, f"成功导入几何节点组: {asset_name}")
    else:
        operator.report({'WARNING'}, f"不支持导入 '{imported_node_group.type}' 类型的节点组。");
        bpy.data.node_groups.remove(imported_node_group);
        return

    new_node.node_tree, new_node.name, new_node.label = imported_node_group, asset_name, asset_name


# --- 模型、物体相关动作 ---

def import_and_place_model_asset(operator, context, file_path, name_hint, loc, rot=None, scl=None):
    rot, scl = rot or Euler((0, 0, 0), 'XYZ'), scl or Vector((1, 1, 1))
    asset_type, asset_to_load = None, None
    try:
        with bpy.data.libraries.load(file_path, link=False) as (data_from, data_to):
            if name_hint in data_from.collections:
                asset_type, asset_to_load, data_to.collections = 'COLLECTION', name_hint, [name_hint]
            elif name_hint in data_from.objects:
                asset_type, asset_to_load, data_to.objects = 'OBJECT', name_hint, [name_hint]
            elif data_from.collections:
                asset_type, asset_to_load, data_to.collections = 'COLLECTION', data_from.collections[0], [
                    data_from.collections[0]]
            elif data_from.objects:
                asset_type, asset_to_load, data_to.objects = 'OBJECT', data_from.objects[0], [data_from.objects[0]]
    except Exception as e:
        operator.report({'ERROR'}, f"无法加载blend文件库: {e}");
        return None

    if not asset_type:
        operator.report({'ERROR'}, f"在源文件 '{os.path.basename(file_path)}' 中找不到名为 '{name_hint}' 的资产。");
        return None

    new_obj = None
    if asset_type == 'COLLECTION':
        if collection := bpy.data.collections.get(asset_to_load):
            bpy.ops.object.collection_instance_add(collection=collection.name, align='WORLD', location=loc,
                                                   rotation=rot, scale=scl)
            new_obj = context.active_object
    elif asset_type == 'OBJECT':
        if obj_data := bpy.data.objects.get(asset_to_load):
            new_obj = obj_data.copy()
            context.collection.objects.link(new_obj)
            new_obj.location, new_obj.rotation_euler, new_obj.scale = loc, rot, scl
    return new_obj



def execute_model_import(operator, context, file_path, asset_name, **kwargs):
    new_obj = import_and_place_model_asset(operator, context, file_path, asset_name,
                                           context.scene.cursor.location.copy())
    if new_obj:
        operator.report({'INFO'}, f"成功导入模型: {new_obj.name}")
        bpy.ops.object.select_all(action='DESELECT')
        new_obj.select_set(True)
        context.view_layer.objects.active = new_obj


# 在 actions.py 文件中

def execute_model_import_editable(operator, context, file_path, asset_name, **kwargs):
    """
    【最终版】直接追加集合，并完整保留其在场景中的层级结构。
    """
    try:
        # 步骤 1: 使用 link=False 直接追加集合数据到当前文件
        with bpy.data.libraries.load(file_path, link=False, relative=False) as (data_from, data_to):
            if asset_name in data_from.collections:
                data_to.collections = [asset_name]
            # 如果找不到同名集合，就尝试追加文件中的第一个集合
            elif data_from.collections:
                original_asset_name = asset_name
                asset_name = data_from.collections[0]
                data_to.collections = [asset_name]
                print(f"警告：找不到集合'{original_asset_name}'，已导入文件中的第一个集合'{asset_name}'。")
            else:
                operator.report({'ERROR'}, f"在资产文件 '{os.path.basename(file_path)}' 中找不到任何集合。")
                return
    except Exception as e:
        operator.report({'ERROR'}, f"追加集合时出错: {e}");
        return

    # 步骤 2: 在 bpy.data.collections 中找到刚刚追加进来的集合
    new_collection = bpy.data.collections.get(asset_name)
    if not new_collection:
        operator.report({'ERROR'}, f"追加后找不到集合 '{asset_name}'，可能存在命名冲突。");
        return

    if not new_collection.all_objects:
        operator.report({'WARNING'}, f"集合 '{asset_name}' 为空，未导入任何物体。");
        return

    # --- vvvvvv 【核心修改】 vvvvvv ---
    # 步骤 3: 将整个集合链接到场景的顶层集合中，而不是链接单个物体
    # 这会完整地保留资产原有的内部结构
    context.scene.collection.children.link(new_collection)
    # --- ^^^^^^ 修改结束 ^^^^^^ ---

    # 步骤 4: 计算所有顶层父级的中心点，并移动到3D游标位置
    top_level_parents = []
    for obj in new_collection.all_objects:
        # 如果一个物体没有父级，或者其父级不属于这个新集合，那么它就是顶层父级
        if obj.parent is None or obj.parent not in new_collection.all_objects:
            top_level_parents.append(obj)

    # 如果一个都没有父级（例如只有一个物体），那么集合中所有物体都是顶层
    if not top_level_parents and new_collection.all_objects:
        top_level_parents = list(new_collection.all_objects)

    if top_level_parents:
        center = Vector()
        for obj in top_level_parents:
            center += obj.matrix_world.translation
        center /= len(top_level_parents)

        offset = context.scene.cursor.location - center
        for obj in top_level_parents:
            obj.location += offset

    # 步骤 5: 将所有新物体设为选中和激活状态
    bpy.ops.object.select_all(action='DESELECT')
    for obj in new_collection.all_objects:
        obj.select_set(True)
    if new_collection.all_objects:
        # 激活顶层父级中的第一个，如果没有顶层父级，就激活集合中的第一个物体
        context.view_layer.objects.active = top_level_parents[0] if top_level_parents else \
        list(new_collection.all_objects)[0]

    operator.report({'INFO'}, f"成功追加可编辑集合: {asset_name}")


def execute_model_import_fbx(operator, context, file_path, asset_name, **kwargs):
    """
    使用Blender内置工具导入FBX文件，并根据FBX的LOD等级自动匹配和应用PBR材质。
    """
    if not os.path.exists(file_path):
        operator.report({'ERROR'}, f"FBX 文件不存在: {file_path}")
        return

    try:
        # --- 步骤 1: 从FBX文件名中提取LOD信息 ---
        desired_lod_str = None
        lod_pattern = re.compile(r'lod(\d+)', re.IGNORECASE)
        match = lod_pattern.search(os.path.basename(file_path))
        if match:
            # 将LOD信息统一为小写字符串，例如 "lod6"
            desired_lod_str = f"lod{match.group(1)}".lower()
            print(f"--- [诊断] 检测到期望的LOD: {desired_lod_str}")

        # --- 步骤 2: 创建PBR材质 (如果贴图存在) ---
        folder_path = os.path.dirname(file_path)
        texture_files = [os.path.join(folder_path, f) for f in os.listdir(folder_path)
                         if f.lower().endswith(('.png', '.jpg', '.jpeg', '.exr', '.tif'))]

        new_mat = None
        if texture_files:
            print(f"--- [诊断] 正在为FBX资产 '{asset_name}' 创建LOD匹配的材质...")
            new_mat = bpy.data.materials.new(name=f"{asset_name}_{desired_lod_str}" if desired_lod_str else asset_name)
            # 【关键】将LOD信息传递给材质创建函数
            _create_pbr_material_from_textures(new_mat, texture_files, desired_lod_str)
        else:
            print(f"--- [诊断] FBX资产 '{asset_name}' 文件夹中未找到PBR贴图。")

        # --- 步骤 3: 导入FBX模型 ---
        objects_before_import = set(context.scene.objects)
        bpy.ops.import_scene.fbx(filepath=file_path)
        new_objects = list(set(context.scene.objects) - objects_before_import)

        if not new_objects:
            if new_mat:
                bpy.data.materials.remove(new_mat)
            operator.report({'WARNING'}, f"导入FBX资产'{asset_name}'后未发现新物体。")
            return

        # --- 步骤 4: 将创建的材质赋予新导入的物体 ---
        if new_mat:
            for obj in new_objects:
                if obj.type == 'MESH':
                    obj.data.materials.clear()
                    obj.data.materials.append(new_mat)

        # --- 步骤 5: 移动并选中新物体 ---
        # (这部分逻辑不变)
        top_level_parents = [obj for obj in new_objects if obj.parent is None or obj.parent not in new_objects]
        if not top_level_parents:
            top_level_parents = new_objects

        if top_level_parents:
            center = Vector()
            for obj in top_level_parents:
                center += obj.matrix_world.translation
            center /= len(top_level_parents)

            offset = context.scene.cursor.location - center
            for obj in top_level_parents:
                obj.location += offset

        bpy.ops.object.select_all(action='DESELECT')
        for obj in new_objects:
            obj.select_set(True)
        if new_objects:
            context.view_layer.objects.active = new_objects[0]

        report_message = f"成功导入FBX资产: {asset_name}"
        if new_mat:
            report_message += f"，并自动应用了 {desired_lod_str if desired_lod_str else '默认'} PBR材质。"
        operator.report({'INFO'}, report_message)

    except Exception as e:
        operator.report({'ERROR'}, f"导入FBX并处理材质时出错: {e}")




def execute_model_replace(operator, context, file_path, asset_name, **kwargs):
    selected_objs = list(context.selected_objects)
    if not selected_objs:
        operator.report({'ERROR'}, "请选择一个模型进行替换。");
        return
    obj_to_get_transform_from = context.active_object or selected_objs[0]
    loc, rot, scl = obj_to_get_transform_from.location.copy(), obj_to_get_transform_from.rotation_euler.copy(), obj_to_get_transform_from.scale.copy()
    for obj in selected_objs: bpy.data.objects.remove(obj, do_unlink=True)
    new_obj = import_and_place_model_asset(operator, context, file_path, asset_name, loc, rot, scl)
    if new_obj:
        operator.report({'INFO'}, "成功替换模型")
        bpy.ops.object.select_all(action='DESELECT')
        new_obj.select_set(True)
        context.view_layer.objects.active = new_obj


def execute_gn_action(operator, context, file_path, asset_name, **kwargs):
    active_obj = context.active_object
    if not active_obj:
        operator.report({'ERROR'}, "请先在场景中选择一个要赋予几何节点的物体。");
        return
    if active_obj.type not in {'MESH', 'CURVE', 'SURFACE', 'POINTCLOUD', 'VOLUME'}:
        operator.report({'ERROR'}, f"选中的物体 '{active_obj.name}' 不支持几何节点修改器。");
        return

    if asset_name not in bpy.data.node_groups:
        try:
            with bpy.data.libraries.load(file_path, link=False, relative=False) as (data_from, data_to):
                if asset_name in data_from.node_groups:
                    data_to.node_groups = [asset_name]
                else:
                    operator.report({'ERROR'},
                                    f"在文件 '{os.path.basename(file_path)}' 中找不到名为 '{asset_name}' 的节点组。"); return
        except Exception as e:
            operator.report({'ERROR'}, f"从库加载几何节点失败: {e}");
            return

    if not (node_group := bpy.data.node_groups.get(asset_name)):
        operator.report({'ERROR'}, f"加载节点组 '{asset_name}' 失败。");
        return

    try:
        modifier = active_obj.modifiers.new(name=asset_name, type='NODES')
        modifier.node_group = node_group
        operator.report({'INFO'}, f"成功将 '{asset_name}' 赋予物体 '{active_obj.name}'。")
    except TypeError:
        operator.report({'WARNING'}, f"'{asset_name}' 不是一个有效的几何节点树。")
        bpy.data.node_groups.remove(node_group)


# --- HDRI、图片等其他资产的动作 ---

def execute_hdri_action(operator, context, file_path, asset_name, **kwargs):
    if file_path.lower().endswith(('.hdr', '.exr')):
        world = context.scene.world or bpy.data.worlds.new("Environment")
        context.scene.world = world
        world.use_nodes = True
        nodes, links = world.node_tree.nodes, world.node_tree.links
        bg_node = nodes.get('Background') or next((n for n in nodes if n.type == 'ShaderNodeBackground'), None)
        if not bg_node:
            nodes.clear()
            bg_node = nodes.new(type='ShaderNodeBackground')
            output_node = nodes.new(type='ShaderNodeOutputWorld')
            output_node.location, bg_node.location = (200, 0), (0, 0)
            links.new(bg_node.outputs['Background'], output_node.inputs['Surface'])

        env_node = next(
            (l.from_node for l in bg_node.inputs['Color'].links if l.from_node.type == 'ShaderNodeTexEnvironment'),
            None)
        if not env_node:
            env_node = nodes.new(type='ShaderNodeTexEnvironment')
            env_node.location = (-200, 0)

        try:
            env_node.image = bpy.data.images.load(file_path, check_existing=True)
        except Exception as e:
            operator.report({'ERROR'}, f"加载HDRI失败: {e}"); return

        if not bg_node.inputs['Color'].is_linked or bg_node.inputs['Color'].links[0].from_node != env_node:
            links.new(env_node.outputs['Color'], bg_node.inputs['Color'])
        operator.report({'INFO'}, f"成功应用HDRI: {os.path.basename(file_path)}")
    elif file_path.lower().endswith('.blend'):
        with bpy.data.libraries.load(file_path, link=False) as (data_from, data_to):
            if asset_name in data_from.worlds: data_to.worlds = [asset_name]
        if new_world := bpy.data.worlds.get(asset_name):
            context.scene.world = new_world
            operator.report({'INFO'}, f"成功应用World: {asset_name}")
        else:
            operator.report({'ERROR'}, f"在 {os.path.basename(file_path)} 中加载World '{asset_name}' 失败")


def execute_image_texture_action(operator, context, file_path, **kwargs):
    active_obj = context.active_object
    if not active_obj:
        operator.report({'ERROR'}, "请先选择一个物体或一盏灯。");
        return

    node_tree, target_node_input, origin_loc = None, None, Vector((0.0, 0.0))
    if hasattr(active_obj, 'material_slots') and active_obj.material_slots and (mat := active_obj.active_material):
        if not mat.use_nodes: mat.use_nodes = True
        node_tree = mat.node_tree
        if bsdf_node := next((n for n in node_tree.nodes if n.type == 'ShaderNodeBsdfPrincipled'), None):
            target_node_input, origin_loc = bsdf_node.inputs['Base Color'], bsdf_node.location
    elif active_obj.type == 'LIGHT' and (light_data := active_obj.data).type in {'POINT', 'SPOT', 'AREA'}:
        if not light_data.use_nodes: light_data.use_nodes = True
        node_tree = light_data.node_tree
        if emission_node := next((n for n in node_tree.nodes if n.type == 'ShaderNodeEmission'), None):
            target_node_input, origin_loc = emission_node.inputs['Color'], emission_node.location
    else:
        operator.report({'ERROR'}, f"不支持为 '{active_obj.type}' 类型的物体添加纹理。");
        return

    if not node_tree:
        operator.report({'ERROR'}, "无法获取有效的节点树。");
        return

    try:
        tex_image_node = node_tree.nodes.new(type='ShaderNodeTexImage')
        loaded_image = bpy.data.images.load(file_path, check_existing=True)
        tex_image_node.image = loaded_image
        tex_image_node.location = origin_loc.x - 300, origin_loc.y
        if target_node_input: node_tree.links.new(tex_image_node.outputs['Color'], target_node_input)

        # 【修改】为视频文件优化处理，补充“循环”功能
        if loaded_image.source == 'MOVIE':
            tex_image_node.image_user.frame_duration = loaded_image.frame_duration
            tex_image_node.image_user.use_auto_refresh = True
            tex_image_node.image_user.use_cyclic = True  # <-- 新增循环
            print(f"--- [诊断] 导入视频 '{loaded_image.name}'，并已开启自动刷新和循环。")

        operator.report({'INFO'}, f"成功将图片/视频纹理节点添加到 '{active_obj.name}'")
    except Exception as e:
        operator.report({'ERROR'}, f"创建或连接节点时出错: {e}")


def execute_image_plane_action(operator, context, file_path, **kwargs):
    try:
        image = bpy.data.images.load(filepath=file_path, check_existing=True)
    except Exception as e:
        operator.report({'ERROR'}, f"加载图片/视频文件失败: {e}");
        return

    w, h = image.size
    bpy.ops.object.select_all(action='DESELECT')
    bpy.ops.mesh.primitive_plane_add(size=1, enter_editmode=False, align='WORLD',
                                     location=context.scene.cursor.location)
    plane_obj = context.active_object
    plane_obj.scale.x, plane_obj.scale.y = (w / h if h != 0 else 1.0), 1
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    mat = bpy.data.materials.new(name=os.path.splitext(os.path.basename(file_path))[0])
    mat.use_nodes = True
    plane_obj.data.materials.append(mat)

    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()

    node_output = nodes.new(type='ShaderNodeOutputMaterial');
    node_output.location = (400, 0)
    node_bsdf = nodes.new(type='ShaderNodeBsdfPrincipled');
    node_bsdf.location = (100, 0)
    node_tex_image = nodes.new(type='ShaderNodeTexImage');
    node_tex_image.image = image;
    node_tex_image.location = (-250, 0)
    node_mapping = nodes.new(type='ShaderNodeMapping');
    node_mapping.location = (-500, 0)
    node_tex_coord = nodes.new(type='ShaderNodeTexCoord');
    node_tex_coord.location = (-700, 0)

    # 【修改】为视频平面添加循环和自动刷新
    if image.source == 'MOVIE':
        node_tex_image.image_user.frame_duration = image.frame_duration
        node_tex_image.image_user.use_auto_refresh = True
        node_tex_image.image_user.use_cyclic = True # <-- 新增循环
        print(f"--- [诊断] 为视频平面 '{image.name}' 开启了循环和自动刷新。")

    links.new(node_tex_image.outputs['Color'], node_bsdf.inputs['Base Color'])
    links.new(node_tex_image.outputs['Alpha'], node_bsdf.inputs['Alpha'])
    links.new(node_tex_coord.outputs['UV'], node_mapping.inputs['Vector'])
    links.new(node_mapping.outputs['Vector'], node_tex_image.inputs['Vector'])
    links.new(node_bsdf.outputs['BSDF'], node_output.inputs['Surface'])

    operator.report({'INFO'}, f"已作为平面导入图片/视频: {image.name}")


def execute_vdb_import_action(operator, context, file_path, asset_name, **kwargs):
    try:
        vdb_files = json.loads(file_path)
        if not vdb_files: operator.report({'ERROR'}, "VDB文件路径列表为空。"); return

        files_for_import = [{"name": os.path.basename(p)} for p in vdb_files]
        directory = os.path.dirname(vdb_files[0])

        bpy.ops.object.volume_import(filepath=os.path.join(directory, files_for_import[0]['name']), directory=directory,
                                     files=files_for_import, align='WORLD', location=context.scene.cursor.location)

        imported_obj = context.active_object
        if not imported_obj: operator.report({'ERROR'}, "VDB导入后未能获取到活动物体。"); return

        if len(vdb_files) > 1 and hasattr(imported_obj.data, 'is_sequence'):
            imported_obj.data.is_sequence = True
            context.scene.frame_end = max(context.scene.frame_end, len(vdb_files))
            operator.report({'INFO'}, f"成功导入VDB序列: {asset_name} ({len(vdb_files)} 帧)")
        else:
            operator.report({'INFO'}, f"成功导入VDB文件: {asset_name}")
    except json.JSONDecodeError:
        operator.report({'ERROR'}, f"解析VDB文件路径时出错: {file_path}")
    except Exception as e:
        operator.report({'ERROR'}, f"导入VDB时出错: {e}")


def execute_abc_import_action(operator, context, file_path, asset_name, **kwargs):
    if not file_path or not os.path.exists(file_path):
        operator.report({'ERROR'}, f"ABC文件路径无效或文件不存在: {file_path}");
        return
    try:
        objects_before_import = set(context.scene.objects)
        bpy.ops.wm.alembic_import(filepath=file_path)
        new_objects = [obj for obj in context.scene.objects if obj not in objects_before_import]
        if not new_objects: operator.report({'WARNING'}, f"导入了ABC文件'{asset_name}'，但似乎没有创建新物体。"); return

        bbox_center, obj_count = Vector(), 0
        for obj in new_objects:
            if obj.type != 'EMPTY' or not obj.children:
                bbox_center += obj.location;
                obj_count += 1
        if obj_count > 0: bbox_center /= obj_count

        translation = context.scene.cursor.location - bbox_center
        for obj in new_objects: obj.location += translation

        bpy.ops.object.select_all(action='DESELECT')
        for obj in new_objects: obj.select_set(True)
        context.view_layer.objects.active = new_objects[0]
        operator.report({'INFO'}, f"成功导入ABC文件: {asset_name}")
    except Exception as e:
        operator.report({'ERROR'}, f"导入ABC文件时出错: {e}")


def execute_script_run(operator, context, file_path, asset_name, **kwargs):
    """读取并执行一个Python或文本文件中的脚本"""
    if not os.path.exists(file_path):
        operator.report({'ERROR'}, f"脚本文件不存在: {file_path}");
        return
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            script_code = f.read()
    except Exception as e:
        operator.report({'ERROR'}, f"读取脚本 '{asset_name}' 时失败: {e}");
        return

    script_globals = {'bpy': bpy, 'context': context}
    try:
        exec(script_code, script_globals)
        operator.report({'INFO'}, f"成功执行脚本: {asset_name}")
    except Exception as e:
        import traceback
        error_message = f"执行脚本 '{asset_name}' 时出错: {e}"
        print("--- 脚本执行错误 ---");
        traceback.print_exc();
        print("--------------------")
        operator.report({'ERROR'}, error_message)