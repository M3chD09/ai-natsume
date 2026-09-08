# AI Natsume — 四季夏目，桌宠伴侣

一个会陪你的 AI 桌宠：Live2D 角色 + 聊天 + 语音 + 画图。基于 FastAPI、Vue 3 与 Electron。

> **项目定位**：这是一个个人桌宠实验项目，欢迎在遵守模型素材授权声明的前提下进行修改和扩展。

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white" />
  <img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" />
  <img src="https://img.shields.io/badge/Electron-47848F?style=flat-square&logo=electron&logoColor=white" />
  <img src="https://img.shields.io/badge/Live2D-FAAC19?style=flat-square&logoColor=white" />
  <img src="https://img.shields.io/badge/MIT%20License-blue?style=flat-square" />
  <br />
  <a href="https://github.com/M3chD09/ai-natsume/actions/workflows/lint.yml"><img src="https://github.com/M3chD09/ai-natsume/actions/workflows/lint.yml/badge.svg" /></a>
  <a href="https://github.com/M3chD09/ai-natsume/actions/workflows/build.yml"><img src="https://github.com/M3chD09/ai-natsume/actions/workflows/build.yml/badge.svg" /></a>
  <br />
  <a href="https://github.com/M3chD09/ai-natsume/releases"><img src="https://img.shields.io/github/v/release/M3chD09/ai-natsume" /></a>
  <a href="https://github.com/M3chD09/ai-natsume/releases"><img src="https://img.shields.io/github/downloads/M3chD09/ai-natsume/total" /></a>
  <a href="https://github.com/M3chD09/ai-natsume/releases"><img src="https://img.shields.io/github/downloads/M3chD09/ai-natsume/latest/total" /></a>
</p>

![软件截图](assets/screenshot.png)

_软件运行界面示意图。_

## 目录

