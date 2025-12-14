# __init__.py

import bpy
import os
import sys
import shutil
import glob
import json
import time
import importlib.util
import subprocess

# 导入新的和现有的子模块
from . import upscaler, super_texture, organizer, creator, cache, ai_tooling, cache_manager
from .actions import dispatch_action

# 插件信息
bl_info = {
    "name": "L资产管理器",
    "author": "B站id：快绘",
    "version": (4, 6, 3),
    "blender": (4, 0, 0),
    "location": "3D View > Top Main Menu > 资产管理器",
    "description": "带有批量管理、标签系统、右键菜单、收藏夹、惰性加载和多线程缓存的专业资产管理器。",
    "category": "L",
}

# --- 全局变量与依赖检查 ---
pyside_app = None
print("--- [L资产管理器 诊断] 正在检查 PySide6 依赖 ---")
try:
    from PySide6 import QtWidgets, QtCore, QtGui

    PYSIDE_INSTALLED = True
    print("    - 诊断结果: PySide6 导入成功！")
except ImportError as e:
    PYSIDE_INSTALLED = False
    print(f"    - 诊断结果: PySide6 导入失败！错误信息: {e}")

addon_keymaps = []
ai_search_cache = {}  # AI搜索缓存需要保留在主模块，因为它被UI和AI工具共享


# --- Blender 类定义 ---

class ASSET_PathItem(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="资产库名称", description="为资产库设置一个友好的名称")
    path: bpy.props.StringProperty(name="路径", description="资产库根目录的路径", subtype='DIR_PATH')


def is_library_installed(library_name):
    """一个更可靠的检查库是否安装的辅助函数"""
    return importlib.util.find_spec(library_name) is not None


