# -*- coding: utf-8 -*-
"""清洗作者单位：去掉城市/省份/国家与邮编，只保留机构名。

万方给出的单位形如：
    北京信息科技大学智能信息处理研究所 北京 100192
    湖南大学 计算机学院,湖南 长沙 410082
    湖南工商大学前沿交叉学院 长沙 中国 长沙理工大学… 长沙 中国 湘潭大学计算机学院

做法：按 `;` 分段、按空白/逗号切词；**任何位置**的邮编、省市名、国名都直接丢弃。
是否地名完全查词表判定，且只匹配「独立成词」的情形，因此
「北京大学」「长沙理工大学」「中国科学院计算技术研究所」「计算机学院」
这类包含地名但本身是机构名的词不会被误删。
"""
import re

PROVINCES = {
    "北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林", "黑龙江",
    "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南",
    "广东", "海南", "四川", "贵州", "云南", "陕西", "甘肃", "青海", "台湾",
    "内蒙古", "广西", "西藏", "宁夏", "新疆", "香港", "澳门",
}

CITIES = {
    "南京", "苏州", "无锡", "常州", "扬州", "镇江", "泰州", "盐城", "淮安",
    "连云港", "宿迁", "徐州", "南通", "杭州", "宁波", "温州", "嘉兴", "湖州",
    "绍兴", "金华", "台州", "合肥", "芜湖", "蚌埠", "安庆", "马鞍山", "福州",
    "厦门", "泉州", "漳州", "南昌", "九江", "赣州", "上饶", "济南", "青岛",
    "烟台", "潍坊", "淄博", "临沂", "济宁", "泰安", "威海", "郑州", "洛阳",
    "开封", "新乡", "南阳", "武汉", "宜昌", "襄阳", "长沙", "株洲", "湘潭",
    "衡阳", "广州", "深圳", "珠海", "东莞", "佛山", "中山", "惠州", "汕头",
    "南宁", "桂林", "柳州", "海口", "三亚", "成都", "绵阳", "德阳", "宜宾",
    "贵阳", "遵义", "昆明", "曲靖", "拉萨", "西安", "咸阳", "宝鸡", "天水",
    "兰州", "西宁", "银川", "乌鲁木齐", "呼和浩特", "包头", "沈阳", "大连",
    "鞍山", "抚顺", "锦州", "长春", "哈尔滨", "大庆", "齐齐哈尔", "石家庄",
    "唐山", "保定", "秦皇岛", "邯郸", "太原", "大同", "昆山", "江宁", "廊坊",
}

COUNTRY = {
    "中国", "英国", "美国", "加拿大", "澳大利亚", "日本", "韩国", "新加坡",
    "德国", "法国", "荷兰", "瑞士", "瑞典", "意大利", "西班牙", "俄罗斯",
}

PLACES = PROVINCES | CITIES | COUNTRY

POSTCODE = re.compile(r"^\d{6}$")
# 国外邮编：EX4 / 4QF / H3G1M8 等
FOREIGN_POST = re.compile(r"^[A-Z]{1,2}\d[A-Z\d]{1,5}$|^\d[A-Z]{2}$")


def _is_place(tok):
    """独立成词的地名；带「省/市」后缀的也认。"""
    t = tok.strip()
    if not t:
        return False
    if t in PLACES:
        return True
    if len(t) > 2 and t.endswith(("省", "市")) and t[:-1] in PLACES:
        return True
    # 「青海西宁」「江苏苏州」这类省市连写
    if len(t) == 4 and t[:2] in PLACES and t[2:] in PLACES:
        return True
    return False


def _is_postcode(tok):
    t = tok.strip()
    return bool(POSTCODE.match(t) or FOREIGN_POST.match(t))


def clean_affiliation(text):
    if not text:
        return ""
    # 邮编可能粘连在文字后（如「中国100195」），先切开
    text = re.sub(r"(?<!\d)(\d{6})(?!\d)", r" \1 ", text)

    out_segs, seen = [], set()
    for seg in re.split(r"[;；]", text):
        kept = []
        for tok in re.split(r"[\s,，、]+", seg):
            tok = tok.strip(" .。")
            if not tok:
                continue
            if _is_postcode(tok) or _is_place(tok):
                continue
            if len(tok) >= 5 and tok in seen:      # 重复机构只留一次
                continue
            kept.append(tok)
            if len(tok) >= 5:
                seen.add(tok)
        if kept:
            s = " ".join(kept)
            if s not in out_segs:
                out_segs.append(s)
    return ";".join(out_segs)
