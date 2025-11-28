import os
import shutil
import re
from collections import defaultdict

# ================= 配置区域 =================
INPUT_FILENAME = 'src_list.txt'      
OUTPUT_ROOT_DIR = 'tensorflow_keil'  # 输出根文件夹
OUTPUT_INDEX_NAME = 'new_index.txt'

# 第三方库所在的相对路径 (相对于项目根目录)
THIRD_PARTY_REL_PATH = os.path.join('tensorflow', 'lite', 'micro', 'tools', 'make', 'downloads')

# 最终修改 include 时添加的前缀
FINAL_INCLUDE_PREFIX = "../../tensorflow_keil/"
# ===========================================

BASE_DIR = os.getcwd()
INPUT_FILE = os.path.join(BASE_DIR, INPUT_FILENAME)
OUTPUT_DIR = os.path.join(BASE_DIR, OUTPUT_ROOT_DIR)
OUTPUT_INDEX_FILE = os.path.join(OUTPUT_DIR, OUTPUT_INDEX_NAME)

FILE_TYPE_MAP = {
    '.c': 1, '.s': 2, '.asm': 2, '.lib': 4,
    '.cpp': 8, '.cc': 8, '.cxx': 8, '.h': 5
}

# 记录已处理的文件，防止重复复制
PROCESSED_FILES = set()

# 全局文件地图：文件名 -> [在输出目录中的相对路径列表]
# 用于最后修正 include 路径
FILE_LOCATION_MAP = defaultdict(list)

# 正则：匹配 #include "..."
INCLUDE_PATTERN = re.compile(r'^\s*#include\s+["<](.+?)[">]')
REPLACE_PATTERN = re.compile(r'(^\s*#include\s+")(.+)(")', re.MULTILINE)

def generate_xml_entry(filename, relative_path_in_keil):
    ext = os.path.splitext(filename)[1].lower()
    file_type = FILE_TYPE_MAP.get(ext, 1)
    full_path = os.path.join(OUTPUT_ROOT_DIR, relative_path_in_keil)
    win_path = '..\\..\\' + full_path.replace('/', '\\')
    return f"""            <File>
              <FileName>{filename}</FileName>
              <FileType>{file_type}</FileType>
              <FilePath>{win_path}</FilePath>
            </File>"""

def register_file_location(rel_path):
    """在地图中注册文件的位置 (rel_path 是相对于 output_dir 的路径)"""
    basename = os.path.basename(rel_path)
    clean_path = rel_path.replace('\\', '/')
    if clean_path not in FILE_LOCATION_MAP[basename]:
        FILE_LOCATION_MAP[basename].append(clean_path)

def copy_file_by_relpath(rel_path, is_header=False):
    """复制单个文件并注册"""
    rel_path = rel_path.replace('\\', '/')
    if rel_path in PROCESSED_FILES: return False
    
    src_abs = os.path.join(BASE_DIR, rel_path)
    if not os.path.exists(src_abs): return False

    PROCESSED_FILES.add(rel_path)
    register_file_location(rel_path)

    dest_abs = os.path.join(OUTPUT_DIR, rel_path)
    dest_dir = os.path.dirname(dest_abs)
    if not os.path.exists(dest_dir):
        os.makedirs(dest_dir)

    try:
        shutil.copy(src_abs, dest_abs)
        return True
    except Exception as e:
        print(f"[错误] 复制失败 {rel_path}: {e}")
        return False

def copy_third_party_libs():
    """
    全量复制第三方库文件夹
    """
    print("-" * 60)
    print("正在处理第三方库 (downloads)...")
    
    src_root = os.path.join(BASE_DIR, THIRD_PARTY_REL_PATH)
    if not os.path.exists(src_root):
        print(f"[警告] 未找到第三方库目录: {THIRD_PARTY_REL_PATH}")
        print("请确认你在 TFLite Micro 根目录下运行，且已执行过 make download")
        return

    count = 0
    # 遍历源目录下的所有文件
    for root, dirs, files in os.walk(src_root):
        for file in files:
            # 获取源文件的绝对路径
            src_file_abs = os.path.join(root, file)
            
            # 计算相对于项目根目录的相对路径
            # 例如: tensorflow/lite/micro/tools/make/downloads/flatbuffers/include/flatbuffers.h
            rel_path = os.path.relpath(src_file_abs, BASE_DIR)
            rel_path = rel_path.replace('\\', '/')
            
            # 这里的逻辑与 copy_file_by_relpath 类似，但不打印日志以免刷屏
            if rel_path in PROCESSED_FILES:
                continue
            
            dest_file_abs = os.path.join(OUTPUT_DIR, rel_path)
            dest_dir = os.path.dirname(dest_file_abs)
            
            if not os.path.exists(dest_dir):
                os.makedirs(dest_dir)
            
            try:
                shutil.copy(src_file_abs, dest_file_abs)
                PROCESSED_FILES.add(rel_path)
                register_file_location(rel_path) # 关键：注册到地图，以便后续修正include
                count += 1
            except Exception as e:
                print(f"[错误] 复制库文件失败: {file}")

    print(f"第三方库复制完成，共复制 {count} 个文件。")
    print("-" * 60)

