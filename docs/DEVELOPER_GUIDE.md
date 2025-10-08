# 开发者指南

本指南面向参与 `ray_keeper` 项目的开发者，帮助你快速了解代码结构、协作规范以及本地验证流程。

## 环境准备

- **Python 版本**：建议使用 Python 3.12（仓库默认虚拟环境位于 `venv/`）。
- **依赖安装**：首次拉取代码后执行：

  ```powershell
  ./venv/Scripts/python.exe -m pip install -r requirements.txt
  ```

  如果尚未创建虚拟环境，可先运行：

  ```powershell
  python -m venv venv
  venv\Scripts\activate
  ```

## 目录与模块说明

| 路径 | 说明 |
| --- | --- |
| `ray_keeper/__init__.py` | 暴露包级公共 API，便于将包作为库导入使用。
| `ray_keeper/models.py` | 定义核心数据模型；`SubscriptionNode` 提供 `protocol/uri/password/host/port/sni/remark` 等字段。
| `ray_keeper/errors.py` | 定义订阅与选择相关异常类型（`Subscription*`、`SelectionError` 等）。
| `ray_keeper/cli.py` | 命令行入口，实现配置加载、订阅抓取、节点解析、选择与结果渲染，并提供 `--loop` 守护模式。|
| `ray_keeper/__main__.py` | 支持 `python -m ray_keeper` 入口，委托给 CLI。 |
| `ray_keeper/subscription/fetcher.py` | 实现对机场订阅链接的 HTTP 拉取与错误处理。
| `ray_keeper/subscription/parser.py` | 解析订阅内容，提取 vmess 及其他协议的节点信息。
| `ray_keeper/selection/selector.py` | Selection 策略：按 `selection.name` 精确匹配节点备注并返回结果。 |
| `ray_keeper/output/templates/v2ray_base.json` | V2Ray 模板文件，仅包含公共 inbounds/routing 与 direct 出口；渲染时会按协议插入具体节点。|
| `sample/config.example.json` | 示例配置，预留订阅链接位置，便于本地调试与演示。 |
| `tests/` | Pytest 用例目录，覆盖订阅抓取、解析、选择与 CLI 主流程。
| `README.md` | 面向终端用户的说明文档。
| `docs/DEVELOPER_GUIDE.md` | 即本文档，提供开发侧的补充信息。

> 未来会逐步新增配置渲染（`renderer/`）以及输出模块（`output/`）。在创建新模块时请同步更新本指南。

## 代码规范

- 遵循 **PEP 8** 以及常见 Python 社区约定，保持命名清晰。
- 新增模块、函数需配备简要文档字符串，必要时添加类型注解。
- **保持测试通过**：提交前必须保证 `pytest` 全绿，并避免引入无覆盖的核心逻辑。
- 对外部依赖需在 `requirements.txt` 中显式声明，版本固定以便可复现。
- 避免直接在业务代码中执行网络请求或磁盘操作的副作用测试，推荐使用 monkeypatch/fixture 打桩；CLI & 渲染流程可参考 `tests/test_cli.py` 与 `tests/test_output.py`。
- **日志规范**：统一使用 `logging` 模块输出英文信息，并遵循以下级别约定：
   - `DEBUG`：默认关闭，仅在调试或定位问题时启用，记录高频细节（例如循环迭代计数）。
   - `INFO`：默认开启，用于用户能够理解的关键运行日志（例如配置写入、命令执行）。
   - `WARNING`：流程可继续但状态异常时使用（例如循环中读取旧配置失败、可恢复的 post 命令错误）。
   - `ERROR`：不可恢复的错误或导致退出的故障（例如渲染失败、订阅解析失败）。
   - 若需新增日志，请在入口处确保 `logging.basicConfig(format="%(message)s")` 的格式约定不被破坏。

## 运行测试

1. 确保已按“环境准备”步骤安装依赖。
2. 在项目根目录执行：

   ```powershell
   ./venv/Scripts/python.exe -m pytest
   ```

3. 如需聚焦某个文件或用例，可使用：

   ```powershell
   ./venv/Scripts/python.exe -m pytest tests/test_subscription.py -k "vmess"
   ```

所有用例应当保持通过状态后再提交合并请求。

## 开发流程建议

1. 新增功能前阅读 `README.md` 了解当前用户需求，再查阅此文档掌握模块职责。
2. 先编写或补充测试用例，再实现功能（测试驱动开发优先）。
3. 变更完成后运行 `pytest`，必要时补充手动验证步骤。
4. 更新相关文档（`README.md`、本指南、示例配置等），确保用户与开发者都能同步信息。
5. 提交前自检：依赖声明、代码格式、注释与命名是否符合约定。

## 发布与打包

1. 确保虚拟环境已安装 `build` 工具：

   ```powershell
   ./venv/Scripts/python.exe -m pip install --upgrade build
   ```

2. 运行打包命令生成 wheel（产物位于 `dist/` 目录）：

   ```powershell
   ./venv/Scripts/python.exe -m build --wheel
   ```

3. 检查 wheel 内容是否包含 `ray_keeper/output/templates/v2ray_base.json` 等关键文件：

   ```powershell
   ./venv/Scripts/python.exe -m zipfile -l dist/ray_keeper-0.1.0-py3-none-any.whl
   ```

4. 推送前可在本地或 TestPyPI 环境验证安装：

   ```powershell
   pip install dist/ray_keeper-0.1.0-py3-none-any.whl
   ray-keeper --help
   ```

5. 上传到 PyPI 前，使用 `twine` 进行校验与发布：

   ```powershell
   pip install --upgrade twine
   twine check dist/*
   twine upload dist/*
   ```

上述命令需在确认版本号与元数据正确无误后再执行，如需更新版本，保持 `pyproject.toml` 与 `ray_keeper/__init__.py` 的 `__version__` 同步。
