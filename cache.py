# cache.py
import bpy

# 我们的“库缓存”，一个纯净的Python列表，作为插件的共享数据中心
addon_asset_libraries = []


def update_libraries_cache():
    """
    从Blender首选项读取库信息，并存入 addon_asset_libraries 缓存中。
    这是唯一与Blender首选项库列表交互的地方，将编码问题隔离在此处。
    """
    global addon_asset_libraries
    addon_asset_libraries.clear()

    try:
        # 在有上下文的环境中安全地获取首选项
        prefs = bpy.context.preferences.addons["L_Asset_Manager"].preferences
        for lib in prefs.asset_paths:
            # 直接将读取到的数据存入纯Python字典列表
            addon_asset_libraries.append({'name': lib.name, 'path': lib.path})
        print(f"L资产管理器: 库缓存已更新，找到 {len(addon_asset_libraries)} 个库。")
    except (AttributeError, RuntimeError, KeyError):
        # 如果在没有上下文或插件名不匹配的情况下被调用，则安全地跳过
        print("L资产管理器: 无法更新库缓存，因为当前没有可用的上下文或找不到首选项。")