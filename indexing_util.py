# 文件路径: L_Asset_Manager/ai_search/indexing_util.py
# (最终修复版 - 修正了增量更新的逻辑)
import os
import json
import numpy as np
import time

try:
    from PIL import Image
    import torch
    from transformers import ChineseCLIPProcessor, ChineseCLIPModel
    from sklearn.neighbors import NearestNeighbors
    import joblib

    LIBS_INSTALLED = True
except ImportError:
    LIBS_INSTALLED = False

# 动态构建模型路径
addon_dir = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
MODEL_FOLDER_NAME = "chinese-clip-vit-base-patch16"
MODEL_PATH = os.path.join(addon_dir, "models", MODEL_FOLDER_NAME)


def find_asset_preview_files(roots, progress_callback, since_timestamp=None):
    """
    智能扫描函数。
    如果提供了 since_timestamp，则只扫描在该时间之后修改过的文件夹。
    """
    supported_extensions = ('.png', '.jpg', 'jpeg', '.bmp')
    preview_paths = []

    scan_mode = "增量" if since_timestamp else "完全"
    progress_callback(f"正在 ({scan_mode}) 智能扫描 'models' 文件夹...")

    for root_dir in roots:
        models_path = os.path.join(root_dir, "models")
        if not os.path.isdir(models_path):
            continue

        for subdir, _, files in os.walk(models_path):
            try:
                # 如果是增量模式，检查文件夹修改时间
                if since_timestamp and os.path.getmtime(subdir) < since_timestamp:
                    continue
            except FileNotFoundError:
                # 在某些系统上，文件夹被移动或删除时os.walk可能会出错
                continue

            has_blend_file = any(f.lower().endswith('.blend') for f in files)
            if has_blend_file:
                for file in files:
                    if file.lower().endswith(supported_extensions):
                        # 在增量更新时，确保不重复添加已经存在的图片
                        if since_timestamp and file not in preview_paths:
                            preview_paths.append(os.path.join(subdir, file))
                        elif not since_timestamp:
                            preview_paths.append(os.path.join(subdir, file))
    return preview_paths


def _create_and_save_index(all_image_paths, image_vectors_np, output_dir, progress_callback):
    """一个通用的、用于创建和保存索引的内部函数"""
    # (此函数无变化)
    progress_callback("步骤 4/4: 正在使用Scikit-learn创建搜索模型...")
    nn_model = NearestNeighbors(n_neighbors=100, algorithm='brute', metric='cosine')
    nn_model.fit(image_vectors_np)
    progress_callback(f"步骤 4/4: 搜索模型创建完成。")

    output_index_file = os.path.join(output_dir, "assets.pkl")
    output_map_file = os.path.join(output_dir, "assets_map.json")
    output_vectors_file = os.path.join(output_dir, "all_vectors.npy")

    progress_callback(f"步骤 5/5: 正在保存模型和地图文件...")
    joblib.dump(nn_model, output_index_file)
    np.save(output_vectors_file, image_vectors_np)

    path_mapping = {i: path for i, path in enumerate(all_image_paths)}
    with open(output_map_file, "w", encoding='utf-8') as f:
        json.dump(path_mapping, f, ensure_ascii=False)

    metadata_file = os.path.join(output_dir, "index_metadata.json")
    with open(metadata_file, "w", encoding='utf-8') as f:
        json.dump({"last_updated": time.time(), "image_count": len(all_image_paths)}, f)


def create_index(asset_library_roots, output_dir, progress_callback):
    """完全重新创建索引"""
    # (此函数无变化)
    if not LIBS_INSTALLED:
        progress_callback("错误: AI依赖库未完全安装。", is_error=True);
        return
    if not os.path.isdir(MODEL_PATH):
        progress_callback(f"错误: 找不到模型文件夹: {MODEL_PATH}", is_error=True);
        return

    try:
        progress_callback("步骤 1/3: 正在完全扫描 'models' 文件夹中的有效预览图...")
        all_image_paths = find_asset_preview_files(asset_library_roots, progress_callback)
        if not all_image_paths:
            progress_callback("错误: 未扫描到任何有效的资产预览图。", is_error=True);
            return
        progress_callback(f"步骤 1/3: 扫描完成，共找到 {len(all_image_paths)} 张预览图。")

        progress_callback(f"步骤 2/3: 正在从本地路径加载AI模型...")
        device = "cuda" if torch.cuda.is_available() else "cpu"
        model = ChineseCLIPModel.from_pretrained(MODEL_PATH).to(device)
        processor = ChineseCLIPProcessor.from_pretrained(MODEL_PATH)
        progress_callback(f"步骤 2/3: 模型加载完毕 (设备: {device})。")

        progress_callback("步骤 3/3: 正在为所有图片计算向量...")
        image_vectors, batch_size = [], 256
        with torch.no_grad():
            for i in range(0, len(all_image_paths), batch_size):
                batch_paths = all_image_paths[i:i + batch_size]
                try:
                    images = [Image.open(path).convert("RGB") for path in batch_paths]
                except Exception as e:
                    print(f"警告: 读取图片时出错: {e}"); continue
                inputs = processor(images=images, return_tensors="pt", padding=True).to(device)
                image_features = model.get_image_features(**inputs)
                image_vectors.extend(image_features.cpu().numpy())
                percent = (i + len(all_image_paths)) / len(all_image_paths) * 100
                progress_callback(f"步骤 3/3: 正在计算向量... ({i + len(all_image_paths)}/{len(all_image_paths)})",
                                  percent)

        image_vectors_np = np.array(image_vectors, dtype='float32')
        progress_callback("步骤 3/3: 所有向量计算完成。")

        _create_and_save_index(all_image_paths, image_vectors_np, output_dir, progress_callback)
        progress_callback("索引成功创建！", 100, is_finished=True)

    except Exception as e:
        import traceback
        error_message = f"创建索引时发生未知错误: {e}\n{traceback.format_exc()}"
        progress_callback(error_message, is_error=True)


