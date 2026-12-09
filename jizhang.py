# -*- coding: utf-8 -*-
"""
记账搭子 —— 一句话记账 Web 应用（Streamlit + SQLite）
对应课程设计：方向6「记账搭子」
功能：
  1. 一句话记账：输入"昨天打车32"，AI/规则拆解出 金额 + 类别 + 日期
  2. 明细管理：查看 / 删除流水
  3. 月度简报：按类别统计 + 柱状图 + 结余提示
AI 介入点：parse_by_llm()  —— 大模型负责自然语言拆解（角色：信息抽取；防幻觉：只输出结构化JSON）
降级方案：parse_by_rule()  —— 无 API Key 时用规则引擎演示，保证可跑
"""
import sqlite3
import re
import json
from datetime import date, datetime, timedelta
import streamlit as st

DB = "account.db"

# ---------------- 数据层：SQLite ----------------
def init_db():
    conn = sqlite3.connect(DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS bills(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        done_date TEXT, amount REAL, category TEXT, note TEXT, raw TEXT
    )""")
    conn.commit()
    conn.close()

def add_bill(d, amount, cat, note, raw):
    conn = sqlite3.connect(DB)
    conn.execute("INSERT INTO bills(done_date,amount,category,note,raw) VALUES(?,?,?,?,?)",
                 (d, amount, cat, note, raw))
    conn.commit()
    conn.close()

def all_bills():
    conn = sqlite3.connect(DB)
    rows = conn.execute("SELECT id,done_date,amount,category,note FROM bills ORDER BY done_date DESC,id DESC").fetchall()
    conn.close()
    return rows

def del_bill(bid):
    conn = sqlite3.connect(DB)
    conn.execute("DELETE FROM bills WHERE id=?", (bid,))
    conn.commit()
    conn.close()

# ---------------- AI 层：自然语言拆解 ----------------
CATS = {
    "餐饮": ["吃", "饭", "餐", "外卖", "奶茶", "咖啡", "早餐", "午餐", "晚餐", "食堂", "火锅", "烧烤"],
    "交通": ["打车", "地铁", "公交", "车", "滴滴", "高铁", "机票", "加油", "停车"],
    "购物": ["买", "购", "衣服", "鞋", "超市", "快递", "拼多多", "淘宝", "京东"],
    "娱乐": ["电影", "游戏", "唱歌", "ktv", "旅游", "玩", "演出", "会员"],
    "学习": ["书", "教材", "网课", "培训", "文具", "打印", "考试"],
    "居住": ["房租", "水电", "电费", "话费", "宽带", "物业"],
}

def parse_by_rule(text):
    """规则引擎降级方案：从一句话里抽 金额 + 类别 + 日期"""
    # 金额：抓数字（支持 32 / 32.5 / 32元）
    m = re.search(r"(\d+(?:\.\d+)?)", text)
    amount = float(m.group(1)) if m else 0.0
    # 类别：关键词命中
    cat = "其他"
    for c, kws in CATS.items():
        if any(k in text for k in kws):
            cat = c
            break
    # 日期：今天/昨天/前天 -> 具体日期
    today = date.today()
    if "前天" in text:
        d = today - timedelta(days=2)
    elif "昨天" in text:
        d = today - timedelta(days=1)
    else:
        d = today
    return {"amount": amount, "category": cat, "done_date": d.isoformat(), "note": text}

def parse_by_llm(text):
    """AI 介入点：调用 GLM-4 做信息抽取。
    角色：自然语言理解/结构化抽取；上下文：当前日期 + 类别枚举；
    工具调用：让模型只返回 JSON，不做金额计算（防幻觉）。
    无 API Key 时自动降级到规则引擎。"""
    import os
    api_key = os.environ.get("GLM_API_KEY")
    if not api_key:
        return parse_by_rule(text), "(规则引擎演示 · 未配置GLM_API_KEY)"
    try:
        import requests
        prompt = f"""你是记账信息抽取助手。今天是{date.today().isoformat()}。
从用户这句话里抽取：金额amount(数字)、类别category(餐饮/交通/购物/娱乐/学习/居住/其他)、
日期done_date(YYYY-MM-DD，"昨天""前天"要换算)。只返回JSON，不要解释。
句子：{text}"""
        r = requests.post(
            "https://open.bigmodel.cn/api/paas/v4/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"model": "glm-4", "messages": [{"role": "user", "content": prompt}]},
            timeout=15)
        content = r.json()["choices"][0]["message"]["content"]
        data = json.loads(re.search(r"\{.*\}", content, re.S).group())
        return {"amount": float(data.get("amount", 0)),
                "category": data.get("category", "其他"),
                "done_date": data.get("done_date", date.today().isoformat()),
                "note": text}, "(GLM-4 抽取)"
    except Exception as e:
        return parse_by_rule(text), f"(调用失败降级规则:{e})"

# ---------------- 前端：Streamlit ----------------
def main():
    init_db()
    st.set_page_config(page_title="记账搭子", page_icon="💰")
    st.title("💰 记账搭子")
    st.caption("一句话记账 · AI 自动拆金额与类别 · 月底出简报")

    tab1, tab2, tab3 = st.tabs(["✍️ 记一笔", "📒 流水明细", "📊 月度简报"])

    with tab1:
        st.subheader("记一笔")
        text = st.text_input("用一句话描述，比如：昨天打车32 / 今天中午外卖25.5",
                             placeholder="昨天打车32")
        if st.button("记下来", type="primary") and text.strip():
            data, src = parse_by_llm(text.strip())
            add_bill(data["done_date"], data["amount"], data["category"], data["note"], text)
            st.success(f"已记录：{data['done_date']} · {data['category']} · ¥{data['amount']}  {src}")

    with tab2:
        st.subheader("流水明细")
        rows = all_bills()
        if not rows:
            st.info("还没有记录，去「记一笔」试试～")
        else:
            total = 0.0
            for bid, d, amt, cat, note in rows:
                total += amt
                c1, c2, c3, c4, c5 = st.columns([2, 1.5, 1.5, 3, 1])
                c1.write(d)
                c2.write(cat)
                c3.write(f"¥{amt}")
                c4.caption(note)
                if c5.button("删", key=bid):
                    del_bill(bid)
                    st.rerun()
            st.markdown(f"**合计：¥{total:.2f}**")

    with tab3:
        st.subheader("月度简报")
        rows = all_bills()
        if not rows:
            st.info("暂无数据")
        else:
            agg = {}
            for _, _, amt, cat, _ in rows:
                agg[cat] = agg.get(cat, 0) + amt
            st.bar_chart(agg)
            total = sum(agg.values())
            top = max(agg, key=agg.get)
            st.metric("总支出", f"¥{total:.2f}")
            st.write(f"本月花得最多的是 **{top}**（¥{agg[top]:.2f}），占比 {agg[top]/total*100:.0f}%。")
            if total > 0:
                st.progress(min(agg[top]/total, 1.0))

if __name__ == "__main__":
    main()