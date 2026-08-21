# moviedb
 
 <p align="center">
   <a href="https://linux.do"><img src="https://img.shields.io/badge/LINUX%20DO-Community-blue?style=flat-square" alt="LINUX DO"></a>
   <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-amber?style=flat-square" alt="License"></a>
 </p>

> 个人学术研究与影视元数据本地整理 CLI 工具，基于 JavDB App JSON API 与 AI Agent 工具底座设计。

---

## 📖 项目简介

`moviedb` 是一个专注于 **JavDB 原生 App JSON API** 的轻量、高效命令行（CLI）工具。

它直接对接官方 App 原生接口并实现动态签名算法（`jdsignature`），**无需解析网页 HTML，彻底避开 Cloudflare 5 秒盾与反爬拦截**。可用于本地媒体库（Emby / Jellyfin）元数据与 NFO 刮削、影片/演员查询，也可作为 **AI Agent 的底层工具（Tool Calling / MCP）** 提供毫秒级的结构化数据。

---

## ⚡ 提供的功能

1. **番号与元数据检索**：支持番号、演员、关键词搜索，提取发售日、评分、导演、系列、完整演员列表与高清样图。
2. **演员档案与合作挖掘**：查询演员三围、别名、生日，联动 Gfriends 自动补齐高清头像，支持双演员合作作品（Co-star）交叉检索。
3. **磁力链接清洗与在线播放**：智能提取并清洗磁力链接（标注中字/HD），自动解析 MissAV 等主流在线播放源。
4. **媒体库 NFO 刮削**：生成符合 Kodi / Emby / Jellyfin 规范的标准 `.nfo` 元数据文件。
5. **AI Agent / 机器友好**：所有命令均支持 `--json` 输出，可无缝作为 Function Calling 工具接入各类大模型。

---

## 🛠️ 使用方式

### 1. 安装

```bash
git clone https://github.com/Hoodouni/moviedb.git
cd moviedb
uv venv .venv
source .venv/bin/activate
uv pip install -e .
```

### 2. 账号与登录配置

部分高级功能（如磁力链接解析、个人片单、收藏演员）需要登录 JavDB 账号：

```bash
# 方式 A：命令行登录（凭据安全保存在本地 ~/.config/moviedb/auth.json）
export JAVDB_USER='你的账号或邮箱'
export JAVDB_PASS='你的密码'
moviedb login

# 方式 B：无登录模式（基础搜索、影片详情、演员档案等命令无需登录即可直接使用）
```

### 3. 常用 CLI 命令

```bash
# 1. 搜索番号或演员
moviedb search SSIS-123

# 2. 查询影片详情（原题、发售日、演员、样图）
moviedb movie get SSIS-123

# 3. 获取高清样图与直链 (JSON 模式，适合脚本/Agent 解析)
moviedb movie get SSIS-123 --json

# 4. 获取清洗后的磁力链接（需登录）
moviedb movie magnets SSIS-123

# 5. 获取在线播放解析源（MissAV 等）
moviedb movie missav SSIS-123

# 6. 查询演员档案与 Gfriends 高清头像
moviedb actor get "三上悠亚"

# 7. 查询两位演员的合作作品 (Co-star)
moviedb works --actor "三上悠亚" --actor "相泽南" --co-star

# 8. 查看年度 TOP250 排行榜
moviedb top --year 2025

# 9. 查看我收藏的演员（需登录）
moviedb collected-actors
```

### 4. 作为 AI Agent 工具调用

所有命令均支持 `--json` 输出，可直接在 Python 或大模型 Tool 中调用：

```python
import subprocess, json

def get_movie_info(code: str) -> dict:
    cmd = ["moviedb", "movie", "get", code, "--json"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    return json.loads(res.stdout)
```

---

## 🗺️ 未来发展路线

- [ ] **原生 MCP (Model Context Protocol) 支持**：提供 `moviedb mcp` 作为 Claude Desktop / Cursor 的标准上下文工具。
- [ ] **Docker 容器化**：提供一键在 NAS 及 Linux 服务器运行的轻量 CLI 镜像。
- [ ] **本地媒体库自动监听与重命名刮削**：监听下载文件夹，自动重命名、下载海报并生成 NFO。
- [ ] **字幕库自动匹配下载**：整合字幕源，提供磁链与外挂字幕的一站式匹配。

---

## 🤝 鸣谢 (Acknowledgements)

- 感谢 [LINUX DO](https://linux.do) 社区及各位佬友的技术交流与灵感支持。

---

## 📄 开源协议

本项目采用 [MIT License](LICENSE) 协议开源。
