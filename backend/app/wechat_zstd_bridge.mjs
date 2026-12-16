// zstd 解压桥：读取 JSON 数组(每项 base64 或 null)，输出 JSON 数组(字符串或 null)
import fs from "node:fs";
import zlib from "node:zlib";

const [, , inPath, outPath] = process.argv;
const items = JSON.parse(fs.readFileSync(inPath, "utf8"));
const out = items.map((b64) => {
  if (!b64) return null;
  try {
    const buf = Buffer.from(b64, "base64");
    if (buf.length > 4 && buf[0] === 0x28 && buf[1] === 0xb5 && buf[2] === 0x2f && buf[3] === 0xfd) {
      return zlib.zstdDecompressSync(buf).toString("utf8");
    }
    return buf.toString("utf8");
  } catch (e) {
    return null;
  }
});
fs.writeFileSync(outPath, JSON.stringify(out));
