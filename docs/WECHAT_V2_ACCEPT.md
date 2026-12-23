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
- **进程绑定**：内存扫描回退只读显式授权的 `--authorized-pid`；未提供 PID 时，单进程返回 `pid_required`，多进程返回 `ambiguous_process`（不会扫描任意 Weixin.exe）；指定 PID 不在 Weixin 进程列表时返回 `process_not_found`。
- `--wxid` 可省略：若 `--cache-root` 位于 `<wxid>_<digits>\msg\attach` 会自动尝试目录名与去掉数字后缀的 wxid；无法推断时才需要显式传。`--stat-root` 默认 `%APPDATA%\Tencent\xwechat`。
- 真实 4.2.1.11 V2 模式（C 实测）：AES 段没有 PKCS7 padding，解码不再强制 unpad；AES 与 XOR 之间的 16 字节固定 raw marker `706ddd0e80f848a3d770f6b36f5547ab` 不拼入图片；XOR key 在尾部窗口内从有效 `FFD9` 对推导（支持 EOI 后仍有尾随字节），尾部异常时显式 `corrupt`（不静默回退），可用 `--xor-key` 显式覆盖。
- `wxgf`/`WXAM`（HEVC）在 `requirements.txt` 安装 `imageio-ffmpeg` 或本机有 `ffmpeg` 时，从**最后一个** VPS 起提取 HEVC 流并转成首帧图片后继续 OCR；双 VPS 容器中前一个通常是灰度/空白 alpha 分区，不送 OCR；ffmpeg 缺失返回 `unsupported_format` + `error_code=HEVC_DECODER_UNAVAILABLE`，格式/解码失败返回 `corrupt`，不按 decoded 冒充。
- manifest 的 `withdrawn_or_expired`、`decode_allowed`、`ocr_allowed` 在 key 选择和验收前统一做大小写无关归一化；空/畸形 manifest 返回 `V2_MANIFEST_INVALID`；重复 cache 路径按 `cache_mapping_missing` 处理。
- CLI 的 V2 文件系统错误返回路径无关结构化错误：`V2_ACCESS_DENIED`、`V2_NOT_FOUND`、`V2_MANIFEST_INVALID`、`V2_IO_ERROR`、`V2_SAMPLE_ACCESS_DENIED`、`V2_SAMPLE_MISSING`、`V2_SAMPLE_INVALID`、`V2_SAMPLE_IO_ERROR`；不输出 manifest/cache/sample/out 完整路径。
- 失败分枚举：`cache_missing`、`cache_mapping_missing`、`key_unavailable`、`key_scan_denied`、`unsupported_version`、`unsupported_format`、`truncated`、`size_limit`、`corrupt`、`io_error`。
- 映射：md5 名需与 manifest `xml_ref_hash` 匹配；数字名必须另有 `source_id` + `group_hash`/`message_ts` 私有映射，当前 C manifest 的数字名在取得映射前保持 `cache_mapping_missing`，不猜顺序/时间戳。
- OCR 仅在 `ocr_allowed=yes` 且解码成功后调用本机 Windows OCR；真实 `recognized` 映射 `ocr_status=ok`（`needs_review`），`little-text` 映射 `empty`，`image-unreadable`/`ocr-failed` 映射 `failed`，`ocr-unavailable` 映射 `unavailable`；输出 `ocr_status` 和 `review_status`，OCR 文本哈希进 `source_body_hash`，不把文字写进公开 JSON。否则 `not_attempted`。
- 解码后调用 Pillow 做整张图片完整性校验（`verify()` 后重新 `load()`）：仅首部 magic 命中但主体损坏/截断的样本按 `corrupt` 处理，不判 `decoded`。
- `coverage_note` 的 key 状态使用本次实际结果；即使数字名因无映射返回 `cache_mapping_missing`，有 key 时也显示 `key=in-memory`。
- `withdrawn_or_expired=yes` 的样本不读取，计入 `withdrawn`。

## 输出字段

每个结果只含：`sample_id`、`source_id`、`image_ref_hash`、`cache_class`、`decode_status`、`ocr_status`、`review_status`、`source_body_hash`、`error_code`、`coverage_note`。顶层有 `total/withdrawn/key_scan`。不包含 `cache_filename`、路径、密钥、图片字节、群名或 OCR 文本。

## 测试

`tests/test_wechat_v2.py` 覆盖：

- 合成 V2 AES-128-ECB + raw + XOR 回环及 `truncated/unsupported_version/unsupported_format/corrupt`；
- PNG IEND（无 FFD9）默认推导 XOR；wxgf/WXAM 无 FFD9 时尝试 0x2A 并经 HEVC 解码验证；ffmpeg 缺失/容器提取/解码失败有独立状态；单分区与双 VPS alpha 容器取最后主画面；
- 无 padding AES 段、尾部推导 XOR、statistic code+wxid 派生 key；
- 内存候选 key 验证、key 指纹且不泄露 key；
- 无密钥 manifest 输出 `key_unavailable`，报告不含路径/字节/文件名；
- 注入 key 后 md5 可 `decoded`，无映射数字名保持 `cache_mapping_missing`；
- OCR `recognized`/`little-text` 状态映射与空文本；NULL/零 BaseAddress 扫描回归、fake kernel32/MBI 路径；
- 进程绑定（`ambiguous_process`/`pid_required`/显式 PID）、manifest 大小写标志、空/畸形 manifest、重复 cache 路径和路径无关 CLI 错误。

真实授权两群当前 109 条样本由覃本机执行；WXGF 真实转码需先安装 `imageio-ffmpeg`（或提供本机 ffmpeg）并重跑，不能把合成/注入 runner 测试写成真实 HEVC 验收。