class ASSET_preferences(bpy.types.AddonPreferences):
    bl_idname = __name__
    asset_paths: bpy.props.CollectionProperty(type=ASSET_PathItem)
    thumbnail_size: bpy.props.IntProperty(name="初始缩略图大小 (px)", default=150, min=50, max=500)
    window_width: bpy.props.IntProperty(name="初始宽度 (px)", default=1200, min=600)
    window_height: bpy.props.IntProperty(name="初始高度 (px)", default=800, min=400)
    lazy_load_batch_size: bpy.props.IntProperty(name="惰性加载数量",
                                                description="每次滚动时加载的资产数量。数值越小响应越快，但需要更频繁加载。",
                                                default=50, min=10, max=200)
    show_organizer_panel: bpy.props.BoolProperty(
        name="在N面板显示“新资产整理工具”",
        description="控制是否在3D视图的N面板中显示资产整理工具的选项卡",
        default=True,
    )
    show_creator_panel: bpy.props.BoolProperty(
        name="在N面板显示“资产创建工具”",
        description="控制是否在3D视图的N面板中显示资产创建工具",
        default=True,
    )
    organizer_panel_collapsed: bpy.props.BoolProperty(name="折叠整理工具", default=False)
    creator_panel_collapsed: bpy.props.BoolProperty(name="折叠创建工具", default=False)
    upscaler_panel_collapsed: bpy.props.BoolProperty(name="折叠AI放大工具", default=False)
    super_texture_panel_collapsed: bpy.props.BoolProperty(name="折叠Super Texture工具", default=False)

    # Upscaler 设置
    upscaler_output_path: bpy.props.StringProperty(
        name="输出路径", description="设置放大后图像的保存路径",
        default=r"C:\tmp", subtype='DIR_PATH'
    )
    upscaler_scale: bpy.props.EnumProperty(
        items=[('2', '2x', ''), ('3', '3x', ''), ('4', '4x', '')], name="放大倍数", default='4'
    )
    upscaler_replace_image: bpy.props.BoolProperty(
        name="替换节点中的图像", description="完成后，用放大版本替换材质节点中的原始图像", default=True
    )
    upscaler_gpu: bpy.props.EnumProperty(
        items=[('Auto', '自动', ''), ('0', '设备 0', ''), ('1', '设备 1', ''), ('2', '设备 2', '')],
        name="GPU设备", description="如果不确定，请保留“自动”", default='Auto'
    )
    upscaler_model: bpy.props.EnumProperty(
        name="AI模型", description="选择用于放大的AI模型", items=upscaler.get_models
    )
    # AI 索引状态
    indexing_status_message: bpy.props.StringProperty(default="就绪")
    indexing_progress: bpy.props.FloatProperty(default=0.0, min=0.0, max=100.0, subtype='PERCENTAGE')
    # 【新增】资产缓存状态
    caching_status_message: bpy.props.StringProperty(default="就绪")
    caching_progress: bpy.props.FloatProperty(default=0.0, min=0.0, max=100.0, subtype='PERCENTAGE')

    def draw(self, context):
        layout = self.layout

        box = layout.box()
        box.label(text="依赖库管理 (离线安装)", icon='PLUGIN')
        dependencies = {
            "PySide6": {"package": "pyside6", "import": "PySide6"}, "Pillow": {"package": "pillow", "import": "PIL"},
            "Numpy": {"package": "numpy", "import": "numpy"}, "PyTorch": {"package": "torch", "import": "torch"},
            "Transformers": {"package": "transformers", "import": "transformers"},
            "Scikit-learn": {"package": "scikit_learn", "import": "sklearn"},
            "Protobuf": {"package": "protobuf", "import": "google.protobuf"}
        }
        all_installed = True
        for display_name, info in dependencies.items():
            row = box.row(align=True)
            row.label(text=f"- {display_name}:")
            import_name = info.get("import")
            if is_library_installed(import_name.split('.')[0] if import_name else None):
                row.label(text="已安装", icon='CHECKMARK')
            else:
                all_installed = False
                op = row.operator("asset_browser.install_dependency", text=f"从本地安装 {display_name}")
                op.library_name, op.package_name = display_name, info["package"]
        if not all_installed:
            box.label(text="请逐一安装所有未安装的依赖库，然后重启Blender。", icon='ERROR')
        else:
            box.label(text="所有依赖库均已就绪！", icon='HEART')

        layout.separator()
        layout.label(text="资产库列表:")
        required_folders = ["models", "materials", "hdri", "GeometryNodes"]
        for i, item in enumerate(self.asset_paths):
            box = layout.box()
            row = box.row()
            row.prop(item, "name", text="名称")
            row.prop(item, "path", text="路径")
            op = row.operator("asset_browser.remove_path", text="", icon='X')
            op.path_index = i
            if item.path and os.path.isdir(item.path):
                if not any(os.path.isdir(os.path.join(item.path, f)) for f in required_folders):
                    op = box.operator("asset_browser.create_subfolders", text="补齐资产库文件夹", icon='FILE_FOLDER')
                    op.path_index = i
        row = layout.row(align=True)
        row.operator("asset_browser.add_path", text="添加资产库", icon='ADD')
        row.operator("l_asset_manager.refresh_cache", text="应用并刷新库", icon='FILE_REFRESH')

        layout.separator()
        layout.label(text="显示设置:")

        layout.prop(self, "thumbnail_size")
        row = layout.row()
        row.prop(self, "window_width")
        row.prop(self, "window_height")
        layout.separator()

        box = layout.box()
        box.label(text="快捷键设置", icon='KEYINGSET')
        if PYSIDE_INSTALLED:
            kmi = next((item for km in context.window_manager.keyconfigs.addon.keymaps for item in km.keymap_items if
                        item.idname == 'pyside.show_asset_browser'), None)
            col = box.column()
            col.label(text="呼出资产管理器:")
            if kmi:
                key_str = " + ".join(p for p in ["Ctrl" if kmi.ctrl else None, "Alt" if kmi.alt else None,
                                                 "Shift" if kmi.shift else None, "OsKey" if kmi.oskey else None,
                                                 kmi.type] if p)
                op = col.operator("l_asset_manager.change_shortcut", text=key_str, emboss=True)
                op.operator_idname = 'pyside.show_asset_browser'
            else:
                col.label(text="快捷键未设置或窗口模块未加载。")
        else:
            box.label(text="请先安装并启用 PySide6 依赖以设置快捷键。")

        layout.separator()
        layout.label(text="N面板工具:")
        row = layout.row()
        row.prop(self, "show_organizer_panel")
        row.prop(self, "show_creator_panel")

        layout.separator()
        layout.label(text="性能设置:")
        layout.prop(self, "lazy_load_batch_size")

        layout.separator()
        # AI 索引管理的UI现在由 ai_tooling 模块负责绘制
        ai_tooling.draw_ai_indexing_panel(self, context)

        cache_manager.draw_caching_panel(self, context)

