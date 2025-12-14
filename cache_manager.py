# cache_manager.py (最终版 V4.0，统一并修复所有扫描逻辑)
import bpy
import os
import json
import time
import threading

caching_status = {
    "message": "空闲", "progress": 0.0, "running": False, "finished": False, "error": False,
}

# =====================================================================================
#  扫描函数集合 (V5.0: 全新的材质扫描架构)
# =====================================================================================

def _is_asset_folder(path_to_check, asset_type):
    # 这个函数现在主要为非材质类型服务
    if not (path_to_check and os.path.isdir(path_to_check)):
        return False
    try:
        # 为各种类型提供精确的判断
        if asset_type == 'HDRI':
            return any(f.is_file() and f.name.lower().endswith(('.hdr', '.exr')) for f in os.scandir(path_to_check))
        if asset_type == 'VDB':
            return any(f.is_file() and f.name.lower().endswith('.vdb') for f in os.scandir(path_to_check))
        if asset_type == 'ABC':
            return any(f.is_file() and f.name.lower().endswith('.abc') for f in os.scandir(path_to_check))
        if asset_type == '图片':
            return any(f.is_file() and f.name.lower().endswith(('.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff')) for f in os.scandir(path_to_check))
        if asset_type == '脚本':
            return any(f.is_file() and f.name.lower().endswith(('.py', '.txt')) for f in os.scandir(path_to_check))
        if asset_type in ['模型', '几何节点', '综合']:
             return any(f.is_file() and f.name.lower().endswith('.blend') for f in os.scandir(path_to_check))
        # 材质有自己的特殊逻辑，这里返回False，让主循环处理
        if asset_type == '材质':
            return False
        return False
    except OSError:
        return False


# --- 新增：专门扫描 .blend 文件作为节点库 ---
def _scan_node_group_library(blend_file_path):
    assets = []
    try:
        with bpy.data.libraries.load(blend_file_path, link=False) as (data_from, _):
            for ng_name in data_from.node_groups:
                preview_name = ng_name.split('.')[0]
                image_path = next((p for p in [
                    os.path.join(os.path.dirname(blend_file_path), f"{preview_name}.png"),
                    os.path.join(os.path.dirname(blend_file_path), f"{preview_name}.jpg")] if os.path.exists(p)), None)
                assets.append(
                    {'image': image_path, 'blend': blend_file_path, 'internal_name': ng_name, 'display_name': ng_name,
                     'type': '材质', 'sub_type': 'NodeGroup', 'unique_id': f"{blend_file_path}|{ng_name}|NodeGroup"})
    except Exception as e:
        print(f"L资产管理器(缓存): 扫描节点组库 '{blend_file_path}' 失败: {e}")
    return assets


# --- 新增：专门扫描一个文件夹作为材质包（标准或PBR） ---
def _scan_material_package(path):
    assets = []
    blend_files = [f for f in os.scandir(path) if f.is_file() and f.name.lower().endswith('.blend')]

    if blend_files:  # 标准材质包
        main_asset_file = blend_files[0].path
        image_files = [f for f in os.scandir(path) if
                       f.is_file() and f.name.lower().endswith(('.png', '.jpg', '.jpeg'))]
        for image_file in image_files:
            asset_name = os.path.splitext(image_file.name)[0]
            assets.append({'image': image_file.path, 'blend': main_asset_file, 'internal_name': asset_name,
                           'display_name': asset_name, 'type': '材质', 'sub_type': 'Material',
                           'unique_id': f"{main_asset_file}|{asset_name}|Material"})
    else:  # PBR贴图集
        texture_files = [f for f in os.scandir(path) if
                         f.is_file() and f.name.lower().endswith(('.png', '.jpg', '.jpeg', '.exr', '.tif'))]
        if texture_files:
            preview_image_path = next((f.path for f in texture_files if any(
                k in f.name.lower() for k in ['preview', 'render', 'thumb', 'basecolor', 'color', 'diffuse'])),
                                      texture_files[0].path)
            asset_name = os.path.basename(path)
            assets.append(
                {'image': preview_image_path, 'blend': path, 'internal_name': asset_name, 'display_name': asset_name,
                 'type': '材质', 'sub_type': 'PBRTextureSet', 'unique_id': path})
    return assets



