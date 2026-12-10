# TAPD 项目文档

## 术语边界

- 将“项目文档”“项目文档库”“文档库”“上传到项目文档”统一解释为 TAPD `document` 实体，调用 `/documents/*` 接口。
- 仅当用户明确说“Wiki”“Wiki 页面”或要求创建可在线编辑页面时，才使用 `wiki` 实体。
- 将“把需求/缺陷/任务附件转存到项目文档”解释为复制附件原文件到项目文档库：先取得附件原文件，再执行 `document upload`。
- 禁止把附件内容读取后创建 Wiki 页面来代替文件转存；必须保留原文件名和原始文件内容。

## 适用条件

- 仅使用 TAPD 个人访问令牌调用文档上传和下载接口。
- 确保令牌所属用户是目标项目成员，并具有对应的上传或下载文档权限。
- 将文档 ID 始终按字符串传递，避免长整型溢出。
- 不输出个人访问令牌或将令牌写入命令参数；仅通过 `TAPD_TOKEN` 环境变量提供。

## 查询文档列表

执行：

```bash
tapd-cli document list workspaceid=51199303
```

该命令调用 `GET /documents/get_workspace_documents`。可按接口支持情况追加 `limit`、`page` 等查询参数。

## 上传文档

执行：

```bash
tapd-cli document upload workspaceid=51199303 file=/tmp/2.pdf folder-id=1151199303001000022
```

该命令调用 `POST /documents/upload`，并以 `multipart/form-data` 上传单个 `file`。

约束：

- 每次只上传一个非空文件。
- `folder-id` 可省略或传 `0`，表示上传到项目根目录；指定的文件夹必须属于当前项目。
- 文件大小不得超过项目配置的上传上限。
- 同一文件夹内不得存在同名文件。
- 成功结果中的 `data.Document.id` 是后续下载使用的文档 ID。

## 附件转存到项目文档库

按以下顺序执行，不得改为创建 Wiki：

1. 从当前上下文读取 `workspaceid`、实体类型和实体 ID；上下文已提供时不要要求用户重复输入。
2. 查询当前实体附件：

```bash
tapd-cli attachment by-entity workspaceid=51199303 entry-id=实体ID
```

3. 按用户描述的文件名准确选择附件；有多个同名或无法唯一匹配时才询问用户。记录附件 ID 和原文件名。
4. 获取该附件的临时下载链接：

```bash
tapd-cli attachment download workspaceid=51199303 id=附件ID
```

5. 在下载链接的 300 秒有效期内，将原文件保存到安全的临时目录。保持原文件名，不解析、不改写文件内容；仅接受 TAPD 返回的 HTTP/HTTPS 下载链接，不携带或输出 Token。
6. 上传原文件到项目文档库。用户未指定目标文件夹时省略 `folder-id`，上传到根目录：

```bash
tapd-cli document upload workspaceid=51199303 file=/安全临时目录/原文件名
```

7. 仅在响应 `status=1` 且返回 `data.Document.id` 后报告成功，同时报告文档名和文档 ID。不要把 Wiki ID 或 Wiki 链接当作项目文档结果。
8. 删除临时文件。若下载或上传失败，明确报告失败步骤；不得转而创建 Wiki 作为降级方案。

## 下载上传类文档

执行：

```bash
tapd-cli document download workspaceid=51199303 id=1151199303001009040 output=/tmp/2.pdf
```

该命令调用 `GET /documents/download`，把响应文件流保存到 `output`。默认拒绝覆盖已有文件；确认需要覆盖时显式追加 `overwrite=1`。

约束：

- 每次只下载一个文档。
- 文档必须存在于指定项目且未被删除。
- 仅支持 `type` 为空的上传类文档。
- 在线文档、在线表格等应使用 `/documents/down` 获取下载链接；当前 CLI 尚未封装该接口，不要用原文件下载命令代替。
- 下载成功后确认 CLI 输出中的绝对路径和文件字节数；如需交付给用户，再将本地文件上传或转换为用户可访问的结果。