- [功能](#功能)
- [快速开始](#快速开始)
- [使用指南](#使用指南)
- [键盘快捷键](#键盘快捷键)
- [桌面版（Electron）](#桌面版electron)
- [配置说明](#配置说明)
- [安全与隐私](#安全与隐私)
- [常见问题](#常见问题)
- [许可证](#许可证)
- [开发与贡献](#开发与贡献)

## 功能

- **💬 AI 对话** — 流式聊天，支持 OpenAI 兼容接口 / Google Gemini 等
- **🧚 Live2D 角色** — 6 种表情切换、视线跟随、可拖拽缩放
- **🎤 语音合成** — 角色说话带语音，自动播放、可重播
- **🎨 AI 画图** — 场景拍照 / 自定义画图，支持 OpenAI 兼容接口
- **🎭 个性设定** — 日语 / 中文 两种角色设定，随时切换
- **🧠 长期记忆** — 记住你的偏好与经历，跨会话保持连贯；支持滚动会话摘要与备份导入导出
- **🧩 内置配置下发** — 部分安装包内置共享服务配置，开箱即聊；自定义后可一键恢复内置
- **🖥️ 桌面版** — 透明桌宠常驻桌面，系统托盘一键控制

> **灵感来源**：
>
> - 感谢 [Artemis](https://github.com/momori777/Artemis) 项目提供的思路启发
> - 感谢 B 站作者 [拍拍凌墨染](https://www.bilibili.com/video/BV1gdjB6TEMR) 分享的 Live2D 角色模型 `rlmlr`
>
> 模型仅供学习交流，**禁止二次贩卖**（作者声明）。

## 快速开始

### 方式一：安装包（推荐，无需任何环境）

从 [Releases](https://github.com/M3chD09/ai-natsume/releases) 下载 Windows 安装包（`AI Natsume Setup`），双击安装即可。

安装后桌宠自动启动。第一次使用会**自动弹出配置向导**，跟着提示填好对话服务即可：

1. 在桌宠上点击鼠标右键 → 打开聊天窗口
2. 跟随自动弹出的配置向导，选择服务商 → 填 API Key → 拉取模型
3. 可选：在 **图片 / 语音** 选项卡配置画图和语音（不配置也能聊天）

> 部分安装包内置了共享服务配置（preset）：首次启动即可直接对话。想换成自己的接口，在设置页正常填写即可——各选项卡顶部的徽章会显示当前配置来源（内置 / 自定义），自定义后随时可点「恢复内置」切回。

### 方式二：源码运行（需要 Python）

```bash
# 1. 安装依赖
uv sync

# 2. 启动（启动后浏览器自动打开 http://localhost:8766）
uv run python run.py
```

首次使用会自动弹出**配置向导**，按引导填好对话服务的 API Key 即可；也可点击网页右上角 **⚙️ 设置** 手动配置。

### 常用选项

```bash
uv run python run.py --port 9000          # 自定义端口
uv run python run.py --no-browser         # 不自动打开浏览器
uv run python run.py --config my.yaml     # 指定配置文件
```

## 使用指南

- **聊天**：输入框输入消息，`Enter` 发送，`Shift+Enter` 换行
- **切换表情**：键盘 `0-6` 或点击下方表情栏
- **AI 自动发图**：开启后，聊到相关话题时夏目会主动"拍照"
- **手动画图**：点击 **📸** 按钮，选场景或输入描述
- **个性设定**：点击 **🎭** 按钮，切换性格（日语 / 中文）
- **重新开始**：点击 🗑 清空对话
- **配置来源**：设置页对话 / 图片 / 语音选项卡顶部显示当前 Key 来源（内置服务 / 自定义接口），自定义配置时出现「恢复内置」按钮
- **连接诊断**：启动后后台检测已配置的服务，连接异常会在聊天里提示具体原因

> 所有运行时数据统一存放在数据目录下：开发版默认 `data/`（可通过 `config.yaml` 的 `data_dir` 或 `NATSUME_DATA_DIR` 自定义），打包版为 `%APPDATA%/AI Natsume/`。该目录包含 `settings.json`、`chat.db`、`images/`、`logs/`；API Key 由系统凭据存储管理，不写入 `settings.json`。设置下次启动自动加载，也可通过 `config.yaml` 或 `NATSUME_*` 环境变量配置（见 [config.example.yaml](config.example.yaml)）。

## 键盘快捷键

| 按键          | 功能         |
| ------------- | ------------ |
| `0`           | 恢复默认表情 |
| `1-6`         | 切换表情     |
| `Enter`       | 发送消息     |
| `Shift+Enter` | 换行         |

## 桌面版（Electron）

```bash
# 开发模式（Vite 热更新，推荐）
npm install
npm run dev

# 运行构建产物（需先 npm run build 生成 dist/frontend；后端由 Electron 自动拉起）
npm install
npm run build
npm start
```

> `npm start` 走后端静态托管，依赖 `dist/frontend` 已存在；若后端未打包则自动回退到 Python 开发模式（`uv sync` 后 `.venv` 存在即可），不需要手动 `uv run`。

## 配置说明

| 配置       | 说明                                                            |
| ---------- | --------------------------------------------------------------- |
| `data_dir` | 开发模式数据目录（默认 `data/`；支持相对/绝对路径；打包版忽略） |
| `llm`      | 对话模型（OpenAI 兼容格式）                                     |
| `image`    | 图像生成（DALL-E / Agnes 等；`auto_image` 为其嵌套节）          |
| `tts`      | 语音合成（OpenAI 兼容格式）                                     |
| `server`   | 服务端口、前端静态目录；监听非本机地址时必须配置 `auth_token`   |
| `preset`   | 内置配置下发 URL（可选；环境变量 `NATSUME_PRESET_URL`）         |
| `logging`  | 日志级别 / 是否写日志文件 / LLM 请求响应详情开关                |
| `memory`   | 长期记忆（开关、检索方式、注入条数、提取与摘要阈值）            |

所有配置项都可用 `NATSUME_*` 环境变量覆盖：

```bash
NATSUME_LLM_API_KEY=sk-xxx NATSUME_LLM_BASE_URL=http://localhost:8080/v1 uv run python run.py
```

## 安全与隐私

- 默认只监听 `127.0.0.1`，适合桌面端本机使用。若将 `server.host` 改为局域网或公网地址，必须同时设置 `server.auth_token` 或 `NATSUME_SERVER_AUTH_TOKEN`。
- 聊天记录、图片和日志保存在本地数据目录；删除数据目录即可清除本地记录。日志默认不记录用户消息、提示词或工具参数。
- API Key 使用操作系统凭据存储，不写入 `settings.json`。不要把数据目录、日志或配置备份公开分享。
- 内置共享 Key 只缓存在数据目录（`preset_cache.json`），不写入 `settings.json` 或系统凭据存储；换成自己的 Key 后，该服务的接口地址与模型等配置才会正常持久化。
- 图片和模型列表请求只应指向可信的服务商地址；不要把不可信 URL 交给后端代请求。

## 常见问题

- **聊天提示"请检查 API Key 配置"**：在设置页确认 LLM 的 API 地址和 Key 填对了，且账户有额度。
- **启动后提示「XX服务连接异常」**：到设置页查看对应服务的错误提示，按提示检查网络或接口；想切回内置服务可点该选项卡的「恢复内置」。
- **角色不说话/不画图**：可能未配置对应的 TTS / 图片 API，去设置页补齐即可。
- **错误发生在哪里？** 数据目录下 `logs/` 有日志文件（开发版 `data/logs/`，打包版 `%APPDATA%/AI Natsume/logs/`）。分享日志前请确认没有手动开启内容日志，也不要公开 API 地址中的凭据或其他私人信息。

## 许可证

MIT License — 详见 [LICENSE](LICENSE)。

## 开发与贡献

想改代码、加功能或参与开发？请看 **[开发者指南](docs/DEVELOPMENT.md)**。