class ASSET_OT_refresh_cache(bpy.types.Operator):
    bl_idname = "l_asset_manager.refresh_cache"
    bl_label = "刷新资产库缓存"

    def execute(self, context):
        cache.update_libraries_cache()
        self.report({'INFO'}, "资产库缓存已刷新。")
        context.area.tag_redraw()
        return {'FINISHED'}


class ASSET_OT_install_dependency(bpy.types.Operator):
    bl_idname = "asset_browser.install_dependency"
    bl_label = "从本地安装依赖库"
    bl_description = "从插件内置的libs文件夹安装指定的Python库"
    library_name: bpy.props.StringProperty()
    package_name: bpy.props.StringProperty()

    def execute(self, context):
        self.report({'INFO'}, f"正在从本地文件夹安装 {self.library_name}，请稍候...")
        try:
            py_exec = sys.executable
            libs_dir = os.path.join(os.path.dirname(__file__), "libs")
            if not os.path.isdir(libs_dir):
                self.report({'ERROR'}, f"找不到内置依赖库文件夹: {libs_dir}")
                return {'CANCELLED'}

            if self.package_name == "torch":
                torch_files_to_install = ["torch-", "torchvision-", "torchaudio-"]
                for file_prefix in torch_files_to_install:
                    search_pattern = os.path.join(libs_dir, f"{file_prefix}*.whl")
                    found_files = glob.glob(search_pattern)
                    if found_files:
                        whl_path = found_files[0]
                        self.report({'INFO'}, f"正在安装 {os.path.basename(whl_path)}...")
                        subprocess.check_call(
                            [py_exec, "-m", "pip", "install", whl_path, "--no-index", f"--find-links={libs_dir}"])
                    else:
                        self.report({'WARNING'}, f"在libs文件夹中未找到 {file_prefix}*.whl 文件，跳过。")
            else:
                search_pattern = os.path.join(libs_dir, f"{self.package_name}-*.whl")
                found_files = glob.glob(search_pattern)
                if not found_files:
                    self.report({'ERROR'},
                                f"在libs文件夹中找不到 {self.library_name} 的.whl安装文件 (查找模式: {self.package_name}-*.whl)")
                    return {'CANCELLED'}
                whl_path = found_files[0]
                subprocess.check_call(
                    [py_exec, "-m", "pip", "install", whl_path, "--no-index", f"--find-links={libs_dir}"])

            self.report({'INFO'}, f"{self.library_name} 相关组件安装完毕！请在安装完所有依赖后重启Blender。")
        except Exception as e:
            self.report({'ERROR'}, f"{self.library_name} 安装失败: {e}")
        return {'FINISHED'}


class ASSET_OT_add_path(bpy.types.Operator):
    bl_idname = "asset_browser.add_path"
    bl_label = "Add Asset Library"

    def execute(self, context):
        context.preferences.addons[__name__].preferences.asset_paths.add()
        return {'FINISHED'}


class ASSET_OT_remove_path(bpy.types.Operator):
    bl_idname = "asset_browser.remove_path"
    bl_label = "Remove Asset Library"
    path_index: bpy.props.IntProperty()

    def execute(self, context):
        context.preferences.addons[__name__].preferences.asset_paths.remove(self.path_index)
        return {'FINISHED'}


