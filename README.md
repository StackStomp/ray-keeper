# 机场订阅精简配置

`ray_keeper` 用于从单个机场订阅链接中挑选指定名称的节点，并输出可直接导入 V2Ray 的配置文件。当前版本聚焦最小功能集：

- 读取一个订阅 URL。
- 精确匹配单个节点名称。
- 将节点写入指定路径的 V2Ray 配置文件。

## 安装

```powershell
pip install ray-keeper
```

或在仓库根目录构建 wheel 后安装：

```powershell
pip install dist/ray_keeper-0.1.0-py3-none-any.whl
```

## 快速开始

1. 克隆或下载本仓库，并在根目录放置配置文件（示例见下）。
2. 确保运行环境能够访问机场订阅链接。
3. 运行 CLI，并先使用 `--inspect` 选项查看解析效果：

  ```powershell
  ray-keeper --config sample/config.example.json --inspect
  ```

  > 请先在 `sample/config.example.json` 中填写实际订阅链接。

  当配置文件包含 `loop` 段落时，直接运行 `ray-keeper --config sample/config.example.json` 即会进入守护模式，自动轮询并在配置变化时刷新；无需额外 CLI 开关。

  输出的 JSON 中每个节点会包含以下字段：

  - `protocol`：协议名，例如 `vmess`、`trojan`。
  - `uri`：原始订阅行。
  - `password`：认证字符串（若协议含有，如 trojan 的密码或 vmess 的 id）。
  - `host` / `port`：目标服务器地址与端口。
  - `sni`：SNI/Peer 等域名信息（若存在）。
  - `remark`：节点备注，来源于 vmess 的 `ps` 字段或 URI `#` 片段。

4. 默认模式会按照 `selection.name` 精确匹配节点、渲染 Trojan 专用 V2Ray 配置，并将结果写入 `output.path`；若未找到目标名称或所选节点非 Trojan 协议，命令会以错误码退出。

## 配置字段

配置文件采用 JSON 格式，建议命名为 `config.json`。目前支持以下字段：

### `subscription`
- `url` *(string, 必填)*：机场订阅链接，用于获取节点列表。

### `selection`
- `name` *(string, 必填)*：目标节点名称，程序会按名称精确匹配第一个命中的节点。
  - 比较逻辑会忽略首尾空白，但区分大小写。
  - 匹配字段来源于节点的 `remark`（vmess 的 `ps`、URI `#` 片段或解析回退值）。
  - 未命中时 CLI 返回非零退出码并列出最多 5 个候选名称，便于快速调整。

### `output`
- `path` *(string, 必填)*：生成的 V2Ray 配置文件输出路径，可为相对或绝对路径。若为相对路径，将相对于配置文件所在目录解析。
- 当前版本仅支持 Trojan 协议节点；模板位于 `ray_keeper/output/templates/v2ray_base.json`，包含公共 inbounds/routing 及 `freedom` 出口，Trojan 出口会在渲染时动态插入，可按需修改模板扩展其他公共规则。

### `loop`
- *(object, 可选)*：出现即启用守护模式；无需额外命令行参数。
- `interval_minutes` *(number, 必填)*：轮询间隔，单位为分钟，必须大于 0。程序会在每轮迭代后休眠指定时间。
- 守护模式下每次采集都会与当前输出比较，仅在配置有变化时才写入文件并触发 `post_command`。
- `web` *(object, 可选)*：配置后将启动轻量级 Web 服务，用于查看日志（未来还会开放更多操作）。
  - `host` *(string, 可选，默认 `127.0.0.1`)*：监听地址。
  - `port` *(number, 必填)*：监听端口，建议选择仅在内网可访问的端口。
  - 需与 `log.path` 搭配使用，才能在网页/接口中展示最新日志。

### `log`
- *(object, 可选)*：配置日志落盘与轮转策略；若缺失，将仅输出到控制台。
- `path` *(string, 必填)*：日志文件路径；相对路径相对于配置文件目录解析。
- `level` *(string, 可选，默认 `INFO`)*：日志级别，支持 `DEBUG`/`INFO`/`WARNING`/`ERROR`/`CRITICAL` 或对应数字。
- `max_size` *(string 或 number, 可选，默认 `10MB`)*：单个文件的最大体积。支持 `10MB`、`512KB`、`42B`、`1024` 等写法，单位均按 1024 进制换算。
- `backup_count` *(number, 可选，默认 `5`)*：最多保留的历史日志文件数；达到上限后最旧文件会被覆盖。

### `post_command`
- *(string, 可选)*：当生成的配置文件写入成功后执行的命令，常用于重启 V2Ray / Nginx 等进程。例如：`"systemctl restart v2ray"`。
- 命令以 shell 方式执行，返回非零退出码时 CLI 会终止并返回错误码。

### 最小示例

```json
{
  "subscription": {
    "url": "https://example.com/sub"
  },
  "selection": {
    "name": "美国01"
  },
  "output": {
    "path": "./output/config.json"
  },
  "loop": {
    "interval_minutes": 5,
    "web": {
      "host": "127.0.0.1",
      "port": 8765
    }
  },
  "log": {
    "path": "./logs/ray-keeper.log",
    "level": "INFO",
    "max_size": "10MB",
    "backup_count": 5
  },
  "post_command": "systemctl restart v2ray"
}
```

### Web 日志接口

当 `loop.web` 与 `log.path` 同时配置后，CLI 进入守护模式时会额外启动一个内置 Web 服务：

- `GET /`：返回当前可用的接口列表。
- `GET /api/logs?limit=200`：以 JSON 形式返回最新日志，`limit` 可用于限制返回行数。

默认仅监听本地回环地址，如需对外开放请结合反向代理或鉴权能力谨慎处理。若未配置 `log.path`，接口会提示无法提供日志内容。

## 命令行选项

- `--config` *(必填)*：指向 JSON 配置文件的路径。
- `--inspect` *(可选)*：打印解析出的完整节点信息，帮助核对名称、URI 等字段。默认模式仅执行抓取与解析流程，并提示后续步骤。

## 常见问题

- **为什么命令无法执行？** 当前仓库仍在迭代 CLI 入口，示例命令供未来版本参考。
- **可以选择多个节点吗？** 暂不支持，后续版本会新增多节点和模糊匹配能力。
- **如何查看解析后的节点细节？** 使用 `--inspect` 选项即可输出所有节点的 JSON 信息。
- **支持其他客户端吗？** 当前仅输出 V2Ray 配置，计划支持 Sing-box、Clash 等格式。

## 进一步阅读

- [开发者指南](docs/DEVELOPER_GUIDE.md)：了解代码结构、贡献流程与测试要求。