def _scan_model_package(path, asset_type):
    assets = []
    main_asset_file = next((f.path for f in os.scandir(path) if f.is_file() and f.name.lower().endswith('.blend')),
                           None)
    if main_asset_file:
        for image_file in [f for f in os.scandir(path) if
                           f.is_file() and f.name.lower().endswith(('.png', '.jpg', '.jpeg'))]:
            asset_name = os.path.splitext(image_file.name)[0]
            assets.append({'image': image_file.path, 'blend': main_asset_file, 'internal_name': asset_name,
                           'display_name': asset_name, 'type': asset_type,
                           'unique_id': f"{main_asset_file}|{asset_name}"})
    return assets


def _scan_material_package(path):
    assets = []
    # 【核心修正】这里的逻辑现在和 ui_browser.py 中的 _scan_material_assets_hybrid 完全一致
    # 检查文件夹内有无 .blend 文件
    blend_files = [f for f in os.scandir(path) if f.is_file() and f.name.lower().endswith('.blend')]

    if blend_files:  # 判定为标准材质包
        main_asset_file = blend_files[0].path
        # 逻辑：为文件夹里的每一张预览图都创建一个资产条目
        image_files = [f for f in os.scandir(path) if
                       f.is_file() and f.name.lower().endswith(('.png', '.jpg', '.jpeg'))]
        for image_file in image_files:
            asset_name = os.path.splitext(image_file.name)[0]
            assets.append({'image': image_file.path, 'blend': main_asset_file, 'internal_name': asset_name,
                           'display_name': asset_name, 'type': '材质', 'sub_type': 'Material',
                           'unique_id': f"{main_asset_file}|{asset_name}|Material"})
    else:  # 没有 .blend 文件，判定为PBR贴图集
        texture_files = [f for f in os.scandir(path) if
                         f.is_file() and f.name.lower().endswith(('.png', '.jpg', '.jpeg', '.exr', '.tif'))]
        if texture_files:
            preview_image_path = next((f.path for f in texture_files if any(
                k in f.name.lower() for k in ['preview', 'render', 'thumb', 'basecolor', 'color', 'diffuse'])),
                                      texture_files[0].path)
            asset_name = os.path.basename(path)
            assets.append(
                {'image': preview_image_path, 'blend': path, 'internal_name': asset_name, 'display_name': asset_name,
                 'type': '材质', 'sub_type': 'PBRTextureSet', 'unique_id': path})
    return assets


def _scan_gn_package(path):
    assets = []
    main_blend_file = next((f.path for f in os.scandir(path) if f.is_file() and f.name.lower().endswith('.blend')),
                           None)
    if main_blend_file:
        with bpy.data.libraries.load(main_blend_file, link=False) as (data_from, _):
            for ng_name in data_from.node_groups:
                image_path = next(
                    (p.path for p in os.scandir(path) if p.is_file() and os.path.splitext(p.name)[0] == ng_name), None)
                if not image_path:
                    image_path = next((p.path for p in os.scandir(path) if
                                       p.is_file() and p.name.lower().endswith(('.png', '.jpg', '.jpeg'))), None)
                assets.append(
                    {'image': image_path, 'blend': main_blend_file, 'internal_name': ng_name, 'display_name': ng_name,
                     'type': '几何节点', 'unique_id': f"{main_blend_file}|{ng_name}"})
    return assets