class ASSET_OT_create_subfolders(bpy.types.Operator):
    bl_idname = "asset_browser.create_subfolders"
    bl_label = "创建标准资产库子文件夹"
    path_index: bpy.props.IntProperty()

    def execute(self, context):
        prefs = context.preferences.addons[__name__].preferences
        try:
            path_item = prefs.asset_paths[self.path_index]
        except IndexError:
            self.report({'ERROR'}, "无效的路径索引。")
            return {'CANCELLED'}
        base_path = path_item.path
        if not base_path or not os.path.isdir(base_path):
            self.report({'ERROR'}, f"资产库路径无效或不是一个文件夹: '{base_path}'")
            return {'CANCELLED'}
        folders_to_create = ["models", "materials", "hdri", "GeometryNodes", "images", "vdb", "abc", "scripts", "mixed"]
        try:
            for folder_name in folders_to_create:
                os.makedirs(os.path.join(base_path, folder_name), exist_ok=True)
            self.report({'INFO'}, f"在 '{base_path}' 中成功创建了所有资产文件夹。")
        except Exception as e:
            self.report({'ERROR'}, f"创建文件夹时出错: {e}")
            return {'CANCELLED'}
        return {'FINISHED'}


class L_ASSET_MANAGER_OT_change_shortcut(bpy.types.Operator):
    bl_idname = "l_asset_manager.change_shortcut"
    bl_label = "修改快捷键"
    bl_description = "按下要设置的新快捷键，或按 ESC 取消"
    operator_idname: bpy.props.StringProperty()
    MODIFIER_KEYS = {'LEFT_CTRL', 'RIGHT_CTRL', 'LEFT_ALT', 'RIGHT_ALT', 'LEFT_SHIFT', 'RIGHT_SHIFT', 'OSKEY'}

    def invoke(self, context, event):
        self.report({'INFO'}, "请按下要设置的新快捷键 (按 ESC 或鼠标右键取消)")
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TIMER'}:
            return {'PASS_THROUGH'}
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            self.report({'INFO'}, "已取消快捷键设置")
            return {'CANCELLED'}
        if event.value == 'PRESS' and event.type not in self.MODIFIER_KEYS:
            kmi_to_change = next(
                (item for km in context.window_manager.keyconfigs.addon.keymaps for item in km.keymap_items if
                 item.idname == self.operator_idname), None)
            if kmi_to_change:
                kmi_to_change.type = event.type
                kmi_to_change.value, kmi_to_change.shift, kmi_to_change.ctrl, kmi_to_change.alt, kmi_to_change.oskey = 'PRESS', event.shift, event.ctrl, event.alt, event.oskey
                key_str = " + ".join(p for p in ["Ctrl" if event.ctrl else None, "Alt" if event.alt else None,
                                                 "Shift" if event.shift else None, "OsKey" if event.oskey else None,
                                                 event.type] if p)
                self.report({'INFO'}, f"快捷键已设置为: {key_str}")
            else:
                self.report({'ERROR'}, "找不到要修改的快捷键项")
            return {'FINISHED'}
        return {'RUNNING_MODAL'}