def update_index(asset_library_roots, output_dir, progress_callback):
    """【新】增量更新索引"""
    try:
        metadata_file = os.path.join(output_dir, "index_metadata.json")
        output_vectors_file = os.path.join(output_dir, "all_vectors.npy")
        output_map_file = os.path.join(output_dir, "assets_map.json")

        if not os.path.exists(metadata_file):
            progress_callback("错误: 找不到旧的索引元数据，请先执行一次完整的“创建/更新索引”。", is_error=True);
            return

        with open(metadata_file, "r") as f:
            last_updated_time = json.load(f).get("last_updated", 0)

        # 加载旧的路径列表，用于去重
        with open(output_map_file, "r", encoding='utf-8') as f:
            old_map_dict = json.load(f)
        old_paths_set = set(old_map_dict.values())

        progress_callback("步骤 1/4: 正在扫描新增或改动的资产...")
        new_image_paths_raw = find_asset_preview_files(asset_library_roots, progress_callback,
                                                       since_timestamp=last_updated_time)

        # 确保新增的路径不在旧的路径列表中
        new_image_paths = [p for p in new_image_paths_raw if p not in old_paths_set]

        if not new_image_paths:
            progress_callback("未发现需要更新的资产，索引已是最新。", 100, is_finished=True);
            return
        progress_callback(f"步骤 1/4: 扫描完成，发现 {len(new_image_paths)} 个需要更新的预览图。")

        progress_callback(f"步骤 2/4: 正在加载AI模型...")
        device = "cuda" if torch.cuda.is_available() else "cpu"
        model = ChineseCLIPModel.from_pretrained(MODEL_PATH).to(device)
        processor = ChineseCLIPProcessor.from_pretrained(MODEL_PATH)

        progress_callback("步骤 3/4: 正在为新图片计算向量...")
        new_vectors = []
        batch_size = 256
        with torch.no_grad():
            for i in range(0, len(new_image_paths), batch_size):
                batch_paths = new_image_paths[i:i + batch_size]
                try:
                    images = [Image.open(path).convert("RGB") for path in batch_paths]
                except Exception as e:
                    print(f"警告: 读取图片时出错: {e}"); continue
                inputs = processor(images=images, return_tensors="pt", padding=True).to(device)
                image_features = model.get_image_features(**inputs)
                new_vectors.extend(image_features.cpu().numpy())
                percent = (i + len(batch_paths)) / len(new_image_paths) * 100
                progress_callback(f"步骤 3/4: 正在计算新向量... ({i + len(batch_paths)}/{len(new_image_paths)})",
                                  percent)

        # --- 【核心修复】 ---
        # 只有在真正计算出新向量后，才进行合并操作
        if not new_vectors:
            progress_callback("计算新向量失败或没有有效的新图片，更新中止。", is_error=True);
            return

        # 合并新旧数据
        old_vectors = np.load(output_vectors_file)
        old_paths = list(old_map_dict.values())

        combined_paths = old_paths + new_image_paths
        combined_vectors = np.vstack([old_vectors, np.array(new_vectors, dtype='float32')])
        # --- 【修复结束】 ---

        # 使用通用函数重新创建和保存索引
        _create_and_save_index(combined_paths, combined_vectors, output_dir, progress_callback)
        progress_callback(f"增量更新完成！当前索引共包含 {len(combined_paths)} 个资产。", 100, is_finished=True)

    except Exception as e:
        import traceback
        error_message = f"增量更新时发生未知错误: {e}\n{traceback.format_exc()}"
        progress_callback(error_message, is_error=True)