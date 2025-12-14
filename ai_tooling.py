# ai_tooling.py

import bpy
import os
import time
import json
import threading
from .ai_search import indexing_util

# --- 用于后台线程通信的全局变量 ---
indexing_status = {
    "message": "空闲",
    "progress": 0.0,
    "running": False,
    "finished": False,
    "error": False,
}


# --- 后台线程执行函数 ---

def run_indexing_in_thread(full_update=True):
    """在后台线程中运行索引创建/更新的目标函数"""
    global indexing_status
    try:
        # 在后台线程中，需要安全地访问Blender数据
        # __package__ 会正确解析为插件的根包名，如 'L_Asset_Manager'
        prefs = bpy.context.preferences.addons[__package__].preferences
        asset_roots = [p.path for p in prefs.asset_paths if p.path]
        output_dir = os.path.join(os.path.dirname(__file__), "ai_search")

        if not asset_roots:
            indexing_status.update({
                "message": "错误: 请先在插件设置中添加至少一个有效的资产库路径。",
                "error": True, "running": False
            })
            return

        def progress_callback(message, progress=-1.0, is_finished=False, is_error=False):
            """线程内部的回调，用于更新全局状态字典"""
            indexing_status["message"] = message
            if progress >= 0:
                indexing_status["progress"] = progress
            if is_finished or is_error:
                indexing_status["running"] = False
                indexing_status["finished"] = is_finished
                indexing_status["error"] = is_error

        if full_update:
            indexing_util.create_index(asset_roots, output_dir, progress_callback)
        else:
            indexing_util.update_index(asset_roots, output_dir, progress_callback)

    except Exception as e:
        import traceback
        indexing_status.update({
            "message": f"线程启动失败: {e}\n{traceback.format_exc()}",
            "error": True, "running": False
        })


# --- Blender 操作符 ---

class ASSET_OT_create_ai_index(bpy.types.Operator):
    bl_idname = "asset_browser.create_ai_index"
    bl_label = "创建/更新全部AI索引"
    bl_description = "在后台扫描所有资产图片并创建AI搜索索引。此过程可能需要很长时间，但不会冻结Blender。"

    _timer = None

    def modal(self, context, event):
        global indexing_status
        if event.type == 'TIMER':
            prefs = context.preferences.addons[__package__].preferences
            prefs.indexing_status_message = indexing_status["message"]
            prefs.indexing_progress = indexing_status["progress"]

            if not indexing_status["running"]:
                if indexing_status["finished"]:
                    self.report({'INFO'}, "AI索引成功创建/更新！")
                elif indexing_status["error"]:
                    self.report({'ERROR'}, f"创建索引时出错: {indexing_status['message']}")
                self.finish(context)
                return {'FINISHED'}
        return {'PASS_THROUGH'}

    def invoke(self, context, event):
        global indexing_thread, indexing_status
        if indexing_status["running"]:
            self.report({'WARNING'}, "索引创建已在进行中。")
            return {'CANCELLED'}

        indexing_status = {"message": "正在初始化...", "progress": 0.0, "running": True, "finished": False,
                           "error": False}

        indexing_thread = threading.Thread(target=run_indexing_in_thread, args=(True,))
        indexing_thread.daemon = True
        indexing_thread.start()

        wm = context.window_manager
        self._timer = wm.event_timer_add(0.5, window=context.window)
        wm.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def finish(self, context):
        if self._timer:
            context.window_manager.event_timer_remove(self._timer)
            self._timer = None


class ASSET_OT_update_ai_index(bpy.types.Operator):
    bl_idname = "asset_browser.update_ai_index"
    bl_label = "增量更新AI索引"
    bl_description = "只扫描新增或修改的图片，以快速更新索引。"
    _timer = None

    def modal(self, context, event):
        global indexing_status
        if event.type == 'TIMER':
            prefs = context.preferences.addons[__package__].preferences
            prefs.indexing_status_message = indexing_status["message"]
            prefs.indexing_progress = indexing_status["progress"]

            if not indexing_status["running"]:
                if indexing_status["finished"]:
                    self.report({'INFO'}, "AI索引成功增量更新！")
                elif indexing_status["error"]:
                    self.report({'ERROR'}, f"更新索引时出错: {indexing_status['message']}")
                self.finish(context)
                return {'FINISHED'}
        return {'PASS_THROUGH'}

    def invoke(self, context, event):
        global indexing_thread, indexing_status
        if indexing_status["running"]:
            self.report({'WARNING'}, "索引处理已在进行中。");
            return {'CANCELLED'}

        indexing_status = {"message": "正在初始化增量更新...", "progress": 0.0, "running": True, "finished": False,
                           "error": False}

        indexing_thread = threading.Thread(target=run_indexing_in_thread, args=(False,))
        indexing_thread.daemon = True
        indexing_thread.start()

        wm = context.window_manager
        self._timer = wm.event_timer_add(0.5, window=context.window)
        wm.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def finish(self, context):
        if self._timer:
            context.window_manager.event_timer_remove(self._timer)
            self._timer = None


# --- 在首选项面板中绘制UI的函数 ---
def draw_ai_indexing_panel(self, context):
    """由 __init__.py 中的 AddonPreferences.draw() 调用"""
    layout = self.layout
    box = layout.box()
    box.label(text="AI 搜图索引管理", icon='EXPERIMENTAL')

    ai_search_dir = os.path.join(os.path.dirname(__file__), "ai_search")
    index_file = os.path.join(ai_search_dir, "assets.pkl")
    metadata_file = os.path.join(ai_search_dir, "index_metadata.json")
    index_exists = os.path.exists(index_file) and os.path.exists(metadata_file)

    if index_exists:
        try:
            with open(metadata_file, "r") as f:
                metadata = json.load(f)
            last_updated = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(metadata.get('last_updated')))
            count = metadata.get('image_count', '未知')
            box.label(text=f"索引状态: 已创建 (共 {count} 张图片)")
            box.label(text=f"上次更新: {last_updated}")
        except Exception:
            box.label(text="索引状态: 索引文件不完整或已损坏。")
    else:
        box.label(text="索引状态: 尚未创建。")

    row = box.row(align=True)
    if indexing_status["running"]:
        row.enabled = False
        row.operator("asset_browser.create_ai_index", text="正在处理...", icon='INFO')
    else:
        row.operator("asset_browser.create_ai_index", text="创建/更新全部索引", icon='FILE_REFRESH')
        if index_exists:
            row.operator("asset_browser.update_ai_index", text="增量更新", icon='PLUS')

    if indexing_status["running"]:
        row = box.row()
        # 这里的 `self` 是 AddonPreferences 实例
        row.prop(self, "indexing_progress", text="进度", slider=True)
        box.label(text=self.indexing_status_message)


# --- 注册与注销 ---
classes_to_register = (
    ASSET_OT_create_ai_index,
    ASSET_OT_update_ai_index,
)


def register():
    for cls in classes_to_register:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes_to_register):
        bpy.utils.unregister_class(cls)