def _scan_hdri_package(path):
    assets = []
    hdri_files = [f for f in os.scandir(path) if f.is_file() and f.name.lower().endswith(('.hdr', '.exr'))]
    for hdri_file in hdri_files:
        asset_name = os.path.splitext(hdri_file.name)[0]
        image_path = next((p.path for p in os.scandir(path) if
                           p.is_file() and os.path.splitext(p.name)[0] == asset_name and p.name.lower().endswith(
                               ('.png', '.jpg', '.jpeg'))), None)
        assets.append(
            {'image': image_path, 'blend': hdri_file.path, 'internal_name': hdri_file.name, 'display_name': asset_name,
             'type': 'HDRI', 'unique_id': hdri_file.path})
    return assets


def _scan_image_package(path):
    assets = []
    for item in os.scandir(path):
        if item.is_file() and item.name.lower().endswith(('.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff')):
            display_name = os.path.splitext(item.name)[0]
            assets.append(
                {'image': item.path, 'blend': item.path, 'internal_name': item.name, 'display_name': display_name,
                 'type': '图片', 'unique_id': item.path})
    return assets


def _scan_script_package(path):
    assets = []
    for item in os.scandir(path):
        if item.is_file() and item.name.lower().endswith(('.py', '.txt')):
            display_name = os.path.splitext(item.name)[0]
            assets.append({'image': None, 'blend': item.path, 'internal_name': item.name, 'display_name': display_name,
                           'type': '脚本', 'unique_id': item.path})
    return assets


def _scan_vdb_package(path):
    assets = []
    all_vdb_files = sorted([f.path for f in os.scandir(path) if f.is_file() and f.name.lower().endswith('.vdb')])
    if all_vdb_files:
        display_name = os.path.basename(path)
        image_path = next(
            (f.path for f in os.scandir(path) if f.is_file() and f.name.lower().endswith(('.png', '.jpg', '.jpeg'))),
            None)
        assets.append(
            {'image': image_path, 'blend': all_vdb_files, 'internal_name': display_name, 'display_name': display_name,
             'type': 'VDB', 'unique_id': path})
    return assets


def _scan_abc_package(path):
    assets = []
    abc_file = next((f.path for f in os.scandir(path) if f.is_file() and f.name.lower().endswith('.abc')), None)
    if abc_file:
        display_name = os.path.basename(path)
        image_path = next(
            (f.path for f in os.scandir(path) if f.is_file() and f.name.lower().endswith(('.png', '.jpg', '.jpeg'))),
            None)
        assets.append(
            {'image': image_path, 'blend': abc_file, 'internal_name': display_name, 'display_name': display_name,
             'type': 'ABC', 'unique_id': abc_file})
    return assets


def _scan_mixed_package(path):
    assets = []
    main_blend_file = next((f.path for f in os.scandir(path) if f.is_file() and f.name.lower().endswith('.blend')),
                           None)
    if not main_blend_file: return assets
    try:
        with bpy.data.libraries.load(main_blend_file, link=False) as (data_from, _):
            asset_type_map = {"objects": "模型", "materials": "材质", "node_groups": "节点组", "worlds": "HDRI"}
            for asset_key, type_name_in_ui in asset_type_map.items():
                for asset_name in getattr(data_from, asset_key, []):
                    image_path = next(
                        (p.path for p in os.scandir(path) if p.is_file() and os.path.splitext(p.name)[0] == asset_name),
                        None)
                    assets.append({'image': image_path, 'blend': main_blend_file, 'internal_name': asset_name,
                                   'display_name': asset_name, 'type': type_name_in_ui,
                                   'unique_id': f"{main_blend_file}|{asset_name}|{type_name_in_ui}"})
    except Exception as e:
        print(f"L资产管理器(缓存): 扫描综合包 '{path}' 出错: {e}")
    return assets


