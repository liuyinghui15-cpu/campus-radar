# 微信 V2 图片验收入口（B）

> 私有样本、账户级密钥、解码图片和 manifest 只留在覃本机；`v2-accept` 输出脱敏 JSON，不打印密钥、图片字节、原始路径或群名。当前 `wechat`/`wecom` 能力仍为 `not_implemented`。

## 命令

```powershell
cd backend

# 无密钥基线：52 条应如实输出 key_unavailable（带 mapping 的 md5 也先按 key 判断）
.venv\Scripts\python.exe -m app.wechat_local v2-accept `
  --manifest C:\Users\<user>\Documents\authorized-private\wechat_v2_sample_manifest.csv `
  --cache-root C:\Users\<user>\Documents\xwechat_files\<wxid>\msg\attach `
  --out C:\Users\<user>\Documents\authorized-private\v2-accept.json

# 管理员 PowerShell：先在微信查看 2-3 张图片，再扫描运行中的 Weixin.exe；只输出状态/指纹
.venv\Scripts\python.exe -m app.wechat_local v2-key-scan `
  --sample C:\Users\<user>\Documents\authorized-private\one-v2.dat

# 派生/内存扫描并立即用于本次验收；key 不输出、不落盘
.venv\Scripts\python.exe -m app.wechat_local v2-accept `
  --manifest C:\Users\<user>\Documents\authorized-private\wechat_v2_sample_manifest.csv `
  --cache-root C:\Users\<user>\Documents\xwechat_files\<wxid>\msg\attach `
  --out C:\Users\<user>\Documents\authorized-private\v2-accept.json `
  --scan-image-key `
  --wxid <已授权的 self_wxid>
```

- `--scan-image-key` 先尝试只读派生：读取 `%APPDATA%\Tencent\xwechat\net*\kvcomm\key_<code>_*.statistic` 的 `code`，用 `MD5(str(code)+wxid)[:16]`（只内存使用）并用 AES-ECB 命中图片头验证；派生失败才回退 `Weixin.exe` 内存扫描。key 不输出、不落盘；`v2-key-scan` 只输出 `status/pids/regions/candidates/key_fingerprint`。
- `--wxid` 可省略：若 `--cache-root` 位于 `<wxid>_<digits>\msg\attach` 会自动尝试目录名与去掉数字后缀的 wxid；无法推断时才需要显式传。`--stat-root` 默认 `%APPDATA%\Tencent\xwechat`。
- 真实 4.2.1.11 V2 模式（C 实测）：AES 段没有 PKCS7 padding，解码不再强制 unpad；XOR key 从文件尾部 JPEG `FFD9` 推导（无有效尾部时回退 `0x2A`），可用 `--xor-key` 显式覆盖。
- 失败分枚举：`cache_missing`、`cache_mapping_missing`、`key_unavailable`、`key_scan_denied`、`unsupported_version`、`truncated`、`size_limit`、`corrupt`、`io_error`。
- 映射：md5 名需与 manifest `xml_ref_hash` 匹配；数字名必须另有 `source_id` + `group_hash`/`message_ts` 私有映射，当前 C manifest 的数字名在取得映射前保持 `cache_mapping_missing`，不猜顺序/时间戳。
- OCR 仅在 `ocr_allowed=yes` 且解码成功后调用本机 Windows OCR；兼容实际 `recognized`/`little-text` 状态并映射为 `ocr_status=ok`（空文本为 `empty`）；输出 `ocr_status` 和 `review_status`，OCR 文本哈希进 `source_body_hash`，不把文字写进公开 JSON。否则 `not_attempted`。
- `withdrawn_or_expired=yes` 的样本不读取，计入 `withdrawn`。

## 输出字段

每个结果只含：`sample_id`、`source_id`、`image_ref_hash`、`cache_class`、`decode_status`、`ocr_status`、`review_status`、`source_body_hash`、`error_code`、`coverage_note`。顶层有 `total/withdrawn/key_scan`。不包含 `cache_filename`、路径、密钥、图片字节、群名或 OCR 文本。

## 测试

`tests/test_wechat_v2.py` 覆盖：

- 合成 V2 AES-128-ECB + raw + XOR 回环及 `truncated/unsupported_version/corrupt`；
- 无 padding AES 段、尾部推导 XOR、statistic code+wxid 派生 key；
- 内存候选 key 验证、key 指纹且不泄露 key；
- 无密钥 manifest 输出 `key_unavailable`，报告不含路径/字节/文件名；
- 注入 key 后 md5 可 `decoded`，无映射数字名保持 `cache_mapping_missing`；
- OCR `recognized`/`little-text` 状态映射与空文本；NULL/零 BaseAddress 扫描回归、fake kernel32/MBI 路径。

真实 52 条样本需要 C 私有 manifest + 覃本机 cache/账户级 key；本轮没有真实 key，不能把合成通过写成真实 OCR 验收。