def find_include_path(current_rel_path, include_str):
    if os.path.exists(os.path.join(BASE_DIR, include_str)):
        return include_str
    current_dir = os.path.dirname(current_rel_path)
    sibling = os.path.normpath(os.path.join(current_dir, include_str)).replace('\\', '/')
    if os.path.exists(os.path.join(BASE_DIR, sibling)):
        return sibling
    return None

def scan_includes(rel_path):
    src_abs = os.path.join(BASE_DIR, rel_path)
    if not os.path.exists(src_abs): return
    try:
        with open(src_abs, 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()
        for line in lines:
            match = INCLUDE_PATTERN.match(line)
            if match:
                include_str = match.group(1)
                found_rel = find_include_path(rel_path, include_str)
                if found_rel:
                    if copy_file_by_relpath(found_rel, is_header=True):
                        scan_includes(found_rel)
    except Exception:
        pass

def resolve_and_replace_includes():
    print("\n" + "=" * 60)
    print("正在修正头文件引用路径 (包含源文件和第三方库)...")
    print("=" * 60)
    modified_count = 0
    
    # 遍历输出目录(tensorflow_keil)下的所有文件
    for root, dirs, files in os.walk(OUTPUT_DIR):
        for file in files:
            if not file.lower().endswith(('.c', '.cc', '.cpp', '.h', '.hpp')):
                continue
                
            file_abs_path = os.path.join(root, file)
            
            try:
                with open(file_abs_path, 'r', encoding='utf-8', errors='ignore') as f:
                    content = f.read()

                def replacement_handler(match):
                    original_include = match.group(2) # 获取 include 里的路径
                    
                    # 跳过已经是正确格式的
                    if original_include.startswith(FINAL_INCLUDE_PREFIX) or \
                       original_include.startswith("tensorflow_keil/"):
                        return match.group(0)

                    # 在文件地图中查找
                    target_basename = os.path.basename(original_include)
                    candidates = FILE_LOCATION_MAP.get(target_basename)

                    if not candidates:
                        return match.group(0) # 没找到，不改

                    # 智能匹配：寻找后缀一致的路径
                    # 例如 #include "flatbuffers/flatbuffers.h"
                    # candidates 中有 "tensorflow/lite/.../downloads/flatbuffers/include/flatbuffers/flatbuffers.h"
                    best_match = None
                    for cand in candidates:
                        if cand.endswith(original_include):
                            best_match = cand
                            break
                    
                    if not best_match and len(candidates) == 1:
                        best_match = candidates[0]
                    
                    if best_match:
                        # 构造最终路径: ../../tensorflow_keil/tensorflow/lite/...
                        new_include = f'{FINAL_INCLUDE_PREFIX}{best_match}'
                        return f'{match.group(1)}{new_include}{match.group(3)}'
                    else:
                        return match.group(0)

                new_content, n = REPLACE_PATTERN.subn(replacement_handler, content)
                
                if n > 0:
                    with open(file_abs_path, 'w', encoding='utf-8') as f:
                        f.write(new_content)
                    modified_count += 1

            except Exception as e:
                print(f"处理文件出错 {file}: {e}")

    print(f"路径修正完成！共修改 {modified_count} 个文件。")

def main():
    print("=" * 60)
    print("步骤 1: 全量复制第三方库 (downloads)")
    print("=" * 60)
    
    # 清理或创建输出目录
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)

    # 1. 先复制第三方库，确保它们的头文件都在地图里
    copy_third_party_libs()

    print("\n" + "=" * 60)
    print("步骤 2: 处理 src_list.txt 中的源文件")
    print("=" * 60)

    if not os.path.exists(INPUT_FILE):
        print(f"找不到 {INPUT_FILENAME}")
        return

    with open(INPUT_FILE, 'r', encoding='utf-8') as f:
        paths = f.read().strip().replace('\n', ' ').split()

    xml_outputs = []
    
    for rel_path in paths:
        rel_path = rel_path.strip().replace('"', '').replace("'", "")
        if not rel_path: continue
        
        if os.path.isabs(rel_path):
            try: rel_path = os.path.relpath(rel_path, BASE_DIR)
            except ValueError: pass
        rel_path = rel_path.replace('\\', '/')

        if copy_file_by_relpath(rel_path, is_header=False):
            print(f"[Src ] {rel_path}")
            filename = os.path.basename(rel_path)
            xml_entry = generate_xml_entry(filename, rel_path)
            xml_outputs.append(xml_entry)
            scan_includes(rel_path)

    if xml_outputs:
        with open(OUTPUT_INDEX_FILE, 'w', encoding='utf-8') as f:
            f.write('\n'.join(xml_outputs))
    
    # 3. 统一修正路径
    resolve_and_replace_includes()
    
    print("\n" + "=" * 60)
    print(f"全部完成。")
    print(f"输出目录: {OUTPUT_ROOT_DIR}")
    print("所有第三方库和源文件的 #include 已修正。")
    print("=" * 60)
    
    input("\n按回车键退出...")

if __name__ == '__main__':
    main()