# --- V5.0: 全新重构的递归扫描函数 ---
def _find_all_assets_in_path_recursively(root_path, asset_type):
    found_assets = []

    if asset_type == '材质':
        processed_paths = set()
        # --- 【核心修改】定义一个要忽略的文件夹名称列表 ---
        ignore_list = ['textures', 'tex', 'maps']
        # --- 修改结束 ---

        for dirpath, dirnames, filenames in os.walk(root_path):
            if dirpath in processed_paths: continue

            for filename in filenames:
                if filename.lower().endswith('.blend'):
                    blend_path = os.path.join(dirpath, filename)
                    found_assets.extend(_scan_node_group_library(blend_path))
                    processed_paths.add(blend_path)

            for dirname in list(dirnames):
                # --- 【核心修改】如果文件夹名字在忽略列表中，则跳过 ---
                if dirname.lower() in ignore_list:
                    dirnames.remove(dirname)  # 从遍历中移除，提高效率
                    continue
                # --- 修改结束 ---

                subdir_path = os.path.join(dirpath, dirname)
                if subdir_path in processed_paths: continue

                has_blend = any(f.is_file() and f.name.lower().endswith('.blend') for f in os.scandir(subdir_path))
                has_textures = any(
                    f.is_file() and f.name.lower().endswith(('.png', '.jpg', '.jpeg')) for f in os.scandir(subdir_path))

                if has_blend or has_textures:
                    found_assets.extend(_scan_material_package(subdir_path))
                    processed_paths.add(subdir_path)
                    dirnames.remove(dirname)
        return found_assets

    # --- 对于其他所有非材质类型，使用旧的、工作正常的扫描逻辑 ---
    scanner_map = {
        "模型": lambda p: _scan_model_package(p, "模型"),  # 假设_scan_model_package已定义
        "几何节点": lambda p: _scan_gn_package(p),  # 假设_scan_gn_package已定义
        "HDRI": _scan_hdri_package,
        "图片": _scan_image_package,
        "VDB": _scan_vdb_package,
        "ABC": _scan_abc_package,
        "脚本": _scan_script_package,
        "综合": _scan_mixed_package
    }
    scanner_func = scanner_map.get(asset_type)
    if not scanner_func: return found_assets

    for dirpath, dirnames, _ in os.walk(root_path):
        try:
            if _is_asset_folder(dirpath, asset_type):
                found_assets.extend(scanner_func(dirpath))
                dirnames.clear()
        except Exception as e:
            print(f"L资产管理器(缓存): 递归扫描 '{dirpath}' 出错: {e}")

    return found_assets


# =====================================================================================
#  主线程与Blender交互代码 (保持不变)
# =====================================================================================
def run_caching_in_thread():
    global caching_status
    try:
        def progress_callback(message, progress=-1.0, is_finished=False, is_error=False):
            caching_status.update(
                {"message": message, "running": not (is_finished or is_error), "finished": is_finished,
                 "error": is_error})
            if progress >= 0: caching_status["progress"] = progress

        progress_callback("正在准备...", 0.0)
        prefs = bpy.context.preferences.addons[__package__].preferences
        asset_libs = [{'name': p.name, 'path': p.path} for p in prefs.asset_paths if p.path and os.path.isdir(p.path)]
        if not asset_libs:
            progress_callback("错误: 没有设置有效的资产库路径。", is_error=True)
            return

        type_folder_map = {"模型": "models", "材质": "materials", "几何节点": "GeometryNodes", "HDRI": "hdri",
                           "图片": "images", "VDB": "vdb", "ABC": "abc", "脚本": "scripts", "综合": "mixed"}
        full_cache = {}
        total_libs = len(asset_libs)

        for i, lib in enumerate(asset_libs):
            lib_name, lib_path = lib['name'], lib['path']
            full_cache[lib_name] = {}

            for type_name, type_folder in type_folder_map.items():
                root_scan_path = os.path.join(lib_path, type_folder)
                progress = (i / total_libs) * 100
                progress_callback(f"扫描中: {lib_name} > {type_name}...", progress)

                if not os.path.isdir(root_scan_path): continue

                assets_found = _find_all_assets_in_path_recursively(root_scan_path, type_name)

                if assets_found:
                    full_cache[lib_name][type_name] = assets_found

        progress_callback("正在写入缓存文件...", 99.0)
        addon_dir = os.path.dirname(__file__)
        cache_file = os.path.join(addon_dir, "full_asset_cache.json")
        try:
            with open(cache_file, 'w', encoding='utf-8') as f:
                json.dump(full_cache, f, ensure_ascii=False)
            metadata = {'last_updated': time.time(), 'total_assets': sum(
                len(assets) for lib_data in full_cache.values() for assets in lib_data.values())}
            meta_file = os.path.join(addon_dir, "full_asset_cache_metadata.json")
            with open(meta_file, 'w', encoding='utf-8') as f:
                json.dump(metadata, f, ensure_ascii=False)
        except Exception as e:
            progress_callback(f"错误: 写入缓存文件失败: {e}", is_error=True)
            return

        progress_callback("缓存成功创建！", 100.0, is_finished=True)

    except Exception as e:
        import traceback
        caching_status.update(
            {"message": f"缓存线程启动失败: {e}\n{traceback.format_exc()}", "error": True, "running": False})


