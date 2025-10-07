# 机场订阅精简配置

`ray_keeper` 用于从单个机场订阅链接中挑选指定名称的节点，并输出可直接导入 V2Ray 的配置文件。当前版本聚焦最小功能集：

- 读取一个订阅 URL。
- 精确匹配单个节点名称。
- 将节点写入指定路径的 V2Ray 配置文件。

## 快速开始

1. 克隆或下载本仓库，并在根目录放置配置文件（示例见下）。
2. 确保运行环境能够访问机场订阅链接。
3. 运行 CLI（实现中，将随功能上线）：

   ```powershell
   python -m ray_keeper --config config.json
   ```

4. 在 `output/path` 对应位置获取生成的 V2Ray 配置文件。

## 配置字段

配置文件采用 JSON 格式，建议命名为 `config.json`。目前支持以下字段：

### `subscription`
- `url` *(string, 必填)*：机场订阅链接，用于获取节点列表。

### `selection`
- `name` *(string, 必填)*：目标节点名称，程序会按名称精确匹配第一个命中的节点。

### `output`
- `path` *(string, 必填)*：生成的 V2Ray 配置文件输出路径，可为相对或绝对路径。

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
  }
}
```

## 常见问题

- **为什么命令无法执行？** 当前仓库仍在迭代 CLI 入口，示例命令供未来版本参考。
- **可以选择多个节点吗？** 暂不支持，后续版本会新增多节点和模糊匹配能力。
- **支持其他客户端吗？** 当前仅输出 V2Ray 配置，计划支持 Sing-box、Clash 等格式。

## 进一步阅读

- [开发者指南](docs/DEVELOPER_GUIDE.md)：了解代码结构、贡献流程与测试要求。
