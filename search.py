# 文件路径: L_Asset_Manager/ai_search/search.py
# (最终修正版 - 修复以图搜图中的变量名错误)
import os
import json
import numpy as np

try:
    from PIL import Image
    import torch
    from transformers import ChineseCLIPProcessor, ChineseCLIPModel
    from sklearn.neighbors import NearestNeighbors
    import joblib

    PYSIDE_INSTALLED = True
except ImportError:
    PYSIDE_INSTALLED = False

clip_model, processor, nn_model, path_mapping = None, None, None, None
MODEL_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "models",
                          "chinese-clip-vit-base-patch16")


def _get_addon_dir():
    return os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _load_model_and_index(force_reload_model=False):
    global clip_model, processor, nn_model, path_mapping
    if not PYSIDE_INSTALLED: raise RuntimeError("AI搜索所需的依赖库未安装。")

    if clip_model is None or force_reload_model:
        if not os.path.isdir(MODEL_PATH):
            raise FileNotFoundError(f"找不到模型文件夹: {MODEL_PATH}")
        device = "cuda" if torch.cuda.is_available() else "cpu"
        clip_model = ChineseCLIPModel.from_pretrained(MODEL_PATH).to(device)
        processor = ChineseCLIPProcessor.from_pretrained(MODEL_PATH)

    if nn_model is None or force_reload_model:
        addon_dir = _get_addon_dir()
        index_file = os.path.join(addon_dir, 'ai_search', 'assets.pkl')
        map_file = os.path.join(addon_dir, 'ai_search', 'assets_map.json')
        if not os.path.exists(index_file) or not os.path.exists(map_file):
            raise FileNotFoundError("找不到 'assets.pkl' 或 'assets_map.json'。请先创建索引。")
        nn_model = joblib.load(index_file)
        with open(map_file, "r", encoding='utf-8') as f:
            raw_map = json.load(f)
            path_mapping = {int(k): v for k, v in raw_map.items()}


def _embed_text(text: str):
    """将文本转换为向量"""
    device = clip_model.device
    inputs = processor(text=[text], return_tensors="pt", padding=True).to(device)
    with torch.no_grad():
        text_features = clip_model.get_text_features(**inputs)
    return text_features.cpu().numpy()


def _embed_image(image_path: str):
    """将单张图片转换为向量"""
    device = clip_model.device
    try:
        image = Image.open(image_path).convert("RGB")
        inputs = processor(images=[image], return_tensors="pt").to(device)
        with torch.no_grad():
            # --- 【核心修复】 ---
            # 将 model 改为正确的变量名 clip_model
            image_features = clip_model.get_image_features(**inputs)
            # --- 【修复结束】 ---
        return image_features.cpu().numpy()
    except Exception as e:
        print(f"处理图片时出错 {image_path}: {e}")
        return None


def ai_vector_search(query_vector: np.ndarray, top_k: int = 100):
    """【新】通用向量搜索函数"""
    if query_vector is None: return []
    try:
        _load_model_and_index()
        query_vector_np = query_vector.astype('float32')
        distances, indices = nn_model.kneighbors(query_vector_np, n_neighbors=top_k)

        results = []
        if indices.size > 0:
            for i in indices[0]:
                if i in path_mapping and os.path.exists(path_mapping[i]):
                    results.append(path_mapping[i])
        return results
    except Exception as e:
        print(f"[AI Vector Search ERROR]: {e}")
        import traceback;
        traceback.print_exc()
        return []


def ai_text_search(text_query: str, top_k: int = 100):
    """【重构】以文搜图"""
    if not text_query: return []
    try:
        _load_model_and_index()
        query_vector_np = _embed_text(text_query)
        return ai_vector_search(query_vector_np, top_k)
    except Exception as e:
        print(f"[AI Text Search ERROR]: {e}")
        import traceback;
        traceback.print_exc()
        return []


def ai_get_vector_for_image(image_path: str):
    """【新】获取单张图片的向量"""
    if not image_path or not os.path.exists(image_path): return None
    try:
        _load_model_and_index()
        return _embed_image(image_path)
    except Exception as e:
        print(f"[AI Get Image Vector ERROR]: {e}")
        return None