# 【核心修改】只有当 PySide6 安装成功后，才定义下面这个与UI相关的操作符类
if PYSIDE_INSTALLED:
    class PYSIDE_OT_show_browser(bpy.types.Operator):
        bl_idname = "pyside.show_asset_browser"
        bl_label = "资产管理器"
        _window = None
        _timer = None
        _action_queue = []
        _last_action_time = 0.0
        _last_action_signature = ""

        @classmethod
        def poll(cls, context):
            # poll方法会确保在PYSIDE_INSTALLED为False时，操作符不可用
            return PYSIDE_INSTALLED

        def modal(self, context, event):
            if event.type != 'TIMER':
                return {'PASS_THROUGH'}

            if not self.__class__._window or not self.__class__._window.isVisible():
                self.cancel(context)
                return {'CANCELLED'}

            if self.__class__._action_queue:
                action_type, params = self.__class__._action_queue.pop(0)
                current_time = time.time()
                action_signature = f"{action_type}{params.get('file_path')}{params.get('asset_name')}"

                if action_signature == self.__class__._last_action_signature and (
                        current_time - self.__class__._last_action_time) < 1:
                    print("检测到重复动作，已忽略。")
                else:
                    self.__class__._last_action_time = current_time
                    self.__class__._last_action_signature = action_signature
                    dispatch_action(self, context, self.__class__._window, action_type, params)

            if pyside_app:
                pyside_app.processEvents()
            return {'PASS_THROUGH'}

        @QtCore.Slot(str, str, str)
        def request_action(self, file_path, asset_name, asset_type):
            unique_id_parts = [file_path, asset_name]
            if asset_type in ['material_apply', 'material_node_group_import']:
                unique_id_parts.append(asset_type)
            unique_id = '|'.join(p for p in unique_id_parts if p)

            if self.__class__._window:
                self.__class__._window.record_recent_asset(unique_id)

            self.__class__._action_queue.append((asset_type, {'file_path': file_path, 'asset_name': asset_name}))

        def execute(self, context):
            # 将UI模块的导入语句延迟到执行时
            from .ui_browser import PySideAssetBrowser

            global pyside_app
            if not pyside_app:
                pyside_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
                pyside_app.setStyle("Fusion")

                dark_palette = QtGui.QPalette()
                COLOR_WINDOW_TEXT = QtGui.QColor(220, 220, 220)
                COLOR_BASE = QtGui.QColor(45, 48, 53)
                COLOR_WINDOW = QtGui.QColor(55, 58, 63)
                COLOR_BUTTON = QtGui.QColor(64, 67, 72)
                COLOR_HIGHLIGHT = QtGui.QColor(79, 133, 226)
                COLOR_HIGHLIGHTED_TEXT = QtGui.QColor(255, 255, 255)
                COLOR_DISABLED_TEXT = QtGui.QColor(127, 127, 127)

                dark_palette.setColor(QtGui.QPalette.ColorRole.Window, COLOR_WINDOW)
                dark_palette.setColor(QtGui.QPalette.ColorRole.WindowText, COLOR_WINDOW_TEXT)
                dark_palette.setColor(QtGui.QPalette.ColorGroup.Disabled, QtGui.QPalette.ColorRole.WindowText, COLOR_DISABLED_TEXT)
                dark_palette.setColor(QtGui.QPalette.ColorRole.Base, COLOR_BASE)
                dark_palette.setColor(QtGui.QPalette.ColorRole.AlternateBase, COLOR_BASE)
                dark_palette.setColor(QtGui.QPalette.ColorRole.ToolTipBase, COLOR_WINDOW)
                dark_palette.setColor(QtGui.QPalette.ColorRole.ToolTipText, COLOR_WINDOW_TEXT)
                dark_palette.setColor(QtGui.QPalette.ColorRole.Text, COLOR_WINDOW_TEXT)
                dark_palette.setColor(QtGui.QPalette.ColorGroup.Disabled, QtGui.QPalette.ColorRole.Text, COLOR_DISABLED_TEXT)
                dark_palette.setColor(QtGui.QPalette.ColorRole.Button, COLOR_BUTTON)
                dark_palette.setColor(QtGui.QPalette.ColorRole.ButtonText, COLOR_WINDOW_TEXT)
                dark_palette.setColor(QtGui.QPalette.ColorGroup.Disabled, QtGui.QPalette.ColorRole.ButtonText, COLOR_DISABLED_TEXT)
                dark_palette.setColor(QtGui.QPalette.ColorRole.Highlight, COLOR_HIGHLIGHT)
                dark_palette.setColor(QtGui.QPalette.ColorRole.HighlightedText, COLOR_HIGHLIGHTED_TEXT)
                dark_palette.setColor(QtGui.QPalette.ColorGroup.Active, QtGui.QPalette.ColorRole.Link, COLOR_HIGHLIGHT)
                pyside_app.setPalette(dark_palette)

            if self.__class__._window:
                if self.__class__._window.isMinimized(): self.__class__._window.showNormal()
                self.__class__._window.raise_()
                self.__class__._window.activateWindow()
                return {'RUNNING_MODAL'}

            prefs = context.preferences.addons[__name__].preferences
            asset_list = [{'name': p.name, 'path': p.path} for p in prefs.asset_paths]
            if not asset_list:
                self.report({'WARNING'}, "请先在插件首选项中添加并命名资产库。")
                bpy.ops.screen.userpref_show('INVOKE_DEFAULT')
                return {'CANCELLED'}

            addon_dir = os.path.dirname(__file__)
            session_file_path = os.path.join(addon_dir, "session.json")
            win_x, win_y, win_width, win_height = None, None, prefs.window_width, prefs.window_height
            if os.path.exists(session_file_path):
                try:
                    with open(session_file_path, 'r', encoding='utf-8') as f:
                        state = json.load(f)
                    win_x, win_y = state.get('window_x'), state.get('window_y')
                    win_width, win_height = state.get('window_width', win_width), state.get('window_height', win_height)
                except (IOError, json.JSONDecodeError):
                    pass

            self.__class__._window = PySideAssetBrowser(
                asset_list=asset_list,
                thumbnail_size=prefs.thumbnail_size,
                batch_size=prefs.lazy_load_batch_size
            )
            self.__class__._window.resize(win_width, win_height)
            if win_x is not None and win_y is not None: self.__class__._window.move(win_x, win_y)
            self.__class__._window.asset_action_requested.connect(self.request_action)
            self.__class__._window.show()

            wm = context.window_manager
            self.__class__._timer = wm.event_timer_add(0.01, window=context.window)
            wm.modal_handler_add(self)
            return {'RUNNING_MODAL'}

        def cancel(self, context):
            self.__class__._action_queue.clear()
            if self.__class__._timer:
                context.window_manager.event_timer_remove(self.__class__._timer)
                self.__class__._timer = None
            if self.__class__._window:
                self.__class__._window.close()
                self.__class__._window = None


