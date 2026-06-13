# Star Probe — AI 前沿技术聚合

一个极简的静态网页 + Python 抓取脚本，每天凌晨自动拉取最新的 AI 技术博客、论文、视频、GitHub 项目，并按 “一条一条” 的卡片格式展示，每条包含：

- **标题**
- **来源类型**（blog / paper / repo / video）
- **总结**：技术如何使用、解决什么问题
- **源链接**

## 目录结构

```
star_probe/
├── index.html              # 网页入口
├── assets/
│   ├── style.css
│   └── app.js
├── data/
│   └── feed.json           # 抓取脚本生成
├── scripts/
│   ├── fetch_feed.py       # 主入口
│   ├── sources.py          # 各来源抓取实现
│   ├── summarizer.py       # 可选 LLM 摘要
│   ├── requirements.txt
│   └── run.sh              # cron 调度的入口脚本
├── .env.example            # 环境变量示例
└── crontab.example         # cron 示例
```

## 快速开始

```bash
# 1. 安装依赖（建议用虚拟环境）
python3 -m venv .venv
source .venv/bin/activate
pip install -r scripts/requirements.txt

# 2. （可选）配置 LLM 摘要
cp .env.example .env
# 编辑 .env 填入 OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL
# 不配也能跑，会回退到使用原始 description 作为摘要

# 3. 首次抓取
bash scripts/run.sh

# 4. 启动本地预览（任选其一）
python3 -m http.server 8000
# 然后浏览器打开 http://localhost:8000
```

## 每天凌晨自动更新

参见 `crontab.example`。最常用方式：

```bash
crontab -e
# 加一行（每天 1:00 抓取）
0 1 * * * /media/wangpan/hdd1/0-me/star_probe/scripts/run.sh >> /media/wangpan/hdd1/0-me/star_probe/data/cron.log 2>&1
```

## 自定义来源

编辑 `scripts/sources.py` 顶部的 `SOURCES` 列表，可增加任意 RSS / ArXiv 分类 / YouTube 频道 / GitHub 主题。

## 设计说明

- 前后端完全分离：网页只读 `data/feed.json`，所以**不需要任何后端服务**，扔到 nginx / GitHub Pages / 任何静态托管都能跑。
- 抓取脚本是幂等的：每次重写 `data/feed.json`，并保留最近 N 天的去重历史在 `data/history.json`。
- LLM 摘要可选：兼容 OpenAI / DeepSeek / Moonshot / 本地 Ollama（OpenAI 兼容协议）。
