# Edge-TTS Voice Studio · 微软免费语音 & 阿里云百炼有声书工作台

> **免费微软 Edge-TTS（免 Key、300+ 在线神经音色）+ 阿里云百炼声音复刻（Qwen-Audio-3.1 / CosyVoice）+ 微软 Azure 官方 SSML** 三引擎本地语音合成工作台。基于 FastAPI + 原生 HTML/CSS/JS 构建，零前端构建步骤，开箱即用。

集成了三大引擎：
- **微软 Edge-TTS（免费免 Key，启动即用）**：通过社区 `edge-tts` 调用微软在线神经语音（可实时同步 300+ 音色，含晓晓、云希、云健、粤语、东北话、陕西话等），适合零成本试听与有声书草稿。
- **阿里云百炼（DashScope）**：Qwen-Audio-3.1-TTS / CosyVoice v2·v3·v3.5，支持**本地音频直传声音复刻（免 OSS）**、`instruction` 自然语言控语调/方言、以及 `[excited]` / `[whispers]` 等行内情感与拟声标签。
- **微软 Azure AI Speech（官方 API）**：通过 REST + SSML 调用官方神经语音，支持 `mstts:express-as` 情绪风格（耳语、轻松叙事、悲伤、恐惧、严肃等）与强度调节，同时兼容国际版与中国区端点。

---

## 核心功能

- **音色克隆与云端管理（百炼）**
  - 支持直接拖拽/上传本地 `WAV / MP3 / M4A`（走 Base64 Data URI，无需开通 OSS），或填写公网 URL。
  - 上传前自动校验大小（<10MB）、采样率、声道与时长；若本机安装了 `ffmpeg`，支持一键转码为 `24kHz / 16bit / 单声道 WAV`。
  - 创建后自动轮询 `DEPLOYING → OK` 状态，支持云端列表同步、模型绑定记忆与删除管理。
- **短文本合成与精调**
  - 支持 9 个模型切换、系统音色搜索、云端复刻音色一键选用（自动匹配绑定模型），以及**手动输入任意官方新增 Voice ID**。
  - 支持语速（`rate`）、音调（`pitch`）、音量（`volume`）、自然语言指令（`instruction`）、21 个快捷情感/拟声标签，或 Azure SSML 情绪风格与强度。
- **长文本有声书任务（核心亮点）**
  - 支持粘贴文本或上传 UTF-8 / GBK 的 `.txt` / `.md` 文件，按段落→句子→逗号智能分片（规避单次 20,000 字符上限与 23 秒空闲超时）。
  - **费用预估**：按不同平台真实计费规则估算（百炼 1 汉字 ≈ 2 字符；Azure 1 汉字 = 1 字符；Edge-TTS 免费 `¥0.00`），并支持参考余额超额预警。
  - **长文本即时试听**：在长文本页可直接**选中一段文字**，或点击分片预览表中任意一片的「试听」按钮，结合当前模型、音色、语速、音调、音量与全局指令/情绪风格即时试听。
  - **断点续传与单段重跑**：每片独立落盘并记录在 `data/jobs/<job_id>/manifest.json`，支持暂停、断点继续（自动跳过已完成片段不重复计费）、单段编辑重跑与手动/自动合并（WAV 支持纯 Python 无损拼接 + 自定义段间静音）。
- **内置模型对比与选型指南**
  - 右上角「模型对比」弹窗与下拉框实时能力标签，清晰标注各模型定位、计费方式、系统音色与情感能力差异，并支持一键选用。
- **护眼黑夜模式开关**
  - 右上角支持一键切换 **护眼黑夜 / 明亮模式**（采用暖棕炭黑底 + 低饱和度琥珀黄、暖橙、鼠尾草绿配色，适合夜间长时间校对小说与配音）。
  - 主题独立保存在 `localStorage`（清空凭据不会重置主题），首次访问自动跟随系统深色偏好并防止白屏闪烁，同时通过 `color-scheme: dark` 适配原生 `<audio>` 播放器与滚动条。

---

## 模型与计费参考

| 引擎 / 模型 | 定位 | 系统音色 | 复刻 | 指令 / 情绪 | 参考计费 |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `qwen-audio-3.1-tts-plus` | 旗舰有声书 | ✅ | ✅ | 指令 + 标签 | 1.4 元 / 万字符（北京原价） |
| `qwen-audio-3.1-tts-flash` | 实时低延迟 | ✅ | ✅ | 指令 + 标签 | 按 Token（输入 1.5 元 / 输出 12 元 / 百万 Token） |
| `cosyvoice-v3.5-plus` | 克隆升级旗舰 | ❌ | ✅ | 指令 | 1.5 元 / 万字符 |
| `cosyvoice-v3.5-flash` | 克隆升级轻量 | ❌ | ✅ | 指令 | 0.8 元 / 万字符 |
| `cosyvoice-v3-flash` | 丰富系统音色 | ✅ | ✅ | 部分支持 | 1.0 元 / 万字符 |
| `cosyvoice-v3-plus` | v3 高品质 | ✅ | ✅ | 部分支持 | 2.0 元 / 万字符 |
| `cosyvoice-v2` | 经典兼容 | ✅ | ✅ | ❌ | 2.0 元 / 万字符 |
| `edge-tts-neural` | 微软在线免费 | ✅（300+） | ❌ | 仅语速/音高/音量 | **完全免费（免 Key）** |
| `azure-speech-neural` | 微软官方 API | ✅（300+） | ❌ | SSML 情绪风格 | F0 每月 50 万字符免费；超出约 ¥0.95/万字符或 \$15/百万字符 |