class ASSET_OT_create_full_cache(bpy.types.Operator):
    bl_idname = "asset_browser.create_full_cache"
    bl_label = "创建/更新资产缓存"
    _timer = None

    def modal(self, context, event):
        global caching_status
        if event.type == 'TIMER':
            prefs = context.preferences.addons[__package__].preferences
            prefs.caching_status_message = caching_status["message"]
            prefs.caching_progress = caching_status["progress"]
            if not caching_status["running"]:
                if caching_status["finished"]:
                    self.report({'INFO'}, "资产缓存成功创建/更新！")
                elif caching_status["error"]:
                    self.report({'ERROR'}, f"创建缓存时出错: {caching_status['message']}")
                self.finish(context)
                return {'FINISHED'}
        return {'PASS_THROUGH'}

    def invoke(self, context, event):
        global caching_thread, caching_status
        if caching_status["running"]:
            self.report({'WARNING'}, "缓存创建已在进行中。")
            return {'CANCELLED'}
        caching_status = {"message": "正在初始化...", "progress": 0.0, "running": True, "finished": False,
                          "error": False}
        caching_thread = threading.Thread(target=run_caching_in_thread)
        caching_thread.daemon = True
        caching_thread.start()
        wm = context.window_manager
        self._timer = wm.event_timer_add(0.5, window=context.window)
        wm.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def finish(self, context):
        if self._timer:
            context.window_manager.event_timer_remove(self._timer)
            self._timer = None


def draw_caching_panel(self, context):
    layout = self.layout
    box = layout.box()
    box.label(text="资产快速加载缓存管理", icon='FILE_CACHE')
    addon_dir = os.path.dirname(__file__)
    meta_file = os.path.join(addon_dir, "full_asset_cache_metadata.json")
    if os.path.exists(meta_file):
        try:
            with open(meta_file, "r") as f:
                metadata = json.load(f)
            last_updated = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(metadata.get('last_updated')))
            count = metadata.get('total_assets', '未知')
            box.label(text=f"缓存状态: 已创建 (共 {count} 项资产)")
            box.label(text=f"上次更新: {last_updated}")
        except Exception:
            box.label(text="缓存状态: 缓存文件不完整或已损坏。")
    else:
        box.label(text="缓存状态: 尚未创建。")
    row = box.row(align=True)
    if caching_status["running"]:
        row.enabled = False
        row.operator("asset_browser.create_full_cache", text="正在处理...", icon='INFO')
    else:
        row.operator("asset_browser.create_full_cache", text="创建/更新全部缓存", icon='FILE_REFRESH')
    if caching_status["running"]:
        row = box.row()
        row.prop(self, "caching_progress", text="进度", slider=True)
        box.label(text=self.caching_status_message)


classes_to_register = (ASSET_OT_create_full_cache,)


def register():
    for cls in classes_to_register:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes_to_register):
        bpy.utils.unregister_class(cls)