#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TAPD <-> 企微智能表格双向增量同步引擎

支持操作：
1. diff        - 三向 Diff 计算（TAPD 当前 / 智能表格当前 / 上次快照）
2. save-state  - 保存同步状态快照
3. show-state  - 查看当前同步状态
4. reset-state - 清空同步状态（下次将全量同步）
5. validate    - 校验配置文件与数据一致性
6. dry-run     - 仅计算 diff 不实际写入，输出预览

使用方式：
  # 用内置默认映射（stories/tasks/bugs）
  python3 bidirectional_sync_engine.py --action diff \
    --state-file /tmp/tapd_sync_state_48671251.json \
    --tapd-data /tmp/tapd_current_48671251.json \
    --sheet-data /tmp/sheet_current_DOC_ABC.json \
    --entity-type stories \
    --conflict-strategy tapd_wins \
    --output /tmp/sync_diff_48671251.json

  # 用外部配置文件（推荐，支持任意自定义字段）
  python3 bidirectional_sync_engine.py --action diff \
    --config /path/to/sync-config.json \
    --state-file ... --tapd-data ... --sheet-data ... --output ...

配置文件格式见 templates/sync-config.example.json。
"""

import argparse
import json
import sys
import os
import re
from datetime import datetime, timezone, timedelta
from copy import deepcopy

# ============ 常量 ============

# 状态文件默认存储目录（避免 /tmp 重启丢失）
DEFAULT_STATE_DIR = os.path.expanduser("~/.workbuddy/sync-states")

# TAPD 详情页 URL 模板
TAPD_URL_TEMPLATES = {
    "stories": "https://tapd.woa.com/tapd_fe/{workspace_id}/story/detail/{tapd_id}",
    "tasks": "https://tapd.woa.com/tapd_fe/{workspace_id}/task/detail/{tapd_id}",
    "bugs": "https://tapd.woa.com/tapd_fe/{workspace_id}/bug/detail/{tapd_id}",
    # 公有云
    "stories_public": "https://www.tapd.cn/{workspace_id}/prong/stories/view/{tapd_id}",
    "tasks_public": "https://www.tapd.cn/{workspace_id}/prong/tasks/view/{tapd_id}",
    "bugs_public": "https://www.tapd.cn/{workspace_id}/prong/bugs/view/{tapd_id}",
}

# ============ 字段映射定义（默认值，可被 --config 覆盖） ============

DEFAULT_STORY_FIELD_MAPPING = {
    "TAPD_ID": "id",
    "标题": "name",
    "状态": "status",
    "优先级": "priority_label",
    "处理人": "owner",
    "预估工时": "effort",
    "预计开始": "begin",
    "预计结束": "due",
}

DEFAULT_TASK_FIELD_MAPPING = {
    "TAPD_ID": "id",
    "标题": "name",
    "状态": "status",
    "处理人": "owner",
    "预计开始": "begin",
    "预计结束": "due",
}

DEFAULT_BUG_FIELD_MAPPING = {
    "TAPD_ID": "id",
    "标题": "title",
    "状态": "status",
    "优先级": "priority_label",
    "严重程度": "severity",
    "处理人": "current_owner",
}

DEFAULT_FIELD_MAPPINGS = {
    "stories": DEFAULT_STORY_FIELD_MAPPING,
    "tasks": DEFAULT_TASK_FIELD_MAPPING,
    "bugs": DEFAULT_BUG_FIELD_MAPPING,
}

DEFAULT_DIFF_FIELDS = {
    "stories": ["name", "status", "priority_label", "owner", "effort", "begin", "due"],
    "tasks": ["name", "status", "owner", "begin", "due"],
    "bugs": ["title", "status", "priority_label", "severity", "current_owner"],
}

# 扩展字段映射（全字段同步时使用）
EXTENDED_STORY_FIELD_MAPPING = {
    "TAPD_ID": "id",
    "标题": "name",
    "状态": "status",
    "优先级": "priority_label",
    "处理人": "owner",
    "创建人": "creator",
    "开发人员": "developer",
    "抄送人": "cc",
    "迭代": "iteration_id",
    "分类": "category_id",
    "需求类别": "workitem_type_id",
    "标签": "label",
    "模块": "module",
    "版本": "version",
    "业务价值": "business_value",
    "规模": "size",
    "预估工时": "effort",
    "完成工时": "effort_completed",
    "剩余工时": "remain",
    "超出工时": "exceed",
    "进度": "progress",
    "预计开始": "begin",
    "预计结束": "due",
    "创建时间": "created",
    "最后修改时间": "modified",
    "完成时间": "completed",
    "详细描述": "description",
    "最后同步时间": "_last_sync_time",
}

EXTENDED_DIFF_FIELDS = [
    "name", "status", "priority_label", "owner", "creator", "developer",
    "effort", "begin", "due", "iteration_id", "category_id",
    "business_value", "size", "progress", "description",
]

# 智能表格字段类型（用于值格式转换）
DEFAULT_FIELD_TYPES = {
    "TAPD_ID": "url",
    "标题": "url",
    "状态": "single_select",
    "优先级": "single_select",
    "处理人": "text",
    "创建人": "text",
    "开发人员": "text",
    "抄送人": "text",
    "迭代": "text",
    "分类": "text",
    "需求类别": "text",
    "标签": "text",
    "模块": "text",
    "版本": "text",
    "业务价值": "number",
    "规模": "number",
    "预估工时": "number",
    "完成工时": "number",
    "剩余工时": "number",
    "超出工时": "number",
    "进度": "text",
    "预计开始": "date",
    "预计结束": "date",
    "创建时间": "date",
    "最后修改时间": "date",
    "完成时间": "date",
    "详细描述": "text",
    "严重程度": "single_select",
    "最后同步时间": "date",
}


def load_config(config_path):
    """加载外部配置文件，返回 dict。文件不存在或路径为空则返回空 dict。"""
    if not config_path:
        return {}
    if not os.path.exists(config_path):
        print(f"[WARN] config file not found: {config_path}, fall back to defaults", file=sys.stderr)
        return {}
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        print(f"[ERROR] config file parse error: {e}", file=sys.stderr)
        return {}


def resolve_mapping(config, entity_type):
    """根据配置和 entity_type，返回最终的 (field_mapping, diff_fields, tapd_id_column, status_map, field_types)。"""
    field_mapping = config.get("field_mapping") or DEFAULT_FIELD_MAPPINGS.get(
        entity_type, DEFAULT_STORY_FIELD_MAPPING
    )
    diff_fields = config.get("diff_fields") or DEFAULT_DIFF_FIELDS.get(
        entity_type, DEFAULT_DIFF_FIELDS.get("stories", [])
    )
    tapd_id_column = config.get("tapd_id_column", "TAPD_ID")
    status_map = config.get("status_map", {})
    field_types = config.get("field_types") or DEFAULT_FIELD_TYPES
    return field_mapping, diff_fields, tapd_id_column, status_map, field_types


# ============ 数据规范化 ============

def normalize_value(val):
    """将值规范化为字符串，便于比较。数字类型统一为去除无意义零的字符串。"""
    if val is None:
        return ""
    if isinstance(val, (list, dict)):
        return json.dumps(val, ensure_ascii=False, sort_keys=True)
    if isinstance(val, (int, float)):
        # 数字统一：8 -> "8", 8.0 -> "8", 8.5 -> "8.5"
        try:
            num = float(val)
            if num == int(num):
                return str(int(num))
            return str(num)
        except (ValueError, OverflowError):
            return str(val).strip()
    return str(val).strip()


def normalize_date(val):
    """
    将各种日期格式统一为 YYYY-MM-DD 字符串。
    支持的输入：
    - "YYYY-MM-DD"
    - "YYYY-MM-DD HH:MM:SS"
    - 毫秒时间戳字符串 (如 "1684252800000")
    - 数字类型 (int/float)
    """
    if val is None or val == "":
        return ""

    # 数字类型（可能是毫秒时间戳）
    if isinstance(val, (int, float)):
        try:
            ts = float(val) / 1000 if float(val) > 1e12 else float(val)
            return datetime.fromtimestamp(ts, tz=timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
        except (OSError, ValueError, OverflowError):
            return str(val).strip()

    s = str(val).strip()
    if not s:
        return ""

    # 毫秒时间戳字符串
    if re.match(r"^\d{13}$", s):
        try:
            ts = int(s) / 1000
            return datetime.fromtimestamp(ts, tz=timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
        except (OSError, ValueError, OverflowError):
            return s

    # 秒级时间戳字符串
    if re.match(r"^\d{10}$", s):
        try:
            return datetime.fromtimestamp(int(s), tz=timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
        except (OSError, ValueError, OverflowError):
            return s

    # YYYY-MM-DD HH:MM:SS -> YYYY-MM-DD
    if re.match(r"^\d{4}-\d{2}-\d{2}\s", s):
        return s[:10]

    # 已经是 YYYY-MM-DD
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return s

    return s


def extract_sheet_field_value(field_value, field_type="text"):
    """从智能表格字段值中提取可比较的字符串值。数字类型统一归一化。"""
    if field_value is None or field_value == "":
        return ""
    if isinstance(field_value, list) and len(field_value) > 0:
        item = field_value[0]
        if isinstance(item, dict):
            # TEXT: {"type": "text", "text": "内容"}  或  {"type": "url", "text": "显示文字", "link": "..."}
            # SINGLE_SELECT: {"id": "oXXX", "text": "选项值"}
            # USER: {"user_id": "userid"}
            return item.get("text", item.get("user_id", str(item)))
        return str(item)
    if isinstance(field_value, (int, float)):
        # 数字归一化：8.0 -> "8", 8.5 -> "8.5"
        return normalize_value(field_value)
    return str(field_value).strip()


def build_tapd_index(tapd_data, entity_type):
    """构建 TAPD 数据索引：tapd_id -> tapd_record"""
    index = {}
    for item in tapd_data:
        tapd_id = str(item.get("id", ""))
        if tapd_id:
            index[tapd_id] = item
    return index


def build_sheet_index(sheet_data, tapd_id_column="TAPD_ID"):
    """构建智能表格数据索引：TAPD_ID -> sheet_record，record_id -> sheet_record"""
    by_tapd_id = {}
    by_record_id = {}

    for rec in sheet_data:
        if not isinstance(rec, dict):
            continue
        fields = rec.get("fields", rec)
        record_id = rec.get("_record_id", rec.get("record_id", ""))
        if record_id:
            by_record_id[record_id] = rec

        # 提取 TAPD_ID（兼容 text 和 url 两种类型）
        tapd_id_val = _extract_tapd_id_from_sheet(fields, tapd_id_column)
        if tapd_id_val:
            by_tapd_id[tapd_id_val] = rec

    return by_tapd_id, by_record_id


def _extract_tapd_id_from_sheet(fields, tapd_id_column="TAPD_ID"):
    """从智能表格记录中提取 TAPD_ID，兼容 text/url 类型，支持从 link 解析。"""
    raw_val = fields.get(tapd_id_column, "") if isinstance(fields, dict) else ""

    if isinstance(raw_val, list) and len(raw_val) > 0:
        item = raw_val[0]
        if isinstance(item, dict):
            text = item.get("text", "").strip()
            # 优先用 text，如果是 19 位数字就是完整 TAPD ID
            if text and re.match(r"^\d{15,20}$", text):
                return text
            # text 不是完整 ID，尝试从 link 解析
            link = item.get("link", "")
            if link:
                m = re.search(r"/(story|task|bug)/detail/(\d+)", link)
                if m:
                    return m.group(2)
            # 最后兜底用 text
            return text
        return str(item).strip()
    elif isinstance(raw_val, str):
        return raw_val.strip()
    elif raw_val:
        return str(raw_val).strip()
    return ""


def extract_comparable_tapd(record, diff_fields, field_types=None, status_map=None):
    """从 TAPD 记录中提取参与 diff 比较的字段，做必要的归一化"""
    result = {}
    for field in diff_fields:
        val = record.get(field, "")
        ft = (field_types or {}).get(field, "text")

        if ft == "date":
            # 日期字段统一为 YYYY-MM-DD
            result[field] = normalize_date(val)
        elif field == "status" and status_map:
            # 状态字段：如果 TAPD 返回的是英文 status 值，转为中文做对比
            # 反转 status_map: tapd_value -> 中文
            reverse_map = {v: k for k, v in status_map.items()}
            val_str = str(val).strip() if val else ""
            # 如果在 status_map 的 value 里能找到，说明是英文 status，转中文
            if val_str in reverse_map:
                result[field] = reverse_map[val_str]
            else:
                result[field] = val_str
        else:
            result[field] = normalize_value(val)
    return result


def extract_comparable_sheet(record, field_mapping, diff_fields, field_types=None, status_map=None):
    """从智能表格记录中提取参与 diff 比较的字段，转为 TAPD 字段名"""
    reverse_mapping = {v: k for k, v in field_mapping.items()}

    fields = record.get("fields", record) if isinstance(record, dict) else record
    result = {}
    for tapd_field in diff_fields:
        sheet_col = reverse_mapping.get(tapd_field, tapd_field)
        raw_val = fields.get(sheet_col, "") if isinstance(fields, dict) else ""
        extracted = extract_sheet_field_value(raw_val)

        ft = (field_types or {}).get(sheet_col, "text")

        if ft == "date":
            result[tapd_field] = normalize_date(extracted)
        elif tapd_field == "status":
            # 状态字段：智能表格侧存的是中文，保持中文用于对比
            result[tapd_field] = extracted
        else:
            result[tapd_field] = normalize_value(extracted)
    return result


# ============ 三向 Diff ============

def three_way_diff(tapd_index, sheet_by_tapd_id, sheet_by_record_id,
                   snapshot, field_mapping, diff_fields, tapd_id_column="TAPD_ID",
                   conflict_strategy="tapd_wins", status_map=None, field_types=None):
    """
    三向 Diff 计算

    参数:
        tapd_index: { tapd_id: tapd_record }
        sheet_by_tapd_id: { tapd_id: sheet_record }
        sheet_by_record_id: { record_id: sheet_record }
        snapshot: { tapd_id: { "tapd": {...}, "sheet": {...} } }
        field_mapping: { sheet_column_name: tapd_field_name }
        diff_fields: list of TAPD field names to compare
        tapd_id_column: name of the column that stores TAPD ID in the smart sheet
        conflict_strategy: tapd_wins / sheet_wins / latest_wins / report_only
        status_map: { 中文状态: TAPD_status值 } 用于状态归一化
        field_types: { 列名: 类型 } 用于日期归一化

    返回: diff 结果字典
    """
    result = {
        "to_create_in_sheet": [],
        "to_create_in_tapd": [],
        "to_update_in_sheet": [],
        "to_update_in_tapd": [],
        "conflicts": [],
        "unchanged": 0,
        "summary": {
            "new_in_tapd": 0,
            "new_in_sheet": 0,
            "updated_in_tapd_only": 0,
            "updated_in_sheet_only": 0,
            "conflicts": 0,
            "unchanged": 0,
        },
        "field_differences": [],  # 逐字段差异汇总
    }

    processed_tapd_ids = set()
    processed_record_ids = set()

    # ---- 遍历 TAPD 数据 ----
    for tapd_id, tapd_record in tapd_index.items():
        processed_tapd_ids.add(tapd_id)
        tapd_comparable = extract_comparable_tapd(tapd_record, diff_fields, field_types, status_map)
        sheet_record = sheet_by_tapd_id.get(tapd_id)
        snapshot_entry = snapshot.get(tapd_id, {})

        if not sheet_record:
            # 智能表格中不存在此 TAPD_ID -> 视为 TAPD 新增
            result["to_create_in_sheet"].append({
                "tapd_id": tapd_id,
                "tapd_data": tapd_record,
                "tapd_comparable": tapd_comparable,
            })
            result["summary"]["new_in_tapd"] += 1
            continue

        # 智能表格中存在此 TAPD_ID
        record_id = sheet_record.get("_record_id", sheet_record.get("record_id", ""))
        if record_id:
            processed_record_ids.add(record_id)

        sheet_comparable = extract_comparable_sheet(sheet_record, field_mapping, diff_fields, field_types, status_map)

        if not snapshot_entry:
            # 没有快照 -> 首次同步，无法判断变更方向
            if tapd_comparable == sheet_comparable:
                result["unchanged"] += 1
                result["summary"]["unchanged"] += 1
            else:
                # 首次同步且有差异，记录差异字段
                diff_fields_detail = _compute_field_diffs(tapd_comparable, sheet_comparable, "tapd", "sheet")
                result["to_update_in_sheet"].append({
                    "tapd_id": tapd_id,
                    "record_id": record_id,
                    "tapd_data": tapd_record,
                    "tapd_comparable": tapd_comparable,
                    "sheet_comparable": sheet_comparable,
                    "diff_fields": diff_fields_detail,
                })
                result["summary"]["updated_in_tapd_only"] += 1
            continue

        # 有快照，做三向比较
        snapshot_tapd = snapshot_entry.get("tapd", {})
        snapshot_sheet = snapshot_entry.get("sheet", {})

        tapd_changed = (tapd_comparable != snapshot_tapd)
        sheet_changed = (sheet_comparable != snapshot_sheet)

        if not tapd_changed and not sheet_changed:
            result["unchanged"] += 1
            result["summary"]["unchanged"] += 1
        elif tapd_changed and not sheet_changed:
            diff_fields_detail = _compute_field_diffs(tapd_comparable, snapshot_tapd, "tapd_current", "tapd_snapshot")
            result["to_update_in_sheet"].append({
                "tapd_id": tapd_id,
                "record_id": record_id,
                "tapd_data": tapd_record,
                "tapd_comparable": tapd_comparable,
                "sheet_comparable": sheet_comparable,
                "snapshot_tapd": snapshot_tapd,
                "diff_fields": diff_fields_detail,
            })
            result["summary"]["updated_in_tapd_only"] += 1
        elif not tapd_changed and sheet_changed:
            diff_fields_detail = _compute_field_diffs(sheet_comparable, snapshot_sheet, "sheet_current", "sheet_snapshot")
            result["to_update_in_tapd"].append({
                "tapd_id": tapd_id,
                "record_id": record_id,
                "sheet_record": sheet_record,
                "sheet_comparable": sheet_comparable,
                "tapd_comparable": tapd_comparable,
                "snapshot_sheet": snapshot_sheet,
                "diff_fields": diff_fields_detail,
            })
            result["summary"]["updated_in_sheet_only"] += 1
        else:
            # 两侧都更新 -> 冲突
            diff_tapd = _compute_field_diffs(tapd_comparable, snapshot_tapd, "tapd", "snapshot")
            diff_sheet = _compute_field_diffs(sheet_comparable, snapshot_sheet, "sheet", "snapshot")

            conflict_entry = {
                "tapd_id": tapd_id,
                "record_id": record_id,
                "tapd_data": tapd_record,
                "tapd_comparable": tapd_comparable,
                "sheet_record": sheet_record,
                "sheet_comparable": sheet_comparable,
                "snapshot_tapd": snapshot_tapd,
                "snapshot_sheet": snapshot_sheet,
                "diff_tapd_vs_snapshot": diff_tapd,
                "diff_sheet_vs_snapshot": diff_sheet,
                "resolution": conflict_strategy,
            }

            if conflict_strategy == "tapd_wins":
                conflict_entry["resolved_data"] = tapd_comparable
                conflict_entry["resolved_side"] = "tapd"
            elif conflict_strategy == "sheet_wins":
                conflict_entry["resolved_data"] = sheet_comparable
                conflict_entry["resolved_side"] = "sheet"
            elif conflict_strategy == "latest_wins":
                # 真正比较两侧修改时间
                tapd_modified = tapd_record.get("modified", "")
                sheet_modified = _get_sheet_modified_time(sheet_record)

                if tapd_modified and sheet_modified:
                    try:
                        t_tapd = _parse_tapd_datetime(tapd_modified)
                        t_sheet = _parse_iso_datetime(sheet_modified)
                        if t_tapd >= t_sheet:
                            conflict_entry["resolved_data"] = tapd_comparable
                            conflict_entry["resolved_side"] = "tapd (later modified)"
                        else:
                            conflict_entry["resolved_data"] = sheet_comparable
                            conflict_entry["resolved_side"] = "sheet (later modified)"
                    except (ValueError, TypeError):
                        conflict_entry["resolved_data"] = tapd_comparable
                        conflict_entry["resolved_side"] = "tapd (latest_wins fallback: parse error)"
                else:
                    conflict_entry["resolved_data"] = tapd_comparable
                    conflict_entry["resolved_side"] = "tapd (latest_wins fallback: missing timestamp)"
            elif conflict_strategy == "report_only":
                conflict_entry["resolved_data"] = None
                conflict_entry["resolved_side"] = "none (report only)"

            result["conflicts"].append(conflict_entry)
            result["summary"]["conflicts"] += 1

    # ---- 遍历智能表格中 TAPD_ID 为空的记录（新增到 TAPD） ----
    for record_id, sheet_record in sheet_by_record_id.items():
        if record_id in processed_record_ids:
            continue

        fields = sheet_record.get("fields", sheet_record) if isinstance(sheet_record, dict) else {}
        tapd_id_val = _extract_tapd_id_from_sheet(fields, tapd_id_column)

        if not tapd_id_val:
            sheet_comparable = extract_comparable_sheet(sheet_record, field_mapping, diff_fields, field_types, status_map)
            result["to_create_in_tapd"].append({
                "record_id": record_id,
                "sheet_record": sheet_record,
                "sheet_comparable": sheet_comparable,
            })
            result["summary"]["new_in_sheet"] += 1

    return result


def _compute_field_diffs(current, baseline, current_label="current", baseline_label="baseline"):
    """计算两个 comparable dict 之间逐字段差异"""
    diffs = []
    all_fields = set(list(current.keys()) + list(baseline.keys()))
    for field in sorted(all_fields):
        cur_val = current.get(field, "")
        base_val = baseline.get(field, "")
        if cur_val != base_val:
            diffs.append({
                "field": field,
                current_label: cur_val,
                baseline_label: base_val,
            })
    return diffs


def _get_sheet_modified_time(sheet_record):
    """从智能表格记录中提取修改时间（如有）"""
    if not isinstance(sheet_record, dict):
        return None
    # 智能表格可能有 _modified_time 或 last_modified 等字段
    for key in ["_modified_time", "last_modified", "modified_time", "updated_at"]:
        val = sheet_record.get(key)
        if val:
            return str(val)
    return None


def _parse_tapd_datetime(s):
    """解析 TAPD 的日期时间格式 'YYYY-MM-DD HH:MM:SS'"""
    s = str(s).strip()
    # 尝试带时分秒
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z",
                "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    raise ValueError(f"Cannot parse TAPD datetime: {s}")


def _parse_iso_datetime(s):
    """解析 ISO 8601 日期时间"""
    s = str(s).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z",
                "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S.%f%z",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    # 可能是毫秒时间戳
    if re.match(r"^\d{13}$", s):
        return datetime.fromtimestamp(int(s) / 1000)
    raise ValueError(f"Cannot parse ISO datetime: {s}")


# ============ 同步状态管理 ============

def get_state_file_path(workspace_id, docid=None):
    """
    生成同步状态文件路径。
    优先使用 ~/.workbuddy/sync-states/ 目录（持久化），避免 /tmp 重启丢失。
    """
    state_dir = DEFAULT_STATE_DIR
    os.makedirs(state_dir, exist_ok=True)
    if docid:
        return os.path.join(state_dir, f"tapd_sync_{workspace_id}_{docid}.json")
    return os.path.join(state_dir, f"tapd_sync_{workspace_id}.json")


def load_state(state_file):
    """加载同步状态文件"""
    if os.path.exists(state_file):
        try:
            with open(state_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            print(f"[WARN] state file corrupted, starting fresh: {e}", file=sys.stderr)
            return {}
    return {}


def save_state(state_file, tapd_data, sheet_data, workspace_id, entity_type,
               docid, sheet_id, conflict_strategy,
               field_mapping, diff_fields, tapd_id_column="TAPD_ID",
               status_map=None, sync_log_entry=None):
    """保存同步状态（更新快照）"""
    state = load_state(state_file)

    tapd_index = build_tapd_index(tapd_data, entity_type)
    sheet_by_tapd_id, _ = build_sheet_index(sheet_data, tapd_id_column)

    snapshot = {}
    for tapd_id, tapd_record in tapd_index.items():
        tapd_comparable = extract_comparable_tapd(tapd_record, diff_fields)
        sheet_record = sheet_by_tapd_id.get(tapd_id, {})
        sheet_comparable = extract_comparable_sheet(sheet_record, field_mapping, diff_fields) if sheet_record else {}

        snapshot[tapd_id] = {
            "tapd": tapd_comparable,
            "sheet": sheet_comparable,
        }

    now = datetime.now(tz=timezone(timedelta(hours=8))).isoformat()

    # 同步日志（审计追踪）
    sync_log = state.get("sync_log", [])
    if sync_log_entry:
        sync_log.append(sync_log_entry)
    # 最多保留最近 50 条
    if len(sync_log) > 50:
        sync_log = sync_log[-50:]

    state.update({
        "workspace_id": workspace_id,
        "entity_type": entity_type,
        "docid": docid,
        "sheet_id": sheet_id,
        "last_sync_time": now,
        "conflict_strategy": conflict_strategy,
        "tapd_id_column": tapd_id_column,
        "field_mapping": field_mapping,
        "diff_fields": diff_fields,
        "status_map": status_map or state.get("status_map", {}),
        "total_records": len(tapd_index),
        "snapshot": snapshot,
        "sync_log": sync_log,
    })

    # 确保目录存在
    state_dir = os.path.dirname(state_file)
    if state_dir:
        os.makedirs(state_dir, exist_ok=True)

    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

    return state


def show_state(state_file):
    """查看同步状态摘要"""
    state = load_state(state_file)
    if not state:
        return {"status": "no_state", "message": "同步状态文件不存在，首次同步将为全量同步"}

    snapshot = state.get("snapshot", {})
    sync_log = state.get("sync_log", [])

    return {
        "status": "ok",
        "workspace_id": state.get("workspace_id"),
        "entity_type": state.get("entity_type"),
        "docid": state.get("docid"),
        "sheet_id": state.get("sheet_id"),
        "last_sync_time": state.get("last_sync_time"),
        "conflict_strategy": state.get("conflict_strategy"),
        "total_records_in_snapshot": len(snapshot),
        "sync_count": len(sync_log),
        "last_sync_summary": sync_log[-1] if sync_log else None,
    }


def reset_state(state_file):
    """清空同步状态"""
    if os.path.exists(state_file):
        backup = state_file + ".bak"
        os.rename(state_file, backup)
        return {"status": "reset", "backup": backup, "message": "同步状态已清空，备份保存为 .bak"}
    return {"status": "no_state", "message": "状态文件不存在，无需清空"}


def validate_config(config, entity_type):
    """校验配置文件"""
    errors = []
    warnings = []

    if not config:
        # 没有配置文件，使用内置默认值
        return {"valid": True, "errors": [], "warnings": ["未指定配置文件，将使用内置默认映射"]}

    field_mapping = config.get("field_mapping")
    if not field_mapping:
        errors.append("缺少 field_mapping")
    elif not isinstance(field_mapping, dict):
        errors.append("field_mapping 必须是 dict")
    else:
        # 检查是否有 TAPD_ID 列
        tapd_id_col = config.get("tapd_id_column", "TAPD_ID")
        if tapd_id_col not in field_mapping:
            warnings.append(f"field_mapping 中缺少关联键列 '{tapd_id_col}'")

        # 检查是否有 id 映射
        if "id" not in field_mapping.values():
            warnings.append("field_mapping 中没有映射到 TAPD 'id' 字段")

    diff_fields = config.get("diff_fields")
    if diff_fields:
        if not isinstance(diff_fields, list):
            errors.append("diff_fields 必须是 list")
        elif field_mapping:
            reverse = {v: k for k, v in field_mapping.items()}
            for f in diff_fields:
                if f not in reverse and f != "id":
                    warnings.append(f"diff_fields 中的 '{f}' 在 field_mapping 中找不到对应列")

    status_map = config.get("status_map")
    if status_map and not isinstance(status_map, dict):
        errors.append("status_map 必须是 dict")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }


# ============ 数据规范化辅助 ============

def _normalize_tapd_payload(raw):
    """把不同来源的 TAPD 数据规范化为 list。"""
    if isinstance(raw, dict):
        data = raw.get("data", raw.get("stories", raw.get("records", [])))
        if isinstance(data, dict):
            data = data.get("data", [])
    else:
        data = raw
    if not isinstance(data, list):
        data = [data] if data else []
    return data


def _normalize_sheet_payload(raw):
    """把不同来源的智能表格数据规范化为 list。"""
    if isinstance(raw, dict):
        data = raw.get("records", raw.get("data", []))
        if isinstance(data, dict):
            data = data.get("records", [])
    else:
        data = raw
    if not isinstance(data, list):
        data = [data] if data else []
    return data


def _read_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# ============ 值格式转换 ============

def convert_tapd_to_sheet_value(tapd_val, sheet_col, field_types, workspace_id=None, tapd_id=None, entity_type="stories"):
    """
    将 TAPD 字段值转为智能表格写入格式。

    返回智能表格 API 所需的字段值结构。
    """
    if tapd_val is None or tapd_val == "":
        return ""

    ft = field_types.get(sheet_col, "text")

    if sheet_col == "TAPD_ID":
        # TAPD_ID 必须是带超链接的 URL
        detail_url = _build_tapd_detail_url(workspace_id, tapd_id, entity_type)
        return [{"type": "url", "text": str(tapd_val), "link": detail_url}]

    if sheet_col in ("标题",):
        detail_url = _build_tapd_detail_url(workspace_id, tapd_id, entity_type)
        return [{"type": "url", "text": str(tapd_val), "link": detail_url}]

    if ft == "single_select":
        return [{"text": str(tapd_val)}]

    if ft == "number":
        try:
            num = float(tapd_val)
            if num == int(num):
                num = int(num)
            return num
        except (ValueError, TypeError):
            return str(tapd_val)

    if ft == "date":
        normalized = normalize_date(tapd_val)
        return normalized

    if ft == "user":
        # 企微 USER 字段需要 userid，TAPD owner 是用户名
        # 这里只能传文本，映射需要外部解决
        return str(tapd_val)

    # 默认 TEXT
    return [{"type": "text", "text": str(tapd_val)}]


def _build_tapd_detail_url(workspace_id, tapd_id, entity_type="stories"):
    """构建 TAPD 详情页 URL"""
    if not workspace_id or not tapd_id:
        return ""
    key = entity_type if entity_type in TAPD_URL_TEMPLATES else "stories"
    return TAPD_URL_TEMPLATES[key].format(workspace_id=workspace_id, tapd_id=tapd_id)


# ============ 主入口 ============

def main():
    parser = argparse.ArgumentParser(description="TAPD <-> 企微智能表格双向增量同步引擎")
    parser.add_argument("--action", required=True,
                        choices=["diff", "save-state", "show-state", "reset-state", "validate", "dry-run"],
                        help="操作模式: diff=三向Diff, save-state=保存状态, show-state=查看状态, "
                             "reset-state=清空状态, validate=校验配置, dry-run=预览不写入")
    parser.add_argument("--state-file", required=True,
                        help="同步状态文件路径")
    parser.add_argument("--config", default=None,
                        help="外部配置文件路径；不指定则用内置默认值")
    parser.add_argument("--tapd-data", default=None,
                        help="TAPD 当前数据 JSON 文件路径 (diff/save-state/dry-run 必填)")
    parser.add_argument("--sheet-data", default=None,
                        help="智能表格当前数据 JSON 文件路径 (diff/save-state/dry-run 必填)")
    parser.add_argument("--entity-type", default="stories",
                        help="工作项类型 (默认: stories)。内置 stories/tasks/bugs，其他类型需配 --config")
    parser.add_argument("--conflict-strategy", default="tapd_wins",
                        choices=["tapd_wins", "sheet_wins", "latest_wins", "report_only"],
                        help="冲突解决策略 (默认: tapd_wins)")
    parser.add_argument("--workspace-id", default=None,
                        help="TAPD 项目 ID (save-state 必填)")
    parser.add_argument("--docid", default=None,
                        help="智能表格 docid (save-state 必填)")
    parser.add_argument("--sheet-id", default=None,
                        help="智能表格 sheet_id (save-state 必填)")
    parser.add_argument("--output", default=None,
                        help="输出文件路径，不指定则输出到 stdout")
    parser.add_argument("--extended", action="store_true",
                        help="使用扩展字段映射（全字段同步）")

    args = parser.parse_args()

    # 加载配置
    config = load_config(args.config)

    # 如果使用扩展映射
    if args.extended and not config.get("field_mapping"):
        config = dict(config)  # 浅拷贝
        config["field_mapping"] = EXTENDED_STORY_FIELD_MAPPING
        config["diff_fields"] = EXTENDED_DIFF_FIELDS

    field_mapping, diff_fields, tapd_id_column, status_map, field_types = resolve_mapping(config, args.entity_type)

    # ---- validate ----
    if args.action == "validate":
        result = validate_config(config, args.entity_type)
        output = json.dumps(result, ensure_ascii=False, indent=2)
        if args.output:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(output)
        else:
            print(output)
        sys.exit(0 if result["valid"] else 1)

    # ---- show-state ----
    if args.action == "show-state":
        result = show_state(args.state_file)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    # ---- reset-state ----
    if args.action == "reset-state":
        result = reset_state(args.state_file)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    # ---- diff / dry-run / save-state ----
    if args.action in ("diff", "dry-run", "save-state"):
        if args.action in ("diff", "dry-run") and (not args.tapd_data or not args.sheet_data):
            print(json.dumps({"error": "--tapd-data and --sheet-data are required for diff/dry-run"},
                             ensure_ascii=False))
            sys.exit(1)
        if args.action == "save-state" and (not args.tapd_data or not args.sheet_data):
            print(json.dumps({"error": "--tapd-data and --sheet-data are required for save-state"},
                             ensure_ascii=False))
            sys.exit(1)
        if args.action == "save-state" and (not args.workspace_id or not args.docid):
            print(json.dumps({"error": "--workspace-id and --docid are required for save-state"},
                             ensure_ascii=False))
            sys.exit(1)

    # 加载数据
    tapd_data = _normalize_tapd_payload(_read_json(args.tapd_data)) if args.tapd_data else []
    sheet_data = _normalize_sheet_payload(_read_json(args.sheet_data)) if args.sheet_data else []

    if args.action in ("diff", "dry-run"):
        state = load_state(args.state_file)
        snapshot = state.get("snapshot", {})

        # 如果 state 中有 status_map，合并使用
        if state.get("status_map") and not status_map:
            status_map = state["status_map"]

        tapd_index = build_tapd_index(tapd_data, args.entity_type)
        sheet_by_tapd_id, sheet_by_record_id = build_sheet_index(sheet_data, tapd_id_column)

        diff_result = three_way_diff(
            tapd_index, sheet_by_tapd_id, sheet_by_record_id,
            snapshot, field_mapping, diff_fields, tapd_id_column,
            args.conflict_strategy, status_map, field_types,
        )

        # dry-run 增加预估写入量
        if args.action == "dry-run":
            diff_result["dry_run"] = True
            diff_result["estimated_writes"] = {
                "sheet_creates": len(diff_result["to_create_in_sheet"]),
                "sheet_updates": len(diff_result["to_update_in_sheet"]) + len(diff_result["conflicts"]),
                "tapd_creates": len(diff_result["to_create_in_tapd"]),
                "tapd_updates": len(diff_result["to_update_in_tapd"]),
            }

        output_str = json.dumps(diff_result, ensure_ascii=False, indent=2)
        if args.output:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(output_str)
            print(f"{'Dry-run' if args.action == 'dry-run' else 'Diff'} result written to {args.output}", file=sys.stderr)
        else:
            print(output_str)

    elif args.action == "save-state":
        # 构建同步日志条目
        sync_log_entry = {
            "time": datetime.now(tz=timezone(timedelta(hours=8))).isoformat(),
            "trigger": "manual",
            "total_tapd_records": len(tapd_data),
            "total_sheet_records": len(sheet_data),
        }

        state = save_state(
            args.state_file, tapd_data, sheet_data,
            args.workspace_id, args.entity_type,
            args.docid, args.sheet_id or "sheet_0",
            args.conflict_strategy,
            field_mapping, diff_fields, tapd_id_column,
            status_map, sync_log_entry,
        )

        print(json.dumps({
            "status": "saved",
            "state_file": args.state_file,
            "last_sync_time": state["last_sync_time"],
            "total_records_in_snapshot": len(state.get("snapshot", {})),
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