def draw_top_menu_button(self, context):
    self.layout.operator("pyside.show_asset_browser", text="资产管理器", icon='ASSET_MANAGER')


# 核心注册列表
classes_to_register = [
    ASSET_PathItem, ASSET_preferences, ASSET_OT_refresh_cache,
    ASSET_OT_install_dependency, ASSET_OT_add_path, ASSET_OT_remove_path,
    ASSET_OT_create_subfolders, L_ASSET_MANAGER_OT_change_shortcut
]
if PYSIDE_INSTALLED:
    classes_to_register.append(PYSIDE_OT_show_browser)


def register():
    print("--- L资产管理器: 正在注册... ---")
    for cls in classes_to_register:
        bpy.utils.register_class(cls)

    # 调用其他模块的注册函数
    creator.register()
    organizer.register()
    upscaler.register()
    super_texture.register()
    ai_tooling.register()
    cache_manager.register() # 【新增】

    if not bpy.app.timers.is_registered(cache.update_libraries_cache):
        bpy.app.timers.register(cache.update_libraries_cache, first_interval=0.2)

    global addon_keymaps
    if PYSIDE_INSTALLED:
        wm = bpy.context.window_manager
        km = wm.keyconfigs.addon.keymaps.new(name='Window', space_type='EMPTY')
        kmi = km.keymap_items.new('pyside.show_asset_browser', 'X', 'PRESS', ctrl=True, alt=True)
        addon_keymaps.append((km, kmi))

    bpy.types.VIEW3D_MT_editor_menus.prepend(draw_top_menu_button)
    print("--- L资产管理器: 注册完成 ---")


def unregister():
    print("--- L资产管理器: 正在注销... ---")
    global addon_keymaps
    for km, kmi in addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    addon_keymaps.clear()

    try:
        bpy.types.VIEW3D_MT_editor_menus.remove(draw_top_menu_button)
    except Exception:
        pass

    # 反向调用其他模块的注销函数
    cache_manager.unregister() # 【新增】
    ai_tooling.unregister()
    super_texture.unregister()
    upscaler.unregister()
    organizer.unregister()
    creator.unregister()

    if bpy.app.timers.is_registered(cache.update_libraries_cache):
        bpy.app.timers.unregister(cache.update_libraries_cache)

    for cls in reversed(classes_to_register):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass

    global pyside_app
    if pyside_app:
        if PYSIDE_INSTALLED and hasattr(PYSIDE_OT_show_browser,
                                        '_window') and PYSIDE_OT_show_browser._window is not None:
            try:
                PYSIDE_OT_show_browser._window.close()
            except Exception:
                pass
        pyside_app.quit()
        pyside_app = None
    print("--- L资产管理器: 注销完成 ---")