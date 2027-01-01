# GeoRAG Desktop

面向地理信息科学教学与研究的 Windows 桌面知识库。导入本机文档后，可以在对话里查找原文、核对出处，也可以管理模拟地质灾害案例、评估检索效果和整理研究资料。

## 如何启动

当前版本为 **1.0.0-rc.5 测试版**，适用于 Windows x64，需要 Microsoft Edge WebView2 Runtime。GitHub 仓库提供源码，暂未发布可直接安装的程序。

- **已安装**时，从开始菜单打开 **GeoRAG Desktop**。已有工作区验证通过后会直接进入对话页，无需重新初始化。
- **已有本地安装包**时，确认来源可信后双击以 `x64-setup.exe` 结尾的文件，按向导安装。RC5 尚未数字签名。升级前请先备份资料并退出旧版。
- **只有源码**时，请按[从源码构建](#从源码构建)生成安装程序。应用代码位于 [develop 分支](https://github.com/ziy197005-wq/Geo-Agent/tree/develop)，默认分支 `main` 目前仅提供项目说明与忽略规则。

## 第一次使用

1. 启动 **GeoRAG Desktop**。新工作区使用内置 PostgreSQL，首次关键词检索无需 Docker、Ollama 或模型。
2. 在「环境检查」点击「下一步」，在本机固定磁盘上选择一个独立的空文件夹，点击「确认并初始化」。建议避开同步盘，保留至少 3 GiB 可用内存。
3. 在「完成设置」等待验证通过，点击「完成」，进入 Agent 对话检索。点击左侧「打开知识库」→「新建知识库」，命名为「课堂练习」。
4. 把下方虚构记录保存为 UTF-8 编码的 `观测示例.txt`。点击「导入文档」，选择文件，核对切片预览后点击「确认导入」。

   > 教学模拟数据。甲站连续三天的累计降雨量为 42 毫米，乙站同期为 18 毫米。

5. 点击「返回工作区」，选择「知识库摘录」和「课堂练习」，保持「关键词 · BM25」，输入 **甲站累计降雨量** 并发送。结果中应能找到包含 **42 毫米** 的原文和文档出处。

也可导入 PDF、DOCX 和 Markdown。每次选择一份文件，单文件上限 12 MiB。扫描件需要先提取文字。

## 按需开启更多功能

| 想做什么 | 使用方式 |
| --- | --- |
| 查找关键词、核对引用 | 选择「知识库摘录」。要限定文档或页码，进入知识库的「检索与问答」。 |
| 使用语义或混合检索 | 准备 Docker Desktop、Milvus 2.6.6 镜像和本机 Ollama 的 BGE-M3。打开「检索与问答」→「数据库与向量索引」，启动向量服务并构建索引。点击「核对向量条数」，确认与 Milvus 实查值一致后再切换检索方式。 |
| 自动规划工具、生成模拟案例 | 启动本机 Ollama，准备 `qwen3.5:2b`。模拟资料只用于教学，不能用于灾害预警。 |
| 评估与研究整理 | 从工作区进入「评估实验」或「研究资料」，审核测试题和引用后再导出。 |
| 找到数据或备份 | 「服务与存储」可打开资料目录。「打开知识库」→「备份与恢复」可创建备份。备份限原电脑的同一 Windows 账户恢复，不含模型、向量索引或模拟案例。 |

模型与 Docker 镜像需自行准备，程序不会自动下载。Milvus 和 Attu 停止时可能显示退出码 134 或 137，重新启动后请核对索引条数。

**已迁移到 `edu_rag` 的用户**需先手动打开 Docker Desktop，在第三步或「服务与存储」中启动 PostgreSQL。请勿用 RC3 或更早版本读写已迁移的工作区。详见[部署说明](https://github.com/ziy197005-wq/Geo-Agent/blob/develop/docs/rc4.md)和[服务与存储指南](https://github.com/ziy197005-wq/Geo-Agent/blob/develop/docs/rc5.md)。

## 开发与技术文档

[教师手册源码](https://github.com/ziy197005-wq/Geo-Agent/blob/develop/docs/teacher-guide.html) · [项目源码（develop）](https://github.com/ziy197005-wq/Geo-Agent/tree/develop) · [版本记录](https://github.com/ziy197005-wq/Geo-Agent/blob/develop/CHANGELOG.md) · [检索验证](https://github.com/ziy197005-wq/Geo-Agent/blob/develop/docs/rc3.md) · [评估实验](https://github.com/ziy197005-wq/Geo-Agent/blob/develop/docs/phase-7.md) · [研究资料](https://github.com/ziy197005-wq/Geo-Agent/blob/develop/docs/phase-8.md)

开发使用 `develop`，测试验收使用 `test`，稳定版本使用 `main`。以下构建步骤仅供开发者在 `develop` 源码根目录执行。

## 从源码构建

使用 Windows 上的 Git、PowerShell 7.3+、MSVC C++ 工具与 Windows SDK、Rust stable MSVC 及 rustfmt、Node.js 24、Conda。首次构建需要联网获取依赖和 NSIS 工具。请在已配置 Conda 的 PowerShell 中执行。

```powershell
git clone --branch develop https://github.com/ziy197005-wq/Geo-Agent.git
Set-Location Geo-Agent
```

已有 `develop` 源码时，直接进入仓库根目录。已有 `GroRAG` 环境时跳过第一行。

```powershell
conda create -n GroRAG python=3.12
conda activate GroRAG
$env:PYTHONNOUSERSITE='1'
python -I -m pip install -r services/backend/requirements.lock
python -I -m pip check
Set-Location apps/desktop
npm.cmd ci --no-audit --no-fund
Set-Location ../..
./packaging/windows/build.ps1
```

构建成功后，打开 `apps/desktop/src-tauri/target/rc5/release/bundle/nsis/`，双击其中的安装程序，再按上面的「第一次使用」操作。若设置了 `CARGO_TARGET_DIR`，请使用绝对路径，并到该目录下的 `release/bundle/nsis/` 查找。若脚本提示资源不足，请等可用内存达到 3 GiB 且 CPU 负载降至 75% 以下再重试。构建产物、运行数据与私密信息不得提交。

## 协作

提交前检查差异和敏感信息，使用 Conventional Commits。通过 `develop` → `test` → `main` 的 Pull Request 完成测试与验收，验收通过后再合入稳定版本并按 SemVer 创建正式标签。禁止强推和改写历史。推送失败时记录未同步范围和原因。
