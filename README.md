# GeoRAG Desktop

面向地理信息科学的单机 Windows 桌面应用。1.0.0-rc.1 为内部验收候选版，支持本地知识库、混合检索、可溯源的摘录式问答、独立模拟案例库、Agent 对话检索、评估实验和研究资料整理。

第三步通过验证后，点击「完成」进入 Agent 对话检索。参见[教师使用手册](docs/teacher-guide.html)与[第九阶段交付验证](docs/phase-9.md)。

工作区 →「研究资料」可直接整理原文。检查本机模型后按条件开放结构化摘要及研究报告。导出前逐条核对证据。开放条件、限制与试用步骤见[第八阶段说明](docs/phase-8.md)。

工作区 →「评估实验」可生成候选题并人工审核。先以 BM25 运行，再改变 K 比较排名。默认无需模型或 Docker。计分口径、能力初筛与使用限制见[第七阶段说明](docs/phase-7.md)。

工作区 →「完成」可让本机 Qwen 规划查询，或指定工具。使用「知识库摘录」和「先统计，再列出案例」不需要启动 Ollama 或 Docker。查询范围和备注确认见[第六阶段说明](docs/phase-6.md)。

在工作区选择「模拟案例」即可管理教学记录。生成新预览需要本机 Ollama 及 qwen3.5:2b，无需 Docker。模拟案例不参加知识库检索或知识库备份，详见[第五阶段说明](docs/phase-5.md)。

## 在 Windows x64 上试用

需要已安装的 WebView2 Runtime。启动 GeoRAG Desktop，检查结果反映当前状态。允许模型或数据库暂时离线。检查不会拉起 Docker、WSL 发行版和 Ollama，不会加载模型。选定本地固定磁盘上的空文件夹，确认后才会建立目录。避免同步盘和源码目录。再次打开时直接显示工作区。

用户配置保存在本机应用数据目录下的 org.georag.desktop/data.path。资料根中的 .georag-root 用于识别已初始化目录。找不到原存储时先检查磁盘和权限，请勿直接删除配置。安装包包含独立 PostgreSQL 17，打开知识库时启动，返回环境检查或退出时关闭。无需接入已有数据库。安装包不含模型，依赖 WebView2 预置。无代码签名，仅供内部测试。

选择「打开知识库」→「新建知识库」→「导入文档」，核对切片后选择「确认导入」。请先阅读[第三阶段使用与验收说明](docs/phase-3.md)，尤其是备份账户限制。

打开「检索与问答」即可使用 BM25。语义或混合检索需先预置 BGE-M3 和 Milvus 2.6.6 并构建向量索引。Qwen 证据筛选为可选功能，详见[第四阶段使用与验收说明](docs/phase-4.md)。

## 从源码构建

使用 Windows 上的 PowerShell 7.3+、MSVC C++ 工具与 Windows SDK、Rust stable MSVC 及 rustfmt、Node 24、Conda。构建阶段访问依赖源，运行时使用本地静态资源。仓库根目录下依次执行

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

已有 GroRAG 时跳过创建步骤。默认安装包在 apps/desktop/src-tauri/target/rc1/release/bundle/nsis。如指定 CARGO_TARGET_DIR，必须使用绝对路径。首次打包需获取 NSIS 工具。构建产物、运行数据与私密信息不得提交。

## 协作

从 develop 创建 feature/*、fix/*、docs/*。测试后检查暂存差异和敏感信息，按 Conventional Commits 提交，推送 GitHub 并经 PR 合入 develop。阶段验收后才允许合入 main 并创建 SemVer 标签。禁止强推和改写历史。推送失败记录原因及未同步范围。暂不配置 Gitee。

详见 [第二阶段验证清单](docs/phase-2.md) 和 [变更记录](CHANGELOG.md)。