> 以上价格整理自各平台公开文档，实际计费、地域差异与免费额度请以对应控制台实时账单为准。

---

## 快速开始

### 环境要求
- Python `3.10+`（推荐 `3.11`）
- 可选：`ffmpeg`（仅用于音频自动转码及 MP3 段间插入静音合并；未安装时 WAV 无损拼接与 MP3 帧拼接仍可正常工作）

### 方式一：一键启动脚本

- **Windows**：双击或运行 `start.bat`
- **macOS / Linux**：
  ```bash
  chmod +x start.sh
  ./start.sh
  ```

启动脚本会优先检测当前可用的 Python 环境：若依赖已安装则直接启动；否则自动创建本地虚拟环境 `.venv` 并安装 `requirements.txt`，随后在 `http://127.0.0.1:8000` 启动服务。

如需修改默认端口，可在启动前设置 `PORT` 环境变量（例如 Windows 下 `set PORT=8001 && start.bat`，macOS/Linux 下 `PORT=8001 ./start.sh`）。

### 方式二：手动启动

```bash
git clone https://github.com/zjlilil/edge-tts-voice-studio.git
cd edge-tts-voice-studio
python -m pip install -r requirements.txt
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

然后用浏览器打开：`http://127.0.0.1:8000`

---

## 密钥配置（任选其一）

1. **网页端配置（推荐）**：打开页面后点击右上角 **「连接设置」** 填写，凭据仅保存在当前浏览器的 `localStorage` 中。
2. **本地 `.env` 文件**：复制 `.env.example` 为 `.env` 并填写：
   - `DASHSCOPE_API_KEY`：前往 [阿里云百炼控制台](https://bailian.console.aliyun.com) 创建（仅使用 Edge-TTS 或 Azure 时可留空）。
   - `AZURE_SPEECH_KEY` / `AZURE_SPEECH_REGION`：可选，使用微软官方 Azure 语音服务时填写（国际版如 `eastasia` / `eastus`，中国区如 `chinaeast2` 会自动切换 `.azure.cn` 端点）。
   - **Edge-TTS 无需任何密钥**，启动后即可直接试用。

---

## 项目结构

```text
edge-tts-voice-studio/
├── app.py                    # FastAPI 后端服务与任务调度
├── dashscope_service.py      # 阿里云百炼 SDK 2.x 封装（克隆 + TTS）
├── microsoft_tts_service.py  # 微软 Edge-TTS 与 Azure Speech REST 封装
├── voices_catalog.py         # 模型目录、系统音色库、标签与预设指令
├── text_splitter.py          # 长文本智能分片与多引擎费用估算
├── audio_utils.py            # 音频格式检测、ffmpeg 可选转码与无损合并
├── job_store.py              # 断点续传任务持久化存储
├── static/                   # 原生 HTML/CSS/JS 前端界面（含明亮与护眼黑夜双主题）
├── .env.example              # 环境变量示例
├── .gitattributes            # 统一 .bat (CRLF) 与 .sh (LF) 换行规范
├── requirements.txt          # Python 依赖
├── start.bat / start.sh      # 跨平台一键启动脚本
├── CHANGELOG.md              # 版本变更记录
└── LICENSE                   # MIT 许可协议
```

---

## 常见问题

- **启动时报错 `[Errno 10048]` 端口 `8000` 被占用**：通常是因为后台已经有一个正在运行的实例，关闭重复的命令行窗口或直接访问 `http://127.0.0.1:8000` 即可；也可以通过 `PORT=8001` 换端口启动。
- **更新代码后页面样式/按钮未刷新**：按 `Ctrl + F5` 强制刷新清除静态资源缓存。
- **Azure 门户登录报错“所选的用户帐户在租户 Microsoft Services 中不存在”**：个人微软账号首次使用 Azure 时需先通过 [Azure 免费注册入口](https://azure.microsoft.com/zh-cn/free/) 初始化订阅目录，再进入门户创建 Speech（Free F0）资源。

---

## 安全与合规提示

- **仅限本地使用**：服务默认监听 `127.0.0.1:8000`，不含登录鉴权，请勿直接暴露至公网。
- **隐私保护**：`.gitignore` 已默认忽略 `.env`、`data/`（任务音频与复刻记录）和 `novels/`；分享截图或提交 Issue 前请注意脱敏 API Key 与个人文本。
- **声音复刻授权**：请仅使用本人或已获得明确授权的音频进行声音复刻。
- **关于 `edge-tts`**：该项目依赖非官方社区库 `edge-tts` 访问微软 Edge 在线朗读服务，不保证长期可用性与 SLA，仅供个人学习、测试与非商业草稿试听；生产或商业用途请使用阿里云百炼或微软官方 Azure AI Speech API。

---

## License

[MIT License](./LICENSE) © 2026 zjlilil
