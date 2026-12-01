# ConvertDocWeb

一个面向日常办公与课件处理的在线文档转换 Web 应用。打开网页即可上传转换，无需登录，临时文件仅用于当次转换，下载完成或超过保留时间（默认 30 分钟）后自动清理。

## 支持的转换功能

共支持 **7 种** 常用文档与图片转换：

| 转换类型 | 输入格式 | 输出格式 | 主要选项与限制 |
|---|---|---|---|
| **PDF → Word** | `.pdf` | `.docx` | 单文件 ≤ 50 MB，最多 10 个排队；支持指定页码（如 `1-3,5`）；支持自动 / 可编辑文字 / 按页贴图 / 扫描件 OCR 模式 |
| **PPT → 图片** | `.ppt` / `.pptx` | `.jpg` / `.png` / `.zip` | 单文件 ≤ 100 MB，最多 10 个排队；支持指定页码、标准/高清清晰度、包含隐藏页、拼成长图 |
| **图片 → PPT** | `.jpg` / `.jpeg` / `.png` / `.webp` | `.pptx` | 单张 ≤ 20 MB，一次最多 50 张；支持 `16:9` / `4:3`、完整留白/铺满裁切、每页 1/2/4 张、封面标题与文件名作页标题 |
| **Word → PDF** | `.doc` / `.docx` | `.pdf` | 单文件 ≤ 100 MB，最多 10 个排队 |
| **PPT → PDF** | `.ppt` / `.pptx` | `.pdf` | 单文件 ≤ 100 MB，最多 10 个排队；支持指定页码、包含隐藏页 |
| **PDF → 图片** | `.pdf` | `.jpg` / `.png` / `.zip` | 单文件 ≤ 50 MB，最多 10 个排队；支持指定页码、标准/高清清晰度、拼成长图 |
| **图片 → PDF** | `.jpg` / `.jpeg` / `.png` / `.webp` | `.pdf` | 单张 ≤ 20 MB，一次最多 50 张 |

### 其他特性

- **批量排队与取消**：多文件按顺序在后台 Worker 中处理（基于 SQLite 任务队列），支持查看排队数、进度与取消任务。
- **预览与示例试用**：转换结果支持先预览再下载，并内置示例文件可直接试用。
- **安全与清理**：单次任务超时 180 秒；临时上传和产物文件在下载后或超过 30 分钟自动删除。

## 技术栈

- **前端**：React 19 + TypeScript + Vite（`apps/web`）
- **后端**：FastAPI + Uvicorn + SQLite（`apps/api`）
- **转换引擎**：`pdf2docx`、`PyMuPDF (fitz)`、`python-pptx`、`Pillow`、`LibreOffice`、`Tesseract OCR`

## 目录结构

```text
.
├── apps/
│   ├── api/                # FastAPI 后端、转换引擎与单元测试
│   └── web/                # React + Vite 前端
├── docker/
│   └── Dockerfile          # 多阶段构建（前端构建 + Python/LibreOffice/Tesseract 运行环境）
└── docker-compose.yml      # 一键编排配置
```

---

## 部署方式

### 方式一：Docker Compose 一键部署（推荐）

需要已安装 Docker 和 Docker Compose。

```bash
git clone git@github.com:Liquid-MS/convertDocWeb.git
cd convertDocWeb
docker compose up -d --build
```

启动后访问：`http://localhost:8000`

健康检查：`http://localhost:8000/api/health`（返回 `{"ok": true, "ppt": true, "ocr": true}` 说明后端、LibreOffice 和 OCR 均已就绪）。

停止服务：

```bash
docker compose down
```

> **提示**：`docker/Dockerfile` 默认配置了 Docker Desktop 代理地址 `http://http.docker.internal:3128` 与阿里云 Debian 镜像源。如果在无代理的 Linux 服务器上构建导致 `apt-get` 失败，可先移除 `Dockerfile` 中写入 `/etc/apt/apt.conf.d/99proxy` 的那一行再重新构建。

---

### 方式二：本地开发 / 裸机部署

#### 1. 安装系统依赖

- **Python 3.12+**、**Node.js 22+**
- **LibreOffice**（用于 PPT / Word 转换）
- **Tesseract OCR + 中文语言包**（可选，用于扫描版 PDF 的 OCR 转 Word）

macOS（Homebrew）：

```bash
brew install --cask libreoffice
brew install tesseract tesseract-lang
```

Ubuntu / Debian：

```bash
sudo apt-get update
sudo apt-get install -y libreoffice fonts-noto-cjk tesseract-ocr tesseract-ocr-chi-sim tesseract-ocr-eng
```

#### 2. 启动后端

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r apps/api/requirements.txt

cd apps/api
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

#### 3. 启动前端

新开一个终端：

```bash
cd apps/web
npm ci
npm run dev
```

开发模式访问 `http://localhost:5173`（Vite 已配置将 `/api` 代理到 `http://127.0.0.1:8000`）。

#### 4. 生产静态构建（单端口托管）

构建前端产物后，FastAPI 会自动托管 `apps/web/dist`，只需启动后端即可通过 `8000` 端口访问完整应用：

```bash
cd apps/web
npm ci && npm run build

cd ../api
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

## 环境变量

| 变量名 | 默认值 | 说明 |
|---|---|---|
| `DATA_DIR` | `./data`（Docker 中为 `/data`） | 任务数据库与临时文件存储目录 |
| `STATIC_DIR` | `./apps/web/dist` | 前端构建产物目录 |
| `SOFFICE_PATH` | 自动探测 | 自定义 LibreOffice `soffice` 可执行文件路径 |
| `TESSERACT_PATH` | 自动探测 | 自定义 `tesseract` 可执行文件路径 |

## 运行后端测试

```bash
source .venv/bin/activate
cd apps/api
python -m unittest discover -s tests
```
